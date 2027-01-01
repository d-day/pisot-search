#!/usr/bin/env python3
"""Check of the Phi_3 "forced Q(1) = 0" test in enum_q.c (phi3_forces_q1_zero).

  python3 analysis/enum_cuts/phi3_check.py            # the three checks, about 8 minutes
  python3 analysis/enum_cuts/phi3_check.py slices     # table of affected slices, t = 12..17
  python3 analysis/enum_cuts/phi3_check.py rerun --enum-q PATH   # rerun them (hours)

The test in enum_q.c decides, from (t, L, E_1) alone, that every valid Q in a
case-B, delta = 1 slice has Q(1) = 0. This script rebuilds that test in Python
with the weight on log L as a parameter:

  weight 1/2   what enum_q.c has up to v1 (the shipped test)
  weight 1     what the derivation in docs/reviews/bookends_A7_phi3_forced_q1.md gives

and runs three checks.

  1. kernel    K_M >= log|2 sin(phi/2)|, kappa_k <= 0, and the two cross terms
               the test drops have the sign that makes dropping them safe.
  2. product   prod_j |z_j - w| |z_j - conj w| = (Q(1)/L)^2 for the cube root w,
               on small Q. This is the step where the weight comes from.
  3. planted   real Pisot unit polynomials in case B, delta = 1 (any trace).
               Each has a Q with integer Q(1). If Q(1) != 0 and a test says
               "Q(1) = 0 is forced" for that polynomial's own (t, L, E_1, trace),
               the test is wrong: it would have dropped a real Pisot polynomial.

The test depends on the trace only through F0, so check 3 is a fair test of the
inequality even though enum_q.c only switches it on for trace -2.
Exit code 1 if the weight-1 test is ever wrong.
"""
import cmath, os, sys
from math import cos, sin, log, log1p, pi, isfinite, sqrt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'astra'))

ED_LAM = [0.125, 0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 12]
MUS = [0.25, 0.5, 1.0, 2.0, 4.0, 6.0, 8.0]


def bank(M):
    """kappa_0, K_M(0), [kappa_1..kappa_{M-1}] exactly as enum_q.c builds them."""
    lg = [0.0] + [log(2 * sin(pi * m / M)) for m in range(1, M)]
    G = lambda k: sum(cos(2 * pi * ((k * m) % M) / M) * lg[m] for m in range(1, M))
    v0 = 1 - 0.5 * M - G(1)
    kap0 = (v0 + log(M)) / M
    kap = [0.0] + [2.0 / (M * M) * ((M - k) * (G(k) + v0) + k - 0.5 * M) for k in range(1, M)]
    return kap0, v0, kap


def K(M, kap0, kap, phi):
    return kap0 + sum(kap[k] * cos(k * phi) for k in range(1, M))


def forced(t, L, E1, k, weight, margin=1e-5):
    """phi3_forces_q1_zero for trace -k. Returns the best (val, lam, mu) or None."""
    N = 2.0 * t
    F0 = 2.0 * (2 * t * L - E1 + L) / (L * L) - 2.0 * k / L - 1.0
    if not F0 > 0:
        return None
    c1 = E1 / L - N
    kap0, v0, kap = bank(2 * t)
    w1 = -kap[1]
    F = F0 * (1 + 1e-6)
    base = (2 * N + 3) * log(L) + N * log(F / N)
    best = None
    for lam in [0.0] + ED_LAM:
        J = lam * log(L * F * lam / (N + lam)) - N * log1p(lam / N) if lam > 0 else 0.0
        a = 1.0 + lam
        for b in MUS:
            T = N + 0.5 * a + 0.5 * b
            S = 0.25 * a * a + 0.125 * b * b
            q1 = -0.5 * a - 0.25 * b
            U1 = kap0 * T * T - (N + S) * v0 - w1 * (c1 + q1) ** 2
            val = U1 + base + J + weight * b * log(L)
            if isfinite(val) and val < -margin and (best is None or val < best[0]):
                best = (val, lam, b)
    return best


def check_kernel():
    worst = 0.0
    for M in range(6, 70, 2):
        kap0, v0, kap = bank(M)
        assert max(kap[1:]) <= 1e-13, (M, max(kap[1:]))
        assert abs(K(M, kap0, kap, 0.0) - v0) < 1e-9, M
        for i in range(1, 2000):
            phi = 2 * pi * i / 2000
            gap = K(M, kap0, kap, phi) - log(abs(2 * sin(phi / 2)))
            assert gap > -1e-9, (M, phi, gap)
            worst = min(worst, gap)
        # the two dropped cross terms: -2[(ab/4) K(pi/3) + (b^2/16) K(2pi/3)] <= 0
        assert K(M, kap0, kap, pi / 3) > -1e-9 and K(M, kap0, kap, 2 * pi / 3) > 0, M
    print(f'1. kernel   M = 6..68: K_M >= log|2 sin(phi/2)| (worst gap {worst:.1e}), '
          'kappa_k <= 0, K_M(pi/3) >= 0, K_M(2pi/3) > 0')


