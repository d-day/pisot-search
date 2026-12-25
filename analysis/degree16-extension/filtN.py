# Degree-generic version of docs/trace-minus-1-proof/filt.txt (benchmark only).
# Keeps degree-N rows with N distinct real roots, all positive, >= N-1 strictly below 4.
# Reports how many of those also have f(4) < 0 (exactly one root above 4), and writes
# exact_degN_S{S}.txt (all kept) plus exactB_degN_S{S}.txt (kept and f(4) < 0).
# usage: python3 filtN.py N file...   reads raw/deg9_S15.txt etc. (enumN output), writes exact_deg9_S15.txt and exactB_deg9_S15.txt next to it
import sys, os
from fractions import Fraction as Fr

def ev(p, x):
    v = 0
    for a in p:
        v = v * x + a
    return v

def deriv(p):
    n = len(p) - 1
    return [a * (n - i) for i, a in enumerate(p[:-1])]

def rem(f, g):
    f = [Fr(a) for a in f]
    while len(f) >= len(g) and any(f):
        q = f[0] / g[0]
        for i in range(len(g)):
            f[i] -= q * g[i]
        f.pop(0)
    while f and f[0] == 0:
        f.pop(0)
    return f

def sturm(p):
    s = [[Fr(a) for a in p], [Fr(a) for a in deriv(p)]]
    while True:
        r = rem(s[-2], s[-1])
        if not r:
            break
        s.append([-a for a in r])
    return s

def V(s, x):
    vals = [ev(q, x) for q in s]
    vals = [v for v in vals if v != 0]
    return sum((a > 0) != (b > 0) for a, b in zip(vals, vals[1:]))

def Vinf(s, sign):
    vals = [q[0] * (sign ** (len(q) - 1)) for q in s]
    return sum((a > 0) != (b > 0) for a, b in zip(vals, vals[1:]))

def ok(c, N):
    s = sturm(c)
    if len(s[-1]) != 1:          # not squarefree
        return False
    if ev(c, 0) == 0:
        return False
    total = Vinf(s, -1) - Vinf(s, 1)
    pos = V(s, 0) - Vinf(s, 1)
    if total != N or pos != N:
        return False
    b4 = V(s, 0) - V(s, 4)
    if ev(c, 4) == 0:
        b4 -= 1
    return b4 >= N - 1

N = int(sys.argv[1])
for fn in sys.argv[2:]:
    S = int(os.path.basename(fn).split('_S')[1].split('.')[0])
    d = os.path.dirname(fn)
    rows = [list(map(int, l.split())) for l in open(fn)]
    keep = [c for c in rows if ok(c, N)]
    keepB = [c for c in keep if ev(c, 4) < 0]
    with open(os.path.join(d, 'exact_deg%d_S%d.txt' % (N, S)), 'w') as f:
        f.writelines(' '.join(map(str, c)) + '\n' for c in keep)
    with open(os.path.join(d, 'exactB_deg%d_S%d.txt' % (N, S)), 'w') as f:
        f.writelines(' '.join(map(str, c)) + '\n' for c in keepB)
    print('deg%d S=%d raw=%d exact=%d exact_f4neg=%d' % (N, S, len(rows), len(keep), len(keepB)), flush=True)
