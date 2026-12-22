#!/usr/bin/env python3
"""Review tools for the L = 1 claim (docs/ASTRA-Round-2.md section 3).

  python3 analysis/astra/l1_check.py formulas   # the discriminant and resultant formulas, against exact values
  python3 analysis/astra/l1_check.py sieve      # the enumeration, redone a different way
  python3 analysis/astra/l1_check.py premises   # the component lemma and the mass bounds on real Pisot polynomials

The claim: a Pisot unit of trace -2 and degree <= 37 cannot have L = 1, so the
worker need not search L = 1. ASTRA's proof lists every product of distinct
cyclotomic polynomials that could be the denominator and excludes each with a
lower bound on the total pole mass (cyclo2.py in docs/ASTRA-Round-2.zip).

  formulas   |disc Phi_m| and |Res(Phi_a, Phi_b)| as cyclo2.py computes them,
             against exact integer values.
  sieve      counts the index sets by dynamic programming, lists them with a
             different search order and exact pruning, and excludes them with
             separate code that uses exact discriminants and resultants, not the
             closed formulas. Compares with cyclo2.py set by set.
  premises   on real Pisot unit polynomials with L = 1: total mass, the mass of
             each component (a positive integer, even when the lemma says so),
             the bound for each orbit, and that neither sieve excludes them.

Needs mpmath. Uses no search code and no ledger.
"""
import argparse, cmath, collections, math, os, sys, zipfile

from mpmath import mp, iv

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import verify
import planted_check as pc
import caps_check

ARCHIVE = os.path.join(ROOT, 'docs', 'ASTRA-Round-2.zip')
EXPECTED = {(1, 16): (20, 125), (2, 38): (2746, 13339), (3, 72): (503795, 2190272)}   # the note's table


def astra_module():
    """cyclo2.py from the archive, loaded without running its main block."""
    ns = {'__name__': 'cyclo2'}
    exec(compile(zipfile.ZipFile(ARCHIVE).read('cyclo2.py').decode(), 'cyclo2.py', 'exec'), ns)
    return ns


def totients(n):
    a = list(range(n + 1))
    for p in range(2, n + 1):
        if a[p] == p:
            for i in range(p, n + 1, p):
                a[i] -= a[i] // p
    return a


def mobius(m):
    out = 1
    p = 2
    while p * p <= m:
        if m % p == 0:
            m //= p
            if m % p == 0:
                return 0
            out = -out
        p += 1
    return -out if m > 1 else out


_PHI = {}


def cyclotomic(m):
    """Phi_m, descending integer coefficients, by exact division of z^m - 1."""
    if m not in _PHI:
        num = [1] + [0] * (m - 1) + [-1]
        for d in range(1, m):
            if m % d == 0:
                den = cyclotomic(d)
                q = []
                num = num[:]
                while len(num) >= len(den):
                    q.append(num[0])
                    num = [x - num[0] * y for x, y in zip(num, den + [0] * (len(num) - len(den)))][1:]
                assert not any(num)
                num = q
        _PHI[m] = num
    return _PHI[m]


def primitive_roots(m):
    return [cmath.exp(2j * cmath.pi * a / m) for a in range(1, m + 1) if math.gcd(a, m) == 1]


_RES = {}


def res_exact(a, b):
    """|Res(Phi_a, Phi_b)|. Small values: the product of Phi_b over the roots of Phi_a in double
    precision, rounded (the error is far below 1/2). Large values: the exact Sylvester determinant."""
    key = (min(a, b), max(a, b))
    if key not in _RES:
        lo, hi = key
        coef = cyclotomic(hi)
        val = 1.0
        for z in primitive_roots(lo):
            acc = 0j
            for c in coef:
                acc = acc * z + c
            val *= abs(acc)
        if val < 1e4:
            assert abs(val - round(val)) < 1e-6, (a, b, val)
            _RES[key] = round(val)
        else:
            _RES[key] = abs(verify.resultant(cyclotomic(lo), cyclotomic(hi)))
            assert abs(val / _RES[key] - 1) < 1e-9, (a, b, val)
    return _RES[key]


_DISC = {}


def disc_exact(m):
    if m not in _DISC:
        p = cyclotomic(m)
        n = len(p) - 1
        _DISC[m] = abs(verify.resultant(p, [c * (n - i) for i, c in enumerate(p[:-1])])) if n > 1 else 1
    return _DISC[m]


def cmd_formulas(a):
    ns = astra_module()
    tot = totients(2 * 36 * 36)
    assert all(tot[m] ** 2 * 2 >= m for m in range(1, len(tot)))             # phi(m)^2 >= m/2
    assert all(ns['phi'](m) == tot[m] and ns['mu'](m) == mobius(m) for m in range(1, 400))
    bank = [m for m in range(1, len(tot)) if tot[m] <= 36]
    print(f'{len(bank)} indices have phi(m) <= 36; the largest is {max(bank)}')
    for m in bank:
        assert ns['disc'](m) == disc_exact(m), m
    print('|disc Phi_m| formula equals the exact integer discriminant for all of them')
    small = [m for m in bank if m <= 40]
    for i, x in enumerate(small):                # the rounded product against the exact Sylvester determinant
        for y in small[i + 1:]:
            assert abs(verify.resultant(cyclotomic(x), cyclotomic(y))) == res_exact(x, y), (x, y)
    n = 0
    for i, x in enumerate(bank):
        for y in bank[i + 1:]:
            assert ns['pair'](x, y) == res_exact(x, y), (x, y)
            n += 1
    print(f'|Res(Phi_a, Phi_b)| formula equals the computed resultant for all {n} pairs')


