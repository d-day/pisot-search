#!/usr/bin/env python3
"""The leaf test of enum_q.c against exact arithmetic.

  python3 analysis/astra/leaf_check.py

For a complete Q the search compares a lower bound lb on the total mass with the
total mass F0, and rejects Q when lb > F0 (1 + 1e-7). The bound needs the
discriminant of Q, which the code takes from the values of Q at the roots of Q',
in double precision (step 4 of rec). Since A12 a leaf the double test would reject is
decided again with a certified upper bound ld_x on log|disc Q| (leaf_ld_certified).

This script builds enum_q.c with one change, a line that prints lb, F0, the
double-precision log discriminant and ld_x at each leaf, and runs it on the path of

  * real Pisot unit polynomials with t >= 6 (any trace; the families of
    planted_check.py and the two known negative-trace ones with t <= 30),
  * the survivors of the production search (trace -2, t = 11 to 13).

Each printed number is compared with its value at 80 digits, the discriminant
being taken from its exact integer value. On a real
polynomial lb <= F0 must hold, and the polynomial must be printed. At every leaf
0 <= ld_x - log|D| <= 2e-12 must hold. Exit code 0 if all of this holds.

Needs gcc and mpmath. Works on a patched copy in a temporary folder.
"""
import argparse, collections, json, os, subprocess, sys, tempfile, time
from fractions import Fraction as Fr

from mpmath import mp

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lat_check as lc
import planted_check as pc
import caps_check

OLD = '        if(lb > cur_F0 * margin){'
NEW = ('        if(n == t){ double cx_ = 0.0; int cok_ = leaf_ld_certified(&cx_);\n'
       '          fprintf(stderr,"LEAF %.17g %.17g %.17g %d %.17g\\n",lb,cur_F0,log_disc_use,cok_,cx_); }\n' + OLD)
MARGIN = 1e-7
CERT_TOL = 2e-12         # allowed ld_x - log|D|


def build():
    src = open(lc.ENUM_Q).read()
    assert src.count(OLD) == 1, 'enum_q.c is not the text this test was written for'
    tmp = tempfile.mkdtemp(prefix='leaf_check_')
    with open(os.path.join(tmp, 'enum_q.c'), 'w') as f:
        f.write(src.replace(OLD, NEW))
    exe = os.path.join(tmp, 'enum_q')
    subprocess.run(['gcc', '-O3', '-fno-math-errno', '-march=native', '-o', exe,
                    os.path.join(tmp, 'enum_q.c'), '-lm'], check=True)
    return exe


def abs_disc(Q):
    """|disc Q| as an exact integer: |Res(Q, Q')| / |Q_0|, by Euclid's algorithm over the rationals."""
    n = len(Q) - 1
    a = [Fr(q) for q in Q]
    b = [Fr(q * (n - i)) for i, q in enumerate(Q[:-1])]
    res = Fr(1)
    while len(b) > 1:
        r = a[:]
        for i in range(len(a) - len(b) + 1):
            f = r[i] / b[0]
            for j in range(len(b)):
                r[i + j] -= f * b[j]
        r = r[len(a) - len(b) + 1:]
        while r and r[0] == 0:
            r = r[1:]
        if not r:
            return 0
        res *= abs(b[0]) ** ((len(a) - 1) - (len(r) - 1))
        a, b = b, r
    res *= abs(b[0]) ** (len(a) - 1)
    d = res / abs(Q[0])
    assert d.denominator == 1
    return d.numerator


