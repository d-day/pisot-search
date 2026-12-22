#!/usr/bin/env python3
"""Where core time goes, from a worker's shadow ledger. Measurement only.

  python3 analysis/subtask_timing.py shadow_ledger.jsonl[.gz]

Prints: core time by outcome, overhead per attempt, idle cores per run, the
cost of each requested stop, and speed per process against how many ran at
once. Results and their limits: docs/TIMEOUT_MEASUREMENTS.md.
"""
import bisect
import collections
import datetime
import gzip
import json
import statistics
import sys

LONG_SEC = 100     # attempts long enough for a steady speed
STOP_SEC = 240     # window before run_end that holds a whole drain


def ts(e):
    return datetime.datetime.fromisoformat(e['ts_wall'].replace('Z', '+00:00')).timestamp()


def load(path):
    """[{start, attempts, end}] per worker run, in file order."""
    runs = []
    with (gzip.open if path.endswith('.gz') else open)(path, 'rt') as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue   # torn last line
            if e.get('event') == 'run_start':
                runs.append({'start': e, 'attempts': [], 'end': None})
            elif runs and e.get('event') == 'subtask_attempt' and e.get('kind') == 'spec' \
                    and e.get('attempt_wall_sec') is not None:
                runs[-1]['attempts'].append(e)
            elif runs and e.get('event') == 'run_end':
                runs[-1]['end'] = e
    return runs


class Busy:
    """Integral of the number of attempts running, from their time windows."""

    def __init__(self, attempts):
        pts = sorted(p for x in attempts
                     for p in ((ts(x) - x['attempt_wall_sec'], 1), (ts(x), -1)))
        self.t, self.c, self.i, c = [], [], [], 0
        for t, d in pts:
            self.i.append(self.i[-1] + c * (t - self.t[-1]) if self.t else 0.0)
            c += d
            self.t.append(t)
            self.c.append(c)

    def upto(self, t):
        k = bisect.bisect_right(self.t, t) - 1
        return 0.0 if k < 0 else self.i[k] + self.c[k] * (t - self.t[k])

    def between(self, a, b):
        return self.upto(b) - self.upto(a)


def main(path):
    runs = [r for r in load(path) if r['attempts']]
    every = [x for r in runs for x in r['attempts']]
    total = sum(x['elapsed'] or 0 for x in every)
    print(f'{len(every)} attempts, {total / 3600:.1f} core-hours')

    print('\nCore time by outcome')
    by = collections.defaultdict(list)
    for x in every:
        by[x['status']].append(x['elapsed'] or 0)
    for k, v in sorted(by.items(), key=lambda kv: -sum(kv[1])):
        print(f'  {k:15} n={len(v):6} {100 * sum(v) / total:5.1f}%')
    over = sum(x['attempt_wall_sec'] - (x['elapsed'] or 0) + (x.get('checkpoint_sec') or 0)
               for x in every)
    print(f'  overhead (hand-out, result, checkpoint): {100 * over / total:.2f}% of core time')

    print('\nPer run: idle cores, and node-seconds lost at a requested stop')
    speed = collections.defaultdict(lambda: collections.defaultdict(list))
    stops = []
    for r in runs:
        if len(r['attempts']) < 100:
            continue
        w, b = r['start']['workers'], Busy(r['attempts'])
        a, z = b.t[0], b.t[-1]
        stop = ''
        if r['end'] and str(r['end'].get('reason')).startswith('signal'):
            e = ts(r['end'])
            # Only when the node was full just before; else the loss is not the stop's.
            if b.between(e - 2.5 * STOP_SEC, e - 1.25 * STOP_SEC) >= 0.9 * w * 1.25 * STOP_SEC:
                stops.append(STOP_SEC - b.between(e - STOP_SEC, e) / w)
                stop = f'{stops[-1]:.0f} s'
        print(f"  {r['start']['ts_wall'][:16]} {(z - a) / 3600:6.2f} h  "
              f'idle {100 * (1 - b.between(a, z) / (w * (z - a))):5.1f}%  stop {stop or "-"}')
        for x in r['attempts']:
            if (x['elapsed'] or 0) >= LONG_SEC:
                n = b.between(ts(x) - x['attempt_wall_sec'], ts(x)) / x['attempt_wall_sec']
                cell = f"{x['case']}{x['t']} d{x['delta']} L{x['L']}"
                speed[cell][int((n - .01) // 4)].append(
                    (n, x['nodes'] / x['phases']['enum_sec'] / 1e6))
    if stops:
        print(f'  {len(stops)} stops, mean {statistics.mean(stops):.0f} s of the whole node')

    print('\nM nodes/s per process by number running (cells seen at 3 or more levels)')
    for cell, d in sorted(speed.items()):
        d = {k: v for k, v in d.items() if len(v) >= 20}
        if len(d) < 3:
            continue
        for k, v in sorted(d.items()):
            n, s = (statistics.mean(c) for c in zip(*v))
            print(f'  {cell:11} {4 * k + 1:2}-{4 * k + 4:2} running: {s:.3f} each, '
                  f'{n * s:.2f} total  (n={len(v)})')


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
