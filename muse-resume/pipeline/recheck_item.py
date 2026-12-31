#!/usr/bin/env python3
"""Recheck a folder of saved certificates on many nodes: stage it once, then check one group per item.

A recheck (recheck_run.py) works through a folder one group at a time, and a group (t, case, L, mask:
its certificate files and its claims) is self-contained.  So many nodes can share the folder if each
checks whole groups.  Three steps, each an ordinary job (docs/WORK_LIST_JOBS.md, "Rechecking on many nodes"):

  recheck_item.py stage FOLDER OUT
      On the node that holds FOLDER.  Groups the files exactly as recheck.plan does and writes OUT/manifest.json
      and, for each group, OUT/groups/gNNNNN/ with its files, its claims file and group.json (name, size and
      SHA-256 of every file).  The job's output folder is copied to S3 by the node, as for any program job.

  recheck_item.py make-items --stage JOB [--expect-sha256 H]
      On every node of the recheck job.  Reads manifest.json of the staging job JOB and prints one item per group:
      {"id": "g00000", "payload": {"stage", "gid", "digest", "n", "inputs", "key"}}.  Every node reads the same
      manifest, so every node makes the same list.  H is the inputs_sha256 the folder must have; another folder is refused.

  recheck_item.py ITEM_FILE ITEM_OUT WORKERS
      One item.  Fetches the group's files from the staged copy, checks every size and SHA-256 against group.json
      (and group.json against the item), hands the files to recheck.run (the same function a single-node recheck
      uses) and writes ITEM_OUT/result.json.  The fetched files are removed afterwards.

  recheck_item.py summarise --stage JOB --results FILE [--out FILE]
      Adds the items up into the verdict of recheck_run.verdict: the same function, the same words.  FILE is one node's
      winning_results.jsonl.  The run passed only if every group of the manifest has a complete answer, all of them with
      the same checker, and recheck_run.verdict says so.

A group whose certificates fail makes its item FAIL (exit status 3, its answer kept in ITEM_OUT/result.json and printed as
GROUP FAILED): the runner then retries it, skips it after 3 tries, and the job ends INCOMPLETE, never "passed".  The work-list
runner writes "passed" whenever every item settled, so it cannot tell a failed certificate from a good one; only an item that
fails keeps the job from saying so.  The same holds when the files could not be fetched or did not match, or the checker crashed.
Nothing here decides any mathematics, and nothing counts toward the proof.
"""
import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
import recheck_run  # noqa: E402  (also puts analysis/root_coordinate_cuts on the path)

VERSION = 1
GID_RE = re.compile(r'g\d{5}')
STAGE_RE = re.compile(r'[A-Za-z0-9._-]{1,128}')
NAME_RE = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._-]{0,200}')           # a file of a group: a plain name, never a path
UPLOAD_RE = re.compile(r'(s3://.+)/test-runs/[^/]+/out')
FETCH_TIMEOUT_S = 1800
FETCH_TRIES = 5                                                       # tries of one aws call; the lease is renewed meanwhile
FETCH_WAIT_S = 20                                                     # pause after try k is k times this
UNFINISHED = 3                                                        # the exit status of a program whose check failed
TABLE_LINE = re.compile(r'\s*t=(\d+) ([AB][01]) L=(\d+) excluded: (.*)$')   # the lines recheck.window_report reads
MAX_GROUPS = 2000                                                     # the most items a list holds


