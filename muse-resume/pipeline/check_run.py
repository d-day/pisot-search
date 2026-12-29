#!/usr/bin/env python3
"""Checker run: a test run that hands survivors, not cells, to the verifier.

  python3 check_run.py --test-run ID --run-dir .../speculative/ID --survivors FILE.jsonl

Started by cluster/node/run.sh when PISOT_TEST_SURVIVORS is set (docs/TEST_RUNS.md).
FILE has one survivor or one earlier attempt per line: {"case", "t", "delta", "L", "Q"}
and optionally "status" or "lll" (EMPTY or FOUND), the answer known so far. Lines for
one survivor are merged. A line may also have "k", a whole number: the trace is -k instead of
the search's -2 (known-answer controls, analysis/survivor_budgets/make_walk_controls.py).
FILE.csv.gz is read as analysis/survivor_stats/data/survivors.csv.gz, the whole population;
PISOT_TEST_SURVIVORS_TIER=easy|hard takes one kind of its rows, and
PISOT_TEST_SURVIVORS_PART=1/4 takes one part of any file (load_survivors says how it is cut).

Each survivor goes through pisot_solver.certify_Q_simplex exactly as in recertify.py.
The stages it passes are recorded by wrapping two functions of that module; the solver
itself is not changed:

  walk   Astra's walk with the small cap
  lll    LLL and branch-and-bound
  late   the long walk, for survivors that used up the LLL budget ("over budget")

A verifier without those functions (an old one) shows as one stage, 'check'.

Everything is written to the run folder, in the files the status feed already reads:
run.json (the cells), ckpt/split_*.json (cells in progress), results.jsonl (finished
cells) and shadow_ledger.jsonl (events). New: survivors.jsonl, one line per survivor
with its answer and the seconds of each stage, and stages.json, the totals.
PISOT_TEST_PROFILE=1 also profiles the walk stages (check_profile.py) into profile/.
PISOT_TEST_WALK=fast runs the walk in verify_fast.py; each survivor's line then has "walk",
that walk's counters. PISOT_TEST_WALK_TRACE=1 adds "walk_trace", one record per walk call
(analysis/astra/walk_trace.py), with either walk, so two runs can be compared.
Nothing here counts toward the proof. Exit codes are the worker's: 0 done, 75 stopped.
"""
import argparse
import collections
import concurrent.futures
import csv
import gzip
import inspect
import itertools
import json
import multiprocessing
import os
import re
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(BASE))
if BASE not in sys.path:
    sys.path.insert(0, BASE)
import check_profile  # noqa: E402
from check_profile import profile_from  # noqa: E402,F401  (here with the other settings)
STAGES = ('walk', 'lll', 'late', 'check')
SETTLED = ('EMPTY', 'FOUND')
TRACE_K = 2             # the search's trace is -2; a line's own "k" replaces it
TIERS = ('all', 'easy', 'hard')
_child = {}


def _csv_rows(path, tier):
    """The rows of survivors.csv.gz as survivor lines. Easy is its tier 0: the search's own inline
    check settled the survivor (analysis/survivor_stats/README.md); hard is every other tier."""
    with gzip.open(path, 'rt', encoding='utf-8', newline='') as f:
        rows = csv.reader(f)
        at = {name: i for i, name in enumerate(next(rows))}
        case, t, delta, L, Q, status, tier_at = (at[n] for n in ('case', 't', 'delta', 'L', 'Q', 'inline_status', 'tier'))
        for r in rows:
            if tier == 'all' or (r[tier_at] == '0') == (tier == 'easy'):
                yield {'case': r[case], 't': int(r[t]), 'delta': int(r[delta]), 'L': int(r[L]),
                       'Q': r[Q].split(), 'status': r[status]}


def _json_rows(path):
    with open(path) as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def trace_k_of(r):
    """The k of a survivor line or item (trace -k); the search's 2 when it has none."""
    k = r.get('k', TRACE_K)
    if isinstance(k, bool) or not isinstance(k, int):
        raise ValueError(f'k must be a whole number, not {k!r}')
    return k


