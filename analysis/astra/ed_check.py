#!/usr/bin/env python3
"""Review tools for the endpoint-dual cut in case B, delta = 1 (docs/ASTRA-early.md, ed_cut in enum_q.c).

  python3 analysis/astra/ed_check.py premises   # the inequality on real Pisot polynomials
  python3 analysis/astra/ed_check.py engine     # the C code against exact arithmetic (needs gcc)

The cut rejects a prefix c_1..c_n of power sums when, for some extra charge lambda,

    U_n(1 + lambda) + (2N+3) log L + N log(F/N) + J(lambda) < 0 .

  premises  takes real Pisot unit polynomials in case B with delta = 1, of any
            trace (the trace enters only through F), and checks on each the
            facts the cut uses and that the expression is never negative at any
            depth or charge.
  engine    builds enum_q.c with one change: ed_cut also prints its inputs and
            the values it computed. Each printed value is then recomputed here
            from the integer prefix alone, with the kernel built from its
            definition and 50-digit arithmetic. This measures the rounding
            error of the C code against its margin and checks every cut.

Needs mpmath. The engine test compiles a patched copy in a temporary folder and
does not touch the repository's enum_q.
"""
import argparse, collections, os, random, subprocess, sys, tempfile
from fractions import Fraction as Fr
from math import comb

from mpmath import mp

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import planted_check as pc
import caps_check

LAMBDAS = [Fr(x) for x in ('0.125', '0.25', '0.5', '1', '1.5', '2', '3', '4', '6', '8', '12')]   # ed_lam in enum_q.c
ENUM_Q = os.path.join(ROOT, 'muse-resume', 'pipeline', 'enum_q.c')


def to_mp(x):
    return mp.mpf(x.numerator) / x.denominator if isinstance(x, Fr) else mp.mpf(x)


def power_sums(A, count):
    """Power sums c_1..c_count of the roots of A_0 x^N + A_1 x^(N-1) + ..., by Newton's identities."""
    a = [Fr(x, A[0]) for x in A]
    c = [None]
    for k in range(1, count + 1):
        c.append(-k * a[k] - sum(a[i] * c[k - i] for i in range(1, k)))
    return c


def U(N, n, a, c):
    """p (N + a/2)^2 - (N + a^2/4) v - sum_{k<=n} w_k (c_k + (-1)^k a/2)^2 for the kernel of order N."""
    p, v, w = caps_check.kernel(N)
    a = to_mp(a)
    return p * (N + a / 2) ** 2 - (N + a * a / 4) * v - mp.fsum(
        w[k] * (to_mp(c[k]) + (-1) ** k * a / 2) ** 2 for k in range(1, n + 1))


def tail(N, L, F, lam):
    """(2N+3) log L + N log(F/N) + J(lambda)."""
    F, lam = to_mp(F), to_mp(lam)
    out = (2 * N + 3) * mp.log(L) + N * mp.log(F / N)
    if lam:
        out += lam * mp.log(L * F * lam / (N + lam)) + N * mp.log(mp.mpf(N) / (N + lam))
    return out


# ---------------------------------------------------------------- premises

