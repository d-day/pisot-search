#!/usr/bin/env python3
"""How much can the pisot-pieces DynamoDB table take over a long time?

The table is set to 25 write units per second for the whole fleet.  A write
unit pays for 1 KB of one item.  An idle table also banks up to 300 s of unused
units, so a short test (`cluster/dynamo_latency.py`) only sees that bank.
This program writes past the bank, at a record size you choose, and says where
the table starts to push back.

WARNING: while it runs it uses the table's units, so every other user of the
table (the piece mirror, test runs, work lists) is slowed or throttled.
Run it only when nothing else uses the table.  It refuses to write unless it is
given `--go`.  Every item it writes stays (nodes cannot delete), under the
namespace `soak/<run id>`; the default plan writes at most about 40 MB.

A program job (docs/JOBS.md, "Program jobs") runs it on one node, from a pushed
`runs/<id>` branch that is never merged:

    python3 cluster/ops/job.py start dynamo-soak-1 --code runs/dynamo-soak-1 \
        --workdir cluster --program "dynamo_soak.py {out} {workers} --go" \
        --pip botocore==1.45.8 jmespath==1.1.0 python-dateutil==4.0.0 six==1.17.0 urllib3==2.8.1 \
        --what ... --learn ... --series ...

Plan (default):  burst   96 items as fast as 8 threads can (the end of a sweep, when every
                         result lands at once);
                 rate 25 for 120 s (what the table is set to);
                 rate 40 for 600 s (above it, so the bank drains).
Each stage is cut short, and the run ends, when the table keeps pushing back:
two windows in a row in which less than half of the target was written while
the table said "slow down".  That is the answer, not a failure.

It also records `chronyc tracking` (read-only) in the result, for the clock-skew guard of
docs/SHARED_WORK_LIST.md.

Files written to <out> as it goes (so a stopped run still leaves its numbers):
  soak_progress.jsonl   one line per 10 s window
  soak.json             the final result, written whole or not at all

Exit: 0 a result was written (read `ok` and `stopped` in it), 2 cannot start
(no botocore, no --go, bad arguments), 1 no result could be written.
A job that exits other than 0 is run again by the runner, which would write
more, so a throttled or refused stage is reported in the result, not as an exit code.
"""
import argparse
import json
import math
import os
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

WINDOW_SEC = 10.0
DEFAULT_PLAN = 'burst:96,rate:25:120,rate:40:600'
MAX_ITEM_KB = 300
STOP_WINDOWS = 2            # this many bad windows in a row end the run
STOP_FRACTION = 0.5         # a bad window wrote less than this share of its target


def clock_info(run_cmd=subprocess.run):
    """What the node says about its own clock, read-only (open question 8 of
    docs/SHARED_WORK_LIST.md): the first lines of `chronyc tracking`.  Never raises."""
    try:
        r = run_cmd(['chronyc', 'tracking'], capture_output=True, text=True, timeout=10)
    except FileNotFoundError:
        return {'chronyc': None, 'note': 'chronyc is not installed on this node'}
    except Exception as exc:
        return {'chronyc': None, 'note': f'chronyc failed: {exc!r}'}
    lines = (r.stdout or '').strip().splitlines()[:12]
    return {'chronyc': lines, 'exit': r.returncode, 'stderr': (r.stderr or '').strip()[:200]}


def item_name(run, i):
    return f'pieces/soak/out/{run}-{i:06d}.json'


def make_body(store, run, i, item_kb):
    """Bytes that make the whole item cost exactly `item_kb` write units."""
    from piece_store_dynamo import item_bytes
    pk, sk = store._key(item_name(run, i))
    fixed = item_bytes(pk, sk, b'')
    n = item_kb * 1024 - fixed
    if n < 16:
        raise ValueError(f'--item-kb {item_kb} is too small for the keys')
    head = json.dumps({'soak': run, 'i': i}, sort_keys=True).encode()
    return (head + b' ' * n)[:n]


def units_of(store, run, i, body):
    from piece_store_dynamo import item_bytes
    pk, sk = store._key(item_name(run, i))
    return max(1, math.ceil(item_bytes(pk, sk, body) / 1024))


