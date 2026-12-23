"""Confusion counts for routing rules on the full t<=13 dataset (stdlib only).
'hard' = tier >= 1 under the budgets the ledger was built with (inline: Astra cap 2,000 then LLL 50k)."""
import sys; sys.path.insert(0, __import__('os').path.dirname(__file__))
from load import *
from collections import defaultdict
rows = load()
cells = defaultdict(list)
for r in rows: cells[cell(r)].append(r)
for rs in cells.values():
    m = max(r['q1'] for r in rs)
    for r in rs:
        r['off'] = m - r['q1']; r['LF0'] = r['L'] * r['F0']
def conf(name, pred, target=lambda r: r['tier'] >= 1, pool=rows):
    tp = sum(1 for r in pool if pred(r) and target(r)); fp = sum(1 for r in pool if pred(r) and not target(r))
    fn = sum(1 for r in pool if not pred(r) and target(r)); tn = len(pool) - tp - fp - fn
    print('%-58s flagged %7d  TP %5d  FP %7d  FN %4d  TN %7d  precision %.3f recall %.3f' % (name, tp+fp, tp, fp, fn, tn, tp/max(1,tp+fp), tp/max(1,tp+fn)))
e = 1e-9
print('target: tier >= 1 (all 510,855 survivors)')
conf('offset <= 4 (needs whole cell first)', lambda r: r['off'] <= 4)
conf('offset <= 4 and delta = 1', lambda r: r['off'] <= 4 and r['delta'] == 1)
for c in (2.0, 2.3, 2.5, 3.0):
    conf('L*F0 >= %.1f' % c, lambda r: r['LF0'] >= c - e)
conf('delta=1 and L*F0 >= 2.0', lambda r: r['delta'] == 1 and r['LF0'] >= 2 - e)
conf('delta=1, L<=5, (B: L*F0>=3 ; A: L*F0>=2)', lambda r: r['delta'] == 1 and r['L'] <= 5 and r['LF0'] >= (3 if r['case'] == 'B' else 2) - e)
conf('same, B also needs |Q0|>=3', lambda r: r['delta'] == 1 and r['L'] <= 5 and ((r['case'] == 'B' and r['LF0'] >= 3 - e and abs(r['q0']) >= 3) or (r['case'] == 'A' and r['LF0'] >= 2 - e)))
print('\ntarget: tier 3 (LLL failed at 20M)')
t3 = lambda r: r['tier'] == 3
conf('case A', lambda r: r['case'] == 'A', t3)
conf('case A, delta 1', lambda r: r['case'] == 'A' and r['delta'] == 1, t3)
conf('case A, delta 1, L*F0 >= 2.3', lambda r: r['case'] == 'A' and r['delta'] == 1 and r['LF0'] >= 2.3 - e, t3)
conf('case A, delta 1, L<=4, L*F0 >= 2.3', lambda r: r['case'] == 'A' and r['delta'] == 1 and r['L'] <= 4 and r['LF0'] >= 2.3 - e, t3)
conf('case A, delta 1, L<=4, L*F0 >= 2.3, |Q0|=1', lambda r: r['case'] == 'A' and r['delta'] == 1 and r['L'] <= 4 and r['LF0'] >= 2.3 - e and abs(r['q0']) == 1, t3)
print('\ncase B only, target tier >= 1')
B = [r for r in rows if r['case'] == 'B']
for c in (2.5, 3.0, 3.4):
    conf('B: L*F0 >= %.1f' % c, lambda r: r['LF0'] >= c - e, pool=B)
conf('B: delta=1, L<=5, L*F0 >= 3, |Q0| >= 3', lambda r: r['delta'] == 1 and r['L'] <= 5 and r['LF0'] >= 3 - e and abs(r['q0']) >= 3, pool=B)
# q2 within column, given the rule region
print('\nwithin B13 d1 L3-4 region L*F0>=3: hard fraction by q2 rank quintile inside the (cell,q1) column')
col = defaultdict(list)
for r in B:
    if r['t'] == 13 and r['delta'] == 1 and r['L'] in (3, 4) and r['LF0'] >= 3 - e: col[(cell(r), r['q1'])].append(r)
q = defaultdict(lambda: [0, 0])
for k, rs in col.items():
    lo = min(r['q2'] for r in rs); hi = max(r['q2'] for r in rs)
    for r in rs:
        b = min(4, int(5 * (r['q2'] - lo) / max(1, hi - lo)))
        q[(k[0][3], b)][0] += r['tier'] >= 1; q[(k[0][3], b)][1] += 1
for k in sorted(q): print('  L%d q2 quintile %d: %d/%d = %.3f' % (k[0], k[1], q[k][0], q[k][1], q[k][0]/q[k][1]))
