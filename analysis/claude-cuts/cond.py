import json,sys,collections
S=json.load(open(sys.argv[1]))['amgm_survivors_stage1_certificates']
c=collections.Counter(); tot=collections.Counter()
for s in S:
    L=s['L']; W=s['F0']; thr=(16/(3*L)-1)/2
    tot[L]+=1
    if W<thr: c[L]+=1
print({L:(c[L],tot[L]) for L in sorted(tot)}, 'total', sum(c.values()))
