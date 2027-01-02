#!/usr/bin/env python3
"""Exact replay of the A1B0/A0 count-only probe on slices of real cells, as a program job.

usage: replay_job.py OUT WORKERS [--cells A13.1.4 ...] [--lines N] [--window-lines N]
                     [--max-windows N] [--max-sec S] [--max-minutes M] [--min-depth N]
                     [--seeds FILE] [--no-second-eval] [--cflags=FLAGS]
                     [--feed DIR] [--allow-resume-mismatch] [--elbowroom-margins] [--b1-trace]

Run it with `job.py start ID --code runs/ID --workdir analysis/cube-pair
--program "replay_job.py {out} {workers}" ...` (docs/JOBS.md, "Program jobs").

What it does, per cell (a label such as A13.1.4: case A, t = 13, delta = 1, L = 4;
delta = 1 is the A1B0 tree, delta = 0 the A0 tree):

  1. writes/verifies manifest.json (binding restarted windows.jsonl reuse to source hashes,
     build flags, min_depth, window_lines, max_sec and seeds hash);
  2. builds enum_q once, with the flags the nodes use (-O3 -fno-math-errno -march=native);
  3. picks windows spread over the cell: a window fixes E_1, gives E_2 a range and lets enum_q
     enumerate everything below. Candidates come in a fixed low-discrepancy order, so a rerun asks for
     the same windows. With --seeds FILE a cell that has seeds instead fixes E_1..E_K to a seed's
     values (one JSON object per line: {"cell": "A14.1.5", "E": [e1, ..., eK]}), which reaches deep
     prefixes the plain windows rarely get to; any prefix is a valid window, so the file needs no trust;
  4. runs enum_q on each window with ENUM_Q_CUBE_PAIR_PROBE_A=1 and the trace sent through a
     named pipe, and stops it once --window-lines trace lines have arrived or --max-sec passes;
     records the explicit stop reason and fails on unexpected enum_q exit codes;
  5. replays every window's trace in exact rational arithmetic with replay_a.py and, for A1B0
     cells, re-scores it a second time with second_eval.py (independent 50-digit evaluator,
     --no-second-eval turns it off), then adds the results up. WORKERS windows run at a time, each
     worker doing one window's enum_q run and then its replay, so cores stay busy and a cell stops
     as soon as it has enough lines.

Dashboard feed: inside a program job (program.json in the folder above OUT, or --feed DIR) it
also writes run.json, ckpt/, results.jsonl and stages.json through DashboardFeed
(cluster/job_helpers.py). A cell is active from its start to its end and then has one results row.
run.json, stages.json and every row say `"sampled": true`, the flag the page reads: only windows of a
cell are replayed, so it is drawn as dots, never as searched coverage. A cell with a bad window is
failed (red), not done: its row says `"ok": false` and names up to 20 of the bad windows. A restart replaces a
cell's row, and a crash leaves the running cell's checkpoint, so the cell stays active on the page.

It writes to OUT: manifest.json, windows.jsonl (one record per window, so a restart skips finished
windows), traces/ (one file per window), summary.json and report.txt. Exit status 0 only when
every requested cell started, every window had an expected enum_q exit status, every replay had
no unconfirmed kill, wrong mask, bad line or full-check difference, and (A1B0 cells) the second
evaluator confirmed every kill, mask and score.

--elbowroom-margins enables experimental margins; --b1-trace accepts B1 cells and replays
CP traces with replay_c.py. Both are opt-in research paths; neither is a proof run.
"""
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import select
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PIPE = os.path.join(ROOT, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(ROOT, 'cluster'))

import enum_q_flags  # noqa: E402
import q_search  # noqa: E402
from job_helpers import DashboardFeed  # noqa: E402

DEFAULT_CELLS = ('A13.1.4', 'A13.1.5', 'A13.1.6', 'A13.1.7', 'A13.1.8',
                 'A13.0.5', 'A13.0.6', 'A13.0.7', 'A13.0.8')
