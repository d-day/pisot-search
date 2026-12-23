#!/usr/bin/env python3
"""Checks of the certified leaf discriminant of enum_q.c (leaf_ld_certified, A12).

  python3 analysis/astra/leaf_disc_check.py bound  [--count N] [--seed S]
  python3 analysis/astra/leaf_disc_check.py parity [--old PATH_TO_OLD_enum_q.c]

bound   Builds enum_q.c with -DLEAF_DISC_SELFTEST in a temporary folder. That build has a driver
        main that reads "c_0 c_1 ... c_d" lines and calls the same leaf_ld_certified the search
        calls. The script feeds it random integer polynomials of degree 2 to 31 and compares the
        printed ld_x with log|D|, D = Res(Q, Q')/L taken from its exact integer value
        (abs_disc of leaf_check.py, Euclid's algorithm over the rationals), at 60 digits.
        Required: 0 <= ld_x - log|D| <= 2e-12, and "NONE" exactly when D = 0.
        Also required: the Hadamard size k never exceeds 64 in the test, except in the cases that
        are made to need more, which must print NONE; and |Res| < M/4 for the k primes used.
        Inputs stay inside what enum_q assumes: leading coefficient 1 <= L < 2^31 (L is an int in
        enum_q), every |coefficient| < 2^62, and t*L < 2^61.

parity  Builds the old enum_q.c (--old, a copy of origin/main's) and the new one, both with the node
        cap of lat_check.py patched in, runs the small cells of lat_check.py (t = 6 to 11, modes
        A0 A1 B0 B1 A1B0, pins and node cap as in its run_cells) and requires identical printed
        solutions. It also reports whether the node counts differ and the new counters.

Needs gcc and mpmath. Exit code 1 if any requirement fails.
"""
import argparse, collections, math, multiprocessing, os, random, re, subprocess, sys, tempfile, time
from fractions import Fraction as Fr

from mpmath import mp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lat_check as lc
import leaf_check as lcheck

TOL = 2e-12
MAXC = 2 ** 62
MAXL = 2 ** 31 - 1


def build_selftest():
    tmp = tempfile.mkdtemp(prefix='leaf_disc_')
    exe = os.path.join(tmp, 'selftest')
    subprocess.run(['gcc', '-O2', '-fno-math-errno', '-DLEAF_DISC_SELFTEST', '-o', exe, lc.ENUM_Q, '-lm'], check=True)
    return exe


# ---------------------------------------------------------------- polynomial sources

def mul(a, b):
    r = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            r[i + j] += x * y
    return r


def prod(fs):
    r = [1]
    for f in fs:
        r = mul(r, f)
    return r


def ok(P):
    return 2 <= len(P) - 1 <= 31 and 1 <= P[0] <= MAXL and max(abs(c) for c in P) < MAXC and (len(P) - 1) * P[0] < 2 ** 61


def rand_poly(rng, d, bound, lbound):
    return [rng.randint(1, lbound)] + [rng.randint(-bound, bound) for _ in range(d)]


