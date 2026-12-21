"""Independent exact integer replay for the degree-41 B1 witness."""
from math import comb,isqrt
import json,collections
if not __debug__:raise RuntimeError('retain')
Q19=[2,-67,1028,-9577,60553,-275155,928304,-2369196,4618898,-6900271,7881112,-6831880,4439790,-2124287,729639,-173574,27107,-2546,122,-2]
def prove(q):
 assert q==Q19 and all(type(i)==int for i in q)
 assert sum(q)==0 and sum((19-i)*v for i,v in enumerate(q))==-5
 # Prove 19 distinct interior roots by sign changes on a rational grid.
 def sign(i):
  v=0
  for j,c in enumerate(q):v=v*i+c*4096**j
  return (v>0)-(v<0)
 signs=[s for i in range(16385) if (s:=sign(i))]
 assert sum(x!=y for x,y in zip(signs,signs[1:]))==19
 G=[sum(q[i]*comb(38-2*i,k-i) for i in range(min(19,k)+1) if k-i<=38-2*i) for k in range(39)]
 H=[x+y for x,y in zip([0]+G,G+[0])]
 D=[0]+[-x for x in H]+[0]
 assert H[:2]==[2,11] and H==H[::-1]
 def M(T): # full next scaled moment before integer numerator choice
  k=len(T)
  return (20<<k)*(2*(H[k+1]-H[k-1])-7*H[k])//8-sum(H[i]*(1<<(i-1))*T[k-i] for i in range(1,k))
 def first_bad(P):
  T=[50]
  for k in range(1,39):
   T.append(M(T)-(10<<k)*P[k+1])
  A=[[T[abs(i-j)]<<(2*min(i,j)) for j in range(39)] for i in range(39)]
  prev=1
  for i in range(39):
   d=A[i][i]
   if d<=0:return i+1
   for j in range(i+1,39):
    for k in range(j,39):
     A[j][k],r=divmod(d*A[j][k]-A[i][k]*A[i][j],prev)
     assert r==0
   prev=d
  return 0
 table=[];leaves=[]
 for a,b in [(1,1),(1,2),(1,3),(2,1)]:
  counts=[0]*20
  def fixed(k):return (20*a*(-1)**k+4*b*(2 if k%3==0 else -1))<<k
  def visit(P,T,U,A,d):
   k=len(U)
   counts[k-1]+=1
   if sum(counts)>50000:raise RuntimeError('limit')
   if k==20:
    P=P+[D[i]-P[41-i] for i in range(21,42)]
    if abs(sum(P[::2])-sum(P[1::2]))!=2*a:return
    x,y,z=[sum(P[i::3]) for i in range(3)]
    if (x-z)**2-(x-z)*(y-z)+(y-z)**2!=3*b*b:return
    bad=first_bad(P)
    if not bad:raise RuntimeError('retain positive leaf')
    leaves.append([P,bad])
    return
   # A = adjugate of the k by k scaled moment matrix. d = determinant.
   w=[0]+[U[k-i]<<(2*i) for i in range(1,k)]
   v=[sum(x*y for x,y in zip(row,w)) for row in A]
   B=A[0][0];h=v[0];C=sum(x*y for x,y in zip(w,v))-d*(U[0]<<(2*k))
   disc=h*h-B*C
   if disc<=0:return
   assert B>0
   rad=isqrt(disc-1)
   base=M(T);offset=base-fixed(k);step=10<<k
   # |B*(offset-step*p)+h| <= rad
   lo=-((rad-h-B*offset)//(B*step));hi=(rad+h+B*offset)//(B*step)
   for p in range(lo,hi+1):
    x=offset-step*p
    delta=-(B*x*x+2*h*x+C)
    assert delta>0
    g=[r+row[0]*x for r,row in zip(v,A)]
    new=[[(delta*t+g[i]*g[j])//d for j,t in enumerate(row)]+[-g[i]] for i,row in enumerate(A)]
    new.append([-t for t in g]+[d])
    visit(P+[p],T+[base-step*p],U+[x],new,delta)
  visit([1,2],[50],[50-fixed(0)],[[1]],50-fixed(0))
  table.append([a,b,counts])
 return dict(counts=table,leaves=leaves)
if __name__=='__main__':
 raw_witness=json.load(open('witness.json'))
 cert=json.load(open('t19.json'))
 assert cert['kind']=='simplex' and cert['v']==1 and cert['Q']==raw_witness['Q_desc']==Q19
 assert [raw_witness[k] for k in ('t','mode','trace','L','degree_D')]==[19,'B1',-2,2,41]
 result=prove(raw_witness['Q_desc'])
 print(result['counts'],sum(sum(c) for a,b,c in result['counts']),[bad for P,bad in result['leaves']])
 assert result==json.load(open('t19.json'))['result']
 print('PASS: supplied Q has empty positive simplex over the parity lattice')
