import json, collections, sys
from sympy import Poly, symbols, factor_list, resultant, cyclotomic_poly, ZZ, expand
d=json.load(open(sys.argv[1]))
S=d['amgm_survivors_stage1_certificates']
c=collections.Counter((s['case'],s['t'],s['delta'],s['L']) for s in S)
byL=collections.Counter((s['t'],s['L']) for s in S)
print(sorted(byL.items()))
import statistics
F=[s['F0'] for s in S]; print('F0 min/med/max',min(F),statistics.median(F),max(F))
print('F0 >=1:',sum(f>=1 for f in F),' >=2:',sum(f>=2 for f in F), ' <1/L:', sum(s['F0']<1/s['L'] for s in S))
print(collections.Counter(s['source'] for s in S))
