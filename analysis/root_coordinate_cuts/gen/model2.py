"""Root-coordinate concave program with general site groups (float, exploration only).

Variables: the free roots y_i of Q (those not stripped) and the m = t+e+delta roots v_k of W~.
A group is a set of conjugate points in [0,4] (the y-values of the primitive m-th roots of unity):
  's0'..'s4' are the rational sites 0..4, 'c5' = roots of y^2-3y+1, etc.
For a group g:  XQ_g = |Res(U, q_g)| = L^deg prod_{free i, p in g} |y_i - p|   (U = Q / stripped factors)
                XW_g = |Res(W~, q_g)| = 2^deg prod_{k, p in g} |v_k - p|
"""
import math
import numpy as np
from scipy.optimize import linprog
from logprog import Fn, solve

MU_FINAL = 1e-6


def cyc_points(m):
    return sorted({2 + 2*math.cos(2*math.pi*k/m) for k in range(1, m//2 + 1) if math.gcd(k, m) == 1})


GROUPS = {'s0': [0.0], 's1': [1.0], 's2': [2.0], 's3': [3.0], 's4': [4.0]}
for _m in (5, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 18, 20, 24, 30):
    GROUPS['c%d' % _m] = cyc_points(_m)


class Model2:
    def __init__(self, case, L, t, strip, A1, cuts, counts, wpos=None, xmin=None, wmin=None, k=2):
        self.case, self.L, self.t, self.A1 = case, L, t, A1
        e = self.e = int(case[0] == 'A'); dl = self.dl = int(case[1])
        self.strip = list(strip)
        spts = sorted(p for g in strip for p in GROUPS[g])
        wpos = dict(wpos or {}); xmin = dict(xmin or {}); wmin = dict(wmin or {})
        cuts = sorted(cuts)
        assert all(any(abs(p-c) < 1e-12 for c in cuts) for p in spts), 'stripped points must be cuts'
        assert len(counts) == len(cuts)+1 and sum(counts) == t-len(spts)
        self.cuts, self.counts = cuts, list(counts)
        tf = self.tf = t - len(spts)
        m = self.m = t + e + dl
        n = self.n = tf + m
        self.iy = list(range(tf)); self.iv = list(range(tf, tf+m))
        ent = []; ybox = []
        if dl: ent.append(('c', 0.0))
        edges = [0.0] + cuts + [4.0]
        idx = 0
        for a, cnt in enumerate(counts):
            for _ in range(cnt):
                ent.append(('v', idx)); ybox.append((edges[a], edges[a+1])); idx += 1
            if a < len(cuts) and any(abs(cuts[a]-p) < 1e-12 for p in spts):
                ent.append(('c', cuts[a]))
        if e: ent.append(('c', 4.0))
        assert len(ent) == m
        self.ent, self.ybox, self.spts = ent, ybox, spts
        ch = []
        for i, (lo, hi) in enumerate(ybox):
            ch.append((('c', lo), ('v', i))); ch.append((('v', i), ('c', hi)))
        for a in range(m):
            ch.append((ent[a], ('v', tf+a)))
            if a+1 < m: ch.append((('v', tf+a), ent[a+1]))
        for p, nv in wpos.items():
            assert 0 <= nv <= m
            if nv >= 1: ch.append((('v', tf+nv-1), ('c', float(p))))
            if nv < m: ch.append((('c', float(p)), ('v', tf+nv)))
        self.chain = ch; self.wpos = wpos
        B0 = int(e == 0 and dl == 0)
        f0 = Fn(2*(m*math.log(L) + B0*math.log(2)), 'res')
        for i in self.iy:
            for kk in self.iv: f0.vv(i, kk, 2.0)
        for p in spts:
            for kk in self.iv: f0.vc(kk, p, 2.0)
        self.f0 = f0
        cons = []
        for g, xm in sorted(xmin.items()):
            pts = GROUPS[g]
            f = Fn(len(pts)*math.log(L) - math.log(xm), 'Q:'+g)
            for p in pts:
                assert p in (0.0, 4.0) or any(abs(p-c) < 1e-12 for c in cuts), (g, p)
                for i in self.iy: f.vc(i, p, 1.0)
            cons.append(f)
        for g, wm in sorted(wmin.items()):
            pts = GROUPS[g]
            f = Fn(len(pts)*math.log(2) - math.log(wm), 'W:'+g)
            for p in pts:
                isroot = any(abs(p-q) < 1e-12 for q in spts) or (p == 0.0 and dl) or (p == 4.0 and e)
                assert isroot or p == 0.0 or any(abs(p-q) < 1e-12 for q in wpos), (g, p)
                for kk in self.iv: f.vc(kk, p, 1.0)
            cons.append(f)
        self.cons = cons
        A = np.zeros((2, n)); A[0, :tf] = 1; A[1, tf:] = 1
        self.c1 = (2.0*t*L - A1)/L - sum(spts)
        self.cv = 2*t - k + 3*e + dl - L/2.0
        self.A, self.b = A, np.array([self.c1, self.cv])
        self.F = 2.0*(A1 - L*(k+e-dl))/(L*L) - 1.0

    def nq_below(self, p):
        """number of roots of Q~ below the point p (p must be a cut, or 0, or 4)"""
        edges = [0.0] + self.cuts + [4.0]
        a = min(range(len(edges)), key=lambda i: abs(edges[i]-p))
        assert abs(edges[a]-p) < 1e-12
        return self.dl + sum(self.counts[:a]) + sum(1 for q in self.spts if q < p - 1e-12)

    def start(self):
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

    def solve(self, x0=None):
        if x0 is None:
            x0 = self.start()
        if x0 is None:
            return 'empty', -math.inf, None
        n = self.n
        if self.cons:
            xs = np.concatenate([x0, [0.0]])
            ph = []
            for c in self.cons:
                g = c.copy(); g.lin = {n: -1.0}; g.M = None
                ph.append(g)
            g = self.f0.copy(const=self.f0.const + 3000.0, name='res+big'); g.M = None
            ph.append(g)
            obj = Fn(0.0, 's'); obj.lin = {n: 1.0}
            for g in ph: g.freeze(n+1)
            xs[-1] = min(c.val(xs) for c in ph[:-1]) - 1.0
            A1 = np.hstack([self.A, np.zeros((2, 1))])
            r1 = solve(obj, ph, A1, self.b, xs, mu0=1.0, mu_min=1e-5)
            s = r1['x'][-1]
            if s <= 1e-5:
                return 'infeasible', float(s), r1
            x0 = r1['x'][:n]
        r = None
        for mu0 in (1.0, 30.0, 900.0):
            r = solve(self.f0, self.cons, self.A, self.b, x0, mu0=mu0, mu_min=MU_FINAL, newton_tol=1e-13, max_newton=80)
            if r['resid'] < 1e-5:
                break
        return 'ok', r['val'], r

    def roots(self, x):
        return np.array(sorted(list(x[:self.tf]) + list(self.spts))), np.array(sorted(x[self.tf:]))

    def group_values(self, x, names):
        yf = x[:self.tf]; v = x[self.tf:]
        out = {}
        for g in names:
            pts = GROUPS[g]
            lq = len(pts)*math.log(self.L) + sum(float(np.sum(np.log(np.abs(yf - p)))) for p in pts)
            lw = len(pts)*math.log(2) + sum(float(np.sum(np.log(np.maximum(np.abs(v - p), 1e-300)))) for p in pts)
            out[g] = (math.exp(lq), math.exp(lw))
        return out