def distinct_linear(rng, m):
    """m linear factors (q x - p) with distinct rational roots p/q, q in 1..3, or None if the product
    would leave the range enum_q assumes."""
    for span in (m // 3 + 1, m // 2 + 1, m, 2 * m):
        pool = sorted({Fr(p, q) for q in (1, 1, 1, 2, 3) for p in range(-span * q, span * q + 1)})
        if len(pool) < m:
            continue
        for _ in range(6):
            fs = [[x.denominator, -x.numerator] for x in rng.sample(pool, m)]
            P = prod(fs)
            if 1 <= P[0] <= MAXL and max(abs(c) for c in P) < MAXC:
                return fs
    return None


def real_rooted(rng):
    """Distinct real roots; the degree is drawn again until the coefficients fit."""
    while True:
        d = rng.randint(2, 31)
        fs = distinct_linear(rng, d)
        if fs:
            P = prod(fs)
            return P if P[0] > 0 else [-c for c in P]


def one_complex_pair(rng):
    """Distinct real linear factors times a quadratic with negative discriminant: disc Q < 0."""
    while True:
        d = rng.randint(3, 31)
        fs = distinct_linear(rng, d - 2)
        if not fs:
            continue
        b = rng.randint(-6, 6)
        c = rng.randint(b * b // 4 + 1, b * b // 4 + 12)
        if b * b - 4 * c >= 0:
            continue
        P = prod(fs + [[1, b, c]])
        if P[0] > 0 and ok(P):
            return P


def repeated_factor(rng, d, bound):
    """Q = f g^2 h with small random factors: D = 0."""
    while True:
        g = rand_poly(rng, rng.randint(1, max(1, (d - 1) // 2)), bound, 3)
        rest = d - 2 * (len(g) - 1)
        if rest < 0:
            continue
        f = rand_poly(rng, rest, bound, 3)
        P = mul(mul(g, g), f)
        if len(P) - 1 == d:
            return P


def cyclotomic(m):
    """Phi_m by exact division."""
    ps = [1] + [0] * (m - 1) + [-1]                       # x^m - 1
    for dv in range(1, m):
        if m % dv == 0:
            q = cyclotomic(dv)
            ps = divide(ps, q)
    return ps


def divide(a, b):
    a = a[:]
    out = []
    for i in range(len(a) - len(b) + 1):
        f = a[i] // b[0]
        out.append(f)
        for j in range(len(b)):
            a[i + j] -= f * b[j]
    assert all(x == 0 for x in a)
    return out


def structured():
    out = []
    for m in range(3, 128):
        P = cyclotomic(m)
        if 2 <= len(P) - 1 <= 31:
            out.append(('cyclotomic', P))
    for n in range(2, 30):
        for s in (1, -1):
            P = [1, -1, -1] + [0] * n
            P[-3] += s
            P[-1] -= s
            out.append(('x^n(x^2-x-1) +- (x^2-1)', P))
        out.append(('x^n - x - 1', [1] + [0] * (n - 2) + [-1, -1]))
        out.append(('x^n - 2', [1] + [0] * (n - 1) + [-2]))
    out.append(('x^31 - 1', [1] + [0] * 30 + [-1]))
    return [(k, P) for k, P in out if ok(P)]


def hadamard_k(P):
    t = len(P) - 1
    S = sum(abs(c) for c in P)
    B = (2 * t - 1) * mp.log(S, 2) + t * mp.log(t, 2)
    return max(1, int(mp.ceil((B + 8) / 61))), B


def make_cases(count, seed):
    rng = random.Random(seed)
    cases = []

    def add(kind, P):
        if ok(P):
            cases.append((kind, P))
        else:
            raise AssertionError((kind, P))

    n = max(1, count // 20)
    for _ in range(8 * n):
        add('small coefficients', rand_poly(rng, rng.randint(2, 31), 9, 9))
    for _ in range(4 * n):
        d = rng.randint(2, 31)
        add('coefficients up to 1e9', rand_poly(rng, d, 10 ** rng.randint(3, 9), 10 ** 5))
    for _ in range(3 * n):
        d = rng.randint(2, 31)
        add('coefficients up to 1e15', rand_poly(rng, d, 10 ** 15, rng.choice([1, 10 ** 5, 2 * 10 ** 9])))
    for _ in range(2 * n):
        d = rng.randint(2, 31)
        P = repeated_factor(rng, d, rng.choice([2, 5, 20]))
        add('repeated factor, D = 0', P)
    for _ in range(2 * n):
        add('real-rooted, distinct roots', real_rooted(rng))
    for _ in range(2 * n):
        add('one complex pair, disc < 0', one_complex_pair(rng))
    # made to need many primes: degree 28 to 31, coefficients near 1e15, leading coefficient large
    for _ in range(max(20, n // 2)):
        d = rng.randint(28, 31)
        add('many primes (degree 28-31, 1e15)', [rng.randint(10 ** 8, MAXL)] + [rng.choice([-1, 1]) * rng.randint(10 ** 14, 10 ** 15 - 1) for _ in range(d)])
    for kind, P in structured():
        add('structured', P)
        add('structured', [-c if i % 2 else c for i, c in enumerate(P)])      # Q(-x), same discriminant
    # |D| tiny against the Hadamard size: a shifted real-rooted polynomial with roots 1 apart
    for d in range(2, 19):                                  # larger d would pass 2^62
        add('roots 0..d-1', prod([[1, -j] for j in range(d)]))
    return cases


def toolarge_cases(rng, count):
    """k > 64: no bound is allowed to come back (NONE)."""
    out = []
    for _ in range(count):
        d = rng.randint(30, 31)
        P = [rng.randint(10 ** 8, MAXL)] + [rng.choice([-1, 1]) * rng.randint(MAXC // 2, MAXC - 1) for _ in range(d)]
        assert ok(P)
        out.append(P)
    return out


# ---------------------------------------------------------------- the bound test

def run_selftest(exe, polys):
    inp = ''.join(' '.join(str(c) for c in P) + '\n' for P in polys)
    proc = subprocess.run([exe], input=inp, capture_output=True, text=True, check=True)
    out = proc.stdout.split('\n')[:-1]
    assert len(out) == len(polys), (len(out), len(polys))
    return out


def cmd_bound(a):
    mp.dps = 60
    t0 = time.time()
    exe = build_selftest()
    cases = make_cases(a.count, a.seed)
    rng = random.Random(a.seed + 1)
    big = toolarge_cases(rng, 10)
    polys = [P for _, P in cases]
    with multiprocessing.Pool() as pool:
        Ds = pool.map(lcheck.abs_disc, polys, chunksize=8)
    outs = run_selftest(exe, polys)
    outs_big = run_selftest(exe, big)
    print(f'{len(polys)} polynomials, exact discriminants and bounds in {time.time() - t0:.0f} s', flush=True)

    stat = collections.Counter()
    by = collections.defaultdict(lambda: {'n': 0, 'none': 0, 'zero': 0, 'lo': None, 'hi': None, 'kmax': 0})
    worst = None
    for (kind, P), D, o in zip(cases, Ds, outs):
        g = by[kind]
        g['n'] += 1
        t = len(P) - 1
        k, B = hadamard_k(P)
        g['kmax'] = max(g['kmax'], k)
        if k > 64:
            stat['FAILED: Hadamard k above 64 in a case not made for it'] += 1
            print('k > 64', P)
            continue
        if D == 0:
            g['zero'] += 1
            if o != 'NONE':
                stat['FAILED: D = 0 but a bound was printed'] += 1
                print('D = 0, printed', o, P)
            continue
        if o == 'NONE':
            g['none'] += 1
            stat['FAILED: D != 0 but NONE'] += 1
            print('D != 0, NONE', P)
            continue
        if o == 'ERROR':
            stat['FAILED: input rejected by the driver'] += 1
            print('ERROR', P)
            continue
        # M > 4|D| : the k primes are all above 2^61, so M > 2^(61k)
        if not (mp.log(D, 2) + 2 < 61 * k):
            stat['FAILED: |D| not below M/4'] += 1
        diff = mp.mpf(float(o)) - mp.log(D)
        g['lo'] = diff if g['lo'] is None else min(g['lo'], diff)
        g['hi'] = diff if g['hi'] is None else max(g['hi'], diff)
        if diff < 0:
            stat['FAILED: ld_x below log|D|'] += 1
            print('below', float(diff), P)
        if diff > TOL:
            stat['FAILED: ld_x - log|D| above 2e-12'] += 1
            print('above', float(diff), P)
        if worst is None or diff > worst[0]:
            worst = (diff, kind)
    for P, o in zip(big, outs_big):
        k, B = hadamard_k(P)
        stat['cases made for k > 64'] += 1
        if k <= 64 or o != 'NONE':
            stat['FAILED: k > 64 case did not print NONE'] += 1
            print('toolarge', k, o)

    print(f'{"kind":38s} {"n":>6s} {"D=0":>5s} {"max k":>6s} {"min ld_x-log|D|":>17s} {"max ld_x-log|D|":>17s}')
    tot = collections.Counter()
    for kind, g in by.items():
        lo = f'{float(g["lo"]):.3e}' if g['lo'] is not None else '-'
        hi = f'{float(g["hi"]):.3e}' if g['hi'] is not None else '-'
        print(f'{kind:38s} {g["n"]:6d} {g["zero"]:5d} {g["kmax"]:6d} {lo:>17s} {hi:>17s}')
        tot['n'] += g['n']; tot['zero'] += g['zero']; tot['kmax'] = max(tot['kmax'], g['kmax'])
    print(f'{tot["n"]} polynomials in all, {tot["zero"]} with D = 0, largest Hadamard k {tot["kmax"]} (limit 64)')
    print(f'{stat["cases made for k > 64"]} further polynomials made to need more than 64 primes: all print NONE'
          if not any(k.startswith('FAILED: k > 64') for k in stat) else 'k > 64 cases FAILED')
    if worst:
        print(f'largest ld_x - log|D|: {float(worst[0]):.3e} ({worst[1]}); allowed 0 <= ld_x - log|D| <= {TOL:g}')
    for key in stat:
        if key.startswith('FAILED'):
            print(f'{stat[key]:6d}  {key}')
    print(f'{time.time() - t0:.0f} s')
    return 1 if any(k.startswith('FAILED') for k in stat) else 0


# ---------------------------------------------------------------- before and after

def build_variant(src, tmp, name):
    assert src.count(lc.OLD_ARGS) == 1, 'enum_q.c is not the text this test was written for'
    src = src.replace(lc.OLD_ARGS, lc.NEW_ARGS)
    c = os.path.join(tmp, name + '.c')
    with open(c, 'w') as f:
        f.write(src)
    exe = os.path.join(tmp, name)
    subprocess.run(['gcc', '-O3', '-fno-math-errno', '-march=native', '-o', exe, c, '-lm'], check=True)
    return exe


def cmd_parity(a):
    t0 = time.time()
    tmp = tempfile.mkdtemp(prefix='leaf_parity_')
    old_src = open(a.old).read()
    new_src = open(lc.ENUM_Q).read()
    old = build_variant(old_src, tmp, 'enum_q_old')
    new = build_variant(new_src, tmp, 'enum_q_new')
    stat = collections.Counter()
    for mode in a.modes.split():
        case, delta = lc.mode_parts(mode)
        for cell in a.cells.split():
            t, L = (int(v) for v in cell.split(','))
            num = lc.ceiling_num(case, delta, t, L)
            top = (L * num + 1) // 2 - 1
            for below in a.below.split():
                E1 = top - int(below)
                if num <= 0 or E1 < 1:
                    continue
                po = lc.search(old, mode, t, L, num, [E1, E1], LATD_MAX_NODES=a.nodes)
                pn = lc.search(new, mode, t, L, num, [E1, E1], LATD_MAX_NODES=a.nodes)
                stat['runs'] += 1
                stat['solutions printed (old)'] += len(po.stdout.split('\n')) - 1
                stat['solutions printed (new)'] += len(pn.stdout.split('\n')) - 1
                if po.stdout != pn.stdout:
                    stat['FAILED: printed solutions differ'] += 1
                    print('DIFFERENT', mode, t, L, E1)
                nodes = [int(re.search(r'nodes_total=(\d+)', p.stderr).group(1)) for p in (po, pn)]
                stat['runs with different node counts'] += nodes[0] != nodes[1]
                for key in ('leaf_cert_calls', 'leaf_cert_none', 'leaf_cert_overturned'):
                    stat[key] += int(re.search(key + r'=(\d+)', pn.stderr).group(1))
    for key in stat:
        print(f'{stat[key]:9d}  {key}')
    print(f'{time.time() - t0:.0f} s')
    return 1 if any(k.startswith('FAILED') for k in stat) else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['bound', 'parity'])
    ap.add_argument('--count', type=int, default=24000, help='bound: about this many polynomials')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--old', help='parity: path of the old enum_q.c (git show origin/main:muse-resume/pipeline/enum_q.c)')
    ap.add_argument('--modes', default='A0 A1 B0 B1 A1B0')
    ap.add_argument('--cells', default='6,2 7,2 8,3 9,3 10,4 11,3', help='"t,L t,L ..."')
    ap.add_argument('--below', default='1 2 3 5 8', help='E_1 this far below its largest allowed value')
    ap.add_argument('--nodes', type=int, default=200_000, help='node cap per level in each small-cell run')
    a = ap.parse_args()
    if a.cmd == 'parity' and not a.old:
        ap.error('parity needs --old')
    return {'bound': cmd_bound, 'parity': cmd_parity}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
