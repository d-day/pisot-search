#!/usr/bin/env python3
"""Checks for the root-bound caps (ROOT_EXCL_L in muse-resume/pipeline/worker.py).

  python3 analysis/root_caps/check_caps.py witnesses   # the certificates, exactly; coverage; the table
  python3 analysis/root_caps/check_caps.py kernel      # the kernel enclosures against the kernel's definition
  python3 analysis/root_caps/check_caps.py premises    # the facts the bound uses, on real Pisot polynomials

  witnesses  runs every certificate of caps_witnesses.jsonl through certify.py (exact
             interval arithmetic, standard library only), checks that each capped cell
             is covered for all eight vanishing patterns and every admissible first
             coefficient, and that the resulting thresholds are ROOT_EXCL_L in worker.py.
  kernel     builds K_M from its definition at 120 digits (the code of
             analysis/astra/caps_check.py) and checks that p, K_M(0) and every weight
             lie inside the enclosures certify.py uses, for each M in the certificates.
  premises   takes real Pisot unit polynomials of any trace and checks, on each one,
             the facts of DERIVATION.md: the range of the first coefficient, the
             resultant identity in exact integers, the endpoint and parity relations,
             the conjugate-pair product, identity (2), the two energy inequalities, and
             that the certified bound equals the AM-GM quantity G >= 0 plus slacks that
             are each computed from the polynomial and each >= 0.

kernel and premises need mpmath. Nothing here runs the searcher or the verifier.
"""
import argparse, ast, collections, json, os, random, re, sys
from fractions import Fraction as Fr
from math import isqrt

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
ASTRA = os.path.join(ROOT, 'analysis', 'astra')
sys.path.insert(0, HERE)
import certify

WITNESSES = os.path.join(HERE, 'caps_witnesses.jsonl')
TIGHT = os.path.join(HERE, 'tight_unit.jsonl')
CASES = ('B0', 'B1', 'A0', 'A1')


