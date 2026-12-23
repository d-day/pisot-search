"""Collect real Pisot units by vanishing pattern (mask), any trace, for validating the bound."""
import sys, random, json, time
sys.path.insert(0, sys.argv[1])
import numpy as np
from ident_tools import is_pisot, decompose
random.seed(int(sys.argv[2])); budget = float(sys.argv[3])
SITE = {1: [1, 1, 1], 2: [1, 0, 1], 3: [1, -1, 1]}       # z^2+(2-j)z+1
def rem(a, b):
    a = a[:]
    for i in range(len(a)-len(b)+1):
        c = a[i]
        for j, bc in enumerate(b): a[i+j] -= c*bc
    return a[-(len(b)-1):]
out = {}; t0 = time.time(); seen = set(); tries = 0
while time.time()-t0 < budget:
    d = random.randint(7, 14); tries += 1
    r = random.choice((1, 2, 3))
    c = [1]+[random.randint(-r, r) for _ in range(d-1)]+[random.choice((1, -1))]
    # cheap necessary condition first: |P(1)|,|P(-1)| nonzero
    if tuple(c) in seen: continue
    if not is_pisot(c): continue
    seen.add(tuple(c))
    try:
        H0, L, e, dl = decompose(c)
    except AssertionError:
        continue
    t = (len(H0)-1)//2
    if t < 3 or len(H0) % 2 == 0: continue
    mask = sum(1 << (j-1) for j in (1, 2, 3) if all(x == 0 for x in rem(H0, SITE[j])))
    case = 'AB'[1-e]+str(dl)
    out.setdefault((case, mask), []).append(dict(c=c, H0=H0, L=L, case=case, mask=mask, t=t))
print('tries', tries, 'units', len(seen))
for k in sorted(out): print(k, len(out[k]), 'L values', sorted({u['L'] for u in out[k]})[:8])
json.dump([u for k in sorted(out) for u in out[k]], open(sys.argv[4], 'w'))
