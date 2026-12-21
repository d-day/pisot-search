from pathlib import Path
from prepare import *
s=Path('Walk.cs').read_text().replace('bank.txt','pivot.txt').replace('fast.tsv','pivot.tsv').replace('new[]{0,1,2}','new[]{5,6}').replace('stage>=2 && unstable()','false').replace('int cap=48;','int cap=level==5?48:512;')
Path('Pivot.cs').write_text(s)
with open('bank.txt') as src, open('pivot.txt','w') as out:
 for line in src:
  k,t,b,L,a,f,n=line.split()
  rows=[next(src) for _ in range(int(n))]
  def key(row):
   q=list(map(int,row.split()))
   return q[1]-q[3]*(abs(4*int(a)+q[3+2*int(t)]*int(L))*64//int(L))**2//65536
  print(k,t,b,L,a,f,int(bool(rows)),file=out)
  if rows:out.write(min(rows,key=key))
