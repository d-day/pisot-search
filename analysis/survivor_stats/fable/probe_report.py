"""Tables from the probe outputs (stdlib only)."""
import json, math, statistics as st, sys
from collections import defaultdict
from fractions import Fraction
def load(f): return [json.loads(l) for l in open(f)]
def s_of(r):
    k = 3 if r['case'] == 'A' else 2
    return float(Fraction(r['L'] * (4*r['t'] + 2*r['delta'] - 2*k - r['L']), 2) + r['q1'])
def q(v, p): v = sorted(v); return v[min(len(v)-1, int(p*(len(v)-1)+0.5))]
B = load('probe_B_lll300k.jsonl')
print('== case B: LLL-only B&B nodes (budget 300k) by column; rows are stratified samples, T0 and hard listed apart ==')
g = defaultdict(list)
for r in B: g[(r['t'], r['delta'], r['L'], s_of(r), r['tier'] >= 1)].append(r)
for k in sorted(g):
    v = g[k]; n = [r['lll_nodes'] for r in v]
    print('B%d d%d L%d s=%-4s LF0=%.2f %s n=%3d (col %6d) nodes p10 %7d med %7d p90 %7d  >50k %3d >300k %3d  lat_vol med %.1e  box med %.1e' % (
        k[0], k[1], k[2], k[3], 2*k[3]/k[2], 'HARD' if k[4] else 'T0  ', len(v), v[0]['n_col'], q(n,.1), q(n,.5), q(n,.9),
        sum(x > 50000 for x in n), sum(r['lll_status'] != 'EMPTY' for r in v), st.median(r['lat_vol'] for r in v), st.median(r['lll_box'] for r in v)))
# correlations of log nodes with features, case B d1 t13, completed runs only
print('\n== correlations with log10(LLL nodes), case B delta 1 t=13 sample (budget-exceeded rows set to 300k) ==')
X = [r for r in B if r['t'] == 13 and r['delta'] == 1]
def corr(a, b):
    ma, mb = st.mean(a), st.mean(b)
    return sum((x-ma)*(y-mb) for x, y in zip(a, b)) / math.sqrt(sum((x-ma)**2 for x in a) * sum((y-mb)**2 for y in b))
ln = [math.log10(r['lll_nodes'] + 1) for r in X]
for name, f in (('F0', lambda r: r['F0']), ('L*F0', lambda r: r['L']*r['F0']), ('log lat_vol', lambda r: math.log10(r['lat_vol'])),
                ('log lll_box', lambda r: math.log10(max(1, r['lll_box']))), ('LB/F0', lambda r: r['LB']/r['F0']), ('|Q0|', lambda r: abs(r['q0'])), ('L', lambda r: r['L'])):
    print('  %-12s r = %+.2f' % (name, corr([f(r) for r in X], ln)))
for L in (3, 4, 5):
    Y = [r for r in X if r['L'] == L]; ly = [math.log10(r['lll_nodes'] + 1) for r in Y]
    print('  within L=%d (n=%d): F0 %+.2f  log lat_vol %+.2f  log box %+.2f  LB/F0 %+.2f' % (L, len(Y), corr([r['F0'] for r in Y], ly),
          corr([math.log10(r['lat_vol']) for r in Y], ly), corr([math.log10(max(1, r['lll_box'])) for r in Y], ly), corr([r['LB']/r['F0'] for r in Y], ly)))
W = load('probe_B_walk2k.jsonl')
print('\n== case B: Astra walk (cap 2,000) by column ==')
g = defaultdict(list)
for r in W: g[(r['t'], r['delta'], r['L'], s_of(r))].append(r)
for k in sorted(g):
    v = g[k]; p = [r['walk_prefixes'] for r in v]
    print('B%d d%d L%d s=%-4s LF0=%.2f n=%2d  empty %2d  cands %2d  cut at cap %2d  prefixes med %5d  sec med %.2f max %.1f' % (k[0], k[1], k[2], k[3], 2*k[3]/k[2], len(v),
          sum(r['walk_unres'] == 0 for r in v), sum(r['walk_unres'] > 0 and r['walk_complete'] for r in v), sum(not r['walk_complete'] for r in v), q(p, .5), q([r['walk_sec'] for r in v], .5), max(r['walk_sec'] for r in v)))
A1 = load('probe_A_lll300k_walk2k.jsonl'); A2 = load('probe_A_walk3k.jsonl')
print('\n== case A: LLL-only nodes (budget 300k), subsample of %d ==' % len(A1))
g = defaultdict(list)
for r in A1: g[(r['t'], r['delta'], r['L'], r['tier'])].append(r)
for k in sorted(g):
    v = g[k]; n = [r['lll_nodes'] for r in v]
    print('A%d d%d L%d tier %d n=%3d  LLL <=50k %3d  50k-300k %3d  >300k %3d   walk: empty %3d cands %3d cut %3d' % (k[0], k[1], k[2], k[3], len(v), sum(x <= 50000 for x in n),
          sum(50000 < x <= 300000 for x in n), sum(x > 300000 for x in n), sum(r['walk_unres'] == 0 for r in v), sum(r['walk_unres'] > 0 and r['walk_complete'] for r in v), sum(not r['walk_complete'] for r in v)))
print('\n== case A: Astra walk outcome by column (both A files; cap 2,000 or 3,000) ==')
g = defaultdict(list)
for r in A1 + A2: g[(r['t'], r['delta'], r['L'], s_of(r))].append(r)
for k in sorted(g):
    v = g[k]; p = [r['walk_prefixes'] for r in v]
    tiers = [sum(r['tier'] == i for r in v) for i in range(4)]
    e = [r for r in v if r['walk_unres'] == 0]; c = [r for r in v if r['walk_unres'] > 0 and r['walk_complete']]; cut = [r for r in v if not r['walk_complete']]
    print('A%d d%d L%d s=%-4s LF0=%.2f n=%3d tiers %-14s walk empty %3d (tiers %s)  cands %3d (tiers %s)  cut %2d  prefixes med %4d p90 %5d' % (k[0], k[1], k[2], k[3], 2*k[3]/k[2], len(v), tiers,
          len(e), [sum(r['tier'] == i for r in e) for i in range(4)], len(c), [sum(r['tier'] == i for r in c) for i in range(4)], len(cut), q(p, .5), q(p, .9)))
allA = A1 + A2
e = [r for r in allA if r['walk_unres'] == 0]; c = [r for r in allA if r['walk_unres'] > 0 and r['walk_complete']]; cut = [r for r in allA if not r['walk_complete']]
for name, v in (('walk empty', e), ('walk complete with candidates', c), ('walk cut at cap', cut)):
    print('  %-30s n=%3d  tiers %s' % (name, len(v), [sum(r['tier'] == i for r in v) for i in range(4)]))
