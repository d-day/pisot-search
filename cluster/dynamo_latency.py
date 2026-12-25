#!/usr/bin/env python3
"""How fast is the pisot-pieces DynamoDB table from this machine?

A program job (docs/JOBS.md, "Program jobs") runs it on one node, from a pushed
`runs/<id>` branch that is never merged:

    python3 cluster/ops/job.py start dynamo-latency-1 --code runs/dynamo-latency-1 \
        --workdir cluster --program "dynamo_latency.py {out} {workers}" \
        --pip botocore==1.45.8 jmespath==1.1.0 python-dateutil==4.0.0 six==1.17.0 urllib3==2.8.1 \
        --what ... --learn ... --series ...

(`--pip` only if the node's own Python has no botocore; the program says so and
exits 2 when it cannot import it.  On an AWS node the table is reached with the
machine's own role, so no key is needed.)

It uses the same store the piece mirror uses (`DynamoPieceStore`), so the numbers
are what the mirror would see, connection and all.  It writes two things:
`<out>/latency.json` (all numbers) and a short summary on stdout.

What it measures, each with fresh item names so every write is a first write:
  put 1 writer   N conditional puts of one 1 KB record, one after another
  get            N strongly consistent reads of those records
  put 4 writers  N puts spread over 4 threads, wall time and puts per second
  put 8 writers  the same with 8 threads

It writes about 3 * N items (default N = 60, so 180 writes, about 7 s of the
table's 25 writes per second) into the namespace `latency-probe/<run id>`.
Nodes cannot delete items, so they stay; each is 1 KB.

Exit: 0 done, 1 a write was not 'written' or a call failed, 2 cannot start
(no botocore, bad arguments).
"""
import argparse
import json
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

BODY_BYTES = 1024


def body(i, run):
    rec = {'probe': run, 'i': i, 'pad': ''}
    pad = BODY_BYTES - len(json.dumps(rec, sort_keys=True))
    rec['pad'] = 'x' * max(pad, 0)
    return json.dumps(rec, sort_keys=True).encode()


def name(run, i):
    return f'pieces/probe/out/{run}-{i:05d}.json'


