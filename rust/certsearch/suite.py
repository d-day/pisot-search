#!/usr/bin/env python3
"""The certsearch test suite, as one program job (docs/JOBS.md, "Program jobs").

  python3 suite.py OUT [--workers N] [--suites gate,bench] [--search BIN --check BIN] [--list]

Builds rust/certsearch and rust/certcheck from this checkout (rust/build.sh) unless --search and
--check name binaries, then runs the steps below one after another. A step is one call of a binary.
Nothing here counts toward the proof; it tells whether this build of the search may be used.

  gate     the real-unit tests at the 937 units of data/units1.json (the search must exclude none of
           them), each repeated with residue splits (T14CUTS_M3=1) where the README says so, then the
           whole set again with CERTSEARCH_SEED=0 (warm starts off), then the wrong-trace controls,
           which must FAIL (a gate that cannot fail proves nothing). `unitexact` runs the search with
           the exact judge, which takes trace 2 only: that is ONE unit of units1.json, so it is a narrow test
  bench    three search jobs (t=14, c5,c7), with the default settings and again with CERTSEARCH_SEED=0:
           excluded counts and survivors against the references below, and every certificate
           they write through rust/certcheck (the checker of record)
  parity   the same three jobs through the Python drivers and through the Rust drivers, both outputs
           checked by certify2.py with claims, then compared (parity.py; not in the default suites)
  fin      what the retired ops/fin.sh (#494) did for t=14 after a root search, on a COPY of a finished results folder (--results,
           --windows): redo of crashed jobs, retry of the survivors, a push, the claims and the exact re-check by
           certify2.py (fin.py; not in the default suites). The three search steps share a time budget (--limit-min);
           when it is used up they stop, and the claims and the re-check still run on what exists. A search stopped
           by the budget is listed as incomplete in summary.json: it is not a failure, and it is not a full search.
  compare  a few retry jobs of the t=14 search (--results, --jobs) run through the Python engine and through the Rust
           engine, with a report of what differs (compare.py; not in the default suites; runs on its own). It
           certifies nothing: it shows whether the two searches fail on the same jobs.
  sweep    the search on the cells a shard file names (--shard), for any t, one step per cell in the file's order: the
           root driver with the cell's first polynomial set and push.py with its later sets, or level 2 once per set
           (sweep.py; not in the default suites; runs on its own). A cell is finished when its drivers finished; a
           restarted run skips finished cells; sweep-prepare runs at every start (it re-checks the shard file and
           re-pins the binary). --limit-min is optional here (default: no limit); a cell the limit stops gets no row
           and is listed as incomplete; a cell has its own cap, --cell-min (default 720). --recheck adds the exact
           re-check of every certificate (no claims), once every cell has a row: rust/certcheck-fast in mode both
           (built from this checkout like the other binaries, or --check) by default, recheck.py with
           --check-engine python. Another binary or commit than the first start's is refused without --allow-repin.
           Verdict PASSED, INCOMPLETE or FAILED.

Output, all under OUT, every file written as it is made so that a stop loses nothing:
  rows.jsonl     one line per finished step: name, ok, exit code, seconds, the summary lines
  logs/NAME.log  the step's own output
  summary.json   at the end: verdict PASSED or FAILED, counts, binaries (sha256), commit, steps failed
  bin/           the built binaries

Dashboard: inside a program job (the runner leaves program.json in the folder above OUT, or give
--feed DIR) it also writes the files of a test run there, every 10 s and at each step: run.json with
the three benchmark cells (t=14 A0 L=7, B1 L=7, B1 L=6), a ckpt file for a cell that has started,
a results.jsonl row for a finished cell (its two benchmark steps and the certificate checks have a
row), and stages.json (steps done of all, the step now, time, ETA, verdict, failed cells). The
gate has no cells; it shows in the step counter only. A failure to write these never fails a run.

Exit status, read by the job loop: 0 the suite ran to its end (the verdict is in summary.json and the
last line of the log: a FAILED verdict is still exit 0, because trying again would change nothing),
75 stopped on request (started again, it skips the steps with a row), 1 a binary could not be
built or run, 2 bad arguments. The sweep suite differs: it exits 0 only with the verdict PASSED, 3 for FAILED and 4
for INCOMPLETE (cells not searched), so that the job loop never marks such a run done. Progress: a line about every 60 s with steps done, elapsed time and an
ETA from the steps so far. A step that runs longer than --step-min (default 30) minutes is stopped and
counts as failed: that is the abandon condition.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
UNITS = os.path.join(HERE, 'data', 'units1.json')
PROGRESS_SEC = 60
EXIT_STOPPED = 75
EXIT_SWEEP_FAILED = 3      # sweep only: the run ended with a failed step (FAILED); the job loop retries it, then gives up
EXIT_SWEEP_INCOMPLETE = 4  # sweep only: the run ended with cells not searched (INCOMPLETE); likewise never a pass
EXIT_PARTIAL = 10          # sweep.py cell: stopped or skipped by the time budget, not finished
EXIT_UNDECIDED = 11        # sweep.py cell: finished, with jobs that decided nothing
CELL_MIN = 720.0           # sweep: a cell that runs longer than this (minutes, --cell-min) is stopped and fails: a hung driver
# what the failed row of a sweep cell over its cap says (README, "The time limit and stopping")
CELL_CAP_NOTE = ('. The cell went over --cell-min: this row stays failed, so this output folder never runs the cell again, '
                 'and its finished jobs are not continued here. To finish it, run it again in a new output folder with a '
                 'larger --cell-min, or split it into A_1 chunks (cells on disjoint A_1 ranges) that each fit the cap')
STOP_GRACE_SEC = 90      # a fin step gets this long to stop its search tree after SIGTERM before it is killed

# Set sizes of `unitaux` as in the README's gate.
AUX_SETS = 'none;c5;c7;c5,c7;c5,c7,c9;c5,c7,c8,c12;c5,c7,c11;c5,c7,c14,c18;c5,c7,c8,c9,c10,c12;c8;c12'
AUX_SETS_M3 = 'none;c5,c7;c5,c7,c8,c12;c5,c7,c11'
# Benchmark jobs: argv after the binary, then the references from the by-hand runs of 2026-12-23
# (excluded A1 or A2 values, surviving values). Python agreed on the third (README, Level 2).
BENCH = [
    ('root-A0-L7-c11', ['root', '14', 'A0', '7', '0', '11', '48', '58', '{d}', '400000', 'c5,c7'], 11, []),
    ('root-B1-L7-c00', ['root', '14', 'B1', '7', '0', '00', '36', '49', '{d}', '400000', 'c5,c7'], 14, []),
    ('l2-B1-L6-c10', ['l2', '14', 'B1', '6', '0', '10', '32', '{d}', '200000', 'c5,c7'], 160, [92, 93]),
]


# lines the binary prints for a violated check (the summary lines are read separately)
BAD_LINE = re.compile(r'(EXCLUDED A REAL UNIT|RULES|CONSTRAINT|IDENTITY|SIGN wrong|EQUALITY wrong|EMPTY claimed|PATTERN|ROOTS|'
                      r'VALUE differs|EXACT value|M3:|LABEL:|NOT survives|search error )')


class Step:
    """name, kind (gate, control, bench, check), argv template (BIN, CHECK, UNITS, {d}), extra environment,
    and a function (exit code, output text) -> (ok, one-line reason)."""

    def __init__(self, name, kind, argv, env=None, judge=None, wants_fail=False, mkdir=None, cell=None, cells=None, limit_min=None, shared=False,
                 partial_has_no_row=False, always=False, after=None):
        self.name, self.kind, self.argv = name, kind, argv
        self.partial_has_no_row = partial_has_no_row      # exit EXIT_PARTIAL leaves the step without a row: it is not finished
        self.always = always      # run at every start of the suite, even with a row (sweep-prepare: re-pin, re-check the run)
        self.after = list(after or [])      # run only when all these steps have a row; else no row (sweep-check after the cells)
        self.shared = shared      # the step works on all its cells together: it measures no progress of any one of them
        self.limit_min = limit_min      # this step's own abandon limit in minutes (default: --step-min); a `search` step gets the budget left
        self.cell = cell          # (case, t, delta, L) of a benchmark job: its cell on the dashboard grid
        self.cells = list(cells or ([cell] if cell else []))      # a parity step can cover several cells
        self.env = env or {}
        self.judge = judge
        self.wants_fail = wants_fail
        self.mkdir = mkdir


# Which of a search's marks this run shows on the dashboard (docs/TEST_RUNS.md, "The shared visuals"), written into
# stages.json as `shows`. A program has long steps, runs on one node and counts steps and whole cells.
SHOWS = {'action_marks': False, 'event_key': False, 'frozen_mark': False, 'peak_band': False, 'survivor_marks': False,
         'counts_steps': True}


def eta_left(took, left, running_sec):
    """Seconds still to go, or 0 for no estimate (the page then says "so far"). Each step left is taken to last as
    long as the average of the steps that ran. A step that has already run longer than that average is not an
    estimate of anything, so there is none: a figure that is already wrong is worse than none."""
    if not took or not left:
        return 0
    mean = sum(took) / len(took)
    if running_sec >= mean:
        return 0
    return round(left * mean - running_sec, 1)


def num_after(pattern, text):
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None


# What the real binary printed on 2026-12-23 (jobs certsearch-gate-1 and -2): 937 units, of which 710 are searched
# by unit/unitaux and 509 (480 searched) by unit2. A step must show its summary line with these counts, so empty
# output, zero units or a search that decided nothing cannot pass.
UNITS_N = 937
EXACT_TRACE = 2               # the trace certcheck's exact judge accepts (certcheck::rootmode::TRACE_K)
UNIT_RE = re.compile(r'^units (\d+): rule violations \d+, own-configuration failures \d+; searched (\d+), search errors (\d+)', re.M)
UNIT2_RE = re.compile(r'^units (\d+): identity failures \d+; searched (\d+), errors (\d+)', re.M)
LEAF_RE = re.compile(r'^leaf unit test, groups .*: (\d+) units, (\{[^}]*\}), REAL UNITS KILLED (\d+)', re.M)
AUX_RE = re.compile(r'^search with .*: searched (\d+), not decided within \d+ nodes (\d+), REAL UNITS EXCLUDED', re.M)
EXACT_RE = re.compile(r'^exact-judge units (\d+): level 1 searched (\d+), search errors (\d+) \(counted as not excluded\), '
                      r'real units excluded (\d+); level 2 searched (\d+), errors (\d+), real units excluded (\d+); '
                      r'trace (\d+) only, (\d+) units in the file', re.M)
AUX_UNDECIDED_MAX = 0.02     # of the searched units; the real runs had 1 of 710 (with warm starts), else 0


def counts_problem(spec, text):
    """'' if the summary line(s) of a gate step show the expected counts, else what is wrong. spec: ('unit',),
    ('unit2',), ('leaf',) or ('aux', number of polynomial sets)."""
    kind = spec[0]
    if kind in ('unit', 'unit2'):
        found = (UNIT_RE if kind == 'unit' else UNIT2_RE).findall(text)
        want = (UNITS_N, 710, 0) if kind == 'unit' else (509, 480, 0)
        if len(found) != 1:
            return 'expected one summary line, found %d' % len(found)
        if tuple(int(x) for x in found[0]) != want:
            return 'units, searched, errors are %s, expected %s' % (tuple(int(x) for x in found[0]), want)
    elif kind == 'exact':
        # The exact judge (certcheck) only takes units of its own trace, so this step covers those alone: the
        # line must name that many units, and a search error at either level is a failure here, not "not excluded".
        found = EXACT_RE.findall(text)
        if len(found) != 1:
            return 'expected one summary line, found %d' % len(found)
        units, s1, e1, _x1, _s2, e2, _x2, trace, in_file = (int(x) for x in found[0])
        try:
            with open(UNITS) as uf:
                every = json.load(uf)
        except (OSError, ValueError):
            return 'the units file cannot be read'
        want = sum(1 for x in every if x.get('k') == EXACT_TRACE)
        if want == 0:
            return 'the units file has no unit of trace %d' % EXACT_TRACE
        if (units, trace, in_file) != (want, EXACT_TRACE, len(every)):
            return 'units %d, trace %d, in file %d; expected %d, %d, %d' % (units, trace, in_file, want, EXACT_TRACE, len(every))
        if s1 < 1:
            return 'level 1 searched nothing'
        if e1 or e2:
            return 'search errors: level 1 %d, level 2 %d' % (e1, e2)
    elif kind == 'leaf':
        found = LEAF_RE.findall(text)
        if len(found) != 1:
            return 'expected one summary line, found %d' % len(found)
        try:
            survives = json.loads(found[0][1]).get('survives')
        except ValueError:
            survives = None
        if int(found[0][0]) != UNITS_N or survives != UNITS_N:
            return '%s units, survives %s, expected all %d' % (found[0][0], survives, UNITS_N)
    elif kind == 'aux':
        found = AUX_RE.findall(text)
        if len(found) != spec[1]:
            return 'expected %d polynomial sets, found %d' % (spec[1], len(found))
        for searched, undecided in found:
            if int(searched) != 710 or int(undecided) > AUX_UNDECIDED_MAX * int(searched):
                return 'searched %s, not decided %s' % (searched, undecided)
    return ''


def judge_gate(code, text, spec=None):
    """A gate step passes when the binary exits 0, no line of its output counts a violation, and (with a spec)
    its summary line shows the expected counts."""
    bad = [l for l in text.splitlines() if BAD_LINE.match(l)]
    if code != 0:
        return False, 'exit %d%s' % (code, ('; ' + bad[0][:120]) if bad else '')
    if bad:
        return False, bad[0][:160]
    if spec:
        why = counts_problem(spec, text)
        if why:
            return False, why
    # every summary line must show zero where it counts failures
    for pat in (r'real units excluded (\d+)', r'REAL UNITS EXCLUDED (\d+)', r'REAL UNITS KILLED (\d+)',
                r'own-configuration failures (\d+)', r'rule violations (\d+)', r'identity failures (\d+)'):
        for m in re.finditer(pat, text):
            if int(m.group(1)) != 0:
                return False, '%s -> %s' % (pat.split(' (')[0], m.group(1))
    m = re.search(r'failures \{([^}]*)\}', text)
    if m and re.search(r':\s*[1-9]', m.group(1)):
        return False, 'unitaux failures {%s}' % m.group(1)[:100]
    return True, ''


def judge_control(code, text):
    """A control passes when the gate FAILS the way a wrong trace must make it fail."""
    excl = len(re.findall(r'EXCLUDED A REAL UNIT', text))
    own = num_after(r'own-configuration failures (\d+)', text) or 0
    killed = num_after(r'REAL UNITS KILLED (\d+)', text) or 0
    # The binary must have got to its summary line and exited with the status of a failed check (1): a crash
    # (101) or a kill after a few lines is not the gate catching a wrong trace.
    finished = bool(UNIT_RE.search(text) or LEAF_RE.search(text) or EXACT_RE.search(text))
    if code == 1 and finished and (excl > 0 or own > 0 or killed > 0):
        return True, 'failed as it must: excluded %d, own-configuration failures %d, killed %d' % (excl, own, killed)
    return False, ('the control did NOT fail the way a wrong trace must (exit %d, summary line %s, excluded %d, own failures %d, '
                   'killed %d): the gate cannot tell' % (code, 'seen' if finished else 'MISSING', excl, own, killed))


def judge_selftest(code, text):
    return (code == 0 and 'linear program: ok' in text), ('' if code == 0 else 'exit %d' % code)


def judge_parity(code, text):
    """A parity step prints PARITY OK or PARITY FAILED on its last line (parity.py) and exits 0 or 1."""
    lines = [l for l in text.splitlines() if l.startswith('PARITY ')]
    last = lines[-1] if lines else ''
    return code == 0 and last.startswith('PARITY OK'), last[7:200] or 'no PARITY line (exit %d)' % code


def judge_fin(code, text):
    """A fin step prints FIN OK or FIN FAILED on its last line (fin.py) and exits 0 or 1. A step that the time budget
    stopped says PARTIAL in that line: it passes, and the suite lists it as incomplete."""
    lines = [l for l in text.splitlines() if l.startswith('FIN ')]
    last = lines[-1] if lines else ''
    return code == 0 and last.startswith('FIN OK'), last[4:240] or 'no FIN line (exit %d)' % code


def judge_sweep(code, text):
    """A sweep step prints SWEEP OK or SWEEP FAILED on its last line (sweep.py) and exits 0 or 1. A cell exits
    EXIT_PARTIAL when the time budget stopped it (not finished) and EXIT_UNDECIDED when it finished with jobs that decided
    nothing; both are OK lines. The exit status, not the text, says which."""
    lines = [l for l in text.splitlines() if l.startswith('SWEEP ')]
    last = lines[-1] if lines else ''
    return code in (0, EXIT_PARTIAL, EXIT_UNDECIDED) and last.startswith('SWEEP OK'), last[6:240] or 'no SWEEP line (exit %d)' % code


def budget_left(spent_sec, limit_min):
    """Minutes of the search budget not yet used: the limit less the seconds the `search` steps have run. The seconds
    are kept in OUT/budget_spent.json and include a step that a stop cut short, so a resumed run does not get them back.
    No limit (None) leaves None."""
    if limit_min is None:
        return None
    return max(0.0, limit_min - spent_sec / 60.0)


def read_spent(path):
    try:
        with open(path) as f:
            return float(json.load(f).get('sec', 0))
    except (OSError, ValueError, AttributeError, TypeError):
        return 0.0


def make_judge_bench(dirpath, want_excl, want_surv):
    def judge(code, text):
        files = [f for f in os.listdir(dirpath) if f.endswith('.res.json')] if os.path.isdir(dirpath) else []
        if code != 0 or len(files) != 1:
            return False, 'exit %d, %d result files' % (code, len(files))
        with open(os.path.join(dirpath, files[0])) as rf:
            r = json.load(rf)
        surv = r['survivors']
        surv = sorted(int(a) for a in (surv if isinstance(surv, (list, dict)) else []))
        got = (len(r['excluded']), surv)
        note = 'excluded %d, survivors %s, solves %s' % (got[0], got[1], r.get('solves'))
        if r.get('err'):
            return False, 'error %s; %s' % (str(r['err'])[:100], note)
        return (got == (want_excl, want_surv)), note + ('' if got == (want_excl, want_surv) else
                                                       ' (reference: excluded %d, survivors %s)' % (want_excl, want_surv))
    return judge


def make_judge_check(dirpath):
    """certcheck --files over the bench output. It checks every certificate on its own; the bench files hold no
    claim records, so "claims: 0 checked" is expected and the exclusions are NOT claim-checked here (README).
    The certificate count must lie between the leaves the search says it wrote and leaves plus split records,
    so a missing, stale or truncated file shows."""
    def judge(code, text):
        m = re.search(r'(\d+) checked, (\d+) failed', text)
        n, f = (int(m.group(1)), int(m.group(2))) if m else (0, -1)
        leaves = records = 0
        for root, _dirs, files in os.walk(dirpath):
            for name in files:
                if name.endswith('.res.json'):
                    with open(os.path.join(root, name)) as rf:
                        r = json.load(rf)
                    leaves += int(r.get('leaves') or 0)
                    records += int(r.get('records') or 0)
        ok = code == 0 and f == 0 and n > 0 and 'RESULT: all certificates passed' in text
        note = 'certificates %d checked, %d failed (claims are not checked here)' % (n, f)
        if ok and not leaves <= n <= leaves + records:
            return False, note + '; the result files say %d leaves and %d records' % (leaves, records)
        return ok, note
    return judge


def plan(suites, out, workers, fin=None, compare=None, sweep=None):
    """fin: for the fin suite a dict(results, windows, engine, lmin, sets, check_min, cells, search).
    compare: for the compare suite a dict(results, jobs, rs_dir).
    sweep: for the sweep suite a dict(shard, engine, cells (sweep.load_shard), rs_dir, recheck, check_min)."""
    steps = []
    thr = {'CERTSEARCH_THREADS': str(workers)}
    engine = (fin or sweep or {}).get('engine', 'rust')
    if not (suites in ({'fin'}, {'sweep'}) and engine == 'python'):          # the python engine runs no binary
        steps.append(Step('selftest', 'gate', ['{BIN}', 'selftest'], judge=judge_selftest))
    if 'gate' in suites:
        for tag, extra in (('', {}), ('-seed0', {'CERTSEARCH_SEED': '0'})):
            env = dict(thr, **extra)
            g = [
                ('unit-none', ['unit', '{U}', '-'], {}),
                ('unit-c5c7', ['unit', '{U}', 'c5,c7'], {}),
                ('unit2-c5c7', ['unit2', '{U}', 'c5,c7'], {}),
                ('unitexact-c5c7', ['unitexact', '{U}', 'c5,c7'], {}),
                ('leafunit-none', ['leafunit', '{U}', '-'], {}),
                ('leafunit-c5c7', ['leafunit', '{U}', 'c5,c7'], {}),
                ('unitaux-all', ['unitaux', '{U}', 'all', AUX_SETS, '3000'], {}),
                ('m3-unit-c5c7', ['unit', '{U}', 'c5,c7'], {'T14CUTS_M3': '1'}),
                ('m3-unit2-c5c7', ['unit2', '{U}', 'c5,c7'], {'T14CUTS_M3': '1'}),
                ('m3-unitaux-c5', ['unitaux', '{U}', 'c5', AUX_SETS_M3, '3000'], {'T14CUTS_M3': '1'}),
            ]
            for name, argv, more in g:
                spec = ('aux', len(argv[3].split(';'))) if argv[0] == 'unitaux' else \
                    ('leaf',) if argv[0] == 'leafunit' else ('exact',) if argv[0] == 'unitexact' else (argv[0],)
                steps.append(Step(name + tag, 'gate', ['{BIN}'] + argv, dict(env, **more),
                                  lambda c, t, spec=spec: judge_gate(c, t, spec)))
        # controls: a wrong trace must make the gate fail
        steps.append(Step('control-trace-plus1-unit', 'control', ['{BIN}', 'unit', '{d}/k_plus1.json', 'c5,c7'], thr,
                          judge_control, wants_fail=True))
        steps.append(Step('control-trace-plus1-leafunit', 'control', ['{BIN}', 'leafunit', '{d}/k_plus1.json', 'c5,c7'], thr,
                          judge_control, wants_fail=True))
        steps.append(Step('control-trace-minus1-unit', 'control', ['{BIN}', 'unit', '{d}/k_minus1.json', 'c5,c7'], thr,
                          judge_control, wants_fail=True))
        # the exact judge takes trace 2 only: with every unit forced to trace 2 (a tenth of them) it must exclude
        # some real unit, else it is not looking at the units at all
        steps.append(Step('control-trace-all2-unitexact', 'control', ['{BIN}', 'unitexact', '{d}/k_all2.json', 'c5,c7', '0', '10'],
                          thr, judge_control, wants_fail=True))
    if 'bench' in suites:
        for tag, extra in (('', {}), ('-seed0', {'CERTSEARCH_SEED': '0'})):
            for name, argv, we, ws in BENCH:
                d = os.path.join(out, 'bench' + tag, name)
                # argv: root|l2, t, A0|B1 (case and delta), L, ...
                cell = (argv[2][0], int(argv[1]), int(argv[2][1]), int(argv[3]))
                steps.append(Step('bench-' + name + tag, 'bench', ['{BIN}'] + [a.replace('{d}', d) for a in argv], extra,
                                  make_judge_bench(d, we, ws), mkdir=d, cell=cell))
            steps.append(Step('check-bench' + tag, 'check', ['{CHECK}', '--files', '{GLOB:' + os.path.join(out, 'bench' + tag) + '}'],
                              {}, make_judge_check(os.path.join(out, 'bench' + tag))))
    if 'parity' in suites:
        par = [sys.executable, os.path.join(HERE, 'parity.py')]
        # the dashboard cells are the benchmark cells; a cell is done when the steps of BOTH engines that touch it
        # have a row, so Python and Rust both show on the grid (the box names the step now, e.g. parity-rust-root)
        roots = [(a[2][0], int(a[1]), int(a[2][1]), int(a[3])) for _n, a, _e, _s in BENCH if a[0] == 'root']
        l2s = [(a[2][0], int(a[1]), int(a[2][1]), int(a[3])) for _n, a, _e, _s in BENCH if a[0] == 'l2']
        every = roots + l2s
        steps.append(Step('parity-prepare', 'parity', par + ['prepare', '{d}'], judge=judge_parity))
        for e in ('python', 'rust'):
            w = ['--search', '{BIN}', '--workers', str(workers)]
            steps.append(Step('parity-%s-root' % e, 'parity', par + ['root', e, '{d}'] + w, judge=judge_parity, cells=roots))
            steps.append(Step('parity-%s-l2' % e, 'parity', par + ['l2', e, '{d}'] + w, judge=judge_parity, cells=l2s))
            steps.append(Step('parity-%s-claims' % e, 'parity', par + ['claims', e, '{d}'], judge=judge_parity, cells=roots))
            steps.append(Step('parity-%s-check' % e, 'parity', par + ['check', e, '{d}', '--workers', str(workers)],
                              judge=judge_parity, cells=every))
        steps.append(Step('parity-compare', 'parity', par + ['compare', '{d}'], judge=judge_parity, cells=every))
    if 'fin' in suites:
        fn = [sys.executable, os.path.join(HERE, 'fin.py')]
        w = ['--workers', str(workers)]
        cl = fin['cells']
        prep = fn + ['prepare', '{d}', '--results', fin['results'], '--windows', fin['windows'], '--engine', fin['engine'],
                     '--lmin', str(fin['lmin']), '--sets', fin['sets']]
        if fin['engine'] == 'rust':
            prep += ['--search', '{BIN}']
        if fin.get('rs_dir'):
            prep += ['--rs-dir', fin['rs_dir']]
        # Every fin step works on the whole results folder, none on one cell, so the cells share one progress.
        steps.append(Step('fin-prepare', 'fin', prep, judge=judge_fin, cells=cl, limit_min=120, shared=True))
        for name in ('redo', 'fallback', 'push'):
            steps.append(Step('fin-' + name, 'search', fn + [name, '{d}', '--budget-min', '{BUDGET}'] + w, judge=judge_fin, cells=cl, shared=True))
        steps.append(Step('fin-claims', 'fin', fn + ['claims', '{d}'], judge=judge_fin, cells=cl, limit_min=30, shared=True))
        steps.append(Step('fin-check', 'fin', fn + ['check', '{d}'] + w, judge=judge_fin, cells=cl, limit_min=fin['check_min'], shared=True))
    if 'compare' in suites:
        cp = [sys.executable, os.path.join(HERE, 'compare.py')]
        prep = cp + ['prepare', '{d}', '--results', compare['results'], '--search', '{BIN}']
        if compare.get('jobs'):
            prep += ['--jobs', compare['jobs']]
        if compare.get('rs_dir'):
            prep += ['--rs-dir', compare['rs_dir']]
        prep += ['--engines', ','.join(compare['engines'])]
        if compare.get('maxnodes'):
            prep += ['--maxnodes', str(compare['maxnodes']), '--sets', compare['sets']]
        if compare.get('diag'):
            prep += ['--diag', '--diag-progress', str(compare['diag_progress'])]
        # The jobs are not cells of the grid: the steps show in the step counter only, as the gate does.
        steps.append(Step('compare-prepare', 'fin', prep, judge=judge_fin, limit_min=30))
        for e in compare['engines']:
            steps.append(Step('compare-' + e, 'search', cp + ['run', '{d}', '--engine', e, '--budget-min', '{BUDGET}', '--workers', str(workers)], judge=judge_fin))
        steps.append(Step('compare-report', 'fin', cp + ['report', '{d}'], judge=judge_fin, limit_min=10))
    if 'sweep' in suites:
        sw = [sys.executable, os.path.join(HERE, 'sweep.py')]
        prep = sw + ['prepare', '{d}', '--shard', sweep['shard'], '--engine', sweep['engine']]
        if sweep['engine'] == 'rust':
            prep += ['--search', '{BIN}']
        if sweep.get('rs_dir'):
            prep += ['--rs-dir', sweep['rs_dir']]
        if sweep.get('allow_repin'):
            prep += ['--allow-repin']
        check_engine = sweep.get('check_engine', 'rust')
        prep += ['--check-engine', check_engine]
        if sweep.get('recheck') and check_engine == 'rust':
            prep += ['--check', '{CHECK}']          # rust/certcheck-fast of this checkout, pinned by prepare
        steps.append(Step('sweep-prepare', 'fin', prep, judge=judge_sweep, limit_min=30, always=True))
        if not sweep.get('shard_sha256'):
            with open(sweep['shard'], 'rb') as sf:
                sweep['shard_sha256'] = hashlib.sha256(sf.read()).hexdigest()
        # One step per cell of the shard file, in its order; each is the cell of the grid it belongs to. Several cells of
        # the file can fall on one square of the grid (two masks, or root and level 2): the square is done when all are.
        for c in sweep['cells']:
            steps.append(Step('sweep-' + c['id'], 'search', sw + ['cell', '{d}', '--cell', str(c['n']), '--workers', str(workers),
                                                                  '--budget-min', '{BUDGET}', '--shard-sha256', sweep['shard_sha256'],
                                                                  '--cell-id', c['id']],
                              judge=judge_sweep, cells=[tuple(c['grid'])], partial_has_no_row=True, limit_min=sweep.get('cell_min', CELL_MIN)))
        if sweep.get('recheck'):
            # No cells: the grid fills as the cells finish, and a failed check shows in the box and the verdict.
            # Only once every cell has a row: a check of fewer cells must not stand for the whole run after a restart.
            chk = sw + ['check', '{d}', '--workers', str(workers)]
            if sweep.get('stall_min') is not None:
                chk += ['--stall-min', '%g' % sweep['stall_min']]
            steps.append(Step('sweep-check', 'fin', chk, judge=judge_sweep,
                              limit_min=sweep['check_min'], after=['sweep-' + c['id'] for c in sweep['cells']]))
    return steps


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()[:16]


def build(crate, out_bin, log):
    p = subprocess.run(['bash', os.path.join(REPO, 'rust', 'build.sh'), crate, out_bin],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in p.stdout.splitlines():
        log(line)
    path = os.path.join(out_bin, crate)
    return path if p.returncode == 0 and os.path.exists(path) else None


def write_json(path, data):
    with open(path + '.tmp', 'w') as f:
        json.dump(data, f, indent=1)
    os.replace(path + '.tmp', path)


def dur(sec):
    sec = int(sec)
    return '%dh%02dm' % (sec // 3600, sec % 3600 // 60) if sec >= 3600 else '%dm%02ds' % (sec // 60, sec % 60)


def commit(out=None):
    """The commit the suite runs from. A program job's checkout has no .git, but the harness writes the
    commit to program.json next to the output folder, so that comes first; then git; '' if neither."""
    if out:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(out)), 'program.json')) as f:
                sha = str(json.load(f).get('sha', ''))
            if len(sha) == 40 and all(c in '0123456789abcdef' for c in sha):
                return sha
        except (OSError, ValueError, AttributeError):
            pass
    for var in ('PISOT_CODE',):
        top = os.environ.get(var)
        if top:
            try:
                return subprocess.run(['git', '-C', top, 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
            except OSError:
                pass
    try:
        return subprocess.run(['git', '-C', REPO, 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    except OSError:
        return ''


FEED_SEC = 10         # how often the dashboard files are refreshed (a checkpoint file older than 15 minutes counts as idle)


class Feed:
    """The files the dashboard reads for a test run, written next to {out} (the run folder, which the program
    runner makes). They are the files the certificate-check run writes, so the grid and the box fill in the
    same way (muse-resume/pipeline/watch_status.py):

      run.json      the cells of the run: the three benchmark jobs, which are cells at t=14 (the gate has none)
      ckpt/         one file for a cell that has started and is not finished: the cell is shown as active
      results.jsonl one row for a finished cell (all of its steps have a row), which turns it to done
      stages.json   the box: steps done of all, the step now, time, ETA, the verdict, failed cells

    A cell is finished when its two benchmark steps (default and warm starts off) and the checks of the
    certificates have a row. Nothing here is read back by the suite and a failure to write is ignored: the
    feed must never fail a run."""

    def __init__(self, folder, steps, done, t0):
        self.dir, self.steps, self.done, self.t0 = folder, steps, done, t0
        self.cells, self.of = [], {}
        checks = [s.name for s in steps if s.kind == 'check']
        for s in steps:
            for cell in s.cells:
                if cell not in self.of:
                    self.of[cell] = []
                    self.cells.append(cell)
                self.of[cell].append(s.name)
        for c in self.cells:
            self.of[c] += checks
        # Cells whose every step works on all of them together: the dashboard draws them as one row, not as
        # as many identical bars (stages.json, shared_cells).
        own = {c for s in steps for c in s.cells if not s.shared}
        self.shared_cells = [c for c in self.cells if c not in own and not checks]
        self.lock = threading.Lock()
        self.now, self.since, self.result = '', 0.0, 'running'
        self.finished = set()
        self.extra = {}           # more fields for stages.json (sweep: recheck, undecided)

    def start(self, result='running'):
        with self.lock:
            self.result = result
            try:
                os.makedirs(os.path.join(self.dir, 'ckpt'), exist_ok=True)
                path = os.path.join(self.dir, 'run.json')
                try:
                    with open(path) as f:
                        info = json.load(f)
                except (OSError, ValueError):
                    info = {}
                info.update(work='program', cells=[list(c) for c in self.cells], v=1, shared=False)
                info.setdefault('run_id', os.path.basename(self.dir))
                if self.cells:
                    info.update(t_min=min(c[1] for c in self.cells), t_max=max(c[1] for c in self.cells))
                write_json(path, info)
                self.finished = self._rows_written()
            except (OSError, ValueError):
                pass
        self.write()

    def _rows_written(self):
        out = set()
        try:
            with open(os.path.join(self.dir, 'results.jsonl')) as f:
                for line in f:
                    try:
                        r = json.loads(line)
                        out.add((r['case'], r['t'], r['delta'], r['L']))
                    except (ValueError, KeyError):
                        continue
        except OSError:
            pass
        return out

    def begin(self, step):
        with self.lock:
            self.now, self.since = step.name, time.time()
        self.write()

    def end(self):
        with self.lock:
            self.now = ''
        self.write()

    def finish(self, result):
        with self.lock:
            self.now, self.result = '', result
        self.write()

    def _checks_failed(self):
        return any(s.kind == 'check' and s.name in self.done and not self.done[s.name]['ok'] for s in self.steps)

    def write(self):
        try:
            self._write()
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _write(self):
        with self.lock:
            now = time.time()
            failed_cells, cells_done = [], 0
            for c in self.cells:
                names = self.of[c]
                got = [n for n in names if n in self.done]
                bad = [n for n in got if not self.done[n]['ok']]
                if bad or (self._checks_failed()):
                    failed_cells.append('%s|%d|%d|%d' % c)
                ckpt = os.path.join(self.dir, 'ckpt', 'split_%s_%d_%d_%d.json' % c)
                if len(got) == len(names):
                    if c not in self.finished:
                        row = {'case': c[0], 't': c[1], 'delta': c[2], 'L': c[3], 'Q_count': 0,
                               'split': {'nodes_total': 0, 'subtasks_done': len(names)},
                               'elapsed': round(sum(self.done[n].get('sec', 0) for n in names), 3), 'survivors': [],
                               'program': {'steps': names, 'failed': bad}}
                        with open(os.path.join(self.dir, 'results.jsonl'), 'a') as f:
                            f.write(json.dumps(row) + '\n')
                            f.flush()
                        self.finished.add(c)
                    try:
                        os.remove(ckpt)
                    except OSError:
                        pass
                    cells_done += 1
                elif got or self.now in names:
                    write_json(ckpt, {'case': c[0], 't': c[1], 'delta': c[2], 'L': c[3], 'subtasks_done': len(got),
                                      'queue': [0] * (len(names) - len(got)), 'nodes_total': 0, 'surv_count': 0,
                                      'dead_pisots': 0, 'valid_pisots': 0, 'stage': {}})
            fin = [s for s in self.steps if s.name in self.done]
            took = [self.done[s.name]['sec'] for s in fin if self.done[s.name].get('ran') and self.done[s.name].get('sec') is not None]
            left = len(self.steps) - len(fin)
            bad_steps = [s.name for s in fin if not self.done[s.name]['ok']]
            now_sec = round(now - self.since, 1) if self.now else 0
            write_json(os.path.join(self.dir, 'stages.json'), dict({
                'work': 'program', 'total': len(self.steps), 'done': len(fin), 'failed': len(bad_steps),
                'failed_steps': bad_steps[:20], 'failed_cells': failed_cells, 'cells': len(self.cells), 'cells_done': cells_done,
                'shared_cells': ['%s|%d|%d|%d' % c for c in self.shared_cells], 'shows': SHOWS,
                'now': self.now, 'now_sec': now_sec,
                'sec': round(now - self.t0, 1), 'eta_sec': eta_left(took, left, now_sec),
                'result': self.result}, **self.extra))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('out')
    ap.add_argument('--workers', type=int, default=os.cpu_count() or 1)
    ap.add_argument('--suites', default='gate,bench', help='comma list of gate, bench, parity, fin, compare, sweep')
    ap.add_argument('--search', help='a certsearch binary (default: build rust/certsearch)')
    ap.add_argument('--check', help='bench: a certcheck binary (default: build rust/certcheck); sweep with the rust check engine: '
                                    'a certcheck-fast binary (default: build rust/certcheck-fast)')
    ap.add_argument('--step-min', type=float, default=30.0, help='a step that runs longer is stopped and fails')
    ap.add_argument('--results', help='fin: the folder of a finished t=14 root search (copied, never changed)')
    ap.add_argument('--windows', help='fin: the windows file of that search')
    ap.add_argument('--engine', default='rust', choices=('rust', 'python'), help='fin, sweep: the search engine (default rust)')
    ap.add_argument('--limit-min', type=float, help='fin, compare: minutes the search steps may use together (default 60); '
                                                    'sweep: the same, but the default is no limit')
    ap.add_argument('--shard', help='sweep: the shard file, the cells to search (format: sweep.py)')
    ap.add_argument('--recheck', action='store_true', help='sweep: re-check every certificate exactly after the cells (see --check-engine)')
    ap.add_argument('--check-engine', default='rust', choices=('rust', 'python'),
                    help='sweep: the exact re-check of --recheck: rust (default; rust/certcheck-fast built from this checkout, or '
                         '--check, in mode both) or python (recheck.py, i.e. certify2.py; for small runs and for parity)')
    ap.add_argument('--cell-min', type=float, default=CELL_MIN, help='sweep: a cell that runs longer is stopped and fails (default %g)' % CELL_MIN)
    ap.add_argument('--check-stall-min', type=float, help='sweep, python check engine: stop a folder whose recheck.py prints '
                                                          'nothing and idles this many minutes (default 10; 0: off)')
    ap.add_argument('--allow-repin', action='store_true', help='sweep: go on although the binary or the commit differs from the '
                                                               'first start of this output folder (refused without it)')
    ap.add_argument('--rs-dir', help='fin: a folder of rs_*.py drivers to use instead of this checkout\'s (tests)')
    ap.add_argument('--lmin', type=int, default=7, help='fin: the push works on L at or above this')
    ap.add_argument('--sets', default='c5,c7,c11;c5,c7,c14,c18;c5,c7,c11,c14,c18', help='fin: polynomial sets of the push, or - for no push')
    ap.add_argument('--check-min', type=float, default=120.0, help='fin, sweep: the exact re-check is abandoned after this many minutes')
    ap.add_argument('--jobs', help='compare: retry jobs CASE:L:MASK:CLASS:A1 separated by ; (default: the seven that ended in a run error in the first fin run)')
    ap.add_argument('--compare-engines', default='rust,python', help='compare: rust, python or rust,python (default both)')
    ap.add_argument('--maxnodes', type=int, help='compare: run the push driver on the jobs with this node limit and --sets, not the retry driver (one engine alone is the point)')
    ap.add_argument('--diag', action='store_true', help='compare: the rust engine also writes diagnostics of the cell where an attempt stops (output only; off by default)')
    ap.add_argument('--diag-progress', type=int, default=5000, help='compare, with --diag: heartbeat every this many solves')
    ap.add_argument('--list', action='store_true', help='print the steps and stop')
    ap.add_argument('--feed', help='the run folder whose run.json, ckpt/, results.jsonl and stages.json the dashboard '
                                   'reads (default: the folder above OUT, when the program runner left program.json there)')
    a = ap.parse_args(argv)
    suites = {s for s in a.suites.split(',') if s}
    if not suites <= {'gate', 'bench', 'parity', 'fin', 'compare', 'sweep'} or not suites:
        print('ERROR: --suites is a comma list of gate, bench, parity, fin, compare, sweep', file=sys.stderr)
        return 2
    for alone in ('compare', 'sweep'):
        if alone in suites and suites != {alone}:
            print('ERROR: the %s suite runs on its own: --suites %s' % (alone, alone), file=sys.stderr)
            return 2
    limit_min = a.limit_min if a.limit_min is not None else (None if suites == {'sweep'} else 60.0)
    out = os.path.abspath(a.out)
    sweep = None
    if 'sweep' in suites:
        if not a.shard:
            print('ERROR: the sweep suite needs --shard FILE', file=sys.stderr)
            return 2
        import sweep as sweepmod
        try:
            _doc, cells = sweepmod.load_shard(a.shard)
        except sweepmod.ShardError as ex:
            print('ERROR: the shard file %s is refused: %s' % (a.shard, ex), file=sys.stderr)
            return 2
        sweep = dict(shard=os.path.abspath(a.shard), engine=a.engine, cells=cells, rs_dir=a.rs_dir, recheck=a.recheck, check_min=a.check_min,
                     cell_min=a.cell_min, allow_repin=a.allow_repin, stall_min=a.check_stall_min, check_engine=a.check_engine)
    fin = None
    if 'fin' in suites:
        if not (a.results and a.windows):
            print('ERROR: the fin suite needs --results and --windows', file=sys.stderr)
            return 2
        try:
            with open(a.windows) as wf:
                import fin as finmod
                cells = finmod.cells_of(json.load(wf))
        except (OSError, ValueError) as ex:
            print('ERROR: the windows file cannot be read: %r' % (ex,), file=sys.stderr)
            return 2
        if not cells:
            print('ERROR: the windows file has no cell of t=14', file=sys.stderr)
            return 2
        fin = dict(results=os.path.abspath(a.results), windows=os.path.abspath(a.windows), engine=a.engine, lmin=a.lmin, sets=a.sets,
                   check_min=a.check_min, cells=cells, rs_dir=a.rs_dir)
    compare = None
    if 'compare' in suites:
        if not a.results:
            print('ERROR: the compare suite needs --results', file=sys.stderr)
            return 2
        try:
            import compare as cmpmod
            cmpmod.parse_jobs(a.jobs or cmpmod.DEFAULT_JOBS)
            engines = cmpmod.parse_engines(a.compare_engines)
            if a.maxnodes is not None:
                cmpmod.parse_sets(a.maxnodes, a.sets)
        except ValueError as ex:
            print('ERROR: %s' % ex, file=sys.stderr)
            return 2
        compare = dict(results=os.path.abspath(a.results), jobs=a.jobs, rs_dir=a.rs_dir, engines=engines, maxnodes=a.maxnodes, sets=a.sets,
                       diag=a.diag, diag_progress=a.diag_progress)
    steps = plan(suites, out, max(1, a.workers), fin, compare, sweep)
    if a.list:
        for s in steps:
            print('%-34s %-8s %s' % (s.name, s.kind, ' '.join(s.argv)))
        return 0
    os.makedirs(os.path.join(out, 'logs'), exist_ok=True)
    done = {}
    t0 = time.time()
    spent_path = os.path.join(out, 'budget_spent.json')
    spent = {'sec': read_spent(spent_path)}
    folder = os.path.abspath(a.feed) if a.feed else os.path.dirname(out)
    feed = Feed(folder, steps, done, t0) if a.feed or os.path.exists(os.path.join(folder, 'program.json')) else None
    if feed:
        feed.start('building')

    def log(msg):
        print('certsearch suite: ' + msg, flush=True)

    stop = {'sig': None, 'child': None}

    def on_signal(signum, _frame):
        stop['sig'] = signum
        if stop['child'] and stop['child'].poll() is None:
            stop['child'].terminate()
    for name in ('SIGTERM', 'SIGINT', 'SIGUSR1'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), on_signal)

    bins = {}
    # CHECK: rust/certcheck for the bench, rust/certcheck-fast (it has CERTCHECK_MODE=both) for the sweep's exact re-check
    sweep_check = bool(sweep and sweep['recheck'] and sweep['check_engine'] == 'rust')
    check_crate = 'certcheck-fast' if sweep_check else 'certcheck'
    for crate, given, key in (('certsearch', a.search, 'BIN'), (check_crate, a.check, 'CHECK')):
        if key == 'CHECK' and 'bench' not in suites and not sweep_check:
            continue
        if key == 'BIN' and suites in ({'fin'}, {'sweep'}) and a.engine == 'python':
            continue                       # the python engine runs no binary
        if given:
            bins[key] = os.path.abspath(given)
        else:
            log('building %s from this checkout (the first time takes a few minutes)' % crate)
            bins[key] = build(crate, os.path.join(out, 'bin'), log)
        if not bins[key] or not os.path.exists(bins[key]):
            log('%s could not be built or found; see the lines above' % crate)
            if feed:
                feed.finish('FAILED')
            return 1
    if stop['sig'] is not None:
        if feed:
            feed.finish('stopped')
        return EXIT_STOPPED

    # the controls need the units with a wrong trace
    if 'gate' in suites:
        with open(UNITS) as uf:
            u = json.load(uf)
        for name, f in (('k_plus1', lambda x: dict(x, k=x['k'] + 1)), ('k_minus1', lambda x: dict(x, k=x['k'] - 1)),
                        ('k_all2', lambda x: dict(x, k=EXACT_TRACE))):
            p = os.path.join(out, name + '.json')
            if not os.path.exists(p):
                write_json(p, [f(x) for x in u])
    rows_path = os.path.join(out, 'rows.jsonl')
    if os.path.exists(rows_path):
        with open(rows_path) as rf:
            for line in rf:
                try:
                    r = json.loads(line)
                    done[r['name']] = r
                except (ValueError, KeyError):
                    continue          # torn last line of a stopped run
    torn = False
    if os.path.exists(rows_path) and os.path.getsize(rows_path):
        with open(rows_path, 'rb') as rf:
            torn = not rf.read().endswith(b'\n')
    if torn:
        with open(rows_path, 'a') as f:     # a torn last row: end its line, so the next row starts on its own
            f.write('\n')
    log('%d steps (%s); %d already have a row; binaries %s' % (
        len(steps), ','.join(sorted(suites)), len(done), ', '.join('%s %s' % (k, sha(v)) for k, v in bins.items())))

    if feed:
        feed.start('running')
    bin_sha = {}
    state = {'cur': '', 'since': 0.0, 'stop': False}

    def heartbeat():
        waited = 0
        while not state['stop']:
            time.sleep(FEED_SEC)
            if state['stop']:
                return
            if feed:
                feed.write()          # the time of the step now, the ETA, and a fresh checkpoint file
            waited += FEED_SEC
            if waited < PROGRESS_SEC:
                continue
            waited = 0
            fin = [s for s in steps if s.name in done]
            el = time.time() - t0
            took = [done[s.name]['sec'] for s in fin if done[s.name].get('sec') is not None and done[s.name].get('ran')]
            left = len(steps) - len(fin)
            eta = dur(left * sum(took) / len(took)) if took else '?'
            bad = sum(1 for s in fin if not done[s.name]['ok'])
            log('%d/%d steps, %s so far, ETA %s; now %s (%s); %d failed' % (
                len(fin), len(steps), dur(el), eta, state['cur'] or '-', dur(time.time() - state['since']), bad))
    threading.Thread(target=heartbeat, daemon=True).start()

    for s in steps:
        if s.name in done and not s.always:
            continue
        if stop['sig'] is not None:
            break
        if s.after and not all(n in done for n in s.after):
            log('not run %s: %d of the steps it covers have no row yet' % (s.name, sum(1 for n in s.after if n not in done)))
            continue
        argv = []
        left_min = budget_left(spent['sec'], limit_min)
        for x in s.argv:
            x = x.replace('{BIN}', bins.get('BIN', '')).replace('{CHECK}', bins.get('CHECK', '')).replace('{U}', UNITS)
            x = x.replace('{d}', out).replace('{BUDGET}', 'none' if left_min is None else '%.3f' % left_min)
            m = re.match(r'\{GLOB:(.*)\}$', x)
            if m:
                import glob
                fs = sorted(glob.glob(os.path.join(m.group(1), '**', '*.jsonl'), recursive=True))
                if not fs:
                    argv = None
                    break
                argv.extend(fs)
            else:
                argv.append(x)
        if s.mkdir:
            # the search returns a result file it finds in the folder: start from an empty one, so a rerun
            # (rows removed, binary rebuilt) is judged on its own output
            shutil.rmtree(s.mkdir, ignore_errors=True)
            os.makedirs(s.mkdir, exist_ok=True)
        env = dict(os.environ, **s.env)
        state['cur'], state['since'] = s.name, time.time()
        if feed:
            feed.begin(s)
        t1 = time.time()
        text, code, why = '', -1, ''
        if argv is None:
            why = 'no certificate files to check'
        else:
            logpath = os.path.join(out, 'logs', s.name + '.log')
            with open(logpath, 'w') as lf:
                child = subprocess.Popen(argv, env=env, stdout=lf, stderr=subprocess.STDOUT, text=True)
                stop['child'] = child
                try:
                    # a search step stops itself at its budget; the suite's limit is that budget plus a few minutes of grace
                    # with no limit (sweep without --limit-min) a search step has no cap: a cell may run for hours
                    # a sweep cell also has its own cap (--cell-min), so a hung driver does not run to the node's budget
                    if s.kind == 'search':
                        caps = [c for c in (None if left_min is None else left_min + 5.0, s.limit_min) if c is not None]
                        cap = min(caps) if caps else None
                    else:
                        cap = s.limit_min or a.step_min
                    code = child.wait(timeout=None if cap is None else cap * 60)
                except subprocess.TimeoutExpired:
                    if s.kind in ('fin', 'search'):
                        child.terminate()        # fin.py stops its search tree on SIGTERM; killing it outright would leave that tree running
                        try:
                            child.wait(timeout=STOP_GRACE_SEC)
                        except subprocess.TimeoutExpired:
                            child.kill()
                    else:
                        child.kill()
                    child.wait()
                    why = 'stopped after %g minutes (the abandon condition)' % cap
                    if s.partial_has_no_row and cap == s.limit_min:
                        why += CELL_CAP_NOTE
                stop['child'] = None
            if s.kind == 'search':
                spent['sec'] += time.time() - t1
                write_json(spent_path, spent)
            if stop['sig'] is not None:
                break           # no row for a step that was cut short by a stop
            with open(logpath, errors='replace') as lf2:
                text = lf2.read()
        if why:
            ok, note = False, why
        else:
            try:
                ok, note = s.judge(code, text)
            except Exception as e:      # a judge that cannot read the output counts as a failure
                ok, note = False, 'could not read the output: %r' % (e,)
        if s.partial_has_no_row and ok and code == EXIT_PARTIAL:
            # a sweep cell stopped (or skipped) by the time budget is not finished: no row, so it shows as incomplete
            if feed:
                feed.end()
            log('left unfinished %s (%s): %s' % (s.name, dur(time.time() - t1), note))
            continue
        lines = [l for l in text.splitlines() if l.strip()]
        row = {'name': s.name, 'kind': s.kind, 'ok': bool(ok), 'exit': code, 'sec': round(time.time() - t1, 2), 'ran': True,
               'note': note, 'cmd': argv and [os.path.basename(argv[0])] + argv[1:6], 'env': s.env,
               'binary': argv and bin_sha.setdefault(argv[0], sha(argv[0]) if os.path.exists(argv[0]) else None),
               'tail': [l[:200] for l in lines[-4:]]}
        with open(rows_path, 'a') as f:
            f.write(json.dumps(row) + '\n')
            f.flush()
            os.fsync(f.fileno())
        done[s.name] = row
        if feed:
            feed.end()
        log('%s %s (%s)%s' % ('ok  ' if ok else 'FAIL', s.name, dur(row['sec']), (': ' + note) if note else ''))
        if s.always and not ok:
            log('%s failed: no later step runs; started again, it runs first again' % s.name)
            break
    state['stop'] = True
    left = [s.name for s in steps if s.name not in done]
    if stop['sig'] is not None and left:
        log('stopped with %d steps left' % len(left))
        if feed:
            feed.finish('stopped')
        return EXIT_STOPPED
    failed = [s.name for s in steps if s.name in done and not done[s.name]['ok']]
    # a step with no row here is a sweep cell that the time budget left unfinished, or a step after one
    # (a fin search step says PARTIAL in its note and exits 0; a sweep cell exits EXIT_PARTIAL and gets no row at all)
    incomplete = [s.name for s in steps if s.name not in done or (s.kind == 'search' and not s.partial_has_no_row
                                                                  and 'PARTIAL' in (done[s.name].get('note') or ''))]
    extra = {}
    if suites == {'sweep'}:
        # A sweep is only PASSED when every cell was searched to its end and nothing failed; anything else says so in the
        # verdict, on the dashboard and in the exit status (the job loop retries a non-zero status, then gives the job up).
        verdict = 'FAILED' if failed else 'INCOMPLETE' if incomplete else 'PASSED'
        result = {'FAILED': 'FAILED', 'INCOMPLETE': 'INCOMPLETE', 'PASSED': 'passed'}[verdict]
        status = {'FAILED': EXIT_SWEEP_FAILED, 'INCOMPLETE': EXIT_SWEEP_INCOMPLETE, 'PASSED': 0}[verdict]
        chk = done.get('sweep-check')
        extra = dict(recheck='not asked (no exact re-check ran)' if not any(s.name == 'sweep-check' for s in steps)
                     else 'not run (cells left)' if chk is None else 'passed' if chk['ok'] else 'FAILED',
                     undecided=[s.name for s in steps if s.name in done and done[s.name].get('exit') == EXIT_UNDECIDED])
        try:
            import sweep as sweepmod
            extra.update(sweepmod.run_report(out))        # repinned cells, binary_history, commit_history (pins.json, cell.json)
        except Exception as e:                            # the report must not stop the verdict from being written
            extra['report_error'] = repr(e)[:200]
    else:
        verdict = 'PASSED' if not failed else 'FAILED'
        result, status = ('passed' if not failed else 'FAILED'), 0
    if feed:
        feed.extra.update(extra)
        feed.finish(result)
    write_json(os.path.join(out, 'summary.json'), dict({
        'verdict': verdict, 'steps': len(steps), 'failed': failed, 'incomplete': incomplete, 'suites': sorted(suites), 'commit': commit(out),
        'binaries': {k: {'path': v, 'sha256': sha(v)} for k, v in bins.items()},
        'seconds': round(sum(done[s.name].get('sec', 0) for s in steps if s.name in done), 1), 'status': 'computed, unreviewed'}, **extra))
    log('%s: %d steps, %d failed%s%s%s' % (verdict, len(steps), len(failed), (' (' + ', '.join(failed) + ')') if failed else '',
        ('; SEARCH INCOMPLETE: ' + ', '.join(incomplete)) if incomplete else '',
        ('; exact re-check: %s; cells with undecided jobs: %d' % (extra['recheck'], len(extra['undecided']))) if extra else ''))
    return status


if __name__ == '__main__':
    sys.exit(main())
