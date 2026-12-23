"""Shared loader for the survivor dataset (stdlib only)."""
import csv, gzip, os, pickle
from fractions import Fraction
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, '..', 'data')

def ceiling(case, t, delta, L, k=2):
    return Fraction(4*t + 2*delta - 2*(k + (1 if case == 'A' else 0)) - L, 2)

def load():
    pk = os.path.join(HERE, '_cache.pkl')
    if os.path.exists(pk):
        return pickle.load(open(pk, 'rb'))
    rows = []
    for r in csv.DictReader(gzip.open(os.path.join(DATA, 'survivors.csv.gz'), 'rt')):
        Q = tuple(int(x) for x in r['Q'].split())
        t = int(r['t']); L = int(r['L']); dl = int(r['delta'])
        def num(k, f=float):
            return f(r[k]) if r[k] not in ('', 'None') else None
        rows.append(dict(case=r['case'], t=t, delta=dl, L=L, d=int(r['d']), Q=Q,
                         q1=Q[1], q2=Q[2], q0=Q[-1], F0=float(r['F0']), LB=float(r['LB']),
                         tier=int(r['tier']), inline_status=r['inline_status'],
                         inline_method=r['inline_method'], inline_nodes=num('inline_nodes'),
                         settle_method=r['settle_method'], settle_bb=num('settle_bb_nodes'),
                         settle_budget=num('settle_budget'),
                         hard_lll=num('hard_set_lll_nodes'), hard_status=r['hard_set_status'],
                         probe_unres=num('probe_unresolved_max_cap'), probe_pref=num('probe_prefixes_max_cap'),
                         cand_pref=num('cand_prefixes'), cand_n=num('cand_candidates'),
                         cloop=num('cloop_nodes'), cloop_budget=num('cloop_budget')))
    pickle.dump(rows, open(pk, 'wb'))
    return rows

def cell(r):
    return (r['case'], r['t'], r['delta'], r['L'])
