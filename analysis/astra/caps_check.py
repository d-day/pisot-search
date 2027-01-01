#!/usr/bin/env python3
"""Review tools for ASTRA's whole-branch L caps (docs/ASTRA-branches.md).

  python3 analysis/astra/caps_check.py witnesses   # the 48 certificates, recomputed by separate code
  python3 analysis/astra/caps_check.py kernel      # the kernel facts of section 5, for M = 6..60
  python3 analysis/astra/caps_check.py premises    # sections 1-4 tested on real Pisot polynomials

ASTRA's own checker (check_branches.py in docs/ASTRA-branches.zip) certifies the
final inequality. It does not test what the inequality rests on. This file does:

  witnesses  recomputes each certificate from the formulas in the write-up, with
             logarithms enclosed by mpmath interval arithmetic instead of ASTRA's
             series, and checks the table against ASTRA_EXCL_L in worker.py.
  kernel     builds the interpolating kernel K_M directly from its definition and
             compares it with the closed forms the certificate uses.
  premises   takes real Pisot unit polynomials of any trace and checks, on each
             one, every fact the proof uses: the first-moment identity, the
             resultant bound, the derivative product, each mass floor, each floor
             at an absent site, the AM-GM step, the energy inequality, and that
             the final certificate expression is not negative.

Needs mpmath. Uses no search code and no ledger.
"""
import argparse, ast, collections, csv, io, json, os, sys, zipfile
from fractions import Fraction as Fr

import mpmath
from mpmath import mp, iv, libmp

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import verify
import planted_check as pc


class CheckFailed(AssertionError):
    """A proof condition failed. Raised explicitly, so `python -O` cannot skip it (review A.10)."""


def need(cond, *why):
    if not cond:
        raise CheckFailed(*why)

ARCHIVE = os.path.join(ROOT, 'docs', 'ASTRA-branches.zip')
COS3 = [Fr(1), Fr(1, 2), Fr(-1, 2), Fr(-1), Fr(-1, 2), Fr(1, 2)]   # cos(k pi/3)
COS4 = [Fr(1), Fr(0), Fr(-1), Fr(0)]                                 # cos(k pi/2)

# ---------------------------------------------------------------- exact certificate

iv.prec = 200
_LOG = {}


def log_bounds(x):
    """(lower, upper) Fractions enclosing log x."""
    x = Fr(x)
    if x not in _LOG:
        lo, hi = iv.log(iv.mpf(x.numerator) / iv.mpf(x.denominator))._mpi_
        _LOG[x] = Fr(*libmp.to_rational(lo)), Fr(*libmp.to_rational(hi))
    return _LOG[x]


def log_up(c, x):
    """Upper bound for c * log x."""
    return c * log_bounds(x)[1 if c >= 0 else 0] if c else Fr(0)


def weight_lower(M, k):
    """Lower bound for the kernel weight w_k (exact for k = 1): section 5."""
    j = min(k, M - k)
    diff = sum(Fr(j * j, i * (M * M * i * i - j * j)) - Fr(1, i * (M * M * i * i - 1)) for i in range(1, 11))
    return max(Fr(0), Fr(1, k) - Fr(2, M)) + Fr(2 * (M - k), M * M) * diff


