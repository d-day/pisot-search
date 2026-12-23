"""cyc.py - exact integer coefficients of q_N, the minimal polynomial of 2 + 2cos(2 pi/N) (N >= 5, N != 6).
python cyc.py N [N ...]   prints the tuples (descending coefficients) in the format of certify2.GROUPS.
Used only to PRODUCE table entries; the checker verifies monic / irreducible / roots in (0, 4) itself."""
import sys
from math import gcd


def pmul(a, b):
    r = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            r[i + j] += x * y
    return r


def pdiv(a, b):                       # exact division, descending coefficients, b monic
    a = list(a); q = []
    for i in range(len(a) - len(b) + 1):
        c = a[i]; q.append(c)
        for j, y in enumerate(b):
            a[i + j] -= c * y
    assert not any(a), 'not exact'
    return q


_PHI = {}


def phi_poly(n):                      # cyclotomic polynomial, descending
    if n not in _PHI:
        p = [1] + [0] * (n - 1) + [-1]
        for d in range(1, n):
            if n % d == 0:
                p = pdiv(p, phi_poly(d))
        _PHI[n] = p
    return _PHI[n]


def cyc(N):
    P = phi_poly(N); g = (len(P) - 1) // 2
    assert len(P) - 1 == 2 * g and P == P[::-1]
    # z^-g Phi_N(z) = a_g + sum_{j=1..g} a_{g-j} (z^j + z^-j);  z^j + z^-j = C_j(x), x = z + 1/z
    C = [[2], [1, 0]]
    for j in range(2, g + 1):
        nxt = pmul([1, 0], C[-1]); prev = [0, 0] + C[-2]
        C.append([u - v for u, v in zip(nxt, prev)])
    out = [0] * (g + 1)
    def add(poly, c):
        for i, v in enumerate(poly[::-1]):
            out[g - i] += c * v
    add([1], P[g])
    for j in range(1, g + 1):
        add(C[j], P[g - j])
    # shift x = y - 2
    res = [0]
    for c in out:
        res = pmul(res, [1, -2]); res[-1] += c
    while res[0] == 0: res.pop(0)
    assert res[0] == 1 and len(res) == g + 1
    return tuple(res)


if __name__ == '__main__':
    known = {'c5': (1, -3, 1), 'c8': (1, -4, 2), 'c10': (1, -5, 5), 'c12': (1, -4, 1), 'c7': (1, -5, 6, -1), 'c9': (1, -6, 9, -1),
             'c15': (1, -9, 26, -24, 1), 'c16': (1, -8, 20, -16, 2), 'c20': (1, -8, 19, -12, 1), 'c24': (1, -8, 20, -16, 1),
             'c30': (1, -7, 14, -8, 1), 'c11': (1, -9, 28, -35, 15, -1), 'c13': (1, -11, 45, -84, 70, -21, 1)}
    for k, v in known.items():
        assert cyc(int(k[1:])) == v, k
    print('the 13 table entries are reproduced')
    for a in sys.argv[1:]:
        print("'c%s': %s," % (a, cyc(int(a))))