def load_survivors(path, t_min=1, t_max=99, per_cell=0, tier='all', part=None):
    """[{case, t, delta, L, Q, known}], lowest t first. known is EMPTY, FOUND or None. An item has
    "k" only when its line gives one that is not 2.
    tier: easy or hard rows of a .csv.gz file only.
    part (i, n): survivor number m of the file (0, 1, ... in file order, counting each survivor of the
    tier once, before t_min, t_max and per_cell) is in part m mod n + 1. So the n parts are
    disjoint, together they are everything, and each has rows of every large cell."""
    if path.endswith('.csv.gz'):
        rows = _csv_rows(path, tier)
    elif tier != 'all':
        raise SystemExit(f'ERROR: PISOT_TEST_SURVIVORS_TIER={tier} needs a .csv.gz survivor file, not {path}')
    else:
        rows = _json_rows(path)
    items = {}
    for r in rows:
        k = trace_k_of(r)
        key = (r['t'], r['L'], r['case'], r['delta'], tuple(int(c) for c in r['Q']), k)
        it = items.get(key)
        if it is None:
            it = items[key] = {'case': r['case'], 't': r['t'], 'delta': r['delta'],
                               'L': r['L'], 'Q': list(key[4]), 'known': None}
            if k != TRACE_K:
                it['k'] = k
        for answer in (r.get('status'), r.get('lll')):
            if answer in SETTLED:
                it['known'] = answer
    if part:
        items = dict(itertools.islice(items.items(), part[0] - 1, None, part[1]))
    items = {key: it for key, it in items.items() if t_min <= key[0] <= t_max}
    out, taken = [], collections.Counter()
    for key in sorted(items):
        cell = key[:4]
        if per_cell and taken[cell] >= per_cell:
            continue
        taken[cell] += 1
        out.append(items[key])
    return out


def cell_of(it):
    return it['case'], it['t'], it['delta'], it['L']


def key_of(it):
    """What makes a survivor (an item, or its line in survivors.jsonl) one of a kind."""
    return (*cell_of(it), tuple(it['Q']), trace_k_of(it))


def identity(it):
    """The fields of an item that go in front of its answer; "k" only when it is not the search's."""
    return {k: it[k] for k in ('case', 't', 'delta', 'L', 'Q', 'known', 'k') if k != 'k' or 'k' in it}


def _init_child(queue, profile=False):
    """Import the verifier once per process and wrap its stages."""
    import signal
    for name in ('SIGTERM', 'SIGINT', 'SIGUSR1'):
        if hasattr(signal, name):       # the parent decides when to stop
            signal.signal(getattr(signal, name), signal.SIG_IGN)
    import pisot_solver
    _child.update(queue=queue, solver=pisot_solver, index=None, secs={}, profile=profile, rec=None)

    def wrap(name, stage_of):
        inner = getattr(pisot_solver, name, None)
        if inner is None:
            return False

        def timed(*a, **kw):
            stage = stage_of()
            queue.put((_child['index'], stage))
            rec = _child['rec'] if stage in ('walk', 'late') else None   # LLL is not profiled
            entered = rec.enter() if rec else False
            t0 = time.time()
            try:
                return inner(*a, **kw)
            finally:
                if rec:
                    rec.leave(entered)
                _child['secs'][stage] = _child['secs'].get(stage, 0) + time.time() - t0
        setattr(pisot_solver, name, timed)
        return True
    staged = wrap('_lll_certify', lambda: 'lll')
    wrap('_astra_attempt', lambda: 'late' if 'lll' in _child['secs'] else 'walk')
    _child['staged'] = staged


def first_hit_from(env):
    """PISOT_TEST_FIRST_HIT=1 (a test run's --set): LLL stops at its first Pisot
    solution. For hunting runs such as SPOTLIGHT; never set by proof work."""
    v = env.get('PISOT_TEST_FIRST_HIT', '').strip()
    if v not in ('', '0', '1'):
        raise SystemExit(f'ERROR: PISOT_TEST_FIRST_HIT must be 0 or 1, not {v!r}')
    return v == '1'