def cmd_premises(a):
    mp.dps = 40
    tol = mp.mpf(10) ** -15
    n_stat, failures = collections.Counter(), []
    lowest = []
    gen = pc.sources(argparse.Namespace(coef=3, random=a.random, family_n=a.family_n, seed=1))
    for src, P in gen:
        if not pc.is_pisot(P):
            continue
        st = pc.setup(P)
        if isinstance(st, str) or st[0] != 'B' or st[1] != 1 or st[2][0] <= 0:
            continue
        case, delta, Q, k = st
        L, t = Q[0], len(Q) - 1
        N = 2 * t
        if N < 4:
            continue
        n_stat['Pisot unit polynomials in case B, delta 1'] += 1
        try:
            E = [(-1) ** i * Q[i] for i in range(t + 1)]                       # Q = L y^t - E_1 y^(t-1) + ...
            A = [sum((-1) ** i * E[i] * comb(2 * (t - i), j - i) for i in range(min(j, t) + 1))
                 for j in range(N + 1)]                                        # H = x^t Q(2 + x + 1/x)
            assert A == A[::-1] and A[0] == L
            F = Fr(2 * (A[1] + L), L * L) - Fr(2 * k, L) - 1                   # trace -k in place of -2
            m = abs(Q[-1])
            c = power_sums(A, t)
            # the roots and the masses, to test F, the endpoint floor and the AM-GM step
            ys = mp.polyroots(Q, maxsteps=400, extraprec=600)
            zs = []
            for y in ys:
                th = mp.acos(mp.re(y) / 2 - 1)
                zs += [mp.expj(th), mp.expj(-th)]
            s = P[-1]
            Ddesc = [x - s * y for x, y in zip(P, P[::-1])][::-1]
            mass = lambda z: mp.re(-mp.polyval(P[::-1], z) / (z * mp.polyval(Ddesc, z, derivative=True)[1]))
            r_end = mass(mp.mpf(-1))
            total = mp.fsum(mass(z) for z in zs) + r_end
            assert abs(total - to_mp(F)) < tol, 'F is not the total mass'
            assert r_end * m > 1 - tol, 'mass at -1 below 1/|Q(0)|'
            n_stat['  mass at -1 equal to 1/|Q(0)|'] += abs(r_end * m - 1) < tol
            logdelta = mp.fsum(mp.log(abs(z - x)) for z in zs for x in zs if x is not z)
            amgm = logdelta + mp.log(mp.mpf(m) / L) + (2 * N + 3) * mp.log(L) + N * mp.log((to_mp(F) - mp.mpf(1) / m) / N)
            assert amgm > -tol, 'AM-GM step'
            for i in range(1, t + 1):                                          # Newton sums against the roots
                assert abs(to_mp(c[i]) - mp.re(mp.fsum(z ** i for z in zs))) < mp.mpf(10) ** -10, 'power sums'
            worst = mp.inf
            for n in range(1, t):
                for lam in [Fr(0)] + LAMBDAS:
                    energy = U(N, n, 1 + lam, c) - (logdelta + (1 + lam) * mp.log(mp.mpf(m) / L))
                    assert energy > -tol, 'energy inequality'
                    val = U(N, n, 1 + lam, c) + tail(N, L, F, lam)
                    assert val > -tol, ('the cut would reject a real Pisot polynomial', n, float(lam), float(val))
                    worst = min(worst, val)
            if t > 1:
                lowest.append(worst)
                n_stat['  depths times charges checked'] += (t - 1) * 12
        except AssertionError as e:
            failures.append((str(e), P))
            print('FAILED', e, P, flush=True)
    for key in n_stat:
        print(f'{n_stat[key]:8d}  {key}')
    print(f'{len(failures):8d}  FAILED')
    print(f'smallest value of the cut expression on a real polynomial: {float(min(lowest)):.4f}')
    print(f'real polynomials where it comes below 1: {sum(1 for x in lowest if x < 1)}')
    return 1 if failures else 0


# ---------------------------------------------------------------- the C engine

OLD = '''static inline int ed_cut(int n){
  if(!ed_ready || n>=t) return 0;
  double b0=ck_const_[0][0]+ck_s_[0][n][0];
  double b1=ck_const_[1][0]+ck_s_[1][n][0];
  for(size_t i=0;i<ED_COUNT;i++){
    double val=b1+ed_lam[i]*(b1-b0)+ed_bias[n][i];
    if(isfinite(val) && val < -1e-6){ ed_hits[n]++; return ed_mode==2; }
  }
  return 0;
}'''
NEW = '''static long long edt_count=0, edt_printed=0;
static inline int ed_cut(int n){
  if(!ed_ready || n>=t) return 0;
  double b0=ck_const_[0][0]+ck_s_[0][n][0];
  double b1=ck_const_[1][0]+ck_s_[1][n][0];
  double vals[ED_COUNT], nearest=1e300; int cut=-1;
  for(size_t i=0;i<ED_COUNT;i++){
    double val=b1+ed_lam[i]*(b1-b0)+ed_bias[n][i];
    vals[i]=val;
    if(cut<0 && isfinite(val) && val < -1e-6) cut=(int)i;
    if(fabs(val+1e-6)<nearest) nearest=fabs(val+1e-6);
  }
  edt_count++;
  if(edt_printed<EDT_MAX && (edt_count%EDT_EVERY==0 || nearest<1e-3)){
    edt_printed++;
    fprintf(stderr,"EDT %d %d %d %.17g %.17g %.17g %d |",t,L,n,cur_F0,b0,b1,cut);
    for(int k=1;k<=n;k++) fprintf(stderr," %lld",(long long)AZ_[k]);
    fprintf(stderr," |");
    for(size_t i=0;i<ED_COUNT;i++) fprintf(stderr," %.17g",vals[i]);
    fprintf(stderr,"\\n");
  }
  if(cut>=0){ ed_hits[n]++; return ed_mode==2; }
  return 0;
}'''


