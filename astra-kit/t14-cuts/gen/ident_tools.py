import random
import numpy as np
from fractions import Fraction
def is_pisot(c):
    r = np.roots(c); a = np.abs(r)
    if np.sum(a > 1 + 1e-9) != 1 or np.sum(np.abs(a - 1) <= 1e-7) != 0: return False
    b = r[np.argmax(a)]
    return abs(b.imag) < 1e-9 and b.real > 1
def divexact(a, b):
    a = a[:]; q = []
    for i in range(len(a)-len(b)+1):
        c = Fraction(a[i], b[0]); assert c.denominator == 1; c = int(c); q.append(c)
        for j, bc in enumerate(b): a[i+j] -= c*bc
    assert all(x == 0 for x in a)
    return q
def decompose(c):
    d = len(c)-1; s = 1 if c[-1] > 0 else -1
    Pst = c[::-1]
    D = [Pst[i]-s*c[i] for i in range(d+1)]
    H = D[1:-1]
    e = 1 if s == 1 else 0
    dl = 1 if ((-1)**d == s) else 0
    H0 = H[:]
    if e: H0 = divexact(H0, [1, -1])
    if dl: H0 = divexact(H0, [1, 1])
    if H0[0] < 0: H0 = [-x for x in H0]
    return H0, H0[0], e, dl
def pisot_units(seed=5, per_degree=40, degs=range(6, 15)):
    random.seed(seed); seen = set()
    for d in degs:
        got = 0; tries = 0
        while got < per_degree and tries < 400000:
            tries += 1
            c = [1]+[random.randint(-3, 3) for _ in range(d-1)]+[random.choice((1, -1))]
            tc = tuple(c)
            if tc in seen: continue
            seen.add(tc)
            if is_pisot(c):
                got += 1
                yield c, decompose(c)
