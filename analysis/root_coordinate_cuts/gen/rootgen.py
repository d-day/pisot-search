"""Witness search for certify2.py (floating point; nothing here is trusted).

For a pattern and an A_1 interval, solve   max s  s.t.  f_i(x) - s >= 0  (all constraints, n >= 1
included),  a_lo <= a <= a_hi,  sum(y) + a/L = b1,  sum(v) = cv    by a log-barrier Newton method.
  s* < 0  ->  the multipliers of the centred point give a leaf certificate (re-checked exactly here)
  s  > 0  ->  a feasible point of the relaxation: split the pattern, or report a survivor.
"""
import json
import math
import os
import sys
import numpy as np
from scipy.optimize import linprog

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import certify2 as C
from fractions import Fraction as Fr

DEN = 1 << 44
LDEN = 1 << 40
MARGIN = 2e-5


class FModel:
    def __init__(self, pat, cls, alo, ahi, groups=(), lvl2=None):
        """lvl2 = (blo, bhi): level 2, for the single A_1 = alo = ahi and A_2 in [blo, bhi].  Two more
        constraints (not logarithms):  c2 - F2 - sum y_i^2 >= 0  and  sum chord_i(y_i) + F2 - c2 >= 0, where
        c2 = c2_of(A_1, A_2) is the auxiliary variable (index n) when blo < bhi."""
        self.pat, self.cls, self.groups = pat, cls, tuple(groups)
        self.lvl2 = lvl2
        rl = self.rl = C.rules(pat.case, pat.mask, pat.gst, cls)
        cand = ['n'] + ['X%d' % j for j in range(5)] + ['W%d' % j for j in sorted(rl[1])]
        cand += ['XG' + g for g in sorted(rl[2])] + ['WG' + g for g in sorted(rl[3])]
        n = pat.n
        self.var_a = ahi > alo
        self.alo, self.ahi = float(alo), float(ahi)
        self.A1 = int(alo)
        if lvl2 is not None:
            assert alo == ahi
            blo, bhi = lvl2
            self.c2lo, self.c2hi = float(C.c2_of(pat.t, pat.L, int(alo), bhi)), float(C.c2_of(pat.t, pat.L, int(alo), blo))
            self.var_a = bhi > blo            # the auxiliary variable is c2, between c2lo and c2hi
            self.alo, self.ahi = self.c2lo, self.c2hi
            self.F2 = float(sum(j * j for j in pat.J) + sum(C.Fr(C.GROUPS[g][1]) ** 2 - 2 * C.GROUPS[g][2] for g, st in pat.gst.items() if st == 'q'))
            self.ylo = np.array([float(b[0]) for b in pat.ybox]); self.yhi = np.array([float(b[1]) for b in pat.ybox])
        nu = self.nu = n + (1 if self.var_a else 0) + 1
        names, rows, K, own, const = [], [], [], [], []
        for nm in cand:
            try:
                fac, atoms = pat.constraint(nm, rl)
            except AssertionError:
                continue
            ci = len(names)
            names.append(nm)
            const.append(math.log(fac))
            for at in atoms:
                if at[0] == 'd':
                    _, i, j, c, sg = at
                    r = np.zeros(nu); r[i] = 1.0
                    if j is not None: r[j] = -1.0
                    rows.append(r); K.append(0.0 if c is None else float(c)); own.append(ci)
                else:
                    _, i, g, sgs = at
                    for p in C.GPTS[g]:
                        r = np.zeros(nu); r[i] = 1.0
                        rows.append(r); K.append(float(C.PT[p][0])); own.append(ci)
        self.names = names
        self.M, self.K = np.array(rows), np.array(K)
        self.const = np.array(const)
        p = self.p = len(names)
        O = np.zeros((p, len(rows)))
        O[own, np.arange(len(rows))] = 1.0
        self.O = O
        A = np.zeros((2, nu))
        A[0, :pat.tf] = 1.0
        A[1, pat.tf:n] = 1.0
        b1 = float(pat.b1)
        if self.var_a and lvl2 is None:
            A[0, n] = 1.0 / pat.L
        else:
            b1 -= alo / pat.L
        self.A, self.b = A, np.array([b1, float(pat.cvf)])

    def chains(self):
        pt = getattr(self.pat, 'pt', C.PT)
        return [tuple((('c', float(pt[v][0])) if k == 'p' else (k, v)) for k, v in (lo, hi)) for lo, hi in self.pat.chains()]

    def start(self):
        """strictly interior point of the cell (largest minimal gap), or None."""
        pat, n, nu = self.pat, self.pat.n, self.nu
        ch = self.chains()
        nv = n + (1 if self.var_a else 0) + 1
        Aub, bub = [], []
        for lo, hi in ch:
            row = np.zeros(nv)
            rhs = 0.0
            if lo[0] == 'x': row[lo[1]] += 1
            else: rhs -= lo[1]
            if hi[0] == 'x': row[hi[1]] -= 1
            else: rhs += hi[1]
            row[-1] = 1.0
            Aub.append(row); bub.append(rhs)
        bounds = [(None, None)] * n
        if self.var_a:
            bounds.append((self.alo, self.ahi))
        bounds.append((None, 1.0))
        Aeq = np.zeros((self.A.shape[0], nv)); Aeq[:, :nu - 1] = self.A[:, :nu - 1]
        c = np.zeros(nv); c[-1] = -1.0
        res = linprog(c, A_ub=np.array(Aub), b_ub=np.array(bub), A_eq=Aeq, b_eq=self.b, bounds=bounds, method='highs')
        if res.status != 0:
            return None, None
        if res.x[-1] <= 1e-9:
            return None, (np.maximum(-res.ineqlin.marginals, 0.0), res.eqlin.marginals)
        u = np.zeros(nu)
        u[:nu - 1] = res.x[:nv - 1]
        if self.var_a:
            u[n] = min(max(u[n], self.alo + 0.05 * (self.ahi - self.alo)), self.ahi - 0.05 * (self.ahi - self.alo))
            Aeq2 = Aeq.copy(); beq2 = self.b.copy()
            beq2[0] -= Aeq2[0, n] * u[n]; Aeq2[0, n] = 0.0
            bounds[n] = (u[n], u[n])
            res = linprog(c, A_ub=np.array(Aub), b_ub=np.array(bub), A_eq=Aeq2, b_eq=beq2, bounds=bounds, method='highs')
            if res.status != 0 or res.x[-1] <= 1e-9:
                return None, None
            u[:n] = res.x[:n]
        return u, None

    def fvals(self, u):
        d = self.M @ u - self.K
        return self.const + self.O @ np.log(np.abs(d)), d

    def extras(self, u):
        """level 2: [(value, gradient, diagonal of the Hessian)] of  c2 - F2 - sum y^2  and  sum chord - c2 + F2"""
        if self.lvl2 is None:
            return []
        tf, n, nu = self.pat.tf, self.pat.n, self.nu
        y = u[:tf]
        c2 = u[n] if self.var_a else self.c2lo
        g1 = np.zeros(nu); g1[:tf] = -2.0 * y
        h1 = np.zeros(nu); h1[:tf] = -2.0
        g2 = np.zeros(nu); g2[:tf] = self.ylo + self.yhi
        if self.var_a:
            g1[n] = 1.0; g2[n] = -1.0
        v1 = c2 - self.F2 - float(y @ y)
        v2 = float(((self.ylo + self.yhi) * y - self.ylo * self.yhi).sum()) + self.F2 - c2
        return [(v1, g1, h1), (v2, g2, None)]

    def solve(self, mu0=1.0, shrink=0.15, mu_min=1e-10, want_opt=False):
        """returns (status, dict).  status in 'excluded', 'feasible', 'undecided', 'empty'."""
        u, fark = self.start()
        if u is None:
            return 'empty', dict(farkas=fark)
        n, nu, p = self.pat.n, self.nu, self.p
        M, K, O, A, b = self.M, self.K, self.O, self.A, self.b
        f, d = self.fvals(u)
        u[-1] = min([f.min()] + [e[0] for e in self.extras(u)]) - 1.0
        sgn = np.sign(d)
        nex = 2 if self.lvl2 is not None else 0
        ia = n if self.var_a else None
        es = np.zeros(nu); es[-1] = 1.0
        Z = np.zeros((A.shape[0], A.shape[0]))
        extra = 2 if self.var_a else 0

        def merit(uu, mu):
            dd = M @ uu - K
            if np.any(dd * sgn <= 0):
                return None
            h = self.const + O @ np.log(np.abs(dd)) - uu[-1]
            if np.any(h <= 0):
                return None
            val = uu[-1] + mu * np.sum(np.log(h))
            for ev, _g, _h in self.extras(uu):
                if ev - uu[-1] <= 0:
                    return None
                val += mu * math.log(ev - uu[-1])
            if ia is not None:
                if not (self.alo < uu[ia] < self.ahi):
                    return None
                val += mu * (math.log(uu[ia] - self.alo) + math.log(self.ahi - uu[ia]))
            return val

        mu = mu0
        out = None
        while True:
            conv = False
            for it in range(60):
                d = M @ u - K
                w = 1.0 / d
                f = self.const + O @ np.log(np.abs(d))
                h = f - u[-1]
                G = (O * w) @ M
                G[:, -1] = -1.0
                lam = mu / h
                grad = es + lam @ G
                H = -(M.T * ((lam @ O) * w * w)) @ M - (G.T * (lam / h)) @ G
                for ev, eg, eh in self.extras(u):
                    he = ev - u[-1]
                    ge = eg - es
                    grad = grad + (mu / he) * ge
                    H -= (mu / he ** 2) * np.outer(ge, ge)
                    if eh is not None:
                        H += np.diag((mu / he) * eh)
                if ia is not None:
                    grad[ia] += mu * (1.0 / (u[ia] - self.alo) - 1.0 / (self.ahi - u[ia]))
                    H[ia, ia] -= mu * (1.0 / (u[ia] - self.alo) ** 2 + 1.0 / (self.ahi - u[ia]) ** 2)
                H -= 1e-13 * np.eye(nu)
                KKT = np.block([[H, A.T], [A, Z]])
                rhs = np.concatenate([-grad, b - A @ u])
                try:
                    sol = np.linalg.solve(KKT, rhs)
                except np.linalg.LinAlgError:
                    sol = np.linalg.lstsq(KKT, rhs, rcond=None)[0]
                du = sol[:nu]
                dec = float(grad @ du)
                if dec < 1e-11 * max(1.0, mu * 1e3):
                    conv = True
                    break
                m0 = merit(u, mu)
                step = 1.0
                ok = False
                while step > 1e-14:
                    r = merit(u + step * du, mu)
                    if r is not None and r >= m0 + 1e-4 * step * dec:
                        ok = True
                        break
                    step *= 0.5
                if not ok:
                    break
                u = u + step * du
                if u[-1] > 1e-7 and not want_opt:
                    return 'feasible', dict(u=u, s=u[-1])
            s = u[-1]
            gap = (p + extra + nex) * mu
            if conv and s + gap < -MARGIN and not want_opt:
                out = ('excluded', mu)
                break
            if mu <= mu_min:
                out = ('undecided' if s + gap >= -MARGIN else 'excluded', mu)
                break
            mu = max(mu * shrink, mu_min)
        # multipliers at the final point
        d = M @ u - K
        w = 1.0 / d
        f = self.const + O @ np.log(np.abs(d))
        h = f - u[-1]
        lam = mu / h
        ex = self.extras(u)
        lex = [mu / (ev - u[-1]) for ev, _g, _h in ex]
        tot = lam.sum() + sum(lex)
        lam = lam / tot
        lex = [z / tot for z in lex]
        G = (O * w) @ M
        gx = (lam @ G)[:n]
        for z, (_v, eg, _h) in zip(lex, ex):
            gx = gx + z * eg[:n]
        nuv = np.linalg.lstsq(A[:, :n].T, -gx, rcond=None)[0]
        return out[0], dict(u=u, s=u[-1], lam=lam, nu=nuv, mu=mu, f=f, lex=lex)

    def missing(self, u):
        """constraints of the full family not yet in the model: (value at the point, split that makes it available)"""
        pat = self.pat
        xmin, wmin, xg, wg = self.rl
        y = u[:pat.tf]
        v = np.array([(u[val] if k == 'x' else float(C.PT[val][0])) for k, val in pat.vent])
        out = []
        for j in (1, 2, 3):
            if 's%d' % j not in pat.cuts:
                X = pat.L * float(np.prod(np.abs(y - j)))
                out.append((math.log(max(X, 1e-300) / xmin[j]), ('cut', 's%d' % j)))
        for j in sorted(wmin):
            if 'W%d' % j in self.names:
                continue
            W = 2.0 * float(np.prod(np.abs(v - j)))
            p = 's%d' % j
            out.append((math.log(max(W, 1e-300) / wmin[j]), ('cut', p) if p not in pat.eidx else ('w', p)))
        def nq(g):
            pts = np.array([float(C.PT[p][0]) for p in C.GPTS[g]])
            return len(pts) * math.log(pat.L) + float(np.sum(np.log(np.maximum(np.abs(y[:, None] - pts[None, :]), 1e-300))))
        def nw(g):
            pts = np.array([float(C.PT[p][0]) for p in C.GPTS[g]])
            return len(pts) * math.log(2) + float(np.sum(np.log(np.maximum(np.abs(v[:, None] - pts[None, :]), 1e-300))))
        for g in sorted(xg):
            if 'XG' + g not in self.names:
                p = next(p for p in C.GPTS[g] if p not in pat.eidx)
                out.append((nq(g) - math.log(xg[g]), ('cut', p)))
        for g in sorted(wg):
            if 'WG' + g not in self.names:
                miss = [p for p in C.GPTS[g] if p not in pat.eidx]
                if miss:
                    by = ('cut', miss[0])
                else:
                    by = ('w', next(p for p in C.GPTS[g] if p not in pat.wpos and len(pat.wopts(p)) > 1))
                out.append((nw(g) - math.log(wg[g]), by))
        for g in self.groups:
            if g not in pat.gst:
                out.append((min(nq(g), nw(g)), ('g', g)))
        return out