CFLAGS = '-O3 -fno-math-errno -march=native'
CELL = re.compile(r'^([AB])(\d+)\.([01])\.(\d+)$')
CHUNKS = 64
GOLD1, GOLD2 = 0.6180339887498949, 0.7548776662466927      # low-discrepancy steps (plastic number)
SUM_KEYS = ('lines', 'bit_kills', 'prefix_kills', 'unconfirmed_kills', 'wrong_masks', 'missed_kills',
            'undecided', 'pick_sign_disagree', 'a_mismatch', 'f0_mismatch', 'bad', 'full_checks',
            'full_check_fail')
FAIL_KEYS = ('unconfirmed_kills', 'wrong_masks', 'bad', 'a_mismatch', 'f0_mismatch', 'full_check_fail')
# second_eval.py (independent evaluator): counters that add up, and the ones that must stay 0
SECOND_SUM = ('lines', 'bad', 'a_mismatch', 'f0_mismatch', 'bit_kills', 'confirmed_kills', 'unconfirmed_kills',
              'mask_in_wrong', 'mask_out_wrong', 'c_rule_mismatch', 'pick_disagree', 'gap_failures',
              'ambiguous', 'picks')
SECOND_FAIL = ('bad', 'a_mismatch', 'f0_mismatch', 'unconfirmed_kills', 'mask_in_wrong', 'mask_out_wrong',
               'c_rule_mismatch', 'pick_disagree', 'gap_failures')
