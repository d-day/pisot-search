"""A faster exact version of verify.check, for test runs only. Python 3.10+, standard library.

verify.check stays the reference and the default. This module is used only when a checker
run sets PISOT_TEST_WALK=fast (docs/TEST_RUNS.md). check() here takes the same arguments
and must return the same values and fill `info` the same way as verify.check for ordinary
integer inputs (the input contract is in docs/ASTRA_WALK_FAST.md). For malformed input the
exception TEXT can differ (reviewers reproduced a different TypeError message for q=[None]
and an extra __context__ after a fallback); that is outside what was proven. Tests:
analysis/test_astra_walk_fast.py and analysis/test_astra_walk_const.py compare the two.

What is the same, line for line: everything before the walk (f0, fixed, mass, the early
return), the per-level bounds lo and hi with their N-th root bisection, the order in which
prefixes are visited and counted against max_prefixes, and the final step that turns the
paths left into polynomials. Those parts are copied from verify.check, and the final step
gets back the same Fraction values.

What changes is the work done for each prefix, in two ways.

1. Integers instead of Fractions. Write G = 2 * W * L**d, where L = q[0] > 0 and W is the
product of the denominators of the fixed masses (the same W as in verify.check's `den`).
Every number of the walk is kept as its numerator over G: a prefix value x is stored as the
integer x*G. This is exact only when x*G is a whole number; the code checks that wherever a
new value is made and, if it ever is not, gives up and runs verify.check instead (`_Fallback`,
counted in STATS['fallbacks']). The denominators make this never happen: the first two prefix
values are -1/L and (f0+1)/2 with f0 over L**2, each new value (base-c)/L has one more factor
L in its denominator than base, and a prefix value of index i has denominator dividing
2*L**(i+1) with i at most d-2; mass has denominator dividing L**2 * W and the constants of the
moments divide 2*W. With base*G = B, the integer range of c is
  ceil(base - L*(hi+shift)) = ceil((B*hd - L*hn*G) / (G*hd))   where hi+shift = hn/hd, hd > 0,
  floor(base - L*(lo+shift)) = floor((B*ld - L*ln*G) / (G*ld))  where lo+shift = ln/ld, ld > 0,
computed with Python's floor division (ceil(x/y) = -((-x)//y) for y > 0), which is what
Fraction.__ceil__ and __floor__ do. The symmetry test c == D[j] + s*v becomes c*G == D[j]*G + s*V
with V = v*G, an equivalent equation because G is not zero. The new value (base-c)/L has
numerator (B - c*G)/L, a whole number because L divides B (checked) and G.

2. The moment matrix test without recomputing the whole determinant. In verify.check a prefix
p of level n is kept when det(M) > 0, where ys are the moments of p, den = 2 * W * L**(n+2),
and M[i][j] = den*(2**48 * ys[|i-j|] + [i==j]), an (n+1) x (n+1) matrix, after checking that
every ys[i]*den is a whole number (ArithmeticError otherwise; here the same check, the same
error). Write B for the real matrix 2**48 * ys[|i-j|] + [i==j]. Then det(M) = den**(n+1) * det(B)
and den > 0, so det(M) > 0 exactly when det(B) > 0. Here the matrix is M' = G*B instead, whose
entries 2**48 * Y[|i-j|] + G*[i==j] (Y[i] = ys[i]*G) are whole numbers, and
det(M') = G**(n+1) * det(B) with G > 0: the same sign, so the same prefixes are kept.

ys[i] depends only on the prefix value of index i+1 and on i (verify.check line 117), so the
matrix of a child prefix is its parent's matrix with one row and one column added. The
determinant of M' is the last pivot of fraction-free Gaussian elimination (Bareiss, the same
recurrence as verify.det):
  A0[i][j] = M'[i][j],  Ak[i][j] = (Ak-1[k-1][k-1]*Ak-1[i][j] - Ak-1[i][k-1]*Ak-1[k-1][j]) // Ak-2[k-2][k-2]
with A-1[-1][-1] = 1; each Ak[i][j] (i, j >= k) is the minor of rows 0..k-1,i and columns
0..k-1,j, so every division is exact, and Ak[k][k] is the leading principal minor of size k+1.
M' is symmetric, so Ak[i][j] = Ak[j][i]. For the new last row m = n only the values Ak[m][j]
(j >= k) are needed, and they need the pivot rows Ak-1[k-1][j] = Ak-1[j][k-1] for j < m, which
are the values each earlier row j computed when it was itself the new row. So each prefix keeps,
for every row j of its matrix, the list h_j = [A0[j][0], A1[j][1], ..., Aj[j][j]], and the child
computes only its own h_m: m*(m+1)/2 updates instead of about m**3/3. Its last entry is
Am[m][m] = det(M'). This elimination needs no row swap: the pivots Ak[k][k] for k < m are
h_k[k], the determinants of the ancestors' matrices (each was kept, so each is > 0), and
h_0[0] = 2**48 * mass*G + G > 0 because mass > 0. A zero pivot can therefore not occur; if it
did, the call would fall back to verify.check. With no swap, verify.det performs the same
recurrence on the whole matrix, so the value is exactly det(M').

check() falls back to verify.check (exact, just slower) also when verbose is asked or L <= 0.
"""
from fractions import Fraction as F
from math import comb, gcd
import time

