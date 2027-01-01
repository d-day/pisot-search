"""The committed ledger's per-cell files, readable from this folder with the standard library only.

The committed ledger is q_search_results.jsonl plus one gzip file per big cell under ledger/
(cluster/ledger_archive.py writes them). Beside each cell file is a small summary,
`<cell>.compact.json`: the row as watch_status._compact_row keeps it, with the status of every
candidate run-length coded. The dashboard and recertify.py cannot open a cell file (one is
hundreds of MB), so they read these functions; cluster/ledger_archive.py imports them too, so the
format has one definition. A tool that needs full rows uses `archive()` for ledger_archive.iter_rows.

Reference-only files: ledger/reference_only.json lists cell files kept in git for checking later but
not part of the committed ledger (B14.1.5 from test run e1prof-b14-1, decided 2026-12-31). Every
function here except reference_files() leaves them and their summaries out, so nothing counts them,
shows their cell as done or refuses to run it again. The cell's next record is `<cell>.r2.json.gz`
(cell_file() gives the name), so it never collides with the kept file.

Store manifest: ledger/store_manifest.json lists cell records that live in the locked external
store (`ledger-store`, see cluster/ledger_store.py and docs/t14-readiness/certification-problems.md),
each with the SHA-256 of its gzip bytes. A record is read from git when the file is there, otherwise
from a gitignored local cache (ledger_cache/, or $PISOT_LEDGER_CACHE) that `ledger_store.py fetch`
fills. Every read checks the SHA-256 (and the line's `line_sha256`); a missing or wrong record raises
StoreError. Nothing falls back to anything else. Listing functions name manifest records without
opening them, so a machine without the cache still knows which cells are done.
"""
import glob
import gzip
import hashlib
import json
import os
import re
import sys

_NAME = re.compile(r'^([AB])_(\d+)_d([01])_L(\d+)(?:\.r([2-9]|[1-9]\d+))?\.json\.gz$')
COMPACT_SUFFIX = '.compact.json'
REFERENCE_LIST = 'reference_only.json'
REFERENCE_FIELDS = ('file', 'line_sha256', 'date', 'decided_by', 'reason')
MANIFEST = 'store_manifest.json'
CACHE_ENV = 'PISOT_LEDGER_CACHE'
CACHE_NAME = 'ledger_cache'
STORE_ALIASES = ('ledger-store-s3', 'ledger-store-oci')
# What names a stored record. A later change to any of these is forbidden (checks/check_results.py);
# `stores` may only gain aliases, and `origin` is a copy of the record's origin stamp for CI.
MANIFEST_IDENTITY = ('file', 'key', 'bytes', 'sha256', 'line_sha256')


class StoreError(Exception):
    """A manifest record cannot be read: not in git, not in the cache, or its hash is wrong."""


class StoreMissing(StoreError):
    """The record is in the manifest but this machine has no copy (not in git, not fetched)."""


def archive():
    """cluster/ledger_archive.py: iter_rows and the rest (needs the whole repository)."""
    try:
        import ledger_archive
    except ImportError:
        here = os.path.dirname(os.path.abspath(__file__))
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(here)), 'cluster'))
        import ledger_archive
    return ledger_archive


def archive_dir_of(results_path):
    """The ledger/ folder that sits beside a results file, which may not exist."""
    return os.path.join(os.path.dirname(os.path.abspath(results_path)), 'ledger')


def sha256_file(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(chunk), b''):
            h.update(b)
    return h.hexdigest()


def manifest_entries(archive_dir):
    """{path of a manifest cell file: its entry in <archive_dir>/store_manifest.json}, paths as
    os.path.normpath(archive_dir/<file>). No manifest means none. One that cannot be read or has a bad
    entry raises ValueError: a record must never be missing or counted by mistake."""
    path = os.path.join(archive_dir, MANIFEST)
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f'{path} cannot be read ({e!r})')
    if not isinstance(doc, dict) or not isinstance(doc.get('records'), list):
        raise ValueError(f'{path}: needs a "records" list')
    out = {}
    for e in doc['records']:
        if not isinstance(e, dict):
            raise ValueError(f'{path}: every record must be an object')
        rel = e.get('file')
        if not isinstance(rel, str) or key_of_name(rel) is None or rel.count('/') != 1 or not rel.startswith('t'):
            raise ValueError(f'{path}: {rel!r} is not t<t>/<cell file>')
        if (not isinstance(e.get('key'), str) or not e['key'] or not isinstance(e.get('bytes'), int)
                or isinstance(e['bytes'], bool) or e['bytes'] < 1):
            raise ValueError(f'{path}: {rel}: needs a key and a byte size')
        for k in ('sha256', 'line_sha256'):
            if not isinstance(e.get(k), str) or not re.fullmatch(r'[0-9a-f]{64}', e[k]):
                raise ValueError(f'{path}: {rel}: {k} must be 64 lowercase hex digits')
        st = e.get('stores')
        if not isinstance(st, list) or any(a not in STORE_ALIASES for a in st) or len(set(st)) != len(st):
            raise ValueError(f'{path}: {rel}: stores must be a list of {list(STORE_ALIASES)} (empty: not uploaded yet)')
        full = os.path.normpath(os.path.join(archive_dir, rel))
        if full in out:
            raise ValueError(f'{path}: {rel} is listed twice')
        out[full] = e
    return out


