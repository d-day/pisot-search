#!/usr/bin/env python3
"""The claims step after a sweep: build claim records from the result files of finished sweep runs and check every claim
against the certificates.  One program job on one node (docs/JOBS.md, "Program jobs").

  python3 claims.py OUT --source ID[:PATH] [--source ...] --t T [--t T ...] [--level2]
                        [--engine rust|python] [--check BIN] [--check-sha256 HEX]
                        [--first-wins] [--allow-unclaimed] [--retry-source ID[:PATH] ...] [--sample N] [--seed S] [--only CASE[:L[:MASK]]]
                        [--shard FILE ...] [--windows FILE] [--data DIR] [--s3-base s3://BUCKET/queue/test-runs]
                        [--workers N] [--aws PATH] [--feed DIR]

A sweep (sweep.py) writes certificates and result files and nothing else: its re-check says each certificate is valid, not
that any branch is closed.  This program does the rest, in this order (each step prints `CLAIMS step NAME: ...`):

  pull      every --source into DATA/src/<name>/ on this machine.  A source is a job id (its output in S3,
            <s3-base>/<id>/out/<PATH>, PATH default sweep/cells, copied with `aws s3 sync`, only result and certificate
            files) or a local folder (used as it is, never written to).  DATA is outside OUT, so the certificates are
            never copied back to S3 with the job's output.  The shard file of each job (out/sweep/shard.json) comes too.
  inventory sweep.certificate_inventory over each source on its own, before anything is merged: every result file must
            have exactly the certificate lines it promises (root: "leaves", l2: "records", a won fb_: at least one, a lost
            fb_: none), and no certificate file may lack its result file.  In a sweep-layout source the files counted and
            the files the merge takes must be the same files (a file elsewhere, a name the merge does not know, or a
            linked folder stops the run).  Any problem in any source stops the run.  A source in a sweep's layout
            (cells/<cell>/root|l2|l2_set<k>) is counted as it is; a flat source (for example fin/results) is counted
            through a view of the files the merge takes.  A source's own shard file also lists its cells: each cell of a
            t asked for needs its cell.json (none, or undecided jobs in it: INCOMPLETE; crashed jobs: FAILED).
  merge     one flat folder per t, DATA/flat/t<T>/, of symbolic links (hard links where links cannot be made; never
            copies) to every root_/fb_/l2_ result and certificate file of every source.  Two files of one name with
            different content stop the run, unless --first-wins: then the first source that holds a result file or its
            certificate file owns that name and later copies are left out (listed in the report; their certificates are
            checked on their own, without claims, and a failed one fails the run).  Files of other names
            (claims, tables, logs) are not taken.
  clean     clean_partial.py on each flat folder (removes the links of cut-off certificate files, never their targets),
            then every certificate file must end with a full line.
  inspect   every result file read: one with an `err` stops the run; a result file that says it wrote certificates and
            has no certificate file stops the run; every (case, L, mask) of the windows must have result files of every
            admissible class for every live A_1 (else the mask is NOT FINISHED and the run is INCOMPLETE); a root or retry
            result that excludes an A_1 no window holds alive is RESULTS WITHOUT A CLAIM (INCOMPLETE, or a note with
            --allow-unclaimed); a retry attempt that ended in an error is RETRY ERROR (INCOMPLETE)
            unless a --retry-source (PATH default compare/rust, only fb_*.res.json) re-ran that polynomial set without an error:
            then it is the note RETRY SETTLED: the retry adds no exclusion and its results are not certified (they never exclude
            or claim).  Named lines for
            what needs a closer look: the watch list (WATCH), exclusions with at most one certificate per excluded A_1.
  collect   collect.py (root claims, per t) on the flat folder with the windows (--windows, or built from the root cells of
            the shard files), and with --level2 collect_l2.py (level-2 claims).  Their claim files go into the flat folder
            as claims_root_t<T>.jsonl and claims_l2_t<T>.jsonl, and a copy to OUT/claims/.
  check     every claim against the certificates of its cell.
              rust (default)  rust/certcheck-fast (--check BIN, else built from this checkout with rust/build.sh) in
                              CERTCHECK_MODE=both, pinned to its sha256 when this run starts (and to --check-sha256 if
                              given) and hashed again before every call.  As strict as the sweep's check (sweep.read_certcheck:
                              exit status, one summary line, no failed certificate, no unusable record, no disagreement,
                              no FASTBUG line, every group listed and reported), the sweep's per-group rule (the
                              certificates certcheck counted for each group EQUAL the certificate lines of the group's
                              files, sweep.group_count_problems), and also: as many claims checked as were written,
                              0 uncovered, no CLAIMS WITHOUT CERTIFICATE FILES.
              python          recheck.py, i.e. certify2.py, the checker of record (exact, single core per group, slow), on a
                              SUBSET only: --sample N claims and/or --only CASE[:L[:MASK]].  The run then says SUBSET and is
                              INCOMPLETE, never PASSED, since the other claims were not checked.
  report    OUT/claims_report.json and OUT/claims_report.txt: certificates checked and failed, claims checked and uncovered,
            the claims per (t, case, L, mask) with the A_1 ranges the checker accepted, the cells left alive, every named
            line, and the sha256 of the checker binary, certify2.py, the windows file, collect.py, collect_l2.py,
            clean_partial.py, this file and the commit.

Nothing here says a window is closed.  The verdict line says only how many claims were built from how many result files, how
many were checked and how many were uncovered.  Exit status: 0 PASSED (every claim checked and covered, every certificate
passed, every mask of the windows finished), 3 FAILED (anything wrong), 4 INCOMPLETE (nothing wrong, but masks not finished
or only a subset checked), 75 stopped on request (SIGTERM/SIGINT), 2 bad arguments.  A run starts by deleting the last
run's reports and claim files and by emptying each S3 copy, so started again it does everything again."""
import argparse
import glob
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
CUTS = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
GEN = os.path.join(CUTS, 'gen')
sys.path.insert(0, HERE)
import fin  # noqa: E402
import sweep  # noqa: E402

EXIT_PASSED, EXIT_FAILED, EXIT_INCOMPLETE, EXIT_STOPPED, EXIT_USAGE = 0, 3, 4, 75, 2
CHECK_CRATE = sweep.CHECK_CRATE
CHECK_MODE = sweep.CHECK_MODE
DEFAULT_SUB = 'sweep/cells'
FILE_RE = re.compile(r'^(root|fb|l2)_t(\d+)_(A0|A1|B0|B1)_L(\d+)_m(\d+)_[^/]*\.(res\.json|jsonl|jsonl\.gz)$')
JOB_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$')
RETRY_SUB = 'compare/rust'
# the name of a retry job (the sweep's, ending _w, or the compare suite's push driver, ending _x), without .res.json
JOB_KEY_RE = re.compile(r'^fb_t(\d+)_(A0|A1|B0|B1)_L(\d+)_m(\d+)_c([01])([01])_(-?\d+)(?:_[A-Za-z0-9]+)?$')
UPLOAD_RE = re.compile(r'^(s3://.+/test-runs)/[^/]+/out/?$')
TABLE_RE = re.compile(r'^\s*t=(\d+) ([AB][01]) L=(\d+) excluded: (.*)$')
L2_TABLE_RE = re.compile(r'^\s*t=(\d+) ([AB][01]) L=(\d+) mask=(\d+) A1=(-?\d+): admissible A_2 (-?\d+)\.\.(-?\d+) \(\d+ values\), '
                         r'open A_2: (.*)$')
STEPS = ('pull', 'inventory', 'merge', 'clean', 'inspect', 'collect', 'check', 'report')
STALL_MIN = 10.0
# Branches that need a closer look, whatever the checker says: each is reported by name with every result file that touches it.
WATCH = [dict(t=14, case='A0', L=7, A1=46,
              why='stage 1a excluded it with 1 certificate per class in 0.0 s (root search, c5,c7); a closer look is asked for')]


class ClaimsError(Exception):
    """Stops the run: the reason is the message."""


def say(line):
    print(line, flush=True)


def step_line(name, ok, text):
    say('CLAIMS step %s: %s%s' % (name, '' if ok else 'FAILED: ', text))


def read_json(path):
    with open(path) as f:
        return json.load(f)


