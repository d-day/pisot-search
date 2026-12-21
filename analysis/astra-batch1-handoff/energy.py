from proof import *
from functools import lru_cache
from math import isqrt
def modes(m):return ('A1','B0') if m=='A1B0' else (m,)
@cache
def bank(t,m,L,A1,f):
 e=int(m[0]=='A');d=int(m[1]);n=2*t+e
 F=Q(2*(A1+(d-e-2)*L),L*L)-1
 B=[]
 if F<=0:return ()
 powers=[L**k for k in range(2*t+1)]
 for M in (2*t+2,4*t):
  weights=[0]+[W(M,k) for k in range(1,2*t)]
  for l,u in [(0,0),(4,0),(0,4),(4,4),(8,4),(4,8),(8,8),(12,8),(12,4),(12,12),(16,8),(16,12),(20,12),(24,16),(28,20),(32,24)]:
   N,b,J,U,C=params(n,d,(d,f),(l,u),M)
   z=math.ceil(SCALE*(C+up(U+J,L)+up(J,F/J)))
   shifts=[0]+[powers[k]*(4*e*(-1)**k+2*(d+l)+(u-2*f)*ram(k)[1]) for k in range(1,2*t)]
   B.append((z,weights,shifts,l,u,J,F))
 return B
def moment(A,c,k,L):
 return -k*A[k]*L**(k-1)-sum(A[i]*L**(i-1)*c[k-i] for i in range(1,k))
@lru_cache(50000)
def start(t,m,A,f):
 k=len(A)-1;L=A[0]
 if k==1:
  c=(0,-A[1])
  bankrows=bank(t,m,L,A[1],f)
  old=enumerate(x[0] for x in bankrows)
 else:
  c,old=start(t,m,A[:-1],f)
  if not old:return (),()
  c=c+(moment(A,c,k,L),)
  bankrows=bank(t,m,L,A[1],f)
 h=4*(-1)**k*c[k];D=16*L**(2*k)
 new=[]
 for i,v in old:
  _,w,s,*_=bankrows[i]
  v-=w[k]*(h+s[k])**2//D
  if v<0:return (),()
  new.append((i,v))
 return c,tuple(new)
@cache
def fix(t,m,L,A1,f,i,x,y):
 _,_,_,l,u,J,F=bank(t,m,L,A1,f)[i]
 e=int(m[0]=='A');d=int(m[1])
 if not d:C=up(-l,Q(2**e*x,2))
 else:
  F0=F-Q(2 if not e and x%2==0 else 1,2**e*x)
  if F0<=0:return None
  C=up(J-l,F0/(J-l))+up(-J,F/J)+up(-l,l*2**e*x)
 if not f:C+=up(-u,abs(y))
 return math.ceil(SCALE*C)
def reject(t,m,A,f,cap=0):
 L=A[0];j=len(A)-1;d=int(m[1]);e=int(m[0]=='A')
 c,old=start(t,m,A,f)
 if not old:return True
 if cap==0:return False
 B=bank(t,m,L,A[1],f)
 powers=[L**k for k in range(2*t)]
 den=[16*v*v for v in powers]
 # Keep four tightest quadratic inequalities for the walk.
 rows=[(i,v,B[i][1],B[i][2]) for i,v in sorted(old,key=lambda p:p[1])[:4]]
 A=list(A);c=list(c)
 def walk(k,rows):
  nonlocal cap
  if cap<=0:return False
  cap-=1
  h=-sum(A[i]*powers[i-1]*c[k-i] for i in range(1,k))
  b=k*powers[k-1];s=4*(-1)**k
  lo=-L*math.comb(2*t,k);hi=-lo
  for i,v,w,r in rows:
   radius=isqrt(((v+1)*den[k]-1)//w[k])
   center=4*h+(-1)**k*r[k]
   lo=max(lo,-((radius-center)//(4*b)));hi=min(hi,(radius+center)//(4*b))
   if lo>hi:return True
  if k==t:
   x0=2*sum(a*(-1)**i for i,a in enumerate(A))
   y0=sum(a*(2 if (t-i)%3==0 else -1) for i,a in enumerate(A))
   if f:lo=max(lo,-y0);hi=min(hi,-y0)
  for a in range(lo,hi+1):
   if cap<=0:return False
   z=h-b*a
   if abs(z)>2*t*powers[k]:continue
   if k==t:
    cap-=1
    x=x0+(-1)**t*a;y=y0+a
    if x<=0 or (not f and y==0) or (m=='B0' and x%2):continue
    # Exact moments at a fixed terminal coordinate, no root solver.
    tail=c+[z]
    for K in range(t+1,2*t):
     tail.append(-K*A[2*t-K]*powers[K-1]-sum((A[min(r,2*t-r)] if r!=t else a)*powers[r-1]*tail[K-r] for r in range(1,K)))
    for i,v,w,r in rows:
     extra=fix(t,m,L,A[1],f,i,x,y)
     if extra is None:break
     if sum(w[u]*(4*(-1)**u*tail[u]+r[u])**2//den[u] for u in range(t,2*t))>v+extra:break
    else:return False
   else:
    new=[(i,v-w[k]*(s*z+r[k])**2//den[k],w,r) for i,v,w,r in rows]
    A.append(a);c.append(z)
    if not walk(k+1,new):return False
    A.pop();c.pop()
  return True
 return walk(j+1,rows)
def test(t,m,A,cap):
 return all(reject(t,b,A,f,cap) for b in modes(m) for f in (0,1))


