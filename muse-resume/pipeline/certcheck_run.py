#!/usr/bin/env python3
"""Certificate-check run: a test run that gives a folder of certificates to the Rust checker.

  python3 certcheck_run.py --test-run ID --run-dir .../speculative/ID --certs FOLDER [--workers N]

Started by cluster/node/run.sh when PISOT_TEST_CERTS is set (docs/TEST_RUNS.md, "Check a
folder of certificates"). FOLDER is a folder on the node with the root-coordinate
certificates of analysis/root_coordinate_cuts (files root_t14_A0_L7_m0_....jsonl and
claims_*.jsonl), as their search left them.

The checker is rust/certcheck-fast, built on the node from this commit by rust/build.sh.
PISOT_TEST_CERTCHECK_MODE (a test run's --set) picks how it checks:

  fast   the fast path, with the exact checker for every record it cannot decide (default)
  exact  the original exact checker only (for speed comparisons)
  both   both on every record; a disagreement counts in "disagree" (a parity check)

The checker works through the folder one group (t, case, L, mask) at a time and reports
each finished group (CERTCHECK_PROGRESS). A group belongs to the grid cell (case, t, delta,
L): case A0 is cell A, delta 0. A cell is finished when all its groups are.

Everything is written to the run folder, in the files the status feed already reads:
run.json (the cells), ckpt/split_*.json (the cell in progress), results.jsonl (finished
cells), stages.json (totals) and shadow_ledger.jsonl (events). New: groups.jsonl, one line
per finished group with its counts, and certcheck.out, the checker's own report. A stopped
run resumes with the groups it has not finished. Nothing here counts toward the proof.
Exit codes are the worker's: 0 done (the verdict is in stages.json and the report), 75
stopped, 2 the checker could not be built or run.
"""
import argparse
import collections
import json
import os
import queue
import re
import signal
import subprocess
import sys
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(BASE))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
CRATE = 'certcheck-fast'
MODES = ('fast', 'exact', 'both')
GROUP_RE = re.compile(r'^cell (\d+) ([AB])([01]) (\d+) (\d+)$')
# loose files: leaf-mode files such as leaf_t12_B1_L4_0014.jsonl (the checker groups them by file)
FILE_RE = re.compile(r'^file [a-z0-9]*_t(\d+)_([AB])([01])_L(\d+)[_.]')
PROGRESS_SEC = 60


BUILD_TOOLS = ('m4', 'gcc', 'make', 'curl')


def folder_problem(path):
    """'' if PATH is a folder the user running this worker can list, else why not, in words for whoever
    started the run. The service user is not the person who started it: a folder under /home/<user> (mode
    750) looks missing to it, and a worker that only says "no such folder" sends the person looking for a
    typo in a path that is right."""
    path = os.path.abspath(path)
    try:
        os.stat(path)
    except FileNotFoundError:
        return 'no such folder on this node'
    except PermissionError:
        up = path
        chain = []
        while os.path.dirname(up) != up:
            up = os.path.dirname(up)
            chain.append(up)
        blocked = next((d for d in reversed(chain) if not os.access(d, os.X_OK)), os.path.dirname(path))
        return (f'the user that runs the node may not enter {blocked}, so it cannot reach this folder; '
                f'copy or hard-link the folder under the node data folder (docs/TEST_RUNS.md, "Check a folder of certificates")')
    if not os.path.isdir(path):
        return 'this is not a folder'
    if not os.access(path, os.R_OK | os.X_OK):
        return ('the user that runs the node may not list this folder; '
                'copy or hard-link it under the node data folder (docs/TEST_RUNS.md, "Check a folder of certificates")')
    return ''


def missing_build_tools(which=None):
    """The programs rust/build.sh needs that this node lacks (the service user has no sudo to add them)."""
    import shutil
    find = which or shutil.which
    return [t for t in BUILD_TOOLS if not find(t)]


def cell_of_group(name):
    """(case, t, delta, L) of a group 'cell 14 A0 7 0' or 'file leaf_t12_B1_L4_0014.jsonl';
    None for a file whose name says no cell."""
    m = GROUP_RE.match(name) or FILE_RE.match(name)
    if not m:
        return None
    t, case, delta, L = m.groups()[:4]
    return case, int(t), int(delta), int(L)


def mode_from(env):
    v = env.get('PISOT_TEST_CERTCHECK_MODE', '').strip() or 'fast'
    if v not in MODES:
        raise SystemExit(f'ERROR: PISOT_TEST_CERTCHECK_MODE must be fast, exact or both, not {v!r}')
    return v


