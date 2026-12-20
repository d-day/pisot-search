import json, collections, sys
from sympy import Poly, symbols, factor_list
y=symbols('y')
d=json.load(open(sys.argv[1]))
S=d['amgm_survivors_stage1_certificates']
shape=collections.Counter(); out=[]
for s in S:
    q=Poly(s['Q'],y)
    c,fl=factor_list(q.as_expr())
    fs=[]
    for f,e in fl:
        p=Poly(f,y); fs.append((p.degree(), abs(p.LC()), e))
    fs.sort()
    mon=[f for f in fs if f[1]==1]; non=[f for f in fs if f[1]!=1]
    key=(abs(c), tuple(sorted((a,b) for a,b,e in non)), sum(a for a,b,e in mon))
    shape[(abs(c),len(non), max([a for a,b,e in non] or [0]), sum(a for a,b,e in mon))]+=1
    out.append(dict(t=s['t'],L=s['L'],case=s['case'],delta=s['delta'],F0=s['F0'],content=int(abs(c)),fac=[(str(f),e) for f,e in fl]))
json.dump(out,open('fac.json','w'))
print("content, #nonmonic factors, max nonmonic deg, total monic deg -> count")
for k,v in sorted(shape.items(), key=lambda x:-x[1])[:40]: print(k,v)
