#!/usr/bin/env python3
"""certify2.py - exact checker for the root-coordinate certificates of DERIVATION2.md.

Standard library only.  Rationals are exact (fractions.Fraction); the only transcendental
quantity is the logarithm of a positive rational, enclosed by an outward-rounded atanh series
with a rigorous remainder (192-bit fixed point).  Floating point is never used for a decision.

    python certify2.py FILE.jsonl[.gz] [FILE.jsonl[.gz] ...]

Record types (one JSON object per line):
  leaf   a witness: pattern + multipliers + rational point; proves that no Pisot unit of the
         stated (t, case, L, mask, parity class) lies in the pattern for A_1 in "range"
  split  declares how a pattern is subdivided; the checker enumerates the children itself
  claim  "(t, case, L, mask) has no Pisot unit for A_1 in range"; the checker verifies that the
         leaves cover every parity class and every pattern, for every integer A_1 in the range

  leaf2  level 2: as leaf, for one A_1 ("range": [a, a]) and a range "a2" of A_2; two more multipliers
         mu2, sg2 for the second moment of the roots of Q (DERIVATION2 section 13)
  claim2 "(t, case, L, mask) has no Pisot unit with this A1 and A_2 in range"
  qleaf / qsplit / qclaim   the same three for a known Q (leaf mode)

Exit status 0 only if every leaf passes and every claim is covered.  Everything else is loud.
"""
import codecs
import json
import sys
import zlib
from fractions import Fraction as Fr
from math import gcd

if not __debug__:
    raise RuntimeError('certify2 requires assertions enabled (omit -O and -OO)')

S = 192
ONE = 1 << S
CASES = {'A0': (1, 0), 'A1': (1, 1), 'B0': (0, 0), 'B1': (0, 1)}      # (e, delta)
TRACE_K = 2                                                           # P = z^d + 2 z^(d-1) + ...

# Auxiliary monic integer polynomials q (descending coefficients).  Soundness needs only: q is monic
# with integer coefficients, irreducible, and all its roots are real, simple and inside (0, 4) - all
# three are verified exactly when this file is loaded (_isolate).  (They are the minimal polynomials of 2 + 2cos(2 pi k/m).)
GROUPS = {'c5': (1, -3, 1), 'c8': (1, -4, 2), 'c10': (1, -5, 5), 'c12': (1, -4, 1),
          'c7': (1, -5, 6, -1), 'c9': (1, -6, 9, -1),
          'c15': (1, -9, 26, -24, 1), 'c16': (1, -8, 20, -16, 2), 'c20': (1, -8, 19, -12, 1),
          'c24': (1, -8, 20, -16, 1), 'c30': (1, -7, 14, -8, 1),
          'c11': (1, -9, 28, -35, 15, -1), 'c13': (1, -11, 45, -84, 70, -21, 1)}
LEAF_GROUPS = tuple(sorted(GROUPS))       # leaf mode (Q known) uses exactly these thirteen, also after the table grows
# Added after the first certificate batches; available in root mode only (same three properties, same verification).
GROUPS.update({'c14': (1, -7, 14, -7), 'c18': (1, -6, 9, -3),
               'c22': (1, -11, 44, -77, 55, -11),
               'c21': (1, -13, 64, -146, 148, -48, 1), 'c26': (1, -13, 65, -156, 182, -91, 13),
               'c28': (1, -12, 53, -104, 86, -24, 1), 'c36': (1, -12, 54, -112, 105, -36, 1),
               'c42': (1, -11, 44, -78, 60, -16, 1),
               'c17': (1, -15, 91, -286, 495, -462, 210, -36, 1),
               'c19': (1, -17, 120, -455, 1001, -1287, 924, -330, 45, -1)})


