#!/usr/bin/env python3
"""Probe Astra's exact residue-moment check at rising prefix caps.

  python3 analysis/survivor_budgets/astra_probe.py IN.jsonl OUT.jsonl [--procs 4]

IN has one survivor per line: {"case", "delta", "Q" (descending), ...}; any
other fields are copied through. OUT gets the input plus "astra": a list of
{"cap", "unresolved", "prefixes", "n", "sec"} for caps 2k, 20k, 200k, stopping
early once a cap settles it (unresolved == 0) or a call takes over WALL/4 s.
Runs at nice 19.
"""
import argparse, json, os, sys, time, multiprocessing as mp

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, 'analysis', 'astra'))
CAPS = (2000, 20000, 200000)
WALL = 900


def one(item):
    import verify
    out = []
    for cap in CAPS:
        t0 = time.time()
        try:
            unres, nodes, n = verify.check(item['case'], item['delta'], item['Q'], k=2,
                                           max_prefixes=cap)
            res = {'unresolved': unres, 'prefixes': nodes, 'n': n}
        except Exception as e:  # record and move on
            res = {'error': repr(e)[:200]}
        res.update(cap=cap, sec=round(time.time() - t0, 3))
        out.append(res)
        if res.get('unresolved') == 0 or 'error' in res or res['sec'] > WALL / 4:
            break
    return dict(item, astra=out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('inp'); ap.add_argument('out')
    ap.add_argument('--procs', type=int, default=4)
    a = ap.parse_args()
    os.nice(19)
    items = [json.loads(l) for l in open(a.inp) if l.strip()]
    with mp.Pool(a.procs) as pool, open(a.out, 'a') as f:
        for r in pool.imap_unordered(one, items):
            f.write(json.dumps(r) + '\n'); f.flush()
    print('done', len(items))


if __name__ == '__main__':
    main()
