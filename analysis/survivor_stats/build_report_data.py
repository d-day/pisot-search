#!/usr/bin/env python3
"""Aggregate data/survivors.csv.gz + data/cells.csv into data/report_data.json
(the compact numbers the HTML report embeds). Usage: python build_report_data.py"""
import csv, gzip, json, math, os, statistics as st
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
D = os.path.join(HERE, 'data')
R = list(csv.DictReader(gzip.open(os.path.join(D, 'survivors.csv.gz'), 'rt', encoding='utf-8')))
C = list(csv.DictReader(open(os.path.join(D, 'cells.csv'), encoding='utf-8')))
num = lambda x: None if x in ('', None) else float(x)
ck = lambda r: f"{r['case']}{r['t']}d{r['delta']}L{r['L']}"

cells = []
for c in C:
    cells.append({'k': ck(c), 'c': c['case'], 't': int(c['t']), 'dl': int(c['delta']), 'L': int(c['L']),
                  'd': int(c['d']), 'cert': c['row_certified'] == 'True', 'rec': int(c['records']),
                  'Q': num(c['Q_count']), 's': int(c['survivors']), 't1': int(c['T1 recheck 2M']),
                  't2': int(c['T2 recheck 20M']), 't3': int(c['T3 astra_candidates']),
                  'cl': num(c['cloop_nodes_max']), 'el': num(c['elapsed_s'])})

by = defaultdict(list)
for r in R:
    by[ck(r)].append(r)

# q1 profile per cell with survivors: [q1, total, hard(tier>=1), T3]
q1prof = {}
for k, rs in by.items():
    tab = defaultdict(lambda: [0, 0, 0])
    for r in rs:
        x = tab[int(r['q1'])]; x[0] += 1; x[1] += r['tier'] != '0'; x[2] += r['tier'] == '3'
    q1prof[k] = [[q, *v] for q, v in sorted(tab.items())]

# pooled by offset of q1 from the cell's top q1 (cells that have any hard survivor)
pool = defaultdict(lambda: [0, 0, 0, []])
for k, rs in by.items():
    if not any(r['tier'] != '0' for r in rs):
        continue
    top = max(int(r['q1']) for r in rs)
    for r in rs:
        p = pool[top - int(r['q1'])]
        p[0] += 1; p[1] += r['tier'] != '0'; p[2] += r['tier'] == '3'; p[3].append(float(r['amgm_ratio']))
pooled = [[o, n, h, t3, round(st.median(a), 4)] for o, (n, h, t3, a) in sorted(pool.items())]

# q1 x q2 grids for the four cells with the most hard survivors
grids = {}
hard_cells = sorted(by, key=lambda k: -sum(r['tier'] != '0' for r in by[k]))[:4]
for k in hard_cells:
    g = defaultdict(lambda: [0, 0])
    lo = {}
    for r in by[k]:
        q = r['Q'].split()
        lo[int(q[1])] = min(lo.get(int(q[1]), 10**9), int(q[2]))
    for r in by[k]:  # q2 as offset above the lowest q2 in the same q1 column
        q = r['Q'].split()
        x = g[(int(q[1]), int(q[2]) - lo[int(q[1])])]; x[0] += 1; x[1] += r['tier'] != '0'
    grids[k] = [[a, b, n, h] for (a, b), (n, h) in sorted(g.items())]

# hard survivors (tier >= 1): compact list
hard = []
for r in R:
    if r['tier'] == '0':
        continue
    q = r['Q'].split()
    top = max(int(x['q1']) for x in by[ck(r)])
    hard.append({'k': ck(r), 'tier': int(r['tier']), 'q1off': top - int(r['q1']), 'q0': int(r['q_last']),
                 'ratio': round(float(r['amgm_ratio']), 4), 'sn': num(r['settle_bb_nodes']),
                 'ss': num(r['settle_sec']), 'cl': num(r['cloop_nodes']), 'cs': num(r['cloop_sec']),
                 'pref': num(r['cand_prefixes']) or num(r['settle_astra_prefixes'])})

def quant(v):
    v = sorted(v)
    q = lambda p: v[min(len(v) - 1, int(p * (len(v) - 1) + .5))]
    return {'n': len(v), 'min': v[0], 'p10': q(.1), 'med': q(.5), 'p90': q(.9), 'max': v[-1]}

ratio_by_tier = {t: quant([float(r['amgm_ratio']) for r in R if r['tier'] == t]) for t in '0123'}
qlast = {t: Counter(int(r['q_last']) for r in R if r['tier'] == t).most_common(8) for t in '0123'}
by_t = {}
for r in R:
    x = by_t.setdefault(r['t'], [0, 0, 0, 0]); x[int(r['tier'])] += 1

out = {'cells': cells, 'q1prof': q1prof, 'pooled': pooled, 'grids': grids, 'hard': hard,
       'ratio_by_tier': ratio_by_tier, 'qlast': qlast, 'by_t': by_t, 'total': len(R)}
json.dump(out, open(os.path.join(D, 'report_data.json'), 'w'), separators=(',', ':'))
print(len(json.dumps(out)), 'bytes;', 'hard cells', hard_cells)
print('pooled', pooled)
print('ratio', ratio_by_tier)
print('qlast', qlast)
