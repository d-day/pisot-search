from stages import inputs,modes
from independent import constants
from proof import *
from collections import defaultdict
def table(t,b,L,a,f):
 out=[]
 for idx,(z,w,s) in enumerate(constants(t,b,L,a,f)):
  if idx%16 not in (0,3,4,6,7,9,11,13):continue
  out.append([idx,-((-z*65536)//SCALE),*[W0*65536//SCALE for W0 in w],*[s[i]//L**i for i in range(2*t)]])
 return out
if __name__=='__main__':
 data=defaultdict(list);keys={}
 for s,i,r in inputs():
  t=s['t'];a=r['A']
  bs=[]
  for b in modes(s['mode']):
   for f in (0,1):
    key=(t,b,*a[:2],f)
    bs.append(keys.setdefault(key,len(keys)))
  data[s['task'],r['unknowns'],r['sample']].append([i,len(bs),*bs,*a])
 with open('bank.txt','w') as file:
  for key,k in keys.items():
   rows=table(*key)
   print(k,*key,len(rows),file=file)
   for row in rows:print(*row,file=file)
 with open('rows.txt','w') as file:
  for (name,u,sample),g in data.items():
   print(name,u,sample,len(g),file=file)
   for r in g:print(*r,file=file)
