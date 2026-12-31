"""Exact small-degree counterexample search for DERIVATION2 Theorems 1 and 2.

Lists are coefficients in ascending order. No certificate code is used.
Run as a script to print counts, or by unittest discovery for regression.
"""
from collections import Counter
from fractions import Fraction as F
from functools import lru_cache
from itertools import product
from math import comb, gcd
import unittest


def value(p, x):
    v = 0
    for a in reversed(p):
        v = x*v+a
    return v


def mul(p, q):
    r = [0]*(len(p)+len(q)-1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            r[i+j] += a*b
    return r


@lru_cache(None)
def basis(n, b):
    # Substitution (bz+1)/(z+b) preserves the disk. Clear the denominator.
    def power(c, d, k):
        return [comb(k, i)*c**(k-i)*d**i for i in range(k+1)]
    return [mul(power(1, b, i), power(b, 1, n-i)) for i in range(n+1)]


def inside(p):
    """Count open disk roots by Rouche reduction. None rules out a Pisot unit."""
    n = len(p)-1
    if n == 0:
        return 0
    if abs(p[0]) == abs(p[-1]):
        # A tie for every b forces p = +/- reverse(p), by polynomial identity.
        # Reversal commutes with the substitution, and each untied step
        # preserves coprimality with the reversal.
        for b in range(2, 2*n+3):
            q = [sum(a*c for a,c in zip(p,col)) for col in zip(*basis(n,b))]
            if abs(q[0]) != abs(q[-1]):
                p = q
                break
        else:
            return None
    a,b = p[-1],p[0]
    r = [a*p[i]-b*p[n-i] for i in range(1,n+1)]
    g = gcd(*r)
    k = inside([c//g for c in r])
    if k is None:
        return None
    return k+1 if abs(a)>abs(b) else n-k-1


def divide(p, b):
    r = list(p)
    q = [0]*(len(p)-len(b)+1)
    for i in reversed(range(len(q))):
        a = q[i] = F(r.pop(), b[-1])
        for j,c in enumerate(b[:-1]):
            r[i+j] -= a*c
    return q,r


def strip(p, root):
    q,r = divide(p, [-root,1])
    assert r == [0]
    return q


def unlift(p):
    """Solve p(z) = z^n f(2+z+1/z), including the constant case."""
    n = len(p)//2
    assert len(p) == 2*n+1
    r = p.copy()
    q = [0]*(n+1)
    for j in reversed(range(n+1)):
        a = q[j] = r[n+j]
        assert a == int(a)
        for i in range(2*j+1):
            r[n-j+i] -= a*comb(2*j,i)
    assert not any(r)
    return q


def positive_at(p, root):
    """Test the sign at (a + b sqrt(d))/c by reducing to a linear form."""
    a,b,d,c = root
    assert c > 0
    u,v = 0,0
    for k in reversed(p):
        u,v = F(u*a+v*b*d,c)+k, F(v*a+u*b,c)
    if v == 0 or d == 0:
        return u > 0
    if v > 0:
        return u >= 0 or v*v*d > u*u
    return u > 0 and u*u > v*v*d


def roots(q):
    if len(q) == 1:
        return []
    if len(q) == 2:
        return [(-q[0],0,0,q[1])]
    c,b,a = q
    d = b*b-4*a*c
    assert d > 0
    return [(-b,s,d,2*a) for s in (-1,1)]


def twice_real_product(a_poly,b_poly):
    """Expand 2 Re(A(z) conjugate(B(z))) as a polynomial in y on the circle."""
    n = len(a_poly)-1
    C = [0]*(n+1)
    for i,a in enumerate(a_poly):
        for j,b in enumerate(b_poly):
            C[abs(i-j)] += a*b
    prev,cur = [2],[-2,1]
    real = [2*C[0]]+[0]*n
    for a in C[1:]:
        for j,b in enumerate(cur):
            real[j] += a*b
        nxt = mul(cur,[-2,1])
        for j,b in enumerate(prev):
            nxt[j] -= b
        prev,cur = cur,nxt
    return real


def check(p):
    n,s = len(p)-1,p[0]
    D = [b-s*a for a,b in zip(p,reversed(p))]
    S = [b+s*a for a,b in zip(p,reversed(p))]
    H = D[1:-1]
    L = -H[0]
    assert D[0] == D[-1] == 0 and H[-1] == s*L and L > 0
    e,delta = int(value(H,1)==0),int(value(H,-1)==0)
    assert e == (s==1)
    h,w = H,S
    for flag,site in [(e,1),(delta,-1)]:
        if flag:
            h = strip(h,site)
        else:
            w = strip(w,site)
    q = unlift([s*a for a in h])
    W = unlift([s*a for a in w])
    t = len(q)-1
    m = t+e+delta
    assert n == 2*t+2+e+delta and len(W)==m+1 and W[-1]==2 and q[-1]==L
    ys = roots(q)
    for y in ys:
        assert positive_at([0,1],y) and positive_at([4,-1],y)
    poles = [(0,0,0,1)]*delta + ys + [(4,0,0,1)]*e

    # Twice Re(-z D'(z) conjugate(P*(z))) on |z|=1, expanded in y.
    # This is 2 |P*|^2 c at roots of H. The imaginary part vanishes
    # since g maps the circle to itself and g=1 at these points.
    rev = p[::-1]
    real = twice_real_product([-i*a for i,a in enumerate(D)],rev)
    norm = twice_real_product(rev,rev)
    qt = q
    if e:
        qt = mul(qt,[-4,1])
    if delta:
        qt = mul(qt,[0,1])
    derivative = [i*a for i,a in enumerate(qt) if i]
    lhs,rhs = mul(W,real),mul(derivative,norm)
    for i,y in enumerate(poles):
        assert positive_at(real,y)
        # Opposite sign to Qtilde' proves negative residues. The m
        # forced sign changes (last against +infinity) exhaust degree m.
        assert positive_at([(-1)**(m-i)*a for a in W],y)
        # Check -Wtilde*c = multiplicity*Qtilde' at each pole.
        mult = 2 if delta <= i < delta+t else 1
        diff = lhs.copy()
        for j,a in enumerate(rhs):
            diff[j] += mult*a
        assert not positive_at(diff,y) and not positive_at([-a for a in diff],y)

    # B/H is the proper fraction with the prescribed principal parts.
    # B(zeta) = -2 zeta H'(zeta)/c_zeta = 2 P*(zeta)/zeta.
    numerator = [2*F(a) for a in reversed(p)]
    for i,a in enumerate(H):
        numerator[i] += F(2*a,L)
    assert numerator[0] == 0
    _,B = divide(numerator[1:],H)
    # The kernel sum is B/H minus half its value at zero.
    rhs = mul(H,[F(-2,L),-F(B[0],2*H[0]),F(2,L)])
    for i,a in enumerate(B):
        rhs[i+1] += a
    assert rhs == S
    return ('A' if e else 'B')+str(delta),t,L


def search():
    counts = Counter()
    for degree in range(3,7):
        for s in (-1,1):
            for middle in product(range(-2,3),repeat=degree-1):
                p = [s,*middle,1]
                if sum(p)<0 and inside(p)==degree-1:
                    try:
                        counts[check(p)] += 1
                    except Exception as exc:
                        raise AssertionError(f'ascending coefficients {p}') from exc
    return counts


class CircleTests(unittest.TestCase):
    def test_small_units(self):
        counts = search()
        totals = Counter()
        for (case,t,L), count in counts.items():
            totals[case] += count
        self.assertEqual(totals, {'A0':15, 'A1':71, 'B0':90, 'B1':59})


if __name__ == '__main__':
    counts = search()
    for case in sorted({c for c,t,L in counts}):
        print(case, sum(v for (c,t,L),v in counts.items() if c==case),
              sorted({t for c,t,L in counts if c==case}),
              sorted({L for c,t,L in counts if c==case}))
    print('Total',sum(counts.values()))