def write_json(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(path + '.tmp', path)


def write_text(path, text):
    with open(path + '.tmp', 'w') as f:
        f.write(text)
    os.replace(path + '.tmp', path)


def inside(root, path):
    root, path = os.path.realpath(root), os.path.realpath(path)
    return path == root or path.startswith(root + os.sep)


def certify2():
    return sweep.certify2()


def admissible(case, mask):
    C = certify2()
    return [tuple(c) for c in C.classes(case, mask) if C.rules(case, mask, {}, c) is not None]


def ranges(values):
    vals = sorted(set(values))
    if not vals:
        return []
    return [list(r) for r in sweep.runs(vals)]


def rng_text(values):
    return ','.join('%d' % a if a == b else '%d..%d' % (a, b) for a, b in ranges(values)) or '-'


# ---------------------------------------------------------------- pins

def pins_of(out, check_bin, windows_path):
    import suite
    files = dict(certify2=os.path.join(CUTS, 'certify2.py'), recheck=os.path.join(CUTS, 'recheck.py'),
                 collect=os.path.join(GEN, 'collect.py'), collect_l2=os.path.join(GEN, 'collect_l2.py'),
                 clean_partial=os.path.join(GEN, 'clean_partial.py'), claims=os.path.abspath(__file__))
    p = {k + '_sha256': fin.sha256(v) for k, v in files.items()}
    p['commit'] = suite.commit(out)
    p['check_binary'] = dict(path=check_bin, sha256=fin.sha256(check_bin), crate=CHECK_CRATE, mode=CHECK_MODE) if check_bin else None
    p['windows_sha256'] = fin.sha256(windows_path) if windows_path and os.path.exists(windows_path) else None
    return p


# ---------------------------------------------------------------- pull

def parse_source(spec, default_sub=None):
    """ID[:PATH] for a job's output in S3, or a local folder (an absolute path, or one that exists).
    Returns dict(name, kind 's3' or 'local', job, sub, path)."""
    default_sub = default_sub or DEFAULT_SUB
    if os.path.isabs(spec) or os.path.isdir(spec):
        path = os.path.abspath(spec)
        if not os.path.isdir(path):
            raise ClaimsError('--source %s: no such folder' % spec)
        return dict(name=re.sub(r'[^A-Za-z0-9._-]', '_', path.strip(os.sep)), kind='local', job=None, sub=None, path=path)
    job, _, sub = spec.partition(':')
    sub = (sub or default_sub).strip('/')
    if not JOB_RE.match(job) or '..' in sub.split('/') or not re.fullmatch(r'[A-Za-z0-9._/-]+', sub):
        raise ClaimsError('--source %r: a job id (letters, digits, . _ -) with an optional :PATH inside its out/ folder' % spec)
    return dict(name=job if sub == default_sub and default_sub == DEFAULT_SUB else '%s_%s' % (job, sub.replace('/', '_')), kind='s3', job=job, sub=sub, path=None)


def s3_base(given, env):
    """Where the jobs' outputs are: --s3-base, else the address of this job's own output (PISOT_TEST_UPLOAD, set by the
    program runner: s3://BUCKET/queue/test-runs/<this id>/out) without its last two parts."""
    if given:
        if not given.startswith('s3://'):
            raise ClaimsError('--s3-base must start with s3://')
        return given.rstrip('/')
    m = UPLOAD_RE.match(env.get('PISOT_TEST_UPLOAD') or '')
    if not m:
        raise ClaimsError('no --s3-base and no PISOT_TEST_UPLOAD of the form s3://.../test-runs/<id>/out: cannot tell where the '
                          'sources are')
    return m.group(1)


def free_bytes(path):
    os.makedirs(path, exist_ok=True)
    return shutil.disk_usage(path).free


def s3_size(aws, uri):
    rc, text, _ = fin.run_logged([aws, 's3', 'ls', '--recursive', '--summarize', uri + '/'], dict(os.environ), echo=False)
    m = re.search(r'Total Size:\s*(\d+)', text)
    if rc or not m:
        raise ClaimsError('cannot list %s (exit %s): %s' % (uri, rc, text.strip()[-300:]))
    n = re.search(r'Total Objects:\s*(\d+)', text)
    return int(m.group(1)), int(n.group(1)) if n else None


def source_paths(s, base, data):
    """(S3 address, local folder) of an S3 source"""
    uri = '%s/%s/out/%s' % (base, s['job'], s['sub'])
    dest = os.path.join(data, 'src', s['name'], *s['sub'].split('/')) if s['sub'] == DEFAULT_SUB else os.path.join(data, 'src', s['name'])
    return uri, dest


def folder_bytes(path):
    n = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                n += os.lstat(os.path.join(root, f)).st_size
            except OSError:
                pass
    return n


def preflight(sources, data, base, aws):
    """Before anything is copied: list every S3 source, add the sizes up and stop if the disk cannot hold them all.  The copy of an
    earlier run that is about to be replaced does not count against the disk.  Returns {S3 address: (bytes, objects)}, which the
    copy reuses, so each source is listed once.  (An earlier run died at the sixth source of nine, after pulling 10 GB.)"""
    sizes, total, reclaim = {}, 0, 0
    for s in sources:
        if s['kind'] != 's3':
            continue
        uri, dest = source_paths(s, base, data)
        sizes[uri] = s3_size(aws, uri)
        total += sizes[uri][0]
        reclaim += folder_bytes(dest)
    free = free_bytes(data)
    need = 1.2 * total
    say('CLAIMS preflight: %d S3 sources hold %.2f GB; %.2f GB needed with a 20%% margin; %.1f GB free in %s (+ %.1f GB of earlier copies that are replaced)' % (
        len(sizes), total / 1e9, need / 1e9, free / 1e9, data, reclaim / 1e9))
    if free + reclaim < need:
        raise ClaimsError('not enough disk for the %d S3 sources together: %.1f GB needed, %.1f GB free (+ %.1f GB of earlier copies that are replaced) '
                          'in %s; nothing was copied.  Declare a larger --disk-gb on the job' % (len(sizes), need / 1e9, free / 1e9, reclaim / 1e9, data))
    return sizes


def pull(sources, data, base, aws):
    """Each source into a local folder; returns [(source, folder, shard path or None)]."""
    got = []
    sizes = preflight(sources, data, base, aws)
    for s in sources:
        if s['kind'] == 'local':
            shard = None
            for cand in ('sweep/shard.json', 'shard.json', '../shard.json'):
                p = os.path.normpath(os.path.join(s['path'], cand))
                if os.path.isfile(p):
                    shard = p
                    break
            say('source %s: local folder %s (used as it is); shard file %s' % (s['name'], s['path'], shard or 'none'))
            got.append((s, s['path'], shard))
            continue
        uri, dest = source_paths(s, base, data)
        size, objects = sizes[uri]
        free = free_bytes(data)
        say('source %s: %s holds %d objects, %.2f GB; %.1f GB free in %s' % (s['name'], uri, objects or -1, size / 1e9, free / 1e9, data))
        old_copy = folder_bytes(dest)                    # an earlier copy of this source is replaced below, so it does not count
        if free + old_copy < 1.2 * size:
            raise ClaimsError('not enough disk for %s: %.1f GB needed, %.1f GB free' % (uri, 1.2 * size / 1e9, free / 1e9))
        shutil.rmtree(dest, ignore_errors=True)         # an earlier copy may hold files that are gone from S3 now
        if os.path.lexists(dest):
            raise ClaimsError('%s cannot be emptied' % dest)
        os.makedirs(dest, exist_ok=True)
        t0 = time.time()
        rc, text, _ = fin.run_logged([aws, 's3', 'sync', uri, dest, '--only-show-errors', '--no-progress', '--exclude', '*',
                                      '--include', '*.res.json', '--include', '*.jsonl', '--include', '*.jsonl.gz',
                                      '--include', '*/cell.json'], dict(os.environ))
        if rc:
            raise ClaimsError('aws s3 sync %s exit %d: %s' % (uri, rc, text.strip()[-300:]))
        shard = None
        if s['sub'] == DEFAULT_SUB:
            shard = os.path.join(data, 'src', s['name'] + '.shard.json')
            rc, text, _ = fin.run_logged([aws, 's3', 'cp', '%s/%s/out/sweep/shard.json' % (base, s['job']), shard, '--only-show-errors'],
                                         dict(os.environ), echo=False)
            if rc:
                raise ClaimsError('the shard file of %s cannot be fetched (exit %d): %s' % (s['job'], rc, text.strip()[-300:]))
        say('source %s: copied to %s in %.0f s' % (s['name'], dest, time.time() - t0))
        got.append((s, dest, shard))
    return got


# ---------------------------------------------------------------- retry sources

def job_key(name):
    """(t, case, L, mask, (c0, c1), A_1) of a retry job's file name (with or without .res.json), or None."""
    m = JOB_KEY_RE.match(name[:-len('.res.json')] if name.endswith('.res.json') else name)
    if not m:
        return None
    return int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4)), (int(m.group(5)), int(m.group(6))), int(m.group(7))


def set_key(x):
    """A polynomial set as the sorted tuple of its group names; x is a list of names or 'c5,c7' text."""
    names = x.split(',') if isinstance(x, str) else list(x)
    return tuple(sorted(str(n) for n in names if n))


def is_error(status):
    return str(status).startswith('error')


def error_sets(log):
    """The sets of a retry log (a list of [set, status, ...]) whose attempt ended in an error."""
    return [set_key(x[0]) for x in (log or []) if isinstance(x, (list, tuple)) and len(x) > 1 and is_error(x[1])]


class RetryIndex:
    """What the --retry-source folders say about retry jobs: {job key: {set: 'ok' or 'error'}}.  A set counts as settled when some
    retry attempt on it ended without an error.  A retry source can only settle an attempt that ended in an error: it never excludes
    anything and no claim is built from it."""

    def __init__(self):
        self.sets = {}
        self.used = set()
        self.seen = set()
        self.files = {}

    def add(self, key, log, source):
        self.files[source] = self.files.get(source, 0) + 1
        for x in log:
            if isinstance(x, (list, tuple)) and len(x) > 1:
                st = 'error' if is_error(x[1]) else ('ok' if str(x[1]) == 'survives' else 'other')
                cur = self.sets.setdefault(key, {})
                if cur.get(set_key(x[0])) != 'ok':
                    cur[set_key(x[0])] = st

    def settles(self, key, errors):
        """True if the job has errors and every one of those sets was re-run without error by a retry source."""
        if not errors or key is None:
            return False
        self.seen.add(key)
        got = self.sets.get(key, {})
        if all(got.get(e) == 'ok' for e in errors):
            self.used.add(key)
            return True
        return False

    def unmatched(self):
        """Retry jobs that no retry error of the sources asked about."""
        return sorted(set(self.sets) - self.seen)


def retry_log_problem(log):
    """Why a retry log cannot be used, or None.  Every attempt must be [set, status, ...] with the status `survives` or an error
    (a retry file that excluded something has `won`, and is refused elsewhere), and one set must not say both."""
    outcome = {}
    for x in log:
        if not (isinstance(x, (list, tuple)) and len(x) > 1 and isinstance(x[1], str)):
            return 'an attempt of its log is not [set, status, ...]'
        if not (is_error(x[1]) or x[1] == 'survives'):
            return 'an attempt has the status %r, which is neither survives nor an error' % x[1][:40]
        got = outcome.setdefault(set_key(x[0]), set())
        got.add('error' if is_error(x[1]) else 'ok')
        if len(got) > 1:
            return 'the set %s says both survives and an error' % ','.join(set_key(x[0]))
    return None


def pull_retry(sources, data, base, aws):
    """Each retry source into a local folder (only fb_*.res.json); returns [(source, folder)]."""
    got = []
    for s in sources:
        if s['kind'] == 'local':
            say('retry source %s: local folder %s (used as it is)' % (s['name'], s['path']))
            got.append((s, s['path']))
            continue
        uri = '%s/%s/out/%s' % (base, s['job'], s['sub'])
        dest = os.path.join(data, 'retry', s['name'])
        shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest, exist_ok=True)
        rc, text, _ = fin.run_logged([aws, 's3', 'sync', uri, dest, '--only-show-errors', '--no-progress', '--exclude', '*',
                                      '--include', 'fb_*.res.json'], dict(os.environ))
        if rc:
            raise ClaimsError('aws s3 sync %s exit %d: %s' % (uri, rc, text.strip()[-300:]))
        say('retry source %s: %d retry result files copied from %s' % (s['name'], len(glob.glob(os.path.join(dest, 'fb_*.res.json'))), uri))
        got.append((s, dest))
    return got


