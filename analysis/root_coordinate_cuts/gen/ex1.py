"""First look: old family (X_j >= 1 at sites 0,1,4, pole numerators, n >= 1) in root coordinates,
mask 0, all patterns k1 = number of roots of Q below 1.  Prints the best patterns and the site values there."""
import sys, time, math
sys.path.insert(0, sys.argv[1])
import numpy as np
from model import Model
t = 14
def run(case, L, A1, show=3):
    e = int(case[0] == 'A'); dl = int(case[1])
    B0 = (e == 0 and dl == 0)
    xmin = {0: 2.0 if B0 else 1.0, 1: 1.0, 4: 2.0 if B0 else 1.0}
    wmin = {}
    if dl: wmin[0] = 2.0 if case == 'A1' else 1.0
    if e: wmin[4] = 2.0 if case == 'A1' else 1.0
    out = []
    for k1 in range(0, t+1):
        M = Model(case, L, t, 0, A1, [1], [k1, t-k1], xmin=xmin, wmin=wmin)
        st, val, r = M.solve()
        out.append((val if st == 'ok' else -1e9, k1, st, M, r))
    out.sort(key=lambda z: -z[0])
    for val, k1, st, M, r in out[:show]:
        if st != 'ok':
            print('  k1=%d %s' % (k1, st)); continue
        sv = M.site_values(r['x'])
        y, v = M.roots(r['x'])
        print('  %s L=%d A1=%d k1=%2d value %8.4f  F=%.3f  X=%s  W=%s  lam=%s vmax=%.3f resid=%.1e' % (
            case, L, A1, k1, val, M.F, ['%.2f' % sv[j]['X'] for j in range(5)], ['%.2f' % sv[j]['W'] for j in range(5)],
            ['%s:%.2f' % (c.name, l) for c, l in zip(M.cons, r['lam'])], v[-1], r['resid']))
    return out
if __name__ == '__main__':
    t0 = time.time()
    for spec in sys.argv[2:]:
        case, L, A1 = spec.split(':')
        run(case, int(L), int(A1))
    print('%.1fs' % (time.time()-t0))