import verify as _ref
# Refuse a look-alike: the repository has another verify.py (muse-resume/handoff_verify/herglotz), and
# "import verify" takes whichever comes first on sys.path. Every equality check against the reference
# would be meaningless if this were the wrong one, so the reference must sit next to this file.
import os as _os
_ref_file = getattr(_ref, '__file__', None) or ''
_here_dir = _os.path.dirname(_os.path.abspath(__file__))
if not (_ref_file and _os.path.isfile(_ref_file)
        and _os.path.samefile(_os.path.dirname(_os.path.abspath(_ref_file)), _here_dir)):
    raise ImportError(
        'verify_fast (%s) found a different verify.py on sys.path: %s. The reference must be %s. '
        'Put analysis/astra ahead of every other folder that holds a verify.py.'
        % (_os.path.abspath(__file__), _ref_file or '(no file)', _os.path.join(_here_dir, 'verify.py')))

from verify import det, resultant, mul, lift, divlin  # noqa: F401  (det for tests and readers)

# Counters for a run's log (DIAGNOSTICS): calls of check, how many fell back to
# verify.check, prefixes visited (verify.check's second return value) and seconds.
STATS = {'calls': 0, 'fallbacks': 0, 'prefixes': 0, 'sec': 0.0}
_TWO48 = 2 ** 48


class _Fallback(Exception):
    """A value was not a whole number over G or a pivot was zero: redo the call with verify.check."""


def stats():
    return dict(STATS)


def check(case, delta, q, k=2, verbose=False, control=None, max_prefixes=None, info=None):
    """verify.check, faster. Same arguments, same return value, same exceptions, same `info`."""
    t0 = time.perf_counter()
    STATS['calls'] += 1
    try:
        if verbose or not q[0] > 0:
            raise _Fallback
        res = _walk(case, delta, q, k, control, max_prefixes, info)
    except _Fallback:
        STATS['fallbacks'] += 1
        res = _ref.check(case, delta, q, k, verbose, control, max_prefixes, info)
    finally:
        STATS['sec'] += time.perf_counter() - t0
    STATS['prefixes'] += res[1]
    return res


def _num(x, G):
    """x*G as an int; _Fallback if it is not a whole number."""
    v = F(x) * G
    if v.denominator != 1:
        raise _Fallback
    return v.numerator


