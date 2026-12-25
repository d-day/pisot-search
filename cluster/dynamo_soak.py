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

Limits (`--max-units`, `--max-seconds`) are checked before EVERY write by every thread,
inside the burst and the rate stages alike, so the run cannot pass them by more than
one write.  SIGTERM and SIGINT end the run early, with a result.

Files written to <out> as it goes (so a stopped run still leaves its numbers):
  soak_started.json     written before the first write; says writes may have been made
  soak_progress.jsonl   one line per 10 s window
  soak.json             the final result, written whole or not at all

The job runner starts a program again (with PISOT_RESUME=1) when it exits other than 0, or
when the node restarts.  This program must never write the plan twice (up to four times the
units), so: if it is started again and finds soak_started.json but no soak.json, it writes
an `interrupted` result from the progress file and exits 0, without writing to the table.
A crash inside the run also writes a result (`partial`, with `error`) and exits 0.
Known limit: the marker is a file in <out>.  If the node is lost and another node takes the job
before <out> was copied to S3, the new node starts with an empty <out>, sees no marker and writes
the plan again (up to twice the units).  Run it under supervision, with the caps.

The client is built with `total_sends=1` (botocore `total_max_attempts: 1`), so one attempt is exactly one send: botocore makes no hidden
resend that could land after the first one.  (The nodes' normal client resends up to 3 times; this probe
measures the table, not that client behaviour.)

Every attempt is counted against `--max-units` and none is given back, even one the table throttled:
the client may have sent it more than once and an earlier send may have landed.  So the cap holds.
`total_units` (landed, reply seen) is the lower bound and `budget_used` the upper one: a throttled
attempt may still have landed after the client's own resends, and a heavily throttled burst can use
up the budget without writing much.  A write whose reply was lost, or whose resend found our own item, is reported as `uncertain_units` and
`total_units_at_most`; `ok` is then false.

In the result, a rate stage has `tail_units_per_s` (its last 120 s, the best figure for the
SUSTAINED rate), `first_pushback_at_s`, `bank_estimate_units` (an estimate) and one compact
row per window.  A burst stage's `client_units_per_s` is how fast this client could push
while the table's bank paid; it is not the table's capacity.  Not measured: the capacity
the table reports per call (ReturnConsumedCapacity); the units are counted from item sizes.

