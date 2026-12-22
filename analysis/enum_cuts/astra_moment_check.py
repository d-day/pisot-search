#!/usr/bin/env python3
"""Checks of the ASTRA mass-moment prefix prune in enum_q.c (astra_dfs and friends).

  python3 analysis/enum_cuts/astra_moment_check.py planted     # tens of minutes
  python3 analysis/enum_cuts/astra_moment_check.py replay      # about 30 minutes, needs gcc

planted   Real Pisot unit polynomials (same sources as analysis/astra/planted_check.py).
          For each one the true masses and moments are computed exactly from P*/D, and
          every inequality the prune relies on is tested on them, with the true product
          bound in place of the search's upper bound (so the inequalities are as tight
          as they can be):
            - the D and g indexing: base - L g_{m+1} is the integer P*_{m+1}
            - mass at -1 and +1 is at least the floor the prune subtracts
            - AM-GM: sum of the 2t pair masses >= A_pair
            - each moment bound (Fourier minorant, endpoint, chord), at every level
            - the moment matrix of the reduced measure is positive semidefinite
          This uses no enum_q code. Exit code 1 if any inequality fails.

replay    Builds a copy of enum_q.c that prints the inputs of every call in which the
          prune said "no valid path", runs it on a few real tasks, and repeats each
          decision in exact rational arithmetic with tolerances of 1e-9 in place of
          enum_q's 1e-5 and 1e-6. A decision is confirmed if the exact search also
          finds no path. It also reports the largest rounding error seen in the one
          quantity enum_q accumulates in double precision. Exit code 1 if the exact
          search finds a path where enum_q found none.
"""
import argparse, collections, os, re, subprocess, sys, tempfile
from fractions import Fraction
from math import comb, exp, floor, ceil, log, sqrt

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(HERE, '..', 'astra'))

S_VALS = [1.08, 1.32, 1.90, 3.30, 7.50]          # astra_s_vals in enum_q.c
EXTRA_S = [1.01, 1.2, 2.5, 5.0, 20.0, 100.0]      # the bound holds for every s > 1


def lift(Q):
    """A0 = z^t Q(z + 1/z + 2), ascending integer coefficients (palindromic)."""
    t = len(Q) - 1
    A = [0] * (2 * t + 1)
    for i, c in enumerate(Q):
        for j in range(2 * (t - i) + 1):
            A[i + j] += c * comb(2 * (t - i), j)
    return A


def power_sums(A0, upto):
    """c_k = sum of z_j^k over the roots of A0, exact, k = 0..upto."""
    N, L = len(A0) - 1, A0[-1]
    e = [Fraction((-1) ** k * A0[N - k], L) for k in range(N + 1)]
    c = [Fraction(N)]
    for k in range(1, upto + 1):
        s = (-1) ** (k - 1) * k * e[k] if k <= N else Fraction(0)
        for i in range(1, min(k, N + 1)):
            s += (-1) ** (i - 1) * e[i] * c[k - i]
        c.append(s)
    return c


def d_coeffs(A0, case, delta, upto):
    """D_1..D_upto of D = P* - sP (index = power of z), built as enum_q does."""
    Ap = [A0[j] + (A0[j - 1] if delta and j >= 1 else 0) for j in range(upto)]
    if case == 'A':
        H = [(Ap[j - 1] if j >= 1 else 0) - Ap[j] for j in range(upto)]
    else:
        H = [-Ap[j] for j in range(upto)]
    return [None] + H                               # D[j + 1] = H[j]