def summary(secs):
    """Plain numbers for a list of per-call seconds."""
    s = sorted(secs)
    if not s:
        return {'n': 0}
    return {'n': len(s), 'mean': round(statistics.fmean(s), 4),
            'p50': round(s[len(s) // 2], 4),
            'p95': round(s[min(len(s) - 1, int(len(s) * 0.95))], 4),
            'max': round(s[-1], 4), 'total': round(sum(s), 3)}


RETRIES = 5            # a 'conflict' (the table said slow down) is tried again, as the mirror does


def timed_puts(store, run, ids, pause=0.2):
    """Put each id, one after another.  A 'conflict' (throttled) is retried up to
    RETRIES times and the time of the retries counts.  Returns (per-call seconds,
    final outcomes, number of retries)."""
    secs, outcomes, retries = [], [], 0
    for i in ids:
        t0 = time.perf_counter()
        out = store.put_if_absent(name(run, i), body(i, run))
        n = 0
        while out == 'conflict' and n < RETRIES:
            n += 1
            time.sleep(pause * n)
            out = store.put_if_absent(name(run, i), body(i, run))
        retries += n
        outcomes.append(out)
        secs.append(time.perf_counter() - t0)
    return secs, outcomes, retries


def parallel_puts(store, run, ids, writers):
    """The same puts on `writers` threads.  Returns wall seconds, per-call seconds, outcomes."""
    chunks = [ids[k::writers] for k in range(writers)]
    results = [None] * writers          # per thread: (seconds, outcomes, retries)
    errors = []

    def work(k):
        try:
            results[k] = timed_puts(store, run, chunks[k])
        except Exception as exc:   # reported, never swallowed
            errors.append(repr(exc))
    threads = [threading.Thread(target=work, args=(k,)) for k in range(writers)]
    t0 = time.perf_counter()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    wall = time.perf_counter() - t0
    secs = [x for r in results if r for x in r[0]]
    outcomes = [x for r in results if r for x in r[1]]
    retries = sum(r[2] for r in results if r)
    return wall, secs, outcomes, errors, retries


def run_probe(store, run, n, writers=(4, 8)):
    """The whole measurement on `store`.  Returns the result dict."""
    out = {'run': run, 'n': n, 'body_bytes': BODY_BYTES, 'ok': True, 'problems': []}

    def check(label, outcomes, errors=()):
        bad = [o for o in outcomes if o != 'written']
        if bad or errors:
            out['ok'] = False
            out['problems'].append(f'{label}: {len(bad)} not written ({sorted(set(bad))}), '
                                   f'errors {list(errors)[:2]}')

    store.get_bytes(name(run, 99999))                 # open the connection first
    nxt = 0
    ids = list(range(nxt, nxt + n)); nxt += n
    secs, outcomes, retries = timed_puts(store, run, ids)
    check('put 1 writer', outcomes)
    out['put_1_writer'] = summary(secs)
    out['put_1_writer']['retries'] = retries
    out['put_1_writer']['per_second'] = round(n / sum(secs), 2) if sum(secs) else None

    gets = []
    for i in ids:
        t0 = time.perf_counter()
        if store.get_bytes(name(run, i)) is None:
            out['ok'] = False
            out['problems'].append(f'get: item {i} not found after it was written')
        gets.append(time.perf_counter() - t0)
    out['get'] = summary(gets)

    for w in writers:
        ids = list(range(nxt, nxt + n)); nxt += n
        wall, secs, outcomes, errors, retries = parallel_puts(store, run, ids, w)
        check(f'put {w} writers', outcomes, errors)
        row = summary(secs)
        row['retries'] = retries
        row['wall'] = round(wall, 3)
        row['per_second'] = round(n / wall, 2) if wall else None
        out[f'put_{w}_writers'] = row
    c = getattr(store, 'counters', {}) or {}
    out['store_counters'] = {k: c[k] for k in sorted(c)}
    out['pushback'] = store.pushback() if hasattr(store, 'pushback') else None
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('out', help='output folder (the {out} of a program job)')
    ap.add_argument('workers', nargs='?', default='0', help='ignored (the {workers} of a program job)')
    ap.add_argument('--n', type=int, default=60, help='puts per phase (default 60, at most 500)')
    ap.add_argument('--table', default=None)
    ap.add_argument('--region', default=None)
    args = ap.parse_args(argv)
    if not 1 <= args.n <= 500:
        print('error: --n must be 1..500', file=sys.stderr)
        return 2
    os.makedirs(args.out, exist_ok=True)
    final = os.path.join(args.out, 'latency.json')
    if os.environ.get('PISOT_RESUME') == '1' and os.path.exists(final):
        print('latency.json is already there; nothing to do')
        return 0
    try:
        import piece_store_dynamo
        run = time.strftime('%Y%m%d-%H%M%S', time.gmtime()) + f'-{os.getpid()}'
        store = piece_store_dynamo.DynamoPieceStore(
            table=args.table, region=args.region, namespace=f'latency-probe/{run}',
            host=os.environ.get('PISOT_NODE_NAME', ''))
    except ImportError as exc:
        print(f'error: botocore (the in-process DynamoDB client) cannot be imported: {exc}',
              file=sys.stderr)
        return 2
    try:
        res = run_probe(store, run, args.n)
    except Exception as exc:
        print(f'error: the measurement stopped: {exc!r}', file=sys.stderr)
        return 1
    res['node'] = os.environ.get('PISOT_NODE_NAME', '')
    res['table'] = store.table
    res['region'] = store.region
    tmp = final + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(res, f, indent=1, sort_keys=True)
    os.replace(tmp, final)             # complete or absent, never half a file
    for key in ('put_1_writer', 'get', 'put_4_writers', 'put_8_writers'):
        r = res[key]
        print(f'{key:14s} n={r["n"]} mean={r["mean"]}s p50={r["p50"]}s p95={r["p95"]}s '
              f'max={r["max"]}s' + (f' wall={r["wall"]}s {r["per_second"]}/s' if 'wall' in r else ''))
    print('ok' if res['ok'] else 'PROBLEMS: ' + '; '.join(res['problems']))
    return 0 if res['ok'] else 1


if __name__ == '__main__':
    sys.exit(main())