def load_retry(got):
    """(RetryIndex, problems).  A retry source holds retry result files (fb_*.res.json); one that excludes anything or records an
    error of its own is refused: its certificate is not checked here, so it cannot be used."""
    idx, problems = RetryIndex(), []
    for s, folder in got:
        found = sorted(glob.glob(os.path.join(folder, 'fb_*.res.json')))
        if not found:
            problems.append('RETRY SOURCE WITHOUT RETRY FILES: %s has no fb_*.res.json in %s (a wrong path, or one folder level too high?)' % (s['name'], folder))
        for p in found:
            name = os.path.basename(p)
            key = job_key(name)
            if key is None:
                problems.append('retry source %s: %s is not the name of a retry result file' % (s['name'], name))
                continue
            try:
                r = read_json(p)
            except (OSError, ValueError) as ex:
                problems.append('retry source %s: %s cannot be read (%r)' % (s['name'], name, ex))
                continue
            if not isinstance(r, dict) or not isinstance(r.get('log'), list):
                problems.append('retry source %s: %s is not a retry result (no log)' % (s['name'], name))
                continue
            if r.get('t', key[0]) != key[0] or (r.get('case'), r.get('L'), r.get('mask'), tuple(r.get('cls') or ()), r.get('A1')) != key[1:]:
                problems.append('retry source %s: %s says another job than its name' % (s['name'], name))
                continue
            if r.get('won') is not None or r.get('err'):
                problems.append('RETRY SOURCE WITH AN EXCLUSION OR AN ERROR: %s of %s has %s; a retry source cannot carry a certificate '
                                '(it is not checked here), so it is refused' % (name, s['name'], 'an exclusion' if r.get('won') is not None else 'err'))
                continue
            odd = retry_log_problem(r['log'])
            if odd:
                problems.append('RETRY SOURCE FILE REFUSED: %s of %s: %s' % (name, s['name'], odd))
                continue
            idx.add(key, r['log'], s['name'])
    return idx, problems


# ---------------------------------------------------------------- inventory

def cells_folder(source, folder):
    """The cells/ folder of a source in a sweep's layout, or None for a flat source."""
    if source['kind'] == 's3':
        return folder if source['sub'] == DEFAULT_SUB else None
    for cand in (os.path.join(folder, 'sweep', 'cells'), os.path.join(folder, 'cells')):
        if os.path.isdir(cand):
            return cand
    return None


def source_inventory(source, folder, data):
    """sweep.certificate_inventory over one source, through DATA/inv/<name>/sweep/cells: a link to the source's cells/
    folder (everything in it is counted, as the sweep's own check counts it), or for a flat source a view of links to the
    files the merge takes, in one folder per source folder.  Returns the inventory."""
    top = os.path.join(data, 'inv', source['name'])
    shutil.rmtree(top, ignore_errors=True)
    if os.path.lexists(top):
        raise ClaimsError('%s cannot be emptied' % top)
    os.makedirs(os.path.join(top, 'sweep'))
    cells = cells_folder(source, folder)
    if cells:
        os.symlink(os.path.abspath(cells), os.path.join(top, 'sweep', 'cells'))
    else:
        files, _skipped = source_files(folder)
        for name, path in files:
            rel = os.path.relpath(os.path.dirname(path), folder)
            d = os.path.join(top, 'sweep', 'cells', 'flat_' + ('top' if rel == '.' else rel.replace(os.sep, '__')), 'root')
            os.makedirs(d, exist_ok=True)
            link(path, os.path.join(d, name))
    inv = sweep.certificate_inventory(top)
    if not inv['folders']:
        inv['problems'].append('source %s: no result or certificate file at all' % source['name'])
    if cells:
        # the files counted above and the files the merge takes must be the same files: the count looks at cells/<cell>/root,
        # l2 and l2_set<k> only (and follows a linked folder), the merge walks everything under the source (and no linked folder)
        counted = set()
        for rel in inv['folders']:
            d = os.path.realpath(os.path.join(top, 'sweep', rel))
            counted.update(os.path.realpath(os.path.join(d, n)) for n in os.listdir(d)
                           if n.endswith(sweep.RESULT_SUFFIX) or n.endswith(sweep.CERT_SUFFIXES))
        merged = {os.path.realpath(p) for _n, p in source_files(folder)[0]}
        uncounted, untaken = sorted(merged - counted), sorted(counted - merged)
        if uncounted:
            inv['problems'].append('source %s: %d result or certificate files lie outside the folders where the per-file count does not look '
                                   '(cells/<cell>/root, l2 and l2_set<k>), so the merge would take them uncounted (first: %s)' % (
                                       source['name'], len(uncounted), ', '.join(uncounted[:3])))
        if untaken:
            inv['problems'].append('source %s: %d result or certificate files are counted but the merge would not take them '
                                   '(a name that is not root_/fb_/l2_t<T>_<case>_L<L>_m<mask>_..., or a linked folder) (first: %s)' % (
                                       source['name'], len(untaken), ', '.join(untaken[:3])))
    return inv


# ---------------------------------------------------------------- merge

def source_files(folder):
    """(name, path) of every result and certificate file under folder (a sweep's cells/ layout, or a flat folder), and the
    number of other files skipped.  A level-2 folder of a later polynomial set (l2_set<k>) is refused: the driver gives every
    set the same file names, so its files cannot share a flat folder with the first set's."""
    found, skipped = [], 0
    for root, dirs, files in os.walk(folder):
        dirs.sort()
        if re.fullmatch(r'l2_set\d+', os.path.basename(root)) and any(FILE_RE.match(f) for f in files):
            raise ClaimsError('%s: level-2 results of a later polynomial set; their names repeat the first set\'s, so they cannot be '
                              'merged into one folder: refused, nothing was checked' % root)
        for f in sorted(files):
            if FILE_RE.match(f):
                found.append((f, os.path.join(root, f)))
            else:
                skipped += 1
    return found, skipped


def same_content(a, b):
    if os.path.realpath(a) == os.path.realpath(b):
        return True
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    return fin.sha256(a) == fin.sha256(b)


def link(src, dst):
    try:
        os.symlink(os.path.abspath(src), dst)
    except OSError:
        try:
            os.link(src, dst)
        except OSError as ex:
            raise ClaimsError('cannot link %s to %s (no copy is made): %r' % (src, dst, ex))


def stem_of(fname):
    """The file name without its ending: a result file and its certificate file share one stem."""
    return re.sub(r'\.(res\.json|jsonl\.gz|jsonl)$', '', fname)


def merge(folders, flat_root, ts, first_wins=False):
    """One flat folder of links per t.  Returns ({t: folder}, stats).

    Two files of one name with different content stop the run, unless first_wins: then the first source that holds
    a stem (a result file and its certificate files) owns it, every file of that stem in a later source is left out
    (also one the owner lacks, so a result file is never paired with the other run's certificates), and each is listed
    in stats['overridden']."""
    shutil.rmtree(flat_root, ignore_errors=True)
    if os.path.lexists(flat_root):
        raise ClaimsError('%s cannot be emptied' % flat_root)
    plan = {t: {} for t in ts}
    owner = {}
    cert_of = {}            # (t, stem) -> (file name, source) of the certificate file, to see a .jsonl against a .jsonl.gz
    stats = dict(files=0, duplicates=0, other_t=0, skipped=0, overridden=[])
    for name, folder in folders:
        files, skipped = source_files(folder)
        stats['skipped'] += skipped
        for fname, path in files:
            t = int(FILE_RE.match(fname).group(2))
            if t not in plan:
                stats['other_t'] += 1
                continue
            have = plan[t].get(fname)
            if first_wins:
                who = owner.setdefault((t, stem_of(fname)), name)
                if who != name:
                    if have and same_content(have[1], path):
                        stats['duplicates'] += 1
                    else:
                        stats['overridden'].append(dict(file=fname, kept=who, left_out=name, path=path))
                    continue
            if fname.endswith(('.jsonl', '.jsonl.gz')):
                key = (t, stem_of(fname))
                other = cert_of.setdefault(key, (fname, name))
                if other[0] != fname:
                    raise ClaimsError('two certificate files for one result: %s (source %s) and %s (source %s); refused, nothing was checked' % (
                        other[0], other[1], fname, name))
            if have:
                if not same_content(have[1], path):
                    raise ClaimsError('two different files named %s: %s (source %s) and %s (source %s); refused, nothing was checked' % (
                        fname, have[1], have[0], path, name))
                stats['duplicates'] += 1
                continue
            plan[t][fname] = (name, path)
    out = {}
    for t, files in sorted(plan.items()):
        d = os.path.join(flat_root, 't%d' % t)
        os.makedirs(d)
        for fname, (_n, path) in sorted(files.items()):
            link(path, os.path.join(d, fname))
        stats['files'] += len(files)
        out[t] = d
    return out, stats


def left_out_folders(overridden, root):
    """{source: {t: folder}}: links to the files --first-wins left out, one folder per source and t (two sources may leave out
    files of one name)."""
    shutil.rmtree(root, ignore_errors=True)
    out = {}
    for o in overridden:
        t = int(FILE_RE.match(o['file']).group(2))
        d = os.path.join(root, o['left_out'], 't%d' % t)
        os.makedirs(d, exist_ok=True)
        link(o['path'], os.path.join(d, o['file']))
        out.setdefault(o['left_out'], {})[t] = d
    return out


def check_left_out(folders, binpath, pin, workers):
    """The certificates of the files --first-wins left out, through the same checker (certificates only, no claim).  Returns
    ({source: dict(certificates, failed)}, problems).  A folder with no certificate file is not run."""
    done, problems = {}, []
    for source, per_t in sorted(folders.items()):
        for t, d in sorted(per_t.items()):
            if not any(n.endswith(('.jsonl', '.jsonl.gz')) for n in os.listdir(d)):
                continue
            facts, probs, _root, _l2 = check_rust(d, binpath, pin, workers, need_claims=False)
            got = done.setdefault(source, dict(certificates=0, failed=0))
            got['certificates'] += int(facts.get('certificates') or 0)
            got['failed'] += int(facts.get('failed') or 0)
            problems += ['left-out copies of source %s, t=%d: %s' % (source, t, p) for p in probs]
    return done, problems


# ---------------------------------------------------------------- clean

def clean(folder):
    rc, text, _ = fin.run_logged([sys.executable, os.path.join(GEN, 'clean_partial.py'), folder], dict(os.environ), echo=False)
    if rc:
        raise ClaimsError('clean_partial.py exit %d on %s: %s' % (rc, folder, text.strip()[-300:]))
    removed = [l.split('removed cut-off file ', 1)[1].strip() for l in text.splitlines() if l.startswith('removed cut-off file ')]
    return removed


