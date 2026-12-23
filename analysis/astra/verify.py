"""Exact necessary conditions for a unit residue simplex. Python 3.10+, standard library."""
from fractions import Fraction as F
from math import comb,gcd
from pathlib import Path
import json,time

def det(M):
    A=[row[:] for row in M]
    den=sgn=1
    for j in range(len(A)-1):
        if not A[j][j]:
            i=next((i for i in range(j+1,len(A)) if A[i][j]),None)
            if i is None:return 0
            A[i],A[j]=A[j],A[i]
            sgn=-sgn
        p=A[j][j]
        for i in range(j+1,len(A)):
            v=A[i][j]
            for k in range(j+1,len(A)):
                A[i][k]=(p*A[i][k]-v*A[j][k])//den
        den=p
    return sgn*A[-1][-1]

def resultant(a,b): # descending, including actual leading coefficients
    m,n=len(a)-1,len(b)-1
    return det([[0]*i+a+[0]*(n-1-i) for i in range(n)]
              +[[0]*i+b+[0]*(m-1-i) for i in range(m)])

def mul(a,b):
    out=[0]*(len(a)+len(b)-1)
    for i,x in enumerate(a):
        for j,y in enumerate(b):out[i+j]+=x*y
    return out

def lift(q):
    t=len(q)-1
    a=[0]*(2*t+1)
    for i,x in enumerate(q):
        for j in range(2*(t-i)+1):a[i+j]+=x*comb(2*(t-i),j)
    return a

def divlin(q,x):
    r=[q[0]]
    for a in q[1:]:r.append(a+x*r[-1])
    return r[:-1],r[-1]

