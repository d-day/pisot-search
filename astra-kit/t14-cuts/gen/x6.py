"""End-to-end numerical test of the bound: for random symmetric configurations on the circle
(real X_j, treated as admissible when they meet the lower limits the sup assumes) the true
quantity Psi must never exceed bound(witness), for random witnesses."""
import sys, math
sys.path.insert(0, sys.argv[1])
import numpy as np
import pb
rng = np.random.default_rng(7)
def config(cell, conc):
    t = cell.N//2
    ang = np.abs(rng.vonmises(0.0, conc, t)) if conc > 0 else rng.uniform(0, np.pi, t)
    ang = np.clip(ang, 1e-3, np.pi-1e-3)
    return np.concatenate([np.exp(1j*ang), np.exp(-1j*ang)])
def psi(cell, variant, pts, tau, Lf):
    """true value for the configuration; returns (psi, A1, moments, ok)."""
    L = cell.L; N = len(pts)
    diff = np.abs(pts[:, None]-pts[None, :]); np.fill_diagonal(diff, 1.0)
    logDelta = float(np.sum(np.log(diff)))
    X = [L*float(np.prod(np.abs(pts - pb.site_points(j)[0]))) for j in range(5)]
    K = 80
    m = np.array([np.sum(pts**k).real for k in range(K+1)])
    A1 = L*(m[1] + sum(2*math.cos(pb.PHI[j]) for j in cell.J))
    F = cell.F(A1)
    val = logDelta + sum(cell.r[j]*math.log(X[j]/L) for j in range(5)) + (cell.deg+N)*math.log(L) \
          - N*(1+math.log(tau)) + tau*(F - sum(cell.alpha[j]/X[j] for j in range(5) if cell.take[j]))
    if variant != 'old':
        if not cell.e:  val -= math.log(X[4]*cell.k4/2**cell.B0)
        if not cell.dl: val -= math.log(X[0]*cell.k0/2**cell.B0)
    # admissibility in the sense the sup assumes: X_j >= 1 (>= 2 for the even class in B0 without site 2)
    ok = all(x >= 1 for x in X)
    if cell.B0 and 2 not in cell.J: ok = ok and X[0] >= 2 and X[2] >= 2 and X[4] >= 2
    if variant != 'old':   # pi_1, pi_{-1} >= 1
        if not cell.e:  ok = ok and X[4]*cell.k4/2**cell.B0 >= 1
        if not cell.dl: ok = ok and X[0]*cell.k0/2**cell.B0 >= 1
    return val, A1, m, ok
# real-variable sup: monkeypatch integer search by a real one (>= the same lower limits), parity bonus off
def best_real(f, xstar, par, xmin=1):
    first = xmin if par is None or par == 1 else 2
    xs = [first, max(first, xstar)] + [first*1.5**i for i in range(40)]
    return max(f(x) for x in xs)
pb._best_int = best_real
orig_xsup = pb.xsup
bad = 0; tested = 0; tight = 1e9
for trial in range(4000):
    case = rng.choice(['A0', 'A1', 'B0', 'B1']); L = int(rng.integers(2, 10)); mask = int(rng.integers(0, 8))
    cell = pb.Cell(str(case), L, mask)
    cell.case_parity_off = True
    pts = config(cell, rng.choice([0, 0.3, 1.0, 2.0]))
    variant = str(rng.choice(['old', 'circ', 'disc']))
    M = int(rng.choice([24, 36, 48, 60]))
    tau = float(np.exp(rng.uniform(1, 6)))
    lam = np.abs(rng.normal(0, rng.choice([1, 5, 20]), 5))
    if variant != 'old':
        for j in cell.J: lam[j] = max(lam[j], 2.0)
    P = rng.normal(0, rng.choice([0.01, 0.2, 1.0]), int(rng.integers(1, M-2)))
    val, A1, m, ok = psi(cell, variant, pts, tau, L)
    if not ok: continue
    n = int(rng.integers(0, 8))
    # parity bonus must be off for real-X test: emulate by using case label without bonus
    save = cell.case; cell.case = 'XX' if cell.case in ('B1', 'A0') else cell.case
    b = pb.bound(cell, variant, M, tau, lam, P, list(m[1:n+1]), A1)
    cell.case = save
    tested += 1
    tight = min(tight, b - val)
    if b < val - 1e-7:
        bad += 1
        if bad < 10: print('VIOLATION', case, L, mask, variant, M, n, 'psi', val, 'bound', b)
print('tested', tested, 'admissible configurations; violations', bad, '; smallest slack', tight)
