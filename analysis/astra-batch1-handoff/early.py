from independent import verify_one
import json,csv,zipfile,collections
def check10(r):
 name=r['task'];t,m,L=name.split('_');t=int(t[1:]);L=int(L[1:])
 assert t in (12,13) and m in ('A1B0','B0','A0','B1') and r['unknowns']==10 and r['cap']==96
 cuts={tuple(x) for x in r['prefixes']};assert len(cuts)==len(r['prefixes'])
 for A in cuts:
  assert len(A)==t-9 and A[0]==L and all(type(a)==int for a in A)
  for mode in (('A1','B0') if m=='A1B0' else (m,)):
   for f in range(2):assert verify_one(t,mode,A,f,96)
 D=collections.Counter();s=0
 with zipfile.ZipFile('pack.zip') as z:
  for b in z.open(name+'.jsonl'):
   if b'"all"' not in b:continue
   x=json.loads(b)
   if x['sample']!='all':continue
   assert x['task']==name and x['unknowns']==8
   a=tuple(x['A'][:-2]);D[a]+=x['subtree_nodes']
   if a in cuts:s+=x['subtree_solutions']
 assert cuts<=D.keys()
 return [name,len(D),len(cuts),sum(D[a] for a in cuts),s]
