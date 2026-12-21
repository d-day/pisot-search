"""Only a normal exit and final PASS authorize the listed exclusions in scope."""
import csv,sys,hashlib,collections,json,math
from proof import Q,up,bound
from boxes import reject
from simplex import Q19,prove
from independent import validate
if not __debug__:raise RuntimeError("retain")
def write(name,headers,rows):
 with open(name+'.csv','w',newline='') as f:
  w=csv.writer(f);w.writerow(headers.split());w.writerows(rows)
def check(full):
 anc=[];patterns={};rays=[];whole=[];windows=[];interval=[];scores=[];counts=collections.Counter()
 if full:assert hashlib.sha256(open('pack.zip','rb').read()).hexdigest()=='d350c97d86d2d7ef7f7c311a2f0b861d1c883283250f2ccf4ffe6b6e9e1cebf7'
 for line in open('proofs.jsonl'):
  row=json.loads(line);kind=row['kind']
  assert row['v']==1
  counts[kind]+=1
  if kind=='simplex':
   assert row['Q']==Q19 and prove(row['Q'])==row['result']
  elif kind in ('conditional','floor'):
   w=row['w'];n=w['n'];d=w['d'];t=n//2;m=('A' if n%2 else 'B')+str(d)
   assert w['k']==2 and 12<=t<=17 and 2<=len(w['f'])<=5
   z=bound(w)
   if kind=='conditional':
    mask=row['mask'];assert len(mask)==4 and set(mask)<=set('01')
    assert 'extra' not in w and 'Y' not in w
    assert w['f']==([d]+list(map(int,mask)))[:len(w['f'])]
    assert (t,m,mask) not in patterns
    patterns[t,m,mask]=(w['L'],z)
   else:
    assert ('Y' in w)!=('extra' in w)
    if 'Y' in w:x,y,h=0,w['Y'],0
    else:
     a,b,c=w['extra']
     x=(0 if d else (1 if m[0]=='A' else 2)*2**a)
     y=2**b;h=(2 if m=='B0' else 1)*2**c
    rays.append([t,m,w['L'],'any' if 'Y' in w else '0000',x,y,h,z])
  elif kind=='whole':
   t,m=row['t'],row['mode']
   assert m in ('A0','A1','B0','B1','A1B0') and 12<=t<=17
   cases=['A1','B0'] if m=='A1B0' else [m]
   for i in range(16):
    mask=format(i,'04b')
    vals=[patterns[t,b,mask] for b in cases]
    whole.append([t,m,mask,max(v[0] for v in vals),max(v[1] for v in vals)])
  elif kind=='nonunit':
   d=row['degree'];b=Q(row['beta_upper'])
   assert 2<=d<=37 and 3<=b<=12 and (2+b-1/b)**2>up(2*d,b)
   for m in range(2,math.ceil(b)):
    lo=m*(m+2);hi=2*m+math.ceil((m+1)*(b-m/b))-1
    windows.append([d,str(b),m,lo,hi])
  elif kind=='interval':
   cause=reject(row);assert cause
   interval.append(cause)
  elif kind=='ancestor':
   if full:
    from early import check10
    anc.append(check10(row))
  elif kind in ('walk','projection'):
   if full:
    z=validate(row);scores.append(z+[row['cap']]);print(z,flush=True)
  else:raise ValueError('unknown proof type')
 assert counts==dict(simplex=1,conditional=384,whole=30,floor=143,nonunit=36,interval=3,projection=9,walk=19,ancestor=9)
 assert len(set(tuple(x[:3]) for x in whole))==480
 tab=[]
 for t,m in sorted(set((x[0],x[1]) for x in whole)):
  a=[x[3] for x in whole if x[:2]==[t,m]]
  tab.append([t,m,max(a),*[sum(v<=i for v in a) for i in (5,6,7)]])
 write('patterns','t mode mask3457 L_from upper_at_own_threshold_millionths',whole)
 write('unconditional','t mode L_from masks_L5 masks_L6 masks_L7',tab)
 write('floors','t mode L_from mask3457 min_abs_Q0 min_abs_Q1 min_abs_Q2 upper_millionths',rays)
 write('nonunits','D beta_strict_upper abs_c0 min_signed_c1 max_signed_c1',windows)
 print('Interval tests',interval)
 if full:
  assert len(scores)==28 and len(anc)==9
  write('ten','task ancestors_seen ancestors_cut saved_lower Q_lines',anc)
  write('verified','task unknowns cuts HT_removed HT_saved Q_lines cap',scores)
 print('PASS',('all certificates' if full else 'analytical and simplex certificates only, production records skipped'))
if __name__=='__main__':
 try:
  assert sys.argv[1:] in ([],['--quick'])
  check(len(sys.argv)==1)
 except BaseException:
  print('RETAIN: verification incomplete',file=sys.stderr)
  raise

