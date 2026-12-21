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
def weight(M,k):
    j=min(k,M-k)
    diff=sum(Q(j*j,i*(M*M*i*i-j*j))-Q(1,i*(M*M*i*i-1)) for i in range(1,11))
    return max(0,Q(1,k)-Q(2,M))+Q(2*(M-k),M*M)*diff

# n=2t+A, d is delta. Untrusted floating discovery values z are ignored.
def check(row):
    n,d,L,f,M,h=[row[k] for k in ('n','d','L','f','M','h')]
    assert all(type(x)==int for x in [n,d,L,f,M,h,*row['v']])
    assert 26<=n<=35 and d in (0,1) and n+d<=35 and 4<=L<=7 and f in (0,1)
    assert M>=4 and h>0 and type(row['large'])==bool
    h=Q(h,10**6)
    l,u,*p=[Q(x,10**6) for x in row['v']]
    assert l>0 and u>0 and len(p)==M-1
    z=Q(1,2)
    s=Q(str(row['tilt']))
    assert z<=s<1
    if row['large']: assert s==z
    A=s/z
    V=1+Q(3,L)
    shift=(1-1/A)*(1-z*s)/(1-z*z)*V
    ge=((1+s)/(1+z))**2
    gc=(1+s+s*s)/(1+z+z*z)
    N=n-2*f
    a,b=d+l,2*f+u
    T=N+(a+b)/2
    S=a*a/4+b*b/8
    B=T*T/M-N-S
    R=N+d*l+f*u
    H=2*N+2+d+2*f+l+u-R
    w=weight(M,1)
    r=[sum(p[i]*p[i+k] for i in range(M-1-k)) for k in range(M-1)]
    for k in range(1,M-1):
        r[k]+=((-s)**k-(-z)**k)/k
    C=2-d-f+a/2+b/4
    v=B+max(0,B)*Q(2,M*M-1)+up(N+S,M)+up(-b*b/16,3)
    v+=N*r[0]+w*h*h-2*w*h*(C+L*(1+shift)/2-r[1]/w)+r[1]**2/w-(a+b/2)*r[1]
    for k in range(2,M-1):
        wk=weight(M,k)
        assert wk>0
        v+=r[k]**2/wk-r[k]*(a+b*Q([2,1,-1,-2,-1,1][k%6],2))
    x=R/(2*w*h)
    if row['large']:
        x=max(x,Q(3*L,10)*V**2)
    v+=up(H,L)+up(R,2*x*A/R)-2*w*h*x
    v+=up(l,l/ge) if d else up(-l,2)
    v+=up(u,u/(2*gc))+up(u/2,3) if f else up(-u*(n%2)/2,3)
    if s!=z:
        v+=Q(2*N,M-1)*(s**(M-1)/(1-s)+z**(M-1)/(1-z))
    bound=-((-v*1000000)//1)
    assert bound<0,(n,d,L,f,row['large'],bound)
    return bound

groups=defaultdict(dict)
for r in json.load(open('positive.json')):
    g=groups[r['n'],r['d'],r['L']]
    k=(r['f'],r['large'])
    assert k not in g
    g[k]=check(r)
assert groups
with open('positive.csv','w',newline='') as out:
    w=csv.writer(out)
    w.writerow(['t','L','case','degree','max_upper_millionths'])
    for (n,d,L),g in sorted(groups.items()):
        assert set(g)=={(f,b) for f in (0,1) for b in (False,True)}
        w.writerow([n//2,L,('A' if n%2 else 'B')+str(d),n+d+2,max(g.values())])
print('Cases:',len(groups),'checks:',4*len(groups),'largest upper millionths:',max(max(g.values()) for g in groups.values()))
for t in range(13,18):
    print(t,[L for L in range(4,8) if all((n,d,L) in groups for n in [2*t,2*t+1] for d in [0,1] if n+d<=35)])