def moment_bounds(m, n, t, cf, A, M, q0_term, q4_term, s_vals, chord=True, eps=None):
    """Bounds [lo, hi] on the m-th moment of the reduced measure, from c_1..c_n.

    A is a lower bound on the sum of the 2t pair masses coming from AM-GM, M the mass of
    the reduced measure. Same formulas as astra_compute_m_bounds."""
    lo, hi = -M, M
    K = n // m
    for s in s_vals:
        rho = s - sqrt(s * s - 1)
        tail = -log(1 - rho) - sum(rho ** r / r for r in range(1, K + 1))
        base = -log(rho) - 2 * max(tail, 0.0)
        se = so = 0.0
        for r in range(1, K + 1):
            term = (1 if r & 1 else -1) * rho ** r / (r * t) * cf[r * m]
            if r & 1:
                so += term
            else:
                se += term
        lo = max(lo, 0.5 * A * exp(base + se + so) - s * M)
        hi = min(hi, -(0.5 * A * exp(base + se - so) - s * M))
    if m == 1:
        lo = max(lo, 0.5 * A * q0_term - M)
        hi = min(hi, -(0.5 * A * q4_term - M))
    if chord:
        u = max(-1.0, min(1.0, cf[m] / (2.0 * t)))
        # enum_q pads A and M by 1e-6 each, so its eps is never below 2e-6 and its s never
        # above about 500. Without that floor s reaches 1e8 when AM-GM is an equality, and
        # A exp(lp) - s M loses eight digits to cancellation.
        e = max((M - A) / M, 2e-6) if eps is None else eps
        for s in ([1.0 + sqrt(max(1e-12, (1 - e) * (1 - u * u) / (2 * e)))] if e > 0 else []) + [3.0, 30.0]:
            lp = 0.5 * (1 + u) * log(s + 1) + 0.5 * (1 - u) * log(s - 1)
            lm = 0.5 * (1 - u) * log(s + 1) + 0.5 * (1 + u) * log(s - 1)
            lo = max(lo, A * exp(lp) - s * M)
            hi = min(hi, -(A * exp(lm) - s * M))
    return lo, hi


# ------------------------------------------------------------------ planted

