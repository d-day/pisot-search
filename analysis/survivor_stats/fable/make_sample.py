"""Stratified sample for probe_worker.py: per (cell, q1 column), up to n0 tier-0 and nh tier>=1 survivors (seeded)."""
import sys, json, random; sys.path.insert(0, __import__('os').path.dirname(__file__))
from load import *
from collections import defaultdict
random.seed(20261222)
rows = load()
plan = {('B',13,1,4):(20,20), ('B',13,1,3):(20,20), ('B',13,1,5):(15,8), ('B',13,1,6):(10,0), ('B',13,1,2):(20,20),
        ('B',13,0,4):(10,0), ('B',13,0,5):(10,0), ('B',12,1,3):(10,13), ('B',12,1,4):(10,0),
        ('A',13,1,2):(40,40), ('A',13,1,3):(40,40), ('A',13,1,4):(40,40), ('A',13,1,5):(30,10), ('A',12,1,3):(20,5), ('A',12,1,2):(5,5),
        ('A',13,0,5):(15,0)}
g = defaultdict(list)
for r in rows:
    if cell(r) in plan: g[(cell(r), r['q1'], r['tier'] >= 1)].append(r)
out = {'A': [], 'B': []}
for (c, q1, h), rs in sorted(g.items()):
    n = plan[c][1 if h else 0]
    for r in (rs if len(rs) <= n else random.sample(rs, n)):
        out[c[0]].append(dict(case=r['case'], t=r['t'], delta=r['delta'], L=r['L'], Q=list(r['Q']), q1=r['q1'], q0=r['q0'],
                              tier=r['tier'], F0=r['F0'], LB=r['LB'], n_col=len(rs)))
for k, v in out.items():
    random.shuffle(v)
    with open(sys.argv[1] + '/sample_%s.jsonl' % k, 'w') as f:
        for r in v: f.write(json.dumps(r) + '\n')
    print(k, len(v))
