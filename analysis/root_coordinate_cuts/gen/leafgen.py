"""Leaf test (Q known): the same inequality with the roots of Q fixed; only the roots of W~ are free.
Float search for witnesses; every kill is re-checked exactly by certify2.check_leaf before it is written."""
import json, math, os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import certify2 as C
import rootgen as R


class LeafModel(R.FModel):
    def __init__(self, pat, groups=()):
        self.pat, self.cls, self.groups = pat, pat.cls, tuple(groups)
        rl = self.rl = C.rules(pat.case, pat.mask, pat.gst, pat.cls)
        cand = ['n'] + ['W%d' % j for j in sorted(rl[1])] + ['WG' + g for g in sorted(rl[3])]
        n = pat.n
        self.var_a = False
        self.alo = self.ahi = 0.0
        nu = self.nu = n + 1
        fl = lambda p: float(pat.pt[p][0])
        qr = [(pat.rootpos[p], fl(p)) for p in pat.qroots]
        names, rows, K, own, const = [], [], [], [], []
        for nm in cand:
            try:
                fac, atoms = pat.constraint(nm, rl)
            except AssertionError:
                continue
            ci = len(names)
            names.append(nm)
            c0 = math.log(fac)
            for at in atoms:
                if at[0] == 'd':
                    _, i, j, c, sg = at
                    r = np.zeros(nu); r[i] = 1.0
                    rows.append(r); K.append(float(c)); own.append(ci)
                elif at[0] == 'Q':                      # |Q(v)| = L prod_i |v - y_i|
                    _, i, kk = at
                    c0 += math.log(pat.L)
                    for p0, yv in qr:
                        r = np.zeros(nu); r[i] = 1.0
                        rows.append(r); K.append(yv); own.append(ci)
                else:
                    _, i, g, sgs = at
                    for p in C.GPTS[g]:
                        r = np.zeros(nu); r[i] = 1.0
                        rows.append(r); K.append(float(C.PT[p][0])); own.append(ci)
            const.append(c0)
        self.names = names
        self.M, self.K = np.array(rows), np.array(K)
        self.const = np.array(const)
        p = self.p = len(names)
        O = np.zeros((p, len(rows)))
        O[own, np.arange(len(rows))] = 1.0
        self.O = O
        A = np.zeros((1, nu)); A[0, :n] = 1.0
        self.A, self.b = A, np.array([float(pat.cvf)])

    def missing(self, u):
        pat = self.pat
        xmin, wmin, xg, wg = self.rl
        v = np.array([(u[val] if k == 'x' else float(pat.pt[val][0])) for k, val in pat.vent])
        out = []
        for j in sorted(wmin):
            if 'W%d' % j not in self.names:
                W = 2.0 * float(np.prod(np.abs(v - j)))
                out.append((math.log(max(W, 1e-300) / wmin[j]), ('w', 's%d' % j)))
        def nw(g):
            pts = np.array([float(C.PT[p][0]) for p in C.GPTS[g]])
            return len(pts) * math.log(2) + float(np.sum(np.log(np.maximum(np.abs(v[:, None] - pts[None, :]), 1e-300))))
        for g in sorted(wg):
            if 'WG' + g not in self.names:
                p = next(p for p in C.GPTS[g] if p not in pat.wpos and p not in pat.rootpos and len(pat.wopts(p)) > 1)
                out.append((nw(g) - math.log(wg[g]), ('w', p)))
        for g in self.groups:
            if g not in pat.gst:
                out.append((nw(g), ('g', g)))
        return out