def parse_plan(text):
    """'burst:96,rate:25:120' -> [('burst', 96), ('rate', 25.0, 120.0)]"""
    out = []
    for part in text.split(','):
        f = part.strip().split(':')
        try:
            if f[0] == 'burst' and len(f) == 2:
                out.append(('burst', int(f[1])))
            elif f[0] == 'rate' and len(f) == 3:
                out.append(('rate', float(f[1]), float(f[2])))
            else:
                raise ValueError
        except ValueError:
            raise ValueError(f'bad stage {part!r}: use burst:<items> or rate:<units per second>:<seconds>')
        if any(x <= 0 for x in out[-1][1:]):
            raise ValueError(f'bad stage {part!r}: numbers must be above 0')
    if not out:
        raise ValueError('the plan is empty')
    return out


class Pacer:
    """Hands out start times so that the units asked for add up to `rate` per second."""
    def __init__(self, rate, clock, sleep):
        self.rate, self.clock, self.sleep = float(rate), clock, sleep
        self.next = clock()
        self.lock = threading.Lock()

    def wait(self, units):
        with self.lock:
            now = self.clock()
            at = max(self.next, now)
            self.next = at + units / self.rate
        if at > now:
            self.sleep(at - now)


class Window:
    def __init__(self, t0):
        self.t0, self.units, self.ok, self.throttled, self.lat = t0, 0, 0, 0, []
        self.lock = threading.Lock()

    def add(self, units, secs, outcome):
        with self.lock:
            if outcome == 'written':
                self.units += units
                self.ok += 1
                self.lat.append(secs)
            elif outcome == 'conflict':
                self.throttled += 1


def pct(sorted_lat, p):
    return round(sorted_lat[min(len(sorted_lat) - 1, int(len(sorted_lat) * p))], 4) if sorted_lat else None


def close_window(w, t1, target, pushback=0):
    """One progress row.  `pushback` is how much the store's own count of
    throttling (including botocore's hidden retries) grew during the window."""
    secs = max(t1 - w.t0, 1e-9)
    lat = sorted(w.lat)
    row = {'t': round(w.t0, 2), 'secs': round(secs, 2), 'writes': w.ok, 'units': w.units,
           'units_per_s': round(w.units / secs, 2), 'throttled': w.throttled, 'pushback': pushback,
           'p50': pct(lat, 0.5), 'p95': pct(lat, 0.95), 'max': round(lat[-1], 4) if lat else None}
    if target:
        row['target'] = target
        row['bad'] = bool((w.throttled or pushback) and w.units < STOP_FRACTION * target * secs)
    return row


def next_bad_run(bad_run, row):
    """How many windows in a row the table has pushed back, after this one."""
    return bad_run + 1 if row.get('bad') else 0


def stop_now(bad_run):
    return bad_run >= STOP_WINDOWS


def pushback_of(store):
    return store.pushback() if hasattr(store, 'pushback') else 0


def run_burst(store, run, n, item_kb, workers, first, clock, sleep):
    """n items as fast as `workers` threads can.  Returns (stage dict, rows)."""
    ids = list(range(first, first + n))
    w = Window(clock())
    outcomes, errors = [], []
    lock = threading.Lock()

    def work(k):
        for i in ids[k::workers]:
            body = make_body(store, run, i, item_kb)
            u = units_of(store, run, i, body)
            tries = 0
            while True:
                t0 = clock()
                try:
                    out = store.put_if_absent(item_name(run, i), body)
                except Exception as exc:
                    with lock:
                        errors.append(repr(exc))
                    return
                w.add(u, clock() - t0, out)
                if out == 'conflict' and tries < 50:
                    tries += 1
                    sleep(min(2.0, 0.05 * tries))
                    continue
                with lock:
                    outcomes.append(out)
                break
    ts = [threading.Thread(target=work, args=(k,)) for k in range(workers)]
    pb0 = pushback_of(store)
    t0 = clock()
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    wall = clock() - t0
    row = close_window(w, clock(), None, pushback_of(store) - pb0)
    st = {'kind': 'burst', 'items': n, 'item_kb': item_kb, 'wall': round(wall, 3),
          'units': w.units, 'units_per_s': round(w.units / wall, 2) if wall else None,
          'throttled': w.throttled, 'pushback': row['pushback'], 'not_written': sum(1 for o in outcomes if o != 'written'),
          'errors': errors[:3]}
    return st, [row], first + n


