#!/usr/bin/env python3
"""Recheck run: a test run that re-verifies a folder of saved certificates with the exact checker.

  python3 recheck_run.py --test-run ID --run-dir .../speculative/ID --dir FOLDER [--workers N]

Started by cluster/ops/test.sh --recheck, through cluster/node/run.sh when PISOT_TEST_RECHECK is set
(docs/TEST_RUNS.md). FOLDER holds the certificate files that analysis/root_coordinate_cuts/recheck.py
reads. This runner only hands them to that script's own functions (plan, run, window_report), one
group at a time; it decides nothing about the mathematics and changes no certificate, cap or verifier.

What it adds is what a test run needs, written to the run folder in the files the status feed reads:
run.json (cells), ckpt/split_*.json (cells in progress), results.jsonl (finished cells),
shadow_ledger.jsonl (events), stages.json (totals). New: inputs.json (name, size, sha256 of every
input file), groups.jsonl (one line per finished group; a restart skips a group only if its files and
the checker are the same) and recheck_result.json (the totals, the window report and the verdict).

A failed certificate is an answer, not a crash: the exit code is still 0, and the verdict says FAILED.
A cell whose groups did not all pass gets no row in results.jsonl, so it never shows as done.
Exit codes: 0 every group ran, 75 stopped, 1 refused (bad folder, no files, hash mismatch, claims without
certificate files: run.sh treats that like any worker crash) or the pool broke (a worker process died, for
example out of memory: nothing is recorded for the groups it held, so a restart redoes them).
Nothing here counts toward the proof.
"""
import argparse
import collections
import concurrent.futures
import gzip
import hashlib
import json
import multiprocessing
import os
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(BASE))
CHECKER_DIR = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
for p in (BASE, CHECKER_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)
PROGRESS_SEC = 60


def _init_child():
    import signal
    for name in ('SIGTERM', 'SIGINT', 'SIGUSR1'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), signal.SIG_IGN)   # the parent decides when to stop


def _check(files):
    import recheck
    return recheck.run(files)


def _first_record(path):
    op = gzip.open if path.endswith('.gz') else open
    with op(path, 'rt') as f:
        for line in f:
            if line.strip():
                return json.loads(line)
    return {}


def cell_of(key, files):
    """The dashboard cell (case letter, t, delta, L) of a group, or None if it cannot be read.
    A root group is named by its files. A leaf group is named by its first record; a file whose
    record does not say t, case and L is refused, not guessed."""
    if key[0] != 'leaf':
        t, case, L, _ = key
        return case[0], t, int(case[1]), L
    try:
        r = _first_record(files[0])
        case = r['case']
        return case[0], int(r['t']), int(case[1]), int(r['L'])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def input_hashes(folder):
    """{path: (size, sha256)} of every certificate and claim file in the folder: the files plan() reads, listed by the
    same recheck.list_folder (hidden files too, and no pattern, so a folder name with [ or * is read as it is)."""
    import recheck
    out = {}
    for f in recheck.list_folder(folder)[0]:
        out[f] = (os.path.getsize(f), sha256_of(f))
    return out


def inputs_digest(hashes):
    lines = sorted('%s %d %s' % (os.path.basename(f), size, sha) for f, (size, sha) in hashes.items())
    return hashlib.sha256('\n'.join(lines).encode()).hexdigest(), lines


def _write(path, data):
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f)
    os.replace(path + '.tmp', path)


def group_id(key):
    return '|'.join(str(x) for x in key)


