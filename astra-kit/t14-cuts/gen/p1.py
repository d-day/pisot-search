"""Primal side: maximise the true quantity over point configurations (14 angles), subject to the
first moment and X_j >= X_min.  If the maximum is >= 0 the node cannot be excluded by ANY
kernel/witness of this family; if it is < 0 the gap to the current bound is what a better
kernel could still gain.  mask 0 only."""
import sys, math
sys.path.insert(0, sys.argv[1])
import numpy as np
from scipy.optimize import minimize
import pb
case, L, A1, trials = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
cell = pb.Cell(case, L, 0)
t = 14; N = 28
m1 = A1/L; F = cell.F(A1)
sites = [pb.site_points(j)[0] for j in range(5)]
xmin = [1.0]*5
if cell.B0: xmin = [2.0, 1.0, 2.0, 1.0, 2.0]
def parts(ang):
    pts = np.concatenate([np.exp(1j*ang), np.exp(-1j*ang)])
    diff = np.abs(pts[:, None]-pts[None, :]); np.fill_diagonal(diff, 1.0)
    logDelta = float(np.sum(np.log(diff)))
    X = [L*float(np.prod(np.abs(pts-b))) for b in sites]
    return logDelta, X
def psi(ang, ident=True):
    logDelta, X = parts(ang)
    rem = F - sum(cell.alpha[j]/X[j] for j in range(5) if cell.take[j])
    if rem <= 0: return -1e6
    v = logDelta + sum(cell.r[j]*math.log(X[j]/L) for j in range(5)) + (cell.deg+N)*math.log(L) + N*math.log(rem/N)
    if ident:
        b = cell.B0
        if not cell.e: v -= math.log(X[4]) - b*math.log(2)
        if not cell.dl: v -= math.log(X[0]) - b*math.log(2)
    return v
rng = np.random.default_rng(int(sys.argv[6]) if len(sys.argv) > 6 else 0)
cons = [{'type': 'eq', 'fun': lambda a: 2*np.sum(np.cos(a)) - m1}]
for j in range(5):
    cons.append({'type': 'ineq', 'fun': (lambda a, j=j: math.log(max(parts(a)[1][j], 1e-300)/xmin[j]))})
out = {}
for ident in (True, False):
    best = -1e9; bestang = None
    for trial in range(trials):
        # starts biased towards w=1 (theta small), since m1 > 0
        a0 = np.sort(rng.uniform(0.05, np.pi-0.05, t)**rng.uniform(0.8, 1.6))
        a0 = np.clip(a0, 0.02, np.pi-0.02)
        try:
            res = minimize(lambda a: -psi(a, ident), a0, method='SLSQP', constraints=cons, bounds=[(1e-3, np.pi-1e-3)]*t, options=dict(maxiter=800, ftol=1e-11))
        except Exception:
            continue
        a = res.x
        if abs(2*np.sum(np.cos(a)) - m1) < 1e-6 and all(x >= xm*(1-1e-6) for x, xm in zip(parts(a)[1], xmin)):
            v = psi(a, ident)
            if v > best: best = v; bestang = np.sort(a)
    ld, X = parts(bestang)
    print(case, 'L', L, 'A1', A1, 'F %.3f' % F, 'identity' if ident else 'old     ', 'max over configurations: %.4f' % best,
          ' X_j', np.round(X, 3), 'angles/pi', np.round(bestang/np.pi, 3), flush=True)
