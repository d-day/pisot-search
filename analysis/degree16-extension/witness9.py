# Build the degree-9 pair (a, b) from W = P_1 with padding n = 19 and check the derived
# conditions: S_a = 17 - k, S_b = 19 - k, a(0) = F(-1) < 0, b(4) = P(1) < 0, a = b mod 2,
# and membership in the enumerated exact lists.  usage: python3 witness9.py listdir
import sys, os
from fractions import Fraction as Fr

W = [1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1]  # x^16 .. x^0
n, m = 19, 9
d = len(W) - 1
k = W[1]                       # P = x^d + k x^(d-1) + ..., trace -k
F = W + [0] * (n - d)          # x^(n-d) P, coefficients x^19 .. x^0
Fs = F[::-1]                   # F*(x) = x^19 F(1/x)
A = [a - b for a, b in zip(F, Fs)]
B = [a + b for a, b in zip(F, Fs)]

def divlin(p, r):              # divide by (x - r), exact
    q, acc = [], 0
    for c in p:
        acc = acc * r + c
        q.append(acc)
    assert q[-1] == 0, 'not divisible'
    return q[:-1]

def mul(p, q):
    out = [0] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            out[i + j] += a * b
    return out

def to_t(rec):                 # rec: reciprocal poly of degree 2m; find g with x^m g(2+x+1/x) = rec
    rec = rec[:]
    g = []
    for j in range(m, -1, -1):  # x^m t^j = (x+1)^(2j) x^(m-j): top term x^(m+j)
        top = len(rec) - 1 - (m + j)
        c = rec[top]
        g.append(c)
        basis = [1]
        for _ in range(2 * j):
            basis = mul(basis, [1, 1])
        basis = basis + [0] * (m - j)          # times x^(m-j)
        basis = [0] * (len(rec) - len(basis)) + basis
        rec = [r - c * b for r, b in zip(rec, basis)]
    assert not any(rec), 'not reciprocal'
    return g                   # t^m .. t^0

a = to_t(divlin(A, 1))
b = to_t(divlin(B, -1))

def ev(p, x):
    v = 0
    for c in p:
        v = v * x + c
    return v

P1 = ev(W, 1)
Fm1 = ev(F, -1)
print('k =', k, 'd =', d)
print('a =', a)
print('b =', b)
print('S_a =', -a[1], 'expected 17-k =', 17 - k)
print('S_b =', -b[1], 'expected 19-k =', 19 - k)
print('a(0) =', a[-1], 'F(-1) =', Fm1)
print('b(4) =', ev(b, 4), 'P(1) =', P1)
print('a = b mod 2:', all((x - y) % 2 == 0 for x, y in zip(a, b)))
dirn = sys.argv[1]
def has(name, row):
    p = os.path.join(dirn, name)
    s = ' '.join(map(str, row))
    return any(l.strip() == s for l in open(p))
print('a in exact_deg9_S%d:' % (-a[1]), has('exact_deg9_S%d.txt' % (-a[1]), a))
print('b in exactB_deg9_S%d:' % (-b[1]), has('exactB_deg9_S%d.txt' % (-b[1]), b))
