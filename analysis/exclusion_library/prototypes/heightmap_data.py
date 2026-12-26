"""Measured search work per grid cell, from the committed ledger (prototype for the tilted height-map).

Reads muse-resume/pipeline/q_search_results.jsonl plus the per-cell files in muse-resume/pipeline/ledger/.
A cell is (t, L); its height is the sum of `nodes_total` over its four squares.
`cached` marks cells where some square was answered from a cache and so has no node count (the height is "at least").
"""
import glob
import gzip
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'muse-resume', 'pipeline'))


def _nodes(rec):
    m = re.search(r'nodes_total=(\d+)', rec.get('stderr') or '')
    return int(m.group(1)) if m else None


def records():
    recs = {}
    with open(os.path.join(PIPE, 'q_search_results.jsonl'), encoding='utf-8') as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                recs[(r['case'], r['t'], r['delta'], r['L'])] = r
    for path in sorted(glob.glob(os.path.join(PIPE, 'ledger', '*', '*.json.gz'))):
        r = json.load(gzip.open(path))
        recs.setdefault((r['case'], r['t'], r['delta'], r['L']), r)
    return recs


def cells():
    out = {}
    for (case, t, delta, L), r in records().items():
        n = _nodes(r)
        c = out.setdefault((t, L), {'t': t, 'L': L, 'nodes': 0, 'squares': 0, 'cached': False})
        c['squares'] += 1
        if n is None:
            c['cached'] = True
        else:
            c['nodes'] += n
    return out


def squares():
    """{(t, L, 'A0'|'A1'|'B0'|'B1'): {'nodes': n, 'cached': bool}}: one entry per square, the case letter plus delta."""
    out = {}
    for (case, t, delta, L), r in records().items():
        n = _nodes(r)
        out[(t, L, f'{case}{delta}')] = {'nodes': n or 0, 'cached': n is None}
    return out


if __name__ == '__main__':
    cs = cells()
    for t in range(8, 14):
        row = {L: cs[(t, L)]['nodes'] for L in range(2, 16) if (t, L) in cs}
        tot = sum(row.values())
        s36 = sum(v for L, v in row.items() if 3 <= L <= 6)
        s47 = sum(v for L, v in row.items() if 4 <= L <= 8)
        top = sorted(row, key=row.get, reverse=True)[:3]
        print(f't={t} total={tot:.2e} share L3-6={100*s36/tot:.0f}% L4-8={100*s47/tot:.0f}% top3 L={top} cached={[L for L in row if cs[(t,L)]["cached"]]}')