class Run:
    """Which groups are done, per cell, and what the dashboard is told."""

    def __init__(self, run_dir, planned, cells, shadow, checker_sha, hashes=None, recheck_sha=None, expected=None):
        self.dir, self.planned, self.cells, self.shadow, self.checker = run_dir, planned, cells, shadow, checker_sha
        self.expected = expected or {}    # counts of an earlier exact check of this folder, if one is committed
        self.recheck = recheck_sha        # recheck.py: the grouping and the reading of the checker's output
        self.hashes = hashes or {}        # path -> (size, sha256) of the input files, computed once
        self.by_cell = collections.OrderedDict()
        for i, (key, files) in enumerate(planned):
            self.by_cell.setdefault(cells[i], []).append(i)
        self.result = {}                 # index -> the group's answer
        self.finished, self.opened, self.dirty, self.failed = set(), set(), set(), set()
        self.groups_path = os.path.join(run_dir, 'groups.jsonl')
        self._resume()

    def _stamp(self, files):
        """Name, size and sha256 of every file of a group (the claims file made for it too): a group
        is reused on resume only if its content is the same, not just its name and size."""
        return [[os.path.basename(f), os.path.getsize(f), (self.hashes.get(f) or (0, sha256_of(f)))[1]] for f in files]

    def _resume(self):
        index = {group_id(key): i for i, (key, _) in enumerate(self.planned)}
        for path, take in ((os.path.join(self.dir, 'results.jsonl'), self._take_cell), (self.groups_path, None)):
            if not os.path.exists(path):
                continue
            with open(path) as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue                 # torn last line of a stopped run
                    if take:
                        take(r)
                        continue
                    i = index.get(r.get('group'))
                    if i is not None and r.get('checker') == self.checker and r.get('recheck') == self.recheck \
                            and r.get('files') == self._stamp(self.planned[i][1]):
                        self.result[i] = r['result']
        # A cell from results.jsonl counts as finished only if every one of its groups
        # still passed under the current checker, recheck, and input file hashes.
        self.finished = {
            c for c in self.finished
            if c in self.by_cell
            and all(i in self.result and not self.result[i]['rc'] for i in self.by_cell[c])
        }

    def _take_cell(self, r):
        self.finished.add((r['case'], r['t'], r['delta'], r['L']))

    def _emit(self, event, cell, **kw):
        if self.shadow:
            self.shadow.emit(event, case=cell[0], t=cell[1], delta=cell[2], L=cell[3], **kw)

    def open_cell(self, cell):
        if cell not in self.opened and cell not in self.finished:
            self.opened.add(cell)
            self.dirty.add(cell)
            self._emit('task_claim', cell, claim_kind='claim', queue_len=len(self.by_cell[cell]))

    def finish(self, i, res):
        key, files = self.planned[i]
        res = {k: v for k, v in res.items() if k != 'files'}
        with open(self.groups_path, 'a') as f:
            f.write(json.dumps({'group': group_id(key), 'checker': self.checker, 'recheck': self.recheck,
                                'files': self._stamp(files), 'result': res}) + '\n')
        self.result[i] = res
        cell = self.cells[i]
        self.dirty.add(cell)
        self._emit('survivor_check', cell, status='EMPTY' if not res['rc'] else 'ERROR', method='recheck',
                   elapsed=round(res['sec'], 3), stage_sec={'check': round(res['sec'], 3)})
        self.close_if_done(cell)

    def close_if_done(self, cell):
        idx = self.by_cell[cell]
        if cell in self.finished or any(i not in self.result for i in idx):
            return
        res = [self.result[i] for i in idx]
        if any(r['rc'] for r in res):        # never shown as done: no results row; stages.json names it in failed_cells
            self.failed.add(cell)
            return
        row = {'case': cell[0], 't': cell[1], 'delta': cell[2], 'L': cell[3], 'Q_count': 0,
               'split': {'nodes_total': 0, 'subtasks_done': len(res)},
               'elapsed': round(sum(r['sec'] for r in res), 3), 'survivors': [],
               'recheck': {'groups': len(res), 'failed_groups': sum(1 for r in res if r['rc']),
                           'certificates': [sum(r['leaves'][0] for r in res), sum(r['leaves'][1] for r in res)]}}
        with open(os.path.join(self.dir, 'results.jsonl'), 'a') as f:
            f.write(json.dumps(row) + '\n')
        self.finished.add(cell)
        try:
            os.remove(self._ckpt(cell))
        except OSError:
            pass
        self._emit('task_finish', cell, survivors=0, elapsed=row['elapsed'])

    def _ckpt(self, cell):
        return os.path.join(self.dir, 'ckpt', 'split_%s_%d_%d_%d.json' % cell)

    def write(self, queue_total, result=None):
        """Checkpoint files of changed cells, and the totals (stages.json). `result` is the run's final
        verdict ('passed', 'FAILED' or 'stopped'); the page shows it and never works it out from counts."""
        for cell in self.dirty & self.opened - self.finished:
            idx = self.by_cell[cell]
            done = sum(1 for i in idx if i in self.result)
            _write(self._ckpt(cell), {
                'case': cell[0], 't': cell[1], 'delta': cell[2], 'L': cell[3],
                'subtasks_done': done, 'queue': [0] * (len(idx) - done), 'nodes_total': 0,
                'surv_count': 0, 'dead_pisots': 0, 'valid_pisots': 0,    # never "found", no survivors
                'stage': {'check': 1},       # as a certificate check: the page shows it is checking, not searching
                'groups_failed': sum(1 for i in idx if i in self.result and self.result[i]['rc'])})
        self.dirty.clear()
        _write(os.path.join(self.dir, 'stages.json'), self.stages(result))

    def stages(self, result=None):
        """What the dashboard reads: the totals, which cells failed, bytes (for the progress), the checker's
        hash, the counts of the earlier exact check of this folder if there is one, and the final verdict."""
        def size(i):
            return sum((self.hashes.get(f) or (os.path.getsize(f), ''))[0] for f in self.planned[i][1])
        out = self.totals()
        out.update(work='recheck', checker_sha256=self.checker,
                   bytes=sum(size(i) for i in range(len(self.planned))),
                   bytes_done=sum(size(i) for i in self.result),
                   failed_cells=sorted('%s|%d|%d|%d' % c for c in self.failed))
        if self.expected.get('certificates') is not None:
            out['expected_certificates'] = self.expected['certificates']
        if self.expected.get('claims') is not None:
            out['expected_claims'] = self.expected['claims']
        if result:
            out['result'] = result
        return out

    def totals(self, queue_total=None):
        res = list(self.result.values())
        return {'total': len(self.planned), 'groups_total': len(self.planned), 'groups_done': len(res),
                'groups_failed': sum(1 for r in res if r['rc']),
                'certificates': sum(r['leaves'][0] for r in res), 'certificates_failed': sum(r['leaves'][1] for r in res),
                'claims': sum(r['claims'][0] for r in res), 'claims_uncovered': sum(r['claims'][1] for r in res),
                'leaf_claims': sum(r['qclaims'][0] for r in res), 'leaf_claims_uncovered': sum(r['qclaims'][1] for r in res),
                'cells': len(self.by_cell), 'cells_done': len(self.finished), 'sec': round(sum(r['sec'] for r in res), 1),
                'done': len(res), 'empty': 0, 'found': 0, 'open': 0, 'agree': 0, 'disagree': 0}