def cut_off(folder):
    """Certificate files whose last byte is not a line end (gzip files are not opened here)."""
    bad = []
    for p in sorted(glob.glob(os.path.join(folder, '*.jsonl'))):
        size = os.path.getsize(p)
        if size == 0:
            continue
        with open(p, 'rb') as f:
            f.seek(size - 1)
            if f.read(1) != b'\n':
                bad.append(os.path.basename(p))
    return bad


# ---------------------------------------------------------------- windows

def windows_from_shards(shards, ts):
    """The windows collect.py needs, from the root cells of the shard files: {key: {lo, hi, alive: {mask: [A_1]}}}."""
    C = certify2()
    win = {}
    for path in shards:
        try:
            _doc, cells = sweep.load_shard(path)
        except sweep.ShardError as ex:
            raise ClaimsError('the shard file %s is refused: %s' % (path, ex))
        for c in cells:
            if c['level'] != 'root' or c['t'] not in ts:
                continue
            key = 't=%d %s L=%d' % (c['t'], c['case'], c['L'])
            lo, hi = C.a1_range(c['t'], c['case'], c['L'])
            w = win.setdefault(key, dict(lo=lo, hi=hi, alive={}))
            for m in c['masks']:
                w['alive'][str(m)] = sorted(set(w['alive'].get(str(m), [])) | set(c['A1']))
    return win


def level2_cells(shards, ts):
    out = []
    for path in shards:
        try:
            _doc, cells = sweep.load_shard(path)
        except sweep.ShardError as ex:
            raise ClaimsError('the shard file %s is refused: %s' % (path, ex))
        out += [c for c in cells if c['level'] == 'level2' and c['t'] in ts]
    return out


def unfinished_cells(source, folder, shard, ts, retry=None):
    """(problems, incomplete) for the cells of a source's own shard file: each cell of a t asked for must have its cell.json
    (the sweep writes it when the cell is done), with no crashed job; undecided jobs (node limit, retry error) leave the
    cell not finished.  The search of a cell with no cell.json may not have run to the end.
    An undecided job whose only trouble is a retry error that a retry source re-ran without error is a note, not INCOMPLETE.
    Returns (problems, incomplete, notes)."""
    if not shard:
        return [], [], []
    try:
        _doc, shard_cells = sweep.load_shard(shard)
    except sweep.ShardError as ex:
        raise ClaimsError('the shard file %s is refused: %s' % (shard, ex))
    mine = [c for c in shard_cells if c['t'] in ts]
    cells = cells_folder(source, folder)
    if not cells and any(os.path.isdir(os.path.join(folder, c['id'])) for c in shard_cells):
        cells = folder                  # the source is the cells/ folder itself, its shard file lies beside it
    if not cells:
        return [], (['SHARD CELLS NOT FOUND source %s: its shard file %s lists %d cells of the t asked for, and none of their folders '
                     'is in %s, so no cell.json can be checked' % (source['name'], shard, len(mine), folder)] if mine else []), []
    problems, incomplete, notes = [], [], []
    for c in mine:
        marker = os.path.join(cells, c['id'], 'cell.json')
        if not os.path.isfile(marker):
            incomplete.append('CELL NOT FINISHED source %s cell %s: it has no cell.json, so the search of it did not run to the end' % (
                source['name'], c['id']))
            continue
        try:
            doc = read_json(marker)
        except (OSError, ValueError) as ex:
            problems.append('source %s cell %s: its cell.json cannot be read (%r)' % (source['name'], c['id'], ex))
            continue
        if not isinstance(doc, dict) or not isinstance(doc.get('crashed'), list) or not isinstance(doc.get('undecided'), list) \
                or doc.get('cell') != c['id']:
            problems.append('source %s cell %s: its cell.json is not the sweep\'s record of this cell (it needs "cell": the id, and the lists '
                            '"crashed" and "undecided")' % (source['name'], c['id']))
            continue
        if doc.get('crashed'):
            problems.append('CELL WITH CRASHED JOBS source %s cell %s: %d jobs ended with an error, e.g. %s' % (
                source['name'], c['id'], len(doc['crashed']), doc['crashed'][0]))
        left = [u for u in doc.get('undecided') or [] if not (retry and undecided_is_settled(u, retry))]
        if len(left) < len(doc.get('undecided') or []):
            notes.append('RETRY SETTLED source %s cell %s: %d of %d undecided jobs had only retry errors that a --retry-source re-ran without '
                         'error; the retry adds no exclusion, and its results are not certified' % (
                             source['name'], c['id'], len(doc['undecided']) - len(left), len(doc['undecided'])))
        if left:
            incomplete.append('CELL WITH UNDECIDED JOBS source %s cell %s: %d jobs decided nothing (node limit or retry error), e.g. %s' % (
                source['name'], c['id'], len(left), json.dumps(left[0], sort_keys=True)[:160]))
    return problems, incomplete, notes


def undecided_is_settled(entry, retry):
    """True for an undecided job of cell.json that is a retry error (why "retry error") whose every error attempt was re-run by a
    retry source without an error."""
    if not isinstance(entry, dict) or entry.get('why') != 'retry error' or not isinstance(entry.get('attempts'), list):
        return False
    errors = [set_key(x[0]) for x in entry['attempts'] if isinstance(x, (list, tuple)) and len(x) > 1 and is_error(x[1])]
    return retry.settles(job_key(str(entry.get('job') or '')), errors)


# ---------------------------------------------------------------- inspect

def load_results(folder):
    """Every result file of a flat folder: dicts with kind, name, t, and the file's own fields."""
    res = []
    for p in sorted(glob.glob(os.path.join(folder, '*.res.json'))):
        name = os.path.basename(p)
        m = FILE_RE.match(name)
        try:
            r = read_json(p)
        except (OSError, ValueError) as ex:
            raise ClaimsError('the result file %s cannot be read: %r' % (name, ex))
        if not isinstance(r, dict):
            raise ClaimsError('the result file %s is not a JSON object' % name)
        r = dict(r, _kind=m.group(1), _name=name, _t=int(m.group(2)), _cert=name[:-len('.res.json')] + '.jsonl')
        res.append(r)
    return res


def certificates_promised(r):
    if r['_kind'] == 'root':
        return int(r.get('leaves') or 0)
    if r['_kind'] == 'fb':
        return int(r.get('won') is not None)
    return int(bool(r.get('excluded')))


def inspect(folder, results, windows, t, retry=None):
    """(problems, incomplete, notes, extra) for one t.  problems stop the run; incomplete makes it INCOMPLETE."""
    problems, incomplete, notes = [], [], []
    errs = [r['_name'] for r in results if r.get('err')]
    if errs:
        problems.append('%d result files record an error (err), e.g. %s: refused, as the brief asks (fail closed)' % (len(errs), ', '.join(errs[:3])))
    unsure = []         # a root file whose range holds an A_1 that is an error survivor, or is in neither list: undecided, stays alive
    won = {(r['case'], int(r['L']), int(r['mask']), tuple(r['cls']), int(r['A1'])) for r in results if r['_kind'] == 'fb' and r.get('won') is not None}
    for r in results:
        if r['_kind'] != 'root' or r.get('err'):
            continue
        surv = r.get('survivors') if isinstance(r.get('survivors'), dict) else {}
        listed = {int(a) for a in r.get('excluded') or []} | {int(a) for a in surv}
        open_ = {int(a) for a, w in surv.items() if isinstance(w, dict) and str(w.get('status', '')).startswith('error')} | \
            {a for a in range(int(r['lo']), int(r['hi']) + 1) if a not in listed}
        # an A_1 that a retry file of the same class excluded (with a certificate) is decided
        if any((r['case'], int(r['L']), int(r['mask']), tuple(r['cls']), a) not in won for a in open_):
            unsure.append(r['_name'])
    if unsure:
        incomplete.append('UNDECIDED A_1 t=%d: %d root files have an A_1 that is an error survivor or is in neither the excluded nor the survivors '
                          'list (first: %s); collect.py keeps these A_1 alive' % (t, len(unsure), ', '.join(unsure[:3])))
    retry_err, retry_settled = [], []
    for r in results:
        errors = error_sets(r.get('log')) if r['_kind'] == 'fb' else []
        if errors:
            (retry_settled if retry and retry.settles(job_key(r['_name']), errors) else retry_err).append(r['_name'])
    if retry_settled:
        notes.append('RETRY SETTLED t=%d: %d retry files had error attempts that a --retry-source re-ran without error (first: %s); the retry '
                     'adds no exclusion, and its results are not certified' % (t, len(retry_settled), ', '.join(retry_settled[:3])))
    if retry_err:
        incomplete.append('RETRY ERROR t=%d: %d retry files have an attempt that ended in an error, which the sweep counts as undecided '
                          '(first: %s)' % (t, len(retry_err), ', '.join(retry_err[:3])))
    missing = [r['_name'] for r in results if certificates_promised(r) and not (
        os.path.exists(os.path.join(folder, r['_cert'])) or os.path.exists(os.path.join(folder, r['_cert'] + '.gz')))]
    if missing:
        problems.append('%d result files say they wrote certificates, and their certificate file is missing, e.g. %s' % (
            len(missing), ', '.join(missing[:3])))
    # every live A_1 of every mask of the windows: result files of every admissible class
    tried = {}
    for r in results:
        if r['_kind'] == 'root':
            k = (r['case'], int(r['L']), int(r['mask']), tuple(r['cls']))
            tried.setdefault(k, set()).update(range(int(r['lo']), int(r['hi']) + 1))
    for key, w in sorted(windows.items()):
        tt, case, Ltxt = key.split()
        if tt != 't=%d' % t:
            continue
        L = int(Ltxt[2:])
        for mask, alive in sorted(w['alive'].items(), key=lambda kv: int(kv[0])):
            mask = int(mask)
            gaps = {}
            for c in admissible(case, mask):
                left = sorted(set(alive) - tried.get((case, L, mask, c), set()))
                if left:
                    gaps['%d%d' % c] = rng_text(left)
            if gaps:
                incomplete.append('NOT FINISHED t=%d %s L=%d mask=%d: no root result for class(es) %s; collect.py keeps these A_1 alive' % (
                    t, case, L, mask, '; '.join('%s at A_1 %s' % kv for kv in sorted(gaps.items()))))
    outside = []            # root and retry results that exclude an A_1 no window holds alive: no claim can cover that A_1
    for r in results:
        if r['_kind'] == 'root':
            ex = [int(a) for a in r.get('excluded') or []]
        elif r['_kind'] == 'fb' and r.get('won') is not None:
            ex = [int(r['A1'])]
        else:
            continue
        alive = set(windows.get('t=%d %s L=%d' % (t, r['case'], int(r['L'])), {}).get('alive', {}).get(str(int(r['mask'])), []))
        gone = sorted(a for a in ex if a not in alive)
        if gone:
            outside.append(dict(file=r['_name'], case=r['case'], L=int(r['L']), mask=int(r['mask']), A1=rng_text(gone)))
    thin = []
    for r in results:
        if r['_kind'] == 'root' and r.get('excluded') and int(r.get('leaves') or 0) <= len(r['excluded']):
            thin.append(dict(file=r['_name'], t=r['_t'], case=r['case'], L=r['L'], mask=r['mask'], cls='%d%d' % tuple(r['cls']),
                             excluded=rng_text(r['excluded']), leaves=int(r.get('leaves') or 0), sec=r.get('sec')))
    if thin:
        notes.append('THIN EXCLUSIONS t=%d: %d root jobs excluded A_1 values with at most one certificate per excluded A_1 '
                     '(see thin_exclusions in claims_report.json); the checker decides whether they hold' % (t, len(thin)))
    watch = []
    for w in WATCH:
        if w['t'] != t:
            continue
        hits = [dict(file=r['_name'], kind=r['_kind'], mask=r.get('mask'), cls=r.get('cls'), lo=r.get('lo'), hi=r.get('hi'),
                     excluded=w['A1'] in (r.get('excluded') or []) or (r['_kind'] == 'fb' and r.get('won') is not None),
                     leaves=r.get('leaves'), sec=r.get('sec'), groups=r.get('groups'), err=r.get('err'))
                for r in results if r.get('case') == w['case'] and int(r.get('L', -1)) == w['L'] and (
                    (r['_kind'] == 'root' and int(r['lo']) <= w['A1'] <= int(r['hi'])) or
                    (r['_kind'] in ('fb', 'l2') and int(r.get('A1', -10 ** 9)) == w['A1']))]
        watch.append(dict(w, result_files=hits))
        notes.append('WATCH t=%d %s L=%d A_1=%d: %s. %d result files touch it: %s' % (
            t, w['case'], w['L'], w['A1'], w['why'], len(hits),
            '; '.join('%s excluded=%s leaves=%s sec=%s' % (h['file'], h['excluded'], h['leaves'], h['sec']) for h in hits[:8]) or
            'none in these results'))
    return problems, incomplete, notes, dict(thin_exclusions=thin, watch=watch, errors=errs, missing_certificate_files=missing, retry_settled=retry_settled,
                                             outside_windows=outside)