def _extend(H, Y, G):
    """h_m for the new last row m = len(Y)-1 of M'[i][j] = 2**48*Y[|i-j|] + G*[i==j], given
    h_0 .. h_m-1 of the rows above (H). The last entry is det(M'). See the module docstring."""
    m = len(Y) - 1
    row = [_TWO48 * Y[m - j] for j in range(m + 1)]
    row[m] += G
    h = [row[0]]
    prev = 1
    for k in range(1, m + 1):
        piv = H[k - 1][k - 1]           # A(k-1)[k-1][k-1]
        if not piv:
            raise _Fallback
        a = row[k - 1]                  # A(k-1)[m][k-1] = A(k-1)[k-1][m]
        for j in range(k, m):           # A(k-1)[k-1][j] = A(k-1)[j][k-1] = H[j][k-1]
            row[j] = (piv * row[j] - a * H[j][k - 1]) // prev
        row[m] = (piv * row[m] - a * a) // prev
        h.append(row[k])                # A(k)[m][k]
        prev = piv
    return h


def _level_bounds(G, L, hs, ls):
    """Constants of one level for _c_range: hs = hi+shift and ls = lo+shift as Fractions."""
    return (hs.denominator, L*hs.numerator*G, G*hs.denominator,
            ls.denominator, L*ls.numerator*G, G*ls.denominator)