def expected_counts(folder, path=None):
    """Counts of the earlier exact check of this --recheck folder (recheck_expected.json), or {}."""
    path = path or os.path.join(CHECKER_DIR, 'certs', 'recheck_expected.json')
    try:
        with open(path) as f:
            return json.load(f).get(folder or '') or {}
    except (OSError, ValueError):
        return {}


def crash_result(e):
    """What to record for a group whose process raised e: a failed group, said loudly. But if the
    whole pool broke (a worker died, perhaps out of memory) nothing is known about the group, so
    nothing is recorded (None) and the run restarts."""
    if isinstance(e, concurrent.futures.BrokenExecutor):
        return None
    return {'rc': 1, 'leaves': [0, 1], 'claims': [0, 0], 'qclaims': [0, 0], 'worst': None, 'sec': 0.0,
            'l2': [0, 0, 0, 0], 'bad': ['CRASH ' + repr(e)[:200]], 'table': []}


def verdict(run, orphan, checker_sha, inputs_sha, a1_range, window_report, recheck_sha=None):
    """The answer of the run, from the groups' own output (shared with report and tests)."""
    tot = run.totals()
    table = [l for r in run.result.values() for l in r['table']]
    wrep, nclosed, nopen = window_report(table, a1_range)
    complete = tot['groups_done'] == tot['groups_total']
    ok = (complete and not orphan and tot['certificates'] > 0 and tot['groups_failed'] == 0 and tot['certificates_failed'] == 0
          and tot['claims_uncovered'] == 0 and tot['leaf_claims_uncovered'] == 0)
    return {'checker_sha256': checker_sha, 'recheck_sha256': recheck_sha, 'inputs_sha256': inputs_sha,
            'passed': bool(ok), 'complete': complete,
            'orphan_claims': [list(k) for k in orphan[:5]], 'totals': tot,
            'windows_closed': nclosed, 'windows_open': nopen, 'window_report': wrep,
            'bad': [b for r in run.result.values() for b in r['bad']][:10],
            'result': 'all certificates passed, all claims covered' if ok else 'FAILED or incomplete'}