class LeafSearch:
    def __init__(self, t, case, L, Q, groups=(), maxnodes=4000):
        self.t, self.case, self.L, self.Q, self.groups = t, case, L, [int(c) for c in Q], tuple(groups)
        self.records, self.nsolve, self.maxnodes, self.survivor = [], 0, maxnodes, None

    def rec(self, key, **kw):
        r = dict(t=self.t, case=self.case, L=self.L, Q=self.Q, gst=dict(key[0]), wpos={p: v for p, v in key[1]})
        r.update(kw)
        return r

    def node(self, key):
        pat = C.LeafPat(self.t, self.case, self.L, self.Q, dict(key[0]), dict(key[1]))
        if C.rules(self.case, pat.mask, pat.gst, pat.cls) is None or pat.empty():
            return True
        self.nsolve += 1
        if self.nsolve > self.maxnodes:
            raise RuntimeError('node budget exhausted')
        fm = LeafModel(pat, self.groups)
        st, sol = fm.solve()
        if st == 'empty':
            fk = sol.get('farkas')
            cert = None
            if fk is not None:
                c0 = R.farkas_cert(fm, fk, 0, 0)
                if c0 is not None:
                    cert = self.rec(key, type='qleaf', den=1, lden=c0['lden'], lam={}, kap=c0['kap'], nu=c0['nu'], x=c0['x'])
            if cert is None:
                raise RuntimeError('empty cell without a certificate')
            self.records.append(cert)
            return True
        if st == 'excluded':
            for attempt in range(3):
                u = sol['u']
                cert = self.rec(key, type='qleaf', den=R.DEN, lden=R.LDEN,
                                lam={nm: int(round(float(l) * R.LDEN)) for nm, l in zip(fm.names, sol['lam']) if round(float(l) * R.LDEN) > 0},
                                nu=[0, int(round(float(sol['nu'][0]) * R.LDEN))], x=[int(round(float(z) * R.DEN)) for z in u[:pat.n]])
                try:
                    C.check_leaf(cert)
                    self.records.append(cert)
                    return True
                except AssertionError:
                    st2, sol2 = fm.solve(mu0=sol['mu'], shrink=0.1, mu_min=max(sol['mu'] * 1e-2, 1e-11), want_opt=True)
                    if st2 != 'excluded':
                        break
                    sol = sol2
            st = 'undecided'
        miss = fm.missing(sol['u'])
        viol = sorted([mv for mv in miss if mv[0] < -1e-9])
        if viol:
            by = viol[0][1]
        elif st == 'undecided' and miss:
            by = sorted(miss)[0][1]
        else:
            self.survivor = dict(key=key, status=st, s=float(sol['s']))
            return False
        self.records.append(self.rec(key, type='qsplit', by=[by[0], by[1]]))
        for k in C.leaf_children(pat, key, by):
            if not self.node(k):
                return False
        return True

    def run(self):
        """'killed' (records hold a complete certificate tree), 'survives', 'invalid' (Q has a root outside
        (0,4) or a repeated root: not a certificate, reported separately) or 'error: ...'"""
        farkas_fix()
        try:
            root = C.LeafPat(self.t, self.case, self.L, self.Q, {}, {}) if not any(
                C.pdivexact(self.Q, C.GROUPS[g]) for g in C.LEAF_GROUPS) else None
        except AssertionError as ex:
            return 'invalid'
        try:
            qd = []
            U = tuple(self.Q)
            for j in (1, 2, 3):
                if C.pev(U, j) == 0: U = C.pdivexact(U, (1, -j))
            for g in C.LEAF_GROUPS:
                V = C.pdivexact(U, C.GROUPS[g])
                if V is not None: U = V; qd.append(g)
            key = (tuple((g, 'q') for g in qd), ())
            try:
                C.LeafPat(self.t, self.case, self.L, self.Q, dict(key[0]), {})
            except AssertionError:
                return 'invalid'
            ok = self.node(key)
        except RuntimeError as ex:
            return 'error: %s' % ex
        if ok:
            self.records.append(dict(type='qclaim', t=self.t, case=self.case, L=self.L, Q=self.Q))
            return 'killed'
        return 'survives'


_fixed = False
def farkas_fix():
    """rootgen.base_rec is written for root patterns; give it a leaf-safe version once"""
    global _fixed
    if _fixed: return
    _fixed = True
    orig = R.base_rec
    def base_rec(pat, cls):
        if isinstance(pat, C.LeafPat):
            return dict(t=pat.t, case=pat.case, L=pat.L, Q=list(pat.Q), gst=dict(pat.gst), wpos=dict(pat.wpos))
        return orig(pat, cls)
    R.base_rec = base_rec