# ---------------------------------------------------------------- the sieve, redone

def mass_floor(S, eps):
    """Lower bound for the total mass of the index set S (1 added in case A): the sum over
    components of the least allowed integer. Exact discriminants and resultants."""
    idx = list(S) + ([1] if eps else [])
    parent = {m: m for m in idx}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    R = {m: disc_exact(m) for m in idx}
    for i, x in enumerate(idx):
        for y in idx[i + 1:]:
            r = res_exact(x, y)
            if r > 1:
                parent[find(x)] = find(y)
                R[x] *= r
                R[y] *= r
    comp = collections.defaultdict(list)
    for m in idx:
        comp[find(m)].append(m)
    total = 0
    for part in comp.values():
        low = iv.mpf(0)
        for m in part:
            f = len(cyclotomic(m)) - 1
            low += f * iv.exp(-iv.log(iv.mpf(R[m])) / f)            # f * R^(-1/f)
        c = max(1, int(mp.ceil(mp.mpf(low.a) - mp.mpf(10) ** -40)))     # mass is a positive integer
        if all(m != 1 and m & (m - 1) for m in part):                # J(1) odd: the mass is even
            c += c % 2
        total += c
    return total


def cmd_sieve(a):
    iv.prec = 200
    ns = astra_module()
    for k, d in [(1, 16), (2, 38)] + ([(3, 72)] if a.trace3 else []):
        N = d - 2
        tot = totients(2 * N * N)
        items = [(m, tot[m], -mobius(m)) for m in range(2, len(tot)) if tot[m] <= N]
        # 1. count the sets with positive total mass, by dynamic programming over (degree, r)
        dp = collections.Counter({(0, 0): 1})
        for m, f, g in items:
            new = collections.Counter(dp)
            for (s, r), c in dp.items():
                if s + f <= N:
                    new[(s + f, r + g)] += c
            dp = new
        count = {eps: sum(c for (s, r), c in dp.items() if s + eps <= N and 2 * (r - k - eps) - 1 >= 1)
                 for eps in (1, 0)}
        assert (count[1], count[0]) == EXPECTED[(k, d)], (k, d, count)
        print(f'trace -{k}, degree <= {d}: {count[1]} index sets in case A and {count[0]} in case B '
              f'have positive mass, as in the note')
        if k == 3:
            continue
        # 2. list them: indices in increasing order, pruned by the exact best reachable r
        best = [[0] * (N + 1) for _ in range(len(items) + 1)]
        for i in range(len(items) - 1, -1, -1):
            m, f, g = items[i]
            for left in range(N + 1):
                best[i][left] = max(best[i + 1][left], g + best[i + 1][left - f] if f <= left else -99)
        sets = []

        def walk(i, left, r, S):
            if r + best[i][left] < k + 1:
                return
            if i == len(items):
                for eps in (1, 0):
                    if left >= eps and 2 * (r - k - eps) - 1 >= 1:
                        sets.append((eps, d - left + eps, tuple(S), 2 * (r - k - eps) - 1))
                return
            m, f, g = items[i]
            if f <= left:
                S.append(m)
                walk(i + 1, left - f, r + g, S)
                S.pop()
            walk(i + 1, left, r, S)

        sys.setrecursionlimit(10000)
        walk(0, N, 0, [])
        assert collections.Counter(e for e, *_ in sets) == collections.Counter({1: count[1], 0: count[0]})
        # 3. exclude each with separate code, and compare with cyclo2.py set by set
        kept, differ = [], 0
        for eps, deg, S, W in sets:
            mine = mass_floor(S, eps) <= W
            theirs = ns['passes'](list(S) + ([1] if eps else []), W)
            differ += mine != theirs
            if mine or theirs:
                kept.append(('A' if eps else 'B', deg, S))
        print(f'  {len(sets)} sets listed again and tested: {len(kept)} not excluded, '
              f'{differ} where the two tests disagree')
        for case, deg, S in kept:
            print(f'  not excluded: case {case}, degree {deg}, indices {list(S)}')
        assert differ == 0 and len(kept) == 1 and kept[0][1] == d
        print(f'  so no L = 1 denominator of trace -{k} exists below degree {d}')


# ---------------------------------------------------------------- premises on real Pisot polynomials

