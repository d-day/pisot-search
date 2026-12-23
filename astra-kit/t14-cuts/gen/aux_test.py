"""Cheap test: do the point configurations that defeat the root-bound family at L = 4..7 survive
extra integrality constraints from small integer polynomials Q' of degree 2 and 3?

For Q' coprime to Q:  Res(Q,Q') = L^deg(Q') * prod_i Q'(y_i)  is a nonzero integer, so
    sum_i log|Q'(y_i)| + deg(Q') log L >= 0.                              (*)
y_i = 2 - 2 cos(theta_i) are the t = 14 roots of Q (mask 0 only, as in gen/p1.py).

Primal side, same objective psi as gen/p1.py with the identity.  Cutting-plane loop: optimise,
find bank members that violate (*), add the worst ones, repeat.  If the final maximum is >= 0
with (*) holding for the WHOLE bank, no witness of the family can exclude the cell even with these
constraints (a local search gives a lower bound on the true maximum, so >= 0 is conclusive,
< 0 is not).  Branch Q' | Q is NOT handled: it only matters if the coprime branch is excluded.

usage: python aux_test.py LIB GEN trials [cell ...]      cell = case:L:A1  e.g. A0:6:42
"""
import sys, math, concurrent.futures as cf
LIB, GEN, TRIALS = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.path.insert(0, LIB); sys.path.insert(0, GEN)
import numpy as np
from scipy.optimize import minimize
import pb

T = 14; N = 28
CELLS = ['A0:7:52', 'A1:7:48', 'B0:7:46', 'B1:7:42', 'A0:6:42', 'A1:6:39', 'B0:6:37', 'B1:6:33',
         'A0:5:33', 'A1:5:30', 'B0:5:28', 'B1:5:26', 'A0:4:25', 'A1:4:23', 'B0:4:21', 'B1:4:19']


def make_bank():
    bank = []
    for a in range(1, 8):                      # y^2 - a y + b
        for b in range(1, 17):
            D = a*a - 4*b
            if D <= 0 or math.isqrt(D)**2 == D:
                continue
            lo, hi = (a - math.sqrt(D))/2, (a + math.sqrt(D))/2
            if lo > 0 and hi < 4:
                bank.append((1, -a, b))
    for c0 in range(2, 9):                     # non-monic: c0 y^2 - a y + b, primitive, roots real in (0,4)
        for a in range(1, 8*c0):
            for b in range(1, 16*c0):
                if math.gcd(math.gcd(c0, a), b) != 1:
                    continue
                D = a*a - 4*b*c0
                if D <= 0 or math.isqrt(D)**2 == D:
                    continue                   # complex or rational roots
                if a/(2*c0) >= 4 or 16*c0 - 4*a + b <= 0:
                    continue                   # a root at or beyond 4
                bank.append((c0, -a, b))
    for a in range(1, 12):                     # y^3 - a y^2 + b y - c
        for b in range(1, 41):
            for c in range(1, 65):
                co = (1, -a, b, -c)
                if any(np.polyval(co, k) == 0 for k in (1, 2, 3)):
                    continue                   # integer root: reducible
                r = np.roots(co)
                if np.all(np.abs(r.imag) < 1e-9) and np.all(r.real > 0) and np.all(r.real < 4):
                    bank.append(co)
    return bank


