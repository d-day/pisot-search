from proof import *
from functools import lru_cache
import pathlib,zipfile,time
@lru_cache(8)
def matrix(t,A,e,M):
 j=len(A)-1;K=2*j+1;L=A[0];m=t-j-3
 assert m>=0 and t<=K<=M-2
 def values(params):
  z,y,x=params[m:]
  a=list(A)+params[:m]
  X=(-1)**t*x-y;Z=z-y
  for i,v in enumerate(a):
   h=t-i;b=2 if h%3==0 else -1
   X-=v*(2*(-1)**h-b);Z-=v*((2,0,-2,0)[h%4]-b)
  p=X+Z;q=p+2*Z
  a=[2*v for v in a]+[p,q]
  a.append(2*y-sum(v*(2 if (t-i)%3==0 else -1) for i,v in enumerate(a)))
  a+=a[-2:0:-1]
  c=[0]
  for k in range(1,K+1):
   h=sum(a[i]*L**(i-1)*c[k-i] for i in range(1,k))
   assert h%2==0
   c.append(-k*a[k]*L**(k-1)-h//2)
  return [(-1)**k*(c[k]+2*e*L**k) for k in range(K+1)]
 o=values([0]*(m+3))
 cols=[]
 for i in range(m+3):
  v=values([int(h==i) for h in range(m+3)])
  cols.append([a-b for a,b in zip(v,o)])
 cols.append(o)
 cols.extend([[ram(k)[i]*L**k for k in range(K+1)] for i in range(5)])
 w=[0]+[W(M,k)*L**(2*(K-k)) for k in range(1,K+1)]
 H=[[sum(a*b*c for a,b,c in zip(v,u,w)) for u in cols] for v in cols]
 D=24**2*L**(2*K)
 for _ in range(m):
  p=H[0][0];assert p>0
  H=[[p*y-row[0]*x for x,y in zip(H[0][1:],row[1:])] for row in H[1:]]
  D*=p
 return H,D
@cache
def terms(t,m,L,a,f,M,l):
 e=int(m[0]=='A');d=int(m[1]);F=Q(2*(a+(d-2-e)*L),L*L)-1
 N,b,J,U,C=params(2*t+e,d,f,l,M)
 return [12]+[int(24*(x-y)) for x,y in zip(b,f)]+[0]*(5-len(f)),math.ceil(SCALE*C)+(U+J)*math.ceil(SCALE*up(1,L)),J,F
def restrict(lo,hi,a,b,c):
 assert a>0
 disc=b*b-a*c
 if disc<0:return 1,0
 r=math.isqrt(disc)
 return max(lo,-((r+b)//a)),min(hi,(r-b)//a)
@cache
def cost(J,F):return math.ceil(SCALE*up(J,F/J))
@cache
def ln(v):return math.floor(SCALE*logbounds(v)[0])
def test(t,m,A,f):
 L=A[0];d=f[0];e=int(m[0]=='A')
 E=[];lo,hi=1,L*4**t
 bank=[(M,l) for M in [2*t+2,4*t] for l in [(0,0),(4,4),(8,4),(8,8),(12,8),(16,12)]] if len(f)==2 else [(2*t+2,l+p) for l in [(4,4),(8,4),(12,8)] for p in [(4,0,0),(0,4,4),(4,4,4)]]
 g=len(f)>2 and f[2]
 for M,l in bank:
  s,Z,J,F=terms(t,m,L,A[1],f,M,l)
  if F<=0:return True
  H,D=matrix(t,A,e,M)
  h=[dot(r[3:],s) for r in H]
  a,b,c=[144*v for v in H[0][:3]]
  u,v,w=144*H[1][1],144*H[1][2],144*H[2][2]
  r,p,q=[12*x for x in h[:3]]
  z=dot(h[3:],s)-D*(Z+cost(J,F))
  E.append((a,b,c,u,v,w,r,p,q,z,D,J,l))
  if not g:
   u,v,w,p,q,z=a*u-b*b,a*v-b*c,a*w-c*c,a*p-r*b,a*q-r*c,a*z-r*r
  if not f[1]:w,q,z=u*w-v*v,u*q-v*p,u*z-p*p
  lo,hi=restrict(lo,hi,w,q,z)
  if hi<lo:return True
 if hi-lo>128:return False
 for x in range(lo,hi+1):
  if (g or m=='B0') and x%2:continue
  X=x*2**e
  if d and F*X<=1:continue
  Y=0 if f[1] else L*3**t
  left,right=-Y,Y;rows=[]
  for a,b,c,u,v,w,r,p,q,z,D,J,l in E:
   h=l[0]
   bonus=cost(J-h,F-1/Q(X))-cost(J,F)-(h*ln(h*X) if h else 0) if d else -h*ln(Q(X,2))
   B=r+c*x;C=p+v*x;Z=z+2*q*x+w*x*x-D*bonus
   rows.append((a,B,b,u,C,Z,D,l))
   left,right=restrict(left,right,u,C,Z) if g else restrict(left,right,a*u-b*b,a*C-b*B,a*Z-B*B)
   if left>right:break
  if right-left>128:return False
  for y in range(left,right+1):
   if (y==0)!=bool(f[1]):continue
   k=0 if g else L*2**t
   low,high=-k,k
   pol=[]
   for a,B,b,u,C,Z,D,l in rows:
    r=B+b*y;s=Z+y*(2*C+u*y)+(D*l[1]*ln(abs(y)) if y else 0)
    low,high=restrict(low,high,a,r,s)
    if low>high:break
    pol.append((a,r,s,D*(l[2] if len(l)>2 else 0)))
   if high-low>128:return False
   for h in range(low,high+1):
    if (h-x)%2 or (len(f)>2 and (h==0)!=bool(g)):continue
    if all(a*h*h+2*r*h+s+(z*ln(Q(abs(h),2 if m=='B0' else 1)) if z else 0)<=0 for a,r,s,z in pol):return False
 return True
def verify(t,mode,A,level):
 for m in (['A1','B0'] if mode=='A1B0' else [mode]):
  for f in [(int(m[1]),0),(int(m[1]),1)]:
   if test(t,m,A,f):continue
   assert level and all(test(t,m,A,f+h) for h in itertools.product([0,1],repeat=3))
if __name__=='__main__':
 z=zipfile.ZipFile('pack.zip')
 for s in json.loads(z.read('summary.json')):
  name=s['task'];path=pathlib.Path(name+'.proj')
  while not path.exists() or len(path.read_text().splitlines())!=(12 if s['t']==12 else 16):
   if '--wait' not in sys.argv:raise ValueError(name)
   time.sleep(3)
  ids={}
  for row in path.read_text().splitlines():
   u,sample,level,count,sec,ix=json.loads(row)
   for i in ix:ids[i]=min(level,ids.get(i,1))
  for i,line in enumerate(z.open(name+'.jsonl')):
   if i in ids:
    r=json.loads(line)
    verify(s['t'],s['mode'],tuple(r['A']),ids.pop(i))
  assert not ids
  print(name,'ok',flush=True)
 print('PASS projections')