def base_rec(pat, cls):
    return dict(t=pat.t, case=pat.case, L=pat.L, mask=pat.mask, cls=list(cls), gst=dict(pat.gst),
                cuts=list(pat.cuts), counts=list(pat.counts), wpos={str(p): v for p, v in sorted(pat.wpos.items())})


def to_cert(fm, sol, alo, ahi):
    pat = fm.pat
    u = sol['u']
    lam = {nm: int(round(float(l) * LDEN)) for nm, l in zip(fm.names, sol['lam'])}
    rec = base_rec(pat, fm.cls)
    rec.update(type='leaf', range=[int(alo), int(ahi)], den=DEN, lden=LDEN,
               lam={k: v for k, v in lam.items() if v > 0},
               nu=[int(round(float(z) * LDEN)) for z in sol['nu']],
               x=[int(round(float(z) * DEN)) for z in u[:pat.n]])
    return rec


def to_cert2(fm, sol, a1, blo, bhi):
    """level-2 certificate: as to_cert, for one A_1 and A_2 in [blo, bhi]"""
    rec = to_cert(fm, sol, a1, a1)
    rec.update(type='leaf2', a2=[int(blo), int(bhi)],
               mu2=int(round(float(sol['lex'][0]) * LDEN)), sg2=int(round(float(sol['lex'][1]) * LDEN)))
    return rec