MANIFEST_ABOUT = ('Cell records kept in the locked external store (ledger-store) as well as, for now, in git. '
                  'Read through muse-resume/pipeline/committed_ledger.py, which checks sha256 on every read. '
                  'An entry never changes or goes (checks/check_results.py); `stores` only gains aliases. '
                  'Real bucket names are in the operator\'s private settings, not here.')
MANIFEST_STORES = {'ledger-store-s3': 'S3 in us-east-2, Object Lock (governance, 365 days)',
                   'ledger-store-oci': 'Oracle Object Storage, retention rule (365 days)'}


def load_manifest_doc(archive_dir):
    """The manifest as written: {'about', 'stores', 'records'}; a fresh one when there is no file yet."""
    path = os.path.join(archive_dir, MANIFEST)
    if not os.path.exists(path):
        return {'about': MANIFEST_ABOUT, 'stores': dict(MANIFEST_STORES), 'records': []}
    manifest_entries(archive_dir)          # refuses a manifest that is not valid
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def write_manifest_doc(archive_dir, doc):
    """Write the manifest: records sorted by file, indent 1, LF line ends."""
    doc = dict(doc, records=sorted(doc['records'], key=lambda e: e['file']))
    path = os.path.join(archive_dir, MANIFEST)
    tmp = path + '.tmp'
    os.makedirs(archive_dir, exist_ok=True)
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(json.dumps(doc, indent=1) + '\n')
    os.replace(tmp, path)


def cache_dir(archive_dir):
    """Where fetched records live: $PISOT_LEDGER_CACHE, else ledger_cache/ beside the ledger/ folder
    (gitignored). Never inside the archive folder, so no lister mistakes a copy for a git file."""
    return os.environ.get(CACHE_ENV) or os.path.join(os.path.dirname(os.path.abspath(archive_dir)), CACHE_NAME)


def cache_path(entry, archive_dir):
    return os.path.join(cache_dir(archive_dir), *entry['file'].split('/'))


def archive_dir_of_cell_file(path):
    """The ledger/ folder a cell file path (ledger/t<t>/<cell file>) sits under."""
    return os.path.dirname(os.path.dirname(path))


def find_record(path, archive_dir=None, entries=None):
    """(local path to open, manifest entry or None) for a cell file path as the listers give it.
    A file in git is used (and hashed against its entry, if it has one); else the cache file of an
    entry is used (hashed too). Raises StoreError when the record is not available or its hash is wrong,
    FileNotFoundError when it is in neither git nor the manifest."""
    archive_dir = archive_dir or archive_dir_of_cell_file(path)
    ents = manifest_entries(archive_dir) if entries is None else entries
    entry = ents.get(os.path.normpath(path))
    if os.path.exists(path):
        if entry is not None:
            _verify(path, entry, 'the copy in git')
        return path, entry
    if entry is None:
        raise FileNotFoundError(path)
    cached = cache_path(entry, archive_dir)
    if not os.path.exists(cached):
        raise StoreMissing(
            f'{entry["file"]} is in the ledger store manifest ({entry["bytes"]:,} bytes) but not in this checkout or '
            f'in the local cache ({cache_dir(archive_dir)}). Fetch it where the store credentials are: '
            f'python cluster/ledger_store.py fetch {entry["file"]}')
    _verify(cached, entry, 'the cached copy (delete it and fetch again)')
    return cached, entry


def _verify(path, entry, what):
    size = os.path.getsize(path)
    if size != entry['bytes']:
        raise StoreError(f'{entry["file"]}: {what} is {size:,} bytes; the manifest says {entry["bytes"]:,}')
    got = sha256_file(path)
    if got != entry['sha256']:
        raise StoreError(f'{entry["file"]}: {what} has sha256 {got}; the manifest says {entry["sha256"]}')