def bb_engine_from(env):
    """(engine, threads) from PISOT_TEST_BB (python or c) and PISOT_TEST_BB_THREADS
    (a test run's --set): which branch-and-bound loop LLL uses. Default: Python, 1."""
    eng = env.get('PISOT_TEST_BB', '').strip() or 'python'
    if eng not in ('python', 'c'):
        raise SystemExit(f'ERROR: PISOT_TEST_BB must be python or c, not {eng!r}')
    th = env.get('PISOT_TEST_BB_THREADS', '').strip() or '1'
    if not th.isdigit() or not 1 <= int(th) <= 1024:
        raise SystemExit(f'ERROR: PISOT_TEST_BB_THREADS must be a whole number from 1 to 1024, not {th!r}')
    if eng == 'python' and int(th) != 1:
        raise SystemExit('ERROR: PISOT_TEST_BB_THREADS needs PISOT_TEST_BB=c')
    return eng, int(th)


def walk_engine_from(env):
    """PISOT_TEST_WALK (a test run's --set): which implementation of Astra's walk runs,
    python (verify.check, the default) or fast (verify_fast.check, the same answers with
    integers instead of Fractions). For comparing the two in a test run only."""
    v = env.get('PISOT_TEST_WALK', '').strip() or 'python'
    if v not in ('python', 'fast'):
        raise SystemExit(f'ERROR: PISOT_TEST_WALK must be python or fast, not {v!r}')
    return v


def walk_trace_from(env):
    """PISOT_TEST_WALK_TRACE=1 (a test run's --set): record each walk call of a survivor in its
    line (walk_trace), with either walk engine, to compare two runs. Default off."""
    v = env.get('PISOT_TEST_WALK_TRACE', '').strip()
    if v not in ('', '0', '1'):
        raise SystemExit(f'ERROR: PISOT_TEST_WALK_TRACE must be 0 or 1, not {v!r}')
    return v == '1'


def survivor_choice_from(env):
    """(tier, part) from PISOT_TEST_SURVIVORS_TIER (all, easy or hard) and PISOT_TEST_SURVIVORS_PART
    (i/n, a test run's --set): which rows of the survivor file to check. Default: all of them."""
    tier = env.get('PISOT_TEST_SURVIVORS_TIER', '').strip() or 'all'
    if tier not in TIERS:
        raise SystemExit(f'ERROR: PISOT_TEST_SURVIVORS_TIER must be one of {", ".join(TIERS)}, not {tier!r}')
    v = env.get('PISOT_TEST_SURVIVORS_PART', '').strip()
    if not v:
        return tier, None
    m = re.fullmatch(r'([1-9][0-9]?)/([1-9][0-9]?)', v)
    if not m or int(m.group(1)) > int(m.group(2)):
        raise SystemExit(f'ERROR: PISOT_TEST_SURVIVORS_PART must be i/n with 1 <= i <= n <= 99, not {v!r}')
    return tier, (int(m.group(1)), int(m.group(2)))


def solver_kwargs(case, max_nodes, late_cap, walk_caps, first_hit=False, bb=('python', 1), walk='python',
                  trace_k=TRACE_K):
    """certify_Q_simplex's settings for one survivor. walk_caps[case] is the short
    walk's cap; 0 skips the walk, so LLL comes first."""
    cap = walk_caps[case]
    kw = {'trace_k': trace_k, 'max_nodes': max_nodes, 'astra_late_cap': late_cap, 'astra_cap': cap}
    if first_hit:
        kw['first_hit'] = True
    if bb != ('python', 1):
        kw['bb_engine'], kw['bb_threads'] = bb
    if walk != 'python':
        kw['walk_engine'] = walk
    if cap == 0:
        kw.update(use_astra=False, astra_cap=None)
    return kw


def walk_caps_from(env, cap_a=None, cap_b=None):
    """The short walk's cap per case: options first, then PISOT_TEST_WALK_CAP_A/_B,
    then recertify.py's. For trying other caps in a test run only."""
    import recertify
    out = {}
    for case, opt, default in (('A', cap_a, recertify.ASTRA_CAP_A), ('B', cap_b, recertify.ASTRA_CAP_B)):
        v = opt if opt is not None else env.get(f'PISOT_TEST_WALK_CAP_{case}', '').strip()
        out[case] = int(v) if str(v) != '' else default
        if out[case] < 0:
            raise SystemExit(f'ERROR: the walk cap for case {case} must be 0 or more')
    return out