def exact(case, delta, Q, k):
    """(lb, F0, log disc) as calc_whole_lb defines them, at the working precision."""
    L, t = Q[0], len(Q) - 1
    is_A = case == 'A'
    d = 2 * t + delta + (3 if is_A else 2)
    ld = mp.log(abs_disc(Q))                              # log |disc Q|, from the exact integer
    Q0, Q4 = abs(Q[-1]), abs(sum(q * 4 ** (t - i) for i, q in enumerate(Q)))
    logP = (2 * ld + (2 if delta else 1) * mp.log(Q0) + (2 if is_A else 1) * mp.log(Q4)
            - ((2 * t - 2) + delta + (1 if is_A else 0)) * mp.log(L))
    lb = 2 * t * mp.exp((-d * mp.log(L) - logP) / (2 * t))
    if delta:
        lb += mp.mpf(1) / Q0 / (2 if is_A else 1)
    if is_A:
        lb += mp.mpf(1) / Q4 / (2 if delta else 1)
    if not is_A and delta and Q0 % 2 == 0:               # the endpoint parity rule, B1 only
        lb += mp.mpf(1) / Q0
    E1 = -Q[1]
    F0 = mp.mpf(2 * (2 * t * L - E1 + (L if delta else 0))) / (L * L) - mp.mpf(2 * (k + (1 if is_A else 0))) / L - 1
    return lb, F0, ld


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--family-n', type=int, default=34)
    ap.add_argument('--stride', type=int, default=1, help='use every this many production survivors')
    a = ap.parse_args()
    mp.dps = 80
    t0 = time.time()
    exe = build()
    rows = collections.defaultdict(lambda: collections.defaultdict(float))
    stat = collections.Counter()

    def one(kind, case, delta, Q, k, real):
        L, t = Q[0], len(Q) - 1
        E = [(-1) ** i * Q[i] for i in range(t + 1)]
        proc = lc.search(exe, f'{case}{delta}', t, L, lc.ceiling_num(case, delta, t, L, k),
                         lc.window_pins(E, t, 0, 0), k)
        leaf = [x.split() for x in proc.stderr.splitlines() if x.startswith('LEAF ')]
        r = rows[(kind, t)]
        r['polynomials'] += 1
        if len(leaf) != 1:
            r['leaf not reached'] += 1
            return
        lb_c, F0_c, ld_c = (float(v) for v in leaf[0][1:4])
        cert_ok, ldx = int(leaf[0][4]), float(leaf[0][5])
        lb, F0, ld = exact(case, delta, Q, k)
        assert abs(F0_c - F0) < 1e-9 * abs(F0), 'F0'
        r['ld error'] = max(r['ld error'], abs(float(ld_c - ld)))
        if not cert_ok:
            r['no bound'] += 1
            stat['FAILED: no certified bound at a leaf'] += 1
        else:
            dx = float(mp.mpf(ldx) - ld)
            r['ld_x max'] = max(r['ld_x max'], dx)
            r['ld_x min'] = min(r['ld_x min'], dx) if r['ld_x n'] else dx
            r['ld_x n'] += 1
            if dx < 0 or dx > CERT_TOL:
                stat['FAILED: ld_x - log|D| outside [0, 2e-12]'] += 1
        err = abs(float(mp.mpf(lb_c) / lb - 1))
        r['lb error'] = max(r['lb error'], err)
        r['error above the margin'] += err > MARGIN
        if real:
            if lb > F0 * (1 + mp.mpf(10) ** -60):
                stat['FAILED: exact bound above F0 on a real polynomial'] += 1
            r['bound met with equality'] += abs(lb / F0 - 1) < mp.mpf(10) ** -60
            r['double test rejects'] += lb_c > F0_c * (1 + MARGIN)
            if not lc.printed(proc, Q):
                r['not printed'] += 1
                stat['real polynomials the search does not print'] += 1
                print(f'NOT PRINTED {case}{delta} t={t} L={L} trace {-k}: exact lb/F0 - 1 = {float(lb / F0 - 1):.1e}, '
                      f'C lb/F0 - 1 = {lb_c / F0_c - 1:.3e}, Q = {Q}', flush=True)

    known = [P for _, P in caps_check.controls() if len(P) - 1 <= 40]
    gen = pc.sources(argparse.Namespace(coef=0, random=0, family_n=a.family_n, seed=1))
    for P in known + [P for _, P in gen]:
        if len(P) - 1 < 14 or not pc.is_pisot(P):
            continue
        st = pc.setup(P)
        if isinstance(st, str) or st[2][0] <= 0 or not 6 <= len(st[2]) - 1 <= 30:
            continue
        one('real', *st, True)
    for line in list(open(lc.SURVIVORS))[::a.stride]:
        row = json.loads(line)
        one('survivor', row['case'], row['delta'], row['Q'], 2, False)

    cols = ['polynomials', 'leaf not reached', 'ld error', 'lb error', 'error above the margin',
            'bound met with equality', 'not printed']
    print('kind      t  polys  no leaf  max error of   max relative   above the  equality  not      double   no     ld_x - log|D|')
    print('                           log disc       error of lb    margin      cases     printed  rejects  bound  min          max')
    for (kind, t) in sorted(rows):
        r = rows[(kind, t)]
        print(f'{kind:8s} {t:2d} {int(r[cols[0]]):6d} {int(r[cols[1]]):8d}  {r[cols[2]]:12.3e}  {r[cols[3]]:12.3e} '
              f'{int(r[cols[4]]):10d} {int(r[cols[5]]):9d} {int(r[cols[6]]):8d} {int(r["double test rejects"]):8d} '
              f'{int(r["no bound"]):6d} {r["ld_x min"]:11.3e} {r["ld_x max"]:11.3e}')
    print(f'margin of the leaf test: {MARGIN:g} (relative, on lb); allowed ld_x - log|D|: 0 to {CERT_TOL:g}')
    print('"double rejects": real polynomials the double-precision test would reject (the certified bound then decides again)')
    for key in stat:
        print(f'{stat[key]:6d}  {key}')
    print(f'{time.time() - t0:.0f} s')
    return 1 if stat else 0


if __name__ == '__main__':
    sys.exit(main())
