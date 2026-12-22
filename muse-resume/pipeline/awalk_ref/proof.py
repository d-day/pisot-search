from fractions import Fraction as Q
from functools import cache
import json,math,sys,itertools,collections
if not __debug__:raise RuntimeError("assertions required")
R=(1,2,2,4,6)
DISC=(1,3,4,125,16807)
VAL=(2,3,2,5,7)
SCALE=10**15
@cache
def logbounds(x):
 x=Q(x)
 assert x>0
 if x<1:
  a,b=logbounds(1/x)
  return -b,-a
 if x>2:
  k=0
  while x>2:x/=2;k+=1
  a,b=logbounds(x);c,d=logbounds(2)
  return a+k*c,b+k*d
 z=(x-1)/(x+1)
 a=sum(2*z**j/j for j in range(1,44,2))
 return a,a+2*z**45/(45*(1-z*z))
def up(c,x):
 return c*logbounds(x)[int(c>=0)] if c else Q(0)
@cache
def W(M,k):
 assert 1<=k<=M-2
 j=min(k,M-k)
 a=sum(Q(j*j,i*(M*M*i*i-j*j))-Q(1,i*(M*M*i*i-1)) for i in range(1,11))
 return math.floor(SCALE*(max(Q(0),Q(1,k)-Q(2,M))+Q(2*(M-k),M*M)*a))
@cache
def ram(k):
 return (1,(2,1,-1,-2,-1,1)[k%6],(2,0,-2,0)[k%4],(-1)**k*(4 if k%5==0 else -1),(-1)**k*(6 if k%7==0 else -1))
def dot(a,b):return sum(u*v for u,v in zip(a,b))
@cache
def params(n,d,f,l,M):
 assert 2<=len(f)<=5 and len(l)==len(f) and f[0]==d and all(v in (0,1) for v in f) and min(l)>=0
 N=n+d-dot(f,R);D=n+d+2
 assert N>0
 b=tuple((Q(on)+Q(z,r))/2 for on,z,r in zip(f,l,R))
 T=N+dot(b,R); S=N+dot([x*x for x in b],R)
 B=T*T/M-S
 C=B+max(B,0)*Q(2,M*M-1)+up(S,M)
 J=N+dot(f,l);U=D+N+sum(l)-J
 g=f[2] if len(f)>2 else 0
 if len(f)>2:C+=up(-2*b[0]*b[2],2)
 for i,(on,z,r,u) in enumerate(zip(f,l,R,b)):
  C+=up(-u*u,DISC[i])
  if on:
   C+=up(z,z/r if isinstance(z,Q) else Q(z,r))+up(Q(z,r),DISC[i])
   C+=up(Q(z,r)*(g if i==0 else d if i==2 else 0),2)
  elif i==0:C+=up(-z*(1-g),2)
  elif i==2 and n%2==0 and not d:C+=up(-z,2)
  else:C+=up(-Q(z,r)*(n%2),VAL[i])
 if n%2==0:
  if d and g:C+=up(-l[0],2)
  for i in (1,3,4):
   if i<len(f) and f[i]:C+=up(-Q(l[i],R[i]),VAL[i])
 if g and D%2:C+=up(-Q(l[2],2),2)
 return N,b,J,U,C
def bound(row):
 k,n,d,L,M,h=(row[j] for j in ('k','n','d','L','M','h'))
 assert k in (2,3) and d in (0,1) and min(n,L)>=2 and M>=4
 f=tuple(row['f'])
 assert all(type(x)==int for x in (k,n,d,L,M,h,*f,*row['v']))
 v=[Q(x,10**6) for x in row['v']]
 l=tuple(v[:len(f)]);p=v[len(f):];h=Q(h,10**6)
 assert h>0 and len(p)==M-1
 N,b,J,U,Z=params(n,d,f,l,M)
 w=Q(W(M,1),SCALE)
 assert U/L<=w*h
 C=k+dot(b,ram(1))-dot(f,ram(1))
 r=[dot(p,p[i:]) for i in range(M-1)]
 Z+=N*r[0]+w*h*h-2*w*h*(C+Q(L,2)-r[1]/w)+up(U,L)+up(-J,w*h)-J
 for i in range(1,M-1):
  Z+=r[i]**2*SCALE/W(M,i)-2*dot(b,ram(i))*r[i]
 if "Y" in row:
  assert type(row["Y"])==int and row["Y"]>=1 and f==(d,0) and "extra" not in row
  Z+=up(-l[1],row["Y"])
 if "extra" in row:
  a=row["extra"]
  assert len(a)==3 and f==(d,0,0,0,0) and all(type(v)==int and 0<=v<=12 for v in a) and not (d and a[0])
  Z+=up(-dot(l[:3],a),2)
 assert Z<0,(k,n,d,L,f,float(Z))
 return math.ceil(Z*10**6)
def cover(tags,d):
 for x in itertools.product((0,1),repeat=4):
  assert any((d,)+x[:len(f)-1]==tuple(f) for f in tags)
def checkwhole(rows):
 cases=collections.defaultdict(list)
 for row in rows:
  key=tuple(row[x] for x in ('k','n','d','L'))
  cases[key].append((row['f'],bound(row)))
 for (k,n,d,L),v in cases.items():
  cover([f for f,b in v],d)
  yield [k,n//2,('A' if n%2 else 'B')+str(d),L,len(v),max(b for f,b in v)]