def cert(n, d, L, f, g, M, lam, mu, nu, P0, h, k=2):
    """Upper bound for the quantity that is >= 0 for every Pisot unit of trace -k in the cell.

    n = 2t + (1 in case A), d = delta, f / g = cube / fourth root pair removed,
    lam, mu, nu = extra charges, P0 = coefficients of the squared polynomial,
    h = tangent point. Returns (bound, slope condition holds)."""
    eps = n % 2
    N = n - 2 * f - 2 * g
    a, b, c = d + lam, 2 * f + mu, 2 * g + nu
    T = N + (a + b + c) / 2
    S = a * a / 4 + (b * b + c * c) / 8
    J = N + d * lam + f * mu + g * nu
    U = (n + d + 2) + N + lam + mu + nu - J
    w1 = 1 - Fr(2, M)
    r = [sum(P0[i] * P0[i + j] for i in range(len(P0) - j)) for j in range(M - 1)]
    B = T * T / M - N - S
    z = B + max(B, 0) * Fr(2, M * M - 1) + log_up(N + S, M)          # p T^2 - v (N + S)
    z += log_up(-b * b / 16, 3) + log_up(-(a * c / 4 + c * c / 8), 2)   # - I
    z += N * r[0]
    for j in range(2, M - 1):
        z += r[j] ** 2 / weight_lower(M, j) - (a + b * COS3[j % 6] + c * COS4[j % 4]) * r[j]
    C = k - d - f + a / 2 + b / 4
    z += w1 * h * h - 2 * w1 * h * (C + Fr(L, 2) - r[1] / w1) + r[1] ** 2 / w1 - (a + b / 2) * r[1]
    z += log_up(U, L) + log_up(-J, w1 * h) - J
    z += log_up(lam, lam) if d else log_up(-lam * (1 - g), 2)
    z += (log_up(mu, mu / 2) + log_up(mu / 2, 3)) if f else log_up(-mu * eps / 2, 3)
    if nu:
        z += log_up(nu, nu) if g else log_up(-nu, 2)
    return z, U / L < w1 * h


def row_args(row):
    m = 10 ** 6
    lam, mu, *p = [Fr(x, m) for x in row['v']]
    nu = p.pop(0) if 'g4' in row else Fr(0)
    return dict(n=row['n'], d=row['d'], L=row['L'], f=row['f'], g=row.get('g4', 0), M=row['M'],
                lam=lam, mu=mu, nu=nu, P0=p, h=Fr(row['h'], m))


