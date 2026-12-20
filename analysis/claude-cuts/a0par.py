import json,sys
S=json.load(open(sys.argv[1]))['amgm_survivors_stage1_certificates']
from collections import Counter
c=Counter((s['case'],s['delta']) for s in S); print(c)
n=k=0
for s in S:
    if s['case']=='A' and s['delta']==0:
        Q=s['Q']; q4=sum(a*4**(len(Q)-1-i) for i,a in enumerate(Q)); q0=Q[-1]
        n+=1
        if q4%2==0:
            if s['LB']+1/abs(q4) > s['F0']: k+=1
print('A0 survivors',n,'killed by A0 parity bit',k)
