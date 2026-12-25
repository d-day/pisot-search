"""Inputs for the t=14 extrapolation, and the L*mass rule for case B (stdlib only)."""
import sys, json, statistics as st; sys.path.insert(0, __import__('os').path.dirname(__file__))
from load import *
from collections import defaultdict
rows = load(); e = 1e-9
for r in rows:
    r['LF0'] = r['L'] * r['F0']
    q0 = abs(r['q0'])
    fixed = 0.0
    if r['delta']:
        fixed = (2 if (r['case'] == 'B' and q0 % 2 == 0) else 1) / q0 / (2 if r['case'] == 'A' else 1)
    r['Lmass'] = r['L'] * (r['F0'] - fixed)       # endpoint -1 only; cyclotomic and z=1 terms ignored
def conf(name, pred, target, pool):
    tp = sum(1 for r in pool if pred(r) and target(r)); fp = sum(1 for r in pool if pred(r) and not target(r)); fn = sum(1 for r in pool if not pred(r) and target(r))
    print('%-46s flagged %7d  TP %5d  FP %7d  FN %4d  TN %7d' % (name, tp+fp, tp, fp, fn, len(pool)-tp-fp-fn))
B = [r for r in rows if r['case'] == 'B']
print('case B, target tier >= 1 (n = %d, hard = %d)' % (len(B), sum(r['tier'] >= 1 for r in B)))
for c in (1.5, 2.0, 2.2, 2.5):
    conf('B: L*(F0 - endpoint floor) >= %.1f' % c, lambda r: r['Lmass'] >= c - e, lambda r: r['tier'] >= 1, B)
conf('B: L*F0 >= 3 and L*mass >= 2.0', lambda r: r['LF0'] >= 3 - e and r['Lmass'] >= 2 - e, lambda r: r['tier'] >= 1, B)
conf('B: L<=5, L*F0 >= 3 and L*mass >= 2.0', lambda r: r['L'] <= 5 and r['LF0'] >= 3 - e and r['Lmass'] >= 2 - e, lambda r: r['tier'] >= 1, B)
print('\nregion counts (delta=1, L*F0 >= 3) by t and L: survivors / tier>=1')
reg = defaultdict(lambda: [0, 0])
for r in rows:
    if r['delta'] == 1 and r['LF0'] >= 3 - e:
        reg[(r['case'], r['t'], r['L'])][0] += 1; reg[(r['case'], r['t'], r['L'])][1] += r['tier'] >= 1
for c in 'BA':
    for L in range(2, 8):
        print('  %s d1 L%d: ' % (c, L) + '   '.join('t%d %d/%d' % (t, reg[(c, t, L)][1], reg[(c, t, L)][0]) for t in (10, 11, 12, 13) if reg[(c, t, L)][0]))
print('\ncase B t=13: LLL nodes of rechecked survivors (settle method lll); counts above thresholds, by L')
th = (125000, 333000, 1000000, 2500000, 6700000)
for L in (2, 3, 4, 5):
    v = [r['settle_bb'] for r in B if r['t'] == 13 and r['tier'] >= 1 and r['L'] == L and r['settle_method'] == 'lll']
    print('  L%d n=%4d  ' % (L, len(v)) + '  '.join('>%s: %d' % (format(x, ','), sum(y > x for y in v)) for x in th))
hard = [json.loads(l) for l in open(os.path.join(DATA, 'hard_survivors.jsonl'))]
print('\ncase A hard survivors: Astra walk size (cand_prefixes, else probe max-cap prefixes)')
for t in (12, 13):
    for L in (2, 3, 4, 5):
        v = [(r['cand_prefixes'] or r['probe_prefixes_max_cap']) for r in hard if r['case'] == 'A' and r['t'] == t and r['L'] == L and (r['cand_prefixes'] or r['probe_prefixes_max_cap'])]
        if v: print('  A%d d1 L%d n=%3d  median %5d  p90 %6d  max %6d  >2,000: %2d  >20,000: %d' % (t, L, len(v), st.median(v), sorted(v)[int(.9*(len(v)-1))], max(v), sum(x > 2000 for x in v), sum(x > 20000 for x in v)))
print('\nsurvivors per t by case/delta, and growth')
tot = defaultdict(int)
for r in rows: tot[(r['case'], r['delta'], r['t'])] += 1
for cd in (('B', 1), ('B', 0), ('A', 1), ('A', 0)):
    print('  %s d%d: ' % cd + '  '.join('t%d %d' % (t, tot[(cd[0], cd[1], t)]) for t in range(9, 14)))
