"""python complement_windows.py FULL.json BASELINE.json OUT.json
The A_1 values of every (cell, mask) that the baseline had already excluded: full admissible range minus the
baseline's surviving list.  Running drive2.py on OUT makes the claims at t = 14 independent of the baseline's
certificates (collect.py is then given FULL.json)."""
import sys, json
full, base = json.load(open(sys.argv[1])), json.load(open(sys.argv[2]))
out = {}; n = 0
for key, w in full.items():
    alive = {}
    for mask, lst in w['alive'].items():
        rest = sorted(set(lst) - set(base.get(key, {}).get('alive', {}).get(mask, [])))
        if rest: alive[mask] = rest; n += len(rest)
    if alive: out[key] = dict(lo=w['lo'], hi=w['hi'], alive=alive)
json.dump(out, open(sys.argv[3], 'w'))
print('cells', len(out), '(mask, A_1) values', n)
