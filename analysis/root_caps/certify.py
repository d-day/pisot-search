#!/usr/bin/env python3
"""Exact checker for charged-energy exclusion certificates (Pisot units of trace -k, default k = 2).

Standard library only.  Every real number is carried as an interval with integer
endpoints over 2^-S (outward rounding), so a reported upper bound is a proved one,
given the inequality derived in DERIVATION.md (the number computed here is its section 6).

A certificate is a JSON object
  {"t":14, "case":"B1", "L":9, "mask":0, "variant":"disc", "M":48,
   "tau":"p/q", "lam":["p/q",...5], "P":[[c_0, c_1, ...], ...], "Pden": D,      (P_i = sum_j (c_j/D) x^j)
   "prefix":[A_1..A_{n-1}], "range":[a,b]}
("prefix" may be omitted: empty.  a or b may be null: unbounded on that side, proved from the
sign of the slope of the concave quadratic.)  It claims: for every integer A_n in [a,b]
(n = len(prefix)+1) the bound is negative, i.e. no Pisot unit of this case, leading coefficient L
and vanishing pattern `mask` has H0 = z^t Q(2+z+1/z) starting L, prefix..., A_n.

Usage:  python3 certify.py FILE.jsonl [FILE.jsonl ...]   (checks every line, prints a summary;
        several files are read as one set)
check_caps.py in this folder is the entry point for the caps in worker.py.
"""
import json
import sys
from fractions import Fraction as Fr
from functools import lru_cache
from math import isqrt, prod

S = 192                     # fixed-point bits
ONE = 1 << S


