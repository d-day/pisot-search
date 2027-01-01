#!/usr/bin/env python3
"""Fetch cell records from the locked external store (`ledger-store`) into the local cache.

    python3 cluster/ledger_store.py status                       # what the manifest lists, what is cached (offline)
    python3 cluster/ledger_store.py fetch t14/B_14_d1_L5.json.gz # download one record, check its sha256
    python3 cluster/ledger_store.py fetch --all --dry-run        # sizes only, nothing downloaded
    python3 cluster/ledger_store.py head t14/B_14_d1_L5.json.gz  # one object's size from the store (no download)
    python3 cluster/ledger_store.py put t14/X.json.gz            # upload a record (needs write access; never overwrites)

Why: no more result data goes into GitHub (issue #942). muse-resume/pipeline/ledger/store_manifest.json names
every record kept in the store with its byte size and sha256; muse-resume/pipeline/committed_ledger.py reads a
record from git, else from the cache this tool fills (ledger_cache/ beside ledger/, or $PISOT_LEDGER_CACHE),
and checks its sha256 on every read.

Settings are private and never in the repository. They come from the environment or from
~/.config/pisot/ledger_store.env (override with --env-file or $PISOT_LEDGER_STORE_ENV):

    LEDGER_S3_BUCKET=...                  store `ledger-store-s3` (boto3 and AWS credentials, region LEDGER_S3_REGION,
                                          default us-east-2)
    LEDGER_OCI_BUCKET=... LEDGER_OCI_NAMESPACE=...   store `ledger-store-oci` (the `oci` command line tool)

A machine without these settings or credentials cannot fetch; the tool says so and exits 2 (node logins have
no access yet). Nothing falls back to another store: pick one with --store (default ledger-store-s3). Bucket
names are never printed.

The size of every download is printed first. More than 200 MB needs --yes (the operator's link is slow).
A download goes to a `.part` file, is checked against the manifest's size and sha256, and only then renamed
into the cache; a mismatch deletes it and fails.
"""
import argparse
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
import committed_ledger as cl  # noqa: E402

ARCHIVE = os.path.join(PIPE, 'ledger')
DEFAULT_ENV_FILE = os.path.join('~', '.config', 'pisot', 'ledger_store.env')
ENV_FILE_VAR = 'PISOT_LEDGER_STORE_ENV'
DEFAULT_STORE = 'ledger-store-s3'
BIG = 200 * 1024 * 1024          # a download above this needs --yes


class StoreUnavailable(Exception):
    """This machine cannot reach the store (no settings, no credentials, no tool). Exit code 2."""


def read_env_file(path):
    """{NAME: value} from a shell-style settings file (NAME=value, optional `export`, quotes, # comments)."""
    out = {}
    with open(os.path.expanduser(path), encoding='utf-8') as f:
        for ln in f:
            ln = ln.strip()
            if not ln or ln.startswith('#') or '=' not in ln:
                continue
            if ln.startswith('export '):
                ln = ln[len('export '):].strip()
            k, _, v = ln.partition('=')
            v = v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in '\'"':
                v = v[1:-1]
            out[k.strip()] = v
    return out


def load_settings(env_file=None, environ=None):
    """Settings from the environment, then the private file. A missing file is fine when the environment has them."""
    environ = os.environ if environ is None else environ
    path = env_file or environ.get(ENV_FILE_VAR) or DEFAULT_ENV_FILE
    settings = {}
    try:
        settings.update(read_env_file(path))
    except FileNotFoundError:
        pass
    except OSError as e:
        raise StoreUnavailable(f'the store settings file cannot be read ({type(e).__name__})')
    settings.update({k: v for k, v in environ.items() if k.startswith('LEDGER_')})
    return settings


# --- backends: one small class per store; tests swap BACKENDS for a fake -----------------------------

class S3Backend:
    alias = 'ledger-store-s3'

    def __init__(self, settings):
        bucket = settings.get('LEDGER_S3_BUCKET')
        if not bucket:
            raise StoreUnavailable('no LEDGER_S3_BUCKET in the environment or the store settings file; this machine has '
                                   'no access to ledger-store-s3 (node logins have none yet)')
        try:
            import boto3
        except ImportError:
            raise StoreUnavailable('boto3 is not installed here (use WSL python3, or `uv venv` + `uv pip install boto3`)')
        self.bucket = bucket
        self.client = boto3.client('s3', region_name=settings.get('LEDGER_S3_REGION') or 'us-east-2')

    def head(self, key):
        return self.client.head_object(Bucket=self.bucket, Key=key)['ContentLength']

    def get(self, key, dest):
        self.client.download_file(self.bucket, key, dest)

    def put(self, key, src):
        with open(src, 'rb') as f:
            # IfNoneMatch: the store refuses to replace an existing object
            self.client.put_object(Bucket=self.bucket, Key=key, Body=f, ChecksumAlgorithm='SHA256', IfNoneMatch='*')