def main(argv=None):
    import signal
    import worker
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--test-run', required=True)
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--dir', required=True, help='the folder of certificate files')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    ap.add_argument('--expect-sha256', default=os.environ.get('PISOT_TEST_RECHECK_SHA256', ''),
                    help='the expected inputs_sha256; a different folder is refused')
    a = ap.parse_args(argv)
    refusal = worker.check_test_run_args(a.test_run, '', os.path.join(a.run_dir, 'results.jsonl'),
                                         os.path.join(a.run_dir, 'ckpt')) \
        or worker._run_about().refusal(os.path.join(a.run_dir, 'run.json'), a.test_run)
    if refusal:
        raise SystemExit('ERROR: ' + refusal)
    for stale in ('recheck_result.json', 'stages.json'):    # a resumed run must not show an old verdict
        try:
            os.remove(os.path.join(a.run_dir, stale))
        except OSError:
            pass
    import certify2
    import recheck
    if not os.path.isdir(a.dir):
        raise SystemExit(f'ERROR: no folder {a.dir}')
    checker_sha = recheck.checker_sha256()
    recheck_sha = sha256_of(recheck.__file__)       # the grouping and the parsing of the checker's output
    recheck.certificate_files(a.dir)                # prints the ignored names; refuses a folder with a subfolder
    planned, orphan = recheck.plan(a.dir, tempfile.mkdtemp())
    if not planned:
        raise SystemExit(f'ERROR: no certificate files in {a.dir}')
    if orphan:
        raise SystemExit(f'ERROR: claims without certificate files: {orphan[:5]}')
    cells = []
    for key, files in planned:
        c = cell_of(key, files)
        if c is None:
            raise SystemExit(f'ERROR: cannot tell which cell {os.path.basename(files[0])} belongs to; not guessing')
        cells.append(c)
    for name in ('SIGTERM', 'SIGINT', 'SIGUSR1'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), worker._on_stop_signal)
    worker._STOP['short'] = worker._STOP['patient'] = 5.0   # an unfinished group is just redone
    os.makedirs(os.path.join(a.run_dir, 'ckpt'), exist_ok=True)
    t0 = time.time()
    hashes = input_hashes(a.dir)
    if worker._STOP['sig'] is not None:
        return worker.EXIT_STOPPED
    inputs_sha, lines = inputs_digest(hashes)
    with open(os.path.join(a.run_dir, 'inputs.txt'), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    print(f'recheck run {a.test_run}: {len(hashes)} files, inputs sha256 {inputs_sha}, '
          f'checker sha256 {checker_sha} ({time.time() - t0:.0f} s to hash)', flush=True)
    if a.expect_sha256 and a.expect_sha256 != inputs_sha:
        raise SystemExit(f'ERROR: the folder hashes to {inputs_sha}, not the expected {a.expect_sha256}')

    shadow = worker.ShadowLedger(os.environ.get('PISOT_SHADOW_LEDGER_PATH') or
                                 os.path.join(a.run_dir, 'shadow_ledger.jsonl'), test_run=a.test_run)
    git_sha = worker._git_state(BASE)[0] or os.environ.get('PISOT_TEST_GIT_SHA') or None
    run_file = os.path.join(a.run_dir, 'run.json')
    details = worker.test_run_details(run_file, a.test_run)
    run = Run(a.run_dir, planned, cells, shadow, checker_sha, hashes, recheck_sha,
              expected_counts(os.environ.get('PISOT_TEST_RECHECK')))
    worker.write_run_file(run_file, {
        'v': 1, 'run_id': a.test_run, 'work': 'recheck', **details,
        't_min': min(c[1] for c in cells), 't_max': max(c[1] for c in cells),
        'workers': a.workers, 'git_sha': git_sha, 'shared': False, 'dir': os.path.basename(a.dir.rstrip('/')),
        'folder': os.environ.get('PISOT_TEST_RECHECK') or None,
        'checker_sha256': checker_sha, 'recheck_sha256': recheck_sha, 'inputs_sha256': inputs_sha, 'cells': [list(c) for c in run.by_cell]})
    shadow.emit('run_start', cpu_model=worker._cpu_model(), vcpus=os.cpu_count(), git_sha=git_sha,
                workers=a.workers, work='recheck', groups=len(planned), cells=len(run.by_cell))
    print(f'{len(planned)} groups in {len(run.by_cell)} cells, {len(run.result)} already done, '
          f'{a.workers} workers', flush=True)
    for cell in run.by_cell:
        run.close_if_done(cell)
    run.write(len(planned))                  # fresh totals at once, without a verdict: hashing took a while

    size = {i: sum(os.path.getsize(f) for f in files) for i, (_, files) in enumerate(planned)}
    todo = collections.deque(i for i in range(len(planned)) if i not in run.result)
    bytes_total = sum(size[i] for i in todo)
    ctx = multiprocessing.get_context('spawn')
    live, t1, last_write, last_say, bytes_done, broken = {}, time.time(), 0.0, time.time(), 0, False
    ex = concurrent.futures.ProcessPoolExecutor(a.workers, mp_context=ctx, initializer=_init_child)
    while (todo or live) and not broken:
        stopping = worker._STOP['sig'] is not None
        if stopping and (not live or time.time() >= worker._STOP['deadline']):
            break
        while todo and len(live) < a.workers and not stopping:
            i = todo.popleft()
            run.open_cell(cells[i])
            try:
                live[ex.submit(_check, planned[i][1])] = i
            except concurrent.futures.BrokenExecutor:
                broken = True
                break
        done, _ = concurrent.futures.wait(live, timeout=0.5, return_when=concurrent.futures.FIRST_COMPLETED)
        for fut in done:
            i = live.pop(fut)
            try:
                res = fut.result()
            except (Exception, SystemExit) as e:      # the checker itself crashed: a failed group, said loudly
                res = crash_result(e)
                if res is None:                       # the pool broke: record nothing, restart
                    broken = True
                    break
            run.finish(i, res)
            bytes_done += size[i]
            if res['rc']:
                print('GROUP FAILED', group_id(planned[i][0]), res['bad'], flush=True)
        if time.time() - last_write >= 1:
            run.dirty.update(cells[i] for i in live.values())
            run.write(len(planned))
            last_write = time.time()
        if time.time() - last_say >= PROGRESS_SEC:
            el = time.time() - t1
            eta = (el * (bytes_total - bytes_done) / bytes_done) if bytes_done else None
            tot = run.totals()
            print(f'progress: {tot["groups_done"]}/{tot["groups_total"]} groups, {tot["certificates"]} certificates '
                  f'({tot["certificates_failed"]} failed), {el:.0f} s' + (f', about {eta:.0f} s to go' if eta is not None else ''),
                  flush=True)
            last_say = time.time()
    run.write(len(planned))
    if broken:
        print('ERROR: a worker process died (out of memory?); the groups it held are not recorded, '
              'and a restart with the same run id redoes them', flush=True)
        shadow.emit('run_end', reason='pool broke', wall_sec=round(time.time() - t1, 3), stages=run.totals())
        shadow.close()
        worker._kill_pool_children()
        for p in list((ex._processes or {}).values()):
            p.kill()
        ex.shutdown(wait=False, cancel_futures=True)
        return 1
    stopped = bool(todo or live)
    out = verdict(run, orphan, checker_sha, inputs_sha, certify2.a1_range, recheck.window_report, recheck_sha)
    _write(os.path.join(a.run_dir, 'recheck_result.json'), out)
    run.write(len(planned), 'stopped' if stopped else 'passed' if out['passed'] else 'FAILED')
    shadow.emit('run_end', reason='stopped' if stopped else 'done', wall_sec=round(time.time() - t1, 3), stages=out['totals'])
    shadow.close()
    print('recheck run ' + ('stopped' if stopped else 'done') + ': ' + json.dumps(out['totals']), flush=True)
    print('RESULT:', out['result'], flush=True)
    if stopped:
        worker._kill_pool_children()
        for p in list((ex._processes or {}).values()):
            p.kill()
        ex.shutdown(wait=False, cancel_futures=True)
        return worker.EXIT_STOPPED
    ex.shutdown()
    return 0


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)        # do not wait for killed children
