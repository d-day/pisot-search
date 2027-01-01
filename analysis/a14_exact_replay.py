"""Replay the decision record of ENUM_Q_A14_EXACT (enum_q.c, a14x_*) with Python integers.

  python3 analysis/a14_exact_replay.py RECORD [--json]

enum_q writes the record when ENUM_Q_A14_EXACT=1 and ENUM_Q_A14_EXACT_LOG=<path> are set. By default
it holds every decision that was not a plain confirmation; with ENUM_Q_A14_EXACT_LOG_ALL=1 it holds
every decision. Design and proofs: docs/reviews/A14_exact_guards_design.md.

"Excluded" always means the same thing: G_n does not have n distinct real roots in (0, 4), where
G_d(x) = sum_j (-1)^j C(t-j, d-j) E_j x^(d-j) and E_0 = L. This file shares no code with enum_q.c.
It re-derives every certificate from t, L and the prefix:

  C<i>:<A>:<B>:<sg>:<lower>:<lo>:<hi>   a bracket [A, B] / 2^61 of a critical point of G_n
  N<bound>   strict Newton       M<E>   strict Maclaurin       E   G_n(4) <= 0       Z   E_n < 1
  X          the coefficient box: every root in (0, 4) gives E_n < L C(t,n) 4^n
  D          G_n has a multiple root            P<j>:<certificate>   the ancestor G_j is excluded

Lines (prefix = E_1,...,E_(n-1)):

  R t L n prefix fmin fmax nmin nmax <o> <b> <cert> <o> <b> <cert>
      double range [fmin, fmax], final range [nmin, nmax]; then for the lower and the upper side the
      outcome, the bound b the certificate proves (every E_n <= b, or >= b, is excluded) and the
      certificate. Outcomes: - nothing proposed, c confirmed, r refused, u undecided (kept),
      x the double decision stands without a certificate.
  S t L n prefix site E <o> <cert>     one candidate E at a site (lo, hi, leaf, brk, near4, gap)
  P t L n prefix <cert>                the node itself is excluded
  Q t L n prefix site E <o> <what> q mode trace_k
      part 2 (sites e1, f0, lift, prod, wnew, var, umag, tail, whole, wleaf): one proposal of the
      double code about the candidate E at level n (prefix "-" at n = 1), the outcome, which test
      (what), the floor or F0 numerator q it used, and the mode and trace of the run.

A refusal (r) in an R or S line is checked too: the kept candidate must have n distinct real roots in
(0, 4) by a Sturm count. Exit status: 0 every line checks, 1 a line fails, 2 the file cannot be read
as a record. Lines with outcome x are counted as uncertified; they are not failures of the replay,
but a run that has any is not a certified run.

What a Q line proves, and what the replay does with it. A confirmed (c) line is an exclusion: the
replay evaluates the same inequality again in Python integers and fractions, from t, L, the prefix
and E alone, and fails the line when it does not hold. The inequalities themselves (Newton, AM-GM,
the power-mean bound on e_j(2 - y), Hermite and Schur for the discriminant, the whole-polynomial
bound) are the premises of the double code; the replay does not prove them. Limits:

- a floor q is checked only against the largest floor the mode can justify on that slice, not against
  the case (A1 or B0) whose bit the line removed;
- "e1 c" (the E_1 loop stopped at the ceiling) is not checked: the window is not in the record;
- "wleaf" is checked with the plain whole-polynomial bound and the exact discriminant. A confirmed
  leaf that needs the factored bound of the last-look check is counted in q_unreplayed, not failed;
- refused (r) and undecided (u) Q lines keep the candidate. A refusal is re-evaluated where the line
  holds everything the test needs (it must NOT hold); nothing is proved about an undecided one;
- the replay cannot tell whether the record is complete.
"""
import json
import sys
from fractions import Fraction
from functools import lru_cache
from math import comb, gcd

FB = 61
TOP = 1 << 63
SITES = ('lo', 'hi', 'leaf', 'brk', 'near4', 'gap')


class Bad(Exception):
    """A certificate or a line that does not check."""


def coefs(t, L, pre, d, last=None):
    """Integer coefficients of G_d, highest power first. pre = [E_1, ...]; the constant term is
    (-1)^d * last when last is given (0 gives H, G_d without its constant term)."""
    E = [L] + list(pre)
    c = [(-1) ** j * comb(t - j, d - j) * E[j] for j in range(d)]
    c.append((-1) ** d * (E[d] if last is None else last))
    return c