class Unreadable(OSError):
    """A staged file could not be fetched, or is not what the manifest says."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _write_json(path, data):
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f)
    os.replace(path + '.tmp', path)


# ---- reading a staged copy -----------------------------------------------------------------------------------------

class Source:
    """Where a staged copy is read from: a folder (the staging node's own output folder, tests), or the S3 copy of the
    staging job's output folder."""

    def __init__(self, folder=None, uri=None, aws='aws', sleep=time.sleep):
        if bool(folder) == bool(uri):
            raise ValueError('a Source is a folder or an S3 folder, not both and not neither')
        self.folder, self.uri, self.aws, self.sleep = folder, (uri or '').rstrip('/'), aws, sleep

    def fetch(self, rel, dest):
        """Copy staged file `rel` ('manifest.json', 'groups/g00000/x.jsonl') to `dest`."""
        if '..' in rel.split('/') or rel.startswith('/'):
            raise Unreadable(f'refused: {rel}')
        os.makedirs(os.path.dirname(dest) or '.', exist_ok=True)
        if self.folder:
            try:
                shutil.copyfile(os.path.join(self.folder, rel), dest)
            except OSError as e:
                raise Unreadable(f'fetching {rel}: {e}')
            return
        why = ''
        for i in range(FETCH_TRIES):            # a short S3 outage must not use up the item's 3 tries
            if i:
                self.sleep(FETCH_WAIT_S * i)
            try:
                p = subprocess.run([self.aws, 's3', 'cp', f'{self.uri}/{rel}', dest, '--only-show-errors'],
                                   capture_output=True, text=True, timeout=FETCH_TIMEOUT_S, check=False)
            except subprocess.TimeoutExpired:
                why = f'took more than {FETCH_TIMEOUT_S} s'
                continue
            except OSError as e:
                raise Unreadable(f'fetching {rel}: {e}')           # no aws program, or a full disk: trying again will not help
            if p.returncode == 0:
                return
            why = f'aws ended with status {p.returncode}: {(p.stderr or "").strip()[-200:]}'
        raise Unreadable(f'fetching {rel}: {why} (after {FETCH_TRIES} tries)')

    def read(self, rel):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'f')
            self.fetch(rel, path)
            with open(path, 'rb') as f:
                return f.read()


def source_for(stage, env=None, folder=None, aws='aws'):
    """The Source of staging job `stage`: `folder` if given (a folder holding its output), else the S3 output folder of
    that job, found next to this job's own (PISOT_TEST_UPLOAD)."""
    if not STAGE_RE.fullmatch(stage or ''):
        raise SystemExit(f'ERROR: --stage {stage!r} is not a job id')
    if folder:
        return Source(folder=folder)
    env = os.environ if env is None else env
    m = UPLOAD_RE.fullmatch(env.get('PISOT_TEST_UPLOAD', '').rstrip('/'))
    if not m:
        raise SystemExit('ERROR: this job copies its output nowhere (PISOT_TEST_UPLOAD), so the staged copy cannot be found; '
                         'use --stage-dir for a folder on this machine')
    return Source(uri=f'{m.group(1)}/test-runs/{stage}/out', aws=aws)


def read_manifest(source):
    try:
        raw = source.read('manifest.json')
        manifest = json.loads(raw)
    except (OSError, ValueError) as e:
        raise SystemExit(f'ERROR: cannot read the manifest of the staged copy: {e}')
    ok = (isinstance(manifest, dict) and manifest.get('version') == VERSION and isinstance(manifest.get('groups'), list)
          and manifest['groups'] and len(manifest['groups']) <= MAX_GROUPS
          and all(isinstance(g, dict) and GID_RE.fullmatch(str(g.get('id'))) and len(str(g.get('digest'))) == 64
                  for g in manifest['groups'])
          and [g['id'] for g in manifest['groups']] == ['g%05d' % i for i in range(len(manifest['groups']))])
    if not ok:
        raise SystemExit(f'ERROR: the manifest is not one this program reads (version {VERSION}, 1 to {MAX_GROUPS} '
                         'groups g00000, g00001, ...)')
    return manifest


# ---- stage ---------------------------------------------------------------------------------------------------------