def load(path=WITNESSES):
    with open(path, encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def worker_literal(name):
    with open(os.path.join(ROOT, 'muse-resume', 'pipeline', 'worker.py'), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == name:
            return ast.literal_eval(node.value)


# ---------------------------------------------------------------- witnesses

def excluded_cells(rows):
    """{(t, case, L): least negative bound} for every cell the certificates exclude in full.

    A cell counts only if all eight masks are present and, for each one, the certified
    ranges cover every admissible first coefficient. Anything else raises."""
    cover = collections.defaultdict(certify.Cover)
    worst = {}
    for row in rows:
        assert not row.get('prefix') and row.get('k', 2) == 2, 'a cap certificate is a root certificate for trace -2'
        assert None not in row['range']
        ok, where, bound = certify.check(row)
        assert ok, ('certificate fails', row['t'], row['case'], row['L'], row['mask'], row['range'], where, bound)
        cell = (row['t'], row['case'], row['L'])
        cover[cell + (row['mask'],)].add(*row['range'])
        worst[cell] = max(worst.get(cell, bound), bound)
    for t, case, L in worst:
        for mask in range(8):
            c = certify.Cell(t, case, L, mask)
            assert (t, case, L, mask) in cover, ('no certificate for mask', t, case, L, mask)
            gaps = cover[(t, case, L, mask)].gaps(c.lo, c.hi)
            assert gaps == [], ('first coefficients not covered', t, case, L, mask, gaps)
    return worst


def thresholds(cells, astra):
    """First excluded L per (t, case, delta): the certified cells must join ASTRA's threshold
    without a hole, because the worker skips every L from the threshold upward."""
    by = collections.defaultdict(set)
    for t, case, L in cells:
        by[(t, case[0], int(case[1]))].add(L)
    table = {}
    for key, Ls in sorted(by.items()):
        top = astra[key]                      # ASTRA: no Pisot unit with L >= top
        assert Ls == set(range(min(Ls), top)), ('certified L do not reach ASTRA\'s threshold', key, sorted(Ls), top)
        table[key] = min(Ls)
    return table


def cmd_witnesses(a):
    rows = load()
    cells = excluded_cells(rows)
    astra = worker_literal('ASTRA_EXCL_L')
    table = thresholds(cells, astra)
    by_variant = collections.Counter(r['variant'] for r in rows)
    print(f'{len(rows)} certificates, all negative in exact arithmetic '
          f'({", ".join(f"{n} {v}" for v, n in sorted(by_variant.items()))})')
    print(f'least negative bound: {max(cells.values()):.6f}')
    print('cell         masks  first coefficients  certificates  least negative bound')
    for (t, case, L), bound in sorted(cells.items()):
        c = certify.Cell(t, case, L, 0)
        n = sum(1 for r in rows if (r['t'], r['case'], r['L']) == (t, case, L))
        print(f't={t} {case} L={L:<3d} 8      {c.lo}..{c.hi:<12d}  {n:<12d}  {bound:.6f}')
    print('t   case  ASTRA first excluded L  with these certificates')
    for (t, case, delta), L in sorted(table.items()):
        print(f'{t}  {case}{delta}    {astra[(t, case, delta)]:<22d}  {L}')
    used = worker_literal('ROOT_EXCL_L')
    if used is None:
        print(f'{len(cells)} cells excluded; worker.py has no ROOT_EXCL_L, so none of them is skipped')
        return 0
    assert used == table, ('ROOT_EXCL_L in worker.py differs from what the certificates prove', used, table)
    print(f'{len(cells)} cells excluded; the thresholds are identical to ROOT_EXCL_L in worker.py')
    return 0


# ---------------------------------------------------------------- kernel

def _mp():
    try:
        import mpmath
    except ImportError:
        raise SystemExit('this command needs mpmath (cluster/requirements.txt)')
    return mpmath.mp


def _astra_tools():
    sys.path.insert(0, ASTRA)
    import caps_check, planted_check, verify
    return caps_check, planted_check, verify


def cmd_kernel(a):
    mp = _mp()
    caps_check, _, _ = _astra_tools()
    mp.dps = 60
    to_mp = lambda x: mp.mpf(x.numerator) / x.denominator
    Ms = sorted({r['M'] for r in load()} | {12, 24, 36})
    widest = 0
    for M in Ms:
        p, v, w = caps_check.kernel(M)                      # from the definition, 120 digits
        P, V, W = certify.kernel(M)
        for name, x, I in [('p', p, P), ('K(0)', v, V)] + [(f'w_{k}', w[k], W[k]) for k in range(1, M - 1)]:
            assert to_mp(I.lower()) <= x <= to_mp(I.upper()), (M, name, 'outside its enclosure')
            widest = max(widest, float(I.upper() - I.lower()))
        low = mp.inf
        for i in range(1, 4001):                            # K_M >= log|2 sin(theta/2)|
            th = mp.pi * i / 4000
            K = p - mp.fsum(w[k] * mp.cos(k * th) for k in range(1, M - 1))
            low = min(low, K - mp.log(2 * mp.sin(th / 2)))
        assert low > -mp.mpf(10) ** -40, (M, low)
    print(f'M = {", ".join(map(str, Ms))}: p, K_M(0) and all weights from the definition lie inside')
    print(f'the enclosures of certify.py (widest enclosure {widest:.1e}); K_M >= log|2 sin(theta/2)| on 4,000 points')
    return 0


# ---------------------------------------------------------------- premises on real Pisot polynomials

def polyval(desc, x):
    r = 0
    for c in desc:
        r = r * x + c
    return r


def premises_one(P, st, tools, mp, rng, stat, lows):
    caps_check, pc, verify = tools
    case, delta, Q, k = st
    L, t, e = Q[0], len(Q) - 1, int(case == 'A')
    d = len(P) - 1
    assert d == 2 * t + e + delta + 2
    mask = sum(1 << (j - 1) for j in (1, 2, 3) if polyval(Q, j) == 0)
    cell = certify.Cell(t, f'{case}{delta}', L, mask, k)
    H0 = verify.lift(Q)                                   # palindromic: L, A_1, A_2, ...
    A1 = H0[1]
    # the range of the first coefficient
    assert cell.F(A1) > 0 and cell.lo <= A1 <= cell.hi, 'first coefficient outside the admissible range'
    # resultant identity (3), in integers
    P1, Pm1 = abs(polyval(P, 1)), abs(polyval(P, -1))
    full = abs(verify.resultant(P, P[::-1]))
    assert P1 and Pm1 and full % (P1 * Pm1) == 0
    n2 = full // (P1 * Pm1)
    assert n2 >= 1 and isqrt(n2) ** 2 == n2, 'n^2 is not a positive square'
    res_H0 = abs(verify.resultant(H0, P[::-1]))
    assert res_H0 == P1 ** (1 - e) * Pm1 ** (1 - delta) * n2, 'resultant identity'
    stat['resultant identity, exact'] += 1
    stat['resultant identity, exact, with n > 1'] += n2 > 1
    lows['n = prod (1 - a_i a_j)'].append(isqrt(n2))
    # endpoint values and parity
    Q0, Q4 = abs(polyval(Q, 0)), abs(polyval(Q, 4))
    if case == 'B' and not delta:
        assert Q0 == 2 * Pm1 and Q4 == 2 * P1
    if case == 'B' and delta:
        assert Q4 == P1 and (Q0 % 2 or Pm1 % 2 == 0)
    if case == 'A' and not delta:
        assert Q0 == Pm1 and (Q0 % 2 or P1 % 2 == 0)
    if cell.N < 2:
        stat['skipped after the exact checks: fewer than two poles left'] += 1
        return
    # the integers X_j
    U = Q
    for j in cell.J:
        U, rem = verify.divlin(U, j)
        assert rem == 0
    X = [abs(polyval(U, j)) for j in range(5)]
    assert all(X) and Q0 == cell.k0 * X[0] and Q4 == cell.k4 * X[4]
    assert X[0] % 2 == X[2] % 2 == X[4] % 2 and X[1] % 2 == X[3] % 2
    # roots of R (in z), masses
    try:
        ys = mp.polyroots(U, maxsteps=400, extraprec=600)
    except mp.NoConvergence:
        stat['skipped: root finder did not converge'] += 1
        return
    tol = mp.mpf(10) ** -15
    assert all(abs(mp.im(y)) < tol and 0 < mp.re(y) < 4 for y in ys), 'root of Q outside (0, 4)'
    zs = []
    for y in ys:
        th = mp.acos(mp.re(y) / 2 - 1)
        zs += [mp.expj(th), mp.expj(-th)]
    s = P[-1]
    Ddesc = [x - s * y for x, y in zip(P, P[::-1])][::-1]
    Pstar = P[::-1]
    mass = lambda z: abs(mp.polyval(Pstar, z)) / abs(mp.polyval(Ddesc, z, derivative=True)[1])
    masses = [mass(z) for z in zs]
    y_mass = mp.fsum(masses)
    N = cell.N
    logL = mp.log(L)
    logX = [mp.log(x) for x in X]
    # pole masses: F - (mass on the roots of R) = sum alpha_j pi_j / X_j
    to_mp = lambda x: mp.mpf(x.numerator) / x.denominator
    mid = lambda I: (to_mp(I.lower()) + to_mp(I.upper())) / 2
    site_z = [mp.mpf(-1), mp.expj(2 * mp.pi / 3), mp.mpc(0, 1), mp.expj(mp.pi / 3), mp.mpf(1)]   # y = 0..4
    poles = mp.mpf(0)
    for j in range(5):
        if cell.take[j]:
            poles += mid(cell.alpha[j]) * abs(mp.polyval(Pstar, site_z[j])) / X[j]
    assert abs(to_mp(cell.F(A1)) - y_mass - poles) < mp.mpf(10) ** -12, 'total mass'
    # conjugate-pair product
    pair = mp.fsum(mp.log(abs(z * z - 1)) for z in zs)
    assert abs(pair - (logX[0] + logX[4] - 2 * logL)) < mp.mpf(10) ** -12, 'conjugate-pair product'
    stat['conjugate-pair product'] += 1
    # identity (2)
    logdelta = mp.fsum(mp.log(abs(z - x)) for z in zs for x in zs if x is not z)
    nu2 = 1
    for j in cell.J:
        nu2 *= abs(verify.resultant([1, 2 - j, 1], Pstar))
    assert res_H0 % nu2 == 0
    lhs = -mp.fsum(mp.log(r) for r in masses)
    rhs = -mp.log(res_H0 // nu2) + (d + N) * logL + logdelta + mp.fsum(cell.r[j] * (logX[j] - logL) for j in range(5))
    assert abs(lhs - rhs) < mp.mpf(10) ** -10 * (1 + abs(lhs)), 'identity (2)'
    stat['identity (2)'] += 1
    # energy inequalities (4) and its pair-reduced form, true moments, random charges
    ws = [-z for z in zs]
    ang = [mp.arg(w) for w in ws]
    for M in (12, 24):
        kp, kv, kw = certify.kernel(M)
        p, v, w = mid(kp), mid(kv), [None] + [mid(x) for x in kw[1:]]
        q = [mp.mpf(rng.uniform(0, 4)) if rng.random() < 0.8 else mp.mpf(0) for _ in range(5)]
        T = N + mp.fsum(q)
        Sq = mp.fsum(q[j] ** 2 / certify.SIZE[j] for j in range(5))
        inter = mp.fsum(mid(cell.I[i][j]) * q[i] * q[j] for i in range(5) for j in range(5) if q[i] and q[j])
        mom = lambda kk: mp.fsum(mp.cos(kk * th) for th in ang)
        sk = lambda kk: mp.fsum(q[j] * to_mp(certify.cosk(kk, j)) for j in range(5))
        left = logdelta + mp.fsum(2 * q[j] * (logX[j] - logL) for j in range(5)) + inter
        right = p * T * T - v * (N + Sq) - mp.fsum(w[kk] * (mom(kk) + sk(kk)) ** 2 for kk in range(1, M - 1))
        lows['energy inequality (4), slack'].append(right - left)
        assert right - left > -mp.mpf(10) ** -9, 'energy inequality (4)'
        left2 = left - pair
        right2 = right - N * p + mp.fsum(w[kk] * mom(2 * kk) for kk in range(1, M - 1))
        lows['pair-reduced energy inequality, slack'].append(right2 - left2)
        assert right2 - left2 > -mp.mpf(10) ** -9, 'pair-reduced energy inequality'
    # The certified bound, taken apart. For any witness, DERIVATION.md says
    #     bound = G + (resultant step) + (energy step) + (integer supremum) + (squares) + (free moments),
    # where G = tau y - N (1 + log tau) - sum log r >= 0 by AM-GM and each bracket is a
    # slack that is >= 0 for its own reason. Every bracket is computed here from the
    # polynomial itself, so the equation tests each constant of certify.py.
    A = H0[1:]
    sumlog = mp.fsum(mp.log(r) for r in masses)
    pi = [None] * 5                                        # |P*| at the sites that are poles
    for j in range(5):
        if cell.take[j]:
            pi[j] = abs(mp.polyval(Pstar, site_z[j]))
    for variant in ('old', 'circ', 'disc'):
        ident, circ, disc = variant != 'old', variant == 'circ', variant == 'disc'
        for trial in range(4):
            M = (12, 24)[trial % 2]
            K = M - 2
            tau = Fr(int(mp.nint(N / y_mass * mp.exp(rng.uniform(-0.3, 0.3)) * 1000)) or 1, 1000)
            lam = [Fr(rng.randint(0, 400), 100) for _ in range(5)]
            if ident:
                lam = [x + 2 if j in cell.J else x for j, x in enumerate(lam)]
            Ps = [] if trial < 2 else [[Fr(rng.randint(-40, 40), 100) for _ in range(rng.randint(1, min(M - 1, 6)))]]
            W = certify.Witness(cell, variant, M, tau, lam, Ps)
            kp, kv, kw = certify.kernel(M)
            p, v, w = mid(kp), mid(kv), [None] + [mid(x) for x in kw[1:]]
            tau_, lam_ = to_mp(tau), [to_mp(x) for x in lam]
            G = tau_ * y_mass - N * (1 + mp.log(tau_)) - sumlog
            assert G > -mp.mpf(10) ** -12, 'AM-GM step'
            # resultant step
            step_res = mp.log(n2) if ident else mp.log(res_H0 // nu2)
            # energy step, with the charges of this variant
            eps = [mp.mpf(x) for x in cell.r]
            if ident:
                eps[0], eps[4] = mp.mpf(2 * delta - 1), mp.mpf(2 * e - 1)
            if disc:
                eps[0], eps[4] = eps[0] + 1, eps[4] + 1
            q = [(max(eps[j], 0) + lam_[j]) / 2 for j in range(5)]
            T = N + mp.fsum(q)
            Sq = mp.fsum(q[j] ** 2 / certify.SIZE[j] for j in range(5))
            inter = mp.fsum(mid(cell.I[i][j]) * q[i] * q[j] for i in range(5) for j in range(5) if q[i] and q[j])
            mom = [None] + [mp.fsum(mp.cos(kk * th) for th in ang) for kk in range(1, 2 * K + 1)]
            sk = [None] + [mp.fsum(q[j] * to_mp(certify.cosk(kk, j)) for j in range(5)) for kk in range(1, K + 1)]
            right = p * T * T - v * (N + Sq) - mp.fsum(w[kk] * (mom[kk] + sk[kk]) ** 2 for kk in range(1, K + 1)) - inter \
                - mp.fsum(2 * q[j] * (logX[j] - logL) for j in range(5))
            step_energy = right - logdelta
            step_high = mp.mpf(0)
            if disc:                                       # conjugate pairs taken out exactly
                step_energy = right - N * p + mp.fsum(w[kk] * mom[2 * kk] for kk in range(1, K + 1)) - (logdelta - pair)
                step_high = mp.fsum(w[kk] * (N - mom[2 * kk]) for kk in range(K // 2 + 1, K + 1))
            # integer supremum against the true integers
            true_sites = mp.mpf(0)
            for j in range(5):
                if j in (0, 4):
                    true_sites += -lam_[j] * logX[j] - tau_ * mid(cell.alpha[j]) * pi[j] / X[j] if cell.take[j] \
                        else -(lam_[j] + int(circ)) * logX[j]
                elif j in cell.J:
                    true_sites += -lam_[j] * logX[j] - tau_ * mid(cell.alpha[j]) * pi[j] / X[j] \
                        + (2 * mp.log(pi[j]) if ident else 0)
                else:
                    true_sites += -lam_[j] * logX[j]
            step_sup = to_mp(certify.xsup(cell, variant, tau, lam).upper()) - true_sites
            # squares and free moments
            Rk = [mp.mpf(0)] * (K + 1)
            for Pi in Ps:
                for kk in range(len(Pi)):
                    Rk[kk] += to_mp(sum(Pi[i] * Pi[i + kk] for i in range(len(Pi) - kk)))
            step_squares = N * Rk[0] + 2 * mp.fsum(Rk[kk] * mom[kk] for kk in range(1, K + 1))
            ell = [None] + [2 * Rk[kk] + (w[kk // 2] if disc and kk % 2 == 0 else 0) for kk in range(1, K + 1)]
            for n in sorted({1, min(len(A), K)}):
                step_free = mp.fsum(w[kk] * (mom[kk] + sk[kk] - ell[kk] / (2 * w[kk])) ** 2 for kk in range(n + 1, K + 1))
                steps = dict(resultant=step_res, energy=step_energy, high=step_high, supremum=step_sup,
                             squares=step_squares, free=step_free)
                for name, val in steps.items():
                    assert val > -mp.mpf(10) ** -9, (f'{name} step negative', variant, M, n, float(val))
                    lows[f'slack of the {name} step'].append(val)
                bound = to_mp(W.upper(A[:n]))
                gap = bound - (G + mp.fsum(steps.values()))
                assert abs(gap) < mp.mpf(10) ** -8, ('bound is not G plus its slacks', variant, M, n, float(gap))
                lows[f'|bound - (G + slacks)| ({variant})'].append(abs(gap))
                lows[f'bound ({variant})'].append(bound)
                stat['bound taken apart'] += 1
    stat[f'checked in full (mask {mask})'] += 1


def tight_unit(mp):
    """The real unit z^8 - z^7 - z^6 + z^2 - 1 (trace +1, H0 = z^6 + 1): here the bound of
    variants old and circ is 0 up to the rounding of the stored witnesses."""
    out = []
    for row in load(TIGHT):
        cell = certify.Cell(row['t'], row['case'], row['L'], row['mask'], row['k'])
        bound = certify.witness_from(row, cell).upper(row['A'])
        assert bound >= 0, ('bound negative on a real Pisot polynomial', row['variant'], row['M'], float(bound))
        if row['variant'] != 'disc':
            assert bound < Fr(1, 10 ** 5), ('expected equality on this unit', row['variant'], row['M'], float(bound))
        out.append((row['variant'], row['M'], float(bound)))
    return out


def cmd_premises(a):
    mp = _mp()
    tools = caps_check, pc, verify = _astra_tools()
    mp.dps = 40
    rng = random.Random(a.seed)
    stat, lows, failures = collections.Counter(), collections.defaultdict(list), []
    shape = collections.Counter()
    src = pc.sources(argparse.Namespace(coef=a.coef, random=a.random, family_n=a.family_n, seed=1))
    for name, P in list(caps_check.controls()) + list(src):
        if not pc.is_pisot(P):
            continue
        st = pc.setup(P)
        if isinstance(st, str) or st[2][0] <= 0 or len(st[2]) < 3:
            stat['skipped: no Q of degree >= 2'] += 1
            continue
        stat['Pisot unit polynomials'] += 1
        if stat['Pisot unit polynomials'] % 250 == 0:
            print('...', stat['Pisot unit polynomials'], 'so far', file=sys.stderr, flush=True)
        try:
            premises_one(P, st, tools, mp, rng, stat, lows)
        except AssertionError as err:
            failures.append((str(err), P))
            print('FAILED', err, P, st, flush=True)
            continue
        L = st[2][0]
        shape['trace < 0' if st[3] > 0 else 'trace >= 0'] += 1
        shape['L = 1' if L == 1 else 'L = 2..5' if L <= 5 else 'L > 5'] += 1
        shape[f'case {st[0]}{st[1]}'] += 1
        d = len(P) - 1
        shape['degree ' + ('6-12' if d <= 12 else '13-20' if d <= 20 else '21-38' if d <= 38 else '39 and up')] += 1
    for key in sorted(stat):
        print(f'{stat[key]:8d}  {key}')
    print(f'{len(failures):8d}  FAILED')
    for key in sorted(shape):
        print(f'{shape[key]:8d}  {key}')
    print('smallest value seen (largest, for the differences that must vanish):')
    for key in sorted(lows):
        pick, word = (max, 'max') if key.startswith('|') else (min, 'min')
        print(f'  {key:48s} {word} {float(pick(lows[key])):.6g} over {len(lows[key])}')
    print('the unit z^8 - z^7 - z^6 + z^2 - 1, stored witnesses, exact value of the bound:')
    for variant, M, bound in tight_unit(mp):
        print(f'  {variant:4s} M={M:<3d} {bound:.3e}')
    return 1 if failures else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['witnesses', 'kernel', 'premises'])
    ap.add_argument('--coef', type=int, default=2)
    ap.add_argument('--random', type=int, default=6000)
    ap.add_argument('--family-n', type=int, default=30)
    ap.add_argument('--seed', type=int, default=1)
    a = ap.parse_args()
    return {'witnesses': cmd_witnesses, 'kernel': cmd_kernel, 'premises': cmd_premises}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