def budget_from(env, name, default):
    """A whole number from PISOT_TEST_<name> (a test run's --set), else the default.
    For trying a larger LLL budget or long-walk cap in a test run only."""
    v = env.get(f'PISOT_TEST_{name}', '').strip()
    if v == '':
        return default
    if not v.isdigit() or int(v) < 1:
        raise SystemExit(f'ERROR: PISOT_TEST_{name} must be a whole number of 1 or more, not {v!r}')
    return int(v)


def _walk_stats(walk):
    """verify_fast's counters (calls, fallbacks, prefixes, sec) when the fast walk is on, else None."""
    if walk == 'python':
        return None
    import verify_fast      # pisot_solver put analysis/astra on the path
    return verify_fast.stats()


def _check(index, it, max_nodes, late_cap, walk_caps, first_hit=False, bb=('python', 1), walk='python',
           trace=False):
    _child.update(index=index, secs={})
    _child['rec'] = check_profile.Recorder() if _child.get('profile') else None
    t0 = time.time()
    if not _child['staged']:
        _child['queue'].put((index, 'check'))
    fn = _child['solver'].certify_Q_simplex
    kw = solver_kwargs(it['case'], max_nodes, late_cap, walk_caps, first_hit, bb, walk, trace_k_of(it))
    known = inspect.signature(fn).parameters
    calls = None
    if trace:                               # this survivor's own list: nothing shared, nothing to mix up
        calls = kw['walk_trace'] = []
    try:
        if 'walk_engine' in kw and 'walk_engine' not in known:
            raise RuntimeError('PISOT_TEST_WALK is set but this verifier has no walk_engine')
        if 'walk_trace' in kw and 'walk_trace' not in known:
            raise RuntimeError('PISOT_TEST_WALK_TRACE is set but this verifier has no walk_trace')
        if kw['trace_k'] != TRACE_K and 'trace_k' not in known:
            raise RuntimeError('this survivor has its own k but this verifier has no trace_k')
        before = _walk_stats(walk)
        r = fn(it['case'], it['delta'], it['Q'], **{k: v for k, v in kw.items() if k in known})
        out = {'status': r['status'], 'method': r.get('method'), 'bb_nodes': r.get('bb_nodes'),
               'leaves': r.get('leaves_checked'), 'search_complete': r.get('search_complete'),
               'prefixes': r.get('astra_prefixes'), 'pisot_solutions': r.get('pisot_solutions') or []}
        if before is not None:              # which walk ran, and what it did for this survivor
            after = _walk_stats(walk)
            out['walk'] = {'engine': walk, **{k: round(after[k] - before[k], 3) for k in after}}
    except Exception as e:                  # stays undecided; the others go on
        out = {'status': 'ERROR', 'error': repr(e)[:300]}
    if calls is not None:
        out['walk_trace'] = calls
    out['sec'] = round(time.time() - t0, 3)
    out['stage_sec'] = {k: round(v, 3) for k, v in _child['secs'].items()} or {'check': out['sec']}
    if _child['rec']:
        out['profile'] = check_profile.child_stats(_child['rec'].prof)   # the parent takes it out again
        _child['rec'] = None
    return out