class OciBackend:
    alias = 'ledger-store-oci'

    def __init__(self, settings):
        self.bucket, self.namespace = settings.get('LEDGER_OCI_BUCKET'), settings.get('LEDGER_OCI_NAMESPACE')
        if not self.bucket or not self.namespace:
            raise StoreUnavailable('no LEDGER_OCI_BUCKET / LEDGER_OCI_NAMESPACE in the environment or the store settings '
                                   'file; this machine has no access to ledger-store-oci')

    def _run(self, *args):
        try:
            p = subprocess.run(['oci', 'os', 'object', *args, '--bucket-name', self.bucket,
                                '--namespace-name', self.namespace], capture_output=True, text=True)
        except FileNotFoundError:
            raise StoreUnavailable('the `oci` command line tool is not installed here (it lives in WSL)')
        if p.returncode != 0:          # stderr can name the bucket, so it is not shown
            raise RuntimeError(f'oci os object {args[0]} failed (exit {p.returncode})')
        return p.stdout

    def head(self, key):
        return _oci_length(self._run('head', '--name', key))

    def get(self, key, dest):
        self._run('get', '--name', key, '--file', dest)

    def put(self, key, src):
        self._run('put', '--name', key, '--file', src, '--no-overwrite')


def _oci_length(text):
    """content-length from `oci os object head` output (it prints headers as JSON-ish text)."""
    import json
    try:
        doc = json.loads(text)
    except ValueError:
        doc = {}
    for k, v in doc.items():
        if k.lower() == 'content-length':
            return int(v)
    raise RuntimeError('the oci head answer has no content-length')


BACKENDS = {'ledger-store-s3': S3Backend, 'ledger-store-oci': OciBackend}


def open_backend(alias, settings):
    if alias not in BACKENDS:
        raise StoreUnavailable(f'unknown store {alias!r}; choose one of {sorted(BACKENDS)}')
    return BACKENDS[alias](settings)


# --- commands --------------------------------------------------------------------------------------

def _entries(archive, files):
    """[(manifest entry)] for the named cell files (t<t>/<file>), or every entry when `files` is None."""
    ents = cl.manifest_entries(archive)
    by_file = {e['file']: e for e in ents.values()}
    if files is None:
        return [by_file[f] for f in sorted(by_file)]
    out = []
    for f in files:
        f = f.replace('\\', '/')
        if f.startswith(('ledger/', 'muse-resume/')):
            f = f.split('ledger/', 1)[1]
        if f not in by_file:
            raise KeyError(f'{f} is not in {cl.MANIFEST}')
        out.append(by_file[f])
    return out


def _cached_ok(entry, archive):
    p = cl.cache_path(entry, archive)
    return os.path.exists(p) and os.path.getsize(p) == entry['bytes'] and cl.sha256_file(p) == entry['sha256']


def status(archive=ARCHIVE, out=print):
    ents = cl.manifest_entries(archive)
    if not ents:
        out(f'no {cl.MANIFEST}: nothing is kept in the store')
        return 0
    for p, e in sorted(ents.items()):
        where = 'git' if os.path.exists(p) else ('cache' if os.path.exists(cl.cache_path(e, archive)) else 'NOT HERE')
        out(f'{e["file"]:<28} {e["bytes"]:>14,} bytes  here: {where:<8} stores: {",".join(e["stores"]) or "none yet"}')
    return 0


def fetch(files, archive=ARCHIVE, store=DEFAULT_STORE, settings=None, yes=False, dry_run=False, out=print):
    """Download the named records (None: all) into the cache, checking size and sha256. Returns the exit code."""
    todo = []
    for e in _entries(archive, files):
        if os.path.exists(os.path.join(archive, *e['file'].split('/'))):
            out(f'{e["file"]}: already in git, nothing to fetch')
        elif _cached_ok(e, archive):
            out(f'{e["file"]}: already cached and verified')
        elif store not in e['stores']:
            out(f'{e["file"]}: {store} does not hold it (stores: {",".join(e["stores"]) or "none yet"})')
            return 1
        else:
            todo.append(e)
    total = sum(e['bytes'] for e in todo)
    for e in todo:
        out(f'will download {e["file"]}: {e["bytes"]:,} bytes from {store}')
    out(f'total to download: {total:,} bytes ({total / 1e6:,.1f} MB) in {len(todo)} file(s)')
    if not todo or dry_run:
        return 0
    if total > BIG and not yes:
        out(f'more than {BIG // (1024 * 1024)} MB: run again with --yes to download')
        return 1
    backend = open_backend(store, settings if settings is not None else load_settings())
    for e in todo:
        dest = cl.cache_path(e, archive)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        part = dest + '.part'
        try:
            backend.get(e['key'], part)
            size, sha = os.path.getsize(part), cl.sha256_file(part)
            if size != e['bytes'] or sha != e['sha256']:
                out(f'{e["file"]}: downloaded {size:,} bytes with sha256 {sha}; the manifest says {e["bytes"]:,} and '
                    f'{e["sha256"]}. Discarded.')
                return 1
            os.replace(part, dest)
        except StoreUnavailable:
            raise
        except Exception as ex:                    # the store's own message can name the bucket: class only
            out(f'{e["file"]}: download failed ({type(ex).__name__})')
            return 1
        finally:
            if os.path.exists(part):
                os.remove(part)
        out(f'{e["file"]}: fetched and verified ({size:,} bytes)')
    return 0


