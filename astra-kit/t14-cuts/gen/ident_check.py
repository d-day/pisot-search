"""Numerical test of the pole representation and of the resultant identity
   |Res(H0,P*)| = |P(1)|^(1-e) |P(-1)|^(1-dl) n^2,  n = prod_{i<j}(1-a_i a_j)
on random small Pisot units."""
import sys, itertools, random
sys.path.insert(0, sys.argv[1])
import numpy as np
from fractions import Fraction

def is_pisot(c):            # c descending, monic
    r = np.roots(c)
    a = np.abs(r)
    out = np.sum(a > 1 + 1e-9)
    on = np.sum(np.abs(a - 1) <= 1e-7)
    if out != 1 or on != 0: return False
    b = r[np.argmax(a)]
    return abs(b.imag) < 1e-9 and b.real > 1
def polymul(a,b): return list(np.convolve(a,b).astype(object)) if False else [sum(a[i]*b[k-i] for i in range(len(a)) if 0<=k-i<len(b)) for k in range(len(a)+len(b)-1)]
def det_bareiss(M):
    M=[row[:] for row in M]; n=len(M); sign=1; prev=1
    for k in range(n-1):
        if M[k][k]==0:
            for i in range(k+1,n):
                if M[i][k]!=0: M[k],M[i]=M[i],M[k]; sign=-sign; break
            else: return 0
        for i in range(k+1,n):
            for j in range(k+1,n):
                M[i][j]=(M[i][j]*M[k][k]-M[i][k]*M[k][j])//prev
        prev=M[k][k]
    return sign*M[n-1][n-1]
def resultant(a,b):         # descending integer coefficient lists
    m=len(a)-1; n=len(b)-1
    if m==0: return a[0]**n
    if n==0: return b[0]**m
    S=[[0]*(m+n) for _ in range(m+n)]
    for i in range(n):
        for j,c in enumerate(a): S[i][i+j]=c
    for i in range(m):
        for j,c in enumerate(b): S[n+i][i+j]=c
    return det_bareiss(S)
def divexact(a,b):          # descending, exact division over Z
    a=a[:]; q=[]
    for i in range(len(a)-len(b)+1):
        c=Fraction(a[i],b[0]); assert c.denominator==1; c=int(c); q.append(c)
        for j,bc in enumerate(b): a[i+j]-=c*bc
    assert all(x==0 for x in a), a
    return q
random.seed(5)
stats={}
tested=0
def test(c):
    global tested
    d=len(c)-1; s=1 if c[-1]>0 else -1
    Pst=c[::-1]                       # P*(z)=z^d P(1/z), descending
    D=[Pst[i]-s*c[i] for i in range(d+1)]
    assert D[0]==0 and D[-1]==0
    H=D[1:-1]                         # D = z*H
    e=1 if s==1 else 0
    dl=1 if ((-1)**d==s) else 0
    H0=H[:]
    if e: H0=divexact(H0,[1,-1])
    if dl: H0=divexact(H0,[1,1])
    if H0[0]<0: H0=[-x for x in H0]
    L=H0[0]
    if len(H0)-1 < 2: return
    assert (len(H0)-1)%2==0 and H0==H0[::-1], (c,H0)   # palindromic, even degree 2t
    k=c[1]                            # trace = -c[1]
    zs=np.roots(H)
    if np.max(np.abs(np.abs(zs)-1))>1e-6: raise SystemExit(('offcircle',c))
    Hp=np.polyder(np.array(H,dtype=float))
    r=np.array([(-np.polyval(Pst,z)/(z*z*np.polyval(Hp,z))) for z in zs])   # -P*(z)/(z D'(z)), D'(z)=z H'(z) at roots
    assert np.max(np.abs(r.imag))<1e-6 and np.min(r.real)>1e-9, (c,r)
    W=r.real.sum()
    lhs=-zs.sum().real; rhs=k+abs(H[0])*(1+W)/2
    assert abs(lhs-rhs)<1e-6,(c,lhs,rhs)
    # resultant identity, exact integers
    P1=sum(c); Pm1=sum(x*(-1)**(d-i) for i,x in enumerate(c))
    Rpp=abs(resultant(c,Pst))
    n2=Fraction(Rpp,abs(P1*Pm1)); 
    rt=np.roots(c); n=1.0
    for i in range(d):
        for j in range(i+1,d): n*=(1-rt[i]*rt[j])
    nn=round(abs(n)); assert abs(abs(n)-nn)<1e-5*max(1,nn) and n2==nn*nn,(c,n,n2)
    RH0=abs(resultant(H0,Pst))
    want=abs(P1)**(1-e)*abs(Pm1)**(1-dl)*nn*nn
    assert RH0==want,(c,RH0,want)
    Q0=abs(sum(x*(-1)**i for i,x in enumerate(H0))); Q4=abs(sum(H0))
    if   (e,dl)==(0,0): assert abs(P1)*2==Q4 and abs(Pm1)*2==Q0,(c,)
    elif (e,dl)==(0,1): assert abs(P1)==Q4,(c,)
    elif (e,dl)==(1,0): assert abs(Pm1)==Q0,(c,)
    key=('AB'[1-e]+str(dl))
    st=stats.setdefault(key,[0,0,0,0])
    st[0]+=1; st[1]=max(st[1],L); st[2]=max(st[2],nn); st[3]=max(st[3],len(H0)-1)
    tested+=1
seen=set()
for d in range(4,12):
    tries=0
    while tries<60000:
        tries+=1
        c=[1]+[random.randint(-3,3) for _ in range(d-1)]+[random.choice((1,-1))]
        if c[1] < 0 and random.random()<0.5: c[1]=-c[1]
        tc=tuple(c)
        if tc in seen: continue
        seen.add(tc)
        if is_pisot(c): test(c)
print('tested',tested,'Pisot units; all identities exact')
for k,v in sorted(stats.items()): print(k,'count',v[0],'max L',v[1],'max n',v[2],'max deg H0',v[3])