def run_rate(store, run, rate, seconds, item_kb, workers, first, clock, sleep, window, progress, stop_flag):
    """Hold `rate` units per second for `seconds` (or until the table keeps pushing back)."""
    pacer = Pacer(rate, clock, sleep)
    t_start = clock()
    counter = [first]
    lock = threading.Lock()
    cur = [Window(0.0)]
    errors = []
    stopped = [False]

    def work():
        while not stopped[0] and not stop_flag.is_set() and clock() - t_start < seconds:
            with lock:
                i = counter[0]
                counter[0] += 1
            body = make_body(store, run, i, item_kb)
            u = units_of(store, run, i, body)
            pacer.wait(u)
            t0 = clock()
            try:
                out = store.put_if_absent(item_name(run, i), body)
            except Exception as exc:
                errors.append(repr(exc))
                stopped[0] = True
                return
            cur[0].add(u, clock() - t0, out)
            if out == 'conflict':
                sleep(0.1)
    ts = [threading.Thread(target=work) for _ in range(workers)]
    cur[0] = Window(clock() - t_start)
    for t in ts:
        t.start()
    rows, bad_run, reason = [], 0, None
    pb_prev = pushback_of(store)
    while True:
        sleep(window)
        finished = not any(t.is_alive() for t in ts)    # looked at before the window is closed,
        w, cur[0] = cur[0], Window(clock() - t_start)   # so every write the threads made is in it
        pb = pushback_of(store)
        row = close_window(w, clock() - t_start, rate, pb - pb_prev)
        pb_prev = pb
        row['stage_rate'] = rate
        rows.append(row)
        progress(row)
        bad_run = next_bad_run(bad_run, row)
        if stop_now(bad_run):
            reason = (f'the table kept pushing back at {rate:g} units per second: '
                      f'{bad_run} windows in a row wrote under {int(STOP_FRACTION * 100)}% of the target')
            stopped[0] = True
        if errors:
            reason = f'a write failed for good: {errors[0]}'
        if finished:
            break
    for t in ts:
        t.join()
    units = sum(r['units'] for r in rows)
    secs = sum(r['secs'] for r in rows)
    st = {'kind': 'rate', 'target_units_per_s': rate, 'seconds_asked': seconds,
          'seconds_run': round(secs, 1), 'units': units,
          'units_per_s': round(units / secs, 2) if secs else None,
          'throttled': sum(r['throttled'] for r in rows), 'pushback': sum(r['pushback'] for r in rows),
          'stopped': reason, 'errors': errors[:3]}
    return st, rows, counter[0]


