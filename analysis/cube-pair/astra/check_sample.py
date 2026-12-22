from fractions import Fraction as Q
from functools import cache
import csv

@cache
def ln(x):
    assert x>0
    if x<1:
        lo,hi=ln(1/x)
        return -hi,-lo
    if x>2:
        k=0
        while x>2:
            k+=1
            x/=2
        a,b=ln(x)
        c,d=ln(Q(2))
        return a+k*c,b+k*d
    z=(x-1)/(x+1)
    s=sum(2*z**(2*j+1)/(2*j+1) for j in range(15))
    return s,s+2*z**31/(31*(1-z*z))

import json
from collections import defaultdict
if not __debug__:
    raise RuntimeError("Assertions must be enabled")

def up(c,x):
    # Upper bound for c log(x) in exact fractions.
    return c*ln(Q(x))[int(c>=0)] if c else Q(0)

@cache
def kernel_series(M,j):
    # Round each positive summand down and add an integral tail to bound the rest.
    r=4096
    unit=10**22
    lo=Q(sum((unit*j*j)//(i*(M*M*i*i-j*j)) for i in range(1,r+1)),unit)
    return lo,lo+Q(r,unit)+Q(j*j,2*r*r*(M*M-j*j))

@cache
def weight(M,k):
    j=min(k,M-k)
    diff=kernel_series(M,j)[0]-kernel_series(M,1)[1] if j>1 else 0
    assert diff>=0
    return max(0,Q(1,k)-Q(2,M))+Q(2*(M-k),M*M)*diff


PICKS=(((10,28),(20,0),(16,16),(4,32)),((12,20),(16,10),(6,24),(24,4)))
SCALE=10**14

@cache
def ceiling(t,L,A,f,l,u,M=None):
    M=M or 2*t
    N=2*t-2*f
    F=Q(2*(A+L),L*L)-Q(4,L)-1
    assert F>0
    a,b=Q(1+l,2),Q(2*f+u,2)
    T=N+a+b
    S=a*a+b*b/2
    B=T*T/M-N-S
    R=N+l+f*u
    z=B+B*kernel_series(M,1)[int(B>=0)]+up(N+S,M)-b*b*ln(Q(3))[0]/4
    z+=up(2*t+3+N,L)+up(R,F/R)+up(l,L*l)
    if u:
        z+=up(u,Q(L*u,2))+up(Q(u,2),3) if f else up(u,L)
    return -((-z*SCALE)//1)

@cache
def geometry(t,L):
    n=t-4
    return [(weight(2*t,k)*SCALE//1)*L**(2*(n-k)) for k in range(1,n+1)]

def verify(t,A):
    L=A[0]
    n=t-4
    assert 13<=t<=17 and 4<=L<=7 and len(A)==n+1 and all(type(x)==int for x in A)
    c=[0]
    for k in range(1,n+1):
        c.append(-k*A[k]*L**(k-1)-sum(A[j]*c[k-j]*L**(j-1) for j in range(1,k)))
    h=[0]*6
    for k,w in enumerate(geometry(t,L),1):
        m=4*(-1)**k*c[k]
        one=2*L**k
        co=[2,1,-1,-2,-1,1][k%6]*L**k
        for i,v in enumerate((m*m,2*m*one,2*m*co,one*one,2*one*co,co*co)):
            h[i]+=w*v
    alive=3
    for f in (0,1):
        for l,u in PICKS[f]:
            a,b=l+1,u-2*f
            energy=h[0]+a*h[1]+b*h[2]+a*a*h[3]+a*b*h[4]+b*b*h[5]
            if energy>ceiling(t,L,A[1],f,l,u)*16*L**(2*n):
                alive-=1<<f
                break
    return alive

if __name__=="__main__":
    stats=defaultdict(lambda:[0,0,0,0])
    seen=set()
    for t,A,mask in json.load(open('sample.json')):
        key=(t,*A)
        assert key not in seen
        seen.add(key)
        result=verify(t,A)
        assert result==mask,(t,A,mask,result)
        stats[t,A[0]][result]+=1
    assert len(stats)==20 and seen
    with open('exact.csv','w',newline='') as file:
        out=csv.writer(file)
        out.writerow(['t','L','checked','excluded','nonfactor_only','factor_only','both'])
        for (t,L),v in sorted(stats.items()):
            out.writerow([t,L,sum(v),*v])
    print(len(seen),'checked;',sum(v[0] for v in stats.values()),'excluded')
