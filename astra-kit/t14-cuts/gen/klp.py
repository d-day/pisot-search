"""LP-optimised majorant kernels (float exploration).
K(th) = p - sum_{k=1..K} w_k cos(k th),  w_k >= 0,  K(th) >= log|2 sin(th/2)|.
For fixed (tau, lam) the bound is, for each candidate worst measure, linear in (p, w); the best
kernel is found by cutting planes (worst measure <-> LP) inside a trust region."""
import math, sys
import numpy as np
from scipy.optimize import linprog
import pb, pbd

_GRID = {}
def lp_grid(K, G):
    if (K, G) not in _GRID:
        th = np.pi*np.arange(1, G+1)/G
        C = np.cos(np.outer(th, np.arange(1, K+1)))
        ell = np.log(2*np.sin(th/2))
        _GRID[(K, G)] = (th, C, ell)
    return _GRID[(K, G)]


def coeffs(cell, variant, name, tau, lam, mom, A1, G=600):
    """value for the current kernel `name`, and the linear form (cp, c_1..c_K) of the bound in (p, w)
    at the current worst measure."""
    p, v, w = pb.kern(name)
    K = len(w)-1; N = cell.N; n = len(mom)
    val, xs, mk, ang = pbd.bound_dual(cell, variant, name, tau, lam, mom, A1, G=G, want=True)
    q = (pbd._parts(cell, variant, name) + np.asarray(lam, float))/2
    s = cell.C(K) @ q
    T = N + q.sum(); S = float(np.sum(q*q/np.array(pb.SIZE)))
    d = 1.0 if variant == 'disc' else 0.0
    m = mk.copy(); m[1:n+1] = mom
    c = np.zeros(K+1)
    c[1:] = (N+S) - (m[1:]+s[1:])**2
    if d:
        for k in range(1, K+1):
            c[k] += m[2*k] if 2*k <= K else N
    cp = T*T - (N+S) - d*N
    # in (p, w) coordinates with v = p - sum w:   p T^2 - v (N+S) - sum w (m+s)^2 - d N p + d sum w m_2k
    lin = cp*p + float(c[1:] @ w[1:])
    return val, cp, c, val - lin


def optimise_kernel(cell, variant, tau, lam, mom, A1, K, name='lp', iters=80, G_lp=3000, wmin=1e-6, verbose=False, init=None):
    th, C, ell = lp_grid(K, G_lp)
    if init is None:
        p0, v0, w0 = pb.kernel(K+2)
        init = (p0, np.array(w0, float))
    p, w = init[0], np.array(init[1], float)
    pb.CUSTOM[name] = (p, p - w[1:].sum(), w)
    cuts = []
    val, cp, c, C0 = coeffs(cell, variant, name, tau, lam, mom, A1)
    best = (val, p, w.copy())
    rho = 0.5
    A_maj = np.hstack([-np.ones((len(th), 1)), C, np.zeros((len(th), 1))])     # -(p - C w) <= -ell
    for it in range(iters):
        cuts.append(np.concatenate([[cp], c[1:], [-1.0]]))                      # cp p + c.w - z <= 0
        A = np.vstack([A_maj, np.array(cuts)])
        b = np.concatenate([-ell, np.zeros(len(cuts))])
        pc, wc = best[1], best[2]
        bnds = [(None, None)] + [(max(wmin, wc[k]-rho/k), wc[k]+rho/k) for k in range(1, K+1)] + [(None, None)]
        res = linprog(np.concatenate([np.zeros(K+1), [1.0]]), A_ub=A, b_ub=b, bounds=bnds, method='highs')
        if res.status != 0:
            break
        pn = res.x[0]; wn = np.concatenate([[0.0], res.x[1:K+1]]); zlb = res.x[-1] + C0
        pb.CUSTOM[name] = (pn, pn - wn[1:].sum(), wn)
        val, cp, c, C0n = coeffs(cell, variant, name, tau, lam, mom, A1)
        if verbose: print('  it %d: model %.4f  actual %.4f  best %.4f  rho %.3f' % (it, zlb, val, best[0], rho), flush=True)
        if val < best[0] - 1e-6:
            if best[0] - val < 1e-4 and best[0] - zlb < 1e-3:
                best = (val, pn, wn.copy()); break
            best = (val, pn, wn.copy())
        else:
            rho *= 0.5
            if rho < 1e-4 or best[0] - zlb < 1e-3: break
    pb.CUSTOM[name] = (best[1], best[1] - best[2][1:].sum(), best[2])
    return best


if __name__ == '__main__':
    pass
