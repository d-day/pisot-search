"""Replay the decision record of ENUM_Q_BACKBONE_MARGINS (enum_q.c, a14x_*) with Python integers.

  python3 analysis/a14_exact_replay.py RECORD [--json]

enum_q writes the record when ENUM_Q_BACKBONE_MARGINS=1 and ENUM_Q_BACKBONE_MARGINS_LOG=<path> are set. By default
it holds every decision that was not a plain confirmation; with ENUM_Q_BACKBONE_MARGINS_LOG_ALL=1 it holds
every decision. Design and proofs: docs/reviews/elbowroom_backbone_proven_margins_design.md.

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

A refusal (r) is checked too: the kept candidate must have n distinct real roots in (0, 4) by a Sturm
count. Exit status: 0 every line checks, 1 a line fails, 2 the file cannot be read as a record.
Lines with outcome x are counted as uncertified; they are not failures of the replay, but a run that
has any is not a certified run.
"""
import json
import sys
from fractions import Fraction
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


def replay(lines):
    """Check every line. Returns a dict of counts and the list of failures (line number, reason)."""
    out = {'lines': 0, 'ranges': 0, 'sides_confirmed': 0, 'sides_refused': 0, 'sides_undecided': 0,
           'singles_confirmed': 0, 'singles_refused': 0, 'singles_undecided': 0, 'node_prunes': 0,
           'uncertified': 0, 'restored': 0, 'failures': []}
    single = {}                                  # node -> candidates with a checked certificate
    for no, line in enumerate(lines, 1):
        f = line.split()
        if not f:
            continue
        out['lines'] += 1
        try:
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
