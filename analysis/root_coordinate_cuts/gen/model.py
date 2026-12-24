"""Builds the concave program in root coordinates (y = roots of Q, v = roots of W~) for one cell
and one ordering pattern.  Float, exploration only.

case (e, delta), L, t, mask J (stripped sites), A1.
cuts:   sorted list of interior sites (subset of {1,2,3}, must contain J) that split the y-roots
counts: number of free y-roots in each interval (len(cuts)+1 numbers, sum = t - |J|)
wpos:   dict site -> number of v-roots below it, for the non-root sites that carry a W-term
xmin:   dict site -> lower bound for X_j = |U(j)|   (site must be 0, 4 or a cut)
wmin:   dict site -> lower bound for |W~(j)|        (site must be a root of Q~ or in wpos)
"""
import math
import numpy as np
from scipy.optimize import linprog
from logprog import Fn, solve

MU_FINAL = 1e-6      # barrier parameter of the returned point; duality gap = (number of constraints) * MU_FINAL


class Model:
    def __init__(self, case, L, t, mask, A1, cuts, counts, wpos=None, xmin=None, wmin=None, k=2):
        self.case, self.L, self.t, self.mask, self.A1 = case, L, t, mask, A1
        e = self.e = int(case[0] == 'A'); dl = self.dl = int(case[1])
        J = self.J = [j for j in (1, 2, 3) if (mask >> (j-1)) & 1]
        wpos = dict(wpos or {}); xmin = dict(xmin or {}); wmin = dict(wmin or {})
        assert all(j in cuts for j in J) and len(counts) == len(cuts)+1 and sum(counts) == t-len(J)
        self.cuts, self.counts = list(cuts), list(counts)
        tf = self.tf = t - len(J)
        m = self.m = t + e + dl
        n = self.n = tf + m
        self.iy = list(range(tf)); self.iv = list(range(tf, tf+m))
        # sorted entries of Q~: ('v', index) for a free root, ('c', value) for a fixed one
        ent = []; ybox = []
        if dl: ent.append(('c', 0.0))
        edges = [0.0] + [float(c) for c in cuts] + [4.0]
        idx = 0
        for a, cnt in enumerate(counts):
            for _ in range(cnt):
                ent.append(('v', idx)); ybox.append((edges[a], edges[a+1])); idx += 1
            if a < len(cuts) and cuts[a] in J:
                ent.append(('c', float(cuts[a])))
        if e: ent.append(('c', 4.0))
        assert len(ent) == m
        self.ent, self.ybox = ent, ybox
        # chain (lower, upper) pairs; items are ('v', i) or ('c', value)
        ch = []
        for i, (lo, hi) in enumerate(ybox):
            ch.append((('c', lo), ('v', i))); ch.append((('v', i), ('c', hi)))
        for a in range(m):
            ch.append((ent[a], ('v', tf+a)))
            if a+1 < m: ch.append((('v', tf+a), ent[a+1]))
        for j, nv in wpos.items():
            assert 0 <= nv <= m
            if nv >= 1: ch.append((('v', tf+nv-1), ('c', float(j))))
            if nv < m: ch.append((('c', float(j)), ('v', tf+nv)))
        self.chain = ch
        self.wpos = wpos
        # objective 2 log n
        B0 = int(e == 0 and dl == 0)
        f0 = Fn(2*(m*math.log(L) + B0*math.log(2)), 'res')
        for i in self.iy:
            for kk in self.iv: f0.vv(i, kk, 2.0)
        for j in J:
            for kk in self.iv: f0.vc(kk, j, 2.0)
        self.f0 = f0
        cons = []
        for j, xm in sorted(xmin.items()):
            assert j in (0, 4) or j in cuts
            f = Fn(math.log(L) - math.log(xm), 'X%d' % j)
            for i in self.iy: f.vc(i, j, 1.0)
            cons.append(f)
        for j, wm in sorted(wmin.items()):
            assert j in wpos or j in J or (j == 0 and dl) or (j == 4 and e) or j == 0, j
            f = Fn(math.log(2) - math.log(wm), 'W%d' % j)
            for kk in self.iv: f.vc(kk, j, 1.0)
            cons.append(f)
        self.cons = cons
        A = np.zeros((2, n)); A[0, :tf] = 1; A[1, tf:] = 1
        self.c1 = (2.0*t*L - A1)/L - sum(J)
        self.cv = 2*t - k + 3*e + dl - L/2.0
        self.A, self.b = A, np.array([self.c1, self.cv])
        self.F = 2.0*(A1 - L*(k+e-dl))/(L*L) - 1.0

    def start(self):
        """a point of the cell with the right sums, maximising the smallest gap (LP); None if the cell is empty."""
        n = self.n
        c = np.zeros(n+1); c[-1] = -1.0
        Aub = []; bub = []
        for lo, hi in self.chain:
            row = np.zeros(n+1); rhs = 0.0
            if lo[0] == 'v': row[lo[1]] += 1
            else: rhs -= lo[1]
            if hi[0] == 'v': row[hi[1]] -= 1
            else: rhs += hi[1]
            row[-1] = 1.0
            Aub.append(row); bub.append(rhs)
        Aeq = np.hstack([self.A, np.zeros((2, 1))])
        res = linprog(c, A_ub=np.array(Aub), b_ub=np.array(bub), A_eq=Aeq, b_eq=self.b,
                      bounds=[(None, None)]*n + [(None, 1.0)], method='highs')
        if res.status != 0 or res.x[-1] <= 1e-9:
            return None
        return res.x[:n]

    def solve(self, verbose=False):
        """returns (status, value, info): status 'empty' (cell empty), 'infeasible' (constraints cannot all hold;
        value = max-min slack < 0), or 'ok' (value = max of 2 log n subject to the constraints)."""
        x0 = self.start()
        if x0 is None:
            return 'empty', -math.inf, None
        n = self.n
        if self.cons:
            # phase 1: maximise s with f_i - s >= 0, keeping the interlacing barrier through f0 + big - s >= 0
            xs = np.concatenate([x0, [0.0]])
            ph = []
            for c in self.cons:
                g = c.copy(); g.lin = {n: -1.0}; g.M = None
                ph.append(g)
            g = self.f0.copy(const=self.f0.const + 2000.0, name='res+big'); g.M = None
            ph.append(g)
            obj = Fn(0.0, 's'); obj.lin = {n: 1.0}
            for g in ph: g.freeze(n+1)
            xs[-1] = min(c.val(xs) for c in ph[:-1]) - 1.0
            A1 = np.hstack([self.A, np.zeros((2, 1))])
            r1 = solve(obj, ph, A1, self.b, xs, mu0=1.0, mu_min=1e-6)
            s = r1['x'][-1]
            if s <= 1e-6:
                return 'infeasible', float(s), r1
            x0 = r1['x'][:n]
        r = None
        for mu0 in (1.0, 20.0, 400.0):
            r = solve(self.f0, self.cons, self.A, self.b, x0, mu0=mu0, mu_min=MU_FINAL, newton_tol=1e-13, max_newton=80)
            if r['resid'] < 1e-6:
                break
        return 'ok', r['val'], r

    # ---- helpers on a solution
    def roots(self, x):
        y = sorted(list(x[:self.tf]) + [float(j) for j in self.J])
        v = sorted(x[self.tf:])
        return np.array(y), np.array(v)

    def site_values(self, x):
        """X_j = |U(j)|, |Q(j)|, |W~(j)|, T(j) = W~/Q~ for j = 0..4 at the point x."""
        L = self.L
        yf = x[:self.tf]; v = x[self.tf:]
        out = {}
        for j in range(5):
            X = L*float(np.prod(np.abs(j - yf)))
            Wv = 2*float(np.prod(j - v))
            out[j] = dict(X=X, W=Wv)
        return out