def run_cell(spec):
    case, L, A1 = spec.split(':'); L = int(L); A1 = int(A1)
    bank = make_bank()
    cell = pb.Cell(case, L, 0)
    m1 = A1/L; F = cell.F(A1)
    sites = [pb.site_points(j)[0] for j in range(5)]
    xmin = [1.0]*5
    if cell.B0: xmin = [2.0, 1.0, 2.0, 1.0, 2.0]

    def parts(ang):
        pts = np.concatenate([np.exp(1j*ang), np.exp(-1j*ang)])
        diff = np.abs(pts[:, None]-pts[None, :]); np.fill_diagonal(diff, 1.0)
        return float(np.sum(np.log(diff))), [L*float(np.prod(np.abs(pts-b))) for b in sites]

    def psi(ang):
        logDelta, X = parts(ang)
        rem = F - sum(cell.alpha[j]/X[j] for j in range(5) if cell.take[j])
        if rem <= 0: return -1e6
        v = logDelta + sum(cell.r[j]*math.log(X[j]/L) for j in range(5)) + (cell.deg+N)*math.log(L) + N*math.log(rem/N)
        b = cell.B0
        if not cell.e: v -= math.log(X[4]) - b*math.log(2)
        if not cell.dl: v -= math.log(X[0]) - b*math.log(2)
        return v

    def g(ang, q):                             # constraint (*) for bank member q; >= 0 required
        y = 2 - 2*np.cos(ang)
        return float(np.sum(np.log(np.maximum(np.abs(np.polyval(q, y)), 1e-300)))) + (len(q)-1)*math.log(L)

    rng = np.random.default_rng(1000*L + A1)
    base = [{'type': 'eq', 'fun': lambda a: 2*np.sum(np.cos(a)) - m1}]
    for j in range(5):
        base.append({'type': 'ineq', 'fun': (lambda a, j=j: math.log(max(parts(a)[1][j], 1e-300)/xmin[j]))})

    def optimise(active, starts):
        cons = base + [{'type': 'ineq', 'fun': (lambda a, q=q: g(a, q))} for q in active]
        best, bang = -1e9, None
        for a0 in starts:
            try:
                res = minimize(lambda a: -psi(a), a0, method='SLSQP', constraints=cons,
                               bounds=[(1e-3, np.pi-1e-3)]*T, options=dict(maxiter=600, ftol=1e-10))
            except Exception:
                continue
            a = res.x
            if abs(2*np.sum(np.cos(a)) - m1) < 1e-6 and all(x >= xm*(1-1e-6) for x, xm in zip(parts(a)[1], xmin)) \
               and all(g(a, q) > -1e-6 for q in active):
                v = psi(a)
                if v > best: best, bang = v, np.sort(a)
        return best, bang

    starts = []
    for _ in range(TRIALS):
        a0 = np.sort(rng.uniform(0.05, np.pi-0.05, T)**rng.uniform(0.8, 1.6))
        starts.append(np.clip(a0, 0.02, np.pi-0.02))

    active, first, worst0, rounds = [], None, [], 0
    best, bang = optimise(active, starts)
    first = best
    for rounds in range(1, 9):
        if bang is None: break
        viol = sorted(((g(bang, q), q) for q in bank if g(bang, q) < -1e-6), key=lambda x: x[0])
        if rounds == 1: worst0 = viol[:3]
        if not viol:
            return dict(cell=spec, unconstrained=first, final=best, bank_ok=True, active=len(active),
                        rounds=rounds-1, worst0=worst0, bank=len(bank))
        active += [q for _, q in viol[:12]]
        best, bang = optimise(active, starts + [bang])
    ok = bang is not None and all(g(bang, q) > -1e-6 for q in bank)
    return dict(cell=spec, unconstrained=first, final=best if bang is not None else None, bank_ok=ok,
                active=len(active), rounds=rounds, worst0=worst0, bank=len(bank))


if __name__ == '__main__':
    cells = sys.argv[4:] or CELLS
    with cf.ProcessPoolExecutor(8) as ex:
        for r in ex.map(run_cell, cells):
            w = '; '.join('%s: %.2f' % (str(q), v) for v, q in r['worst0'])
            fin = 'infeasible' if r['final'] is None else '%.3f' % r['final']
            print('%-8s unconstrained %8.3f | with Q\' constraints %-10s | whole bank satisfied: %s | active %d, rounds %d, bank %d | worst at start: %s'
                  % (r['cell'], r['unconstrained'], fin, r['bank_ok'], r['active'], r['rounds'], r['bank'], w), flush=True)
