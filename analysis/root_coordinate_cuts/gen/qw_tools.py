"""Exact tools for the interlacing pair (Q~, W~) behind a Pisot unit P.

P monic, integer, P(0) = s = +-1.  P*(z) = z^d P(1/z),  D = P* - sP = zH,  S = P* + sP.
H = sigma (z-1)^e (z+1)^delta H0,  H0 = z^t Q(y),  y = 2 + z + 1/z,  lc(H0) = L > 0.
S = (z-1)^(1-e) (z+1)^(eps) z^a W(y)  with eps = 1 if (d - (1-e)) is odd else 0.
Everything here is exact integer arithmetic (lists of ints, leading coefficient first).
"""
from fractions import Fraction as Fr
from math import comb


def padd(a, b):
    n = max(len(a), len(b)); a = [0]*(n-len(a))+list(a); b = [0]*(n-len(b))+list(b)
    return [x+y for x, y in zip(a, b)]


def pscale(a, c):
    return [c*x for x in a]


def pmul(a, b):
    out = [0]*(len(a)+len(b)-1)
    for i, x in enumerate(a):
        if x:
            for j, y in enumerate(b):
                out[i+j] += x*y
    return out


def strip(a):
    a = list(a)
    while len(a) > 1 and a[0] == 0:
        a.pop(0)
    return a


def divexact(a, b):
    a = list(a); q = []
    for i in range(len(a)-len(b)+1):
        c = Fr(a[i], b[0]); assert c.denominator == 1, 'not divisible'
        c = int(c); q.append(c)
        for j, bc in enumerate(b):
            a[i+j] -= c*bc
    assert all(x == 0 for x in a), 'not divisible'
    return q


def peval(a, x):
    v = 0
    for c in a:
        v = v*x + c
    return v


def pal_to_y(Hp):
    """palindromic Hp (leading first, even degree 2a) = z^a G(2+z+1/z)  ->  G (leading first)."""
    assert len(Hp) % 2 == 1 and list(Hp) == list(Hp)[::-1], 'not palindromic of even degree'
    a = (len(Hp)-1)//2
    cur = {i: c for i, c in enumerate(list(Hp)[::-1])}
    G = [0]*(a+1)
    for k in range(a, -1, -1):
        c = cur.get(a+k, 0)
        G[a-k] = c
        for i in range(2*k+1):
            cur[a-k+i] = cur.get(a-k+i, 0) - c*comb(2*k, i)
    assert all(v == 0 for v in cur.values())
    return G


def y_to_pal(G):
    """inverse of pal_to_y: z^a G(2+z+1/z), leading first."""
    a = len(G)-1
    out = [0]*(2*a+1)
    for idx, c in enumerate(G):
        k = a-idx                               # c * y^k -> c z^(a-k) (z+1)^(2k)
        for i in range(2*k+1):
            out[a-k+i] += c*comb(2*k, i)
    return out[::-1]


def det_bareiss(M):
    n = len(M); M = [row[:] for row in M]; sign = 1; prev = 1
    for k in range(n-1):
        if M[k][k] == 0:
            for i in range(k+1, n):
                if M[i][k] != 0:
                    M[k], M[i] = M[i], M[k]; sign = -sign; break
            else:
                return 0
        for i in range(k+1, n):
            for j in range(k+1, n):
                M[i][j] = (M[i][j]*M[k][k] - M[i][k]*M[k][j])//prev
        prev = M[k][k]
    return sign*M[n-1][n-1]


def resultant(a, b):
    a = strip(a); b = strip(b)
    m, n = len(a)-1, len(b)-1
    if m == 0:
        return a[0]**n
    if n == 0:
        return b[0]**m
    M = []
    for i in range(n):
        M.append([0]*i + a + [0]*(n-1-i))
    for i in range(m):
        M.append([0]*i + b + [0]*(m-1-i))
    return det_bareiss(M)


def decompose(P):
    """P -> dict with everything exact.  Raises AssertionError if the structure is not as expected."""
    P = list(P); d = len(P)-1
    assert P[0] == 1 and abs(P[-1]) == 1
    s = P[-1]
    Pst = P[::-1]
    D = [Pst[i]-s*P[i] for i in range(d+1)]
    Sp = [Pst[i]+s*P[i] for i in range(d+1)]
    assert D[0] == 0 and D[-1] == 0
    H = D[1:-1]                                  # degree d-2
    e = 1 if s == 1 else 0
    H0 = H[:]
    if e:
        H0 = divexact(H0, [1, -1])
    dl = 0
    if (len(H0)-1) % 2 == 1:
        H0 = divexact(H0, [1, 1]); dl = 1
    sigma = 1
    if H0[0] < 0:
        H0 = [-x for x in H0]; sigma = -1
    L = H0[0]
    t = (len(H0)-1)//2
    Q = pal_to_y(H0)
    # S = P* + sP
    W0 = Sp[:]
    if not e:
        W0 = divexact(W0, [1, -1])
    eps = 0
    if (len(W0)-1) % 2 == 1:
        W0 = divexact(W0, [1, 1]); eps = 1
    W = pal_to_y(W0)
    Wt = [s*x for x in W]                        # W~ = s W, leading coefficient 2
    Qt = Q[:]
    if dl:
        Qt = pmul(Qt, [1, 0])
    if e:
        Qt = pmul(Qt, [1, -4])
    return dict(P=P, d=d, s=s, e=e, dl=dl, eps=eps, sigma=sigma, L=L, t=t, Q=Q, W=W, Wt=Wt, Qt=Qt, H0=H0, k=P[1],
                case='AB'[1-e]+str(dl))