def level2_preflight(cells, results, t):
    """For collect_l2.py: every level-2 cell needs its l2 result files, and root result files of every admissible class for
    its A_1 (collect_l2.py learns from them which classes survive level 1; without them it builds no claim, silently)."""
    incomplete = []
    roots, l2 = {}, set()
    for r in results:
        if r['_kind'] == 'root':
            roots.setdefault((r['case'], int(r['L']), int(r['mask']), tuple(r['cls'])), set()).update(range(int(r['lo']), int(r['hi']) + 1))
        elif r['_kind'] == 'l2':
            l2.add((r['case'], int(r['L']), int(r['mask']), tuple(r['cls']), int(r['A1'])))
    for c in cells:
        if c['t'] != t:
            continue
        classes = [tuple(x) for x in (c['classes'] or admissible(c['case'], c['mask']))]
        no_root = sorted({a for a in c['A1'] for k in admissible(c['case'], c['mask'])
                          if a not in roots.get((c['case'], c['L'], c['mask'], k), set())})
        if no_root:
            incomplete.append('LEVEL-2 CELL WITHOUT ROOT RESULTS t=%d %s L=%d mask=%d A_1 %s: collect_l2.py cannot tell which classes '
                              'survive level 1, so it builds no level-2 claim there; add the root results of that search as a source' % (
                                  t, c['case'], c['L'], c['mask'], rng_text(no_root)))
        gone = sorted({a for a in c['A1'] for k in classes if (c['case'], c['L'], c['mask'], k, a) not in l2})
        if gone:
            incomplete.append('LEVEL-2 RESULTS MISSING t=%d %s L=%d mask=%d A_1 %s' % (t, c['case'], c['L'], c['mask'], rng_text(gone)))
    return incomplete


# ---------------------------------------------------------------- collect

def read_claims(path):
    out = []
    if os.path.exists(path):
        with open(path) as f:
            for line in f:
                if line.strip():
                    out.append(json.loads(line))
    return out


def run_collect(folder, windows_path, t):
    path = os.path.join(folder, 'claims_root_t%d.jsonl' % t)
    if os.path.exists(path):
        os.remove(path)
    rc, text, _ = fin.run_logged([sys.executable, os.path.join(GEN, 'collect.py'), CUTS, folder, windows_path, str(t), path],
                                 dict(os.environ))
    if rc:
        raise ClaimsError('collect.py exit %d for t=%d' % (rc, t))
    table = os.path.join(folder, 'table_t%d.json' % t)
    return path, read_claims(path), (read_json(table) if os.path.exists(table) else {}), text


def run_collect_l2(folder, t):
    path = os.path.join(folder, 'claims_l2_t%d.jsonl' % t)
    if os.path.exists(path):
        os.remove(path)
    rc, text, _ = fin.run_logged([sys.executable, os.path.join(GEN, 'collect_l2.py'), folder, str(t), path], dict(os.environ))
    if rc:
        raise ClaimsError('collect_l2.py exit %d for t=%d' % (rc, t))
    table = os.path.join(folder, 'table_l2_t%d.json' % t)
    return path, read_claims(path), (read_json(table) if os.path.exists(table) else []), text


def cross_check(folder, claims, results):
    """Named lines for claims whose A_1 (or A_2) no result file excludes with a certificate file present, per class.  The
    checker still decides (a pattern can be empty without a certificate); these lines only say where to look."""
    exc = {}
    for r in results:
        if r['_kind'] == 'root':
            have = os.path.exists(os.path.join(folder, r['_cert'])) and int(r.get('leaves') or 0) > 0
            k = (r['_t'], r['case'], int(r['L']), int(r['mask']), tuple(r['cls']))
            for a in r.get('excluded') or []:
                exc.setdefault(k, {}).setdefault(int(a), set()).add(have)
        elif r['_kind'] == 'fb' and r.get('won') is not None:
            have = os.path.exists(os.path.join(folder, r['_cert']))
            k = (r['_t'], r['case'], int(r['L']), int(r['mask']), tuple(r['cls']))
            exc.setdefault(k, {}).setdefault(int(r['A1']), set()).add(have)
    lines = []
    for c in claims:
        if c.get('type') != 'claim':
            continue
        lo, hi = c['range']
        for a in range(int(lo), int(hi) + 1):
            for k in admissible(c['case'], int(c['mask'])):
                got = exc.get((c['t'], c['case'], int(c['L']), int(c['mask']), k), {}).get(a)
                if not got:
                    lines.append('CLAIM WITHOUT RESULT t=%d %s L=%d mask=%d A_1=%d class %d%d: no result file excludes it' % (
                        c['t'], c['case'], c['L'], c['mask'], a, k[0], k[1]))
                elif True not in got:
                    lines.append('CLAIM WITHOUT CERTIFICATE FILE t=%d %s L=%d mask=%d A_1=%d class %d%d: the result files that exclude '
                                 'it have no certificate file (or 0 leaves)' % (c['t'], c['case'], c['L'], c['mask'], a, k[0], k[1]))
    return lines


# ---------------------------------------------------------------- check

def pin_check(path, want=None):
    if not path or not os.path.isfile(path):
        raise ClaimsError('no %s binary at %r' % (CHECK_CRATE, path))
    sha = fin.sha256(path)
    if want and sha != want.lower():
        raise ClaimsError('%s has sha256 %s, not the --check-sha256 %s: not run' % (path, sha, want))
    return sha


def claim_count(folder):
    return sum(len(read_claims(p)) for p in glob.glob(os.path.join(folder, 'claims*.jsonl')))


def parse_tables(text):
    """The checker's own table: {(t, case, L, mask): [[lo, hi], ...]} of accepted root claims, and level-2 lines."""
    root, l2 = {}, []
    for line in text.splitlines():
        m = TABLE_RE.match(line)
        if m:
            t, case, L = int(m.group(1)), m.group(2), int(m.group(3))
            for mk, lo, hi in re.findall(r'mask (\d+) A1 (-?\d+)\.\.(-?\d+)', m.group(4)):
                root.setdefault((t, case, L, int(mk)), []).append([int(lo), int(hi)])
            continue
        m = L2_TABLE_RE.match(line)
        if m:
            l2.append(dict(t=int(m.group(1)), case=m.group(2), L=int(m.group(3)), mask=int(m.group(4)), A1=int(m.group(5)),
                           admissible=[int(m.group(6)), int(m.group(7))], open=m.group(8).strip()))
    for v in root.values():
        v.sort()
    return root, l2


def check_rust(folder, binpath, pin, workers, need_claims=True):
    """certcheck-fast in mode both on one flat folder.  Returns (facts, problems, root table, level-2 table).  With
    need_claims=False the folder holds certificates only (the copies --first-wins left out): no claim is expected."""
    now = fin.sha256(binpath) if os.path.isfile(binpath) else None
    if now != pin:
        return {}, ['%s was replaced since this run pinned it (sha256 %s, pinned %s): not run' % (binpath, now, pin)], {}, []
    names = [n for n in os.listdir(folder) if n.endswith(('.jsonl', '.jsonl.gz'))]
    planned = sorted({g for g in map(sweep.group_of, names) if g})
    want_claims = claim_count(folder)
    env = dict(os.environ, CERTCHECK_MODE=CHECK_MODE, CERTCHECK_PROGRESS='1')
    for k in ('CERTCHECK_SKIP', 'CERTCHECK_WORST_START'):
        env.pop(k, None)
    say('certcheck (%s, mode %s, sha256 %s) on %s: %d files, %d groups, %d claims, %d threads' % (
        CHECK_CRATE, CHECK_MODE, pin, folder, len(names), len(planned), want_claims, workers))
    rc, text, _ = fin.run_logged([binpath, folder, str(workers)], env, echo=False)
    for line in text.splitlines():
        if not line.startswith(('CERTCHECK_GROUP ', 'CERTCHECK_GROUPS ')):
            say(line)
    facts, problems = sweep.read_certcheck(rc, text, planned)
    if fin.sha256(binpath) != pin:
        problems.append('%s changed while it ran: its answer is not used' % binpath)
    if 'claims' in facts and facts['claims'] != want_claims:
        problems.append('%d claims checked, %d written' % (facts['claims'], want_claims))
    counts = []
    for n in names:
        c, _s, why = sweep.count_records(os.path.join(folder, n))
        if why:
            problems.append('%s %s' % (n, why))
        counts.append((n, c))
    want = sweep.group_lines_wanted(counts)
    problems += sweep.group_count_problems(facts, want, planned)
    expect = sum(want.values())
    facts['certificates_in_files'] = expect
    if 'certificates' in facts and facts['certificates'] < expect:
        problems.append('%d certificates checked, but the result files imply at least %d' % (facts['certificates'], expect))
    elif 'certificates' in facts and facts['certificates'] > expect:
        problems.append('%d certificates checked, but the files hold %d certificate lines' % (facts['certificates'], expect))
    if want_claims == 0 and need_claims:
        problems.append('no claim to check in %s' % folder)
    root, l2 = parse_tables(text)
    facts.pop('group_lines', None)
    return facts, problems, root, l2