def _c_range(B, bounds):
    """range(ceil(B/G - L*hs), floor(B/G - L*ls) + 1) in integers, with bounds = _level_bounds(G, L, hs, ls).
    B/G - L*hn/hd = (B*hd - L*hn*G) / (G*hd) with G*hd > 0; ceil(x/y) = -((-x)//y) for y > 0."""
    hd, hnG, Ghd, ld, lnG, Gld = bounds
    return range(-((hnG - B*hd)//Ghd), (B*ld - lnG)//Gld + 1)


def _walk(case, delta, q, k, control, max_prefixes, info):
    # ---- copied from verify.check (lines 53-77), verbose print left out ----
    L=q[0]
    A=mul(lift(q),[1,1] if delta else [1])
    H=mul(A,[-1,1] if case=='A' else [-1])
    D=[0]+H
    d=len(D)
    f0=F(2*A[1],L*L)-F(2*(k+(case=='A')),L)-1
    R=q[:]
    fixed=[] # mass lower bounds at orbits, paired if necessary
    if delta:fixed.append((0,F(1,abs(q[-1])*(1+(case=='A')))))
    if case=='A':fixed.append((4,F(1,sum(A))))
    for y in (1,2,3):
        u,v=divlin(R,y)
        if v:continue
        R=u
        # zD'(z) modulo z^2-(y-2)z+1
        a=b=0
        for i in reversed(range(len(D))):a,b=i*D[i]-b,a+(y-2)*b
        fixed.append((y,F(2,gcd(a,b))))
    h=lift(R)
    N=len(h)-1
    if N<=0:return 1,0,0
    derivative=[i*D[i] for i in range(1,d)]
    prod=F(1,L*L*abs(resultant(h,derivative[::-1])))
    mass=f0-sum((w for y,w in fixed),F(0))
    if mass<=0 or mass**N<prod*N**N:return 0,0,0
    # ---- integer set-up (module docstring, part 1) ----
    W=1
    for z,w in fixed:W*=w.denominator
    G=2*W*L**d
    GL=G//L                                     # (1/L)*G
    sign=1 if case=="A" else -1
    levels=range(1,d//2 if case=="A" else d-2)
    # ys[j+1] = p[j+2] - (1/L if j==0) - C[j], with C[j] = sum(w*b_j[y])/2 and b_j as in verify.check line 118.
    C=[]
    a,b={y:2 for y,w in fixed},{y:y-2 for y,w in fixed}
    for j in range(len(levels)):
        C.append(_num(sum((w*b[y] for y,w in fixed),F(0))/2,G))
        a,b=b,{y:(y-2)*b[y]-a[y] for y,w in fixed}
    Y0=_num(mass,G)                             # ys[0] = mass
    # A path: (numerators of the prefix values, numerators of its moments ys, h lists of its matrix rows).
    paths=[([_num(-F(1,L),G),_num((f0+1)/2,G)],[Y0],[_extend([],[Y0],G)])]   # h_0 = [2**48*Y0 + G]
    T0,T1=[2],[1,-2]
    nodes=0
    for n in levels:
        # ---- copied from verify.check (lines 84-100) ----
        T=T1
        T0,T1=T1,[a-b for a,b in zip(mul(T1,[1,-2]),[0]*(len(T1)+1-len(T0))+T0)]
        offset=sum((w*sum(v*y**i for i,v in enumerate(T[::-1])) for y,w in fixed),F(0))/2
        lo,hi=offset-mass,offset+mass
        # 2s + b T_n(y) >= 0. Round the Nth root DOWN on a fixed grid.
        for s,b in [(1,1),(1,-1),(2,1),(2,-1),(4,1),(4,-1),(8,1),(8,-1)]:
            g=[b*v for v in T];g[-1]+=2*s
            power=prod*F(resultant(R,g)**2,L**(2*n))
            scale=10**10
            left,right=0,4*s*scale+1
            while left+1<right:
                mid=(left+right)//2
                if mid**N*power.denominator<=power.numerator*scale**N:left=mid
                else:right=mid
            bound=(F(N*left,2*scale)-s*mass)/b+offset
            if b>0:lo=max(lo,bound)
            else:hi=min(hi,bound)
        # ---- the prefixes of this level, in integers (module docstring) ----
        shift=F(1,L) if n==1 else F(0)
        bounds=_level_bounds(G,L,hi+shift,lo+shift)
        den=L**(n+2)*2                          # verify.check's den, same factors
        for z,w in fixed:den*=w.denominator
        sub=C[n-1]+(GL if n==1 else 0)          # ys[n] = p[n+1] - this, times G
        j=n+1
        tail=j*2>=d
        Dj=D[j] if tail else 0
        out=[]
        for S,Y,Hs in paths:
            nodes+=1
            if max_prefixes is not None and nodes>max_prefixes:return 1,nodes,n
            B=sum(x*D[n+2-i] for i,x in enumerate(S))       # base*G
            if B%L:raise _Fallback
            if tail and j*2>d:
                V=sum(S[i]*D[d-j+1-i] for i in range(d-j+1))  # v*G
            for c in _c_range(B,bounds):
                if control and c!=control[j]:continue
                if tail:
                    if j*2>d:
                        if c*G!=Dj*G+sign*V:continue
                    elif c!=Dj+sign*c:continue
                P=(B-c*G)//L                    # ((base-c)/L)*G, exact
                Yc=Y+[P-sub]
                # Not an assert: under python -O a missed denominator would be truncated silently.
                if any((v*den)%G for v in Yc):raise ArithmeticError('moment denominator')
                hm=_extend(Hs,Yc,G)
                if hm[-1]>0:out.append((S+[P],Yc,Hs+[hm]))
        paths=out
        if not paths:break
    paths=[[F(x,G) for x in S] for S,Y,Hs in paths]   # back to verify.check's Fraction values
    # ---- copied from verify.check (lines 128-144), verbose print left out ----
    unresolved=0
    cands=[]
    for seq in paths:
        half=mul(seq,D)[1:d//2+2]
        assert all(v.denominator==1 for v in half)
        P=list(map(int,half))+[0]*(d-len(half)+1)
        sign=1 if case=="A" else -1
        for j in range(len(half),d+1):
            P[j]=sign*(P[d-j]-D[d-j])
        assert all(P[i]-sign*P[d-i]==(D+[0])[i] for i in range(d+1))
        if control:assert P==control
        if resultant(P,P[::-1]):
            unresolved+=1
            cands.append(P)
    if info is not None:info.update(complete=True,candidates=cands)
    return unresolved,nodes,n