def planted(a):
    import planted_check as pc
    import verify
    ns = argparse.Namespace(coef=3, random=a.random, family_n=a.family_n, seed=1)
    n = collections.Counter()
    fails = []
    tight = {'amgm': 1e9, 'moment': 1e9}
    for src, P in pc.sources(ns):
        if pc.is_pisot(P) is not True:
            continue
        st = pc.setup(P)
        if isinstance(st, str):
            continue
        case, delta, Q, k = st
        t, L = len(Q) - 1, Q[0]
        if L < 1 or t < 3:
            continue
        is_A = case == 'A'
        N, d, s = 2 * t, len(P) - 1, P[-1]
        n['Pisot unit polynomials with t >= 3'] += 1
        A0 = lift(Q)
        D = d_coeffs(A0, case, delta, t + 2)
        Pstar = P                                    # ascending coefficients of P* are P descending
        Dfull = [x - s * y for x, y in zip(P, P[::-1])]
        if Dfull[1:t + 2] != D[1:t + 2]:
            fails.append(('D does not match P* - sP', P)); continue
        # G = P*/D = g_0 / z + g_1 + g_2 z + ...
        g = []
        for i in range(t + 1):
            g.append((Pstar[i] - sum(g[j] * D[i + 1 - j] for j in range(i))) / Fraction(D[1]))
        E1 = -Q[1]
        F0 = Fraction(2 * (2 * t * L - E1 + (L if delta else 0)), L * L) - Fraction(2 * (k + is_A), L) - 1
        if g[0] != Fraction(-1, L) or g[1] != (F0 + 1) / 2:
            fails.append(('g_0 or g_1', P)); continue
        mu = [F0] + [g[m + 1] - (Fraction(1, L) if m == 1 else 0) for m in range(1, t)]
        # integer coefficients of P* from the recursion the prune uses
        for m in range(1, t):
            base = sum(g[i] * D[m + 2 - i] for i in range(m + 1))
            if base - L * g[m + 1] != Pstar[m + 1]:
                fails.append(('integer step', P, m))
        # masses at -1 and +1 from the residue formula r = -P*(zeta) / (zeta D'(zeta))
        def mass(z):
            pv = sum(c * z ** i for i, c in enumerate(Pstar))
            dv = sum(i * c * z ** (i - 1) for i, c in enumerate(Dfull) if i)
            return Fraction(-pv, z * dv)
        q0, q4 = abs(Q[-1]), abs(sum(c * 4 ** (t - i) for i, c in enumerate(Q)))
        w_m1 = Fraction(1, (2 if is_A else 1) * q0) if delta else Fraction(0)
        w_p1 = Fraction(1, (2 if delta else 1) * q4) if is_A else Fraction(0)
        r_m1 = mass(-1) if delta else Fraction(0)
        r_p1 = mass(1) if is_A else Fraction(0)
        if r_m1 < w_m1 or r_p1 < w_p1 or (delta and r_m1 <= 0) or (is_A and r_p1 <= 0):
            fails.append(('endpoint mass floor', P, r_m1, w_m1, r_p1, w_p1)); continue
        Mt = F0 - w_m1 - w_p1
        mut = [Mt] + [mu[m] - ((-1) ** m * w_m1 + w_p1) for m in range(1, t)]
        # true log D = log(Delta_z f(0)^delta |f(4)|^is_A), Delta_z = |Res(A0, A0')| / L^(2N-1)
        dA = [i * c for i, c in enumerate(A0)][1:]
        res = abs(verify.resultant(A0[::-1], dA[::-1]))
        if res == 0:
            n['skipped: repeated root'] += 1; continue
        logD = log(res) - (2 * N - 1) * log(L) + (log(q0) - log(L) if delta else 0) + (log(q4) - log(L) if is_A else 0)
        A_pair = N * exp((-(d + N) * log(L) - logD) / N)
        pair_mass = float(F0 - r_m1 - r_p1)
        if A_pair > pair_mass * (1 + 1e-9):
            fails.append(('AM-GM', P, A_pair, pair_mass)); continue
        tight['amgm'] = min(tight['amgm'], pair_mass / A_pair - 1)
        c = power_sums(A0, t)
        cf = [float(x) for x in c]
        q0t, q4t = exp((log(q0) - log(L)) / t), exp((log(q4) - log(L)) / t)
        M = float(Mt)
        for lvl in range(2, t):
            for m in range(1, lvl):
                lo, hi = moment_bounds(m, lvl, t, cf, A_pair, M, q0t, q4t, S_VALS + EXTRA_S)
                x = float(mut[m])
                n['moment bounds tested'] += 1
                if lo > -M or hi < M:
                    n['moment bounds that are not the trivial |moment| <= mass'] += 1
                if x < lo - 1e-9 * (1 + M) or x > hi + 1e-9 * (1 + M):
                    fails.append(('moment bound', P, lvl, m, lo, x, hi))
                tight['moment'] = min(tight['moment'], (x - lo) / M, (hi - x) / M)
        # positive semidefinite moment matrix: Levinson recursion, exact
        phi, beta = [Fraction(1)], Mt
        for m in range(1, t):
            if beta <= 0:
                fails.append(('norm not positive', P, m)); break
            al = (sum(phi[i] * mut[i + 1] for i in range(m - 1)) + mut[m]) / beta
            if abs(al) > 1:
                fails.append(('moment matrix', P, m, float(al))); break
            new = [Fraction(0)] + phi
            for i in range(m):
                new[i] -= al * phi[m - 1 - i]
            phi, beta = new, beta * (1 - al * al)
        n['all checks passed'] += not any(f[1] == P for f in fails[-3:])
        if n['Pisot unit polynomials with t >= 3'] % 500 == 0:
            print('...', n['Pisot unit polynomials with t >= 3'], file=sys.stderr, flush=True)
    for key in sorted(n):
        print(f'{n[key]:9d}  {key}')
    print(f'closest AM-GM: pair mass / A_pair - 1 = {tight["amgm"]:.3g}')
    print(f'closest moment bound: {tight["moment"]:.3g} of the mass')
    print(f'{len(fails)} failures')
    for f in fails[:10]:
        print('  FAIL', f)
    return 1 if fails else 0


# ------------------------------------------------------------------- replay

DUMP = r'''
static long long astra_dump_cnt=0;
static int astra_branch_feasible(int n, int is_A, int delta, double logD, double Q0_max, double Q4_max){
  int r = astra_branch_feasible_impl(n, is_A, delta, logD, Q0_max, Q4_max);
  if(!r){
    astra_dump_cnt++;
    if(astra_dump_cnt <= 400 || astra_dump_cnt % 997 == 0){
      fprintf(stderr, "ASTRADUMP %d %d %d %d %d %d %.17g %.17g %.17g %.17g %.17g", t, L, trace_k, n, is_A, delta,
              logD, Q0_max, Q4_max, cur_q0_floor, cur_q4_floor);
      for(int j=1;j<=n;j++) fprintf(stderr, " %lld", E_[j]);
      fprintf(stderr, "\n");
    }
  }
  return r;
}
'''