def stage(folder, out):
    """Write the staged copy of `folder` into `out`.  Returns the manifest."""
    import recheck
    if not os.path.isdir(folder):
        raise SystemExit(f'ERROR: no folder {folder}')
    recheck.certificate_files(folder)               # prints the ignored names; refuses a folder with a subfolder
    with tempfile.TemporaryDirectory() as tmp:
        planned, orphan = recheck.plan(folder, tmp)
        if not planned:
            raise SystemExit(f'ERROR: no certificate files in {folder}')
        if orphan:
            raise SystemExit(f'ERROR: claims without certificate files: {orphan[:5]}')
        if len(planned) > MAX_GROUPS:
            raise SystemExit(f'ERROR: {len(planned)} groups; a list holds at most {MAX_GROUPS} items')
        hashes = recheck_run.input_hashes(folder)
        inputs_sha, _ = recheck_run.inputs_digest(hashes)
        groups = []
        for i, (key, files) in enumerate(planned):
            cell = recheck_run.cell_of(key, files)
            if cell is None:
                raise SystemExit(f'ERROR: cannot tell which cell {os.path.basename(files[0])} belongs to; not guessing')
            gid = 'g%05d' % i
            gdir = os.path.join(out, 'groups', gid)
            os.makedirs(gdir, exist_ok=True)
            names = [os.path.basename(f) for f in files]
            if len(set(names)) != len(names) or not all(NAME_RE.fullmatch(n) for n in names):
                raise SystemExit(f'ERROR: group {key}: file names that are not plain or repeat: {names[:3]}')
            entries = []
            for f, name in zip(files, names):
                target = os.path.join(gdir, name)
                # Made under another name and moved into place: a target left by an earlier staging may be a link to a
                # file the operator kept, and writing into it would change that file.  Replacing it changes only the name.
                part = target + '.part'
                if os.path.lexists(part):
                    os.remove(part)
                try:
                    os.link(f, part)                    # the same bytes, no second copy on the disk
                except OSError:
                    shutil.copyfile(f, part)
                os.replace(part, target)
                if os.path.lexists(part):               # on Linux, replacing a link with another link to the same file does nothing
                    os.remove(part)
                sha = recheck_run.sha256_of(target)
                if f in hashes and hashes[f][1] != sha:          # claims files made for the group are not in the folder
                    raise SystemExit(f'ERROR: {os.path.basename(f)} changed while it was being staged; stage again')
                entries.append({'name': name, 'size': os.path.getsize(target), 'sha256': sha})
            body = json.dumps({'id': gid, 'key': list(key), 'cell': list(cell), 'files': entries},
                              sort_keys=True).encode()
            with open(os.path.join(gdir, 'group.json'), 'wb') as f:
                f.write(body)
            groups.append({'id': gid, 'key': list(key), 'cell': list(cell), 'digest': sha256_bytes(body),
                           'bytes': sum(e['size'] for e in entries)})
    manifest = {'version': VERSION, 'inputs_sha256': inputs_sha, 'checker_sha256': recheck.checker_sha256(),
                'recheck_sha256': recheck_run.sha256_of(recheck.__file__), 'folder': os.path.basename(folder.rstrip('/')),
                'input_files': len(hashes), 'groups': groups}
    _write_json(os.path.join(out, 'manifest.json'), manifest)        # last: a copy without it is not a staged copy
    return manifest


# ---- items ---------------------------------------------------------------------------------------------------------

def make_items(manifest, stage_id, expect=''):
    if expect and expect != manifest['inputs_sha256']:
        raise SystemExit(f'ERROR: the staged folder hashes to {manifest["inputs_sha256"]}, not the expected {expect}')
    n = len(manifest['groups'])
    return [(g['id'], {'stage': stage_id, 'gid': g['id'], 'digest': g['digest'], 'n': n,
                       'inputs': manifest['inputs_sha256'], 'key': '|'.join(str(x) for x in g['key'])[:200]})
            for g in manifest['groups']]


def _fail(item_out, note, **extra):
    _write_json(os.path.join(item_out, 'result.json'), dict({'complete': False, 'note': note[:300]}, **extra))
    print(note[:300], flush=True)
    return 1


def slim_table(lines):
    """The lines of a group's table that recheck.window_report reads.  The rest (level-2 lists, ...) can be long and
    decide nothing in the report, so they are not kept in the item's answer."""
    return [l for l in lines if TABLE_LINE.match(l)]