def cmd_engine(a):
    mp.dps = 50
    src = open(ENUM_Q).read()
    assert src.count(OLD) == 1, 'ed_cut in enum_q.c is not the text this test was written for'
    tmp = tempfile.mkdtemp(prefix='ed_check_')
    with open(os.path.join(tmp, 'enum_q.c'), 'w') as f:
        f.write(src.replace(OLD, NEW))
    exe = os.path.join(tmp, 'enum_q')
    subprocess.run(['gcc', '-O3', '-fno-math-errno', '-march=native', f'-DEDT_MAX={a.max_lines}',
                    f'-DEDT_EVERY={a.every}', '-o', exe, os.path.join(tmp, 'enum_q.c'), '-lm'], check=True)
    stat = collections.Counter()
    worst = collections.defaultdict(float)
    closest_cut = -mp.inf
    cells = [tuple(int(x) for x in c.split(',')) for c in a.cells.split()]
    for t, L in cells:
        env = dict(os.environ, ENUM_Q_MODE='B1', ENUM_Q_TRACE='2', ENUM_Q_ENDPOINT_DUAL='2')
        proc = subprocess.run([exe, str(t), str(L), str(4 * t - 2 - L), '2', str(a.nodes)],
                              env=env, capture_output=True, text=True)
        lines = [x for x in proc.stderr.splitlines() if x.startswith('EDT ')]
        stat[f'cell t={t} L={L}: lines'] += len(lines)
        N = 2 * t
        for line in lines:
            head, mid, last = line[4:].split('|')
            tt, LL, n, F_c, b0, b1, cut = head.split()
            n, cut = int(n), int(cut)
            Aint = [L] + [int(x) for x in mid.split()]
            vals = [float(x) for x in last.split()]
            c = power_sums(Aint, n)
            F = Fr(2 * (Aint[1] + L), L * L) - Fr(4, L) - 1
            worst['F, relative'] = max(worst['F, relative'], abs(float((to_mp(F_c) - to_mp(F)) / to_mp(F))))
            u0, u1 = U(N, n, 0, c), U(N, n, 1, c)
            worst['running sums b0, b1'] = max(worst['running sums b0, b1'],
                                               abs(float(to_mp(b0) - u0)), abs(float(to_mp(b1) - u1)))
            exact_cut = -1
            for i, lam in enumerate(LAMBDAS):
                un = U(N, n, 1 + lam, c)
                same = un + tail(N, L, F * (1 + Fr(1, 10 ** 6)), lam)     # the C formula, in exact arithmetic
                true = un + tail(N, L, F, lam)                           # the mathematical quantity
                worst['value, same formula'] = max(worst['value, same formula'], abs(float(to_mp(vals[i]) - same)))
                stat['values compared'] += 1
                if vals[i] < -1e-6:
                    closest_cut = max(closest_cut, true)
                    if true >= 0:
                        stat['UNSOUND: C would cut, exact value >= 0'] += 1
                if true < 0 and exact_cut < 0:
                    exact_cut = i
            stat['calls compared'] += 1
            stat['calls where C cuts'] += cut >= 0
            stat['calls where exact arithmetic cuts'] += exact_cut >= 0
            stat['calls where exact cuts and C does not (lost to the margin, harmless)'] += exact_cut >= 0 and cut < 0
            stat['calls where C cuts and exact does not'] += cut >= 0 and exact_cut < 0
    for key in sorted(stat):
        print(f'{stat[key]:8d}  {key}')
    print('largest difference between the C code and exact arithmetic:')
    for key in sorted(worst):
        print(f'  {key:24s} {worst[key]:.3e}')
    print(f'exact value closest to zero among the cuts the C code makes: {float(closest_cut):.3e}')
    bad = stat['UNSOUND: C would cut, exact value >= 0'] + stat['calls where C cuts and exact does not']
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=['premises', 'engine'])
    ap.add_argument('--random', type=int, default=20000)
    ap.add_argument('--family-n', type=int, default=34)
    ap.add_argument('--cells', default='8,3 10,4 12,4 13,6 14,5 15,5 16,6 17,7', help='"t,L t,L ..."')
    ap.add_argument('--nodes', type=int, default=3_000_000, help='node cap per cell')
    ap.add_argument('--every', type=int, default=97, help='print every this many calls, plus all near the threshold')
    ap.add_argument('--max-lines', type=int, default=4000, help='printed calls per cell')
    a = ap.parse_args()
    return {'premises': cmd_premises, 'engine': cmd_engine}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
