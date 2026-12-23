"""Exploration tool: the same bound as pb.bound, but with the square-polynomial step solved
exactly (primal side: a non-negative least-squares problem over measures on a grid).
NOT a certificate (grid-restricted measures make it slightly optimistic); pb.bound with an
explicit polynomial P is the certifiable form."""
import math
import numpy as np
from scipy.optimize import nnls, minimize
import pb

_G = {}
def grid(G, K):
    if (G, K) not in _G:
        ang = np.concatenate([[0.0], (np.arange(G)+0.5)*np.pi/G, [np.pi]])
        mult = np.concatenate([[1.0], 2*np.ones(G), [1.0]])
        Cm = np.array([mult*np.cos(k*ang) for k in range(K+1)])
        _G[(G, K)] = (ang, Cm)
    return _G[(G, K)]

def bound_dual(cell, variant, M, tau, lam, mom, A1, G=600, want=False):
    p, v, w = pb.kern(M)
    K = len(w)-1; N = cell.N
    lam = np.asarray(lam, float)
    # everything except the moment terms: reuse pb.bound with P = [] and no free-moment sum
    disc = variant == 'disc'
    n = len(mom)
    base = pb.bound(cell, variant, M, tau, lam, [], mom, A1)
    # pb.bound(P=[]) already contains: fixed-moment terms, and for disc the free terms l^2/(4w) - l s.
    eps = np.array(cell.r, float)
    if variant != 'old':
        eps[0] = 2*cell.dl-1; eps[4] = 2*cell.e-1
        if disc: eps[0] += 1; eps[4] += 1
    q = (np.maximum(eps, 0)+lam)/2
    s = cell.C(K) @ q
    lin = np.zeros(K+1)
    if disc:
        ks = np.arange(1, K//2+1); lin[2*ks] += w[ks]
    sp = s - np.where(w > 0, lin/(2*np.where(w > 0, w, 1)), 0)      # shifted targets
    ang, Cm = grid(G, K)
    big = 3e3
    rows = [np.sqrt(w[k])*Cm[k] for k in range(n+1, K+1)]
    rhs = [-np.sqrt(w[k])*sp[k] for k in range(n+1, K+1)]
    rows.append(big*Cm[0]); rhs.append(big*N)
    for k in range(1, n+1):
        rows.append(big*Cm[k]); rhs.append(big*mom[k-1])
    xs, _ = nnls(np.array(rows), np.array(rhs), maxiter=50000)
    mk = Cm @ xs
    inner = float(np.sum(w[n+1:K+1]*(mk[n+1:K+1]+sp[n+1:K+1])**2))
    val = base - inner
    if want:
        return val, xs, mk, ang
    return val

def optimise_dual(cell, variant, M, mom, A1, x0=None, G=600, maxfev=600):
    lbd = np.array([2.0 if (variant != 'old' and j in cell.J) else 0.0 for j in range(5)])
    def f(x):
        tau = math.exp(min(max(x[0], -5), 12))
        lam = np.maximum(np.abs(x[1:6]), lbd)
        return bound_dual(cell, variant, M, tau, lam, mom, A1, G=G)
    if x0 is None:
        x0 = np.array([math.log(8*cell.L), 12., 8., 2., .5, .5])
    res = minimize(f, x0, method='Nelder-Mead', options=dict(maxfev=maxfev, xatol=1e-3, fatol=1e-4, adaptive=True))
    x = res.x.copy(); x[1:6] = np.maximum(np.abs(x[1:6]), lbd)
    return res.fun, x


def _parts(cell, variant, M):
    disc = variant == 'disc'
    eps = np.array(cell.r, float)
    if variant != 'old':
        eps[0] = 2*cell.dl-1; eps[4] = 2*cell.e-1
        if disc: eps[0] += 1; eps[4] += 1
    return np.maximum(eps, 0)


def value_grad(cell, variant, M, x, mom, A1, G=400):
    """bound and its gradient in x = (log tau, lam_0..lam_4); envelope theorem for the inner problem,
    finite differences for the integer sup."""
    p, v, w = pb.kern(M)
    K = len(w)-1; N = cell.N; n = len(mom)
    tau = math.exp(x[0]); lam = np.asarray(x[1:6], float)
    val, xs, mk, ang = bound_dual(cell, variant, M, tau, lam, mom, A1, G=G, want=True)
    base = _parts(cell, variant, M)
    q = (base+lam)/2
    s = cell.C(K) @ q
    T = N+q.sum()
    mstar = mk.copy()
    for k in range(1, n+1): mstar[k] = mom[k-1]
    gq = 2*p*T - 2*v*q/np.array(pb.SIZE) - 2*(cell.I @ q) \
         - 2*(cell.C(K)[1:K+1].T @ (w[1:K+1]*(mstar[1:K+1]+s[1:K+1])))
    g = np.zeros(6)
    g[1:6] = gq/2 + math.log(cell.L)
    g[0] = -N + tau*cell.F(A1)
    # integer sup: finite differences
    h = 1e-6
    x0s = pb.xsup(cell, variant, tau, lam)
    g[0] += (pb.xsup(cell, variant, tau*math.exp(h), lam) - x0s)/h
    for j in range(5):
        l2 = lam.copy(); l2[j] += h
        g[1+j] += (pb.xsup(cell, variant, tau, l2) - x0s)/h
    return val, g


def optimise_fast(cell, variant, M, mom, A1, x0=None, G=400, maxiter=80):
    lbd = [2.0 if (variant != 'old' and j in cell.J) else 0.0 for j in range(5)]
    if x0 is None:
        x0 = np.array([math.log(8*cell.L), 12., 8., 2., .5, .5])
    x0 = np.array(x0, float); x0[1:6] = np.maximum(x0[1:6], lbd)
    bnds = [(-3, 12)] + [(lb, 400.0) for lb in lbd]
    res = minimize(lambda x: value_grad(cell, variant, M, x, mom, A1, G=G), x0, jac=True,
                   method='L-BFGS-B', bounds=bnds, options=dict(maxiter=maxiter, ftol=1e-9, gtol=1e-5))
    return res.fun, res.x