def premises_one(P, st, ns, stats):
    case, delta, Q, k = st
    eps, deg = int(case == 'A'), len(P) - 1
    s = P[-1]
    Dasc = [x - s * y for x, y in zip(P, P[::-1])]
    Ddesc, Hdesc = Dasc[::-1], Dasc[1:-1][::-1]
    if Hdesc[0] < 0:
        Hdesc = [-x for x in Hdesc]
    n = len(Hdesc) - 1
    tot = totients(2 * n * n)
    tol = mp.mpf(10) ** -25
    S = [m for m in range(1, len(tot)) if tot[m] <= n
         and abs(mp.polyval(Hdesc, mp.expjpi(mp.mpf(2) / m))) < tol]
    assert sum(tot[m] for m in S) == n, 'H is not a product of distinct cyclotomic polynomials'
    assert (1 in S) == bool(eps)
    r = -sum(mobius(m) for m in S if m > 1)
    W = 2 * (r - k - eps) - 1
    mass = {}
    for m in S:
        total = mp.mpf(0)
        for a in range(1, m + 1):
            if math.gcd(a, m) == 1:
                z = mp.expjpi(mp.mpf(2 * a) / m)
                x = -mp.polyval(P[::-1], z) / (z * mp.polyval(Ddesc, z, derivative=True)[1])
                assert abs(mp.im(x)) < tol and mp.re(x) > 0, 'mass not positive'
                total += mp.re(x)
        mass[m] = total
    assert abs(mp.fsum(mass.values()) - W) < tol, 'total mass is not 2(r - k - [A]) - 1'
    # each orbit: mass >= f (disc * product of resultants)^(-1/f)
    for m in S:
        R = disc_exact(m)
        for j in S:
            if j != m:
                R *= res_exact(m, j)
        f = tot[m]
        ratio = mass[m] / (f * mp.mpf(R) ** (-mp.mpf(1) / f))
        assert ratio > 1 - tol, 'orbit mass below its bound'
        stats['orbit'].append(ratio)
    # components: positive integer mass, even when no index is 1 or a power of 2
    seen = set()
    for m in S:
        if m in seen:
            continue
        part, todo = [], [m]
        while todo:
            x = todo.pop()
            if x in seen:
                continue
            seen.add(x)
            part.append(x)
            todo += [j for j in S if j not in seen and res_exact(x, j) > 1]
        total = mp.fsum(mass[x] for x in part)
        assert total > 0.5 and abs(total - mp.nint(total)) < tol, 'component mass is not a positive integer'
        stats['components'] += 1
        if all(x != 1 and x & (x - 1) for x in part):
            assert int(mp.nint(total)) % 2 == 0, 'component mass should be even'
            stats['components that must be even'] += 1
            stats['  of those, mass exactly 2'] += int(mp.nint(total)) == 2
        stats['components of mass exactly 1'] += int(mp.nint(total)) == 1
    idx = [m for m in S if m > 1]
    assert mass_floor(idx, eps) <= W, 'the redone sieve would exclude a real Pisot polynomial'
    assert ns['passes'](idx + ([1] if eps else []), W), 'cyclo2.py would exclude a real Pisot polynomial'
    stats['floor'].append((W, mass_floor(idx, eps)))


def cmd_premises(a):
    mp.dps = 40
    iv.prec = 200
    ns = astra_module()
    stats = collections.defaultdict(int)
    stats['orbit'], stats['floor'] = [], []
    n, failures, traces = collections.Counter(), [], collections.Counter()
    gen = caps_check.itertools_chain(caps_check.controls(), pc.sources(
        argparse.Namespace(coef=3, random=a.random, family_n=a.family_n, seed=1)))
    for src, P in gen:
        if not pc.is_pisot(P):
            continue
        st = pc.setup(P)
        if isinstance(st, str) or st[2][0] != 1:
            continue
        n['Pisot unit polynomials with L = 1'] += 1
        try:
            premises_one(P, st, ns, stats)
        except AssertionError as e:
            failures.append((str(e), P))
            print('FAILED', e, P, flush=True)
            continue
        traces['trace < 0' if st[3] > 0 else 'trace >= 0'] += 1
        n[f'  case {st[0]}'] += 1
    for key in n:
        print(f'{n[key]:8d}  {key}')
    for key in sorted(traces):
        print(f'{traces[key]:8d}  {key}')
    print(f'{len(failures):8d}  FAILED')
    for key in ('components', 'components of mass exactly 1', 'components that must be even',
                '  of those, mass exactly 2'):
        print(f'{stats[key]:8d}  {key}')
    print(f'orbit mass / its bound: min {float(min(stats["orbit"])):.6g} over {len(stats["orbit"])} orbits, '
          f'within 1e-9 of 1 in {sum(1 for x in stats["orbit"] if x < 1 + 1e-9)}')
    print(f'mass floor from the sieve equals the true total mass in '
          f'{sum(1 for w, f in stats["floor"] if w == f)} of {len(stats["floor"])} polynomials')
    return 1 if failures else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['formulas', 'sieve', 'premises'])
    ap.add_argument('--trace3', action='store_true', help='sieve: also count the trace -3 sets through degree 72')
    ap.add_argument('--random', type=int, default=20000)
    ap.add_argument('--family-n', type=int, default=34)
    a = ap.parse_args()
    return {'formulas': cmd_formulas, 'sieve': cmd_sieve, 'premises': cmd_premises}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