def build(tmp):
    src = open(os.path.join(REPO, 'muse-resume', 'pipeline', 'enum_q.c')).read()
    head = 'static int astra_branch_feasible(int n, int is_A, int delta, double logD, double Q0_max, double Q4_max){'
    tail = 'static inline int astra_mode_prune('
    assert src.count(head) == 1 and src.count(tail) == 1
    src = src.replace(head, head.replace('astra_branch_feasible', 'astra_branch_feasible_impl'))
    src = src.replace(tail, DUMP + tail)
    c = os.path.join(tmp, 'enum_q_dump.c')
    open(c, 'w').write(src)
    exe = os.path.join(tmp, 'enum_q_dump')
    subprocess.run(['gcc', '-O3', '-march=native', '-o', exe, c, '-lm'], check=True)
    return exe


def exact_search(row, cap=20000):
    """Repeat one decision exactly. Returns ('none' | 'path' | 'unknown', worst base error)."""
    t, L, k, n, is_A, delta = (int(x) for x in row[:6])
    logD, Q0, Q4, q0f, q4f = (float(x) for x in row[6:11])
    E = [L] + [int(x) for x in row[11:11 + n]]
    Q = [(-1) ** i * E[i] for i in range(n + 1)] + [0] * (t - n)
    A0 = lift(Q)                                     # coefficients 0..n depend on E_1..E_n only
    D = d_coeffs(A0, 'A' if is_A else 'B', delta, n + 1)
    # power sums c_1..c_n depend on the first n coefficients only (Newton)
    e = [Fraction((-1) ** j * A0[j], L) for j in range(n + 1)]
    c = [Fraction(2 * t)]
    for j in range(1, n + 1):
        s = (-1) ** (j - 1) * j * e[j]
        for i in range(1, j):
            s += (-1) ** (i - 1) * e[i] * c[j - i]
        c.append(s)
    cf = [float(x) for x in c]
    F0 = Fraction(2 * (2 * t * L - E[1] + (L if delta else 0)), L * L) - Fraction(2 * (k + is_A), L) - 1
    if F0 <= 0:
        return 'none', 0.0
    w_m1 = 1 / (Fraction(2 if is_A else 1) * Fraction(Q0)) if delta else Fraction(0)
    w_p1 = 1 / (Fraction(2 if delta else 1) * Fraction(Q4)) if is_A else Fraction(0)
    Mt = F0 - w_m1 - w_p1
    if Mt <= 0:
        return 'none', 0.0
    d = 2 * t + delta + (3 if is_A else 2)
    A = 2 * t * exp((-(d + 2 * t) * log(L) - logD) / (2 * t)) * (1 - 1e-9)
    M = float(Mt) * (1 + 1e-9)
    if A > M:
        return 'none', 0.0
    q0t, q4t = exp((log(q0f) - log(L)) / t), exp((log(q4f) - log(L)) / t)
    pad = Fraction(1, 10 ** 9) * (1 + F0)
    bounds = {}
    for m in range(1, n):
        lo, hi = moment_bounds(m, n, t, cf, A, M, q0t, q4t, S_VALS, chord=True)
        bounds[m] = (Fraction(lo) - pad, Fraction(hi) + pad)
    g = [Fraction(-1, L), (F0 + 1) / 2] + [None] * n
    gf = [-1.0 / L, 0.5 * (float(F0) + 1.0)] + [0.0] * n
    Df = [None] + [float(x) for x in D[1:]]
    mut = [Mt] + [None] * n
    state = {'nodes': 0, 'err': 0.0}

    def dfs(m, phi, beta):
        if m > n - 1:
            return 'path'
        state['nodes'] += 1
        if state['nodes'] > cap:
            return 'unknown'
        w_off = (-1) ** m * w_m1 + w_p1
        lo, hi = bounds[m]
        pred = None
        if beta is not None:
            pred = sum(phi[i] * mut[i + 1] for i in range(m - 1))
            lo, hi = max(lo, -pred - beta), min(hi, -pred + beta)
        base = sum(g[i] * D[m + 2 - i] for i in range(m + 1))
        basef = 0.0
        for i in range(m + 1):
            basef += gf[i] * Df[m + 2 - i]
        state['err'] = max(state['err'], abs(basef - float(base)))
        shift = Fraction(1, L) if m == 1 else Fraction(0)
        # mu_m = mut_m + w_off in [lo + w_off, hi + w_off];  c = base - L (mu_m + shift)
        c_lo = ceil(base - L * (hi + w_off + shift))
        c_hi = floor(base - L * (lo + w_off + shift))
        out = 'none'
        for cc in range(c_lo, c_hi + 1):
            g[m + 1] = (base - cc) / L
            gf[m + 1] = (basef - cc) / L
            mut[m] = g[m + 1] - shift - w_off
            nphi, nbeta = None, None
            if beta is not None:
                al = (pred + mut[m]) / beta
                if abs(al) > 1:
                    continue
                if abs(al) < 1:
                    nphi = [Fraction(0)] + phi
                    for i in range(m):
                        nphi[i] -= al * phi[m - 1 - i]
                    nbeta = beta * (1 - al * al)
            r = dfs(m + 1, nphi, nbeta)
            if r == 'path':
                return r
            if r == 'unknown':
                out = r
        return out

    res = dfs(1, [Fraction(1)], Mt)
    return res, state['err']


