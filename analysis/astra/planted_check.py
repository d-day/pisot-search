#!/usr/bin/env python3
"""Completeness test for verify.check: it must never lose a real Pisot polynomial.

  python3 analysis/astra/planted_check.py                  # about 2 minutes
  python3 analysis/astra/planted_check.py --mutations      # also: does the test notice a broken walk?

Collects monic integer unit polynomials P that are Pisot (one root outside the
unit circle, none on it, that root real and > 1) from three sources:

  small   every P of degree 4..6 with coefficients in -3..3
  random  random P of degree 7..12
  family  z^n B(z) + C(z) for small B and C, n up to 34, with any factor
          shared with the reciprocal divided out (degrees up to 38)

For each P it derives D = P* - sP, reads off (case, delta, Q, k) and runs
verify.check on that Q in two ways:

  path    along P's own coefficients only (control=P). Every condition the
          walk applies must hold on that path. Cheap at any degree.
  full    the whole walk, for degree up to --full-degree and capped at --cap
          prefixes. P must be among the polynomials it leaves.

The walk is sound only if no P is lost either way. This uses no search code,
no ledger and no pisot_solver. Pisot-ness is decided by the exact Schur-Cohn
recursion in verify.outside. Exit code 1 if any P is lost.
"""
import argparse, collections, itertools, os, random, sys, traceback
from fractions import Fraction
from math import comb

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import verify


def is_pisot(P):
    """P descending, monic, |P(0)| = 1. None when the exact count meets a tie."""
    if sum(P) >= 0:                        # the one outside root is real and > 1 only if P(1) < 0
        return False
    try:                                   # cheap count first; it is only trusted when
        if verify.outside(verify.mul(P, [2, 1])) != 1:   # the resultant below is nonzero
            return False
    except ArithmeticError:
        return None
    return verify.resultant(P, P[::-1]) != 0   # no root shared with the reciprocal, so none on the circle


def poly_divmod(a, b):
    """Descending Fraction lists."""
    a = a[:]
    q = []
    while len(a) >= len(b):
        f = a[0] / b[0]
        q.append(f)
        a = [x - f * y for x, y in zip(a, b + [0] * (len(a) - len(b)))][1:]
    return q, a


def strip_reciprocal_part(P):
    """Divide out gcd(P, P*): cyclotomic and other self-reciprocal factors."""
    a, b = [Fraction(x) for x in P], [Fraction(x) for x in P[::-1]]
    while b:
        _, r = poly_divmod(a, b)
        while r and r[0] == 0:
            r = r[1:]
        a, b = b, r
    if len(a) == 1:
        return P
    g = [x / a[0] for x in a]
    q, r = poly_divmod([Fraction(x) for x in P], g)
    if any(r) or any(x.denominator != 1 for x in q):
        return None
    return [int(x) for x in q]


def unlift(a):
    """Inverse of verify.lift: palindromic a of even degree 2t -> Q descending, or None."""
    Q = []
    a = list(a)
    while a:
        if a != a[::-1]:
            return None
        Q.append(a[0])
        a = [x - a[0] * comb(len(a) - 1, i) for i, x in enumerate(a)][1:-1]
    return Q


def divide_linear(a, root):
    """a ascending divided by (z - root); None if not exact."""
    q, rem = verify.divlin(a[::-1], root)
    return None if rem else q[::-1]


def setup(P):
    """P descending -> (case, delta, Q, k), or a string saying why not."""
    s = P[-1]
    D = [x - s * y for x, y in zip(P, P[::-1])]   # ascending coefficients of P* are P descending
    if D[0] != 0 or D[-1] != 0:
        return 'D does not vanish at 0 and infinity'
    H = D[1:-1]                                   # D / z, degree d - 2
    if s == 1:
        case, A = 'A', divide_linear(H, 1)
        if A is None:
            return 'case A without the factor z - 1'
    else:
        case, A = 'B', [-x for x in H]
    delta = 0
    if (len(A) - 1) % 2:
        A2 = divide_linear(A, -1)
        if A2 is None:
            return 'odd degree without the factor z + 1'
        A, delta = A2, 1
    Q = unlift(A)
    if Q is None:
        return 'D/z is not a polynomial in z + 1/z + 2'
    if Q[0] != -D[1]:
        return 'leading coefficient of Q is not -D_1'
    return case, delta, Q, P[1]


def sources(a):
    rng = range(-a.coef, a.coef + 1)
    for d in range(4, 7):
        for mid in itertools.product(rng, repeat=d - 1):
            for s in (1, -1):
                yield 'small', [1, *mid, s]
    r = random.Random(a.seed)
    for _ in range(a.random):
        d = r.randint(7, 12)
        yield 'random', [1, *(r.randint(-4, 4) for _ in range(d - 1)), r.choice((1, -1))]
    seen = set()
    Bs = [[1, *m] for n in (2, 3) for m in itertools.product(range(-2, 3), repeat=n)]
    Cs = [list(m) for n in (1, 2, 3) for m in itertools.product(range(-2, 3), repeat=n)
          if m[0] and abs(m[-1]) == 1]
    for n in range(2, a.family_n + 1):
        for B in Bs:
            for C in Cs:
                P = B + [0] * n
                for i, c in enumerate(C):
                    P[len(P) - len(C) + i] += c
                P = strip_reciprocal_part(P)
                if P is None or len(P) < 5 or tuple(P) in seen:
                    continue
                seen.add(tuple(P))
                yield 'family', P


def where(e):
    tb = [f for f in traceback.extract_tb(e.__traceback__) if f.filename.endswith('verify.py')]
    return f'{type(e).__name__} at verify.py:{tb[-1].lineno}' if tb else type(e).__name__