Exit: 0 a result was written (read `ok`, `partial` and `stopped` in it), 2 cannot start
(no botocore, no --go, bad arguments), 1 no result could be written.
A throttled, refused or interrupted run is reported in the result, not as an exit code.
"""
import argparse
import json
import math
import os
import signal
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
TAIL_SEC = 120.0            # the "sustained" rate of a stage is its last this many seconds


class Budget:
    """The limits of a whole run, checked before EVERY write by every thread:
    units written, seconds elapsed, and an early stop (SIGTERM or SIGINT)."""

    def __init__(self, max_units, max_seconds, clock):
        self.max_units, self.max_seconds, self.clock = max_units, max_seconds, clock
        self.deadline = clock() + max_seconds
        self.used = 0
        self.lock = threading.Lock()
        self.halt = threading.Event()
        self.reason = None
        self.signalled = None        # set by a signal handler: a plain write, see install_signals
        self.finished = False        # the run is over: the signal watcher can end

    def stop(self, reason):
        """Ends the run.  Never call it from a signal handler: Event.set takes a lock that
        the interrupted thread may already hold."""
        if not self.halt.is_set():
            self.reason = reason
            self.halt.set()

    def time_up(self):
        self.stop(f'--max-seconds {self.max_seconds:g} reached')

    def check(self):
        """Why the run must end now, or None."""
        if not self.halt.is_set() and self.clock() >= self.deadline:
            self.time_up()
        return self.reason if self.halt.is_set() else None

    def reserve(self, units):
        """True when one more write of `units` may go ahead (and counts it).  Every
        attempt is counted and none is given back, even one the table throttled: the
        client may have sent it more than once, an earlier send may have landed, and a
        failed conditional write costs units too.  Counting them all keeps the cap."""
        if self.check():
            return False
        with self.lock:
            over = self.used + units > self.max_units
            if not over:
                self.used += units
        if over:
            self.stop(f'--max-units {self.max_units} reached')
        return not over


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

    def wait(self, units, halt=None):
        """Sleeps until this write's turn.  With `halt` (an Event) the sleep ends
        as soon as the run is told to stop, so a stop never waits for a long pace."""
        with self.lock:
            now = self.clock()
            at = max(self.next, now)
            self.next = at + units / self.rate
        if at > now:
            if halt is not None:
                halt.wait(at - now)
            else:
                self.sleep(at - now)


class Window:
    def __init__(self, t0):
        self.t0, self.units, self.ok, self.throttled, self.lat = t0, 0, 0, 0, []
        self.uncertain = 0      # units of writes whose reply was lost or doubled: they may have landed
        self.lock = threading.Lock()

    def add(self, units, secs, outcome):
        with self.lock:
            if outcome == 'written':
                self.units += units
                self.ok += 1
                self.lat.append(secs)
            elif outcome == 'conflict':
                self.throttled += 1
            else:                                   # 'unknown' (lost reply) or 'exists' (our own resend landed)
                self.uncertain += units


def pct(sorted_lat, p):
    return round(sorted_lat[min(len(sorted_lat) - 1, int(len(sorted_lat) * p))], 4) if sorted_lat else None


def close_window(w, t1, target, pushback=0):
    """One progress row.  `pushback` is how much the store's own count of
    throttling (including botocore's hidden retries) grew during the window."""
    secs = max(t1 - w.t0, 1e-9)
    lat = sorted(w.lat)
    row = {'t': round(w.t0, 2), 'secs': round(secs, 2), 'writes': w.ok, 'units': w.units,
           'units_per_s': round(w.units / secs, 2), 'throttled': w.throttled, 'pushback': pushback,
           'uncertain_units': w.uncertain,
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


def run_burst(store, run, n, item_kb, workers, first, clock, sleep, budget):
    """n items as fast as `workers` threads can, until the run's budget says stop.
    Returns (stage dict, rows, next item number)."""
    ids = list(range(first, first + n))
    w = Window(clock())
    outcomes, errors, skipped = [], [], [0]
    lock = threading.Lock()

    def work(k):
        mine = ids[k::workers]
        for pos, i in enumerate(mine):
            body = make_body(store, run, i, item_kb)
            u = units_of(store, run, i, body)
            tries = 0
            while True:
                if not budget.reserve(u):             # EVERY attempt is paid for from the budget
                    with lock:
                        skipped[0] += len(mine) - pos
                    return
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
    # `client_units_per_s` is how fast this client could push while the table's bank paid;
    # it is NOT the table's sustained capacity (the rate stages measure that).
    st = {'kind': 'burst', 'items': n, 'item_kb': item_kb, 'wall': round(wall, 3),
          'units': w.units, 'client_units_per_s': round(w.units / wall, 2) if wall else None,
          'throttled': w.throttled, 'pushback': row['pushback'], 'uncertain_units': w.uncertain,
          'not_written': sum(1 for o in outcomes if o != 'written'),
          'skipped_by_limit': skipped[0], 'errors': errors[:3]}
    return st, [row], first + n


def tail_of(rows, tail_sec=TAIL_SEC):
    """(units per second, seconds covered) over the last `tail_sec` seconds of `rows`."""
    secs, units = 0.0, 0
    for r in reversed(rows):
        units += r['units']
        secs += r['secs']
        if secs >= tail_sec:
            break
    return (round(units / secs, 2) if secs else None), round(secs, 1)


def rate_summary(rows, rate):
    """What the windows of one rate stage say about the sustained rate.
    `bank_estimate_units` is only an estimate: units the table took above its
    sustained rate before it first pushed back."""
    tail, tail_secs = tail_of(rows)
    first = next((r['t'] for r in rows if r['throttled'] or r['pushback']), None)
    bank = None
    if first is not None and tail is not None and tail < rate:
        bank = round((rate - tail) * first, 1)
    return {'tail_units_per_s': tail, 'tail_seconds': tail_secs,
            'first_pushback_at_s': first, 'bank_estimate_units': bank,
            'rows': [{k: r[k] for k in ('t', 'secs', 'units_per_s', 'throttled', 'pushback', 'p95')} for r in rows]}


def run_rate(store, run, rate, seconds, item_kb, workers, first, clock, sleep, window, progress, budget):
    """Hold `rate` units per second for `seconds` (or until the table keeps pushing back,
    or the run's budget ends)."""
    pacer = Pacer(rate, clock, sleep)
    t_start = clock()
    counter = [first]
    lock = threading.Lock()
    swap = threading.Lock()                 # a write goes into the current window, or the next one, never a closed one
    cur = [Window(0.0)]
    errors = []
    stopped = [False]

    def work():
        while not stopped[0] and clock() - t_start < seconds:
            if budget.check():
                return
            with lock:
                i = counter[0]
                counter[0] += 1
            body = make_body(store, run, i, item_kb)
            u = units_of(store, run, i, body)
            pacer.wait(u, budget.halt)
            if not budget.reserve(u):
                return
            t0 = clock()
            try:
                out = store.put_if_absent(item_name(run, i), body)
            except Exception as exc:
                errors.append(repr(exc))
                stopped[0] = True
                return
            with swap:
                cur[0].add(u, clock() - t0, out)
            if out == 'conflict':
                sleep(0.1)
    ts = [threading.Thread(target=work) for _ in range(workers)]
    cur[0] = Window(clock() - t_start)
    for t in ts:
        t.start()
    rows, bad_run, reason = [], 0, None
    pb_prev = pushback_of(store)
    try:
        while True:
            if sleep is time.sleep:
                budget.halt.wait(window)                # wakes at once when the run is told to stop
            else:
                sleep(window)
            if budget.halt.is_set():
                for t in ts:                            # the writers leave at their next check
                    t.join()
            finished = not any(t.is_alive() for t in ts)    # looked at before the window is closed,
            with swap:                                      # so every write the threads made is in it
                w, cur[0] = cur[0], Window(clock() - t_start)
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
    except BaseException:
        stopped[0] = True                               # the monitor failed (for example the progress file):
        budget.stop('the soak monitor failed')           # the writers must not go on writing unobserved
        for t in ts:
            t.join()
        raise
    for t in ts:
        t.join()
    units = sum(r['units'] for r in rows)
    secs = sum(r['secs'] for r in rows)
    st = {'kind': 'rate', 'target_units_per_s': rate, 'seconds_asked': seconds,
          'seconds_run': round(secs, 1), 'units': units,
          'units_per_s': round(units / secs, 2) if secs else None,
          'throttled': sum(r['throttled'] for r in rows), 'pushback': sum(r['pushback'] for r in rows),
          'uncertain_units': sum(r['uncertain_units'] for r in rows),
          'stopped': reason, 'errors': errors[:3]}
    st.update(rate_summary(rows, rate))
    return st, rows, counter[0]


def run_plan(store, run, plan, item_kb, workers, max_units, max_seconds, window,
             clock=time.monotonic, sleep=time.sleep, progress=lambda row: None, budget=None):
    budget = budget or Budget(max_units, max_seconds, clock)
    res = {'run': run, 'item_kb': item_kb, 'plan': plan, 'stages': [], 'ok': True, 'stopped': None,
           'max_units': max_units, 'max_seconds': max_seconds}
    first, units, uncertain, t0 = 0, 0, 0, clock()
    for stage in plan:
        why = budget.check()
        if why:
            res['stopped'] = why
            break
        if stage[0] == 'burst':
            st, rows, first = run_burst(store, run, stage[1], item_kb, workers, first, clock, sleep, budget)
            for r in rows:
                progress(dict(r, stage='burst'))
            cut = False
        else:
            secs = min(stage[2], max(budget.deadline - clock(), 0.0))
            st, rows, first = run_rate(store, run, stage[1], secs, item_kb, workers, first,
                                       clock, sleep, window, progress, budget)
            cut = secs < stage[2]                   # the time limit shortened this stage
        units += st['units']
        uncertain += st.get('uncertain_units', 0)
        res['stages'].append(st)
        if st.get('errors') or st.get('not_written') or st.get('uncertain_units'):
            res['ok'] = False
        if st.get('stopped'):
            res['stopped'] = st['stopped']
            break
        if cut:
            budget.time_up()
        why = budget.check() if budget.halt.is_set() else None
        if why:
            res['stopped'] = why
            break
    res['total_units'] = units                      # writes whose reply said "written"
    res['uncertain_units'] = uncertain              # writes whose reply was lost or doubled: they may have landed
    res['total_units_at_most'] = units + uncertain
    res['budget_used'] = budget.used                # every attempt, throttled or not; each is sent once (total_sends=1), so the most the table can have taken
    res['total_seconds'] = round(clock() - t0, 1)
    c = getattr(store, 'counters', {}) or {}
    res['store_counters'] = {k: c[k] for k in sorted(c)}
    res['pushback'] = store.pushback() if hasattr(store, 'pushback') else None
    return res


def read_rows(path):
    rows = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass                            # a line cut short by a crash
    except OSError:
        pass
    return rows


def partial_result(marker, rows, why):
    """A result built from the progress file alone, for a run that did not finish."""
    return {'run': marker.get('run'), 'item_kb': marker.get('item_kb'), 'plan': marker.get('plan_text'),
            'stages': [], 'ok': False, 'partial': True, 'stopped': why, 'rows': rows,
            'total_units': sum(r.get('units', 0) for r in rows),
            'units_may_be_up_to': marker.get('max_units'),   # a burst records no row until it ends
            'total_seconds': round(sum(r.get('secs', 0) for r in rows), 1)}


def write_json(path, obj):
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(obj, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def install_signals(budget):
    """SIGTERM and SIGINT end the run early, with a result.  Returns what to put back.
    The handler only writes a plain attribute: it must not take a lock (Event.set does),
    because it can run inside a thread that already holds it.  A small daemon thread
    sees the attribute within 0.1 s and calls budget.stop() in the ordinary way."""
    old = []
    if threading.current_thread() is not threading.main_thread():
        return old
    for name in ('SIGTERM', 'SIGINT'):
        sig = getattr(signal, name, None)
        if sig is None:
            continue
        try:
            prev = signal.signal(sig, lambda s, f, n=name: setattr(
                budget, 'signalled', f'{n} received, the run ended early'))
        except (ValueError, OSError):
            continue
        old.append((sig, prev))
    if old:
        def watch():
            while not budget.finished and not budget.halt.is_set():
                if budget.signalled:
                    budget.stop(budget.signalled)
                    return
                time.sleep(0.1)
        threading.Thread(target=watch, daemon=True).start()
    return old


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
    marker_path = os.path.join(a.out, 'soak_started.json')
    prog = os.path.join(a.out, 'soak_progress.jsonl')
    resumed = os.environ.get('PISOT_RESUME') == '1'
    if resumed and os.path.exists(final):
        print('soak.json is already there; nothing to do')
        return 0
    if resumed and os.path.exists(marker_path):
        # The run began and then the node or the runner restarted it.  Writing it all again
        # would cost up to four times the units, so report what the progress file holds.
        try:
            with open(marker_path) as f:
                marker = json.load(f)
            res = partial_result(marker, read_rows(prog),
                                 'interrupted: the run was restarted before it finished, and is not repeated')
            res['interrupted'] = True
            res['node'] = os.environ.get('PISOT_NODE_NAME', '')
            write_json(final, res)
        except (OSError, ValueError) as exc:
            print(f'error: cannot write the interrupted result: {exc!r}', file=sys.stderr)
            return 1
        print(f'interrupted run: {res["total_units"]} units were written before the restart; not repeated')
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
            max_pool_connections=max(10, a.threads + 2),
            total_sends=1)              # one attempt is one send: no hidden resend that could land twice
    except ImportError as exc:
        print(f'error: botocore (the in-process DynamoDB client) cannot be imported: {exc}', file=sys.stderr)
        return 2
    marker = {'run': run, 'item_kb': a.item_kb, 'plan_text': a.plan, 'max_units': a.max_units,
              'max_seconds': a.max_seconds, 'started_utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}
    try:
        write_json(marker_path, marker)             # first, so a restart knows writes may have been made
        open(prog, 'w').close()
    except OSError as exc:
        print(f'error: cannot write in {a.out}: {exc!r}', file=sys.stderr)
        return 1

    def progress(row):
        with open(prog, 'a') as f:
            f.write(json.dumps(row, sort_keys=True) + '\n')
        print(json.dumps(row, sort_keys=True), flush=True)
    budget = Budget(a.max_units, a.max_seconds, time.monotonic)
    old_handlers = install_signals(budget)          # kept until the result is written, so a signal
    try:                                            # during chronyc or the write cannot kill the run
        try:
            res = run_plan(store, run, plan, a.item_kb, a.threads, a.max_units, a.max_seconds, a.window,
                           progress=progress, budget=budget)
        except Exception as exc:
            # Still a result and exit 0: a crash would make the runner start the soak again.
            budget.stop(f'the soak stopped with an error: {exc!r}')      # no writer goes on writing
            print(f'error: the soak stopped: {exc!r}', file=sys.stderr)
            res = partial_result(marker, read_rows(prog), f'the soak stopped with an error: {exc!r}')
            res['error'] = repr(exc)
            res['budget_used'] = budget.used            # known here, unlike after a restart
        res['node'] = os.environ.get('PISOT_NODE_NAME', '')
        res['clock'] = clock_info()
        res['table'] = store.table
        res['region'] = store.region
        try:
            write_json(final, res)
        except OSError as exc:
            print(f'error: cannot write the result: {exc!r}', file=sys.stderr)
            return 1
    finally:
        budget.finished = True
        for sig, prev in old_handlers:
            signal.signal(sig, prev)
    print(f'done: {res["total_units"]} units in {res["total_seconds"]} s; ok={res["ok"]}; '
          f'stopped={res["stopped"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