def replay(a):
    tasks = [  # (t, L, mode, seconds)
        (9, 7, 'B1', 30), (10, 7, 'B1', 60), (10, 7, 'A1B0', 60), (10, 7, 'A0', 60), (10, 8, 'B0', 60),
        (11, 5, 'B1', 60), (11, 7, 'A1B0', 60), (12, 7, 'B1', 90), (12, 8, 'A0', 60), (13, 7, 'B1', 90),
        (13, 8, 'A1B0', 90), (14, 9, 'B1', 90), (15, 9, 'A1B0', 90), (16, 10, 'B1', 90), (17, 10, 'A1B0', 90),
        (17, 9, 'B0', 90),
    ]
    tot = collections.Counter()
    worst = (0.0, None)
    with tempfile.TemporaryDirectory() as tmp:
        exe = build(tmp)
        for t, L, mode, sec in tasks:
            is_A, delta = mode in ('A0', 'A1', 'A1B0'), mode in ('A1', 'B1', 'A1B0')
            cn = 4 * t + 2 * delta - 2 * (2 + is_A) - L
            env = dict(os.environ, ENUM_Q_MODE=mode, ENUM_Q_TRACE='2', ENUM_Q_ASTRA='1',
                       ENUM_Q_MAX_SEC=str(sec))
            p = subprocess.run([exe, str(t), str(L), str(cn), '2'], env=env, capture_output=True, text=True)
            rows = [l.split()[1:] for l in p.stderr.splitlines() if l.startswith('ASTRADUMP')]
            m = re.search(r'astra_calls=(\d+) astra_prunes=(\d+) astra_bhits=(\d+)', p.stderr)
            cnt = collections.Counter()
            for row in rows:
                res, err = exact_search(row)
                cnt[res] += 1
                tol = 1e-5 * (1 + L)                 # enum_q's slack on the integer, at least this
                if err / tol > worst[0]:
                    worst = (err / tol, (t, L, mode, err))
                if res == 'path':
                    print('  EXACT SEARCH FINDS A PATH:', ' '.join(row))
            tot.update(cnt)
            print(f't={t} L={L} {mode}: calls, prunes, budget hits = {m.groups() if m else "?"}; '
                  f'replayed {len(rows)}: confirmed {cnt["none"]}, path found {cnt["path"]}, '
                  f'undecided {cnt["unknown"]}', flush=True)
    print(f'total replayed {sum(tot.values())}: confirmed {tot["none"]}, path found {tot["path"]}, '
          f'undecided {tot["unknown"]}')
    print(f'largest rounding error in base, as a fraction of the smallest slack enum_q allows: '
          f'{worst[0]:.2e} at (t, L, mode, error) = {worst[1]}')
    return 1 if tot['path'] else 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('what', choices=('planted', 'replay'))
    ap.add_argument('--random', type=int, default=20000)
    ap.add_argument('--family-n', type=int, default=34)
    a = ap.parse_args()
    sys.exit(planted(a) if a.what == 'planted' else replay(a))
