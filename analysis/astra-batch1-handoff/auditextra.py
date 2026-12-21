from verify7 import *
from replay import load
import zipfile,time
@cache
def tests(t,m,L,a):
 d=int(m[1]);e=int(m[0]=='A')
 F=Q(2*(a+(d-e-2)*L),L**2)-1
 if F<=0:return []
 out=[]
 for bits in itertools.product([0,1],repeat=6):
  deg=dot(bits,R[1:])
  if deg>2*t:continue
  if deg==2*t and not e:
   out.append((bits,None));continue
  f=(d,)+bits
  rows=[]
  for l in [(4,4,0,0,0,0,0),(8,4,4,4,4,0,0),(12,8,4,4,4,4,4)]:
   _,b,J,U,Z=params(2*t+e,d,f,l,2*t+2)
   D=(120*L**t)**2
   rhs=math.ceil(SCALE*(Z+up(U+J,L)+up(J,F/J)))*D
   off=[]
   for i in range(1,t+1):
    q=e+(-1)**i*sum((u-v)*x for u,v,x in zip(b,f,ram(i)))
    assert (q*120).denominator==1
    off.append(int(q*120)*L**i)
   rows.append((rhs,off))
  out.append((bits,rows))
 return out
def test(t,m,A):
 L=A[0];powers=[];w=[]
 for i in range(1,len(A)):
  a=-i*A[i]*L**(i-1)-sum(u*A[i-k]*L**(i-k-1) for k,u in enumerate(powers,1))
  powers.append(a);w.append(W(2*t+2,i)*L**(2*(t-i)))
 for bits,rows in tests(t,m,L,A[1]):
  if rows is None:
   B=list(A)
   for on,p in zip(bits,[3,4,5,7,11,13]):
    if on:
     for k in range(1,len(B)):
      B[k]-=sum(B[k-i] for i in ([2] if p==4 else range(1,p)) if i<=k)
   assert any(B[1:])
  else:
   for rhs,off in rows:
    if sum(v*(120*x+h)**2 for x,h,v in zip(powers,off,w))>rhs:break
   else:raise AssertionError((t,m,A,bits))
if __name__=='__main__':
 z=zipfile.ZipFile('pack.zip')
 for s in json.loads(z.read('summary.json')):
  name=s['task']
  while True:
   groups=[r[-1] for r in load('extra.tsv') if r[0]==name]
   if len(groups)==9:break
   if '--wait' not in sys.argv:raise ValueError(name)
   time.sleep(2)
  ids=set.union(*groups)
  for i,line in enumerate(z.open(name+'.jsonl')):
   if i in ids:
    A=json.loads(line)['A']
    for m in (['A1','B0'] if s['mode']=='A1B0' else [s['mode']]):test(s['t'],m,A)
    ids.remove(i)
  assert not ids
  print(name,'verified',flush=True)
 print('PASS A2 masks')