def run_item(item_file, item_out, source, check=None, checker_sha=None, recheck_sha=None, scratch=None):
    """Check one group.  `check(files)` stands in for recheck.run in tests.  The group is fetched to `scratch` (default: next to
    the item file, outside the folder the node copies to S3).  Returns the exit status."""
    with open(item_file) as f:
        payload = json.load(f)
    os.makedirs(item_out, exist_ok=True)
    gid = payload.get('gid')
    if not (isinstance(gid, str) and GID_RE.fullmatch(gid)):
        return _fail(item_out, f'bad group id {gid!r}')
    here = os.path.dirname(os.path.abspath(item_file))
    for stale in glob.glob(os.path.join(glob.escape(here), f'{gid}.*.in')):      # left by an attempt that was killed
        shutil.rmtree(stale, ignore_errors=True)
    inputs = scratch or os.path.join(here, f'{gid}.{os.getpid()}.in')
    shutil.rmtree(inputs, ignore_errors=True)
    try:
        try:
            body = source.read(f'groups/{gid}/group.json')
            if sha256_bytes(body) != payload.get('digest'):
                return _fail(item_out, f'{gid}/group.json is not the one the list was made from: the staged copy changed')
            group = json.loads(body)
            paths = []
            for e in group['files']:
                name = e['name']
                if not NAME_RE.fullmatch(name):
                    return _fail(item_out, f'{gid}: file name {name!r} is not plain')
                dest = os.path.join(inputs, name)
                source.fetch(f'groups/{gid}/{name}', dest)
                if os.path.getsize(dest) != e['size'] or recheck_run.sha256_of(dest) != e['sha256']:
                    return _fail(item_out, f'{gid}/{name} differs from the staged copy (size or sha256)')
                paths.append(dest)
        except (OSError, ValueError, KeyError, TypeError) as e:
            return _fail(item_out, f'cannot fetch {gid}: {e!r}')
        try:
            if check is None:
                import recheck
                check = recheck.run
                checker_sha = recheck.checker_sha256()
                recheck_sha = recheck_run.sha256_of(recheck.__file__)
            answer = check(paths)
        except SystemExit as e:
            if isinstance(e.code, int) and e.code >= 128:           # the node asked this item to stop (SIGTERM): not a crash
                raise
            return _fail(item_out, f'the checker crashed on {gid}: {e!r}')
        except Exception as e:                                      # the checker crashed: not an answer, run it again
            return _fail(item_out, f'the checker crashed on {gid}: {e!r}')
        answer = {k: v for k, v in answer.items() if k != 'files'}
        answer['table'] = slim_table(answer.get('table') or [])
        record = {'gid': gid, 'digest': payload['digest'], 'key': group['key'], 'cell': group['cell'], 'rc': answer['rc'],
                  'files': len(paths), 'bytes': sum(e['size'] for e in group['files']), 'checker_sha256': checker_sha,
                  'recheck_sha256': recheck_sha, 'inputs': payload.get('inputs'), 'answer': answer}
        summary = f'{gid}: leaves {answer["leaves"]}, claims {answer["claims"]}, leaf claims {answer["qclaims"]}, {answer["sec"]:.1f} s'
        if answer['rc']:           # an answer, but a failure: the item fails, so the job cannot end as "passed"
            _write_json(os.path.join(item_out, 'result.json'), dict(record, complete=False, failed_certificate=True,
                                                                    note=f'GROUP FAILED {gid}: {answer["bad"][:3]}'[:300]))
            print(f'GROUP FAILED {summary}; {answer["bad"][:5]}', flush=True)
            return UNFINISHED
        _write_json(os.path.join(item_out, 'result.json'), dict(record, complete=True))
        print(f'{gid} passed: {summary}', flush=True)
        return 0
    finally:
        shutil.rmtree(inputs, ignore_errors=True)


# ---- the verdict ---------------------------------------------------------------------------------------------------

def read_results(path):
    """{item id: result} from a winning_results.jsonl (one line per item: {"id", "result": {...}}).  An item that appears
    twice with the same result counts once.  One that appears with two different results (the files of two runs joined)
    maps to None: nobody can tell which is right, so summarise treats it as missing.  A line whose result is kept in S3
    (a pointer) has no result here and is not read."""
    out = {}
    with open(path) as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict) and isinstance(r.get('result'), dict) and 'id' in r:
                if r['id'] in out and out[r['id']] != r['result']:
                    out[r['id']] = None
                else:
                    out.setdefault(r['id'], r['result'])
    return out


