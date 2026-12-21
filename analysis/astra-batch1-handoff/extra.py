from verify7 import *
import zipfile,time
@cache
def bank(t,m,L,a):
 e=int(m[0]=='A');d=int(m[1]);n=2*t+e;M=2*t+2
 F=Q(2*(a+(d-e-2)*L),L*L)-1
 if F<=0:return []
 rows=[]
 for bits in itertools.product([0,1],repeat=6):
  f=(d,)+bits
  if dot(f,R)>2*t+d:continue
  if n+d==dot(f,R):
   B=[L]
   for on,p in zip(bits,[3,4,5,7,11,13]):
    if on:
     V=[0]*(len(B)+(p-1 if p!=4 else 2))
     for i,v in enumerate(B):
      for j in (range(p) if p!=4 else [0,2]):V[i+j]+=v
     B=V
   rows.append((tuple(B),[]));continue
  group=[]
  for l in ((4,4,0,0,0,0,0),(8,4,4,4,4,0,0),(12,8,4,4,4,4,4)):
   N,b,J,U,C=params(n,d,f,l,M)
   z=math.ceil((C+up(U+J,L)+up(J,F/J))*SCALE)
   shift=tuple(int(120*(e*(-1)**k+dot(tuple(x-y for x,y in zip(b,f)),ram(k))))*L**k for k in range(t+1))
   group.append((z,shift))
  rows.append((None,group))
 return rows
def decide(t,mode,A):
 L=A[0];c=[0];terms=[]
 for k in range(1,len(A)):
  c.append(-k*A[k]*L**(k-1)-sum(A[i]*L**(i-1)*c[k-i] for i in range(1,k)))
  terms.append((k,120*(-1)**k*c[k],W(2*t+2,k),14400*L**(2*k)))
 for m in (['A1','B0'] if mode=='A1B0' else [mode]):
  for B,rows in bank(t,m,L,A[1]):
   if B:
    if B[:len(A)]==A:return False
    continue
   if not any(sum(w*(v+h[k])**2//den for k,v,w,den in terms)>z for z,h in rows):return False
 return True
if __name__=='__main__':
 z=zipfile.ZipFile('pack.zip')
 with open('extra.tsv','w') as dst:
  for s in json.loads(z.read('summary.json')):
   name=s['task'];g=collections.defaultdict(list)
   for i,line in enumerate(z.open(name+'.jsonl')):
    r=json.loads(line);g[r['unknowns'],r['sample']].append((i,tuple(r['A'])))
   for (u,v),group in g.items():
    for i,a in group:
     for b in (['A1','B0'] if s['mode']=='A1B0' else [s['mode']]):bank(s['t'],b,*a[:2])
    start=time.process_time_ns()
    ids=[i for i,a in group if decide(s['t'],s['mode'],a)]
    print(name,u,v,len(group),7,0,(time.process_time_ns()-start)//100,1,0,','.join(map(str,ids)),file=dst,flush=True)
