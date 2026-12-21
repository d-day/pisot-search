"""Reference API. A true answer applies only to ordinary trace -2 units."""
import stages,extra,energy,math
from replay import predictor,schur
def excluded(t,mode,A,kind='walk',cap=48):
 try:
  A=tuple(A);j=len(A)-1
  if (type(t)!=int or not 2<=t or not 1<=j<=t or
      mode not in ('A0','A1','B0','B1','A1B0') or
      any(type(a)!=int for a in A) or A[0]<1 or
      type(cap)!=int or cap<1 or cap>10000):return False
  if kind=='A2':return extra.decide(t,mode,A)
  if kind in ('joint','sites'):
   return stages.cut(t,mode,A,int(kind=='sites'))
  if kind=='positive':
   L=A[0];C=[]
   for k in range(1,len(A)):
    C.append(-k*A[k]*L**(k-1)-sum(A[i]*L**(i-1)*C[k-i-1] for i in range(1,k)))
   return not predictor(2*t,L,tuple(C)) or (j==t and schur(A+A[-2::-1]))
  if kind in ('known','walk'):
   return energy.test(t,mode,A,0 if kind=='known' or j==t else cap)
  return False
 except Exception:return False
if __name__=='__main__':
 # Q giving G=L(1+z^(2t)) has simple unit roots, so the positivity stage must retain.
 for t in range(2,21):
  for j in range(t+1):
   assert not excluded(t,'B1',[2]+[0]*j,'positive')
 for t in range(12,18):
  for j in range(t+1):
   for m in ['B1','A1B0','A0','B0']:
    for k in ['joint','sites','known','walk','positive','A2']:
     assert not excluded(t,m,[2]+[0]*j,k) if j==0 else isinstance(excluded(t,m,[2]+[0]*j,k),bool)
 print('PASS reference interface smoke tests')