TERM_CODES = {0, -signal.SIGTERM, -signal.SIGKILL, 128 + signal.SIGTERM, 128 + signal.SIGKILL}


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def write_json(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(obj, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


def build_manifest(a):
    manifest = {
        'v': 1,
        'cflags': a.cflags,
        'min_depth': a.min_depth,
        'window_lines': a.window_lines,
        'max_sec': a.max_sec,
        'seeds_sha256': sha256_file(a.seeds) if a.seeds else None,
        'code_sha256': {
            'enum_q.c': sha256_file(os.path.join(PIPE, 'enum_q.c')),
            'replay_a.py': sha256_file(os.path.join(HERE, 'replay_a.py')),
            'second_eval.py': sha256_file(os.path.join(HERE, 'second_eval.py')),
        },
    }
    if getattr(a, 'elbowroom_margins', False) or getattr(a, 'b1_trace', False):
        manifest.update(elbowroom_margins=a.elbowroom_margins, b1_trace=a.b1_trace)
        manifest['code_sha256']['replay_c.py'] = sha256_file(os.path.join(HERE, 'replay_c.py'))
    return manifest


def check_manifest(out, manifest, has_windows, allow_mismatch=False):
    mpath = os.path.join(out, 'manifest.json')
    if has_windows:
        if not os.path.exists(mpath):
            if allow_mismatch:
                write_json(mpath, manifest)
                return
            raise SystemExit(
                f'{out}: windows.jsonl exists without manifest.json; '
                'use a fresh output directory or pass --allow-resume-mismatch'
            )
        with open(mpath) as f:
            old = json.load(f)
        if old != manifest:
            diffs = sorted(k for k in set(old) | set(manifest) if old.get(k) != manifest.get(k))
            if allow_mismatch:
                write_json(mpath, manifest)
                return
            raise SystemExit(
                f'{out}: manifest.json differs from current run on {diffs}; '
                'use a fresh output directory or pass --allow-resume-mismatch'
            )
    else:
        write_json(mpath, manifest)


def enum_status_ok(status, stop_reason):
    if stop_reason == 'eof':
        return status == 0
    if stop_reason in ('lines', 'max_sec'):
        return status in TERM_CODES
    return False


def window_bad(r, no_second):
    """True when a window had an unexpected enum_q exit or did not replay clean."""
    if r.get('enum_ok') is False:
        return True
    if r['lines'] == 0:
        return False
    rep = r.get('replay')
    st = rep and rep.get('stats')
    if not st or rep['rc'] != 0 or any(st.get(k) for k in FAIL_KEYS):
        return True
    if r['mode'] == 'B1':
        return st.get('lines') != r['lines'] or any(st.get(k) for k in ('wrong_prunes', 'wrong_local', 'a_mismatch', 'bad'))
    if r['mode'] == 'A1B0' and not no_second:
        sec = r.get('second')
        sst = sec and sec.get('stats')
        if not sst or sec['rc'] != 0 or not sst.get('ok') or any(sst.get(k) for k in SECOND_FAIL):
            return True
    return False


def parse_cell(label):
    m = CELL.match(label)
    if not m:
        raise SystemExit(f'cell {label!r} must be A<t>.<delta>.<L> or B<t>.1.<L>')
    case, ts, ds, ls = m.groups()
    t, delta, L = map(int, (ts, ds, ls))
    if case == 'B' and delta != 1:
        raise SystemExit('B cells must use delta 1')
    return t, delta, L, ('B1' if case == 'B' else ('A1B0' if delta else 'A0'))


def candidates(t, L, ceil):
    """Windows (E_1, E_2 low, E_2 high), spread over the cell, in a fixed order, without repeats.

    E_1 is fixed. The E_2 range from 1 to its bound is cut into CHUNKS equal pieces and a window
    takes one piece, because most single E_2 values are dead at once and the live ones are a
    narrow band. A window that finds nothing alive ends in milliseconds."""
    e1max = q_search._emax(t, L, ceil, 1) - 1
    e1min = max(1, int(-(-t * L * ((1.0 / L) ** (1.0 / t)) // 1)))
    seen = set()
    j = 0
    while j < 200000:
        j += 1
        e1 = e1min + int(((j * GOLD1) % 1.0) * (e1max - e1min + 1))
        e2max = q_search._emax_prefix(t, L, ceil, 2, [(e1, e1)])
        step = max(1, -(-e2max // CHUNKS))
        k = int(((j * GOLD2) % 1.0) * CHUNKS)
        lo = 1 + k * step
        hi = min(e2max, lo + step - 1)
        if lo <= hi and (e1, lo) not in seen:
            seen.add((e1, lo))
            yield e1, lo, hi


def load_seeds(path):
    """Seed prefixes per cell from a JSON-lines file; order kept, duplicates dropped."""
    seeds = {}
    with open(path) as f:
        for n, ln in enumerate(f, 1):
            if not ln.strip():
                continue
            r = json.loads(ln)
            E = r['E']
            if not (isinstance(r['cell'], str) and E and all(isinstance(e, int) and e >= 1 for e in E)):
                raise SystemExit(f'{path}:{n}: a seed needs a cell and positive integers E_1..E_K')
            lst = seeds.setdefault(r['cell'], [])
            if E not in lst:
                lst.append(E)
    return seeds


def seed_windows(label, seeds):
    for E in seeds:
        yield f'{label}_s' + '-'.join(str(e) for e in E), [(e, e) for e in E]


def build(out, cflags):
    try:             # split once, allowlist and FORBIDDEN, then pass exactly these words (cluster/enum_q_flags.py)
        words = enum_q_flags.compiler_words(cflags)
    except ValueError as exc:
        raise SystemExit(f'refusing enum_q build flags: {exc}')
    exe = os.path.join(out, 'enum_q')
    cmd = ['gcc', *words, '-o', exe, os.path.join(PIPE, 'enum_q.c'), '-lm']
    subprocess.run(cmd, check=True, env=enum_q_flags.compiler_env())   # only ENV_KEPT (no CPATH, LPATH, ...)
    return exe


def run_window(exe, out, name, mode, t, L, ceil, ranges, cap, max_sec, min_depth=0, elbowroom_margins=False, b1_trace=False):
    """Run enum_q on one window; returns (trace lines kept, enum_q exit status, seconds, stop_reason).

    With min_depth, only trace lines for prefixes of that depth or deeper are kept and counted."""
    fifo = os.path.join(out, 'traces', name + '.fifo')
    trace = os.path.join(out, 'traces', name + '.trace')
    if os.path.exists(fifo):                                     # left by a killed run
        os.unlink(fifo)
    os.mkfifo(fifo)
    env = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
    env.update(q_search.RESEARCH_DEFAULTS)                      # the settings a node runs with
    env.update(ENUM_Q_MODE=mode, ENUM_Q_TRACE='2')
    if not b1_trace:
        env.update(ENUM_Q_CUBE_PAIR_PROBE_A='1', ENUM_Q_CUBE_PAIR_PROBE_A_TRACE=fifo)
    if elbowroom_margins:
        env['ENUM_Q_ELBOWROOM_MARGINS'] = '1'
    if b1_trace:
        env['ENUM_Q_CUBE_PAIR_TRACE'] = fifo
    args = [exe, str(t), str(L), str(ceil.numerator), str(ceil.denominator)]
    for lo, hi in ranges:
        args += [str(lo), str(hi)]
    fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)               # we hold a writer, so open never blocks
    t0 = time.time()
    kept, buf, status, stop_reason = 0, b'', None, 'eof'
    with open(os.path.join(out, 'traces', name + '.err'), 'wb') as err, open(trace, 'wb') as tf:
        proc = subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=err)
        try:
            while True:
                ready, _, _ = select.select([fd], [], [], 0.2)
                if ready:
                    chunk = os.read(fd, 1 << 20)
                    buf += chunk
                    *lines, buf = buf.split(b'\n')
                    for ln in lines:
                        if kept < cap and ln.startswith(b'CP ' if b1_trace else b'CPA ') and \
                                (not min_depth or int(ln.split()[4]) >= min_depth):
                            tf.write(ln + b'\n')
                            kept += 1
                elif proc.poll() is not None:
                    stop_reason = 'eof'
                    break
                if kept >= cap:
                    stop_reason = 'lines'
                    proc.terminate()
                    break
                if time.time() - t0 > max_sec:
                    stop_reason = 'max_sec'
                    proc.terminate()
                    break
            try:
                status = proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
                status = proc.wait()
        finally:
            os.close(fd)
            os.unlink(fifo)
    return kept, status, time.time() - t0, stop_reason


def replay(trace, b1_trace=False):
    p = subprocess.run([sys.executable, os.path.join(HERE, 'replay_c.py' if b1_trace else 'replay_a.py'), trace],
                       capture_output=True, text=True)
    try:
        st = json.loads(p.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        st = None
    return p.returncode, st, p.stderr[-300:]


def second_eval(trace):
    """Run the independent evaluator on one trace; returns (returncode, stats or None, stderr tail)."""
    p = subprocess.run([sys.executable, os.path.join(HERE, 'second_eval.py'), trace],
                       capture_output=True, text=True)
    try:
        st = json.loads(p.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        st = None
    return p.returncode, st, p.stderr[-300:]


def merge_second(total, st):
    for k in SECOND_SUM:
        total[k] = total.get(k, 0) + st.get(k, 0)
    total['max_gap'] = max(total.get('max_gap', 0.0), st.get('max_gap', 0.0))
    d = total.setdefault('depths', {})
    for k, v in st.get('depths', {}).items():
        d[k] = d.get(k, 0) + v


def merge(total, st):
    for k in SUM_KEYS:
        total[k] = total.get(k, 0) + st.get(k, 0)
    for key in ('kills_by_bit', 'kills_by_pick', 'sole_by_pick', 'depths'):
        d = total.setdefault(key, {})
        for k, v in st.get(key, {}).items():
            d[k] = d.get(k, 0) + v
    for k in ('wrong_prunes', 'wrong_local', 'exact_kills_missed', 'prunes'):
        if k in st:
            total[k] = total.get(k, 0) + st[k]
    total['max_value_gap'] = max(total.get('max_value_gap', 0.0), st.get('max_value_gap', 0.0))
    total['max_enclosure_width'] = max(total.get('max_enclosure_width', 0.0), st.get('max_enclosure_width', 0.0))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('out')
    ap.add_argument('workers', type=int)
    ap.add_argument('--cells', nargs='+', default=list(DEFAULT_CELLS))
    ap.add_argument('--lines', type=int, default=200000, help='trace lines wanted per cell')
    ap.add_argument('--window-lines', type=int, default=4000, help='stop a window after this many lines')
    ap.add_argument('--max-windows', type=int, default=4000, help='most windows tried per cell')
    ap.add_argument('--max-sec', type=float, default=30.0, help='longest one window may run')
    ap.add_argument('--max-minutes', type=float, default=0.0,
                    help='stop starting new windows after this long (0 = no limit)')
    ap.add_argument('--min-depth', type=int, default=0,
                    help='keep only trace lines for prefixes of this depth or deeper (0 = all)')
    ap.add_argument('--seeds', default=None,
                    help='JSON-lines file of prefixes E_1..E_K to use as windows for the cells it names')
    ap.add_argument('--no-second-eval', action='store_true',
                    help='skip the independent second evaluator (A1B0 cells only run it by default)')
    ap.add_argument('--elbowroom-margins', action='store_true', help='enable experimental margins')
    ap.add_argument('--b1-trace', action='store_true', help='replay B1 cube-pair CP traces with replay_c.py')
    ap.add_argument('--cflags', default=CFLAGS)
    ap.add_argument('--feed', default=None,
                    help='dashboard run folder for run.json, ckpt/, results.jsonl and stages.json '
                         '(default: parent of OUT if program.json exists there)')
    ap.add_argument('--allow-resume-mismatch', action='store_true',
                    help='allow reusing windows.jsonl even when manifest.json is missing or differs')
    a = ap.parse_args(argv)
    out = os.path.abspath(a.out)
    os.makedirs(os.path.join(out, 'traces'), exist_ok=True)
    rec_path = os.path.join(out, 'windows.jsonl')
    parsed = [parse_cell(label) for label in a.cells]             # a bad label stops the run before the build
    if any((mode == 'B1') != a.b1_trace for _, _, _, mode in parsed):
        ap.error('--b1-trace requires only B1 cells; B1 cells require --b1-trace')
    manifest = build_manifest(a)
    check_manifest(out, manifest, os.path.exists(rec_path), a.allow_resume_mismatch)

    t_start = time.time()
    feed = DashboardFeed(out_dir=out, run_dir=a.feed, total_steps=len(a.cells), sampled=True,
                         cells=[('B' if mode == 'B1' else 'A', t, delta, L) for t, delta, L, mode in parsed])
    feed.update(result='building')

    done = {}
    if os.path.exists(rec_path):                                  # a restart keeps finished windows
        with open(rec_path) as f:
            for ln in f:
                r = json.loads(ln)
                done[r['name']] = r
    exe = build(out, a.cflags)
    print(f'built enum_q with {a.cflags}', flush=True)
    stopped, started_cells = {}, set()
    deadline = t_start + a.max_minutes * 60 if a.max_minutes else None
    pool = concurrent.futures.ThreadPoolExecutor(max(1, a.workers))

    def second_wanted(mode):
        return mode == 'A1B0' and not a.no_second_eval

    seeds = load_seeds(a.seeds) if a.seeds else {}

    def one_window(label, mode, t, L, ceil, ranges, name):
        """Generate one window's trace and replay it; one worker thread does both."""
        kept, status, secs, stop_reason = run_window(exe, out, name, mode, t, L, ceil, ranges,
                                                     a.window_lines, a.max_sec, a.min_depth,
                                                     a.elbowroom_margins, a.b1_trace)
        rec = dict(name=name, cell=label, mode=mode, e1=ranges[0][0], ranges=[list(r) for r in ranges],
                   lines=kept, enum_status=status, stop_reason=stop_reason,
                   enum_ok=enum_status_ok(status, stop_reason), seconds=round(secs, 2))
        trace = os.path.join(out, 'traces', name + '.trace')
        if kept == 0:
            if os.path.exists(trace):
                os.unlink(trace)
        else:
            rc, st, errtail = replay(trace, a.b1_trace)
            rec['replay'] = dict(rc=rc, stats=st, err=errtail)
            if second_wanted(mode):
                rc, st, errtail = second_eval(trace)
                rec['second'] = dict(rc=rc, stats=st, err=errtail)
        return rec

    for label, (t, delta, L, mode) in zip(a.cells, parsed):
        case = 'B' if mode == 'B1' else 'A'
        cell = (case, t, delta, L)
        ceil = q_search.ceiling(case, t, delta, L)
        have = sum(r['lines'] for r in done.values() if r['cell'] == label)
        tried, stopped[label] = 0, 'windows'
        cell_t0 = time.time()
        if deadline and time.time() > deadline and have == 0:
            stopped[label] = 'time'
            if a.b1_trace or a.elbowroom_margins:
                feed.finish_cell(cell, ok=False, extra={'reason': 'unstarted: deadline'})
                feed.record_step(0, ok=False)
            continue
        started_cells.add(label)
        feed.start_cell(cell)
        feed.update(now=label)
        if label in seeds:
            cands = seed_windows(label, seeds[label])
        else:
            cands = ((f'{label}_{e1}_{lo2}-{hi2}', [(e1, e1), (lo2, hi2)])
                     for e1, lo2, hi2 in candidates(t, L, ceil))
        while True:
            if have >= a.lines:
                stopped[label] = 'lines'
                break
            if deadline and time.time() > deadline:
                stopped[label] = 'time'
                break
            batch = []
            while len(batch) < max(1, a.workers) and tried < a.max_windows:
                try:
                    name, ranges = next(cands)
                except StopIteration:
                    tried = a.max_windows
                    break
                tried += 1
                if name not in done:
                    batch.append((name, ranges))
            if not batch:
                break
            futs = [pool.submit(one_window, label, mode, t, L, ceil, ranges, name)
                    for name, ranges in batch]
            for fut in concurrent.futures.as_completed(futs):
                rec = fut.result()
                have += rec['lines']
                done[rec['name']] = rec
                with open(rec_path, 'a') as f:
                    f.write(json.dumps(rec) + '\n')
            print(f'{label}: {tried} windows tried, {have}/{a.lines} lines, '
                  f'{int(time.time() - t_start)} s', flush=True)
            feed.start_cell(cell)
            feed.update(now=label, now_sec=time.time() - cell_t0)
        if have >= a.lines:
            stopped[label] = 'lines'
        # a restart can leave a window with lines but no replay (it was killed in between)
        for r in [r for r in done.values() if r['cell'] == label and r['lines'] > 0 and 'replay' not in r]:
            rc, st, errtail = replay(os.path.join(out, 'traces', r['name'] + '.trace'), a.b1_trace)
            r['replay'] = dict(rc=rc, stats=st, err=errtail)
        # likewise a window that has a replay but no second evaluation
        for r in [r for r in done.values() if r['cell'] == label and r['lines'] > 0 and 'replay' in r
                  and 'second' not in r and second_wanted(r['mode'])]:
            rc, st, errtail = second_eval(os.path.join(out, 'traces', r['name'] + '.trace'))
            r['second'] = dict(rc=rc, stats=st, err=errtail)
        cell_recs = [r for r in done.values() if r['cell'] == label]
        cell_bad = sorted(r['name'] for r in cell_recs if window_bad(r, a.no_second_eval) or
                          ((a.b1_trace or a.elbowroom_margins) and r['lines'] > 0 and not os.path.isfile(
                              os.path.join(out, 'traces', r['name'] + '.trace'))))
        extra = {'lines': have, 'windows': len(cell_recs), 'elapsed': round(time.time() - cell_t0, 3)}
        if (a.b1_trace or a.elbowroom_margins) and (have == 0 or stopped[label] != 'lines' or any(r.get('stop_reason') == 'max_sec' for r in cell_recs)):
            cell_bad.append('incomplete')
        if cell_bad:
            extra.update(failed_window_count=len(cell_bad), failed_windows=cell_bad[:20])
        feed.finish_cell(cell, ok=not cell_bad, extra=extra)
        feed.record_step(time.time() - cell_t0, ok=not cell_bad)
        feed.update(now='')
    pool.shutdown()

    total, per_cell, bad, enum_failed = {}, {}, [], []
    second_total, second_cell = {}, {}
    for r in sorted(done.values(), key=lambda r: r['name']):
        # Unexpected enum_q exit fails even if 0 lines were emitted.
        if r.get('enum_ok') is False:
            enum_failed.append(r['name'])
            if r['name'] not in bad:
                bad.append(r['name'])
        if r['lines'] == 0:
            continue
        rep = r.get('replay')
        st = rep and rep.get('stats')
        if not st or rep['rc'] != 0 or any(st.get(k) for k in FAIL_KEYS) or (r['mode'] == 'B1' and window_bad(r, a.no_second_eval)):
            if r['name'] not in bad:
                bad.append(r['name'])
        if st:
            merge(total, st)
            merge(per_cell.setdefault(r['cell'], {}), st)
        if r['mode'] == 'A1B0' and not a.no_second_eval:
            sec = r.get('second')
            sst = sec and sec.get('stats')
            if not sst or sec['rc'] != 0 or not sst.get('ok') or any(sst.get(k) for k in SECOND_FAIL):
                if r['name'] not in bad:
                    bad.append(r['name'])
            if sst:
                merge_second(second_total, sst)
                merge_second(second_cell.setdefault(r['cell'], {}), sst)
    with open(rec_path, 'w') as f:
        for r in sorted(done.values(), key=lambda r: r['name']):
            f.write(json.dumps(r) + '\n')

    unstarted_cells = [c for c in a.cells if c not in started_cells]
    zero_line_cells = [c for c in a.cells if c in started_cells
                       and sum(r['lines'] for r in done.values() if r['cell'] == c) == 0]
    incomplete_cells = [c for c in a.cells if stopped.get(c) in ('time', 'windows')]
    if a.b1_trace or a.elbowroom_margins:
        bad.extend(r['name'] for r in done.values() if r['lines'] > 0 and
                   not os.path.isfile(os.path.join(out, 'traces', r['name'] + '.trace')) and r['name'] not in bad)
        bad.extend(r['name'] for r in done.values() if r.get('stop_reason') == 'max_sec' and r['name'] not in bad)
    ok = not bad and not unstarted_cells and total.get('lines', 0) > 0
    if a.b1_trace or a.elbowroom_margins:
        ok = ok and not zero_line_cells and not incomplete_cells
        ok = ok and not any(r.get('stop_reason') == 'max_sec' for r in done.values())
    summary = dict(
        ok=ok,
        windows=sum(1 for r in done.values() if r['lines']),
        failed_windows=bad,
        enum_failed_windows=enum_failed,
        unstarted_cells=unstarted_cells,
        zero_line_cells=zero_line_cells,
        incomplete_cells=incomplete_cells,
        total=total,
        per_cell=per_cell,
        stopped_by=stopped,
        cflags=a.cflags,
        manifest=manifest,
        second_eval=dict(enabled=not a.no_second_eval, total=second_total, per_cell=second_cell),
        minutes=round((time.time() - t_start) / 60, 1),
    )
    with open(os.path.join(out, 'summary.json'), 'w') as f:
        json.dump(summary, f, indent=1, sort_keys=True)
    lines = [f'ok={summary["ok"]} windows={summary["windows"]} lines={total.get("lines", 0)} '
             f'bit_kills={total.get("bit_kills", 0)} failed={len(bad)} '
             f'enum_failed={len(enum_failed)} unstarted={len(unstarted_cells)}']
    for cell, st in sorted(per_cell.items()):
        depths = {int(k): v for k, v in st.get('depths', {}).items()}
        lines.append(f'{cell}: lines={st["lines"]} stopped_by={stopped.get(cell)} '
                     f'kills_by_bit={st.get("kills_by_bit", {})} depths={dict(sorted(depths.items()))}')
        sc = second_cell.get(cell)
        if sc:
            lines.append(f'{cell} second evaluator: lines={sc["lines"]} confirmed={sc["confirmed_kills"]}/'
                         f'{sc["bit_kills"]} unconfirmed={sc["unconfirmed_kills"]} '
                         f'masks_wrong={sc["mask_in_wrong"] + sc["mask_out_wrong"]} '
                         f'pick_disagree={sc["pick_disagree"]} max_gap={sc["max_gap"]:.2e}')
    if unstarted_cells:
        lines.append(f'unstarted_cells: {unstarted_cells}')
    if zero_line_cells:
        lines.append(f'zero_line_cells: {zero_line_cells}')
    if incomplete_cells:
        lines.append(f'incomplete_cells: {incomplete_cells}')
    with open(os.path.join(out, 'report.txt'), 'w') as f:
        f.write('\n'.join(lines) + '\n')
    feed.update(now='', result='PASSED' if ok else 'FAILED')
    print('\n'.join(lines), flush=True)
    return 0 if summary['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