def choose(claims, sample, seed, only):
    """The subset for the python engine: claims matching --only (CASE[:L[:MASK]]), then --sample N of them."""
    pick = list(claims)
    if only:
        parts = only.split(':')
        pick = [c for c in pick if c['case'] == parts[0] and (len(parts) < 2 or int(c['L']) == int(parts[1]))
                and (len(parts) < 3 or int(c['mask']) == int(parts[2]))]
    if sample is not None and sample < len(pick):
        pick = random.Random(seed).sample(pick, sample)
    return pick


def check_python(folder, claims, subset_root, workers, stall_min=STALL_MIN):
    """recheck.py (certify2.py) on the chosen claims and every certificate file of their cells."""
    shutil.rmtree(subset_root, ignore_errors=True)
    os.makedirs(subset_root)
    cells = {(c['t'], c['case'], int(c['L']), int(c['mask'])) for c in claims}
    files = 0
    for n in sorted(os.listdir(folder)):
        m = sweep.CELL_FILE_RE.match(n)
        if n.endswith(('.jsonl', '.jsonl.gz')) and m and (int(m.group(1)), m.group(2), int(m.group(3)), int(m.group(4))) in cells:
            link(os.path.realpath(os.path.join(folder, n)), os.path.join(subset_root, n))
            files += 1
    with open(os.path.join(subset_root, 'claims_subset.jsonl'), 'w') as f:
        for c in claims:
            f.write(json.dumps(c, separators=(',', ':')) + '\n')
    say('recheck.py (certify2.py) on %d claims of %d cells, %d certificate files, %d processes' % (len(claims), len(cells), files, workers))
    w = sweep.Watch(stall_min * 60) if stall_min else None
    rc, text, stopped = fin.run_logged([sys.executable, os.path.join(CUTS, 'recheck.py'), subset_root, str(max(1, workers))],
                                       dict(os.environ), watchdog=w)
    got = fin.parse_check(text)
    sha = re.search(r'certify2\.py sha256 ([0-9a-f]{64})', text)
    facts = dict(rc=rc, checker_sha256=sha.group(1) if sha else None, cells=len(cells), files=files, **(got or {}))
    problems = []
    if stopped and w and w.why:
        problems.append(w.why)
    if rc:
        problems.append('exit %s' % rc)
    if not got:
        problems.append('summary line not found')
    else:
        if got['failed']:
            problems.append('%d certificates failed' % got['failed'])
        if got['uncovered'] or got['leaf_uncovered']:
            problems.append('claims uncovered: %d' % got['uncovered'])
        if got['claims'] != len(claims):
            problems.append('%d claims checked, %d chosen' % (got['claims'], len(claims)))
        if got['certificates'] == 0:
            problems.append('no certificate checked')
    if 'CLAIMS WITHOUT CERTIFICATE FILES' in text:
        problems.append('claims without certificate files')
    if facts['checker_sha256'] != fin.sha256(os.path.join(CUTS, 'certify2.py')):
        problems.append('the checker that ran (%s) is not the pinned certify2.py' % facts['checker_sha256'])
    root, l2 = parse_tables(text)
    return facts, problems, root, l2


# ---------------------------------------------------------------- dashboard and stop

class Feed:
    """stages.json and run.json next to OUT for the dashboard (only inside a program job, or with --feed).  A failure to
    write them never fails the run."""

    def __init__(self, folder):
        self.dir, self.t0, self.done, self.now, self.result = folder, time.time(), [], '', 'running'
        self.extra = {}

    def write(self):
        if not self.dir:
            return
        try:
            path = os.path.join(self.dir, 'run.json')
            info = read_json(path) if os.path.exists(path) else {}
            info.update(work='program', v=1, shared=False)
            info.setdefault('cells', [])
            info.setdefault('run_id', os.path.basename(self.dir))
            write_json(path, info)
            write_json(os.path.join(self.dir, 'stages.json'), dict({
                'work': 'program', 'total': len(STEPS), 'done': len(self.done), 'failed': 0 if self.result != 'FAILED' else 1,
                'failed_cells': [], 'cells': 0, 'cells_done': 0, 'now': self.now, 'now_sec': 0, 'sec': round(time.time() - self.t0, 1),
                'eta_sec': None, 'result': self.result}, **self.extra))
        except (OSError, ValueError, TypeError):
            pass

    def begin(self, name):
        self.now = name
        self.write()

    def end(self, name):
        self.done.append(name)
        self.now = ''
        self.write()

    def finish(self, result, **extra):
        self.result, self.now = result, ''
        self.extra.update(extra)
        self.write()


FEED = [None]


def on_stop(signum, _frame):
    for p in list(fin.CURRENT):
        fin.stop_group(p, direct=True)
    if FEED[0]:
        FEED[0].finish('stopped')
    say('CLAIMS STOPPED: signal %d; nothing is decided, started again it runs from the beginning' % signum)
    os._exit(EXIT_STOPPED)


# ---------------------------------------------------------------- the run

def build_check(out):
    import suite
    return suite.build(CHECK_CRATE, os.path.join(out, 'bin'), lambda m: say('build: ' + m))