def head(files, archive=ARCHIVE, store=DEFAULT_STORE, settings=None, out=print):
    """Ask the store for each object's size (no download) and compare it with the manifest."""
    backend = open_backend(store, settings if settings is not None else load_settings())
    bad = 0
    for e in _entries(archive, files):
        try:
            n = backend.head(e['key'])
        except StoreUnavailable:
            raise
        except Exception as ex:
            out(f'{e["file"]}: head failed ({type(ex).__name__})')
            bad += 1
            continue
        ok = n == e['bytes']
        out(f'{e["file"]}: {store} has {n:,} bytes; manifest {e["bytes"]:,}: {"match" if ok else "DIFFERENT"}')
        bad += not ok
    return 1 if bad else 0


def put(files, archive=ARCHIVE, store=DEFAULT_STORE, settings=None, out=print):
    """Upload records that are in git or the cache to the store, never replacing an object, then add the store's
    alias to the manifest entry. Needs write access to the store, which nodes do not have yet."""
    doc = cl.load_manifest_doc(archive)
    by_file = {e['file']: e for e in doc['records']}
    backend = open_backend(store, settings if settings is not None else load_settings())
    for e in _entries(archive, files):
        src, _ = cl.find_record(os.path.join(archive, *e['file'].split('/')), archive)   # verified against the manifest
        out(f'{e["file"]}: uploading {e["bytes"]:,} bytes to {store}')
        try:
            backend.put(e['key'], src)
            if backend.head(e['key']) != e['bytes']:
                out(f'{e["file"]}: the store reports another size after upload')
                return 1
        except StoreUnavailable:
            raise
        except Exception as ex:
            out(f'{e["file"]}: upload failed ({type(ex).__name__})')
            return 1
        if store not in by_file[e['file']]['stores']:
            by_file[e['file']]['stores'].append(store)
            cl.write_manifest_doc(archive, doc)
        out(f'{e["file"]}: uploaded; manifest lists {store}. Commit {cl.MANIFEST}.')
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--archive', default=ARCHIVE)
    ap.add_argument('--env-file', default=None, help='private store settings (default ~/.config/pisot/ledger_store.env)')
    sub = ap.add_subparsers(dest='cmd', required=True)
    sub.add_parser('status', help='what the manifest lists and whether each record is here (offline)')
    for name, h in (('fetch', 'download records into the cache'), ('head', 'ask the store for sizes, download nothing'),
                    ('put', 'upload records (needs write access)')):
        p = sub.add_parser(name, help=h)
        p.add_argument('files', nargs='*', help='t<t>/<cell file>')
        p.add_argument('--store', default=DEFAULT_STORE, choices=sorted(BACKENDS))
        if name == 'fetch':
            p.add_argument('--all', action='store_true')
            p.add_argument('--dry-run', action='store_true', help='print sizes, download nothing')
            p.add_argument('--yes', action='store_true', help='allow a download above 200 MB')
    a = ap.parse_args(argv)
    try:
        if a.cmd == 'status':
            return status(a.archive)
        if not a.files and not (a.cmd == 'fetch' and a.all):
            ap.error(f'{a.cmd}: name the cell file(s)' + (' or use --all' if a.cmd == 'fetch' else ''))
        files = a.files or None
        settings = load_settings(a.env_file) if a.cmd != 'fetch' or not a.dry_run else {}
        if a.cmd == 'fetch':
            return fetch(files, a.archive, a.store, settings, a.yes, a.dry_run)
        return (head if a.cmd == 'head' else put)(files, a.archive, a.store, settings)
    except StoreUnavailable as e:
        print(f'ledger store unavailable: {e}', file=sys.stderr)
        return 2
    except (KeyError, ValueError, cl.StoreError) as e:
        print(f'ledger store: {e.args[0] if isinstance(e, KeyError) else e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
