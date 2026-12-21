from independent import constants
from proof import *
import zipfile,hashlib
from functools import lru_cache
def load(path):
 for line in open(path):
  name,u,sample,n,stage,cap,ticks,reps,errors,hits=line.strip('\n').split(' ',9)
  ids=[int(v) for v in hits.split(',') if v]
  assert len(ids)==len(set(ids)) and int(errors)==0 and int(n)>=len(ids)
  yield name,int(u),sample,int(stage),int(cap),int(n),int(ticks)/10/int(reps)/int(n),set(ids)
@cache
def forms(t,m,L,a,f):
 return [(z,w,s) for i,(z,w,s) in enumerate(constants(t,m,L,a,f)) if i%16 in (0,3,4,6,7,9,11,13)]
@lru_cache(80000)
def predictor(n,L,C):
 if not C:return (1,),n
 old=predictor(n,L,C[:-1])
 return advance(old,L,C) if old else None
def advance(old,L,C):
 a,E=old;k=len(C)
 v=sum(u*y for u,y in zip(a,reversed(C)))
 g=v*L**(k-1)
 if abs(g)>=E*L:return None
 b=[a[0]*E]+[E*a[i]-v*a[k-i]*L**(2*i-2) for i in range(1,k)]+[-v*a[0]*L**(2*k-2)]
 h=E*E*L*L-g*g
 r=math.gcd(*b,h)
 return tuple(y//r for y in b),h//r
def schur(A):
 v=[(len(A)-1-i)*a for i,a in enumerate(A[:-1])]
 while len(v)>1:
  if abs(v[-1])>=abs(v[0]):return True
  v=[v[0]*a-v[-1]*b for a,b in zip(v[:-1],v[:0:-1])]
  h=math.gcd(*v);v=[x//h for x in v]
 return False
def prove(t,m,A,level,cap):
 n=2*t;L=A[0];j=len(A)-1;P=[L**k for k in range(2*n+1)]
 c=[]
 def base(B,k):return -sum(B[i]*P[i-1]*c[k-1-i] for i in range(1,k))
 for k in range(1,j+1):
  c.append(base(A,k)-k*A[k]*P[k-1])
  if abs(c[-1])>n*P[k]:return
 for b in (('A1','B0') if m=='A1B0' else (m,)):
  for f in [0,1]:
   rows=forms(t,b,L,A[1],f)
   if not rows:continue
   def charge(k,y):
    return w[k]*((4*(-1)**k*y+s[k])**2)//(16*P[2*k])
   best=None
   if level in (5,6):
    def key(row):
     z,w,s=row
     return -((-z*65536)//SCALE)-(w[1]*65536//SCALE)*(abs(4*A[1]+s[1])*64//L)**2//65536
    rows=[min(rows,key=key)]
   for z,w,s in rows:
    h=z;rank=-((-z*65536)//SCALE)
    for k,y in enumerate(c,1):
     h-=charge(k,y)
     rank-=((w[k]*65536//SCALE)*(abs(4*(-1)**k*y+s[k])*64//P[k])**2)//65536
    if best is None or rank<best[0]:best=(rank,h,w,s)
    if rank<0:break
   rank,h,w,s=best
   if h<0:continue
   assert level>0
   state=predictor(n,L,tuple(c)) if level in (3,4) else True
   if not state:return
   remaining=cap
   def walk(B,H,state):
    nonlocal remaining
    k=len(B);v=base(B,k);d=k*P[k-1]
    rad=math.isqrt(((H+1)*16*P[2*k]-1)//w[k])
    mid=4*v+(-1)**k*s[k]
    for x in range(-((rad-mid)//(4*d)),(rad+mid)//(4*d)+1):
     y=v-d*x
     if abs(y)>n*P[k]:continue
     remaining-=1
     assert remaining>=0
     c.append(y)
     ps=advance(state,L,c) if level in (3,4) else True
     if ps:
      a=B+(x,);h=H-charge(k,y)
      if k<t:walk(a,h,ps)
      else:
       G=a+a[-2::-1]
       X=sum(G[::2])-sum(G[1::2]);Y=3*sum(G[t%3::3])-sum(G)
       if X>0 and (b!='B0' or X%2==0) and (Y==0)==bool(f):
        for i in range(t+1,n):
         y=base(G,i)-i*G[i]*P[i-1]
         h-=charge(i,y)
         if h<0 or abs(y)>n*P[i]:break
         c.append(y)
         if level in (3,4):
          ps=advance(ps,L,c)
          if not ps:break
        else:assert level in (2,3,4) and schur(G)
     del c[k-1:]
   walk(A,h,state)
def check():
 assert hashlib.sha256(open('pack.zip','rb').read()).hexdigest()=='d350c97d86d2d7ef7f7c311a2f0b861d1c883283250f2ccf4ffe6b6e9e1cebf7'
 z=zipfile.ZipFile('pack.zip')
 groups=list(load('fast.tsv'))+list(load('positive.tsv'))+list(load('pivot.tsv'))
 assert len(groups)==567
 for s in json.loads(z.read('summary.json')):
  name=s['task'];todo={}
  for task,u,sample,stage,cap,count,sec,ids in groups:
   if name!=task:continue
   assert cap==(160 if stage==4 else 512 if stage==6 else 48)
   for i in ids:todo.setdefault(i,(stage,cap,u,sample))
  print(name,len(todo),flush=True)
  for i,line in enumerate(z.open(name+'.jsonl')):
   if i not in todo:continue
   stage,cap,u,sample=todo.pop(i);r=json.loads(line);t=s['t'];a=tuple(r['A'])
   assert r['sample']==sample and r['unknowns']==u==t+1-len(a)
   assert all(a[h]==sum((-1)**k*math.comb(2*t-2*k,h-k)*r['E'][k] for k in range(h+1)) for h in range(len(a)))
   prove(t,s['mode'],a,stage,cap)
  assert not todo
 print('PASS compiled claims')
if __name__=='__main__':check()