def check(case,delta,q,k=2,verbose=False,control=None,max_prefixes=None,info=None):
    # info: optional dict. Only when the walk runs to full depth (not stopped by
    # max_prefixes, no early return) it gets info['complete']=True and
    # info['candidates']: every polynomial P the conditions could not rule out,
    # leading coefficient first. Those are then the only P left in the simplex.
    # Input Q has distinct roots in (0,4). D and H are in ascending order.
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
    prof={'early':None,'levels':[],'end':None,'end_level':None}
    if info is not None:info['profile']=prof
    if N<=0:
        prof['early']='N<=0';return 1,0,0
    derivative=[i*D[i] for i in range(1,d)]
    prod=F(1,L*L*abs(resultant(h,derivative[::-1])))
    mass=f0-sum((w for y,w in fixed),F(0))
    if mass<=0 or mass**N<prod*N**N:
        prof['early']='mass<=0' if mass<=0 else 'smyth_product';prof['end']='early';return 0,0,0
    if verbose:print('mass',f0,'fixed',fixed,'remaining',mass,'N',N,'LB',N*float(prod)**(1/N))
    # G=P*/D, coeffs -1/L, (F0+1)/2, mu1+1/L, mu2, ...
    paths=[[-F(1,L),(f0+1)/2]]
    T0,T1=[2],[1,-2]
    nodes=0
    for n in range(1,d//2 if case=="A" else d-2):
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
        out=[]
        lv={'n':n,'paths':len(paths),'range_dead':0,'in_range':0,'sym':0,'toeplitz':0,'kept':0}
        for seq in paths:
            nodes+=1
            if max_prefixes is not None and nodes>max_prefixes:
                prof['end']='cap';prof['end_level']=n;return 1,nodes,n
            base=sum(x*D[n+2-i] for i,x in enumerate(seq))
            shift=F(1,L) if n==1 else F(0)
            c_lo,c_hi=(base-L*(hi+shift)).__ceil__(),(base-L*(lo+shift)).__floor__()
            if c_hi<c_lo:lv['range_dead']+=1
            for c in range(c_lo,c_hi+1):
                lv['in_range']+=1
                j=n+1
                if control and c!=control[j]:continue
                if j*2>=d:
                    v=sum(seq[i]*D[d-j+1-i] for i in range(d-j+1)) if j*2>d else c
                    if c!=D[j]+(1 if case=='A' else -1)*v:
                        lv['sym']+=1;continue
                p=seq+[(base-c)/L]
                ys=[mass]
                a,b={y:2 for y,w in fixed},{y:y-2 for y,w in fixed}
                for j,x in enumerate(p[2:]):
                    ys.append(x-(F(1,L) if j==0 else F(0))-sum((w*b[y] for y,w in fixed),F(0))/2)
                    a,b=b,{y:(y-2)*b[y]-a[y] for y,w in fixed}
                den=L**(n+2)*2
                for z,w in fixed:den*=w.denominator
                mat=[[int(v*den) for v in [ys[abs(i-j)] for i in range(n+1)]] for j in range(n+1)]
                # Not an assert: under python -O a missed denominator would be truncated silently.
                if any((v*den).denominator!=1 for v in ys):raise ArithmeticError('moment denominator')
                if det([[x*2**48+int(i==j)*den for j,x in enumerate(row)] for i,row in enumerate(mat)])>0:
                    out.append(p);lv['kept']+=1
                else:lv['toeplitz']+=1
        paths=out
        prof['levels'].append(lv)
        if verbose: print("level",n,"remaining",len(paths))
        if not paths:
            prof['end']='paths_empty';prof['end_level']=n;break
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
        if verbose: print(P,"resultant",resultant(P,P[::-1]))
        if resultant(P,P[::-1]):
            unresolved+=1
            cands.append(P)
    if prof['end'] is None:prof['end']='all_levels';prof['end_level']=n
    prof['candidates_left']=len(cands);prof['resultant_removed']=len(paths)-len(cands)
    if info is not None:info.update(complete=True,candidates=cands)
    return unresolved,nodes,n

def controls():
    P=[1,1,-1,-4,-6,-7,-7,-7,-6,-4,-2,-1,0,1,2,2,1]
    A=[1]
    for k,p in enumerate([2,3,5,7,11,13,17,19]):
        if k in (4,6):
            b=p+2
            P=[x-y for x,y in zip(mul(P,mul([1]*p,[1]*b)),[0]+mul(A,[1]*(p+b))+[0])]
        A=mul(A,[1]*p)
        if k in (3,5,7):
            a,r=divlin(A,-1)
            assert not r
            Q=[]
            while a:
                Q.append(a[0])
                a=[x-a[0]*comb(len(a)-1,i) for i,x in enumerate(a)][1:-1]
            assert mul(lift(Q),[1,1])==A
            assert check('A',1,Q,(k-1)//2,control=P)[0]==1
            print('control preserved',len(P)-1)
    B=[1]
    for p in [2,3,7,11,13,17,19]:B=mul(B,[1]*p)
    for pad,mid in [(3,[1,1]),(2,[1,0,0,1])]:
        V=[0]*pad+mul(B,mid)+[0]*pad
        assert len(V)==73 and V==V[::-1]
        U=[x+y for x,y in zip(P,V)]
        assert check('A',1,Q,3,control=U)[0]==1
        assert sum(U)<0 and U[:2]==[1,3] and U[-1]==1
        assert outside(mul(U,[2,1]))==1
        print("additional degree 72",U,"P(1)",sum(U))

def outside(p):
    if len(p)==1:return 0
    # Not an assert: under python -O a tie would recurse on a wrong polynomial.
    if abs(p[0])==abs(p[-1]):raise ArithmeticError('Schur-Cohn tie')
    if abs(p[0])<abs(p[-1]):return len(p)-1-outside(p[::-1])
    q=[p[0]*x-p[-1]*y for x,y in zip(p,p[::-1])][:-1]
    g=gcd(*q)
    return outside([x//g for x in q])

if __name__=='__main__':
    import collections,sys
    # Snapshot a2f7fb6, reduced to the only fields used. Optional original JSON argument.
    rows=json.loads(Path(__file__).with_name('q.json').read_text())
    if len(sys.argv)>1:
        source=json.loads(Path(sys.argv[1]).read_text())
        assert rows==[[r['case'],r['delta'],r['Q']] for r in source['amgm_survivors_stage1_certificates']]
    assert len(rows)==250
    start=time.perf_counter()
    results=[check(*r,verbose=i==249) for i,r in enumerate(rows)]
    print('unresolved, prefixes, last level for A11',results[-1])
    print('unresolved total',sum(c for c,_,n in results),'prefixes',sum(b for c,b,n in results),'seconds',time.perf_counter()-start)
    assert not any(c for c,b,n in results)
    controls()
    primes=[p for p in range(2,282) if all(p%i for i in range(2,p))]
    for r in [58,59,60]:
        H=sum(F(1,p) for p in primes[:r])
        print(r,3+sum(p-1 for p in primes[:r]),float(H))
        assert (H>2)==(r>=59)
