"""Proof-side verifier. No imports from candidate search or worker."""
from proof import *
from functools import lru_cache
import zipfile,hashlib
GRID=((0,0),(4,0),(0,4),(4,4),(8,4),(4,8),(8,8),(12,8),(12,4),(12,12),(16,8),(16,12),(20,12),(24,16),(28,20),(32,24))
@cache
def constants(t,mode,L,a,f):
 e=int(mode[0]=='A');d=int(mode[1]);n=2*t+e
 F=Q(2*(a+(d-e-2)*L),L**2)-1
 forms=[]
 if F<=0:return forms
 for M in (2*t+2,4*t):
  w=[0]+[W(M,i) for i in range(1,2*t)]
  for l,u in GRID:
   N,b,J,U,C=params(n,d,(d,f),(l,u),M)
   C+=up(U+J,L)+up(J,F/J)
   shift=[(4*e*(-1)**i+2*(l+d)+(u-2*f)*ram(i)[1])*L**i for i in range(2*t)]
   forms.append((math.ceil(C*SCALE),w,shift))
 return forms
@cache
def adjustment(t,mode,L,a,f,idx,x,y):
 e=int(mode[0]=='A');d=int(mode[1]);l,u=GRID[idx%len(GRID)]
 F=Q(2*(a+(d-e-2)*L),L**2)-1
 R=2*t+e-2*f+f*u
 H=0
 if d:
  free=F-Q(1+(e==0 and x%2==0),x*2**e)
  if free<=0:return None
  H=up(R,free/R)+up(-R-l,F/(R+l))+up(-l,l*x*2**e)
 else:H=up(-l,Q(x*2**e,2))
 if not f:H+=up(-u,abs(y))
 return math.ceil(H*SCALE)
@lru_cache(35000)
def prefix(t,m,A,f):
 L=A[0];k=len(A)-1
 forms=constants(t,m,L,A[1],f)
 if k==1:
  c=(0,);bud=tuple(r[0] for r in forms)
 else:
  c,bud=prefix(t,m,A[:-1],f)
 if not bud:return (),()
 v=-sum(A[i]*L**(i-1)*c[k-i] for i in range(1,k))-k*A[k]*L**(k-1)
 D=16*L**(2*k)
 new=[]
 for h,(_,w,s) in zip(bud,forms):
  b=h-w[k]*(s[k]+(-1)**k*4*v)**2//D
  if b<0:return (),()
  new.append(b)
 return c+(v,),tuple(new)
def verify_one(t,m,A,f,cap):
 L=A[0];c,bud=prefix(t,m,A,f)
 if not bud:return True
 if not cap:return False
 forms=constants(t,m,L,A[1],f)
 ix=sorted(range(len(bud)),key=bud.__getitem__)[:4]
 H=[forms[i] for i in ix]
 P=[L**i for i in range(2*t)]
 den=[16*x*x for x in P]
 def close(A,c,B):
  nonlocal cap
  if cap<=0:return False
  cap-=1
  k=len(A)
  base=-sum(A[i]*P[i-1]*c[k-i] for i in range(1,k))
  dt=k*P[k-1]
  low,high=-2*t*P[k],2*t*P[k]
  for h,(_,w,s) in zip(B,H):
   r=math.isqrt(((h+1)*den[k]-1)//w[k])
   center=-(-1)**k*s[k]
   low=max(low,-((r-center)//4));high=min(high,(r+center)//4)
  lo=max(-math.comb(2*t,k)*L,-((high-base)//dt))
  hi=min(math.comb(2*t,k)*L,(base-low)//dt)
  for a in range(lo,hi+1):
   v=base-a*dt
   C=c+(v,)
   if k<t:
    rem=[h-w[k]*(s[k]+(-1)**k*4*v)**2//den[k] for h,(_,w,s) in zip(B,H)]
    if not close(A+(a,),C,rem):return False
    continue
   G=A+(a,)+A[::-1]
   x=sum(G[::2])-sum(G[1::2])
   y=sum(G[t%3::3])*3-sum(G)
   assert y%2==0
   y//=2
   if (y==0)!=bool(f):continue
   if cap<=0:return False
   cap-=1
   if x<1 or (m=='B0' and x%2):continue
   for h in range(t+1,2*t):
    C+=(-h*G[h]*P[h-1]-sum(G[r]*P[r-1]*C[h-r] for r in range(1,h)),)
   for idx,h,(_,w,s) in zip(ix,B,H):
    bonus=adjustment(t,m,L,A[1],f,idx,x,y)
    if bonus is None:break
    if sum(w[r]*(s[r]+4*(-1)**r*C[r])**2//den[r] for r in range(t,2*t))>h+bonus:break
   else:return False
  return True
 return close(A,c,[bud[i] for i in ix])
def validate(row):
 name=row['task'];u=row['unknowns'];cap=row['cap']
 assert row['kind']==('walk' if cap else 'projection') and type(cap)==int and 0<=cap<=10000
 ids=set(row['ids']);assert len(ids)==len(row['ids']) and all(type(i)==int and i>=0 for i in ids)
 assert row['v']==1 and u in (6,7,8)
 saved=ht=q=0
 with zipfile.ZipFile('pack.zip') as z:
  for i,line in enumerate(z.open(name+'.jsonl')):
   if i not in ids:continue
   x=json.loads(line);m=x['mode'];t=x['t'];A=tuple(x['A']);E=x['E']
   assert all(type(a)==int for a in (*A,*E,t))
   assert name==x['task']==f't{t}_{m}_L{A[0]}' and m in ('A1B0','A0','B0','B1') and t in (12,13)
   assert x['sample']==('all' if u==8 else 'pps') and x['unknowns']==u and x['depth']==t-u
   assert len(A)==len(E)==t-u+1 and A[0]==x['L']>=2
   assert all(v==sum((-1)**k*math.comb(2*t-2*k,r-k)*E[k] for k in range(r+1)) for r,v in enumerate(A))
   for b in (['A1','B0'] if m=='A1B0' else [m]):
    for f in [0,1]:assert verify_one(t,b,A,f,cap),(name,i,b,f)
   ids.remove(i)
   ht+=x['subtree_nodes']/x['incl_prob'];saved+=(x['subtree_nodes']-1)/x['incl_prob'];q+=x['subtree_solutions']
 assert not ids
 return [name,u,len(row['ids']),round(ht),round(saved),q]
if __name__=='__main__':
 for fn in sys.argv[1:]:
  for line in open(fn):print(validate(json.loads(line)),flush=True)


