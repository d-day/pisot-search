import sys; sys.path.insert(0, __import__('os').path.dirname(__file__))
from load import *
from collections import Counter, defaultdict
import statistics as st
rows = load()
hard = [r for r in rows if r['tier'] >= 1]
c = Counter((cell(r), r['tier'], r['settle_method'], r['inline_status']) for r in hard)
for k in sorted(c): print(k, c[k])
print()
# node stats for T1 by cell & q1
g = defaultdict(list)
for r in hard:
    if r['tier'] == 1 and r['settle_method'] == 'lll': g[(cell(r), r['q1'])].append(r['settle_bb'])
for k in sorted(g):
    v = sorted(g[k]); print(k, len(v), 'min %d med %d max %d' % (v[0], st.median(v), v[-1]))
print()
# newest records with inline nodes
c = Counter(); g = defaultdict(list)
for r in rows:
    if r['inline_method']:
        g[(cell(r), r['q1'], r['inline_method'])].append(r['inline_nodes'])
for k in sorted(g):
    v = sorted(g[k]); print(k, len(v), 'med %d p90 %d max %d' % (st.median(v), v[int(.9*(len(v)-1))], v[-1]))