def horner(c, x):
    v = 0
    for a in c:
        v = v * x + a
    return v


def _neg_rem(a, b):
    """-(a mod b) times a positive number, with integer coefficients, content removed."""
    a = list(a)
    db = len(b)
    while len(a) >= db:
        if a[0]:
            m = abs(b[0])
            q = a[0] * m // b[0]
            a = [x * m - q * y for x, y in zip(a, b + [0] * (len(a) - db))]
        a.pop(0)
    while a and a[0] == 0:
        a.pop(0)
    g = 0
    for x in a:
        g = gcd(g, x)
    return [-x // g for x in a] if g else []


def sturm_chain(p):
    p = list(p)
    while p and p[0] == 0:
        p.pop(0)
    n = len(p) - 1
    chain = [p, [c * (n - i) for i, c in enumerate(p[:-1])]]
    while chain[-1]:
        chain.append(_neg_rem(chain[-2], chain[-1]))
    chain.pop()
    return chain


def _variations(chain, x):
    s = [v for v in (horner(q, x) for q in chain) if v]
    return sum(1 for u, v in zip(s, s[1:]) if (u > 0) != (v > 0))


def distinct_roots_in(p, a, b):
    """Number of distinct real roots of the integer polynomial p in (a, b); p(a), p(b) must be nonzero."""
    if horner(p, a) == 0 or horner(p, b) == 0:
        raise ValueError('a root at an end point')
    chain = sturm_chain(p)
    return _variations(chain, a) - _variations(chain, b)


def has_multiple_root(p):
    return len(sturm_chain(p)[-1]) > 1


def valid(t, L, pre, n, e):
    """G_n with E_n = e has n distinct real roots in (0, 4) (the oracle; exact)."""
    if e < 1:
        return False
    p = coefs(t, L, pre, n, e)
    if horner(p, 4) == 0:
        return False
    return distinct_roots_in(p, 0, 4) == n


def newton_bound(t, L, pre, n):
    """Largest E_n with E_n E_(n-2) n (t-n+2) < E_(n-1)^2 (n-1) (t-n+1)."""
    E = [L] + list(pre)
    if n < 2 or E[n - 1] < 1 or E[n - 2] < 1:
        raise Bad('Newton needs positive E_(n-1) and E_(n-2)')
    return (E[n - 1] ** 2 * (n - 1) * (t - n + 1) - 1) // (E[n - 2] * n * (t - n + 2))


def maclaurin_fails(t, L, pre, n, e):
    """E_n^(n-1) L C(t,n-1)^n >= E_(n-1)^n C(t,n)^(n-1): strict Maclaurin fails at e (and above)."""
    E = [L] + list(pre)
    return n >= 2 and e >= 1 and E[n - 1] >= 1 and \
        e ** (n - 1) * L * comb(t, n - 1) ** n >= E[n - 1] ** n * comb(t, n) ** (n - 1)


def bracket(t, L, pre, n, A, B, sg):
    """(lower, X_lo, X_hi): the condition on E_n from the bracket [A, B] / 2^61, as exact Fractions.
    lower means "E_n > X is necessary", else "E_n < X is necessary"."""
    k = n - 1
    if not (0 <= A < B <= TOP) or sg not in (1, -1):
        raise Bad('bracket ends or sign')
    a, b = Fraction(A, 1 << FB), Fraction(B, 1 << FB)
    gk = coefs(t, L, pre, k)
    ga, gb = horner(gk, a), horner(gk, b)
    if not ((ga > 0 > gb) if sg > 0 else (ga < 0 < gb)):
        raise Bad('G_k does not change sign as stated')
    w = b - a
    m1 = sum((k - j) * abs(gk[j]) * 4 ** (k - j - 1) for j in range(k))
    rad = (t - k) * w * (abs(ga) + w * m1)
    ha = horner(coefs(t, L, pre, n, 0), a)
    lo, hi = (ha, ha + rad) if sg > 0 else (ha - rad, ha)
    if n % 2 == 0:
        lo, hi = -hi, -lo
    return (sg > 0) == (n % 2 == 0), lo, hi


def _floor(x):
    return x.numerator // x.denominator


def _ceil(x):
    return -((-x.numerator) // x.denominator)


def proves(t, L, pre, n, cert, e=None):
    """What a certificate proves about G_n: ('le', b) every E_n <= b is excluded, ('ge', b) every
    E_n >= b, ('eq', e) that one value, ('all',) every value. Raises Bad when it does not check."""
    pre = list(pre)
    if len(pre) != n - 1:
        raise Bad('prefix length')
    kind, rest = cert[:1], cert[1:]
    if kind == 'C':
        f = rest.split(':')
        if len(f) != 7:
            raise Bad('bracket fields')
        i, A, B, sg = int(f[0]), int(f[1], 16), int(f[2], 16), int(f[3])
        lower, lo, hi = bracket(t, L, pre, n, A, B, sg)
        exact = (_floor(lo), _floor(hi)) if lower else (_ceil(lo), _ceil(hi))
        sat = 1 << 62
        mine = tuple(max(-sat, min(sat, v)) for v in exact)          # enum_q prints saturated values
        if not 1 <= i <= n - 1 or int(f[4]) != int(lower) or (int(f[5]), int(f[6])) != mine:
            raise Bad(f'bracket bounds differ: record {f[4:]}, replay {int(lower)} {mine}')
        # A saturated value is only a proof when saturation weakens it: an upper bound cut down to 2^62
        # (or a lower bound raised to -2^62) would exclude integers the bracket does not exclude.
        if (not lower and exact[1] > sat) or (lower and exact[0] < -sat):
            raise Bad('the bracket bound is beyond 2^62: its saturated value proves nothing')
        return ('le', mine[0]) if lower else ('ge', mine[1])
    if kind == 'N':
        nx = newton_bound(t, L, pre, n)
        if int(rest) != nx:
            raise Bad(f'Newton bound {rest}, replay {nx}')
        return ('ge', nx + 1)
    if kind == 'M':
        if not maclaurin_fails(t, L, pre, n, int(rest)):
            raise Bad('Maclaurin holds at the stated value')
        return ('ge', int(rest))
    if kind == 'E' and not rest:
        h4 = horner(coefs(t, L, pre, n, 0), 4)
        return ('le', min(-h4, 1 << 62)) if n % 2 == 0 else ('ge', h4)   # a saturated 'le' only weakens
    if kind == 'Z' and not rest:
        return ('le', 0)
    if kind == 'X' and not rest:
        return ('ge', L * comb(t, n) * 4 ** n)
    if kind == 'D' and not rest:
        if e is None or not has_multiple_root(coefs(t, L, pre, n, e)):
            raise Bad('no multiple root')
        return ('eq', e)
    if kind == 'P':
        j, _, sub = rest.partition(':')
        j = int(j)
        if not 1 <= j <= n - 1:
            raise Bad('ancestor level')
        if j == 1:
            if sub != '1' or 1 <= pre[0] < 4 * t * L:
                raise Bad('E_1 is in range')
            return ('all',)
        if not covers(proves(t, L, pre[:j - 1], j, sub, pre[j - 1]), pre[j - 1]):
            raise Bad('the ancestor certificate does not cover the ancestor')
        return ('all',)
    raise Bad(f'unknown certificate {cert!r}')


def covers(what, e):
    return what[0] == 'all' or (what[0] == 'le' and e <= what[1]) or \
        (what[0] == 'ge' and e >= what[1]) or (what[0] == 'eq' and e == what[1])


# ---- part 2: the Q lines ----------------------------------------------------------------------------
QSITES = ('e1', 'f0', 'lift', 'prod', 'wnew', 'var', 'umag', 'tail', 'whole', 'wleaf')
CASE_OF = {'a': (1, 0), 'A': (1, 1), 'B': (0, 0), 'b': (0, 1)}      # what -> (is_A, delta)
MODE_CASES = {1: 'a', 2: 'A', 3: 'B', 4: 'b', 5: 'AB'}               # enum_q's mode numbers; 0 is RAW


def shifted(t, L, E, n, c):
    """L e_n(c - y) from E = [E_1, ..., E_n]: the sum of (-1)^i C(t-i, n-i) c^(n-i) E_i."""
    full = [L] + list(E)
    return sum((-1) ** i * comb(t - i, n - i) * c ** (n - i) * full[i] for i in range(n + 1))


def f0_num(t, L, e1, trace_k, is_a, delta):
    """L^2 F0 on the slice E_1 = e1."""
    return 2 * L * (2 * t + delta - trace_k - is_a) - 2 * e1 - L * L


def amgm_fails(t, L, x, q):
    """t positive numbers of sum x / L cannot have a product of q / L or more."""
    return x < 1 or x ** t < q * t ** t * L ** (t - 1)


def ratio_bound(t, n, x, xp):
    """Newton's ratio bound on the last coefficient from levels n - 1 and n."""
    m = t - n
    return Fraction(x ** (m + 1) * comb(t, n - 1) ** m, xp ** m * comb(t, n) ** (m + 1))


def spread(t, L, e1, e2):
    """(V, Qsum) = (sum_(i<j) (y_i - y_j)^2 / t, sum (2 - y_i)^2) as fractions."""
    return (Fraction((t - 1) * e1 * e1 - 2 * t * L * e2, t * L * L),
            Fraction(4 * t * L * L - 4 * L * e1 + e1 * e1 - 2 * L * e2, L * L))


def umag_fails(t, L, n, au, qsum):
    """|e_n(2 - y)| <= C(t,n) (Qsum/t)^(n/2) fails for AU_n = au."""
    return Fraction(au, L) ** 2 > comb(t, n) ** 2 * (qsum / t) ** n


def tail_fails(t, L, n, au, which, q, qsum):
    """The sum for |Q(0)| (which = 2) or Q(4) (which = 4), with the largest remainder after level n,
    stays below q. au = [AU_0, ..., AU_n]."""
    p = sum((1 if which == 2 or j % 2 == 0 else -1) * au[j] * 2 ** (t - j) for j in range(n + 1))
    s = qsum / t
    a = sum(L * comb(t, j) * 2 ** (t - j) * s ** (j // 2) for j in range(n + 1, t + 1) if j % 2 == 0)
    b = sum(L * comb(t, j) * 2 ** (t - j) * s ** (j // 2) for j in range(n + 1, t + 1) if j % 2 == 1)
    x = q - p - a                                   # p + a + b sqrt(s) < q ?
    return x > 0 and b * b * s < x * x


@lru_cache(maxsize=64)
def disc_cap(t, L, e1, e2):
    """The smaller of the Hermite and the Schur bound on prod_(i<j) (y_i - y_j)^2."""
    v = spread(t, L, e1, e2)[0]
    mp = t * (t - 1) // 2
    herm, snum, sden = v ** mp / Fraction(t * (t - 1)) ** mp, 2 ** (t * (t - 1)), 1
    for k in range(2, t + 1):
        herm *= k ** k
        snum *= k ** k * (k - 2) ** (k - 2)
        sden *= (2 * k - 3) ** (2 * k - 3)
    return min(herm, Fraction(snum, sden))


def whole_exceeds(t, L, f0, big, extra):
    """2t big^(-1/(2t)) + extra > f0, exactly (big > 0: L^4 disc^2 |Q(0)|^(1+delta) Q(4)^(1+is_A))."""
    g = f0 - extra
    return g <= 0 or Fraction(2 * t) ** (2 * t) > g ** (2 * t) * big


def whole_inner(t, L, E, n, trace_k, is_a, delta):
    """The whole-polynomial bound at an inner level, E = [E_1..E_n]: True when it exceeds F0, None when
    F0 <= 0 or a bound is missing."""
    f0 = Fraction(f0_num(t, L, E[0], trace_k, is_a, delta), L * L)
    ew, ew1 = shifted(t, L, E, n, 4), shifted(t, L, E, n - 1, 4)
    v, qsum = spread(t, L, E[0], E[1])
    if f0 <= 0 or min(E[n - 1], E[n - 2] if n > 1 else L, ew, ew1) < 1 or v <= 0 or qsum <= 0:
        return None
    q0, q4 = ratio_bound(t, n, E[n - 1], E[n - 2]), ratio_bound(t, n, ew, ew1)
    big = L ** 4 * (L ** (2 * t - 2) * disc_cap(t, L, E[0], E[1])) ** 2 * q0 ** (1 + delta) * q4 ** (1 + is_a)
    extra = (Fraction(1, 2) / q0 + Fraction(1, 2) / q4) if is_a and delta else (1 / q4 if is_a else (1 / q0 if delta else 0))
    return whole_exceeds(t, L, f0, big, extra)


def resultant(a, b):
    """Resultant of two integer polynomials (highest power first), by Euclid over the rationals."""
    a, b = [Fraction(x) for x in a], [Fraction(x) for x in b]
    res = Fraction(1)
    while len(b) > 1:
        r = list(a)
        while len(r) >= len(b):
            c = r[0] / b[0]
            r = [x - c * y for x, y in zip(r, b + [0] * (len(r) - len(b)))][1:]
        while r and r[0] == 0:
            r.pop(0)
        if not r:
            return Fraction(0)
        da, db, dr = len(a) - 1, len(b) - 1, len(r) - 1
        res *= (-1) ** (da * db) * b[0] ** (da - dr)
        a, b = b, r
    return res * b[0] ** (len(a) - 1)


def whole_leaf_plain(t, L, E, trace_k, is_a, delta):
    """The plain whole-polynomial bound of the leaf Q, with its exact discriminant, exceeds F0.
    For B1 an even |Q(0)| doubles the end term (the parity rule of the double code)."""
    q = coefs(t, L, E[:-1], t, E[-1])
    dq = [c * (t - i) for i, c in enumerate(q[:-1])]
    disc = abs(resultant(q, dq)) / L
    x, w = E[-1], horner(q, 4)
    f0 = Fraction(f0_num(t, L, E[0], trace_k, is_a, delta), L * L)
    if f0 <= 0 or disc == 0 or x < 1 or w < 1:
        return None
    big = L ** 4 * disc ** 2 * x ** (1 + delta) * w ** (1 + is_a)
    extra = (Fraction(1, 2 * x) + Fraction(1, 2 * w)) if is_a and delta else \
        (Fraction(1, w) if is_a else (Fraction(1 if x % 2 else 2, x) if delta else 0))
    return whole_exceeds(t, L, f0, big, extra)


def floor_limit(t, L, e1, mode, trace_k, side):
    """The largest floor on |Q(0)| (side 0) or Q(4) (side 4) the mode can justify on the slice E_1 = e1:
    1, or 2 where the B0 parity holds, or floor(L^2 / (b N)) + 1 from 1 / (b Q) < F0 = N / L^2."""
    def from_f0(b, is_a, delta):
        n = f0_num(t, L, e1, trace_k, is_a, delta)
        return min(L * L // (b * n) + 1, 1 << 53) if n > 0 else None
    if mode == 0:
        return 1
    if mode == 3:
        return 2
    if mode == 1:
        return 1 if side == 0 else from_f0(1, 1, 0)
    if mode == 4:
        return from_f0(1, 0, 1) if side == 0 else 1
    if mode in (2, 5):
        qa = from_f0(2, 1, 1)
        return None if qa is None else (max(qa, 2) if mode == 5 else qa)
    raise Bad('mode')


def check_q(t, L, n, pre, site, e, o, what, q, mode, trace_k, out):
    """One Q line. Raises Bad when a confirmed exclusion (or a checkable refusal) does not replay."""
    if site not in QSITES or o not in 'crux' or len(pre) != n - 1 or not 1 <= n <= t or not 0 <= mode <= 5:
        raise Bad('fields')
    if o == 'x':
        out['uncertified'] += 1
        return
    out['q_confirmed' if o == 'c' else ('q_refused' if o == 'r' else 'q_undecided')] += 1
    if o == 'u':
        return
    E = list(pre) + [e]
    e1 = E[0]

    def floor_ok(side):
        lim = floor_limit(t, L, e1, mode, trace_k, side)
        if lim is None or not 1 <= q <= lim:
            raise Bad(f'the floor {q} is above what the mode justifies ({lim})')

    def cases():
        if mode == 0 or what not in (MODE_CASES[mode] + ('m' if mode == 5 else '')):
            raise Bad('the case does not belong to the mode')
        return [CASE_OF[c] for c in ('AB' if what == 'm' else what)]

    holds = None                                    # True: the exclusion test holds; None: not checkable
    if site == 'e1':
        if n != 1 and not (what == 'F' and n == t):
            raise Bad('level')
        if what == '0' or what == 'b':
            floor_ok(0)
            holds = amgm_fails(t, L, e1, q)
        elif what == '4':
            floor_ok(4)
            holds = amgm_fails(t, L, 4 * t * L - e1, q)
        elif what == 'T' or (what == 'F' and t == 1):
            holds = e1 >= 4 * t * L
        elif what not in 'ec':
            raise Bad('what')
        if what == 'b' and o == 'r':
            holds = None                            # the start moved down; its new place has a line of its own
    elif site == 'f0':
        if n != 1 or mode == 0:
            raise Bad('level or mode')
        if what == 'f':
            f = {f0_num(t, L, e1, trace_k, a, d) for a, d in [CASE_OF[c] for c in MODE_CASES[mode]]}
            if f != {q}:
                raise Bad(f'F0 numerator {q}, replay {sorted(f)}')
            holds = q <= 0
        elif what == 'q':
            b = 1 if mode in (1, 4) else 2
            a, d = CASE_OF[MODE_CASES[mode][0]]
            nf = f0_num(t, L, e1, trace_k, a, d)
            if mode == 3 or nf <= 0 or q != min(L * L // (b * nf) + 1, 1 << 53):
                raise Bad('the exact floor differs')
            return                                  # the line records the exact floor; c: the double one was not above it
        else:
            raise Bad('what')
    elif n < 2:
        raise Bad('level')
    elif site == 'prod':
        x, xp = (E[n - 1], E[n - 2]) if what == '0' else (shifted(t, L, E, n, 4), shifted(t, L, E, n - 1, 4))
        if what not in '04':
            raise Bad('what')
        if o == 'c':
            floor_ok(int(what))
        if min(x, xp) >= 1 and q >= 1:
            holds = ratio_bound(t, n, x, xp) < q
    elif site == 'wnew' or (site == 'lift' and what == 'c'):
        ew, ew1, ew2 = (shifted(t, L, E, j, 4) for j in (n, n - 1, n - 2))
        if min(ew, ew1, ew2) >= 1:
            holds = ew * ew2 * comb(t, n - 1) ** 2 > ew1 ** 2 * comb(t, n) * comb(t, n - 2)
    elif site == 'var':
        v, qsum = spread(t, L, e1, E[1])
        holds = n == 2 and (v <= 0 or qsum <= 0)
    elif site in ('umag', 'tail', 'lift'):
        v, qsum = spread(t, L, e1, E[1])
        au = [(-1) ** j * shifted(t, L, E, j, 2) for j in range(n + 1)]
        if v <= 0 or qsum <= 0:
            raise Bad('no spread')
        if site == 'umag' or what in 'uU':
            holds = umag_fails(t, L, n, au[n], qsum)
            if site == 'lift' and holds:
                holds = au[n] < 0 if what == 'u' else au[n] > 0     # the side the range end is on
        elif what in '24':
            if o == 'c':
                floor_ok(0 if what == '2' else 4)
            holds = n < t and q >= 1 and tail_fails(t, L, n, au, int(what), q, qsum)
        elif site == 'tail' and what == 't':
            holds = None                            # refused on both sides; only one floor is recorded
        else:
            raise Bad('what')
    elif site == 'whole':
        if n >= t:
            raise Bad('level')
        got = [whole_inner(t, L, E, n, trace_k, a, d) for a, d in cases()]
        holds = None if None in got else all(got)
    elif site == 'wleaf':
        if n != t:
            raise Bad('level')
        if o == 'c':
            if not all(whole_leaf_plain(t, L, E, trace_k, a, d) for a, d in cases()):
                out['q_unreplayed'] += 1            # needs the factored bound: not re-derived here
        return
    if holds is None:
        if o == 'c':
            if site == 'e1' and what == 'c':
                out['q_unreplayed'] += 1
                return
            raise Bad('a confirmed exclusion the replay cannot evaluate')
        return
    if holds != (o == 'c'):
        raise Bad(f'{site} {what}: the test {"does not hold" if o == "c" else "holds"} in exact arithmetic')


def replay(lines):
    """Check every line. Returns a dict of counts and the list of failures (line number, reason)."""
    out = {'lines': 0, 'ranges': 0, 'sides_confirmed': 0, 'sides_refused': 0, 'sides_undecided': 0,
           'singles_confirmed': 0, 'singles_refused': 0, 'singles_undecided': 0, 'node_prunes': 0,
           'q_confirmed': 0, 'q_refused': 0, 'q_undecided': 0, 'q_unreplayed': 0,
           'uncertified': 0, 'restored': 0, 'failures': []}
    single = {}                                  # node -> candidates with a checked certificate
    for no, line in enumerate(lines, 1):
        f = line.split()
        if not f:
            continue
        out['lines'] += 1
        try:
            if f[0] == 'Q':
                if len(f) != 12:
                    raise Bad('fields')
                t, L, n = int(f[1]), int(f[2]), int(f[3])
                pre = [] if f[4] == '-' else [int(x) for x in f[4].split(',')]
                if not (1 <= t <= 30 and L >= 1):
                    raise Bad('t or L')
                check_q(t, L, n, pre, f[5], int(f[6]), f[7], f[8], int(f[9]), int(f[10]), int(f[11]), out)
                continue
            tag, t, L, n = f[0], int(f[1]), int(f[2]), int(f[3])
            if n < 2 or n > t or L < 1 or len(f) < 6:
                raise Bad('t, L, n or fields')
            pre = [int(x) for x in f[4].split(',')]
            node = (t, L, n, tuple(pre))
            rest = f[5:]
            if tag == 'P':
                if len(rest) != 1 or proves(t, L, pre, n, rest[0])[0] != 'all':
                    raise Bad('not a certificate for the node')
                out['node_prunes'] += 1
            elif tag == 'S':
                site, e, o, cert = rest[0], int(rest[1]), rest[2], rest[3]
                if len(rest) != 4 or site not in SITES or o not in 'crux':
                    raise Bad('fields')
                if o == 'c':
                    if not covers(proves(t, L, pre, n, cert, e), e):
                        raise Bad('the certificate does not cover the candidate')
                    single.setdefault(node, set()).add(e)
                    out['singles_confirmed'] += 1
                elif o == 'r':
                    if not valid(t, L, pre, n, e):
                        raise Bad('a kept candidate without n distinct real roots in (0, 4)')
                    out['singles_refused'] += 1
                elif o == 'u':
                    out['singles_undecided'] += 1
                else:
                    out['uncertified'] += 1
            elif tag == 'R':
                if len(rest) != 10:
                    raise Bad('fields')
                fmin, fmax, nmin, nmax = (int(x) for x in rest[:4])
                done = single.get(node, ())
                for side, (o, b, cert) in (('lo', rest[4:7]), ('hi', rest[7:10])):
                    b = int(b)
                    lo_side = side == 'lo'
                    new, old = (nmin, fmin) if lo_side else (nmax, fmax)
                    if o == '-':
                        if not lo_side or fmin > 1 or nmin != fmin:
                            raise Bad('nothing proposed, yet something changed')
                        continue
                    if o == 'x':
                        if new != old:
                            raise Bad('an uncertified side moved')
                        out['uncertified'] += 1
                        continue
                    if o not in 'cru' or (o == 'c') != (new == old) or (lo_side and new > old) or \
                            (not lo_side and new < old):
                        raise Bad('outcome and range do not agree')
                    if cert == '-':
                        what = ('le', 0) if lo_side else None
                    else:
                        what = proves(t, L, pre, n, cert, b)
                    if what is None or what[0] != ('le' if lo_side else 'ge') or what[1] != b:
                        raise Bad(f'{side}: certificate proves {what}, record says {b}')
                    gap = range(b + 1, new) if lo_side else range(new + 1, b)
                    if len(gap) > 64 or any(e not in done for e in gap):
                        raise Bad(f'{side}: candidates between the certificate and the range have no certificate')
                    if o == 'r':
                        if not valid(t, L, pre, n, new):
                            raise Bad(f'{side}: the restored end does not have n distinct real roots in (0, 4)')
                        out['sides_refused'] += 1
                    elif o == 'u':
                        out['sides_undecided'] += 1
                    else:
                        out['sides_confirmed'] += 1
                if nmax >= nmin:
                    out['restored'] += (nmax - nmin + 1) - max(0, fmax - fmin + 1)
                out['ranges'] += 1
                single.pop(node, None)
            else:
                raise Bad('unknown line')
        except (Bad, ValueError, IndexError) as e:
            out['failures'].append((no, f'{type(e).__name__}: {e}'))
    return out


def main(argv):
    if len(argv) < 2 or argv[1].startswith('-'):
        print(__doc__)
        return 2
    try:
        with open(argv[1], encoding='ascii') as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeError) as e:
        print(f'cannot read {argv[1]}: {e}', file=sys.stderr)
        return 2
    out = replay(lines)
    if '--json' in argv[2:]:
        print(json.dumps(out, indent=1))
    else:
        print(' '.join(f'{k}={v}' for k, v in out.items() if k != 'failures'), f'failures={len(out["failures"])}')
        for no, why in out['failures'][:20]:
            print(f'  line {no}: {why}')
        if out['uncertified']:
            print(f'  {out["uncertified"]} decisions stand without a certificate: this run is not certified')
    return 1 if out['failures'] else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