def read_text(path, archive_dir=None):
    """The one ledger line stored in a cell file, without its newline. The file comes from git or the cache
    (find_record); its SHA-256 must match the manifest when the cell has an entry, and so must the line's."""
    local, entry = find_record(path, archive_dir)
    with gzip.open(local, 'rt', encoding='utf-8', newline='') as f:
        text = f.read()
    text = text[:-1] if text.endswith('\n') else text
    if entry is not None and hashlib.sha256(text.encode('utf-8')).hexdigest() != entry['line_sha256']:
        raise StoreError(f'{entry["file"]}: the ledger line does not match line_sha256 in {MANIFEST}')
    return text


def store_only_files(archive_dir, reference=False, entries=None):
    """Cell file paths (as list_files writes them) of manifest records that are not in git. Reference-only ones
    are left out unless reference=True. Nothing is opened."""
    ents = manifest_entries(archive_dir) if entries is None else entries
    refs = {} if reference else reference_entries(archive_dir)
    return sorted(os.path.join(archive_dir, *e['file'].split('/')) for p, e in ents.items()
                  if not os.path.exists(p) and p not in refs)


def reference_entries(archive_dir):
    """{path of a reference-only cell file: its entry in <archive_dir>/reference_only.json}. No list means
    none. A list that cannot be read raises ValueError: a file must never count by mistake."""
    path = os.path.join(archive_dir, REFERENCE_LIST)
    try:
        with open(path, encoding='utf-8') as f:
            doc = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise ValueError(f'{path} cannot be read ({e!r})')
    out = {}
    for e in doc.get('files', []) if isinstance(doc, dict) else [None]:
        if not isinstance(e, dict) or any(not isinstance(e.get(k), str) or not e[k] for k in REFERENCE_FIELDS):
            raise ValueError(f'{path}: every entry needs ' + ', '.join(REFERENCE_FIELDS))
        rel = e['file']
        if key_of_name(rel) is None or rel.count('/') != 1 or not rel.startswith('t'):
            raise ValueError(f'{path}: {rel!r} is not t<t>/<cell file>')
        out[os.path.normpath(os.path.join(archive_dir, rel))] = e
    return out


def is_reference(path, archive_dir, entries=None):
    """True if `path` is a reference-only cell file, or the summary of one."""
    if path.endswith(COMPACT_SUFFIX):
        path = path[:-len(COMPACT_SUFFIX)] + '.json.gz'
    refs = reference_entries(archive_dir) if entries is None else entries
    return os.path.normpath(path) in refs


def reference_files(archive_dir):
    """The reference-only cell files that exist in git or are in the store manifest (for tools that check or
    compare against them; a manifest one that is not fetched raises StoreError when opened)."""
    ents = manifest_entries(archive_dir)
    return sorted(p for p in reference_entries(archive_dir) if os.path.exists(p) or p in ents)


def summary_of(path):
    """The summary file beside a cell file."""
    return path[:-len('.json.gz')] + COMPACT_SUFFIX


def cell_file(key, archive_dir):
    """Where the committed record of a cell is, or goes: <cell>.json.gz, or <cell>.r2.json.gz (r3, ...) when the
    names before it are reference-only."""
    case, t, delta, L = key
    refs = reference_entries(archive_dir)
    n = 1
    while True:
        p = os.path.join(archive_dir, f't{t}', f'{case}_{t}_d{delta}_L{L}' + (f'.r{n}' if n > 1 else '') + '.json.gz')
        if os.path.normpath(p) not in refs:
            return p
        n += 1


def _with_store_files(files, archive_dir, reference=False):
    """`files` plus the manifest records that are not among them (same cell file never twice)."""
    have = {os.path.normpath(p) for p in files}
    return sorted(files + [p for p in store_only_files(archive_dir, reference) if os.path.normpath(p) not in have])


def archive_files(archive_dir):
    refs = reference_entries(archive_dir)
    return _with_store_files([p for p in glob.glob(os.path.join(archive_dir, 't*', '*.json.gz'))
                              if not is_reference(p, archive_dir, refs)], archive_dir)


def summary_files(archive_dir):
    """Every summary file except those of reference-only cell files (a folder that cannot be read is skipped)."""
    refs = reference_entries(archive_dir)
    return sorted(p for p in glob.glob(os.path.join(archive_dir, 't*', '*' + COMPACT_SUFFIX))
                  if not is_reference(p, archive_dir, refs))