class Run:
    """The run's state on disk and the totals the dashboard shows."""

    def __init__(self, run_dir, items, shadow=None):
        self.dir, self.items, self.shadow = run_dir, items, shadow
        self.cells = collections.OrderedDict()
        for i, it in enumerate(items):
            self.cells.setdefault(cell_of(it), []).append(i)
        self.left = {cell: len(idx) for cell, idx in self.cells.items()}    # survivors with no answer yet
        self.answer = {}                    # index -> record
        self.stage = {}                     # index -> stage it is in now
        self.entered = collections.Counter()
        self.settled = collections.Counter()
        self.sec = collections.Counter()
        self.opened, self.dirty = set(), set()
        self.path = os.path.join(run_dir, 'survivors.jsonl')
        self.finished = set()
        self._resume()

    def _resume(self):
        index = {key_of(it): i for i, it in enumerate(self.items)}
        results = os.path.join(self.dir, 'results.jsonl')
        for path, take in ((results, self._take_cell), (self.path, None)):
            if not os.path.exists(path):
                continue
            with open(path) as f:
                for line in f:
                    try:
                        r = json.loads(line)
                    except ValueError:
                        continue            # torn last line of a stopped run
                    if take:
                        take(r)
                        continue
                    i = index.get(key_of(r))
                    if i is not None and i not in self.answer:
                        self._count(i, r)

    def _take_cell(self, r):
        self.finished.add(cell_of(r))

    def _count(self, i, rec):
        if i not in self.answer:
            self.left[cell_of(self.items[i])] -= 1
        self.answer[i] = rec
        stages = [s for s in STAGES if s in rec.get('stage_sec', {})]
        for s in stages:
            self.entered[s] += 1
            self.sec[s] += rec['stage_sec'][s]
        if rec['status'] in SETTLED and stages:
            self.settled[stages[-1]] += 1

    def _emit(self, event, cell, **kw):
        if self.shadow:
            self.shadow.emit(event, case=cell[0], t=cell[1], delta=cell[2], L=cell[3], **kw)

    def enter(self, i, stage):
        """Survivor i reached a stage (reported by the process checking it)."""
        if i in self.answer:
            return
        cell = cell_of(self.items[i])
        self.stage[i] = stage
        self.dirty.add(cell)
        if stage == 'late':                 # out of LLL budget: the recheck event
            self._emit('recertify_start', cell, undecided=1)

    def open_cell(self, cell):
        if cell not in self.opened:
            self.opened.add(cell)
            self.dirty.add(cell)
            self._emit('task_claim', cell, claim_kind='claim', queue_len=len(self.cells[cell]))

    def finish(self, i, res):
        it = self.items[i]
        rec = {**identity(it), **res}
        with open(self.path, 'a') as f:
            f.write(json.dumps(rec) + '\n')
        self.stage.pop(i, None)
        self._count(i, rec)
        cell = cell_of(it)
        self.dirty.add(cell)
        self._emit('survivor_check', cell, status=rec['status'], method=rec.get('method'),
                   elapsed=rec['sec'], stage_sec=rec['stage_sec'])
        self.close_if_done(cell)

    def close_if_done(self, cell):
        if cell in self.finished or self.left[cell]:
            return
        recs = [self.answer[i] for i in self.cells[cell]]
        row = {'case': cell[0], 't': cell[1], 'delta': cell[2], 'L': cell[3], 'Q_count': len(recs),
               'split': {'nodes_total': 0, 'subtasks_done': len(recs)},
               'elapsed': round(sum(r['sec'] for r in recs), 3),
               'survivors': [{'Q': r['Q'], 'lll_status': r['status'],
                              **({'pisot_solutions': r['pisot_solutions']}
                                 if r.get('pisot_solutions') else {})} for r in recs]}
        with open(os.path.join(self.dir, 'results.jsonl'), 'a') as f:
            f.write(json.dumps(row) + '\n')
        self.finished.add(cell)
        try:
            os.remove(self._ckpt(cell))
        except OSError:
            pass
        self._emit('task_finish', cell, survivors=len(recs), elapsed=row['elapsed'])

    def _ckpt(self, cell):
        return os.path.join(self.dir, 'ckpt', 'split_%s_%d_%d_%d.json' % cell)

    def write(self):
        """Checkpoint files of changed cells, and the totals."""
        for cell in self.dirty & self.opened - self.finished:
            idx = self.cells[cell]
            done = [self.answer[i]['status'] for i in idx if i in self.answer]
            now = collections.Counter(self.stage[i] for i in idx if i in self.stage)
            _write(self._ckpt(cell), {
                'case': cell[0], 't': cell[1], 'delta': cell[2], 'L': cell[3],
                'subtasks_done': len(done), 'queue': [0] * (len(idx) - len(done)),
                'nodes_total': 0, 'surv_count': len(idx), 'dead_pisots': done.count('EMPTY'),
                'valid_pisots': done.count('FOUND'), 'stage': dict(now)})
        self.dirty.clear()
        _write(os.path.join(self.dir, 'stages.json'), self.totals())

    def totals(self):
        status = collections.Counter(r['status'] for r in self.answer.values())
        now = collections.Counter(self.stage.values())
        known = [r for r in self.answer.values() if r.get('known') and r['status'] in SETTLED]
        out = {'total': len(self.items), 'cells': len(self.cells), 'done': len(self.answer),
               'empty': status['EMPTY'], 'found': status['FOUND'],
               'open': len(self.answer) - status['EMPTY'] - status['FOUND'],
               'agree': sum(r['known'] == r['status'] for r in known),
               'disagree': sum(r['known'] != r['status'] for r in known)}
        for s in STAGES:
            if self.entered[s] or now[s]:
                out[s] = {'entered': self.entered[s] + now[s], 'settled': self.settled[s],
                          'now': now[s], 'sec': round(self.sec[s], 1)}
        return out