def run(a, out):
    feed = Feed(a.feed or (os.path.dirname(out) if os.path.exists(os.path.join(os.path.dirname(out), 'program.json')) else None))
    FEED[0] = feed
    feed.write()
    report = dict(status='computed, unreviewed', engine=a.engine, t=a.t, level2=a.level2, sources=a.source, problems=[], incomplete=[],
                  notes=[], per_t={})
    data = os.path.abspath(a.data or os.path.join(os.path.dirname(out), 'claims_data'))
    if inside(out, data):
        raise ClaimsError('the data folder %s is inside OUT, whose files are copied to S3: refused (use --data outside OUT)' % data)
    os.makedirs(data, exist_ok=True)
    # the checker first: a run that cannot check stops before it fetches anything
    check_bin = pin = None
    if a.engine == 'rust':
        check_bin = os.path.abspath(a.check) if a.check else build_check(out)
        pin = pin_check(check_bin, a.check_sha256)
        say('checker %s %s sha256 %s (pinned for this run)' % (CHECK_CRATE, check_bin, pin))
    sources = [parse_source(s) for s in a.source]
    spec_of = {}
    for spec, s in zip(a.source, sources):
        if spec_of.setdefault(s['name'], spec) != spec:
            raise ClaimsError('--source %s and --source %s would share the local folder %s: refused' % (spec_of[s['name']], spec, s['name']))
    for s in sources:
        if s['kind'] == 'local' and (inside(data, s['path']) or inside(s['path'], data) or inside(out, s['path'])):
            raise ClaimsError('the local source %s and the data folder %s (or OUT) contain each other: refused' % (s['path'], data))

    feed.begin('pull')
    retry_sources = [parse_source(x, RETRY_SUB) for x in a.retry_source]
    retry_spec_of = {}
    for spec, s in zip(a.retry_source, retry_sources):
        if retry_spec_of.setdefault(s['name'], spec) != spec:
            raise ClaimsError('--retry-source %s and --retry-source %s would share the folder %s: refused' % (retry_spec_of[s['name']], spec, s['name']))
    base = s3_base(a.s3_base, os.environ) if any(s['kind'] == 's3' for s in sources + retry_sources) else None
    got = pull(sources, data, base, a.aws)
    retry, retry_problems = load_retry(pull_retry(retry_sources, data, base, a.aws)) if retry_sources else (None, [])
    report['problems'] += retry_problems
    if retry_sources:
        report['retry_sources'] = a.retry_source
    step_line('pull', True, '%d sources%s' % (len(got), '' if not retry_sources else ', %d retry sources' % len(retry_sources)))
    feed.end('pull')

    feed.begin('inventory')
    report['inventory'] = {}
    bad = []
    for s, f, sh in got:
        inv = source_inventory(s, f, data)
        cell_problems, cell_incomplete, cell_notes = unfinished_cells(s, f, sh, a.t, retry)
        inv['problems'] += cell_problems
        report['incomplete'] += cell_incomplete
        report['notes'] += cell_notes
        report['inventory'][s['name']] = dict(folders=len(inv['folders']), certificate_lines=sum(x['expected'] for x in inv['folders'].values()),
                                              problems=inv['problems'])
        bad += ['source %s: %s' % (s['name'], p) for p in inv['problems']]
    if bad:
        raise ClaimsError('%d problems in the per-file count of the sources (sweep.certificate_inventory), nothing merged or checked: %s' % (
            len(bad), '; '.join(bad[:5])))
    step_line('inventory', True, '; '.join('%s: %d folders, %d certificate lines, every result file holds what it promises' % (
        n, v['folders'], v['certificate_lines']) for n, v in sorted(report['inventory'].items())))
    feed.end('inventory')

    feed.begin('merge')
    flats, stats = merge([(s['name'], f) for s, f, _sh in got], os.path.join(data, 'flat'), a.t, first_wins=a.first_wins)
    report['merge'] = stats
    for o in stats['overridden']:
        if o['file'].endswith('.res.json'):
            try:
                left = read_json(o['path'])
            except (OSError, ValueError) as ex:
                report['problems'].append('FIRST SOURCE WINS left out %s of %s, and it cannot be read (%r)' % (o['file'], o['left_out'], ex))
                continue
            errors = error_sets(left.get('log')) if isinstance(left, dict) else []
            if errors and retry and retry.settles(job_key(o['file']), errors):
                report['notes'].append('RETRY SETTLED (left-out copy) %s of %s: its error attempts were re-run without error by a --retry-source' % (
                    o['file'], o['left_out']))
            elif errors:
                report['incomplete'].append('RETRY ERROR (left-out copy) %s of %s: an attempt ended in an error, which the sweep counts as undecided' % (
                    o['file'], o['left_out']))
            if isinstance(left, dict) and left.get('err'):
                report['problems'].append('FIRST SOURCE WINS left out %s of %s, and that copy records an error (err: %s): refused, as for any result file' % (
                    o['file'], o['left_out'], str(left['err'])[:120]))
    step_line('merge', True, '%d files linked into %s (%d found twice with the same content, %d of another t, %d other files not taken)' % (
        stats['files'], ', '.join(flats.values()), stats['duplicates'], stats['other_t'], stats['skipped']))
    if stats['overridden']:
        report['notes'].append('FIRST SOURCE WINS: %d files of a later source were left out, because their name belongs to an earlier source and the '
                               'copy differs there or is missing (first %d: %s); the full list is merge.overridden in claims_report.json' % (
                                   len(stats['overridden']), min(5, len(stats['overridden'])), '; '.join(
                                       '%(file)s: kept %(kept)s, left out %(left_out)s' % o for o in stats['overridden'][:5])))
    feed.end('merge')

    feed.begin('clean')
    for t, d in flats.items():
        removed = clean(d)
        bad = cut_off(d)
        report['per_t'].setdefault(str(t), {})['cut_off_removed'] = removed
        if removed:
            report['notes'].append('CUT-OFF FILES t=%d: %d certificate files without a result file were left out: %s' % (
                t, len(removed), ', '.join(removed[:5])))
        if bad:
            raise ClaimsError('%d certificate files of t=%d end in the middle of a line, e.g. %s' % (len(bad), t, ', '.join(bad[:3])))
    step_line('clean', True, 'cut-off files removed, every certificate file ends with a full line')
    feed.end('clean')

    feed.begin('inspect')
    shards = [sh for _s, _f, sh in got if sh] + [os.path.abspath(p) for p in (a.shard or [])]
    if a.shard:
        report['notes'].append('SHARD FILES WITHOUT A SOURCE: %d --shard files give windows, but belong to no source, so their cells are not checked '
                               'for cell.json' % len(a.shard))
    if a.windows:
        windows_path = os.path.abspath(a.windows)
        windows = read_json(windows_path)
    else:
        windows = windows_from_shards(shards, a.t)
        report['notes'].append('WINDOWS FROM SHARDS ONLY: the windows come from the shard files of the %d sources listed; an A_1 of a source that '
                               'is not listed does not show as NOT FINISHED. Give --windows FILE (the file the shards were cut from) to see it' % len(shards))
        windows_path = os.path.join(data, 'windows.json')
        write_json(windows_path, windows)
    os.makedirs(os.path.join(out, 'claims'), exist_ok=True)
    shutil.copyfile(windows_path, os.path.join(out, 'claims', 'windows.json'))
    l2cells = level2_cells(shards, a.t) if a.level2 else []
    results = {}
    for t, d in flats.items():
        results[t] = load_results(d)
        problems, incomplete, notes, extra = inspect(d, results[t], windows, t, retry)
        if a.level2:
            incomplete += level2_preflight(l2cells, results[t], t)
        if extra['outside_windows']:
            line = ('RESULTS WITHOUT A CLAIM t=%d: %d result files exclude A_1 values that no window holds alive, so no claim covers them '
                    '(first: %s); the check says nothing about those A_1 (the full list is outside_windows of t=%d in claims_report.json)' % (
                        t, len(extra['outside_windows']), '; '.join('%(file)s A_1 %(A1)s' % o for o in extra['outside_windows'][:3]), t))
            if a.allow_unclaimed:
                notes.append(line + '; accepted with --allow-unclaimed')
            else:
                incomplete.append(line + '. Give the windows of those results with --windows FILE, or --allow-unclaimed to leave them out of the verdict')
        if not a.level2:
            n_l2 = sum(1 for r in results[t] if r['_kind'] == 'l2')
            n_cells = len([c for c in level2_cells(shards, [t])])
            if n_l2 or n_cells:
                notes.append('LEVEL 2 NOT REQUESTED t=%d: %d level-2 result files and %d level-2 shard cells are in the sources; without --level2 '
                             'no level-2 claim is built or checked' % (t, n_l2, n_cells))
        report['problems'] += problems
        report['incomplete'] += incomplete
        report['notes'] += notes
        report['per_t'].setdefault(str(t), {}).update(result_files=len(results[t]), **extra)
    if retry:
        um = retry.unmatched()
        report['retry'] = dict(files=retry.files, jobs=len(retry.sets), settled_jobs=len(retry.used), unmatched=['%s' % (k,) for k in um])
        if um:
            report['notes'].append('RETRY SOURCE FILES WITHOUT A MATCH: %d retry jobs of the retry sources are no retry error of the sources (first: %s)' % (
                len(um), '; '.join('t=%d %s L=%d mask=%d cls=%s A_1=%d' % (k[0], k[1], k[2], k[3], list(k[4]), k[5]) for k in um[:3])))
    if not any(k.startswith('t=%d ' % t) for k in windows for t in a.t) and not a.level2:
        report['problems'].append('the windows have no key of t in %s: no root claim can be built' % a.t)
    step_line('inspect', not report['problems'], '%d result files; %d problems, %d masks or cells not finished, %d named lines' % (
        sum(len(v) for v in results.values()), len(report['problems']), len(report['incomplete']), len(report['notes'])))
    feed.end('inspect')
    if report['problems']:
        return finish(a, out, report, feed, pin, check_bin, windows_path)

    feed.begin('collect')
    claims = {}
    for t, d in flats.items():
        pt = report['per_t'][str(t)]
        path, cl, table, _text = run_collect(d, windows_path, t)
        pt['root_claims'] = len(cl)
        pt['table'] = table
        claims[t] = list(cl)
        shutil.copyfile(path, os.path.join(out, 'claims', os.path.basename(path)))
        for k, v in sorted(table.items()):
            if v.get('not_finished'):
                report['incomplete'].append('NOT FINISHED (collect.py) t=%d L=%s %s: masks %s counted as alive' % (
                    t, k.split()[0], k.split()[1], v['not_finished']))
        if a.level2:
            path2, cl2, table2, _t2 = run_collect_l2(d, t)
            pt['level2_claims'] = len(cl2)
            rows = {(row['case'], int(row['L']), int(row['mask']), int(row['A1'])) for row in table2}
            closed = [(c['case'], int(c['L']), int(c['mask']), int(c['range'][0]), int(c['range'][1])) for c in cl if c.get('type') == 'claim']
            lost = sorted({(r['case'], int(r['L']), int(r['mask']), int(r['A1'])) for r in results[t] if r['_kind'] == 'l2' and r.get('excluded')}
                          - rows - {k[:3] + (a,) for k in closed for a in range(k[3], k[4] + 1)})
            pt['level2_without_claim'] = ['%s L=%d mask=%d A_1=%d' % k for k in lost]
            if lost:
                report['incomplete'].append('LEVEL-2 RESULTS WITHOUT A CLAIM t=%d: %d (case, L, mask, A_1) have level-2 result files that exclude A_2 '
                                            'values, and neither a level-2 claim nor a root claim covers that A_1 (first: %s); collect_l2.py builds '
                                            'no claim where the root results are missing' % (t, len(lost), '; '.join(pt['level2_without_claim'][:3])))
            pt['table_l2'] = table2
            claims[t] += cl2
            shutil.copyfile(path2, os.path.join(out, 'claims', os.path.basename(path2)))
            for row in table2:
                if any('NOT FINISHED' in str(n) for n in row.get('note') or []):
                    report['incomplete'].append('NOT FINISHED (collect_l2.py) t=%d %s L=%d mask=%d A_1=%d: %s' % (
                        t, row['case'], row['L'], row['mask'], row['A1'], '; '.join(map(str, row['note']))))
        lines = cross_check(d, claims[t], results[t])
        pt['cross_check'] = lines
        if lines:
            report['notes'].append('%d claimed (A_1, class) pairs of t=%d have no result file with a certificate file that excludes them '
                                   '(CLAIM WITHOUT ...; first: %s). Such an A_1 is covered only if the checker finds its patterns '
                                   'empty without a certificate; the check below decides, the list is in cross_check of '
                                   'claims_report.json' % (len(lines), t, lines[0]))
    report['claims_written'] = sum(len(v) for v in claims.values())
    report['result_files'] = sum(len(v) for v in results.values())
    step_line('collect', True, '%d claims from %d result files' % (report['claims_written'], report['result_files']))
    feed.end('collect')
    if report['claims_written'] == 0:
        if report['incomplete']:
            report['notes'].append('NO CLAIMS: no claim was built, and masks or cells are not finished (see above); nothing was checked')
        else:
            report['problems'].append('no claim was built: nothing to check')
        return finish(a, out, report, feed, pin, check_bin, windows_path)

    feed.begin('check')
    report['check'] = {}
    for t, d in flats.items():
        if not claims[t]:
            report['notes'].append('NO CLAIMS t=%d: nothing of t=%d was checked' % (t, t))
            continue
        if a.engine == 'rust':
            facts, problems, root, l2 = check_rust(d, check_bin, pin, max(1, a.workers))
        else:
            pick = choose(claims[t], a.sample, a.seed, a.only)
            if not pick:
                report['incomplete'].append('SUBSET t=%d: none of the %d claims was chosen (--sample %s, --only %s); nothing was checked' % (
                    t, len(claims[t]), a.sample, a.only))
                continue
            facts, problems, root, l2 = check_python(d, pick, os.path.join(data, 'subset', 't%d' % t), max(1, a.workers))
            facts['subset'] = dict(chosen=len(pick), of=len(claims[t]), sample=a.sample, seed=a.seed, only=a.only)
            report['incomplete'].append('SUBSET t=%d: certify2.py checked %d of %d claims (%d cells); the rest were not checked' % (
                t, len(pick), len(claims[t]), facts.get('cells', 0)))
        report['check'][str(t)] = dict(facts=facts, problems=problems,
                                       accepted_root={'%d %s L=%d mask=%d' % k: v for k, v in sorted(root.items())}, accepted_level2=l2)
        report['problems'] += ['t=%d: %s' % (t, p) for p in problems]
    if stats['overridden'] and a.engine == 'rust':
        report['left_out_check'], more = check_left_out(left_out_folders(stats['overridden'], os.path.join(data, 'flat_left')),
                                                        check_bin, pin, max(1, a.workers))
        report['problems'] += more
    step_line('check', not report['problems'], '; '.join('t=%s: %s certificates, %s failed, %s claims, %s uncovered' % (
        t, c['facts'].get('certificates'), c['facts'].get('failed'), c['facts'].get('claims'), c['facts'].get('uncovered'))
        for t, c in sorted(report['check'].items())) or 'nothing checked')
    feed.end('check')
    return finish(a, out, report, feed, pin, check_bin, windows_path)