def farkas_cert(fm, fark, alo, ahi):
    """the cell is empty: multipliers of its own inequalities (LP duals, rationalised), re-checked exactly"""
    kap, nu = fark
    tot = float(kap.sum())
    if tot <= 0:
        return None
    for lim in (64, 4096, 10 ** 6, None):
        fr = (lambda z: Fr(float(z)).limit_denominator(lim)) if lim else (lambda z: Fr(int(round(float(z) * LDEN)), LDEN))
        ks = [fr(k / tot) if k / tot > 1e-12 else Fr(0) for k in kap]
        ns = [fr(z / tot) for z in nu]
        den = 1
        for q in ks + ns:
            den = den * q.denominator // math.gcd(den, q.denominator)
        for sign in (1, -1):
            rec = base_rec(fm.pat, fm.cls)
            rec.update(type='leaf', range=[int(alo), int(ahi)], den=1, lden=den, lam={},
                       kap={str(i): int(k * den) for i, k in enumerate(ks) if k > 0},
                       nu=([0] if len(ns) == 1 else []) + [int(sign * z * den) for z in ns], x=[0] * fm.pat.n)
            try:
                C.check_leaf(rec)
                return rec
            except AssertionError:
                continue
    return None


class Search:
    """depth-first proof search for one (cell, mask, parity class)."""

    def __init__(self, t, case, L, mask, cls, out=None, maxnodes=200000, groups=()):
        self.t, self.case, self.L, self.mask, self.cls = t, case, L, mask, tuple(cls)
        self.groups = tuple(groups)
        self.leaves = {}          # key -> list of (alo, ahi)
        self.splits = {}
        self.records = []
        self.nsolve = 0
        self.maxnodes = maxnodes
        self.survivor = None
        self.out = out
        self._stores = {}         # parity class -> (leaves, splits, dead) of the sub-trees searched under it
        self.collect = None       # a list: do not stop at the first surviving pattern, collect all of them (surveys)

    def under(self, lab, key, lo, hi):
        """node(key, lo, hi) under the parity class lab.  The class of a pattern is the class of its own U;
        after 'q_g divides Q' with a q_g that is even at some integer site it can differ from the parent's
        (certify2.qlabels), and the sub-tree is then searched, and recorded, under each possible class."""
        if lab == self.cls:
            return self.node(key, lo, hi)
        here = (self.cls, self.leaves, self.splits, getattr(self, 'dead', None))
        self._stores.setdefault(here[0], (here[1], here[2], here[3] if here[3] is not None else set()))
        st = self._stores.setdefault(lab, ({}, {}, set()))
        self.cls, self.leaves, self.splits = lab, st[0], st[1]
        if here[3] is not None:
            self.dead = st[2]
        try:
            return self.node(key, lo, hi)
        finally:
            self.cls, self.leaves, self.splits = here[0], here[1], here[2]
            if here[3] is not None:
                self.dead = here[3]

    def m3_split(self, key):
        """a residue split (certify2.M3PAIRS) that raises a lower bound in every child, or the cut it needs first;
        None if there is none.  Whether it helps depends on the parity of the number of free roots between the
        two sites and on the parity class, so it is simply tried: a split is used only if no child keeps the
        bounds of its parent."""
        if not os.environ.get('T14CUTS_M3'):     # opt-in: set T14CUTS_M3=1
            return None
        gst, cuts = dict(key[0]), list(key[1])
        rl0 = C.rules(self.case, self.mask, gst, self.cls)
        for arg, site in (('m3a', 's3'), ('m3b', 's1'), ('m4', None)):
            if arg in gst:
                continue
            if site is not None and site not in cuts:
                return ('cut', site)
            gain = True
            for kid in C.children(self.t, self.case, self.L, self.mask, key, ('g', arg)):
                rk = C.rules(self.case, self.mask, dict(kid[0]), self.cls)
                if rk is not None and rk[0] == rl0[0]:
                    gain = False
            if gain:
                return ('g', arg)
        return None

    def kid_labels(self, kid, by):
        if by[0] == 'g' and dict(kid[0])[by[1]] == 'q':
            return C.qlabels(self.cls, by[1])
        return [self.cls]

    def emit(self, rec):
        self.records.append(rec)
        if self.out is not None:
            self.out.write(json.dumps(rec, separators=(',', ':')) + '\n')

    def split_rec(self, key, by):
        self.splits[key] = by
        self.emit(dict(type='split', t=self.t, case=self.case, L=self.L, mask=self.mask, cls=list(self.cls),
                       gst=dict(key[0]), cuts=list(key[1]), counts=list(key[2]), wpos={p: v for p, v in key[3]},
                       by=[by[0], by[1]]))

    def node(self, key, alo, ahi):
        """True if the pattern is excluded for all A_1 in [alo, ahi] (certificates emitted)."""
        if C.rules(self.case, self.mask, dict(key[0]), self.cls) is None:
            return True
        if any(a <= alo and ahi <= b for a, b in self.leaves.get(key, ())):
            return True
        u = None
        try:
            pat = C.make_pat(self.t, self.case, self.L, self.mask, key)
        except C.Incomplete as inc:
            pat = None
            by = self.splits.get(key)
            if by is None:
                by = ('cut', str(inc))
                self.split_rec(key, by)
        if pat is not None:
            if all(pat.empty(a) for a in range(alo, ahi + 1)):
                return True
            self.nsolve += 1
            if self.nsolve > self.maxnodes:
                raise RuntimeError('node budget exhausted')
            fm = FModel(pat, self.cls, alo, ahi, self.groups)
            st, sol = fm.solve()
            if st == 'empty':
                cert = farkas_cert(fm, sol['farkas'], alo, ahi) if sol.get('farkas') is not None else None
                if cert is not None:
                    self.emit(cert); self.leaves.setdefault(key, []).append((alo, ahi))
                    return True
                if alo < ahi:               # degenerate over the interval: decide the integers one by one
                    mid = (alo + ahi) // 2
                    return self.node(key, alo, mid) and self.node(key, mid + 1, ahi)
                raise RuntimeError('empty cell without a certificate: %s A1=%d' % (key, alo))
            if st == 'excluded':
                for attempt in range(3):
                    cert = to_cert(fm, sol, alo, ahi)
                    try:
                        C.check_leaf(cert)
                        self.emit(cert); self.leaves.setdefault(key, []).append((alo, ahi))
                        return True
                    except AssertionError:
                        st2, sol2 = fm.solve(mu0=sol['mu'], shrink=0.1, mu_min=max(sol['mu'] * 1e-2, 1e-11), want_opt=True)
                        if st2 != 'excluded':
                            break
                        sol = sol2
                st = 'undecided'
            by = self.splits.get(key)
            u = sol['u']
            if by is None:
                miss = fm.missing(u)
                viol = sorted([mv for mv in miss if mv[0] < -1e-9])
                if viol:
                    by = viol[0][1]
                elif st == 'undecided' and miss:
                    by = sorted(miss)[0][1]
                else:
                    by = self.m3_split(key)
                    if by is None:
                        self.survivor = dict(key=key, A1=[alo, ahi], status=st, s=float(sol['s']),
                                             a=float(u[pat.n]) if fm.var_a else float(alo),
                                             y=[float(z) for z in u[:pat.tf]], v=[float(z) for z in u[pat.tf:pat.n]])
                        if self.collect is not None:
                            self.collect.append(dict(self.survivor, cls=self.cls))
                        return False
                self.split_rec(key, by)
        kids = C.children(self.t, self.case, self.L, self.mask, key, by)
        if u is not None and by[0] != 'g':      # most promising child first: the one containing the current point
            y = u[:pat.tf]
            v = np.array([(u[val] if k == 'x' else float(C.PT[val][0])) for k, val in pat.vent])
            pv = float(C.PT[by[1]][0])
            if by[0] == 'cut':
                a = sum(1 for c in key[1] if C.RANK[c] < C.RANK[by[1]])
                base = sum(key[2][:a])
                below = int(np.sum(y[base:base + key[2][a]] < pv))
                kids.sort(key=lambda k: abs(k[2][a] - below))
            else:
                nb = int(np.sum(v < pv))
                kids.sort(key=lambda k: abs(dict(k[3])[by[1]] - nb))
        ok = True
        for k in kids:
            for lab in self.kid_labels(k, by):
                if not self.under(lab, k, alo, ahi):
                    if self.collect is None:
                        return False
                    ok = False
        return ok

    def interval(self, alo, ahi):
        """True if every initial pattern is excluded on [alo, ahi]."""
        self.survivor = None
        for key in C.initial_keys(self.t, self.mask):
            try:
                ok = self.node(key, alo, ahi)
            except (ValueError, ArithmeticError, np.linalg.LinAlgError) as ex:
                # a numerical failure of the float search (NaN, singular matrix): this interval is simply not
                # decided; decide() bisects it, and a single A_1 that still fails is reported as a survivor
                self.survivor = dict(key=key, A1=[alo, ahi], status='error %r' % (ex,))
                ok = False
            if not ok:
                return False
        return True

    def decide(self, alo, ahi):
        """returns (excluded list, survivors dict A1 -> witness) by bisection of the interval."""
        if self.interval(alo, ahi):
            return list(range(alo, ahi + 1)), {}
        if alo == ahi:
            return [], {alo: self.survivor}
        mid = (alo + ahi) // 2
        e1, s1 = self.decide(alo, mid)
        e2, s2 = self.decide(mid + 1, ahi)
        s1.update(s2)
        return e1 + e2, s1


