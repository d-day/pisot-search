import zipfile,json,time,sys,math,hashlib
def inputs():
 z=zipfile.ZipFile('pack.zip')
 for s in json.loads(z.read('summary.json')):
  for i,line in enumerate(z.open(s['task']+'.jsonl')):
   r=json.loads(line)
   yield s,i,r
def modes(m):return ('A1','B0') if m=='A1B0' else (m,)
def solve(t,m,A,level):
 from project import screen
 j=len(A)-1;d=int(m[1])
 if j<1 or j>t-3 or 2*j+1<t:return False
 for f in (0,1):
  base=(d,f)
  bank=[(M,l) for M in [2*t+2,4*t] for l in [(0,0),(4,4),(8,4),(8,8),(12,8),(16,12)]]
  if screen(2,t,m,A,base,bank,48):continue
  if level==0:return False
  for g in range(8):
   flags=base+tuple((g>>i)&1 for i in range(3))
   extra=[(2*t+2,l+(a,b,c)) for l in [(4,4),(8,4),(12,8)] for a,b,c in [(4,0,0),(0,4,4),(4,4,4)]]
   if not screen(2,t,m,A,flags,extra,32):return False
 return True
def cut(t,m,A,level):
 return all(solve(t,b,A,level) for b in modes(m))
if __name__=='__main__':
 from project import *
 import time,zipfile
 for s in json.loads(zipfile.ZipFile('pack.zip').read('summary.json')):
  name=s['task'];t=s['t'];m=s['mode']
  rows=[(i,r) for i,line in enumerate(zipfile.ZipFile('pack.zip').open(name+'.jsonl')) if (r:=json.loads(line))['unknowns']<=7]
  with open(name+'.proj','w') as out:
   for u in range(7,3,-1):
    for sample in ['uniform','pps']:
     g=[(i,tuple(r['A'])) for i,r in rows if r['unknowns']==u and r['sample']==sample]
     for level in [0,1]:
      if 2*(t-u)+1<t:continue
      start=time.process_time()
      ids=[]
      for i,a in g:
       try:
        if cut(t,m,a,level):ids.append(i)
       except Exception:continue
      print(json.dumps([u,sample,level,len(g),time.process_time()-start,ids]),file=out,flush=True)
    print(name,u,flush=True)
