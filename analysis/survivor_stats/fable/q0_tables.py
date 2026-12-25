import sys; sys.path.insert(0, __import__('os').path.dirname(__file__))
from load import *
from collections import Counter, defaultdict
rows = load()
def Q4(Q):
    v = 0
    for c in Q: v = v*4 + c
    return v
print('A delta1: tier counts by (t, L, s, |Q0|)')
tab = defaultdict(lambda: [0]*4)
for r in rows:
    if r['case'] == 'A' and r['delta'] == 1 and r['t'] >= 12:
        s = r['q1'] + r['L']*ceiling('A', r['t'], 1, r['L'])
        tab[(r['t'], r['L'], float(s), abs(r['q0']))][r['tier']] += 1
for k in sorted(tab): print(k, tab[k])
print('A delta1 pooled by |Q0|')
t2 = defaultdict(lambda: [0]*4)
for k, v in tab.items():
    for i in range(4): t2[k[3]][i] += v[i]
for k in sorted(t2): print(k, t2[k])
print('B delta1 t=13 L<=5, LF0>=3: tiers by |Q0|')
t3 = defaultdict(lambda: [0]*4)
for r in rows:
    if r['case'] == 'B' and r['delta'] == 1 and r['t'] == 13 and r['L'] <= 5 and r['L']*r['F0'] >= 3 - 1e-9:
        t3[(r['L'], min(abs(r['q0']), 9))][r['tier']] += 1
for k in sorted(t3): print(k, t3[k], '%.3f' % (1 - t3[k][0]/sum(t3[k])))
