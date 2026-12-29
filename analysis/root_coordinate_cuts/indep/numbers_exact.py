"""Algebraic endpoints and upper bounds. Coefficients are in ascending order."""
from collections import defaultdict
from decimal import Context, Decimal
from fractions import Fraction as F
from functools import lru_cache
from math import comb


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def divide(a, b):
    a = list(a)
    q = [0] * (len(a) - len(b) + 1)
    for i in reversed(range(len(q))):
        q[i] = F(a.pop(), b[-1])
        for j, c in enumerate(b[:-1]):
            a[i+j] -= q[i]*c
    while a and not a[-1]:
        a.pop()
    return q, a


@lru_cache(None)
def cyclo(n):
    a = [-1] + [0]*(n-1) + [1]
    for d in range(1, n):
        if n % d == 0:
            a, rem = divide(a, cyclo(d))
            require(not rem, "cyclotomic division")
    return tuple(a)


def real_factor(n):
    # Expand Phi_n(z)/z^d in powers of (1+z)^2/z by triangular elimination.
    a = list(cyclo(n))
    d = len(a)//2
    c = []
    for k in range(d, -1, -1):
        v = a[d+k]
        require(v == int(v), "nonintegral coefficient")
        c.append(int(v))
        for j in range(2*k+1):
            a[d-k+j] -= v*comb(2*k, j)
    require(not any(a) and c[0] == 1, "real cyclotomic identity")
    # The primitive roots give phi(n)/2 distinct images, all conjugate.
    return tuple(reversed(c))


def evaluate(poly, x):
    v = 0
    for a in reversed(poly):
        v = v*x+a
    return v


def isolate(poly):
    # d disjoint sign changes certify all d roots, including simplicity.
    roots = []
    def sign(n, den):
        v, power = 1, den
        for a in poly[-2::-1]:
            v = v*n + a*power
            power *= den
        require(v, "unexpected rational root")
        return v > 0
    den = 256
    last = sign(0, den)
    for j in range(4*den):
        right = sign(j+1, den)
        if right != last:
            a, b = j, den
            for _ in range(168):
                a *= 2
                b *= 2
                a += sign(a+1, b) == last
            roots.append((F(a,b), F(a+1,b)))
        last = right
    require(len(roots) == len(poly)-1, "isolation failed")
    return roots


ORDERS = (5,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,24,26,28,30,36,42)
POLY = {f'c{n}': real_factor(n) for n in ORDERS}
ROOTS = {g: tuple(f'{g}.{i}' for i in range(len(p)-1)) for g,p in POLY.items()}
BOUND = {r: ab for g,p in POLY.items() for r,ab in zip(ROOTS[g], isolate(p))}
MIRROR = {}
for g, p in POLY.items():
    d = len(p)-1
    reflected = tuple((-1)**(d+i)*sum(comb(j,i)*p[j]*4**(j-i)
                                      for j in range(i,d+1)) for i in range(d+1))
    for h, q in POLY.items():
        if q == reflected:
            MIRROR[g] = h


@lru_cache(4096)
def ends(label):
    if label in BOUND:
        return BOUND[label]
    if label in ('s0','s1','s2','s3','s4'):
        x = F(label[1])
    else:
        x = F(label[1:])
        require(0 < x < 4 and x.denominator > 1 and label == f'r{x}', "bad cut")
    return x, x


def before(a, b):
    if a == b:
        return False
    lo, hi = ends(a)
    l, h = ends(b)
    require(hi < l or h < lo, "ambiguous endpoint order")
    return hi < l


@lru_cache(None)
def resultant(g, h):
    a, b = POLY[g], POLY[h]
    v = 1
    while len(b)>1:
        _, r = divide(a,b)
        require(r, "shared factor")
        v *= b[-1]**(len(a)-len(r))
        a,b = b,r
    return abs(v * b[0]**(len(a)-1))


def upper(form):
    """Exact trace reduction, then bound the remaining terms by sign."""
    total = 0
    groups = defaultdict(dict)
    for r,c in form.items():
        if r in BOUND:
            g,i = r.split('.')
            groups[g][int(i)] = c
        else:
            total += c*ends(r)[0]
    for g in sorted(groups):
        h = MIRROR.get(g)
        if h in groups and h < g:
            continue
        d = len(ROOTS[g])
        a = [groups[g].get(i,0) for i in range(d)]
        if h == g:
            for i in range(d//2):
                total += 4*a[~i]
                a[i] -= a[~i]
                a[~i] = 0
        elif h in groups:
            for i,c in groups[h].items():
                total += 4*c
                a[~i] -= c
        # Each shift is an identity. A piecewise-linear minimum occurs at a knot.
        total += min(-k*POLY[g][-2] + sum((c-k)*ends(r)[c>k]
                     for r,c in zip(ROOTS[g],a)) for k in set(a))
    return total


def log_upper(x):
    """Decimal.ln rounds correctly to nearest. Step past it on each side."""
    require(x > 0, "zero log argument")
    if x == 1:
        return F(0)
    ctx = Context(prec=72)
    hi = 0 if x.numerator == 1 else ctx.next_plus(ctx.ln(Decimal(x.numerator)))
    lo = 0 if x.denominator == 1 else ctx.next_minus(ctx.ln(Decimal(x.denominator)))
    return F(hi)-F(lo)