def worker_literal(name):
    tree = ast.parse(open(os.path.join(ROOT, 'muse-resume', 'pipeline', 'worker.py')).read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == name:
            return ast.literal_eval(node.value)


def check_rows(rows, cells_wanted):
    """Every row a valid certificate, and every factor case of every cell covered.
    Returns {(t, case, delta): (first excluded L, least negative bound)}."""
    cells = collections.defaultdict(dict)
    for row in rows:
        args = row_args(row)
        need(len(args['P0']) == args['M'] - 1 and args['lam'] > 0 and args['mu'] > 0 and args['nu'] >= 0 and args['h'] > 0,
             'invalid weights', row)
        need(args['n'] - 2 * args['f'] - 2 * args['g'] >= 1 and args['L'] >= 2 and args['M'] >= 4)
        if 'g4' in row:            # the fourth-root split is only justified for B, delta 0, no cube pair
            need(row['n'] % 2 == row['d'] == row['f'] == 0)
        bound, slope = cert(**args)
        need(bound < 0 and slope, row)
        key, tag = (row['n'], row['d']), (row['f'], row.get('g4'))
        need(tag not in cells[key])
        cells[key][tag] = (row['L'], bound)
    need(set(cells) == set(cells_wanted))
    table = {}
    for (n, d), tags in sorted(cells.items()):
        # every factor case: cube pair absent / present; when absent, optionally fourth pair absent / present
        need(set(tags) in ({(0, None), (1, None)}, {(0, 0), (0, 1), (1, None)}), (n, d, set(tags)))
        (L,) = {L for L, _ in tags.values()}
        table[(n // 2, 'A' if n % 2 else 'B', d)] = (L, max(b for _, b in tags.values()))
    return table


def cmd_witnesses(a):
    z = zipfile.ZipFile(ARCHIVE)
    rows = json.load(z.open('witnesses.json'))
    shipped = {(int(r['t']), r['case'][0], int(r['case'][1])): r
               for r in csv.DictReader(io.TextIOWrapper(z.open('branches.csv')))}
    table = check_rows(rows, {(n, d) for n in range(24, 36) for d in (0, 1) if n + d <= 35})
    worst = 0
    for key, (L, bound) in table.items():
        need(int(shipped[key]['first_excluded_L']) == L)
        worst = max(worst, abs(bound - Fr(int(shipped[key]['upper_millionths']), 10 ** 6)))
    print(f'{len(rows)} certificates recomputed, all negative with the slope condition;')
    print(f'largest difference from the shipped bounds: {float(worst):.2e}')
    print(f'least negative bound: {float(max(b for _, b in table.values())):.6f}')
    need({k: L for k, (L, _) in table.items()} == worker_literal('ASTRA_EXCL_L'), 'table differs from ASTRA_EXCL_L in worker.py')
    print(f'{len(table)} cells, identical to ASTRA_EXCL_L in worker.py')


def cmd_low(a):
    """The same certificate for t = 2..11, where the worker still uses the older claimed caps."""
    rows = json.load(open(os.path.join(HERE, 'caps_low_witnesses.json')))
    table = check_rows(rows, {(n, d) for n in range(4, 24) for d in (0, 1)})
    claimed = worker_literal('CLAIMED')
    print(f'{len(rows)} certificates for t = 2..11, all negative with the slope condition')
    print('t  case  degree  first excluded L  bound       older cap  older cap is implied')
    for (t, case, d), (L, bound) in sorted(table.items()):
        degree = 2 * t + d + (3 if case == 'A' else 2)
        cap = next(r[1 if case == 'A' else 2] for r in claimed if r[0] >= degree)
        ok = L <= cap + 1          # everything the worker skips above the older cap is excluded here
        need(ok, (t, case, d))
        print(f'{t:<2d} {case}{d}    {degree:<6d}  {L:<16d}  {float(bound):<10.3f}  {cap:<9d}  yes')
    print('every L the worker skips at t = 2..11 because of the older claimed caps is excluded by a certificate')


# ---------------------------------------------------------------- kernel

_KERNEL = {}


def kernel(M):
    """(p, v, [w_0 unused, w_1 .. w_{M-2}]) of K_M = p - sum w_k cos(k theta), from its definition:
    K_M equals log|2 sin(theta/2)| at theta = 2 pi j / M (0 < j < M) and has the same slope there."""
    if M not in _KERNEL:
        with mp.workdps(120):
            rows, rhs = [], []
            for j in range(1, M // 2 + 1):
                th = 2 * mp.pi * j / M
                rows.append([mp.cos(i * th) for i in range(M - 1)])
                rhs.append(mp.log(2 * mp.sin(th / 2)))
            for j in range(1, (M - 1) // 2 + 1):
                th = 2 * mp.pi * j / M
                rows.append([-i * mp.sin(i * th) for i in range(M - 1)])
                rhs.append(mp.cot(th / 2) / 2)
            c = mp.lu_solve(mp.matrix(rows), mp.matrix(rhs))
            _KERNEL[M] = (c[0], mp.fsum(c), [None] + [-c[i] for i in range(1, M - 1)])
    return _KERNEL[M]


def cmd_kernel(a):
    mp.dps = 50
    worst = collections.Counter()
    for M in range(6, 61):
        p, v, w = kernel(M)
        H1 = v - 1 + mp.log(M)
        need(abs(p * M - v - mp.log(M)) < mp.mpf(10) ** -40, M)            # p = (v + log M) / M
        need(-mp.mpf(10) ** -40 < H1 < mp.mpf(2) / (M * M - 1), M)        # 0 <= H_1 <= 2/(M^2-1)
        need(abs(w[1] - (1 - mp.mpf(2) / M)) < mp.mpf(10) ** -40, M)       # w_1 = 1 - 2/M
        for k in range(2, M - 1):
            lo = weight_lower(M, k)
            gap = w[k] - mp.mpf(lo.numerator) / lo.denominator
            need(lo > 0 and gap > -mp.mpf(10) ** -40, (M, k))              # 0 < bound <= w_k
            worst['weight'] = max(worst['weight'], float(gap))
        low = mp.inf
        for i in range(1, 4001):                                            # K_M >= log|2 sin(theta/2)|
            th = mp.pi * i / 4000
            K = p - mp.fsum(w[k] * mp.cos(k * th) for k in range(1, M - 1))
            low = min(low, K - mp.log(2 * mp.sin(th / 2)))
        need(low > -mp.mpf(10) ** -40, (M, low))
    print('M = 6..60: constant term, K(0), first weight, the weight lower bounds and')
    print('K_M >= log|2 sin(theta/2)| on 4,000 points all agree with section 5')
    print(f'largest slack in a weight lower bound: {worst["weight"]:.2e}')


# ---------------------------------------------------------------- premises on real Pisot polynomials

def controls():
    """The known negative-trace Pisot polynomials (same construction as verify.controls)."""
    mul = verify.mul
    P, A = [1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1], [1]
    for i, p in enumerate([2, 3, 5, 7, 11, 13, 17, 19]):
        if i in (4, 6):
            P = [x - y for x, y in zip(mul(P, mul([1] * p, [1] * (p + 2))), [0] + mul(A, [1] * (2 * p + 2)) + [0])]
        A = mul(A, [1] * p)
        if i in (3, 5, 7):
            yield 'known', list(P)
    B = [1]
    for p in [2, 3, 7, 11, 13, 17, 19]:
        B = mul(B, [1] * p)
    for pad, mid in [(3, [1, 1]), (2, [1, 0, 0, 1])]:
        yield 'known', [x + y for x, y in zip(P, [0] * pad + mul(B, mid) + [0] * pad)]


def premises_one(P, st, n_stat, lows, rng):
    case, delta, Q, k = st
    L, t, eps = Q[0], len(Q) - 1, int(case == 'A')
    n, deg = 2 * t + eps, len(P) - 1
    need(deg == n + delta + 2)
    s = P[-1]
    Dasc = [x - s * y for x, y in zip(P, P[::-1])]          # ascending coefficients of P* - sP
    Ddesc, Hdesc = Dasc[::-1], Dasc[1:-1][::-1]
    need(abs(Hdesc[0]) == L)
    try:
        ys = mp.polyroots(Q, maxsteps=400, extraprec=600)
    except mp.NoConvergence:
        n_stat['skipped: root finder did not converge'] += 1
        return
    need(all(abs(mp.im(y)) < mp.mpf(10) ** -20 and 0 < mp.re(y) < 4 for y in ys), 'root of Q outside (0, 4)')
    zs = []
    for y in ys:
        th = mp.acos(mp.re(y) / 2 - 1)
        zs += [mp.expj(th), mp.expj(-th)]
    zs += [mp.mpf(-1)] * delta + [mp.mpf(1)] * eps
    tol = mp.mpf(10) ** -12

    def mass(z):
        r = -mp.polyval(P[::-1], z) / (z * mp.polyval(Ddesc, z, derivative=True)[1])
        need(abs(mp.im(r)) < tol and mp.re(r) > 0, 'mass not positive')
        return mp.re(r)

    masses = [mass(z) for z in zs]
    F = mp.fsum(masses)
    # first moment: - sum zeta = k + L (1 + F) / 2
    need(abs(-mp.fsum(zs) - (k + L * (1 + F) / 2)) < tol, 'first-moment identity')
    f = int(verify.divlin(Q, 1)[1] == 0)        # y = 1: primitive cube roots
    four = int(verify.divlin(Q, 2)[1] == 0)     # y = 2: +-i
    om, im = mp.expj(2 * mp.pi / 3), mp.mpc(0, 1)
    modes = [('plain', 0, False)]
    if case == 'B' and delta == 0 and f == 0:
        modes.append(('split', four, True))
    for name, g, split in modes:
        gone = lambda z: (delta and abs(z + 1) < tol) or (f and abs(z * z + z + 1) < tol) or \
                         (g and abs(z * z + 1) < tol)
        keep = [(z, r) for z, r in zip(zs, masses) if not gone(z)]
        N = len(keep)
        need(N == n - 2 * f - 2 * g)
        if N < 1:
            n_stat['skipped: no pole left'] += 1
            continue
        n_stat[f'checked ({name})'] += 1
        R0 = lambda x: L * mp.fprod(abs(x - z) for z, _ in keep)
        X, Y, Z = R0(-1), R0(om), R0(im)
        # resultant: L^deg * prod |P*(zeta)| is a positive integer
        res = mp.mpf(L) ** deg * mp.fprod(abs(mp.polyval(P[::-1], z)) for z, _ in keep)
        need(res > 1 - tol and abs(res - mp.nint(res)) < mp.mpf(10) ** -6 * max(1, res), 'resultant')
        lows['resultant |Res(R0, P*)| (>= 1)'].append(res)
        # derivative product
        logdelta = mp.fsum(mp.log(abs(z - x)) for z, _ in keep for x, _ in keep if x is not z)
        lhs = mp.fsum(mp.log(abs(mp.polyval(Hdesc, z, derivative=True)[1])) for z, _ in keep)
        rhs = N * mp.log(L) + logdelta + delta * mp.log(X / L) + 2 * f * mp.log(Y / L) + 2 * g * mp.log(Z / L)
        need(abs(lhs - rhs) < mp.mpf(10) ** -8 * (1 + abs(lhs)), 'derivative product')
        # mass floors at removed sites, and floors at absent sites
        by = lambda test: mp.fsum(r for z, r in zip(zs, masses) if test(z))
        e = 0
        if delta:
            lows['mass at -1 / floor'].append(by(lambda z: abs(z + 1) < tol) * 2 ** g * X)
            e += 1 / (2 ** g * X)
        else:
            lows['|R0(-1)| / floor'].append(X / 2 ** (1 - g))
        if f:
            lows['mass at cube roots / floor'].append(by(lambda z: abs(z * z + z + 1) < tol) * mp.sqrt(3) * Y / 2)
            e += 2 / (mp.sqrt(3) * Y)
        else:
            lows['|R0(cube root)| / floor'].append(Y / mp.sqrt(3) ** eps)
        if g:
            lows['mass at fourth roots / floor'].append(by(lambda z: abs(z * z + 1) < tol) * Z)
            e += 1 / Z
        elif split:
            lows['|R0(i)| / floor (split)'].append(Z / 2)
        # AM-GM step of section 1
        amgm = logdelta + delta * mp.log(X / L) + 2 * f * mp.log(Y / L) + 2 * g * mp.log(Z / L) \
            + (deg + N) * mp.log(L) + N * mp.log((F - e) / N)
        need(F > e and amgm > -tol, 'AM-GM step')
        # energy inequality of section 2, random extra charges
        M = max(8, min(n + 12, 60))
        p, v, w = kernel(M)
        lam, mu = mp.mpf(rng.uniform(0.2, 20)), mp.mpf(rng.uniform(0.2, 20))
        nu = mp.mpf(rng.uniform(0.2, 5)) if split else mp.mpf(0)
        a_, b_, c_ = delta + lam, 2 * f + mu, 2 * g + nu
        T = N + (a_ + b_ + c_) / 2
        S = a_ * a_ / 4 + (b_ * b_ + c_ * c_) / 8
        inter = b_ * b_ / 16 * mp.log(3) + (a_ * c_ / 4 + c_ * c_ / 8) * mp.log(2)
        mom = lambda j: mp.re(mp.fsum((-z) ** j for z, _ in keep))
        q = lambda j: (a_ + b_ * mp.cos(j * mp.pi / 3) + c_ * mp.cos(j * mp.pi / 2)) / 2
        left = logdelta + a_ * mp.log(X / L) + b_ * mp.log(Y / L) + (c_ * mp.log(Z / L) if c_ else 0)
        right = p * T * T - v * (N + S) - inter - mp.fsum(w[j] * (mom(j) + q(j)) ** 2 for j in range(1, M - 1))
        need(right - left > -tol, 'energy inequality')
        lows['energy inequality slack (>= 0)'].append(right - left)
        # final certificate expression at this L, exact arithmetic, two parameter choices
        for trial in range(2):
            fr = lambda x: Fr(int(mp.nint(x * 10 ** 6)), 10 ** 6)
            lam_, mu_ = (Fr(13 if delta else 11), Fr(7)) if trial == 0 else (fr(lam), fr(mu))
            nu_ = (Fr(7, 10) if trial == 0 else fr(nu)) if split else Fr(0)
            P0 = [Fr(0)] * (M - 1) if trial else \
                [fr(0.12 * mp.sin(mp.pi * (i + 1) / M) + 0.025 * float(COS3[i % 6])) for i in range(M - 1)]
            w1 = 1 - Fr(2, M)
            r1 = sum(P0[i] * P0[i + 1] for i in range(M - 2))
            a2, b2 = delta + lam_, 2 * f + mu_
            Dv = float(k - delta - f + a2 / 2 + b2 / 4 + Fr(L, 2) - r1 / w1)
            J = float(N + delta * lam_ + f * mu_ + g * nu_)
            hh = fr((Dv + (Dv * Dv + 2 * J / float(w1)) ** 0.5) / 2)       # the best tangent point
            bound, _ = cert(n, delta, L, f, g, M, lam_, mu_, nu_, P0, max(hh, Fr(1, 10 ** 6)), k=k)
            need(bound >= 0, ('certificate expression negative for a real Pisot polynomial', float(bound)))
            lows['certificate expression (>= 0)'].append(bound)


def cmd_premises(a):
    import random
    mp.dps = 40
    rng = random.Random(a.seed)
    n_stat, lows, failures = collections.Counter(), collections.defaultdict(list), []
    shape = collections.Counter()
    gen = list(controls()) if a.known_only else \
        itertools_chain(controls(), pc.sources(argparse.Namespace(coef=3, random=a.random, family_n=a.family_n, seed=1)))
    for src, P in gen:
        n_stat['tried'] += 1
        if not pc.is_pisot(P):
            continue
        st = pc.setup(P)
        if isinstance(st, str) or st[2][0] <= 0:
            failures.append(('setup', P, st))
            continue
        n_stat['pisot'] += 1
        if n_stat['pisot'] % 250 == 0:
            print('...', n_stat['pisot'], 'Pisot polynomials so far', file=sys.stderr, flush=True)
        try:
            premises_one(P, st, n_stat, lows, rng)
        except AssertionError as e:
            failures.append((str(e), P, st))
            print('FAILED', e, P, st, flush=True)
            continue
        d = len(P) - 1
        shape[f'{src:6s} degree ' + ('4-6' if d <= 6 else '7-12' if d <= 12 else '13-20' if d <= 20 else
                                     '21-38' if d <= 38 else '72')] += 1
        shape['trace < 0' if st[3] > 0 else 'trace >= 0'] += 1
        shape['L = 1' if st[2][0] == 1 else 'L = 2..5' if st[2][0] <= 5 else 'L > 5'] += 1
    for key in sorted(n_stat):
        print(f'{n_stat[key]:8d}  {key}')
    print(f'{len(failures):8d}  FAILED')
    for key in sorted(shape):
        print(f'{shape[key]:8d}  {key}')
    print('smallest value seen, and how often the floor is met exactly:')
    for key in sorted(lows):
        vals = lows[key]
        tight = sum(1 for x in vals if abs(x - 1) < 1e-9) if 'floor' in key or 'resultant' in key else None
        tail = f', equal to 1 in {tight}' if tight is not None else ''
        print(f'  {key:38s} min {float(min(vals)):.6g} over {len(vals)}{tail}')
    return 1 if failures else 0


def itertools_chain(*its):
    for it in its:
        yield from it


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['witnesses', 'low', 'kernel', 'premises'])
    ap.add_argument('--random', type=int, default=20000)
    ap.add_argument('--family-n', type=int, default=34)
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--known-only', action='store_true', help='premises: only the known negative-trace polynomials')
    a = ap.parse_args()
    return {'witnesses': cmd_witnesses, 'low': cmd_low, 'kernel': cmd_kernel, 'premises': cmd_premises}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
