import sys; sys.path.insert(0, __import__('os').path.dirname(__file__))
from load import *
from collections import Counter, defaultdict
rows = load()
# hard fraction by (case, delta, t, L, s) where s = q1 + L*ceil ; F0 = 2s/L^2
tab = defaultdict(lambda: [0]*4)
for r in rows:
    s = r['q1'] + r['L']*ceiling(r['case'], r['t'], r['delta'], r['L'])
    assert abs(float(2*s/(r['L']**2)) - r['F0']) < 1e-12
    tab[(r['case'], r['delta'], r['t'], r['L'], s)][r['tier']] += 1
print('F0 = 2s/L^2 identity holds on all rows')
for cd in (('B',1),('A',1),('B',0),('A',0)):
    print('==', cd)
    for t in (11,12,13):
        for L in range(2,9):
            ks = sorted(k for k in tab if k[:4] == (cd[0], cd[1], t, L))
            if not ks: continue
            print(' t%d L%d: ' % (t, L) + '  '.join('s=%s LF0=%.2f %s' % (k[4], float(2*k[4]/L), '/'.join(map(str, tab[k]))) for k in ks if sum(tab[k][1:]) or float(2*k[4]/L) >= 2.4))
