"""Witness search (float, numpy/scipy) -> rational certificates checked by certify.py.

Nothing here is trusted: every certificate written is first passed through certify.check
(exact interval arithmetic), and certify.py re-checks the file independently.
"""
import sys, json, math, time
PYLIB = sys.argv[1]
sys.path.insert(0, PYLIB)
import numpy as np
from fractions import Fraction as Fr
from scipy.optimize import minimize, linprog
from scipy.linalg import toeplitz
import pb, pbd, certify

PDEN = 1 << 30
QDEN = 64


def dual_poly(cell, variant, M, tau, lam, mom, A1, G=600):
    """float coefficients R_0..R_K of a non-negative cosine polynomial close to the optimal dual."""
    p, v, w = pb.kern(M)
    K = len(w)-1; N = cell.N; n = len(mom)
    val, xs, mk, ang = pbd.bound_dual(cell, variant, M, tau, lam, mom, A1, G=G, want=True)
    q = (pbd._parts(cell, variant, M) + np.asarray(lam, float))/2
    s = cell.C(K) @ q
    lin = np.zeros(K+1)
    if variant == 'disc':
        ks = np.arange(1, K//2+1); lin[2*ks] += w[ks]
    R = np.zeros(K+1)
    R[n+1:] = w[n+1:K+1]*(mk[n+1:K+1] + s[n+1:K+1]) - lin[n+1:]/2
    # R_0..R_n by a small LP: minimise N R_0 + 2 sum R_k mom_k  s.t. T >= 0 on a grid
    th = np.linspace(0, np.pi, 6001)
    tail = 2*sum(R[k]*np.cos(k*th) for k in range(n+1, K+1))
    A = -np.array([np.ones_like(th)] + [2*np.cos(k*th) for k in range(1, n+1)]).T
    c = np.array([N] + [2*m for m in mom], float)
    res = linprog(c, A_ub=A, b_ub=tail, bounds=[(None, None)]*(n+1), method='highs')
    if res.status != 0:
        return None, val
    R[:n+1] = res.x
    return R, val


def factor_roots(R):
    """P with autocorrelation ~ R (R must be a strictly positive cosine polynomial)."""
    K = len(R)-1
    while K > 0 and abs(R[K]) < 1e-13*abs(R[0]):
        K -= 1
    R = R[:K+1]
    coef = np.concatenate([R[::-1], R[1:]])
    rts = np.roots(coef)
    inside = rts[np.abs(rts) < 1]
    if len(inside) != K:
        return None
    P = np.real(np.poly(inside))
    th = np.linspace(0, np.pi, 2001)
    T = R[0] + 2*sum(R[k]*np.cos(k*th) for k in range(1, K+1))
    Pv = np.abs(np.polyval(P, np.exp(1j*th)))**2
    scale = math.sqrt(max(np.mean(T)/np.mean(Pv), 0))
    return P*scale


def factor_cepstral(R, nfft=1 << 15):
    K = len(R)-1
    th = 2*np.pi*np.arange(nfft)/nfft
    T = R[0] + 2*sum(R[k]*np.cos(k*th) for k in range(1, K+1))
    if T.min() <= 0:
        return None
    c = np.fft.ifft(np.log(T)).real
    ch = np.zeros(nfft)
    ch[0] = c[0]/2; ch[1:nfft//2] = c[1:nfft//2]; ch[nfft//2] = c[nfft//2]/2
    Pf = np.exp(np.fft.fft(ch))
    pcoef = np.fft.ifft(Pf).real
    return pcoef[:K+1]


class PObjective:
    """pb.bound as a function of P only (everything else fixed), with gradient."""

    def __init__(self, cell, variant, M, tau, lam, mom, A1):
        p, v, w = pb.kern(M)
        self.K = K = len(w)-1; self.N = cell.N; self.n = n = len(mom)
        self.w = w
        q = (pbd._parts(cell, variant, M) + np.asarray(lam, float))/2
        self.s = cell.C(K) @ q
        self.lin0 = np.zeros(K+1)
        if variant == 'disc':
            ks = np.arange(1, K//2+1); self.lin0[2*ks] += w[ks]
        self.mom = np.asarray(mom, float)
        base = pb.bound(cell, variant, M, tau, lam, [], mom, A1)
        l0 = self.lin0
        self.c0 = base - float(np.sum(l0[n+1:]**2/(4*w[n+1:K+1]) - l0[n+1:]*self.s[n+1:K+1]))

    def __call__(self, P):
        K, n, w, s = self.K, self.n, self.w, self.s
        Pp = np.zeros(K+1); Pp[:len(P)] = P
        R = np.correlate(Pp, Pp, 'full')[K:]
        lin = self.lin0 + 2*R
        val = self.c0 + self.N*R[0] + float(np.sum(2*R[1:n+1]*self.mom)) \
            + float(np.sum(lin[n+1:]**2/(4*w[n+1:K+1]) - lin[n+1:]*s[n+1:K+1]))
        g = np.zeros(K+1)
        g[0] = 2*self.N
        g[1:n+1] = 2*self.mom
        g[n+1:] = lin[n+1:]/w[n+1:K+1] - 2*s[n+1:K+1]
        grad = toeplitz(g) @ Pp
        return val, grad[:len(P)]


def best_P(cell, variant, M, tau, lam, mom, A1, polish=300):
    R, primal = dual_poly(cell, variant, M, tau, lam, mom, A1)
    obj = PObjective(cell, variant, M, tau, lam, mom, A1)
    K = obj.K
    cands = []
    if R is not None:
        th = np.linspace(0, np.pi, 20001)
        T = R[0] + 2*sum(R[k]*np.cos(k*th) for k in range(1, K+1))
        neg = max(0.0, -T.min())
        for eps in (1e-7, 1e-5, 1e-3):
            R2 = R.copy(); R2[0] += neg + eps*max(abs(R[0]), 1.0)
            for f in (factor_roots, factor_cepstral):
                try:
                    P = f(R2)
                except Exception:
                    P = None
                if P is not None and np.all(np.isfinite(P)):
                    Pp = np.zeros(K+1); Pp[:len(P)] = P
                    cands.append((obj(Pp)[0], Pp))
    if not cands:
        Pp = np.array([0.3*(-1)**i*(1-i/(K+1)) for i in range(K+1)])
        cands.append((obj(Pp)[0], Pp))
    cands.sort(key=lambda t: t[0])
    val, P = cands[0]
    if polish:
        res = minimize(obj, P, jac=True, method='L-BFGS-B', options=dict(maxiter=polish, maxfun=4*polish))
        if res.fun < val:
            val, P = float(res.fun), res.x
    return val, P, primal


def rationalise(cell, variant, tau, lam, P):
    tauq = Fr(max(1, round(tau*QDEN)), QDEN)
    lamq = []
    for j, l in enumerate(lam):
        lq = Fr(max(0, round(l*QDEN)), QDEN)
        if variant != 'old' and j in cell.J:
            lq = max(lq, Fr(2))
        lamq.append(lq)
    Pq = [int(round(c*PDEN)) for c in P]
    while len(Pq) > 1 and Pq[-1] == 0:
        Pq.pop()
    return tauq, lamq, Pq


def make_witness(cell, variant, M, prefix, a, x0=None):
    """optimise a witness for the node prefix+[a]; returns (float primal value, x, cert-dict without range)."""
    A = list(prefix) + [a]
    mom = cell.moments(A)
    val, x = pbd.optimise_fast(cell, variant, M, mom, A[0], x0=x0)
    tau = math.exp(x[0]); lam = np.asarray(x[1:6], float)
    tauq, lamq, _ = rationalise(cell, variant, tau, lam, [0.0])
    tauf = float(tauq); lamf = [float(z) for z in lamq]
    pval, P, primal = best_P(cell, variant, M, tauf, lamf, mom, A[0])
    _, _, Pq = rationalise(cell, variant, tauf, lamf, P)
    cert = dict(t=cell.t, case=cell.case, L=cell.L, mask=cell.mask, variant=variant, M=M,
                tau=str(tauq), lam=[str(z) for z in lamq], Pden=PDEN, P=[Pq], prefix=list(prefix))
    return val, x, pval, cert


def exact_witness(cert):
    ce = certify.Cell(cert['t'], cert['case'], cert['L'], cert['mask'])
    return certify.witness_from(cert, ce)


if __name__ == '__main__':
    # smoke test:  mkcert.py pylib case L mask variant M A1
    case, L, mask, variant, M, a = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), sys.argv[5], int(sys.argv[6]), int(sys.argv[7])
    cell = pb.Cell(case, L, mask)
    t0 = time.time()
    val, x, pval, cert = make_witness(cell, variant, M, [], a)
    print('primal (grid) %.4f   float with P %.4f   %.1fs' % (val, pval, time.time()-t0))
    W = exact_witness(cert)
    t0 = time.time()
    ups = {A: float(W.upper([A])) for A in range(cell.lo, cell.hi+1)}
    print('exact at pivot %.6f ; exact check of %d values %.1fs' % (ups[a], len(ups), time.time()-t0))
    neg = [A for A in ups if ups[A] < 0]
    print('negative on', len(neg), 'of', len(ups), 'values; first non-negative values:', [A for A in ups if ups[A] >= 0][:20])
