"""Rational pole and root box contradictions. Intervals are hypotheses."""
from fractions import Fraction as R
def frac(v):
 assert type(v) in (int,str)
 return R(v)
def box(v):
 assert isinstance(v,list) and len(v)==2
 l,h=map(frac,v);assert l<=h
 return l,h
def reject(row):
 t,m,L,A=row['t'],row['mode'],row['L'],row['A1']
 assert all(type(x)==int for x in (t,L,A)) and 1<=t<=100 and 1<=L and m in ('A0','A1','B0','B1')
 e=int(m[0]=='A');d=int(m[1]);F=R(2*(A+(d-e-2)*L),L**2)-1
 if F<=0:return 'nonpositive mass'
 l,h=box(row['beta']);assert l>1
 yl,yh=0,4
 if 'poles' in row:
  # Hypothesis: ALL roots of Q are in this y interval
  yl,yh=box(row['poles']);assert 0<=yl<=yh<=4
 if d:yl=0
 if e:yh=4
 def K(z,y):return (1-z*z)/(1+(2-y)*z+z*z)
 def rangeK(x,y):
  return (1-y*y)/((1+y)**2-yl*x),(1-x*x)/((1-x)**2+(4-yh)*x)
 def s(r):return r-1/r
 if 2*(h*h-1/(h*h))<L*L*F:return 'Delta2'
 v=2*s(l)/L-1;w=2*s(h)/L-1
 if w<=0:return 'beta minimum'
 if v>F*(l+1)/(l-1) or w<F*(l-1)/(l+1):return 'beta mass'
 lo,hi=rangeK(1/h,1/l)
 if v>F*hi or w<F*lo:return 'pole support'
 if 'negative' in row:
  x,y=box(row['negative']);assert 0<x<=y<1
  if 1+2*s(y)/L<F*(1-y)/(1+y):return 'negative mass'
  if m=='B1' and 'Q0max' in row:
   H=frac(row['Q0max']);assert H>0
   if H*L<=32:return 'negative endpoint'
 if 'alpha' in row:
  x,y=box(row['alpha']);assert 0<x<=y<1
  if h*y<=1:return 'product'
  p=1/(h*y)
  if L>=1/p-p and F<(1+p)/(1-p)-2*(1+p)**2/(p*L):return 'radial'
  r=1-2*s(y)/L;u=1-2*s(x)/L
  if r>F*(1+y)/(1-y) or u<F*(1-y)/(1+y):return 'positive mass'
  lo,hi=rangeK(x,y)
  if r>F*hi or u<F*lo:return 'positive support'
  # alpha>b. Ratio of kernels increasing in cosine.
  up=(1+y)/(1-y)*(h-1)/(h+1)
  if r>w*up or u*up<v:return 'coupled'
 return None
def rank(t,j):
 # r consecutive integer sites. Finite-difference lattice index.
 import math
 K=min(t,2*j+1);r=t-K
 return K-j,r,math.prod(math.factorial(i) for i in range(r))
def lattice(values):
 import math
 v=list(values)
 for j in range(len(v)):
  if v[0]%math.factorial(j):return False
  v=[b-a for a,b in zip(v,v[1:])]
 return True