def finish(a, out, report, feed, pin, check_bin, windows_path):
    feed.begin('report')
    report['pins'] = pins_of(out, check_bin, windows_path)
    if pin and report['pins']['check_binary'] and report['pins']['check_binary']['sha256'] != pin:
        report['problems'].append('the checker binary changed during the run (now %s, pinned %s)' % (report['pins']['check_binary']['sha256'], pin))
    tot = dict(certificates=0, failed=0, claims=0, uncovered=0)
    for c in (report.get('check') or {}).values():
        for k in tot:
            tot[k] += int(c['facts'].get(k) or 0)
    report['totals'] = tot
    if not report['problems'] and not report['incomplete']:
        for t in a.t:        # a run says PASSED only if every t asked for had a claim checked
            if str(t) not in (report.get('check') or {}):
                report['incomplete'].append('NOT CHECKED t=%d: no claim of t=%d was checked, so this run says nothing about it' % (t, t))
    verdict = 'FAILED' if report['problems'] else 'INCOMPLETE' if report['incomplete'] else 'PASSED'
    report['verdict'] = verdict
    line = ('claims built from %d result files: %d; %d claims checked, %d uncovered; %d certificates checked, %d failed (engine %s)' % (
        report.get('result_files', 0), report.get('claims_written', 0), tot['claims'], tot['uncovered'], tot['certificates'],
        tot['failed'], a.engine))
    left_out = len((report.get('merge') or {}).get('overridden') or [])
    if left_out:
        lc = report.get('left_out_check')
        if lc is None:
            how = 'their certificates were not checked'
        elif not lc:
            how = 'no certificate file among them'
        else:
            how = 'their certificates: %d checked, %d failed' % (sum(v['certificates'] for v in lc.values()), sum(v['failed'] for v in lc.values()))
        line += '; %d files left out by --first-wins (%s)' % (left_out, how)
    report['verdict_line'] = line
    write_json(os.path.join(out, 'claims_report.json'), report)
    write_text(os.path.join(out, 'claims_report.txt'), text_report(report))
    feed.end('report')
    feed.finish({'PASSED': 'passed', 'FAILED': 'FAILED', 'INCOMPLETE': 'INCOMPLETE'}[verdict], claims=line)
    for p in report['problems']:
        say('PROBLEM: ' + p)
    for p in report['incomplete']:
        say('INCOMPLETE: ' + p)
    for n in report['notes']:
        say('NOTE: ' + n)
    say('CLAIMS %s: %s. Computed, unreviewed; this says which claims the checker accepted, not that any window is closed.' % (verdict, line))
    return {'PASSED': EXIT_PASSED, 'FAILED': EXIT_FAILED, 'INCOMPLETE': EXIT_INCOMPLETE}[verdict]


def text_report(r):
    out = ['# Claims check (computed, unreviewed)', '', 'Verdict: %s' % r['verdict'], r['verdict_line'], '']
    out.append('Sources: %s' % ', '.join(r['sources']))
    out.append('Pins:')
    for k, v in sorted((r.get('pins') or {}).items()):
        out.append('  %s: %s' % (k, json.dumps(v, sort_keys=True) if isinstance(v, dict) else v))
    for title, key in (('Problems (the run FAILED)', 'problems'), ('Not finished or not checked (INCOMPLETE)', 'incomplete'),
                       ('Named lines (look closer)', 'notes')):
        out += ['', '%s: %d' % (title, len(r[key]))] + ['  - ' + x for x in r[key]]
    for t, c in sorted((r.get('check') or {}).items()):
        f = c['facts']
        out += ['', 't=%s: %s certificates checked, %s failed; %s claims checked, %s uncovered%s' % (
            t, f.get('certificates'), f.get('failed'), f.get('claims'), f.get('uncovered'),
            '; SUBSET %(chosen)d of %(of)d claims' % f['subset'] if 'subset' in f else '')]
        out.append('  A_1 ranges of the root claims the checker accepted, per (t, case, L, mask):')
        for k, v in sorted(c['accepted_root'].items()):
            out.append('    %s: %s' % (k, ', '.join('%d..%d' % tuple(x) for x in v)))
        if c['accepted_level2']:
            out.append('  level-2 (cell, mask, A_1) with accepted claims: %d; with open A_2: %d' % (
                len(c['accepted_level2']), sum(1 for x in c['accepted_level2'] if x['open'] != 'none')))
    for t, p in sorted(r['per_t'].items()):
        tab = p.get('table') or {}
        if tab:
            out += ['', 't=%s cells left alive (collect.py table; A_1 alive before -> after):' % t]
            for k, v in sorted(tab.items(), reverse=True):
                out.append('  L=%s: %d -> %d, surviving A_1 %s%s' % (k, len(v['old']), len(v['new']), rng_text(v['new']),
                                                                     ', NOT FINISHED masks %s' % v['not_finished'] if v.get('not_finished') else ''))
        for w in p.get('watch') or []:
            out += ['', 'WATCH t=%d %s L=%d A_1=%d: %s' % (w['t'], w['case'], w['L'], w['A1'], w['why'])]
            out += ['  %s' % json.dumps(h, sort_keys=True) for h in w['result_files']] or ['  no result file touches it']
        thin = p.get('thin_exclusions') or []
        if thin:
            out += ['', 't=%s thin exclusions (at most one certificate per excluded A_1): %d, first 30:' % (t, len(thin))]
            out += ['  %(file)s: A_1 %(excluded)s, %(leaves)d leaves, %(sec)s s' % x for x in thin[:30]]
    return '\n'.join(out) + '\n'


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('out')
    ap.add_argument('--source', action='append', required=True, help='a job id (its output in S3), ID:PATH, or a local folder; repeat')
    ap.add_argument('--retry-source', action='append', default=[], metavar='ID[:PATH]', help='retry results (fb_*.res.json) of a job, default PATH '
                    '%s, or a local folder; repeat.  An attempt of the sources that ended in an error counts as settled when a retry source '
                    're-ran that polynomial set without an error.  It never excludes anything and builds no claim' % RETRY_SUB)
    ap.add_argument('--t', action='append', type=int, required=True, help='the t to build claims for; repeat')
    ap.add_argument('--level2', action='store_true', help='also level-2 claims (collect_l2.py)')
    ap.add_argument('--first-wins', action='store_true', help='when two sources hold a file of one name with different content, use the '
                    'first source\'s copy (and leave the other out), and say so in the report; without this the run is refused')
    ap.add_argument('--allow-unclaimed', action='store_true', help='result files that exclude A_1 values no window holds alive (so no claim '
                    'covers them) are a note, not INCOMPLETE')
    ap.add_argument('--engine', default='rust', choices=('rust', 'python'))
    ap.add_argument('--check', help='the %s binary (default: built from this checkout)' % CHECK_CRATE)
    ap.add_argument('--check-sha256', help='refuse a checker binary with another sha256')
    ap.add_argument('--sample', type=int, help='python engine: check this many claims, chosen at random (--seed)')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--only', help='python engine: only the claims of CASE[:L[:MASK]]')
    ap.add_argument('--shard', action='append', help='a shard file whose root cells make the windows (besides the sources\' own)')
    ap.add_argument('--windows', help='a windows file for collect.py, instead of the one built from the shard files')
    ap.add_argument('--data', help='where the sources are copied and merged (default: claims_data next to OUT; never inside OUT)')
    ap.add_argument('--s3-base', help='s3://BUCKET/queue/test-runs (default: from PISOT_TEST_UPLOAD)')
    ap.add_argument('--aws', default=shutil.which('aws') or 'aws')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    ap.add_argument('--feed', help='the folder for run.json and stages.json (default: the folder above OUT inside a program job)')
    a = ap.parse_args(argv)
    if a.engine == 'python' and a.sample is None and not a.only:
        ap.error('the python engine (certify2.py, single core per group) runs on a subset only: give --sample N and/or --only CASE[:L[:MASK]]')
    if a.engine == 'rust' and (a.sample is not None or a.only):
        ap.error('--sample and --only are for the python engine; the rust engine checks every claim')
    if a.only and not re.fullmatch(r'(A0|A1|B0|B1)(:\d+(:[0-7])?)?', a.only):
        ap.error('--only is CASE[:L[:MASK]], e.g. A0:6:3')
    a.t = sorted(set(a.t))
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    claims_dir = os.path.join(out, 'claims')
    inputs = [a.windows, a.check] + list(a.shard or []) + [x for x in a.source + a.retry_source if os.path.isabs(x) or os.path.isdir(x)]
    if [x for x in inputs if x and inside(claims_dir, x)]:
        ap.error('an input (--windows, --shard, --check or a local --source) lies inside %s, which a run empties before it starts' % claims_dir)
    for stale in ('claims_report.json', 'claims_report.txt'):         # a run that stops or dies must not leave the last run's verdict
        if os.path.lexists(os.path.join(out, stale)):
            os.remove(os.path.join(out, stale))
    shutil.rmtree(os.path.join(out, 'claims'), ignore_errors=True)
    old = {}
    if os.name == 'posix' and threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGTERM, signal.SIGINT):
            old[sig] = signal.signal(sig, on_stop)
    try:
        return run(a, out)
    except (ClaimsError, Exception) as ex:          # anything unexpected fails closed too, with its reason
        if not isinstance(ex, ClaimsError):
            import traceback
            traceback.print_exc(file=sys.stdout)
            ex = ClaimsError('unexpected error: %r' % (ex,))
        say('PROBLEM: %s' % ex)
        say('CLAIMS FAILED: %s' % ex)
        write_json(os.path.join(out, 'claims_report.json'), dict(status='computed, unreviewed', verdict='FAILED', problems=[str(ex)]))
        write_text(os.path.join(out, 'claims_report.txt'), '# Claims check (computed, unreviewed)\n\nVerdict: FAILED\n%s\n' % ex)
        if FEED[0]:
            FEED[0].finish('FAILED', claims=str(ex))
        return EXIT_FAILED
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)


if __name__ == '__main__':
    sys.exit(main())