def _write(path, data):
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f)
    os.replace(path + '.tmp', path)


def main(argv=None):
    import recertify
    import signal
    import walk_selection
    import worker
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--test-run', required=True)
    ap.add_argument('--run-dir', required=True)
    ap.add_argument('--survivors', required=True, help='JSONL or .csv.gz; a relative path starts at the repository')
    ap.add_argument('--t-min', type=int, default=1)
    ap.add_argument('--t-max', type=int, default=99)
    ap.add_argument('--per-cell', type=int, default=0, help='at most this many per cell (0: all)')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    ap.add_argument('--max-nodes', type=int, help='LLL budget in nodes; default '
                    'PISOT_TEST_MAX_NODES or recertify.py\'s')
    ap.add_argument('--late-cap', type=int, help='long walk cap; default '
                    'PISOT_TEST_LATE_CAP or recertify.py\'s')
    ap.add_argument('--walk-cap-a', type=int, help='short walk cap, case A (0: no walk); default '
                    'PISOT_TEST_WALK_CAP_A or recertify.py\'s')
    ap.add_argument('--walk-cap-b', type=int, help='the same for case B')
    a = ap.parse_args(argv)
    refusal = worker.check_test_run_args(a.test_run, '', os.path.join(a.run_dir, 'results.jsonl'),
                                         os.path.join(a.run_dir, 'ckpt')) \
        or walk_selection.test_run_refusal(a.test_run) \
        or worker._run_about().refusal(os.path.join(a.run_dir, 'run.json'), a.test_run)
    if refusal:
        raise SystemExit('ERROR: ' + refusal)
    walk_caps = walk_caps_from(os.environ, a.walk_cap_a, a.walk_cap_b)
    first_hit = first_hit_from(os.environ)
    bb = bb_engine_from(os.environ)
    walk = walk_engine_from(os.environ)
    trace = walk_trace_from(os.environ)
    profile = profile_from(os.environ)
    tier, part = survivor_choice_from(os.environ)
    if a.max_nodes is None:
        a.max_nodes = budget_from(os.environ, 'MAX_NODES', recertify.DEFAULT_BUDGETS[-1])
    if a.late_cap is None:
        a.late_cap = budget_from(os.environ, 'LATE_CAP', recertify.ASTRA_LATE_CAP)
    items = load_survivors(os.path.join(REPO, a.survivors), a.t_min, a.t_max or 99, a.per_cell, tier, part)
    if not items:
        raise SystemExit(f'ERROR: no survivors for t={a.t_min}..{a.t_max} in {a.survivors}')
    os.makedirs(os.path.join(a.run_dir, 'ckpt'), exist_ok=True)

    for name in ('SIGTERM', 'SIGINT', 'SIGUSR1'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), worker._on_stop_signal)
    worker._STOP['short'] = worker._STOP['patient'] = 5.0   # an unfinished survivor is just redone
    shadow = worker.ShadowLedger(os.environ.get('PISOT_SHADOW_LEDGER_PATH') or
                                 os.path.join(a.run_dir, 'shadow_ledger.jsonl'), test_run=a.test_run)
    git_sha = worker._git_state(BASE)[0] or os.environ.get('PISOT_TEST_GIT_SHA') or None
    run_file = os.path.join(a.run_dir, 'run.json')
    details = worker.test_run_details(run_file, a.test_run)
    run = Run(a.run_dir, items, shadow)
    worker.write_run_file(run_file, {
        'v': 1, 'run_id': a.test_run, 'work': 'survivors', **details,
        't_min': min(i['t'] for i in items), 't_max': max(i['t'] for i in items),
        'workers': a.workers, 'git_sha': git_sha, 'shared': False, 'max_nodes': a.max_nodes, 'first_hit': first_hit, 'bb': list(bb), 'walk': walk, 'walk_trace': trace,
        'profile': profile, 'late_cap': a.late_cap, 'walk_caps': walk_caps, 'survivors': a.survivors, 'cells': [list(c) for c in run.cells],
        **({'survivors_tier': tier} if tier != 'all' else {}),
        **({'survivors_part': '%d/%d' % part} if part else {})})
    shadow.emit('run_start', cpu_model=worker._cpu_model(), vcpus=os.cpu_count(), git_sha=git_sha,
                workers=a.workers, work='survivors', survivors=len(items), cells=len(run.cells))
    print(f'checker run {a.test_run}: {len(items)} survivors in {len(run.cells)} cells, '
          f'{len(run.answer)} already done, {a.workers} workers, short walk caps {walk_caps}, walk {walk}, walk trace {trace}, '
          f'rows {tier}, part {"%d/%d" % part if part else "all"}', flush=True)
    for cell in run.cells:
        run.close_if_done(cell)

    ctx = multiprocessing.get_context('spawn')
    queue = ctx.SimpleQueue()
    todo = collections.deque(i for i in range(len(items)) if i not in run.answer)
    live, t0, last = {}, time.time(), 0.0
    profiles = check_profile.Profiles(a.run_dir) if profile else None
    ex = concurrent.futures.ProcessPoolExecutor(a.workers, mp_context=ctx,
                                                initializer=_init_child, initargs=(queue, profile))
    pool_broken = False
    while todo or live:
        stopping = worker._STOP['sig'] is not None
        if stopping and (not live or time.time() >= worker._STOP['deadline']):
            break
        while todo and len(live) < a.workers and not stopping:
            i = todo.popleft()
            run.open_cell(cell_of(items[i]))
            try:
                live[ex.submit(_check, i, items[i], a.max_nodes, a.late_cap, walk_caps, first_hit, bb, walk, trace)] = i
            except concurrent.futures.BrokenExecutor as exc:
                print(f'ERROR: checker pool broke while submitting: {exc!r}', flush=True)
                pool_broken = True
                break
        if pool_broken:
            break
        done, _ = concurrent.futures.wait(live, timeout=0.5,
                                          return_when=concurrent.futures.FIRST_COMPLETED)
        while not queue.empty():
            run.enter(*queue.get())
        for fut in done:
            i = live.pop(fut)
            try:
                res = fut.result()
            except concurrent.futures.BrokenExecutor as exc:
                print(f'ERROR: checker pool broke: {exc!r}', flush=True)
                pool_broken = True
                break
            it = items[i]
            if profiles:                    # before finish(): the stats do not go into survivors.jsonl
                profiles.add(cell_of(it), res.pop('profile', None))
            run.finish(i, res)
            if res['status'] == 'FOUND' or (it['known'] and res['status'] in SETTLED
                                            and res['status'] != it['known']):
                print(f"LOOK: {it['case']}{it['t']} d{it['delta']} L{it['L']} Q={it['Q']} is "
                      f"{res['status']}, known {it['known']}", flush=True)
        if pool_broken:
            break
        if time.time() - last >= 1:
            # Long checks report nothing for minutes: keep their cells fresh.
            run.dirty.update(cell_of(items[i]) for i in live.values())
            run.write()
            if profiles:
                profiles.maybe_write()
            last = time.time()
    stopped = bool(todo or live)
    if stopped or pool_broken:
        run.stage.clear()
        run.dirty.update(run.opened - run.finished)
    run.write()
    if profiles:
        profiles.write()
    if pool_broken:
        shadow.emit('run_end', reason='pool broke', wall_sec=round(time.time() - t0, 3), stages=run.totals())
        shadow.close()
        worker._kill_pool_children()
        ex.shutdown(wait=False, cancel_futures=True)
        return 1
    totals = run.totals()
    shadow.emit('run_end', reason='stopped' if stopped else 'done', wall_sec=round(time.time() - t0, 3),
                stages=totals)
    shadow.close()
    print('checker run ' + ('stopped' if stopped else 'done') + ': ' + json.dumps(totals), flush=True)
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