# ----------------------------------------------------------------------------- logarithms
def _series(y, up):
    """bound on 2*atanh(y/2^S), 0 <= y <= 2^S/3 + 1: lower bound if not up, upper bound if up."""
    assert 0 <= y and 3 * y <= ONE + 3
    y2 = -((-(y * y)) >> S) if up else (y * y) >> S
    term, tot, i = y, 0, 0
    while True:
        tot += -((-term) // (2 * i + 1)) if up else term // (2 * i + 1)
        i += 1
        term = -((-(term * y2)) >> S) if up else (term * y2) >> S
        if term <= 2 and i > 3:
            break
        assert i < 500
    if up:      # sum_{j>=i} y^(2j+1)/(2j+1) <= y^(2i+1)/(1-y^2) <= term * 8/7   (y^2 <= 1/8)
        tot += -((-(term * 8)) // 7) + 1
    return 2 * tot


_LN2 = (_series(ONE // 3, False), _series(-((-ONE) // 3), True))      # ln 2 = 2 atanh(1/3)


def ln_bounds(x):
    """(lo, hi) integers with lo/2^S <= ln(x) <= hi/2^S for a positive rational x."""
    x = Fr(x)
    n, d = x.numerator, x.denominator
    assert n > 0
    k = n.bit_length() - d.bit_length()
    nn, dd = (n, d << k) if k >= 0 else (n << (-k), d)
    if nn < dd:
        nn <<= 1
        k -= 1
    assert dd <= nn < 2 * dd
    a, b = nn - dd, nn + dd
    lo = _series((a << S) // b, False)
    hi = _series(-((-(a << S)) // b), True)
    if k > 0:
        lo += k * _LN2[0]
        hi += k * _LN2[1]
    elif k < 0:
        lo += k * _LN2[1]
        hi += k * _LN2[0]
    return lo, hi


# ----------------------------------------------------------------------------- polynomials, points
def pev(q, x):
    r = 0
    for c in q:
        r = r * x + c
    return r


def pder(q):
    n = len(q) - 1
    return tuple(c * (n - i) for i, c in enumerate(q[:-1]))


def resultant(a, b):
    """exact resultant of two integer polynomials (descending coefficients), by the Sylvester matrix"""
    m, n = len(a) - 1, len(b) - 1
    N = m + n
    M = [[Fr(0)] * N for _ in range(N)]
    for i in range(n):
        for j, c in enumerate(a):
            M[i][i + j] = Fr(c)
    for i in range(m):
        for j, c in enumerate(b):
            M[n + i][i + j] = Fr(c)
    det = Fr(1)
    for c in range(N):
        piv = next((r for r in range(c, N) if M[r][c] != 0), None)
        if piv is None:
            return Fr(0)
        if piv != c:
            M[c], M[piv] = M[piv], M[c]
            det = -det
        det *= M[c][c]
        for r in range(c + 1, N):
            f = M[r][c] / M[c][c]
            if f:
                for k in range(c, N):
                    M[r][k] -= f * M[c][k]
    return det


def pdivexact(a, b):
    """a / b for integer polynomials with b monic; returns None unless the division is exact"""
    a = list(a)
    out = []
    while len(a) >= len(b):
        c = a[0]
        out.append(c)
        for i in range(len(b)):
            a[i] -= c * b[i]
        a.pop(0)
    return tuple(out) if not any(a) else None


def _sturm(p):
    ch = [[Fr(c) for c in p], [Fr(c) for c in pder(p)]]
    while len(ch[-1]) > 1:
        a, b = list(ch[-2]), ch[-1]
        while len(a) >= len(b):
            f = a[0] / b[0]
            for i in range(len(b)):
                a[i] -= f * b[i]
            a.pop(0)
        while a and a[0] == 0:
            a.pop(0)
        if not a:
            break
        ch.append([-c for c in a])
    return ch


def _changes(ch, x):
    sg = [v for v in (pev(q, x) for q in ch) if v != 0]
    return sum(1 for a, b in zip(sg, sg[1:]) if (a > 0) != (b > 0))


_ISO = {}


def isolate_roots(U, width=Fr(1, 1 << 60)):
    """disjoint rational enclosures of the roots of U; asserts that U has deg U simple roots in (0, 4).
    Sturm counts separate the roots; once an interval holds exactly one root (and U is non-zero at both
    ends) it is narrowed by the sign of U alone."""
    U = tuple(U)
    if (U, width) in _ISO:
        return _ISO[(U, width)]
    n = len(U) - 1
    out = []
    if n > 0:
        ch = _sturm(U)
        assert len(ch[-1]) == 1, 'repeated root'
        assert pev(U, 0) != 0 and pev(U, 4) != 0
        c0, c4 = _changes(ch, Fr(0)), _changes(ch, Fr(4))
        assert c0 - c4 == n, 'not all roots are real and inside (0, 4)'
        stack = [(Fr(0), Fr(4), c0, c4)]
        while stack:
            a, b, ca, cb = stack.pop()
            if ca == cb:
                continue
            if ca - cb == 1:
                sa = pev(U, a) > 0
                assert (pev(U, b) > 0) != sa
                while b - a > width:
                    mid = (a + b) / 2
                    v = pev(U, mid)
                    if v == 0:               # a rational root: keep it strictly inside
                        a, b = mid - (mid - a) / 3, mid + (b - mid) / 3
                        while pev(U, a) == 0 or pev(U, b) == 0:
                            a, b = (a + mid) / 2, (b + mid) / 2
                        assert (pev(U, a) > 0) == sa and (pev(U, b) > 0) != sa
                        if b - a <= width:
                            break
                        continue
                    if (v > 0) == sa:
                        a = mid
                    else:
                        b = mid
                out.append((a, b))
                continue
            mid = (a + b) / 2
            while pev(U, mid) == 0:          # a rational root: move off it
                mid += (b - mid) / 3
            cm = _changes(ch, mid)
            stack.append((a, mid, ca, cm))
            stack.append((mid, b, cm, cb))
        out.sort()
        assert len(out) == n and all(x[1] < y[0] for x, y in zip(out, out[1:]))
    if len(_ISO) > 4096:
        _ISO.clear()
    _ISO[(U, width)] = out
    return out


def _isolate(q):
    """rational enclosures (width 2^-90) of the roots of q.  Asserts: q is monic with integer coefficients,
    all its roots are real, simple and inside (0, 4), and q is irreducible over Q.
    Irreducibility: a proper factor would be prod_{i in S} (y - r_i) with integer coefficients for some
    proper subset S of the roots; for every S some elementary symmetric function of the enclosures
    contains no integer."""
    from itertools import combinations
    assert q[0] == 1 and all(isinstance(c, int) for c in q) and len(q) - 1 >= 2
    enc = isolate_roots(q, Fr(1, 1 << 90))
    n = len(enc)

    def esym(vals):
        e = [Fr(1)] + [Fr(0)] * len(vals)
        for v in vals:
            for j in range(len(vals), 0, -1):
                e[j] += v * e[j - 1]
        return e[1:]
    for k in range(1, n // 2 + 1):
        for S in combinations(range(n), k):
            lo, hi = esym([enc[i][0] for i in S]), esym([enc[i][1] for i in S])     # roots are positive
            assert any(-((-a.numerator) // a.denominator) > b.numerator // b.denominator for a, b in zip(lo, hi)), 'reducible'
    return enc


class _Points(dict):
    """point id -> rational enclosure.  Besides the sites s0..s4 and the roots of the auxiliary polynomials
    there are rational cut points 'rN/D' (N/D in lowest terms, D >= 2, 0 < N/D < 4), created on first use.
    By the rational root theorem N/D is a root of Q only if D divides L; Pat and children() require
    L % D != 0 for every rational cut."""

    def _rat(self, p):
        if not (isinstance(p, str) and p[:1] == 'r' and '/' in p):
            return None
        try:
            n, d = (int(z) for z in p[1:].split('/'))
        except ValueError:
            return None
        if d < 2 or n <= 0 or n >= 4 * d or gcd(n, d) != 1 or p != 'r%d/%d' % (n, d):
            return None
        v = Fr(n, d)
        if any(lo <= v <= hi for q, (lo, hi) in dict.items(self) if q[:1] != 'r'):
            return None                      # not separated from a table point
        return v

    def __missing__(self, p):
        v = self._rat(p)
        if v is None:
            raise KeyError(p)
        dict.__setitem__(self, p, (v, v))
        return (v, v)

    def __contains__(self, p):
        return dict.__contains__(self, p) or self._rat(p) is not None


def rat_den(p):
    """the denominator D of a rational cut point 'rN/D', None for every other point id"""
    return int(p.split('/')[1]) if (isinstance(p, str) and p[:1] == 'r' and p in PT) else None


PT = _Points(('s%d' % j, (Fr(j), Fr(j))) for j in range(5))       # point id -> rational enclosure
GPTS = {}
for _g, _q in GROUPS.items():
    GPTS[_g] = ['%s.%d' % (_g, i) for i in range(len(_q) - 1)]
    for _i, _enc in enumerate(_isolate(_q)):
        PT['%s.%d' % (_g, _i)] = _enc
_ids = sorted(PT, key=lambda p: PT[p][0])
assert all(PT[a][1] < PT[b][0] for a, b in zip(_ids, _ids[1:])), 'points are not separated'


class _Rank:
    """RANK[p] < RANK[q] iff the point p lies below q (the enclosures are pairwise disjoint)"""

    def __getitem__(self, p):
        return PT[p][0]


RANK = _Rank()


def group_of(pid):
    return pid.split('.')[0] if '.' in pid else None


def sum_points(ids, side):
    """rational bound (side 0: lower, side 1: upper) for the sum of the points in the list ids;
    a complete set of roots of one q_g is replaced by its exact sum, minus the second coefficient"""
    cnt = {}
    for p in ids:
        cnt[p] = cnt.get(p, 0) + 1
    tot = Fr(0)
    for g in GROUPS:
        k = min(cnt.get(p, 0) for p in GPTS[g])
        if k:
            tot += k * -Fr(GROUPS[g][1])
            for p in GPTS[g]:
                cnt[p] -= k
    return tot + sum(c * PT[p][side] for p, c in cnt.items())


# ----------------------------------------------------------------------------- arithmetic rules
def integer(v):
    if type(v) is not int:       # bool is an int subclass
        raise ValueError('expected integer')
    return v


def sites_of(mask):
    if not 0 <= integer(mask) < 8:
        raise ValueError('invalid mask')
    return [j for j in (1, 2, 3) if (mask >> (j - 1)) & 1]


# Residue states (DERIVATION2 section 14).  U(3) = U(0) and U(4) = U(1) modulo 3 for every integer polynomial U.
# The state 'ij' of the pair (a, b) says |U(a)| = i and |U(b)| = j modulo 3.  It is kept in the same dictionary
# as the states of the auxiliary polynomials, under the names 'm3a' (sites 0, 3) and 'm3b' (sites 1, 4).
# The pair (0, 4) is used in the same way modulo 4, under the name 'm4':  U(4) = U(0) modulo 4.
M3PAIRS = {'m3a': (0, 3), 'm3b': (1, 4), 'm4': (0, 4)}
M3MOD = {'m3a': 3, 'm3b': 3, 'm4': 4}


def m3_ok(key, st):
    return isinstance(st, str) and len(st) == 2 and st.isdigit() and int(st[0]) < M3MOD[key] and int(st[1]) < M3MOD[key]


def rules(case, mask, gst, cls):
    """Lower bounds forced by integrality and the parity link (DERIVATION2 sections 4-5).

    U = Q / (prod_{j in J} (y - j) * prod_{g in state 'q'} q_g)  is an integer polynomial.
    cls = (parE, parO): parity (1 = odd) of U(j) at the even sites 0,2,4 and at the odd sites 1,3.
    Returns (xmin, wmin, xg, wg):
        |U(j)| >= xmin[j] (j = 0..4)          |W~(j)| >= wmin[j]      (sites listed only)
        |Res(U, q_g)| >= xg[g]                 |Res(W~, q_g)| >= wg[g] (groups listed only)
    or None when the class cannot occur."""
    e, dl = CASES[case]
    J = sites_of(mask)
    parE, parO = cls
    assert parE in (0, 1) and parO in (0, 1)
    qs = [g for g, st in gst.items() if st == 'q']
    for key in M3PAIRS:
        assert key not in gst or m3_ok(key, gst[key]), 'bad residue state'
    cof = {j: all((j - jj) % 2 for jj in J) and all(pev(GROUPS[g], j) % 2 for g in qs) for j in range(5)}
    if case == 'B0' and parE == 1 and cof[0]:
        return None                          # Q(0) is even in case B0 (Q = y W~ mod 2)
    xmin = {j: (1 if (parE if j % 2 == 0 else parO) else 2) for j in range(5)}
    conds = {}                               # residue states 'ij': |U(a)| = i, |U(b)| = j (mod 3 or 4), section 14
    for key, (a, b) in M3PAIRS.items():
        if key in gst:
            conds.setdefault(a, []).append((M3MOD[key], int(gst[key][0])))
            conds.setdefault(b, []).append((M3MOD[key], int(gst[key][1])))
    for site, cd in conds.items():
        # the least positive integer with the parity of the class and these residues (period at most 24)
        ok = [m for m in range(1, 25) if m % 2 == xmin[site] % 2 and all(m % M == r for M, r in cd)]
        if not ok:
            return None                      # e.g. an odd class with |U| = 0 or 2 modulo 4: cannot occur
        xmin[site] = ok[0]
    qodd = {j: (None if j in J else bool(parE if j % 2 == 0 else parO) and cof[j]) for j in range(5)}
    wmin = {}
    for j in J:                              # W~(j) is a non-zero integer at a root of Q~; even except B0, j = 2
        wmin[j] = 1 if (case == 'B0' and j == 2) else 2
    if dl:                                   # pole at y = 0:  |W~(0)| = 2|P(-1)| (A1), |P(-1)| (B1)
        wmin[0] = 2 if case == 'A1' else (1 if qodd[0] else 2)
    if e:                                    # pole at y = 4:  |W~(4)| = 2|P(1)| (A1), |P(1)| (A0)
        wmin[4] = 2 if case == 'A1' else (1 if qodd[4] else 2)
    for j in (1, 3):                         # W~(j) = Q(j) mod 2 at odd j
        if qodd[j]:
            wmin[j] = 1
    if case in ('A0', 'B1'):                 # W~(j) = Q(j) mod 2 at even j in these two cases
        for j in (0, 2, 4):
            if j not in wmin and qodd[j]:
                wmin[j] = 1
    xg, wg = {}, {}
    for g, st in gst.items():
        if g in M3PAIRS:
            continue
        assert g in GROUPS and st in ('n', 'q', 'w')
        if st != 'q':
            xg[g] = 1                        # q_g does not divide U: a non-zero integer
        if st != 'w':
            wg[g] = 1                        # q_g does not divide W~: a non-zero integer
    return xmin, wmin, xg, wg


def classes(case, mask):
    return [c for c in ((1, 1), (1, 0), (0, 1), (0, 0))]


def a1_range(t, case, L):
    """admissible first coefficients (DERIVATION section 1): F > 0 and E_1 > 0."""
    e, dl = CASES[case]
    return L * (TRACE_K + e - dl) + (L * L) // 2 + 1, 2 * t * L - 1


def c2_of(t, L, a, b):
    """sum of the squares of the t roots of Q, when H_0 = z^t Q(2 + z + 1/z) = L z^2t + a z^(2t-1) + b z^(2t-2) + ...
    (Q = L y^t + q1 y^(t-1) + q2 y^(t-2) + ...  gives  a = 2tL + q1,  b = L t(2t-1) + (2t-2) q1 + q2)"""
    q1 = a - 2 * t * L
    q2 = b - L * t * (2 * t - 1) - (2 * t - 2) * q1
    return Fr(q1 * q1, L * L) - Fr(2 * q2, L)


def a2_range(t, L, a):
    """all integers b that can be the A_2 of a Q with t roots in (0, 4) and first coefficient a:
    with p1 = sum y_i,  p1^2 / t <= sum y_i^2 < 4 p1."""
    p1 = Fr(2 * t * L - a, L)
    assert p1 > 0
    # c2_of is affine and decreasing in b:  c2_of(b) = c2_of(0) - 2b/L
    c0 = c2_of(t, L, a, 0)
    lo = (c0 - 4 * p1) * L / 2               # c2 < 4 p1   <=>  b > lo
    hi = (c0 - p1 * p1 / t) * L / 2          # c2 >= p1^2/t <=> b <= hi
    b_min, b_max = lo.numerator // lo.denominator + 1, hi.numerator // hi.denominator
    assert c2_of(t, L, a, b_min) < 4 * p1 <= c2_of(t, L, a, b_min - 1)
    assert c2_of(t, L, a, b_max) >= p1 * p1 / t > c2_of(t, L, a, b_max + 1)
    return b_min, b_max


def iv_norm(iv):
    """sorted disjoint integer intervals with the same union"""
    out = []
    for a, b in sorted(iv):
        if a > b:
            continue
        if out and a <= out[-1][1] + 1:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def iv_and(A, B):
    out, i, j = [], 0, 0
    while i < len(A) and j < len(B):
        a, b = max(A[i][0], B[j][0]), min(A[i][1], B[j][1])
        if a <= b:
            out.append((a, b))
        if A[i][1] < B[j][1]:
            i += 1
        else:
            j += 1
    return out


# ----------------------------------------------------------------------------- patterns
class Incomplete(Exception):
    """the pattern does not yet say where the roots forced by a divisibility state lie"""


class Pat:
    """An ordering pattern.  gst: state of each auxiliary polynomial ('n' divides neither Q nor W~,
    'q' divides Q, 'w' divides W~).  cuts: points that separate the roots of Q; counts: free roots
    per interval; wpos[p]: number of roots of W~ below the point p.
    Variables: free roots y_0 < y_1 < ... of Q (indices 0..tf-1), then the free roots of W~."""

    def __init__(self, t, case, L, mask, gst, cuts, counts, wpos):
        e, dl = CASES[case]
        J = sites_of(mask)
        gst = dict(gst)
        cuts, counts = list(cuts), [integer(c) for c in counts]
        wpos = {str(p): integer(v) for p, v in wpos.items()}
        assert all(c in PT and c not in ('s0', 's4') for c in cuts), 'unknown cut point'
        assert all(RANK[a] < RANK[b] for a, b in zip(cuts, cuts[1:])), 'cuts are not sorted'
        assert all('s%d' % j in cuts for j in J), 'a stripped site is not a cut'
        for c in cuts:
            assert (c in ('s1', 's2', 's3') or group_of(c) in gst
                    or (rat_den(c) is not None and L % rat_den(c) != 0)), 'cut at a point where Q may vanish'
        self.impossible = False
        strip = ['s%d' % j for j in J]
        wfix = []
        for g, st in sorted(gst.items()):
            if g in M3PAIRS:
                assert m3_ok(g, st)
                continue
            assert g in GROUPS and st in ('n', 'q', 'w')
            if st in ('q', 'w'):
                if not all(p in cuts for p in GPTS[g]):
                    raise Incomplete(next(p for p in GPTS[g] if p not in cuts))
                (strip if st == 'q' else wfix).extend(GPTS[g])
        tf = self.tf = t - len(strip)
        assert tf >= 0 and len(counts) == len(cuts) + 1 and min(counts) >= 0 and sum(counts) == tf, 'bad counts'
        assert L >= 1 and t >= 1
        self.t, self.case, self.L, self.mask, self.e, self.dl, self.J, self.gst = t, case, L, mask, e, dl, J, gst
        self.cuts, self.counts, self.wpos, self.strip = cuts, counts, wpos, strip
        m = self.m = t + e + dl
        edges = ['s0'] + cuts + ['s4']
        self.eidx = {p: i for i, p in enumerate(edges)}
        ent, ybox, yint = [], [], []         # ent: sorted roots of Q~ = y^dl (y-4)^e Q
        if dl:
            ent.append(('c', 's0'))
        for a, c in enumerate(counts):
            for _ in range(c):
                ent.append(('y', len(ybox)))
                ybox.append((PT[edges[a]][0], PT[edges[a + 1]][1]))
                yint.append(a)
            if a < len(cuts) and cuts[a] in strip:
                ent.append(('c', cuts[a]))
        if e:
            ent.append(('c', 's4'))
        assert len(ent) == m and len(ybox) == tf
        self.ent, self.ybox, self.yint = ent, ybox, yint
        self.rootpos = {val: p for p, (k, val) in enumerate(ent) if k == 'c'}
        # roots of W~: slot k lies between ent[k] and ent[k+1]; a root fixed at a point p occupies a slot
        vent = [None] * m
        for p in wfix:
            nq = self.below(p)
            if nq == 0 or vent[nq - 1] is not None:
                self.impossible = True
                continue
            vent[nq - 1] = ('c', p)
        nv = 0
        for k in range(m):
            if vent[k] is None:
                vent[k] = ('x', tf + nv)
                nv += 1
        self.vent, self.nvv, self.n = vent, nv, tf + nv
        self.cslot = {val: k for k, (kind, val) in enumerate(vent) if kind == 'c'}
        for p, v in wpos.items():
            assert p in self.cuts or p == 's4', 'W position at a point that is not a cut'
            assert p not in self.rootpos and p not in self.cslot, 'W position at a root'
            nq = self.below(p)
            assert v in (nq - 1, nq) and 0 <= v <= m, 'W position contradicts interlacing'
            if v not in self.wopts(p):
                self.impossible = True       # contradicts a root of W~ fixed by a divisibility state
        # boxes
        entlo = [(PT[val][0] if k == 'c' else ybox[val][0]) for k, val in ent]
        enthi = [(PT[val][1] if k == 'c' else ybox[val][1]) for k, val in ent]
        vlo = [entlo[k] for k in range(m)]
        vhi = [enthi[k + 1] for k in range(m - 1)] + [None]
        for p, v in wpos.items():
            for k in range(m):
                if k < v:
                    vhi[k] = PT[p][1] if vhi[k] is None else min(vhi[k], PT[p][1])
                else:
                    vlo[k] = max(vlo[k], PT[p][0])
        for k, (kind, val) in enumerate(vent):
            if kind == 'c':
                vlo[k], vhi[k] = PT[val]
        self.cv = Fr(2 * t - TRACE_K + 3 * e + dl) - Fr(L, 2)          # sum of all roots of W~
        cap = self.cv - sum(vlo[:m - 1])
        if vent[m - 1][0] == 'x':
            vhi[m - 1] = cap if vhi[m - 1] is None else min(vhi[m - 1], cap)
        self.vlo, self.vhi = vlo, vhi
        sumroots = lambda g: -Fr(GROUPS[g][1])
        self.b1 = Fr(2 * t - sum(J)) - sum(sumroots(g) for g, st in gst.items() if st == 'q')
        self.cvf = self.cv - sum(sumroots(g) for g, st in gst.items() if st == 'w')
        self.box = list(ybox) + [(vlo[k], vhi[k]) for k in range(m) if vent[k][0] == 'x']

    def below(self, p):
        """number of roots of Q~ strictly below the point p (a cut, s0 or s4)"""
        ip = self.eidx[p]
        return sum(1 for k, val in self.ent if (RANK[val] < RANK[p] if k == 'c' else self.yint[val] < ip))

    def wopts(self, p):
        """possible numbers of roots of W~ below a point p that is a root of neither Q~ nor W~"""
        assert p not in self.rootpos and p not in self.cslot
        nq = self.below(p)
        if nq == 0:
            return [0]
        kind, val = self.vent[nq - 1]
        if kind == 'c':
            return [nq - 1 + (1 if RANK[val] < RANK[p] else 0)]
        return [nq - 1, nq]

    def vside(self, k, p):
        """+1 if the root of W~ in slot k lies above the point p, -1 if below, None if not determined"""
        if p in self.rootpos:
            return 1 if k >= self.rootpos[p] else -1
        if p == 's0':
            return 1
        if p not in self.eidx:
            return None
        opts = self.wopts(p)
        nv = opts[0] if len(opts) == 1 else self.wpos.get(p)
        if nv is None:
            nq = self.below(p)
            return 1 if k >= nq else (-1 if k <= nq - 2 else None)
        return 1 if k >= nv else -1

    def empty(self, A1):
        """True if the open cell cannot meet the two linear equalities (box sums only)."""
        if self.impossible:
            return True
        c1 = self.b1 - Fr(A1, self.L)
        if self.tf == 0:
            if c1 != 0:
                return True
        else:
            edges = ['s0'] + self.cuts + ['s4']
            if sum_points([edges[a] for a in self.yint], 0) >= c1 or sum_points([edges[a + 1] for a in self.yint], 1) <= c1:
                return True
        if any(self.vlo[k] >= self.vhi[k] for k in range(self.m) if self.vent[k][0] == 'x'):
            return True
        return sum(self.vlo) >= self.cv

    def chains(self):
        """strict linear inequalities lo < hi that hold in the cell; terms are ('x', variable index)
        or ('p', point id)"""
        tm = lambda en: ('p', en[1]) if en[0] == 'c' else ('x', en[1])
        edges = ['s0'] + self.cuts + ['s4']
        ch = []
        for i, a in enumerate(self.yint):
            ch.append((('p', edges[a]), ('x', i)))
            ch.append((('x', i), ('p', edges[a + 1])))
        for k in range(self.m):
            if self.vent[k][0] == 'x' or self.ent[k][0] == 'y':
                ch.append((tm(self.ent[k]), tm(self.vent[k])))
            if k + 1 < self.m and (self.vent[k][0] == 'x' or self.ent[k + 1][0] == 'y'):
                ch.append((tm(self.vent[k]), tm(self.ent[k + 1])))
        for p, nv in sorted(self.wpos.items()):
            if nv >= 1 and self.vent[nv - 1][0] == 'x':
                ch.append((('x', self.vent[nv - 1][1]), ('p', p)))
            if nv < self.m and self.vent[nv][0] == 'x':
                ch.append((('p', p), ('x', self.vent[nv][1])))
        return ch

    def constraint(self, name, rl):
        """(factor, atoms) with  f = log(factor * prod |atom|) >= 0 for every Pisot unit in the pattern.
        Atoms:  ('d', i, j, c, sign)  is  x_i - x_j  (j not None)  or  x_i - c,  with its sign in the cell;
                ('p', i, g, signs)    is  q_g(x_i) = prod_p (x_i - p),  with the sign of each factor.
        Raises AssertionError if the constraint is not available in this pattern."""
        xmin, wmin, xg, wg = rl
        tf, m, L = self.tf, self.m, self.L
        assert not self.impossible
        atoms = []
        wgroups = sorted(g for g, st in self.gst.items() if st == 'w')
        if name == 'n':                      # n = L^m 2^[B0] prod |y - v| over roots y of Q, v of W~
            fac = Fr(L ** m * (2 if self.case == 'B0' else 1))
            for p0, (k, val) in enumerate(self.ent):
                if k == 'c' and val not in self.strip:
                    continue                 # the poles 0 and 4 of Q~ are not roots of Q
                for kk, (vk, vv) in enumerate(self.vent):
                    if vk != 'x':
                        continue
                    sg = 1 if kk >= p0 else -1
                    if k == 'y':
                        atoms.append(('d', vv, val, None, sg))
                    elif group_of(val) is None:
                        atoms.append(('d', vv, None, PT[val][0], sg))
                    elif val == GPTS[group_of(val)][0]:
                        g = group_of(val)
                        atoms.append(('p', vv, g, tuple(1 if kk >= self.rootpos[p] else -1 for p in GPTS[g])))
                if k == 'y':
                    for g in wgroups:
                        atoms.append(('p', val, g, tuple(1 if self.yint[val] >= self.eidx[p] else -1 for p in GPTS[g])))
                elif group_of(val) is None:
                    for g in wgroups:
                        fac *= abs(pev(GROUPS[g], PT[val][0]))
                elif val == GPTS[group_of(val)][0]:
                    for g in wgroups:
                        fac *= abs(resultant(GROUPS[group_of(val)], GROUPS[g]))
            return fac, atoms
        if name[0] == 'X' and name[1:].isdigit():       # |U(j)| = L prod |y_i - j| >= xmin_j
            j = int(name[1:])
            p = 's%d' % j
            assert 0 <= j <= 4 and p in self.eidx, name + ' needs a cut at the site'
            for i in range(tf):
                atoms.append(('d', i, None, Fr(j), 1 if self.yint[i] >= self.eidx[p] else -1))
            return Fr(L, xmin[j]), atoms
        if name[:2] == 'XG':                 # |Res(U, q_g)| = L^deg prod |q_g(y_i)| >= xg
            g = name[2:]
            assert g in xg, name + ' is not available in this state'
            assert all(p in self.eidx for p in GPTS[g]), name + ' needs cuts at all points of the group'
            for i in range(tf):
                atoms.append(('p', i, g, tuple(1 if self.yint[i] >= self.eidx[p] else -1 for p in GPTS[g])))
            return Fr(L ** len(GPTS[g]), xg[g]), atoms
        if name[0] == 'W' and name[1:].isdigit():       # |W~(j)| = 2 prod |v_k - j| >= wmin_j
            j = int(name[1:])
            p = 's%d' % j
            assert j in wmin, name + ' is not forced in this parity class'
            fac = Fr(2, wmin[j])
            for kk, (vk, vv) in enumerate(self.vent):
                if vk == 'x':
                    sg = self.vside(kk, p)
                    assert sg is not None, name + ' needs the position of the site among the roots of W~'
                    atoms.append(('d', vv, None, Fr(j), sg))
            for g in wgroups:
                fac *= abs(pev(GROUPS[g], j))
            return fac, atoms
        if name[:2] == 'WG':                 # |Res(W~, q_g)| = 2^deg prod |q_g(v_k)| >= wg
            g = name[2:]
            assert g in wg, name + ' is not available in this state'
            fac = Fr(2 ** len(GPTS[g]), wg[g])
            for kk, (vk, vv) in enumerate(self.vent):
                if vk == 'x':
                    sgs = tuple(self.vside(kk, p) for p in GPTS[g])
                    assert None not in sgs, name + ' needs the positions of the group among the roots of W~'
                    atoms.append(('p', vv, g, sgs))
            for g2 in wgroups:
                fac *= abs(resultant(GROUPS[g2], GROUPS[g]))
            return fac, atoms
        raise AssertionError('unknown constraint ' + name)


def make_pat(t, case, L, mask, key):
    return Pat(t, case, L, mask, dict(key[0]), key[1], key[2], dict(key[3]))


def children(t, case, L, mask, key, by):
    """the complete list of sub-patterns of a pattern under a declared split"""
    gst, cuts, counts, wpos = dict(key[0]), list(key[1]), list(key[2]), dict(key[3])
    kind, arg = by[0], str(by[1])
    out = []
    if kind == 'g' and arg in M3PAIRS:       # residues of |U| modulo 3 (or 4) at a pair of sites
        assert arg not in gst, 'bad residue split'
        # free roots between the two sites: below 3 for the pair (0, 3), above 1 for the pair (1, 4), all of
        # them for the pair (0, 4);  U(a) U(b) = L^2 prod (a - y)(b - y) has the sign (-1)^nb, and
        # U(a) = U(b) modulo b - a
        if arg == 'm4':
            nb = sum(counts)
        else:
            site = 's3' if arg == 'm3a' else 's1'
            assert site in cuts, 'the residue split needs the cut at the site'
            a = cuts.index(site)
            nb = sum(counts[:a + 1]) if arg == 'm3a' else sum(counts[a + 1:])
        M = M3MOD[arg]
        for i in range(M):
            g2 = dict(gst)
            g2[arg] = '%d%d' % (i, i if nb % 2 == 0 else (-i) % M)
            out.append((tuple(sorted(g2.items())), key[1], key[2], key[3]))
    elif kind == 'g':                        # q_g divides neither / divides Q / divides W~
        assert arg in GROUPS and arg not in gst, 'bad group split'
        for st in ('n', 'q', 'w'):
            g2 = dict(gst)
            g2[arg] = st
            cn = list(counts)
            if st == 'q':                    # the roots of Q at the points of the group stop being free
                for key3 in M3PAIRS:         # U changes: what was known about its residues is dropped
                    g2.pop(key3, None)
                for p in GPTS[arg]:
                    a = sum(1 for c in cuts if RANK[c] < RANK[p])
                    cn[a] -= 1
                if min(cn) < 0:
                    continue
            out.append((tuple(sorted(g2.items())), key[1], tuple(cn), key[3]))
    elif kind == 'cut':
        assert arg in PT and arg not in cuts and arg not in ('s0', 's4'), 'bad cut'
        assert (arg in ('s1', 's2', 's3') or group_of(arg) in gst
                or (rat_den(arg) is not None and L % rat_den(arg) != 0)), 'bad cut'
        a = sum(1 for c in cuts if RANK[c] < RANK[arg])
        for sp in range(counts[a] + 1):
            out.append((key[0], tuple(cuts[:a] + [arg] + cuts[a:]),
                        tuple(counts[:a] + [sp, counts[a] - sp] + counts[a + 1:]), key[3]))
    else:
        assert kind == 'w' and arg not in wpos, 'bad W split'
        pat = make_pat(t, case, L, mask, key)
        assert arg in pat.cuts or arg == 's4', 'bad W split'
        for nv in pat.wopts(arg):
            w = dict(wpos)
            w[arg] = nv
            out.append((key[0], key[1], key[2], tuple(sorted(w.items()))))
    return out


def qlabels(cls, g):
    """Parity classes that U / q_g can have when U has class cls and q_g divides U (DERIVATION2 section 10).
    U(j) = (U / q_g)(j) * q_g(j), and the parity of an integer polynomial at j depends on j mod 2 only.
    Where q_g(j) is odd the parity is unchanged; where q_g(j) is even, U(j) is even, so a class that says
    "odd" there is impossible, and the parity of (U / q_g)(j) is not determined: both must be covered.
    Returns the list of classes (empty: q_g cannot divide a U of this class)."""
    out = [()]
    for tau in (0, 1):                       # tau = 0: even sites, tau = 1: odd sites
        if pev(GROUPS[g], tau) % 2:
            opts = [cls[tau]]
        elif cls[tau] == 1:
            return []
        else:
            opts = [0, 1]
        out = [o + (x,) for o in out for x in opts]
    return out


def labelled_children(t, case, L, mask, key, by, cls):
    """the sub-patterns of a split, each with the parity class under which it has to be covered"""
    out = []
    for ch in children(t, case, L, mask, key, by):
        if by[0] == 'g' and dict(ch[0])[str(by[1])] == 'q':
            out.extend((ch, c2) for c2 in qlabels(cls, str(by[1])))
        else:
            out.append((ch, cls))
    return out


def initial_keys(t, mask):
    J = sites_of(mask)

    def comp(total, parts):
        if parts == 1:
            yield (total,)
            return
        for a in range(total + 1):
            for rest in comp(total - a, parts - 1):
                yield (a,) + rest
    return [((), tuple('s%d' % j for j in J), c, ()) for c in comp(t - len(J), len(J) + 1)]


# ----------------------------------------------------------------------------- leaf patterns (Q known)
class LeafPat:
    """Q is known: the only variables are the free roots of W~.  Same interface as Pat."""

    def __init__(self, t, case, L, Q, gst, wpos):
        e, dl = CASES[case]
        Q = tuple(integer(c) for c in Q)
        assert len(Q) == t + 1 and Q[0] == L >= 1
        self.t, self.case, self.L, self.e, self.dl, self.Q = t, case, L, e, dl, Q
        J = [j for j in (1, 2, 3) if pev(Q, j) == 0]
        self.J, self.mask = J, sum(1 << (j - 1) for j in J)
        gst = dict(gst)
        U = Q
        for j in J:
            U = pdivexact(U, (1, -j))
        self.qdiv = []
        for g in LEAF_GROUPS:
            V = pdivexact(U, GROUPS[g])
            if V is not None:
                U = V
                self.qdiv.append(g)
        for g, st in gst.items():
            assert g in LEAF_GROUPS and st in ('n', 'q', 'w')
            assert (st == 'q') == (g in self.qdiv), 'state of %s contradicts Q' % g
        self.gst, self.U = gst, U
        self.cls = (pev(U, 0) % 2, pev(U, 1) % 2)
        strip = ['s%d' % j for j in J] + [p for g in self.qdiv if g in gst for p in GPTS[g]]
        assert all(g in gst for g in self.qdiv), 'the state of a divisor of Q must be declared'
        self.strip = strip
        pt = {p: enc for p, enc in PT.items() if p[0] == 's' or group_of(p) in LEAF_GROUPS}
        roots = isolate_roots(U)
        for i, enc in enumerate(roots):
            pt['r%d' % i] = enc
        ids = sorted(pt, key=lambda p: pt[p][0])
        assert all(pt[a][1] < pt[b][0] for a, b in zip(ids, ids[1:])), 'points are not separated'
        self.pt, self.rank = pt, {p: i for i, p in enumerate(ids)}
        ent = (['s0'] if dl else []) + strip + ['r%d' % i for i in range(len(roots))] + (['s4'] if e else [])
        ent.sort(key=lambda p: self.rank[p])
        m = self.m = t + e + dl
        assert len(ent) == m
        self.ent = [('c', p) for p in ent]
        self.rootpos = {p: k for k, p in enumerate(ent)}
        self.qroots = [p for p in ent if p not in ('s0', 's4') or p in strip]
        self.tf, self.impossible = 0, False
        self.wpos = {str(p): integer(v) for p, v in wpos.items()}
        vent = [None] * m
        for g, st in sorted(gst.items()):
            if st == 'w':
                for p in GPTS[g]:
                    nq = self.below(p)
                    if nq == 0 or vent[nq - 1] is not None:
                        self.impossible = True
                        continue
                    vent[nq - 1] = ('c', p)
        nv = 0
        for k in range(m):
            if vent[k] is None:
                vent[k] = ('x', nv)
                nv += 1
        self.vent, self.n, self.nvv = vent, nv, nv
        self.cslot = {val: k for k, (kind, val) in enumerate(vent) if kind == 'c'}
        for p, v in self.wpos.items():
            assert p in PT and p in pt and p not in self.rootpos and p not in self.cslot, 'W position at a root'
            nq = self.below(p)
            assert v in (nq - 1, nq) and 0 <= v <= m, 'W position contradicts interlacing'
            if v not in self.wopts(p):
                self.impossible = True
        vlo = [pt[ent[k]][0] for k in range(m)]
        vhi = [pt[ent[k + 1]][1] for k in range(m - 1)] + [None]
        for p, v in self.wpos.items():
            for k in range(m):
                if k < v:
                    vhi[k] = pt[p][1] if vhi[k] is None else min(vhi[k], pt[p][1])
                else:
                    vlo[k] = max(vlo[k], pt[p][0])
        for k, (kind, val) in enumerate(vent):
            if kind == 'c':
                vlo[k], vhi[k] = pt[val]
        self.cv = Fr(2 * t - TRACE_K + 3 * e + dl) - Fr(L, 2)
        cap = self.cv - sum(vlo[:m - 1])
        if vent[m - 1][0] == 'x':
            vhi[m - 1] = cap if vhi[m - 1] is None else min(vhi[m - 1], cap)
        self.vlo, self.vhi = vlo, vhi
        self.cvf = self.cv - sum(-Fr(GROUPS[g][1]) for g, st in gst.items() if st == 'w')
        self.b1 = Fr(0)
        self.box = [(vlo[k], vhi[k]) for k in range(m) if vent[k][0] == 'x']
        self.slot = [k for k in range(m) if vent[k][0] == 'x']

    def below(self, p):
        return sum(1 for k, val in self.ent if self.rank[val] < self.rank[p])

    def wopts(self, p):
        nq = self.below(p)
        if nq == 0:
            return [0]
        kind, val = self.vent[nq - 1]
        if kind == 'c':
            return [nq - 1 + (1 if self.rank[val] < self.rank[p] else 0)]
        return [nq - 1, nq]

    def vside(self, k, p):
        if p in self.rootpos:
            return 1 if k >= self.rootpos[p] else -1
        if p == 's0':
            return 1
        opts = self.wopts(p)
        nv = opts[0] if len(opts) == 1 else self.wpos.get(p)
        if nv is None:
            nq = self.below(p)
            return 1 if k >= nq else (-1 if k <= nq - 2 else None)
        return 1 if k >= nv else -1

    def empty(self, A1=None):
        if self.impossible:
            return True
        if any(self.vlo[k] >= self.vhi[k] for k in range(self.m) if self.vent[k][0] == 'x'):
            return True
        return sum(self.vlo) >= self.cv

    def chains(self):
        tm = lambda en: ('p', en[1]) if en[0] == 'c' else ('x', en[1])
        ch = []
        for k in range(self.m):
            if self.vent[k][0] == 'x':
                ch.append((tm(self.ent[k]), tm(self.vent[k])))
                if k + 1 < self.m:
                    ch.append((tm(self.vent[k]), tm(self.ent[k + 1])))
        for p, nv in sorted(self.wpos.items()):
            if nv >= 1 and self.vent[nv - 1][0] == 'x':
                ch.append((('x', self.vent[nv - 1][1]), ('p', p)))
            if nv < self.m and self.vent[nv][0] == 'x':
                ch.append((('p', p), ('x', self.vent[nv][1])))
        return ch

    def constraint(self, name, rl):
        """as Pat.constraint; the extra atom ('Q', i, k) is Q(x_i) with x_i in the gap of slot k"""
        xmin, wmin, xg, wg = rl
        assert not self.impossible
        wgroups = sorted(g for g, st in self.gst.items() if st == 'w')
        atoms = []
        if name == 'n':                      # n = 2^[B0] prod_v |Q(v)|   (prod_i |v - y_i| = |Q(v)| / L)
            fac = Fr(2 if self.case == 'B0' else 1)
            for kk, (vk, vv) in enumerate(self.vent):
                if vk == 'x':
                    atoms.append(('Q', vv, kk))
            for g in wgroups:
                fac *= abs(resultant(GROUPS[g], self.Q))
            return fac, atoms
        if name[0] == 'W' and name[1:].isdigit():
            j = int(name[1:])
            p = 's%d' % j
            assert j in wmin, name + ' is not forced in this parity class'
            fac = Fr(2, wmin[j])
            for kk, (vk, vv) in enumerate(self.vent):
                if vk == 'x':
                    sg = self.vside(kk, p)
                    assert sg is not None, name + ' needs the position of the site among the roots of W~'
                    atoms.append(('d', vv, None, Fr(j), sg))
            for g in wgroups:
                fac *= abs(pev(GROUPS[g], j))
            return fac, atoms
        if name[:2] == 'WG':
            g = name[2:]
            assert g in wg, name + ' is not available in this state'
            fac = Fr(2 ** len(GPTS[g]), wg[g])
            for kk, (vk, vv) in enumerate(self.vent):
                if vk == 'x':
                    sgs = tuple(self.vside(kk, p) for p in GPTS[g])
                    assert None not in sgs, name + ' needs the positions of the group among the roots of W~'
                    atoms.append(('p', vv, g, sgs))
            for g2 in wgroups:
                fac *= abs(resultant(GROUPS[g2], GROUPS[g]))
            return fac, atoms
        raise AssertionError('constraint not available at a leaf: ' + name)


def q_divisors(Q):
    """the polynomials of LEAF_GROUPS that divide Q, found as LeafPat finds them (sites 1, 2, 3 stripped first)"""
    U = tuple(integer(c) for c in Q)
    for j in (1, 2, 3):
        if pev(U, j) == 0:
            U = pdivexact(U, (1, -j))
    out = []
    for g in LEAF_GROUPS:
        V = pdivexact(U, GROUPS[g])
        if V is not None:
            U = V
            out.append(g)
    return out


def leaf_children(pat, key, by):
    gst, wpos = dict(key[0]), dict(key[1])
    kind, arg = by[0], str(by[1])
    out = []
    if kind == 'g':
        assert arg in LEAF_GROUPS and arg not in gst and arg not in pat.qdiv, 'bad group split'
        for st in ('n', 'w'):
            g2 = dict(gst)
            g2[arg] = st
            out.append((tuple(sorted(g2.items())), key[1]))
    else:
        assert kind == 'w' and arg in PT and arg in pat.pt and arg not in wpos, 'bad W split'
        for nv in pat.wopts(arg):
            w = dict(wpos)
            w[arg] = nv
            out.append((key[0], tuple(sorted(w.items()))))
    return out


# ----------------------------------------------------------------------------- reading
def strict_lines(path):
    """The lines of a text file, or of a gzip file made of whole members only: a truncated member, or anything after
    the last member (even zero bytes), is an error, as in the Rust checkers.  (gzip.open ignores zero padding.)"""
    try:
        if not path.endswith('.gz'):
            with open(path) as fh:
                yield from fh
            return
        dec, d, rest = codecs.getincrementaldecoder('utf-8')(), None, ''
        pending, members = b'', 0
        with open(path, 'rb') as raw:
            while True:
                if not pending:
                    pending = raw.read(1 << 20)
                    if not pending:
                        break
                if d is None:
                    d = zlib.decompressobj(31)
                    members += 1
                data = d.decompress(pending)
                if d.eof:
                    pending, d = d.unused_data, None
                else:
                    pending = b''
                rest += dec.decode(data)
                *full, rest = rest.split('\n')
                for line in full:
                    yield line + '\n'
        if d is not None:
            raise ValueError('truncated gzip member')
        if members == 0:
            raise ValueError('no gzip member (an empty file)')
        rest += dec.decode(b'', final=True)
        if rest:
            yield rest
    except zlib.error as ex:
        raise ValueError('%s: %s' % (path, ex))


class strict_open:
    """`with strict_open(path) as fh: for line in fh` over strict_lines."""
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __iter__(self):
        return strict_lines(self.path)


# the fields a record may have (the same set as the Rust checkers, which refuse any other)
FIELDS = frozenset(('type', 't', 'case', 'L', 'mask', 'cls', 'gst', 'cuts', 'counts', 'wpos', 'by', 'range', 'den',
                    'lden', 'lam', 'kap', 'nu', 'x', 'a2', 'mu2', 'sg2', 'Q', 'A1'))


# ----------------------------------------------------------------------------- the inequality
def record_type(r):
    """Validate the fields that determine which proof is evaluated and stored."""
    ty = r['type']
    unknown = sorted(set(r) - FIELDS)
    if unknown:
        raise ValueError('unknown field %s' % ', '.join(unknown))
    if ty in ('qleaf', 'qsplit', 'qclaim'):
        if 'Q' not in r or any(k in r for k in ('mask', 'cls', 'cuts', 'counts', 'range')):
            raise ValueError('expected a known-Q record')
    elif 'Q' in r or len(sites_of(r['mask'])) > r['t']:
        raise ValueError('invalid root record')
    if ty != 'leaf2' and any(k in r for k in ('a2', 'mu2', 'sg2')):
        raise ValueError('second moment fields require leaf2')
    if ('A1' in r) != (ty == 'claim2'):
        raise ValueError('A1 belongs to claim2')
    for k in ('t', 'L', 'A1', 'den', 'lden', 'mu2', 'sg2'):
        if k in r:
            integer(r[k])
    for k in ('cls', 'counts', 'Q', 'x', 'nu'):
        for v in r.get(k, ()):
            integer(v)
    for k in ('wpos', 'lam', 'kap'):
        for v in r.get(k, {}).values():
            integer(v)
    for k in ('range', 'a2'):
        if k in r:
            lo, hi = r[k]
            if integer(lo) > integer(hi):
                raise ValueError('reversed ' + k)
    if ty == 'leaf2' and ('a2' not in r or r['range'][0] != r['range'][1]):
        raise ValueError('leaf2 needs one A_1 and an A_2 range')
    return ty


def leaf_bound(cert):
    """Rigorous upper bounds (at both ends of the A_1 range; for a level-2 certificate at both ends of the A_2 range)
    for  G = sum_f lam_f f + sum_c kap_c slack_c  [+ mu2 (c2 - sum y^2) + sg2 (sum chord_i(y_i) - c2)]
    on the pattern, where every f >= 0 and every slack_c > 0 at a Pisot unit.  G is concave on the convex set where the atoms keep their
    signs, so  G(x) <= G(x*) + grad G(x*).(x - x*);  the linear term is bounded over a box that
    contains the cell.  Returns (bound at range[0], bound at range[1], some kap > 0)."""
    ty = record_type(cert)
    if ty not in ('leaf', 'leaf2', 'qleaf'):
        raise ValueError('expected a leaf')
    t, case, L = cert['t'], cert['case'], cert['L']
    gst = dict(cert.get('gst', {}))
    if ty == 'qleaf':                          # leaf mode: Q known
        pat = LeafPat(t, case, L, cert['Q'], gst, cert['wpos'])
        mask, cls = pat.mask, pat.cls
    else:
        mask, cls = cert['mask'], tuple(cert['cls'])
        pat = Pat(t, case, L, mask, gst, cert['cuts'], cert['counts'], cert['wpos'])
    rl = rules(case, mask, gst, cls)
    assert rl is not None, 'impossible parity class'
    assert not pat.impossible
    den = cert['den']
    assert den > 0
    x = [Fr(v, den) for v in cert['x']]
    assert len(x) == pat.n, 'wrong number of coordinates'
    lden = cert['lden']
    assert lden > 0
    g = [Fr(0)] * pat.n
    val = Fr(0)
    npos = 0
    for name, lv in sorted(cert['lam'].items()):
        lam = Fr(lv, lden)
        assert lam >= 0, 'negative multiplier'
        if lam == 0:
            continue
        npos += 1
        factor, atoms = pat.constraint(name, rl)
        R = factor
        for at in atoms:
            if at[0] == 'd':
                _, i, j, c, sg = at
                d = x[i] - (x[j] if j is not None else c)
                assert d * sg > 0, 'the point is outside the sign domain of ' + name
                R *= abs(d)
                g[i] += lam / d
                if j is not None:
                    g[j] -= lam / d
            elif at[0] == 'Q':               # Q(x_i), with x_i strictly inside the gap of its slot
                _, i, kk = at
                assert pat.pt[pat.ent[kk][1]][1] < x[i], 'the point is outside its gap'
                assert kk + 1 == pat.m or x[i] < pat.pt[pat.ent[kk + 1][1]][0], 'the point is outside its gap'
                qv = pev(pat.Q, x[i])
                R *= abs(qv)
                g[i] += lam * pev(pder(pat.Q), x[i]) / qv
            else:
                _, i, gr, sgs = at
                for p, sg in zip(GPTS[gr], sgs):
                    assert (x[i] > PT[p][1]) if sg > 0 else (x[i] < PT[p][0]), 'the point is outside the sign domain of ' + name
                qv = pev(GROUPS[gr], x[i])
                R *= abs(qv)
                g[i] += lam * pev(pder(GROUPS[gr]), x[i]) / qv
        val += lam * Fr(ln_bounds(R)[1], ONE)
    ch, ptc, nkap = None, {}, 0
    for idx, kv in sorted(cert.get('kap', {}).items()):      # multipliers of the cell's own strict inequalities
        kap = Fr(kv, lden)
        assert kap >= 0, 'negative multiplier'
        if kap == 0:
            continue
        npos += 1
        nkap += 1
        ch = ch or pat.chains()
        lo, hi = ch[int(idx)]
        for (k, v), sg in ((hi, 1), (lo, -1)):
            if k == 'p':
                ptc[v] = ptc.get(v, Fr(0)) + sg * kap
            else:
                val += sg * kap * x[v]
                g[v] += sg * kap
    for gname in GROUPS:                     # coefficient c on every root of q_g: exactly c * (sum of the roots)
        c = ptc.get(GPTS[gname][0], Fr(0))
        if c:
            val += c * -Fr(GROUPS[gname][1])
            for p in GPTS[gname]:
                ptc[p] = ptc.get(p, Fr(0)) - c
    ptab = getattr(pat, 'pt', PT)
    for p, c in ptc.items():
        val += c * (ptab[p][1] if c >= 0 else ptab[p][0])
    two = None
    if ty == 'leaf2':                         # level 2: the second moment of the roots of Q is known
        mu2, sg2 = Fr(cert.get('mu2', 0), lden), Fr(cert.get('sg2', 0), lden)
        assert mu2 >= 0 and sg2 >= 0, 'negative multiplier'
        # exact sum of the squares of the roots of Q that are not free: the sites of the mask and the roots of
        # the polynomials in state q (power sum  c1^2 - 2 c2  of  y^g + c1 y^(g-1) + c2 y^(g-2) + ...)
        F2 = sum(Fr(j * j) for j in pat.J) + sum(Fr(GROUPS[gn][1]) ** 2 - 2 * GROUPS[gn][2] for gn, st in gst.items() if st == 'q')
        for i in range(pat.tf):
            lo, hi = pat.ybox[i]             # y_i^2 <= (lo + hi) y_i - lo hi  on [lo, hi]
            assert lo < hi
            val += -mu2 * x[i] * x[i] + sg2 * ((lo + hi) * x[i] - lo * hi)
            g[i] += -2 * mu2 * x[i] + sg2 * (lo + hi)
        val += (sg2 - mu2) * F2
        npos += (mu2 > 0) + (sg2 > 0)
        two = mu2 - sg2                      # G contains  (mu2 - sg2) * c2(A_1, A_2)
    assert npos > 0, 'no multiplier'
    nuy, nuv = (Fr(v, lden) for v in cert['nu'])
    for i in range(pat.n):
        g[i] += nuy if i < pat.tf else nuv
    val += nuv * (sum(x[pat.tf:]) - pat.cvf)
    lin = Fr(0)
    for i in range(pat.n):
        lo, hi = pat.box[i]
        assert lo < hi, 'empty box'
        lin += max(g[i] * (lo - x[i]), g[i] * (hi - x[i]))
    if ty == 'qleaf':
        assert nuy == 0
        return val + lin, val + lin, nkap > 0
    sy = sum(x[:pat.tf])
    a_lo, a_hi = cert['range']
    assert a_lo <= a_hi
    if two is not None:                      # affine in A_2: the two ends of the A_2 range
        assert a_lo == a_hi, 'a level-2 certificate is for one A_1'
        b_lo, b_hi = cert['a2']
        assert b_lo <= b_hi
        base = val + lin + nuy * (sy + Fr(a_lo, L) - pat.b1)
        return tuple(base + two * c2_of(t, L, a_lo, b) for b in (b_lo, b_hi)) + (nkap > 0,)
    return tuple(val + lin + nuy * (sy + Fr(a, L) - pat.b1) for a in (a_lo, a_hi)) + (nkap > 0,)


def check_leaf(cert):
    """returns the larger of the two end bounds; raises AssertionError unless it is negative."""
    b0, b1, strict_slack = leaf_bound(cert)
    b = max(b0, b1)
    # every f is >= 0 and every slack is > 0 at a Pisot unit, so G > 0 there as soon as one kap is positive
    assert b < 0 or (strict_slack and b == 0), 'bound is not negative: %.6g' % float(b)
    return b


# ----------------------------------------------------------------------------- driver
def cellkey(r):
    return (r['t'], r['case'], r['L'], r['mask'])


def wsplit_ok(rl, by):
    """A split ('w', p) lists "the root of W~ in the gap lies below p" and "above p".  That is a complete
    case distinction only if W~(p) != 0 is forced: p an integer site with a lower bound for |W~(p)|, or a
    root of an auxiliary polynomial that does not divide W~."""
    if by[0] != 'w':
        return True
    p = str(by[1])
    if group_of(p) is None:
        return p[0] == 's' and int(p[1:]) in rl[1]
    return group_of(p) in rl[3]


def nodekey(r):
    return (tuple(sorted(r.get('gst', {}).items())), tuple(r['cuts']), tuple(r['counts']),
            tuple(sorted((str(p), integer(v)) for p, v in r['wpos'].items())))


def main(paths):
    leaves, splits, claims = {}, {}, []
    leaves2, claims2 = {}, []
    qleaves, qsplits, qclaims = {}, {}, []
    nleaf = nfail = 0
    worst = None
    for path in paths:
        with strict_open(path) as fh:
            for ln, line in enumerate(fh, 1):
                line = line.strip()
                if not line:
                    continue
                r = json.loads(line)
                try:
                    ty = record_type(r)
                except (KeyError, ValueError, TypeError, AttributeError) as ex:
                    if r.get('type') in ('leaf', 'leaf2', 'qleaf'):
                        nleaf += 1
                    nfail += 1
                    print('FAIL %s:%d  %r' % (path, ln, ex))
                    continue
                if ty in ('qleaf', 'qsplit', 'qclaim'):
                    qk = (r['t'], r['case'], r['L'], tuple(r['Q']))
                    nk = (tuple(sorted(r.get('gst', {}).items())), tuple(sorted((str(p), integer(v)) for p, v in r.get('wpos', {}).items())))
                    if ty == 'qleaf':
                        nleaf += 1
                        try:
                            b = check_leaf(r)
                        except (AssertionError, KeyError, ValueError, ZeroDivisionError) as ex:
                            nfail += 1
                            print('FAIL %s:%d  %r' % (path, ln, ex))
                            continue
                        worst = b if worst is None else max(worst, b)
                        qleaves.setdefault(qk, set()).add(nk)
                    elif ty == 'qsplit':
                        qsplits.setdefault((qk, nk), set()).add((r['by'][0], str(r['by'][1])))
                    else:
                        qclaims.append(qk)
                    continue
                if ty == 'leaf':
                    nleaf += 1
                    try:
                        b = check_leaf(r)
                    except (AssertionError, KeyError, ValueError, ZeroDivisionError, Incomplete) as ex:
                        nfail += 1
                        print('FAIL %s:%d  %r' % (path, ln, ex))
                        continue
                    worst = b if worst is None else max(worst, b)
                    k = (cellkey(r), tuple(r['cls']), nodekey(r))
                    leaves.setdefault(k, []).append((r['range'][0], r['range'][1]))
                elif ty == 'leaf2':
                    nleaf += 1
                    try:
                        b = check_leaf(r)
                    except (AssertionError, KeyError, ValueError, ZeroDivisionError, Incomplete) as ex:
                        nfail += 1
                        print('FAIL %s:%d  %r' % (path, ln, ex))
                        continue
                    worst = b if worst is None else max(worst, b)
                    k = (cellkey(r), tuple(r['cls']), r['range'][0], nodekey(r))
                    leaves2.setdefault(k, []).append((r['a2'][0], r['a2'][1]))
                elif ty == 'split':
                    k = (cellkey(r), tuple(r['cls']), nodekey(r))
                    splits.setdefault(k, set()).add((r['by'][0], str(r['by'][1])))
                elif ty == 'claim':
                    claims.append(r)
                elif ty == 'claim2':
                    claims2.append(r)
                else:
                    raise SystemExit('unknown record type at %s:%d' % (path, ln))

    sys.setrecursionlimit(10000)
    bad = 0
    table = {}
    for r in claims:
        ck = cellkey(r)
        t, case, L, mask = ck
        lo, hi = r['range'][0], r['range'][1]
        ok_all = True
        for A1 in range(lo, hi + 1):
            memo = {}

            def cover(key, cls):             # cls: the parity class of this pattern's own U
                if (key, cls) in memo:
                    return memo[(key, cls)]
                res = None
                if rules(case, mask, dict(key[0]), cls) is None:
                    res = True                           # this parity class cannot occur
                elif any(a <= A1 <= b for a, b in leaves.get((ck, cls, key), ())):
                    res = True
                else:
                    try:
                        res = make_pat(t, case, L, mask, key).empty(A1)
                    except Incomplete:
                        res = False
                    if not res:
                        rl = rules(case, mask, dict(key[0]), cls)
                        res = any(all(cover(ch, c2) for ch, c2 in labelled_children(t, case, L, mask, key, by, cls))
                                  for by in sorted(splits.get((ck, cls, key), ())) if wsplit_ok(rl, by))
                memo[(key, cls)] = res
                return res
            for cls in classes(case, mask):
                for key in initial_keys(t, mask):
                    if not cover(key, cls):
                        ok_all = False
                        bad += 1
                        print('UNCOVERED t=%d %s L=%d mask=%d A1=%d class=%s pattern=%s' % (t, case, L, mask, A1, cls, key))
                        break
        if ok_all:
            table.setdefault((t, case, L), []).append((mask, lo, hi))
    done2 = {}
    for r in claims2:                        # level 2: (cell, A_1) with A_2 in a range
        ck = cellkey(r)
        t, case, L, mask = ck
        A1 = r['A1']
        lo, hi = r['range'][0], r['range'][1]
        full = [(lo, hi)]
        ok_all = lo <= hi
        memo = {}

        def cover2(key, cls):                # the part of [lo, hi] on which the pattern is excluded
            if (key, cls) in memo:
                return memo[(key, cls)]
            if rules(case, mask, dict(key[0]), cls) is None:
                res = full
            elif any(a <= A1 <= b for a, b in leaves.get((ck, cls, key), ())):
                res = full               # a level-1 certificate: excluded for every A_2
            else:
                try:
                    emp = make_pat(t, case, L, mask, key).empty(A1)
                except Incomplete:
                    emp = False
                if emp:
                    res = full
                else:
                    res = iv_and(iv_norm(leaves2.get((ck, cls, A1, key), ())), full)
                    rl = rules(case, mask, dict(key[0]), cls)
                    for by in sorted(splits.get((ck, cls, key), ())):
                        if res == full:
                            break
                        if not wsplit_ok(rl, by):
                            continue
                        part = full
                        for ch, c2 in labelled_children(t, case, L, mask, key, by, cls):
                            part = iv_and(part, cover2(ch, c2))
                            if not part:
                                break
                        res = iv_norm(res + part)
            memo[(key, cls)] = res
            return res
        for cls in classes(case, mask):
            for key in initial_keys(t, mask):
                if cover2(key, cls) != full:
                    ok_all = False
                    bad += 1
                    print('UNCOVERED level 2: t=%d %s L=%d mask=%d A1=%d A2 in [%d, %d] class=%s pattern=%s covered only %s' % (
                        t, case, L, mask, A1, lo, hi, cls, key, cover2(key, cls)))
                    break
            if not ok_all:
                break
        if ok_all:
            done2.setdefault((ck, A1), []).append((lo, hi))
    if claims2:
        print('level-2 claims: %d checked' % len(claims2))
        npairs = nopen = nclosed = 0
        for (ck, A1), iv in sorted(done2.items()):
            b_min, b_max = a2_range(ck[0], ck[2], A1)
            cov = iv_and(iv_norm(iv), [(b_min, b_max)])
            left, prev = [], b_min
            for a, b in cov:
                left.extend(range(prev, a))
                prev = b + 1
            left.extend(range(prev, b_max + 1))
            npairs += b_max - b_min + 1
            nopen += len(left)
            nclosed += not left
            print('  t=%d %s L=%d mask=%d A1=%d: admissible A_2 %d..%d (%d values), %s' % (
                ck + (A1, b_min, b_max, b_max - b_min + 1,
                      'ALL EXCLUDED' if not left else 'open A_2: %s' % ','.join(str(b) for b in left))))
        print('level 2: %d (cell, A_1) checked; %d closed completely; (A_1, A_2) pairs %d admissible, %d left open' % (
            len(done2), nclosed, npairs, nopen))
    qbad = 0
    for qk in qclaims:                       # "no Pisot unit has this Q": every branch must be covered
        t, case, L, Q = qk

        def qcover(nk):
            try:
                pat = LeafPat(t, case, L, Q, dict(nk[0]), dict(nk[1]))
            except AssertionError:
                return False
            if rules(case, pat.mask, dict(nk[0]), pat.cls) is None or nk in qleaves.get(qk, ()) or pat.empty():
                return True
            rl = rules(case, pat.mask, dict(nk[0]), pat.cls)
            return any(all(qcover(ch) for ch in leaf_children(pat, nk, by))
                       for by in sorted(qsplits.get((qk, nk), ())) if wsplit_ok(rl, by))
        try:                                 # the auxiliary polynomials that divide Q are in state q: no case split
            root_key = (tuple((g, 'q') for g in q_divisors(Q)), ())
            LeafPat(t, case, L, Q, dict(root_key[0]), {})
            ok = qcover(root_key)
        except AssertionError as ex:         # Q itself is not admissible (roots not simple / not in (0, 4))
            ok = False
            print('QCLAIM %s: %r' % (qk[:3], ex))
        if not ok:
            qbad += 1
            print('UNCOVERED leaf claim t=%d %s L=%d Q=%s' % (t, case, L, list(Q)))
    if qclaims:
        print('leaf claims (Q excluded): %d checked, %d uncovered' % (len(qclaims), qbad))
    bad += qbad
    print('leaf certificates: %d checked, %d failed' % (nleaf, nfail))
    if worst is not None:
        print('least negative proved bound: %.6g' % float(worst))
    print('claims: %d checked, %d uncovered pattern(s)' % (len(claims) + len(claims2), bad))
    for (t, case, L), lst in sorted(table.items()):
        print('  t=%d %s L=%d excluded: %s' % (t, case, L, ', '.join('mask %d A1 %d..%d' % x for x in sorted(lst))))
    if nleaf + len(claims) + len(claims2) + len(qclaims) == 0:       # an empty file or folder proves nothing
        print('NOTHING CHECKED: no certificate and no claim was read')
        print('RESULT: FAILED')
        return 1
    if nfail or bad:
        print('RESULT: FAILED')
        return 1
    print('RESULT: all certificates passed, all claims covered')
    return 0


if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1:]))