def _write(path, data):
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f)
    os.replace(path + '.tmp', path)


def _dur(sec):
    sec = int(sec)
    return f'{sec // 3600}h{sec % 3600 // 60:02d}m' if sec >= 3600 else f'{sec // 60}m{sec % 60:02d}s'


class Run:
    """The run's plan (all groups), what is finished, and the totals the dashboard shows."""
    COUNTS = ('certs', 'certs_failed', 'claims', 'claims_uncovered', 'claims2', 'leaf_claims',
              'leaf_claims_uncovered', 'splits', 'bad_records', 'messages')

    def __init__(self, run_dir, plan, shadow=None, mode='fast'):
        self.dir, self.plan, self.shadow = run_dir, plan, shadow
        self.size = {g['name']: g['bytes'] for g in plan}
        self.cells = collections.OrderedDict()
        for g in plan:
            c = cell_of_group(g['name'])
            if c:
                self.cells.setdefault(c, []).append(g['name'])
        self.done = collections.OrderedDict()     # group name -> its line
        self.finished, self.opened = set(), set()
        self.failed_groups = []
        # Disagreements in mode both. The checker prints one count at its end, for the groups it checked in that
        # session only, so the count of earlier sessions is kept in stages.json and added to this session's.
        self.disagree_before = 0
        self.disagree_now = 0
        self.run_failed = None      # a failure of the whole run, kept in stages.json (see main)
        self.mode = mode
        self.path = os.path.join(run_dir, 'groups.jsonl')
        self._resume()

    def _resume(self):
        try:
            with open(os.path.join(self.dir, 'stages.json')) as f:
                prev = json.load(f)
            self.run_failed = prev.get('run_failed')
            self.disagree_before = int(prev.get('disagree') or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        for path, take in ((self.path, self._count), (os.path.join(self.dir, 'results.jsonl'), self._take_cell)):
            if not os.path.exists(path):
                continue
            with open(path) as f:
                for line in f:
                    try:
                        take(json.loads(line))
                    except (ValueError, KeyError, TypeError):
                        continue        # torn last line of a stopped run

    def _take_cell(self, r):
        self.finished.add((r['case'], r['t'], r['delta'], r['L']))

    def _count(self, g):
        if g['name'] in self.size and g['name'] not in self.done:
            self.done[g['name']] = g
            if g.get('failed'):
                self.failed_groups.append(g['name'])

    @property
    def disagree(self):
        """All disagreements of the run: earlier sessions plus this one."""
        return self.disagree_before + self.disagree_now

    def worst(self):
        """The least negative bound over the finished groups (exact; the checker carries it on)."""
        for g in reversed(self.done.values()):
            if g.get('worst_so_far') is not None:
                return g['worst_so_far']
        return None

    def _emit(self, event, cell, **kw):
        if self.shadow:
            self.shadow.emit(event, case=cell[0], t=cell[1], delta=cell[2], L=cell[3], **kw)

    def pending(self):
        return [g['name'] for g in self.plan if g['name'] not in self.done]

    def open_next(self):
        """Mark the cell of the next unfinished group as in progress."""
        for name in self.pending():
            c = cell_of_group(name)
            if c and c not in self.opened:
                self.opened.add(c)
                self._emit('task_claim', c, claim_kind='claim', queue_len=len(self.cells[c]))
            return

    def finish(self, g):
        with open(self.path, 'a') as f:
            f.write(json.dumps(g) + '\n')
            f.flush()
        self._count(g)
        c = cell_of_group(g['name'])
        if c:
            self._emit('cert_group', c, group=g['name'], elapsed=g.get('sec', 0), certs=g.get('certs', 0),
                       failed=bool(g.get('failed')))
            self.close_if_done(c)
        self.open_next()

    def close_if_done(self, cell):
        names = self.cells[cell]
        if cell in self.finished or any(n not in self.done for n in names):
            return
        gs = [self.done[n] for n in names]
        tot = {k: sum(g.get(k, 0) for g in gs) for k in self.COUNTS}
        row = {'case': cell[0], 't': cell[1], 'delta': cell[2], 'L': cell[3], 'Q_count': 0,
               'split': {'nodes_total': 0, 'subtasks_done': len(gs)},
               'elapsed': round(sum(g.get('sec', 0) for g in gs), 3), 'survivors': [],
               'certcheck': {**tot, 'groups': len(gs), 'failed_groups': [g['name'] for g in gs if g.get('failed')]}}
        with open(os.path.join(self.dir, 'results.jsonl'), 'a') as f:
            f.write(json.dumps(row) + '\n')
            f.flush()
        self.finished.add(cell)
        try:
            os.remove(self._ckpt(cell))
        except OSError:
            pass
        self._emit('task_finish', cell, survivors=0, elapsed=row['elapsed'])

    def _ckpt(self, cell):
        return os.path.join(self.dir, 'ckpt', 'split_%s_%d_%d_%d.json' % cell)

    def write(self, running=True, sec_now=0.0):
        for cell in self.opened - self.finished:
            names = self.cells[cell]
            done = [n for n in names if n in self.done]
            _write(self._ckpt(cell), {
                'case': cell[0], 't': cell[1], 'delta': cell[2], 'L': cell[3],
                'subtasks_done': len(done), 'queue': [0] * (len(names) - len(done)), 'nodes_total': 0,
                'surv_count': 0, 'dead_pisots': 0, 'valid_pisots': 0, 'stage': {'check': 1 if running else 0}})
        _write(os.path.join(self.dir, 'stages.json'), {**self.totals(running, sec_now), 'run_failed': self.run_failed})

    def totals(self, running=False, sec_now=0.0):
        gs = list(self.done.values())
        out = {'work': 'certs', 'total': len(self.plan), 'cells': len(self.cells), 'done': len(gs),
               'cells_done': len(self.finished), 'bytes': sum(self.size.values()),
               'bytes_done': sum(self.size[g['name']] for g in gs),
               **{k: sum(g.get(k, 0) for g in gs) for k in self.COUNTS},
               'failed_groups': self.failed_groups[:20], 'worst': self.worst(), 'disagree': self.disagree,
               # cells with a failed group, drawn red on the dashboard
               'failed_cells': sorted({'%s|%d|%d|%d' % c for c in map(cell_of_group, self.failed_groups) if c}),
               'mode': self.mode}
        sec = sum(g.get('sec', 0) for g in gs)
        out['check'] = {'entered': len(gs) + (1 if running and len(gs) < len(self.plan) else 0),
                        'settled': len(gs), 'now': 1 if running and len(gs) < len(self.plan) else 0,
                        'sec': round(sec + sec_now, 1)}
        return out


def build(rust_home, out_dir, log):
    """Build rust/certcheck-fast from this checkout; the binary's path, or None."""
    env = dict(os.environ, PISOT_RUST_HOME=rust_home)
    p = subprocess.run(['bash', os.path.join(REPO, 'rust', 'build.sh'), CRATE, out_dir], env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout.splitlines():
        log(line)
    path = os.path.join(out_dir, CRATE)
    return path if p.returncode == 0 and os.path.exists(path) else None


def _reader(stream, q, tag):
    for line in stream:
        q.put((tag, line.rstrip('\n')))
    q.put((tag, None))


def main(argv=None):
    import worker
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--test-run', required=True)
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--certs', required=True, help='a folder on this node')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    ap.add_argument('--rust-home', help='toolchain and build folder (default: <data>/rust)')
    ap.add_argument('--binary', help='use this checker binary instead of building one (tests)')
    a = ap.parse_args(argv)
    refusal = worker.check_test_run_args(a.test_run, '', os.path.join(a.run_dir, 'results.jsonl'),
                                         os.path.join(a.run_dir, 'ckpt')) \
        or worker._run_about().refusal(os.path.join(a.run_dir, 'run.json'), a.test_run)
    if refusal:
        raise SystemExit('ERROR: ' + refusal)
    mode = mode_from(os.environ)
    certs = os.path.abspath(os.path.expanduser(a.certs))
    problem = folder_problem(certs)
    if problem:
        raise SystemExit(f'ERROR: --certs {a.certs}: {problem}')
    os.makedirs(os.path.join(a.run_dir, 'ckpt'), exist_ok=True)

    def log(msg):
        print(f'certcheck run {a.test_run}: {msg}', flush=True)

    stop = {'sig': None}

    def on_signal(signum, _frame):
        stop['sig'] = signum
    for name in ('SIGTERM', 'SIGINT', 'SIGUSR1'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), on_signal)

    binary = a.binary
    if not binary:
        data = os.path.dirname(os.path.dirname(os.path.abspath(a.run_dir)))
        rust_home = a.rust_home or os.path.join(data, 'rust')
        log(f'building the checker under {rust_home} (the first time takes a few minutes)')
        binary = build(rust_home, os.path.join(a.run_dir, 'bin'), log)
        if not binary:
            log('the checker could not be built; see the lines above')
            lacking = missing_build_tools()
            if lacking:
                log('this node has no ' + ', '.join(lacking) + ': install them once as a user with sudo '
                    '(sudo apt-get install -y ' + ' '.join(BUILD_TOOLS) + '), then start the run again')
            return 2
    if stop['sig'] is not None:
        return worker.EXIT_STOPPED

    shadow = worker.ShadowLedger(os.environ.get('PISOT_SHADOW_LEDGER_PATH') or
                                 os.path.join(a.run_dir, 'shadow_ledger.jsonl'), test_run=a.test_run)
    git_sha = worker._git_state(BASE)[0] or os.environ.get('PISOT_TEST_GIT_SHA') or None
    plan_file = os.path.join(a.run_dir, 'plan.json')
    plan = json.load(open(plan_file))['groups'] if os.path.exists(plan_file) else None

    run = None
    if plan is not None:
        run = Run(a.run_dir, plan, shadow, mode)
    skip = os.path.join(a.run_dir, 'skip.txt')
    with open(skip, 'w') as f:
        f.write(''.join(n + '\n' for n in (run.done if run else ())))
    env = dict(os.environ, CERTCHECK_PROGRESS='1', CERTCHECK_SKIP=skip, CERTCHECK_MODE=mode)
    env.pop('CERTCHECK_WORST_START', None)
    if run and run.worst() is not None:
        env['CERTCHECK_WORST_START'] = run.worst()
    # A failure that belongs to the whole run (the checker ended with a failing exit code although no group failed,
    # or a run that checked nothing, "NOTHING CHECKED") is kept in stages.json. A restart skips the
    # finished groups, so the checker would end with "PARTIAL" and exit 0 and the run would read as passed.
    prev_stages = {}
    try:
        prev_stages = json.load(open(os.path.join(a.run_dir, 'stages.json')))
    except (OSError, ValueError):
        pass
    carried_failure = prev_stages.get('run_failed')
    if run and not run.pending():
        for c in run.cells:
            run.close_if_done(c)
        if prev_stages.get('result') == 'passed' and not prev_stages.get('orphans'):
            log('every group is already done')
            child = None
        else:
            child = subprocess.Popen([binary, certs, str(a.workers)], env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, bufsize=1)
    else:
        child = subprocess.Popen([binary, certs, str(a.workers)], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, bufsize=1)
    q = queue.Queue()
    out_path = os.path.join(a.run_dir, 'certcheck.out')
    t0, last, started, ended = time.time(), 0.0, time.time(), 0
    group_t0 = time.time()
    summary = {}
    if child:
        for stream, tag in ((child.stdout, 'out'), (child.stderr, 'err')):
            threading.Thread(target=_reader, args=(stream, q, tag), daemon=True).start()
    out = open(out_path, 'a')
    while child and ended < 2:
        if stop['sig'] is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(10)
            except subprocess.TimeoutExpired:
                child.kill()
        try:
            tag, line = q.get(timeout=1.0)
        except queue.Empty:
            tag, line = None, None
        if tag and line is None:
            ended += 1
        elif tag == 'out':
            out.write(line + '\n')
            out.flush()
            if line.startswith('CLAIMS WITHOUT CERTIFICATE FILES'):
                summary['orphans'] = line[:300]
                log('LOOK: ' + line[:300])
            elif line.startswith('IGNORED:'):          # entries of the folder that are not certificate files
                summary['ignored'] = line[:300]
                log('LOOK: ' + line[:300])
        elif tag == 'err':
            if line.startswith('CERTCHECK_GROUPS '):
                listed = json.loads(line.split(' ', 1)[1])['groups']
                if run is None:
                    plan = [{k: g[k] for k in ('name', 'files', 'bytes', 'claims')} for g in listed]
                    if not any(cell_of_group(g['name']) for g in plan):
                        log(f'no certificate files in {certs}')
                        child.kill()
                        return 2
                    _write(plan_file, {'certs': certs, 'groups': plan})
                    run = Run(a.run_dir, plan, shadow, mode)
                details = worker.test_run_details(os.path.join(a.run_dir, 'run.json'), a.test_run)
                ts = sorted({c[1] for c in run.cells})
                worker.write_run_file(os.path.join(a.run_dir, 'run.json'), {
                    'v': 1, 'run_id': a.test_run, 'work': 'certs', **details, 't_min': ts[0], 't_max': ts[-1],
                    'workers': a.workers, 'git_sha': git_sha, 'shared': False, 'certs': certs,
                    'certcheck_mode': mode, 'cells': [list(c) for c in run.cells]})
                shadow.emit('run_start', cpu_model=worker._cpu_model(), vcpus=os.cpu_count(), git_sha=git_sha,
                            workers=a.workers, work='certs', groups=len(run.plan), cells=len(run.cells))
                log(f'{len(run.plan)} groups in {len(run.cells)} cells, {len(run.done)} already done, '
                    f'{a.workers} threads, mode {mode}, folder {certs}')
                for c in run.cells:
                    run.close_if_done(c)
                run.open_next()
                group_t0 = time.time()
            elif line.startswith('CERTCHECK_GROUP ') and run:
                g = json.loads(line.split(' ', 1)[1])
                run.finish(g)
                group_t0 = time.time()
                if g.get('failed'):
                    log(f"LOOK: group {g['name']} FAILED: {g.get('certs_failed', 0)} certificates failed, "
                        f"{g.get('claims_uncovered', 0) + g.get('leaf_claims_uncovered', 0)} claims uncovered")
            else:
                m = re.search(r'disagreements \(CERTCHECK_MODE=both\): (\d+)', line)
                if m:
                    if run:
                        # this session's count: set, not added, so a line printed twice counts once
                        run.disagree_now = int(m.group(1))
                    summary['fast_path'] = line
                if line.startswith('FASTBUG'):
                    log('LOOK: ' + line[:300])
                elif not m:
                    log(line[:300])
        if run and time.time() - last >= 1:
            run.write(running=True, sec_now=time.time() - group_t0)
            last = time.time()
        if run and time.time() - started >= PROGRESS_SEC:
            started = time.time()
            tot = run.totals()
            el = time.time() - t0
            rate = tot['bytes_done'] / el if el > 0 else 0
            left = tot['bytes'] - tot['bytes_done']
            eta = _dur(left / rate) if rate > 0 else '?'
            log(f"{tot['done']}/{tot['total']} groups, {tot['cells_done']}/{tot['cells']} cells, "
                f"{tot['bytes_done'] / 1e6:.0f}/{tot['bytes'] / 1e6:.0f} MB, {_dur(el)} so far, ETA {eta}; "
                f"{tot['certs']} certificates, {tot['certs_failed']} failed, "
                f"{tot['claims_uncovered'] + tot['leaf_claims_uncovered']} claims uncovered")
    out.close()
    rc = child.wait() if child else 0
    if run is None:
        if stop['sig'] is not None:
            return worker.EXIT_STOPPED
        log(f'the checker ended (exit {rc}) before it listed the folder; see certcheck.out')
        return 2
    run.write(running=False)
    totals = run.totals()
    stopped = stop['sig'] is not None and (bool(run.pending()) or rc < 0)
    if not stopped and run.pending():
        log(f'the checker ended (exit {rc}) with {len(run.pending())} groups unfinished; see certcheck.out')
        shadow.emit('run_end', reason='failed', wall_sec=round(time.time() - t0, 3), stages=totals)
        shadow.close()
        return 2
    nothing = totals['certs'] + totals['claims'] + totals['leaf_claims'] == 0
    run_failed = carried_failure or run.run_failed or (
        f'the checker exited with {rc} although no group failed' if rc != 0 and not stopped and not run.failed_groups
        else 'no certificate and no claim was checked' if nothing and not stopped and not run.pending() else None)
    run.run_failed = run_failed
    if run_failed and not stopped:
        log('LOOK: the run FAILED: ' + run_failed)
    totals['result'] = 'stopped' if stopped else (
        'passed' if rc == 0 and not run.failed_groups and not run_failed else 'FAILED')
    _write(os.path.join(a.run_dir, 'stages.json'), {**run.totals(), 'result': totals['result'],
                                                    'fast_path': summary.get('fast_path'),
                                                    'orphans': summary.get('orphans'),
                                                    'ignored': summary.get('ignored'),
                                                    'run_failed': run_failed})
    shadow.emit('run_end', reason='stopped' if stopped else 'done', wall_sec=round(time.time() - t0, 3),
                stages=totals)
    shadow.close()
    log(('stopped' if stopped else 'done') + ': ' + json.dumps(totals))
    return worker.EXIT_STOPPED if stopped else 0


if __name__ == '__main__':
    sys.exit(main())