def run_plan(store, run, plan, item_kb, workers, max_units, max_seconds, window,
             clock=time.monotonic, sleep=time.sleep, progress=lambda row: None):
    res = {'run': run, 'item_kb': item_kb, 'plan': plan, 'stages': [], 'ok': True, 'stopped': None}
    first, units, t0 = 0, 0, clock()
    stop_flag = threading.Event()
    for stage in plan:
        if units >= max_units:
            res['stopped'] = f'--max-units {max_units} reached'
            break
        if clock() - t0 >= max_seconds:
            res['stopped'] = f'--max-seconds {max_seconds:g} reached'
            break
        if stage[0] == 'burst':
            st, rows, first = run_burst(store, run, stage[1], item_kb, workers, first, clock, sleep)
            for r in rows:
                progress(dict(r, stage='burst'))
        else:
            left = max_seconds - (clock() - t0)
            secs = min(stage[2], left)
            st, rows, first = run_rate(store, run, stage[1], secs, item_kb, workers, first,
                                       clock, sleep, window, progress, stop_flag)
        units += st['units']
        res['stages'].append(st)
        if st.get('errors') or st.get('not_written'):
            res['ok'] = False
        if st.get('stopped'):
            res['stopped'] = st['stopped']
            break
    res['total_units'] = units
    res['total_seconds'] = round(clock() - t0, 1)
    c = getattr(store, 'counters', {}) or {}
    res['store_counters'] = {k: c[k] for k in sorted(c)}
    res['pushback'] = store.pushback() if hasattr(store, 'pushback') else None
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('out', help='output folder (the {out} of a program job)')
    ap.add_argument('workers', nargs='?', default='0', help='ignored (the {workers} of a program job)')
    ap.add_argument('--go', action='store_true', help='really write (it slows every other user of the table)')
    ap.add_argument('--plan', default=DEFAULT_PLAN, help=f'stages (default {DEFAULT_PLAN})')
    ap.add_argument('--item-kb', type=int, default=20, help='write units each item costs (default 20, at most 300)')
    ap.add_argument('--threads', type=int, default=8, help='writer threads (default 8)')
    ap.add_argument('--max-units', type=int, default=40000, help='stop after this many units (default 40000)')
    ap.add_argument('--max-seconds', type=float, default=900, help='stop after this long (default 900)')
    ap.add_argument('--window', type=float, default=WINDOW_SEC, help='seconds per progress line')
    ap.add_argument('--table', default=None)
    ap.add_argument('--region', default=None)
    a = ap.parse_args(argv)
    try:
        plan = parse_plan(a.plan)
    except ValueError as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 2
    if not 1 <= a.item_kb <= MAX_ITEM_KB or not 1 <= a.threads <= 32 or a.max_units < 1 or a.max_seconds <= 0 \
            or a.window <= 0:
        print(f'error: --item-kb 1..{MAX_ITEM_KB}, --threads 1..32, positive --max-units, --max-seconds, --window',
              file=sys.stderr)
        return 2
    os.makedirs(a.out, exist_ok=True)
    final = os.path.join(a.out, 'soak.json')
    if os.environ.get('PISOT_RESUME') == '1' and os.path.exists(final):
        print('soak.json is already there; nothing to do')
        return 0
    if not a.go:
        print('dry run: nothing written.  Plan:', a.plan, f'item {a.item_kb} KB, {a.threads} threads, '
              f'at most {a.max_units} units and {a.max_seconds:g} s.  Add --go to write '
              '(it slows every other user of the table).')
        return 2
    try:
        import piece_store_dynamo
        run = time.strftime('%Y%m%d-%H%M%S', time.gmtime()) + f'-{os.getpid()}'
        store = piece_store_dynamo.DynamoPieceStore(
            table=a.table, region=a.region, namespace=f'soak/{run}',
            host=os.environ.get('PISOT_NODE_NAME', ''), retries=1, backoff=0.0,
            max_pool_connections=max(10, a.threads + 2))
    except ImportError as exc:
        print(f'error: botocore (the in-process DynamoDB client) cannot be imported: {exc}', file=sys.stderr)
        return 2
    prog = os.path.join(a.out, 'soak_progress.jsonl')

    def progress(row):
        with open(prog, 'a') as f:
            f.write(json.dumps(row, sort_keys=True) + '\n')
        print(json.dumps(row, sort_keys=True), flush=True)
    try:
        res = run_plan(store, run, plan, a.item_kb, a.threads, a.max_units, a.max_seconds, a.window,
                       progress=progress)
    except Exception as exc:
        print(f'error: the soak stopped: {exc!r}', file=sys.stderr)
        return 1
    res['node'] = os.environ.get('PISOT_NODE_NAME', '')
    res['clock'] = clock_info()
    res['table'] = store.table
    res['region'] = store.region
    tmp = final + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(res, f, indent=1, sort_keys=True)
    os.replace(tmp, final)
    print(f'done: {res["total_units"]} units in {res["total_seconds"]} s; ok={res["ok"]}; '
          f'stopped={res["stopped"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
