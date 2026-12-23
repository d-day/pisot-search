"""Sharp validation on the extremal examples P_1 (d=16, trace -1) and P_2 (d=38, trace -2)."""
import sys, math
sys.path.insert(0, sys.argv[1])
import numpy as np
import pb
from ident_tools import is_pisot, decompose
def pmul(a, b):
    out = [0]*(len(a)+len(b)-1)
    for i, x in enumerate(a):
        for j, y in enumerate(b): out[i+j] += x*y
    return out
def padd(a, b):
    n = max(len(a), len(b)); a = [0]*(n-len(a))+a; b = [0]*(n-len(b))+b
    return [x+y for x, y in zip(a, b)]
def br(p): return [1]*p                      # [p] = 1+z+...+z^(p-1)
def family(S):
    prod = [1]
    for p in S: prod = pmul(prod, br(p))
    T = pmul([1, -1, 0], prod)               # z(z-1) prod[p]   (descending)
    sm = pmul(pmul(pmul([2, 0, -2], [1, -1]), prod), [1])   # 2(z^2-1)(z-1) prod
    for p in S:
        rest = [1]
        for q in S:
            if q != p: rest = pmul(rest, br(q))
        term = pmul(pmul([1]+[0]*(p-1)+[1], [1, 0]), rest)  # (1+z^p) z prod_{q!=p}[q]
        sm = padd(sm, [-x for x in term])
    sm = padd(sm, pmul(pmul([1, 1], [1, 0]), prod))        # +(1+z) z prod
    num = padd(sm, [-x for x in T])           # (P*+P) - (P*-P) = 2P
    assert all(x % 2 == 0 for x in num)
    P = [x//2 for x in num]
    while P[0] == 0: P = P[1:]
    if P[0] < 0: P = [-x for x in P]
    return P
for name, S in (('P1', [2, 3, 5, 7]), ('P2', [2, 3, 5, 7, 11, 13])):
    P = family(S)
    assert is_pisot(P), name
    H0, L, e, dl = decompose(P)
    t = (len(H0)-1)//2
    case = 'AB'[1-e]+str(dl)
    mask = 0
    for j in (1, 2, 3):
        if abs(np.polyval(H0, -pb.site_points(j)[0])) < 1e-7: mask |= 1 << (j-1)
    print(name, 'degree', len(P)-1, 'trace', -P[1], 'case', case, 'L', L, 't', t, 'mask', mask, 'beta', max(np.abs(np.roots(P))))
    cell = pb.Cell(case, L, mask, t=t, k=P[1])
    A = H0[1:t+1]
    print('  F =', cell.F(A[0]))
    for n in (1, 2, 4, t):
        mom = cell.moments(A[:n])
        row = []
        for variant in ('old', 'circ', 'disc'):
            best = 1e9
            for M in (24, 36, 48, 72):
                for deg in (8, 20):
                    val, x = pb.optimise(cell, variant, M, mom, A[0], deg=deg, maxiter=300)
                    best = min(best, val)
            row.append('%s %.4f' % (variant, best))
        print('  prefix length', n, ' min bound:', ' | '.join(row), flush=True)
