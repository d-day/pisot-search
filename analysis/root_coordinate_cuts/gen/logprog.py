"""Float solver for concave 'sum of logs' programs (exploration only; nothing here is trusted).

A function is   f(x) = const + lin.x + sum_a coef_a * log|a_a . x - k_a|      (coef >= 0)
where each atom row a_a is e_i - e_j (difference of two variables) or e_i (variable minus constant).
f is concave on every cell on which no atom changes sign.
Problem:  maximise f_0(x)  subject to  f_i(x) >= 0 (i = 1..p),  A x = b.
Method: primal log-barrier Newton with equality constraints, started from a strictly feasible point."""
import numpy as np


class Fn:
    def __init__(self, const=0.0, name=''):
        self.const = float(const); self.name = name
        self.rows = []          # (i, j or None, k, coef)
        self.lin = {}
        self.M = None

    def vv(self, i, j, c=1.0):
        self.rows.append((i, j, 0.0, c))

    def vc(self, i, k, c=1.0):
        self.rows.append((i, None, float(k), c))

    def copy(self, const=None, name=None):
        g = Fn(self.const if const is None else const, self.name if name is None else name)
        g.rows = list(self.rows); g.lin = dict(self.lin)
        return g

    def freeze(self, n):
        if self.M is None or self.M.shape[1] != n:
            M = np.zeros((len(self.rows), n)); K = np.zeros(len(self.rows)); C = np.zeros(len(self.rows))
            for a, (i, j, k, c) in enumerate(self.rows):
                M[a, i] = 1.0
                if j is not None: M[a, j] = -1.0
                K[a] = k; C[a] = c
            self.M, self.K, self.C = M, K, C
            self.l = np.zeros(n)
            for i, c in self.lin.items(): self.l[i] = c
        return self

    def d(self, x):
        return self.M @ x - self.K

    def val(self, x):
        return self.const + float(self.l @ x) + float(self.C @ np.log(np.abs(self.d(x))))

    def vgh(self, x):
        """value, gradient, Hessian, and the atom differences"""
        d = self.d(x)
        v = self.const + float(self.l @ x) + float(self.C @ np.log(np.abs(d)))
        w = self.C/d
        g = self.M.T @ w + self.l
        H = -(self.M.T * (w/d)) @ self.M
        return v, g, H, d


def solve(f0, cons, A, b, x0, mu0=1.0, mu_min=1e-8, shrink=0.1, newton_tol=1e-10, max_newton=50):
    """returns dict(x, val, cons, lam, nu, resid).  x0 must be strictly feasible (f_i(x0) > 0, A x0 = b)."""
    x = np.array(x0, float); n = len(x)
    fs = [f0.freeze(n)] + [c.freeze(n) for c in cons]
    A = np.atleast_2d(np.array(A, float)) if len(A) else np.zeros((0, n))
    b = np.array(b, float)
    p = A.shape[0]
    sg = [np.sign(f.d(x)) for f in fs]
    cv = np.array([c.val(x) for c in cons])
    assert np.all(cv > 0), ('x0 not strictly feasible', cv)

    def merit(xx, mu):
        tot = 0.0
        for idx, (f, s) in enumerate(zip(fs, sg)):
            d = f.d(xx)
            if np.any(d*s <= 0):
                return None
            v = f.const + float(f.l @ xx) + float(f.C @ np.log(np.abs(d)))
            if idx == 0:
                tot += v
            else:
                if v <= 0:
                    return None
                tot += mu*np.log(v)
        return tot

    mu = mu0
    Z = np.zeros((p, p))
    while True:
        for it in range(max_newton):
            v0, g, H, _ = f0.vgh(x)
            m0 = v0
            for c in cons:
                v, gc, Hc, _ = c.vgh(x)
                m0 += mu*np.log(v)
                g = g + (mu/v)*gc
                H = H + (mu/v)*Hc - (mu/v**2)*np.outer(gc, gc)
            H = H - 1e-11*np.eye(n)
            KKT = np.block([[H, A.T], [A, Z]])
            rhs = np.concatenate([-g, b - A @ x])
            try:
                sol = np.linalg.solve(KKT, rhs)
            except np.linalg.LinAlgError:
                sol = np.linalg.lstsq(KKT, rhs, rcond=None)[0]
            dx = sol[:n]
            dec = float(g @ dx)
            if dec < newton_tol:
                break
            step = 1.0
            ok = False
            while step > 1e-13:
                r = merit(x + step*dx, mu)
                if r is not None and r >= m0 + 1e-4*step*dec:
                    ok = True; break
                step *= 0.5
            if not ok:
                break
            x = x + step*dx
        if mu <= mu_min:
            break
        mu = max(mu*shrink, mu_min)
    cv = np.array([c.val(x) for c in cons])
    lam = mu/cv if len(cv) else np.zeros(0)
    g = f0.vgh(x)[1]
    for c, l in zip(cons, lam):
        g = g + l*c.vgh(x)[1]
    nu = np.linalg.lstsq(A.T, -g, rcond=None)[0] if p else np.zeros(0)
    resid = g + (A.T @ nu if p else 0)
    return dict(x=x, val=f0.val(x), cons=cv, lam=lam, nu=nu, resid=float(np.max(np.abs(resid))) if n else 0.0, mu=mu)
