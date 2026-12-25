import sys; sys.path.insert(0, __import__('os').path.dirname(__file__))
from load import *
from collections import Counter, defaultdict
rows = load()
cells = defaultdict(list)
for r in rows: cells[cell(r)].append(r)
print('cells with survivors', len(cells))
# per cell: E1 range, F0 range, hard by E1
for c in sorted(cells):
    rs = cells[c]
    hard = [r for r in rs if r['tier'] >= 1]
    if not hard and c[1] < 12: continue
    ceilv = ceiling(*c); L = c[3]
    byq = defaultdict(lambda: [0,0,0,0])
    for r in rs: byq[r['q1']][r['tier']] += 1
    print(c, 'ceil', float(ceilv), 'L*ceil', float(L*ceilv), 'n', len(rs), 'hard', len(hard))
    for q1 in sorted(byq, reverse=True)[:8]:
        F0 = 2*(L*ceilv + q1)/Fraction(L*L)
        print('   q1', q1, 'E1', -q1, 'F0 %.4f' % F0, byq[q1])
    if len(byq) > 8:
        q1 = min(byq); print('   ... lowest q1', q1, 'F0 %.4f' % (2*(L*ceilv + q1)/Fraction(L*L)), byq[q1], 'ncols', len(byq))