def run(check, a, quiet=False):
    """Returns (tallies, lost list)."""
    n = collections.Counter()
    shape = collections.Counter()
    lost = []
    for src, P in sources(a):
        n['tried'] += 1
        ok = is_pisot(P)
        if ok is None:
            n['skipped: root count tie'] += 1
        if not ok:
            continue
        n['pisot'] += 1
        if n['pisot'] % 500 == 0:
            print('...', n['pisot'], 'Pisot polynomials so far', file=sys.stderr, flush=True)
        st = setup(P)
        if isinstance(st, str):
            n['SETUP FAILED: ' + st] += 1
            lost.append(('setup', P, st))
            continue
        case, delta, Q, k = st
        if Q[0] <= 0:
            n['SETUP FAILED: L <= 0'] += 1
            lost.append(('setup', P, st))
            continue
        d = len(P) - 1
        band = '4-6' if d <= 6 else '7-12' if d <= 12 else '13-20' if d <= 20 else '21-38'
        special = [y for y in (1, 2, 3) if verify.divlin(Q, y)[1] == 0]
        for mode in a.modes:
            if mode == 'full' and d > a.full_degree:
                continue
            info = {}
            try:
                if mode == 'path':
                    unres, nodes, _ = check(case, delta, Q, k=k, control=P, info=info)
                else:
                    unres, nodes, _ = check(case, delta, Q, k=k, max_prefixes=a.cap, info=info)
            except Exception as e:
                n[f'{mode}: no answer ({where(e)})'] += 1
                continue
            if info.get('complete'):
                if P in info['candidates']:
                    n[f'{mode}: kept'] += 1
                    if mode == 'path':
                        shape[(src, band, case, delta)] += 1
                        shape['L = 1' if Q[0] == 1 else 'L = 2..5' if Q[0] <= 5 else 'L > 5'] += 1
                        shape['trace < 0' if k > 0 else 'trace >= 0'] += 1
                        if special:
                            shape['Q has a root at 1, 2 or 3'] += 1
                    continue
            elif unres:
                n[f'{mode}: no answer ({"cap" if nodes > 0 else "no free pole"})'] += 1
                continue
            n[f'{mode}: LOST'] += 1
            lost.append((mode, P, st))
            if not quiet:
                print('LOST', mode, P, st, flush=True)
    return n, shape, lost


MUTATIONS = [   # (what is broken, text in verify.py, replacement)
    ('mass at -1 doubled', 'fixed.append((0,F(1,abs(q[-1])*(1+(case==\'A\')))))',
     'fixed.append((0,F(2,abs(q[-1])*(1+(case==\'A\')))))'),
    ('mass at +1 doubled', 'fixed.append((4,F(1,sum(A))))', 'fixed.append((4,F(2,sum(A))))'),
    ('cyclotomic pair mass doubled', 'fixed.append((y,F(2,gcd(a,b))))', 'fixed.append((y,F(4,gcd(a,b))))'),
    ('AM-GM bound doubled', 'bound=(F(N*left,2*scale)-s*mass)/b+offset',
     'bound=(F(2*N*left,2*scale)-s*mass)/b+offset'),
    ('mass product bound without the L^2', 'prod=F(1,L*L*abs(resultant(h,derivative[::-1])))',
     'prod=F(1,abs(resultant(h,derivative[::-1])))'),
    ('moment matrix shift subtracted', 'x*2**48+int(i==j)*den', 'x*2**48-int(i==j)*den*2**47'),
    ('moment range halved', 'lo,hi=offset-mass,offset+mass', 'lo,hi=offset-mass/2,offset+mass/2'),
    ('trace term off by one', 'f0=F(2*A[1],L*L)-F(2*(k+(case==\'A\')),L)-1',
     'f0=F(2*A[1],L*L)-F(2*(k+1+(case==\'A\')),L)-1'),
]


def mutated_check(old, new):
    src = open(os.path.join(HERE, 'verify.py')).read()
    assert src.count(old) == 1, old
    ns = {'__name__': 'verify_mutant', '__file__': os.path.join(HERE, 'verify.py')}
    exec(compile(src.replace(old, new), 'verify.py', 'exec'), ns)
    return ns['check']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--coef', type=int, default=3)
    ap.add_argument('--random', type=int, default=20000)
    ap.add_argument('--family-n', type=int, default=34)
    ap.add_argument('--cap', type=int, default=300, help='prefix cap for the full walk')
    ap.add_argument('--full-degree', type=int, default=8, help='run the full walk up to this degree')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--mutations', action='store_true')
    a = ap.parse_args()
    a.modes = ('path', 'full')
    n, shape, lost = run(verify.check, a)
    for k in sorted(n, key=str):
        print(f'{n[k]:8d}  {k}')
    print('kept on its own path, by source / degree / case / delta:')
    for k in sorted(k for k in shape if isinstance(k, tuple)):
        print(f'{shape[k]:8d}  {k[0]:6s} degree {k[1]:5s} case {k[2]} delta {k[3]}')
    for k in sorted(k for k in shape if isinstance(k, str)):
        print(f'{shape[k]:8d}  {k}')
    import contextlib, io
    with contextlib.redirect_stdout(io.StringIO()):
        verify.controls()   # asserts that the walk keeps each one on its own path
    print('negative trace: the walk keeps the known trace -1 (degree 16), -2 (degree 38) '
          'and -3 (degree 72, three polynomials) Pisot polynomials on their own paths')
    if a.mutations:
        print('deliberately broken walks (each should lose some P):')
        a.modes, a.random, a.family_n = ('path',), 0, min(a.family_n, 12)
        for name, old, new in MUTATIONS:
            m, _, mlost = run(mutated_check(old, new), a, quiet=True)
            print(f'{len(mlost):8d}  lost with: {name}')
    return 1 if lost else 0


if __name__ == '__main__':
    sys.exit(main())