def check_product():
    w = cmath.exp(2j * pi / 3)
    n = 0
    for Q in ([2, -3], [3, -4], [2, -7, 5], [5, -18, 13], [3, -17, 28, -13], [7, -30, 29, -5]):
        t, L = len(Q) - 1, Q[0]
        # roots y of Q by Durand-Kerner, then the 2t unit-circle points z + 1/z + 2 = y
        ys = [complex(0.4 + 0.9j) ** i for i in range(t)]
        for _ in range(500):
            for i in range(t):
                num = sum(c * ys[i] ** (t - j) for j, c in enumerate(Q))
                den = L
                for j in range(t):
                    if j != i:
                        den *= ys[i] - ys[j]
                ys[i] -= num / den
        assert all(abs(y.imag) < 1e-9 and 0 < y.real < 4 for y in ys), (Q, ys)
        zs = []
        for y in ys:
            c = (y.real - 2) / 2
            zs += [complex(c, sqrt(1 - c * c)), complex(c, -sqrt(1 - c * c))]
        prod = 1.0
        for z in zs:
            prod *= abs(z - w) * abs(z - w.conjugate())
        q1 = sum(Q)
        assert abs(prod - (q1 / L) ** 2) < 1e-8, (Q, prod, q1)
        n += 1
    print(f'2. product  prod |z_j - w||z_j - conj w| = (Q(1)/L)^2 on {n} small Q. '
          'With charge mu/4 on each cube root the energy term is '
          'mu log|Q(1)| - mu log L, so the weight on log L is 1.')


def check_planted(limit=None):
    import argparse, collections
    import planted_check as pc
    a = argparse.Namespace(coef=3, random=20000, family_n=34, seed=1)
    n = collections.Counter()
    bad = {0.5: [], 1.0: []}
    for src, P in pc.sources(a):
        if pc.is_pisot(P) is not True:
            continue
        st = pc.setup(P)
        if isinstance(st, str):
            continue
        case, delta, Q, k = st
        if case != 'B' or delta != 1 or Q[0] < 1:
            continue
        t, L, E1, q1 = len(Q) - 1, Q[0], -Q[1] if len(Q) > 1 else 0, sum(Q)
        if t < 3:
            continue
        n['Pisot unit polynomials in case B, delta = 1, t >= 3'] += 1
        n['of those with Q(1) != 0'] += q1 != 0
        for weight in (0.5, 1.0):
            f = forced(t, L, E1, k, weight)
            if f is None:
                continue
            n[f'weight {weight}: test says Q(1) = 0 is forced'] += 1
            if q1 != 0:
                n[f'weight {weight}: WRONG, Q(1) != 0'] += 1
                bad[weight].append((P, Q, k, q1, f))
        if limit and n['Pisot unit polynomials in case B, delta = 1, t >= 3'] >= limit:
            break
    print('3. planted')
    for key in sorted(n):
        print(f'     {n[key]:6d}  {key}')
    for weight in (0.5, 1.0):
        for P, Q, k, q1, f in sorted(bad[weight], key=lambda r: len(r[0]))[:5]:
            print(f'   weight {weight} wrong on P = {P} (degree {len(P) - 1}, trace {-k}): '
                  f'Q = {Q}, Q(1) = {q1}, val = {f[0]:.3f} at lambda = {f[1]}, mu = {f[2]}')
    return len(bad[1.0])


# First L excluded for case B, delta = 1 by ASTRA's caps (ASTRA_EXCL_L in worker.py).
B1_FIRST_CAPPED_L = {12: 8, 13: 9, 14: 10, 15: 10, 16: 11, 17: 11}


def affected(t_lo, t_hi):
    """(t, L, E1) where the weight-1/2 test fires and the weight-1 test does not (trace -2)."""
    out = []
    for t in range(t_lo, t_hi + 1):
        for L in range(2, B1_FIRST_CAPPED_L.get(t, 61)):
            top = L * (4 * t - 2 - L)                 # E1/L < (4t - 2 - L)/2
            for E1 in range(1, (top + 1) // 2):
                if forced(t, L, E1, 2, 0.5) and not forced(t, L, E1, 2, 1.0):
                    out.append((t, L, E1))
    return out


def rerun(a):
    """Run enum_q (built with the weight-1 test) on each affected slice, E1 pinned."""
    import re, subprocess, time
    from concurrent.futures import ThreadPoolExecutor

    def one(s):
        t, L, E1 = s
        env = dict(os.environ, ENUM_Q_MODE='B1', ENUM_Q_TRACE='2')
        cmd = [a.enum_q, str(t), str(L), str(4 * t - 2 - L), '2', str(E1), str(E1), '0', '0', '0', '0']
        t0 = time.time()
        try:
            p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=a.timeout)
        except subprocess.TimeoutExpired:
            return s, None, None, a.timeout
        m = re.search(r'nodes_total=(\d+)', p.stderr)
        return s, len(p.stdout.splitlines()), m and int(m.group(1)), time.time() - t0

    todo = affected(a.t[0], a.t[1])
    print('| t | L | E1 | Q found | nodes | seconds |\n|---|---|---|---|---|---|')
    bad = 0
    with ThreadPoolExecutor(a.jobs) as ex:
        for (t, L, E1), nq, nodes, sec in ex.map(one, todo):
            if nq is None:
                print(f'| {t} | {L} | {E1} | not finished | | > {sec} |', flush=True)
            else:
                bad += nq > 0
                print(f'| {t} | {L} | {E1} | {nq} | {nodes:,} | {sec:.0f} |', flush=True)
    return bad


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('what', nargs='?', default='check', choices=('check', 'slices', 'rerun'))
    ap.add_argument('--t', type=int, nargs=2, default=(12, 17))
    ap.add_argument('--enum-q', help='enum_q binary built with the weight-1 test')
    ap.add_argument('--jobs', type=int, default=4)
    ap.add_argument('--timeout', type=int, default=1200)
    a = ap.parse_args()
    if a.what == 'slices':
        rows = {}
        for t, L, E1 in affected(*a.t):
            rows.setdefault((t, L), []).append(E1)
        print('| t | L | affected E1 |\n|---|---|---|')
        for (t, L), es in sorted(rows.items()):
            print(f'| {t} | {L} | {", ".join(map(str, es))} |')
        sys.exit(0)
    if a.what == 'rerun':
        sys.exit(1 if rerun(a) else 0)
    check_kernel()
    check_product()
    sys.exit(1 if check_planted() else 0)