# ----------------------------------------------------------------------------- level 2 (A_2 known)
def _ratcut(L, lo, hi, target):
    """id of a rational cut point 'rN/D' with L % D != 0, strictly inside (lo, hi), away from both ends and as
    near to target as a small denominator allows; None if the interval is too narrow"""
    w = hi - lo
    if w < 2e-5:
        return None
    a, b = lo + 0.12 * w, hi - 0.12 * w
    target = min(max(target, a), b)
    best = None
    for tol in (0.04, 0.1, 0.2, 0.5):
        for D in range(2, 4000):
            if L % D == 0:
                continue
            N = int(round(target * D))
            for N2 in (N, N - 1, N + 1):
                if N2 <= 0 or math.gcd(N2, D) != 1:
                    continue
                r = N2 / D
                if a <= r <= b and abs(r - target) <= tol * w:
                    pid = 'r%d/%d' % (N2, D)
                    if pid in C.PT:
                        best = pid
                        break
            if best:
                break
        if best:
            break
    return best


class Search2(Search):
    """depth-first proof search at level 2: one (cell, mask, parity class, A_1); node(key, blo, bhi) decides
    whether the pattern is excluded for every A_2 in [blo, bhi].  Beyond the splits of level 1 it cuts the
    interval of a root of Q at a rational point, to shrink the chord error of  sum y_i^2 >= c2."""

    def __init__(self, t, case, L, mask, cls, A1, out=None, maxnodes=200000, groups=(), tol=None):
        Search.__init__(self, t, case, L, mask, cls, out=out, maxnodes=maxnodes, groups=groups)
        self.A1 = int(A1)
        self.tol = (0.02 * 2.0 / L) if tol is None else tol      # c2 moves by 2/L per step of A_2
        self.dead = set()                                          # patterns excluded for every A_2

    def node(self, key, blo, bhi):
        A1 = self.A1
        if C.rules(self.case, self.mask, dict(key[0]), self.cls) is None or key in self.dead:
            return True
        if any(a <= blo and bhi <= b for a, b in self.leaves.get(key, ())):
            return True
        u = None
        try:
            pat = C.make_pat(self.t, self.case, self.L, self.mask, key)
        except C.Incomplete as inc:
            pat = None
            by = self.splits.get(key)
            if by is None:
                by = ('cut', str(inc))
                self.split_rec(key, by)
        if pat is not None:
            if pat.empty(A1):
                return True
            self.nsolve += 1
            if self.nsolve > self.maxnodes:
                raise RuntimeError('node budget exhausted')
            fm = FModel(pat, self.cls, A1, A1, self.groups, lvl2=(blo, bhi))
            st, sol = fm.solve()
            if st == 'empty':
                cert = farkas_cert(fm, sol['farkas'], A1, A1) if sol.get('farkas') is not None else None
                if cert is not None:
                    C.check_leaf(cert)
                    self.emit(cert); self.dead.add(key)
                    return True
                raise RuntimeError('empty cell without a certificate: %s A1=%d' % (key, A1))
            if st == 'excluded':
                for attempt in range(3):
                    cert = to_cert2(fm, sol, A1, blo, bhi)
                    try:
                        C.check_leaf(cert)
                        self.emit(cert); self.leaves.setdefault(key, []).append((blo, bhi))
                        return True
                    except AssertionError:
                        st2, sol2 = fm.solve(mu0=sol['mu'], shrink=0.1, mu_min=max(sol['mu'] * 1e-2, 1e-11), want_opt=True)
                        if st2 != 'excluded':
                            break
                        sol = sol2
                st = 'undecided'
            by = self.splits.get(key)
            u = sol['u']
            if by is None:
                miss = fm.missing(u)
                viol = sorted([mv for mv in miss if mv[0] < -1e-9])
                if viol:
                    by = viol[0][1]
                elif st == 'undecided' and miss:
                    by = sorted(miss)[0][1]
                else:                        # every constraint of level 1 is present: shrink the chord error
                    y = u[:pat.tf]
                    slop = (y - fm.ylo) * (fm.yhi - y)
                    rc = None
                    by3 = self.m3_split(key)
                    if by3 is not None:
                        rc = by3[1]
                    elif pat.tf and float(slop.sum()) > self.tol:
                        for i in np.argsort(-slop):
                            rc = _ratcut(self.L, float(fm.ylo[i]), float(fm.yhi[i]), float(y[i]))
                            if rc is not None and rc not in pat.cuts:
                                break
                            rc = None
                    if rc is None:
                        self.survivor = dict(key=key, A1=A1, A2=[blo, bhi], status=st, s=float(sol['s']),
                                             slop=float(slop.sum()) if pat.tf else 0.0,
                                             y=[float(z) for z in u[:pat.tf]], v=[float(z) for z in u[pat.tf:pat.n]])
                        return False
                    by = by3 if by3 is not None else ('cut', rc)
                self.split_rec(key, by)
        kids = C.children(self.t, self.case, self.L, self.mask, key, by)
        if u is not None and by[0] != 'g':
            y = u[:pat.tf]
            v = np.array([(u[val] if k == 'x' else float(C.PT[val][0])) for k, val in pat.vent])
            pv = float(C.PT[by[1]][0])
            if by[0] == 'cut':
                a = sum(1 for c in key[1] if C.RANK[c] < C.RANK[by[1]])
                base = sum(key[2][:a])
                below = int(np.sum(y[base:base + key[2][a]] < pv))
                kids.sort(key=lambda k: abs(k[2][a] - below))
            else:
                nb = int(np.sum(v < pv))
                kids.sort(key=lambda k: abs(dict(k[3])[by[1]] - nb))
        for k in kids:
            for lab in self.kid_labels(k, by):
                if not self.under(lab, k, blo, bhi):
                    return False
        return True

    def decide2(self, blo, bhi):
        """(list of excluded A_2, dict of surviving A_2 -> witness): bisection of [blo, bhi]"""
        self.survivor = None
        try:
            ok = all(self.node(key, blo, bhi) for key in C.initial_keys(self.t, self.mask))
        except (ValueError, ArithmeticError, np.linalg.LinAlgError) as ex:      # numerical failure: not decided
            self.survivor = dict(A1=self.A1, A2=[blo, bhi], status='error %r' % (ex,), s=0.0, slop=0.0)
            ok = False
        if ok:
            return list(range(blo, bhi + 1)), {}
        if blo == bhi:
            return [], {blo: self.survivor}
        mid = (blo + bhi) // 2
        e1, s1 = self.decide2(blo, mid)
        e2, s2 = self.decide2(mid + 1, bhi)
        s1.update(s2)
        return e1 + e2, s1