def list_files(archive_dir, suffix='.json.gz', reference=False):
    """archive_files (or the summaries) for a program that must not miss one: glob skips a folder it
    cannot read, this raises. No archive folder at all means no files. Reference-only files are left
    out unless reference=True."""
    refs = {} if reference else reference_entries(archive_dir)
    out = []
    try:
        folders = os.listdir(archive_dir)
    except FileNotFoundError:
        return out
    if suffix == '.json.gz':
        return _with_store_files(_list_folders(archive_dir, folders, suffix, refs), archive_dir, reference)
    return _list_folders(archive_dir, folders, suffix, refs)


def _list_folders(archive_dir, folders, suffix, refs):
    out = []
    for d in (os.path.join(archive_dir, n) for n in folders if n.startswith('t')):
        try:
            out += [os.path.join(d, n) for n in os.listdir(d) if n.endswith(suffix) and not n.startswith('.')
                    and not is_reference(os.path.join(d, n), archive_dir, refs)]
        except NotADirectoryError:
            continue
    return sorted(out)


def key_of_name(name):
    """(case, t, delta, L) a cell file is named for, or None."""
    m = _NAME.match(os.path.basename(name))
    return (m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))) if m else None


def archived_keys(archive_dir):
    """Every archived cell, from file names only (nothing is opened)."""
    return {k for k in map(key_of_name, archive_files(archive_dir)) if k}


def summary_path(key, archive_dir):
    """The summary file of a cell's committed record (cell_file)."""
    return summary_of(cell_file(key, archive_dir))


def encode_compact(cr):
    """A compact row as plain JSON: tuples as lists, the status list run-length coded."""
    doc = {k: v for k, v in cr.items() if not k.startswith('_')}
    held = doc.pop('held', None)
    if held:                           # survivors whose direct test is unresolved (evidence.py)
        doc['held'] = sorted(held)
    found_q = doc.pop('found_q', None)
    if found_q:                        # Q of each solution; a summary from before this has none
        doc['found_q'] = found_q
    raw = cr.get('raw')
    if raw is None:
        doc['raw'] = None
        doc['fp'] = cr['_fp'][1]       # nothing undecided: the fingerprint is final
    else:
        runs = []
        for s in raw:
            if runs and runs[-1][0] == s:
                runs[-1][1] += 1
            else:
                runs.append([s, 1])
        doc['raw'] = runs
    return doc


def decode_compact(doc):
    """The compact row encode_compact was given."""
    cr = dict(doc)
    fp = cr.pop('fp', None)
    if cr.get('raw') is not None:
        cr['raw'] = [s for s, n in cr['raw'] for _ in range(n)]
    elif fp is not None:
        cr['_fp'] = ((), fp)
    cr['und'] = [tuple(x) for x in cr.get('und', [])]
    cr['found'] = [tuple(x) for x in cr.get('found', [])]
    cr['held'] = set(cr.get('held', ()))
    cr.setdefault('found_q', None if cr['found'] else [])      # None: it has solutions and does not name them
    return cr


def read_compact(path):
    with open(path, encoding='utf-8') as f:
        return decode_compact(json.load(f))


def paired_rows(archive_dir):
    """({cell: compact row}, {cell: path of its cell file}), or ValueError unless every cell file has a readable summary of its own cell and
    every summary has its cell file. For a program that must not miss a cell (compact_rows skips)."""
    cells, out, wrong = {}, {}, []
    for p in list_files(archive_dir):
        key = key_of_name(p)
        if key is None or key in cells:
            wrong.append(f'{os.path.basename(p)} is not named for one cell')
        cells[key] = p
    for p in list_files(archive_dir, COMPACT_SUFFIX):
        name = os.path.basename(p)
        try:
            cr = read_compact(p)
            key = cr['case'], cr['t'], cr['delta'], cr['L']
            if not isinstance(cr['n_surv'], int):
                raise ValueError('n_surv is not a number')
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            wrong.append(f'{name} cannot be read ({e!r})')
            continue
        if p != summary_path(key, archive_dir):
            wrong.append(f'{name} is the summary of another cell, {key}')
        elif key not in cells:
            wrong.append(f'{name} has no cell file')
        out[key] = cr
    wrong += [f'{os.path.basename(p)} has no usable summary' for key, p in cells.items() if key not in out]
    if wrong:
        raise ValueError(f'the ledger archive has {len(wrong)} unpaired file(s): ' + '; '.join(wrong[:10])
                         + '. See python3 cluster/ledger_archive.py summarize')
    return out, cells


def compact_rows(archive_dir):
    """The compact row of every archived cell that has a summary file."""
    for p in summary_files(archive_dir):
        try:
            yield read_compact(p)
        except (OSError, ValueError, KeyError, TypeError):
            continue