class Iv:
    """Closed interval [lo, hi] * 2^-S with integer lo <= hi."""
    __slots__ = ('lo', 'hi')

    def __init__(self, lo, hi):
        assert lo <= hi
        self.lo, self.hi = lo, hi

    @staticmethod
    def fr(x):
        x = Fr(x)
        n = x.numerator << S
        return Iv(n // x.denominator, -((-n) // x.denominator))

    def __add__(a, b):
        b = iv(b)
        return Iv(a.lo + b.lo, a.hi + b.hi)
    __radd__ = __add__

    def __neg__(a):
        return Iv(-a.hi, -a.lo)

    def __sub__(a, b):
        b = iv(b)
        return Iv(a.lo - b.hi, a.hi - b.lo)

    def __rsub__(a, b):
        return iv(b) - a

    def __mul__(a, b):
        b = iv(b)
        ps = (a.lo * b.lo, a.lo * b.hi, a.hi * b.lo, a.hi * b.hi)
        return Iv(min(ps) >> S, -((-max(ps)) >> S))
    __rmul__ = __mul__

    def sqr(a):
        if a.lo >= 0:
            return Iv((a.lo * a.lo) >> S, -((-(a.hi * a.hi)) >> S))
        if a.hi <= 0:
            return Iv((a.hi * a.hi) >> S, -((-(a.lo * a.lo)) >> S))
        m = max(-a.lo, a.hi)
        return Iv(0, -((-(m * m)) >> S))

    def __truediv__(a, b):
        b = iv(b)
        assert b.lo > 0 or b.hi < 0, 'division by an interval containing 0'
        qs = []
        for x in (a.lo, a.hi):
            for y in (b.lo, b.hi):
                n = x << S
                qs.append((n // y, -((-n) // y)))
        return Iv(min(q[0] for q in qs), max(q[1] for q in qs))

    def __rtruediv__(a, b):
        return iv(b) / a

    def upper(a):
        return Fr(a.hi, ONE)

    def lower(a):
        return Fr(a.lo, ONE)

    def __repr__(a):
        return 'Iv(%.12g, %.12g)' % (a.lo / ONE, a.hi / ONE)


def iv(x):
    return x if isinstance(x, Iv) else Iv.fr(x)


def imax(a, b):
    return Iv(max(a.lo, b.lo), max(a.hi, b.hi))


def _atanh_series(y):
    """2*atanh(y) for an interval 0 <= y <= 7/20: enclosure by the series with a geometric remainder."""
    assert y.lo >= 0 and 20 * y.hi <= 7 * ONE
    y2 = y.sqr()
    term = y
    total = Iv(0, 0)
    n = 0
    while True:
        total = total + term / (2 * n + 1)
        n += 1
        term = term * y2
        if term.hi <= 1 and n > 3:
            break
        assert n < 400
    # remainder sum_{i>=n} y^(2i+1)/(2i+1) <= y^(2n+1) / (1-y^2) <= term * 8/7   (y^2 <= 1/8)
    rem = Iv(0, -((-(term.hi * 8)) // 7) + 1)
    return (total + rem) * 2


@lru_cache(None)
def _ln2():
    return _atanh_series(Iv.fr(Fr(1, 3)))


@lru_cache(None)
def ln(x):
    """Enclosure of the natural logarithm of a positive rational."""
    x = Fr(x)
    assert x > 0
    k = 0
    while x >= 2:
        x /= 2
        k += 1
    while x < 1:
        x *= 2
        k -= 1
    y = Iv.fr((x - 1) / (x + 1))
    return _atanh_series(y) + _ln2() * k


def ln_iv(a):
    """log of a positive interval."""
    assert a.lo > 0
    return Iv(ln(Fr(a.lo, ONE)).lo, ln(Fr(a.hi, ONE)).hi)


def sqrt_fr(x):
    x = Fr(x)
    assert x >= 0
    n = (x.numerator << (2 * S))
    lo = isqrt(n // x.denominator)
    c = -((-n) // x.denominator)
    hi = isqrt(c)
    if hi * hi < c:
        hi += 1
    return Iv(lo, hi)


# ---------------------------------------------------------------- kernel K_M
@lru_cache(None)
def kernel(M, terms=3000):
    """Enclosures of p, v and w_1..w_{M-2} for K_M(th) = p - sum w_k cos(k th),
    the Hermite interpolant of log|2 sin(th/2)| at the nonzero M-th roots of unity:
        H_j = sum_{i>=1} j^2 / (i (M^2 i^2 - j^2)),   v = 1 - log M + H_1,  p = (1 + H_1)/M,
        w_k = max(0, 1/k - 2/M) + 2 (M-k) (H_min(k,M-k) - H_1) / M^2."""
    assert M >= 4
    H = {}
    n = terms
    for j in range(1, M // 2 + 1):
        s = Iv(0, 0)
        for i in range(1, n + 1):
            s = s + Iv.fr(Fr(j * j, i * (M * M * i * i - j * j)))
        tail_lo = Fr(j * j, M * M) * Fr(1, 2 * (n + 1) ** 2)
        tail_hi = Fr(j * j) / (M * M - Fr(j * j, (n + 1) ** 2)) * Fr(1, 2 * n * n)
        H[j] = s + Iv(Iv.fr(tail_lo).lo, Iv.fr(tail_hi).hi)
    w = [None] * (M - 1)
    for k in range(1, M - 1):
        jj = min(k, M - k)
        base = max(Fr(0), Fr(1, k) - Fr(2, M))
        if jj == 1:
            w[k] = Iv.fr(base)
        else:
            w[k] = Iv.fr(base) + (H[jj] - H[1]) * Fr(2 * (M - k), M * M)
        assert w[k].lo > 0, (M, k)
    p = (H[1] + 1) / M
    v = H[1] + 1 - ln(M)
    return p, v, w


# ---------------------------------------------------------------- sites
# w = -z; site j (y = j) sits at angle U[j] * pi/6
U = (0, 2, 3, 4, 6)
SIZE = (1, 2, 2, 2, 1)
_COS = {0: (1,), 2: (1, Fr(1, 2), Fr(-1, 2), -1, Fr(-1, 2), Fr(1, 2)), 3: (1, 0, -1, 0),
        4: (1, Fr(-1, 2), Fr(-1, 2)), 6: (1, -1)}


def cosk(k, j):
    tab = _COS[U[j]]
    return Fr(tab[k % len(tab)])


def _chord2(a, b):
    """|e^{i a pi/6} - e^{i b pi/6}|^2 as (r, s) meaning r + s*sqrt(3)."""
    d = (a - b) % 12
    d = min(d, 12 - d)
    return ((0, 0), (2, -1), (1, 0), (2, 0), (3, 0), (2, 1), (4, 0))[d]


def _mul3(x, y):
    return (x[0] * y[0] + 3 * x[1] * y[1], x[0] * y[1] + x[1] * y[0])


def _points(j):
    return (U[j],) if SIZE[j] == 1 else (U[j], -U[j])


class Cell:
    def __init__(self, t, case, L, mask, k=2):
        assert case in ('A0', 'A1', 'B0', 'B1') and L >= 1 and 0 <= mask < 8 and t >= 2
        self.t, self.case, self.L, self.mask, self.k = t, case, L, mask, k
        self.e = e = int(case[0] == 'A')
        self.dl = dl = int(case[1])
        self.J = [j for j in (1, 2, 3) if (mask >> (j - 1)) & 1]
        self.take = [dl] + [int(j in self.J) for j in (1, 2, 3)] + [e]
        self.r = [a * b for a, b in zip(self.take, SIZE)]
        self.N = 2 * t - 2 * len(self.J)
        self.deg = 2 * t + 2 + e + dl
        self.off = k + e - dl
        self.lo = L * self.off + (L * L) // 2 + 1
        self.hi = 2 * t * L - 1
        self.B0 = int(e == 0 and dl == 0)
        self.k0 = prod(self.J) if self.J else 1
        self.k4 = prod(4 - j for j in self.J) if self.J else 1
        # I[i][j]: ordered log-distance sum between orbits i and j per unit charge on each orbit
        self.I = [[None] * 5 for _ in range(5)]
        for i in range(5):
            for j in range(5):
                pr = (1, 0)
                for x in _points(i):
                    for y in _points(j):
                        if (x - y) % 12:
                            pr = _mul3(pr, _chord2(x, y))
                assert pr[1] == 0 and pr[0] > 0
                self.I[i][j] = ln(pr[0]) * Fr(1, 2 * SIZE[i] * SIZE[j])
        # alpha_j = r_j / |B'(beta_j)|
        self.alpha = [None] * 5
        for i in range(5):
            if self.take[i]:
                pr = (1, 0)
                for j in range(5):
                    if self.take[j]:
                        for y in _points(j):
                            if (y - U[i]) % 12:
                                pr = _mul3(pr, _chord2(U[i], y))
                assert pr[1] == 0 and pr[0] > 0
                self.alpha[i] = self.r[i] / sqrt_fr(pr[0])

    def F(self, A1):
        L = self.L
        return Fr(2 * (A1 - L * self.off), L * L) - 1

    def moments(self, A):
        """exact m_k = sum over the roots of R of (-z)^k, k = 1..len(A)."""
        L = self.L
        a = [Fr(x, L) for x in A]
        pw = []
        for k in range(1, len(a) + 1):
            s = (-1) ** (k - 1) * k * a[k - 1]
            for i in range(1, k):
                s += (-1) ** (i - 1) * a[i - 1] * pw[k - i - 1]
            pw.append(s)
        return [pk - sum(2 * cosk(k, j) for j in self.J) for k, pk in enumerate(pw, 1)]


# ---------------------------------------------------------------- integer unknowns
def _cands(xstar, par):
    """admissible integers that can maximise a function increasing up to x* and decreasing after."""
    first = 1 if par == 1 else 2
    lo = (xstar.lo >> S) - 2
    hi = -((-xstar.hi) >> S) + 2
    out = [x for x in range(max(first, lo), hi + 1) if x % 2 == par]
    return out or [first]


def _sup_pole(lam, c, par):
    """upper bound for sup over integers X of parity par of  -lam log X - c/X  (c > 0 interval)."""
    if lam == 0:
        return Iv(0, 0)
    best = None
    for X in _cands(c / lam, par):
        val = -(ln(X) * lam) - c / X
        best = val if best is None else imax(best, val)
    return best


def _sup_strip_ident(lam, c, par):
    """sup over integers X of parity par and real nu >= 1 of  -lam log X + 2 log nu - c nu / X."""
    assert lam >= 2
    best = None
    for X in _cands(c / lam, par):
        a = -(c / X)                               # nu = 1
        u = iv(2 * X) / c                          # 2X/c, optimal nu when >= 1
        if u.hi > ONE:
            hi = Iv(max(u.lo, ONE), u.hi)
            a = imax(a, ln_iv(hi) * 2 - 2)
        val = -(ln(X) * lam) + a
        best = val if best is None else imax(best, val)
    return best


def xsup(cell, variant, tau, lam):
    """upper bound (integer over 2^-S) of the supremum over the integer unknowns."""
    J = cell.J
    ident = variant != 'old'
    circ = variant == 'circ'
    best = None
    for parE in ((0,) if (cell.B0 and 2 not in J) else (0, 1)):
        q0even = parE == 0 or 2 in J
        totE = Iv(0, 0)
        for j in (0, 2, 4):
            l = lam[j]
            first = 1 if parE == 1 else 2
            if j in (0, 4) and cell.take[j]:
                pi = 1
                if (cell.case == 'B1' and j == 0 and q0even) or (cell.case == 'A0' and j == 4 and q0even):
                    pi = 2
                totE = totE + _sup_pole(l, cell.alpha[j] * (tau * pi), parE)
            elif j in (0, 4):
                totE = totE - ln(first) * (l + (1 if circ else 0))
            elif j in J:
                totE = totE + (_sup_strip_ident(l, cell.alpha[j] * tau, parE) if ident
                               else _sup_pole(l, cell.alpha[j] * tau, parE))
            else:
                totE = totE - ln(first) * l
        for parO in (0, 1):
            tot = totE
            first = 1 if parO == 1 else 2
            for j in (1, 3):
                l = lam[j]
                if j in J:
                    tot = tot + (_sup_strip_ident(l, cell.alpha[j] * tau, parO) if ident
                                 else _sup_pole(l, cell.alpha[j] * tau, parO))
                else:
                    tot = tot - ln(first) * l
            best = tot.hi if best is None else max(best, tot.hi)
    return Iv(best, best)


# ---------------------------------------------------------------- the bound
class Witness:
    """Everything that does not depend on the prefix, for one (cell, variant, M, tau, lam, P)."""

    def __init__(self, cell, variant, M, tau, lam, Ps):
        assert variant in ('old', 'circ', 'disc')
        tau = Fr(tau)
        lam = [Fr(x) for x in lam]
        Ps = [[Fr(c) for c in P] for P in Ps]
        assert tau > 0 and len(lam) == 5 and all(x >= 0 for x in lam)
        ident = variant != 'old'
        disc = variant == 'disc'
        if ident:
            assert all(lam[j] >= 2 for j in cell.J), 'identity variants need lam >= 2 on stripped orbits'
        self.cell, self.variant, self.M, self.tau = cell, variant, M, tau
        p, v, w = kernel(M)
        self.w = w
        K = self.K = M - 2
        N, L = cell.N, cell.L
        eps = [Fr(x) for x in cell.r]
        if ident:
            eps[0] = Fr(2 * cell.dl - 1)
            eps[4] = Fr(2 * cell.e - 1)
            if disc:
                eps[0] += 1
                eps[4] += 1
        q = [(max(eps[j], Fr(0)) + lam[j]) / 2 for j in range(5)]
        T = N + sum(q)
        Sq = sum(q[j] * q[j] / SIZE[j] for j in range(5))
        c = p * (T * T) - v * (N + Sq)
        for i in range(5):
            for j in range(5):
                if q[i] and q[j]:
                    c = c - cell.I[i][j] * (q[i] * q[j])
        Lexp = cell.deg + N + sum(lam)
        if ident:
            if not cell.e:
                c = c - (ln(cell.k4) - ln(2) * cell.B0)
            if not cell.dl:
                c = c - (ln(cell.k0) - ln(2) * cell.B0)
            if disc:
                Lexp -= (1 - cell.dl) + (1 - cell.e)
        c = c + ln(L) * Lexp - (ln(tau) + 1) * N
        c = c + xsup(cell, variant, tau, lam)
        # squares: sum over roots of sum_i |P_i(-z)|^2 = N R_0 + 2 sum_k R_k m_k  >= 0
        R = [Fr(0)] * (K + 1)
        for P in Ps:
            assert len(P) - 1 <= K, 'degree of P exceeds M-2'
            for k in range(len(P)):
                R[k] += sum(P[i] * P[i + k] for i in range(len(P) - k))
        c = c + N * R[0]
        lin = [iv(2 * R[k]) for k in range(K + 1)]
        if disc:
            c = c - p * N
            half = K // 2
            for k in range(1, half + 1):
                lin[2 * k] = lin[2 * k] + w[k]
            for k in range(half + 1, K + 1):       # m_{2k} <= N, w_k > 0
                c = c + w[k] * N
        self.lin = lin
        self.s = [sum(q[j] * cosk(k, j) for j in range(5)) for k in range(K + 1)]
        self.const = c
        self._free = {}

    def free(self, n):
        """sum over the unknown moments k = n+1..K of sup_m [-w_k (m+s_k)^2 + lin_k m]."""
        if n not in self._free:
            tot = Iv(0, 0)
            for k in range(n + 1, self.K + 1):
                tot = tot + self.lin[k].sqr() / (self.w[k] * 4) - self.lin[k] * self.s[k]
            self._free[n] = tot
        return self._free[n]

    def upper(self, A):
        """proved upper bound for the prefix A = (A_1..A_n), n >= 1."""
        cell = self.cell
        n = len(A)
        assert 1 <= n <= self.K
        mom = cell.moments(A)
        val = self.const + self.free(n) + self.tau * cell.F(A[0])
        for k in range(1, n + 1):
            m = mom[k - 1]
            val = val - self.w[k] * ((m + self.s[k]) ** 2) + self.lin[k] * m
        return val.upper()


def slope(W, A):
    """enclosure of d(bound)/d(A_n) at the prefix A = (A_1..A_n).  The bound is a concave quadratic
    in A_n (coefficient -w_n n^2/L^2 < 0), because m_n = (-1)^(n-1) n A_n / L + (terms in A_1..A_{n-1})."""
    cell = W.cell
    n = len(A)
    m = cell.moments(A)[n - 1]
    dm = Fr((-1) ** (n - 1) * n, cell.L)
    d = (W.lin[n] - W.w[n] * (2 * (m + W.s[n]))) * dm
    if n == 1:
        d = d + W.tau * Fr(2, cell.L * cell.L)
    return d


def witness_from(cert, cell):
    den = cert.get('Pden', 1)                      # optional common denominator of the entries of P
    return Witness(cell, cert['variant'], cert['M'], Fr(cert['tau']), [Fr(x) for x in cert['lam']],
                   [[Fr(c) / den for c in P] for P in cert['P']])


def check(cert):
    cell = Cell(cert['t'], cert['case'], cert['L'], cert['mask'], cert.get('k', 2))
    W = witness_from(cert, cell)
    prefix = list(cert.get('prefix', []))
    a, b = cert['range']                # null = unbounded on that side
    if a is None and b is None:
        return False, None, 0.0
    if a is None:                       # all A_n <= b: negative at b and non-decreasing there
        if slope(W, prefix + [b]).lo < 0:
            return False, b, 0.0
        a = b
    elif b is None:                     # all A_n >= a: negative at a and non-increasing there
        if slope(W, prefix + [a]).hi > 0:
            return False, a, 0.0
        b = a
    worst = None
    for An in range(a, b + 1):
        ub = W.upper(prefix + [An])
        if ub >= 0:
            return False, An, float(ub)
        worst = ub if worst is None else max(worst, ub)
    return True, None, float(worst)


class Cover:
    """union of integer ranges, possibly unbounded"""

    def __init__(self):
        self.iv = []

    def add(self, a, b):
        self.iv.append((float('-inf') if a is None else a, float('inf') if b is None else b))

    def gaps(self, lo=None, hi=None):
        """integers of [lo, hi] (None = unbounded) not covered; None if infinitely many are missing."""
        cur = float('-inf') if lo is None else lo
        end = float('inf') if hi is None else hi
        out = []
        for a, b in sorted(self.iv):
            if a > cur:
                if cur == float('-inf') or a == float('inf'):
                    return None
                out.extend(range(int(cur), int(min(a - 1, end)) + 1))
            cur = max(cur, b + 1)
            if cur > end:
                break
        if cur != float('inf') and cur <= end:
            if end == float('inf') or cur == float('-inf'):
                return None
            out.extend(range(int(cur), int(end) + 1))
        return out


def main(paths):
    from collections import defaultdict
    cover = defaultdict(Cover)
    ok = bad = 0
    worst = -1e9
    lines = []
    for path in paths:
        with open(path) as f:
            lines.extend(f)
    for line in lines:
        if not line.strip():
            continue
        cert = json.loads(line)
        good, where, ub = check(cert)
        if good:
            ok += 1
            worst = max(worst, ub)
            key = (cert['t'], cert['case'], cert['L'], cert['mask'])
            cover[key + (tuple(cert.get('prefix', [])),)].add(*cert['range'])
        else:
            bad += 1
            print('FAILED', cert['case'], cert['L'], cert['mask'], cert.get('prefix'), cert['range'], 'at', where, ub)
    print('certificates passed: %d, failed: %d, least negative proved bound: %.6f' % (ok, bad, worst))
    # Walk each (t, case, L, mask) tree from the root: the nodes that are not excluded and have no
    # certified children list are the OPEN prefixes (what is left of the search).
    cells = sorted({k[:4] for k in cover})
    report = defaultdict(dict)
    for key in cells:
        t, case, L, mask = key
        c = Cell(t, case, L, mask)
        open_nodes = []
        stack = [()]
        expanded = defaultdict(int)
        while stack:
            prefix = stack.pop()
            if key + (prefix,) not in cover:
                open_nodes.append(prefix)
                continue
            gaps = cover[key + (prefix,)].gaps(c.lo, c.hi) if not prefix else cover[key + (prefix,)].gaps()
            if gaps is None:
                open_nodes.append(prefix)       # not closed on one side: treat the whole node as open
                continue
            expanded[len(prefix)] += 1
            for a in gaps:
                stack.append(prefix + (a,))
        report[(t, case, L)][mask] = (sorted(open_nodes), dict(expanded))
    for (t, case, L), masks in sorted(report.items()):
        if len(masks) == 8 and all(not m[0] for m in masks.values()):
            print('t=%d %s L=%d: EXCLUDED (all 8 masks)' % (t, case, L))
            continue
        for mask, (open_nodes, expanded) in sorted(masks.items()):
            if not open_nodes:
                print('t=%d %s L=%d mask=%d: excluded' % (t, case, L, mask))
            else:
                by = defaultdict(int)
                for p in open_nodes:
                    by[len(p)] += 1
                first = [p[0] for p in open_nodes if p]
                print('t=%d %s L=%d mask=%d: open prefixes by length %s; A_1 in %s' % (
                    t, case, L, mask, dict(sorted(by.items())),
                    ('%d..%d' % (min(first), max(first))) if first else 'whole range'))
        if len(masks) < 8:
            print('t=%d %s L=%d: masks without any certificate: %s' % (
                t, case, L, sorted(set(range(8)) - set(masks))))
    return bad == 0


if __name__ == '__main__':
    sys.exit(0 if main(sys.argv[1:]) else 1)