def summarise(manifest, results, a1_range=None, window_report=None):
    """The verdict of the whole recheck, from the manifest and the items' results.  Uses recheck_run.verdict, so the
    words and the rule for "passed" are those of a single-node recheck.  A group with no complete answer is missing:
    the run is incomplete and has not passed."""
    answers, planned, cells, checkers, rechecks, missing = {}, [], [], set(), set(), []
    for i, g in enumerate(manifest['groups']):
        planned.append((tuple(g['key']), []))
        cells.append(tuple(g['cell']))
        r = results.get(g['id'])
        if not (r and r.get('complete') is True and isinstance(r.get('answer'), dict) and r.get('gid') == g['id']
                and r.get('inputs') == manifest['inputs_sha256'] and r.get('digest') == g['digest']
                and r.get('key') == g['key'] and r.get('cell') == g['cell']
                and r.get('checker_sha256') and r.get('recheck_sha256')):
            missing.append(g['id'])
            continue
        answers[i] = r['answer']
        checkers.add(r['checker_sha256'])
        rechecks.add(r['recheck_sha256'])
    by_cell = {}
    for i, c in enumerate(cells):
        by_cell.setdefault(c, []).append(i)
    finished = {c for c, idx in by_cell.items() if all(i in answers and not answers[i]['rc'] for i in idx)}
    shim = types.SimpleNamespace(result=answers, planned=planned, by_cell=by_cell, finished=finished)
    shim.totals = lambda: recheck_run.Run.totals(shim)
    if a1_range is None:
        import certify2
        import recheck
        a1_range, window_report = certify2.a1_range, recheck.window_report
    one = len(checkers) == 1 and len(rechecks) == 1
    checker = next(iter(checkers)) if len(checkers) == 1 else None
    out = recheck_run.verdict(shim, [], checker or manifest['checker_sha256'], manifest['inputs_sha256'], a1_range,
                              window_report, next(iter(rechecks)) if len(rechecks) == 1 else manifest['recheck_sha256'])
    if not one and answers:
        out['passed'] = False
        out['result'] = 'FAILED or incomplete'
    out.update(missing_groups=missing[:20], missing=len(missing), checkers=sorted(checkers), recheck_sha256s=sorted(rechecks),
               conflicting=sorted(i for i, r in results.items() if r is None)[:20],
               staged_checker_sha256=manifest['checker_sha256'])
    if not out['complete'] or missing:
        out['passed'] = False
        out['result'] = 'FAILED or incomplete'
    return out


# ---- command line --------------------------------------------------------------------------------------------------

def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = argv[0] if argv and argv[0] in ('stage', 'make-items', 'summarise') else None
    if mode == 'stage':
        ap = argparse.ArgumentParser(prog='recheck_item.py stage')
        ap.add_argument('folder')
        ap.add_argument('out')
        a = ap.parse_args(argv[1:])
        m = stage(a.folder, a.out)
        print(f'staged {m["input_files"]} files as {len(m["groups"])} groups; inputs sha256 {m["inputs_sha256"]}', flush=True)
        return 0
    if mode in ('make-items', 'summarise'):
        ap = argparse.ArgumentParser(prog=f'recheck_item.py {mode}')
        ap.add_argument('--stage', required=mode == 'make-items', help='the id of the staging job')
        ap.add_argument('--stage-dir', help='read the staged copy from this folder instead of S3')
        if mode == 'make-items':
            ap.add_argument('--expect-sha256', default='')
        else:
            ap.add_argument('--results', required=True)
            ap.add_argument('--manifest', help='the manifest.json of the staging job, fetched with aws s3 cp')
            ap.add_argument('--out')
        a = ap.parse_args(argv[1:])
        if mode == 'summarise' and a.manifest:
            if os.path.basename(a.manifest) != 'manifest.json':
                raise SystemExit('ERROR: --manifest is the file manifest.json of the staging job')
            source = Source(folder=os.path.dirname(os.path.abspath(a.manifest)))
        elif a.stage:
            source = source_for(a.stage, folder=a.stage_dir)
        else:
            raise SystemExit('ERROR: summarise needs --manifest FILE, or --stage JOB with --stage-dir')
        manifest = read_manifest(source)
        if mode == 'make-items':
            for item_id, payload in make_items(manifest, a.stage, a.expect_sha256):
                print(json.dumps({'id': item_id, 'payload': payload}))
            return 0
        out = summarise(manifest, read_results(a.results))
        text = json.dumps(out, indent=1)
        if a.out:
            _write_json(a.out, out)
        print(text)
        return 0 if out['passed'] else 1
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('item_file')
    ap.add_argument('item_out')
    ap.add_argument('workers', type=int, nargs='?', default=1)      # one group is one process: the node runs items side by side
    a = ap.parse_args(argv)
    with open(a.item_file) as f:
        stage_id = json.load(f).get('stage')
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(128 + signum))     # so that the fetched files are removed
    return run_item(a.item_file, a.item_out, source_for(stage_id, folder=os.environ.get('PISOT_RECHECK_STAGE_DIR')))


if __name__ == '__main__':
    sys.exit(main())
