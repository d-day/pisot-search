"""Validation on real Pisot units: no witness may ever give a negative bound.
For each random small Pisot unit: build its cell (case, L, mask, t, trace), take its true
prefix (random length), and minimise the bound over witnesses in each variant."""
import sys, math, random
sys.path.insert(0, sys.argv[1])
import numpy as np
import pb
from ident_tools import pisot_units
random.seed(11); rng = np.random.default_rng(3)
worst = {}
count = 0
for c, info in pisot_units(seed=3, per_degree=int(sys.argv[2])):
    H0, L, e, dl = info
    t = (len(H0)-1)//2
    if t < 2: continue
    case = 'AB'[1-e] + str(dl)
    # mask from exact divisibility of Q at y=1,2,3 <=> H0(beta_j)=0
    mask = 0
    for j in (1, 2, 3):
        b = pb.site_points(j)[0]
        # exact test: remainder of H0 mod z^2+(2-j)z+1 in w=-z coords -> evaluate numerically, tiny threshold
        z = -b
        if abs(np.polyval(H0, z)) < 1e-9: mask |= 1 << (j-1)
    cell = pb.Cell(case, L, mask, t=t, k=c[1])
    A = H0[1:t+1]
    if not (cell.F(A[0]) > 0): raise SystemExit(('F<=0', c))
    n = random.randint(1, t)
    mom = cell.moments(A[:n])
    for variant in ('old', 'circ', 'disc'):
        for M in (12, 24):
            for deg in (4, 10):
                val, x = pb.optimise(cell, variant, M, mom, A[0], deg=min(deg, M-2), maxiter=200)
                key = variant
                if val < worst.get(key, (1e9,))[0]:
                    worst[key] = (val, c, case, L, mask, t, n, M)
                if val < -1e-7:
                    print('EXCLUDES A REAL PISOT UNIT', variant, M, val, c, case, L, mask, t, n, flush=True)
    count += 1
print('Pisot units tested', count)
for k, v in worst.items(): print('smallest optimised bound', k, v)
