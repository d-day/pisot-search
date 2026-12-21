from proof import *
from functools import lru_cache
def interval(lo,hi,a,b,c):
 assert a>0
 d=b*b-a*c
 if d<0:return 1,0
 s=math.isqrt(d)
 return max(lo,-((s+b)//a)),min(hi,(s-b)//a)
@lru_cache(12)
def gram(t,e,A,M):
 j=len(A)-1;L=A[0];K=min(2*j+1,2*t-1)
 assert 2*j+1>=t and j<=t-3 and K<=M-2
 # coordinates: A_{j+1} ... A_{t-3}, z, y, x, constant, five Ramanujan columns
 m=t-j-3;size=m+9
 H=[[0]*size for _ in range(size)]
 c=[0];iv=[1];B=list(A)+[0]*(t-j);B+=B[-2:0:-1]
 # Store twice each affine coefficient in the last three A's
 def linear(i):
  h=t-i
  a=2*(-1)**h;b=2 if h%3==0 else -1;r=(2,0,-2,0)[h%4]
  return [-(a+r-2*b),2*(a-b),-2*b]
 T=[linear(i) for i in range(j+1,t-2)]+[[1,0,0],[-2,2,2],[(-1)**t,-2*(-1)**t,0],[sum(linear(i)[k]*a for i,a in enumerate(A)) for k in range(3)]]
 for v in T:
  v[1]+=3*v[0]
  v[2]+=v[0]+v[1]
 for k in range(1,K+1):
  c.append(-k*B[k]*L**(k-1)-sum(B[i]*c[k-i]*L**(i-1) for i in range(1,k)))
  if k<=j:iv.append(-sum(A[i]*iv[k-i]*L**(i-1) for i in range(1,k+1)))
  def deriv(i):return -k*L**(i-1)*iv[k-i] if i<=k else 0
  def pair(i):return deriv(i)+deriv(2*t-i)
  h=[pair(t-2),pair(t-1),deriv(t)]
  row=[dot(h,v) for v in T]
  for i in range(m):row[i]+=2*pair(i+j+1)
  row[-1]+=2*(c[k]+e*L**k)
  row=[a*(-1)**k for a in row]+[L**k*r for r in ram(k)]
  w=W(M,k)*L**(2*(K-k))
  for i,a in enumerate(row):
   if a:
    for u in range(i,size):H[i][u]+=a*w*row[u]
 den=1
 for i in range(m):
  piv=H[i][i];assert piv>0
  for a in range(i+1,size):
   for b in range(a,size):
    H[a][b],rem=divmod(piv*H[a][b]-H[i][a]*H[i][b],den)
    assert not rem
  den=piv
 return [r[m:] for r in H[m:]],den*24**2*L**(2*K)

@cache
def constants(n,d,f,l,M):
 N,b,J,U,C=params(n,d,f,l,M)
 s=[12]+[int(24*(p-q)) for p,q in zip(b,f)]+[0]*(5-len(f))
 return J,U,math.ceil(SCALE*C),s
@cache
def loghi(x):return math.ceil(SCALE*up(1,x))
@cache
def loglo(x):return -loghi(1/Q(x))
@cache
def fx(F,J):return math.ceil(SCALE*up(J,F/J))
@cache
def xfix(F,J,d,e,x,l):
 if not d:return -l*loglo(Q(2**e*x,2))
 x*=2**e
 # Baseline uses alpha=2^-g. It cancels from X=x/2^g.
 return fx(F-Q(1,x),J-l)-fx(F,J)-l*loglo(l*x) if l else fx(F-Q(1,x),J)-fx(F,J)
def quad(H,D,n,d,f,l,M,L,F):
 J,U,Z,s=constants(n,d,f,l,M)
 Z+=(U+J)*loghi(L)+fx(F,J)
 w=sum(s[i]*s[j]*H[3+i][3+j]*(1 if i==j else 2) for i in range(6) for j in range(i,6))-D*Z
 a,b,c=(144*x for x in H[0][:3])
 g,h=144*H[1][1],144*H[1][2]
 k=144*H[2][2]
 r,u,v=[12*dot(H[i][3:],s) for i in range(3)]
 return (a,b,c,g,h,k,r,u,v,w,D,J,l)
def eliminate(q,f):
 a,b,c,g,h,k,r,u,v,w=q[:10]
 if len(f)>2 and f[2]:return g,h,k,u,v,w
 return a*g-b*b,a*h-b*c,a*k-c*c,a*u-b*r,a*v-c*r,a*w-r*r
def getx(q,f,lo,hi):
 g,h,k,u,v,w=eliminate(q,f)
 if f[1]:return interval(lo,hi,k,v,w)
 return interval(lo,hi,g*k-h*h,g*v-u*h,g*w-u*u)
def rem(q,x,y):
 a,b,c,g,h,k,r,u,v,w=q[:10]
 return w+x*(k*x+2*v)+y*(g*y+2*(h*x+u))
def grid(f):
 for l,u in [(0,0),(8,8),(16,12),(24,16),(36,28),(44,44),(8,0),(16,0),(0,8),(0,16),(8,16),(16,8),(24,8),(8,24),(28,0),(4,4),(12,4),(4,12)]:
  if len(f)==2:yield l,u
  else:
   for z in (4,12,24):
    if len(f)==3:yield l,u,z
    else:
     for b in (4,12,24):
      if len(f)==4:yield l,u,z,b
      else:yield l,u,z,b,12
def screen(k,t,mode,A,f,bank,cap=1000):
 e=int(mode[0]=='A');d=int(mode[1]);n=2*t+e;L=A[0]
 F=Q(2*(A[1]+(d-k-e)*L),L*L)-1
 if F<=0:return True
 lo=max(1,1//(2**e*F)+1 if d else 1);hi=L*4**t
 E=[]
 for M,l in bank:
  H,D=gram(t,e,A,M)
  q=quad(H,D,n,d,f,l,M,L,F)
  lo,hi=getx(q,f,lo,hi)
  if lo>hi:return True
  E.append(q)
 if hi-lo>cap:return False
 visits=0
 for x in range(lo,hi+1):
  if not d and not e and x%2:continue
  if len(f)>2 and f[2] and x%2:continue
  ys,ye=(0,0) if f[1] else (-L*3**t,L*3**t)
  rows=[]
  for q in E:
   D,J,l=q[10:]
   fix=D*xfix(F,J,d,e,x,l[0])
   g,h,a,u,v,w=eliminate(q,f)
   ys,ye=interval(ys,ye,g,h*x+u,w+x*(a*x+2*v)-(1 if len(f)>2 and f[2] else q[0])*fix)
   if ys>ye:break
   rows.append((q,fix))
  if ys>ye:continue
  if ye-ys>cap:return False
  for y in range(ys,ye+1):
   if not f[1] and y==0:continue
   visits+=1
   if visits>cap:return False
   zs,ze=(0,0) if len(f)>2 and f[2] else (-L*2**t,L*2**t)
   for q,fix in rows:
    a,b,c=q[:3];D,J,l=q[10:]
    C=rem(q,x,y)-fix+(D*l[1]*loglo(abs(y)) if y else 0)
    zs,ze=interval(zs,ze,a,q[6]+b*y+c*x,C)
    if zs>ze:break
   if zs>ze:continue
   if ze-zs>cap:return False
   for z in range(zs+(zs-x)%2,ze+1,2):
    if len(f)>2 and not f[2] and not z:continue
    if len(f)==2 or f[2]:return False
    for q,fix in rows:
     a,b,c=q[:3];D,J,l=q[10:]
     adj=Q(abs(z),2 if not e and not d else 1)
     if rem(q,x,y)+z*(a*z+2*(b*y+c*x+q[6]))-fix+D*((l[1]*loglo(abs(y)) if y else 0)+l[2]*loglo(adj))>0:break
    else:return False
 return True

