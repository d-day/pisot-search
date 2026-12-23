"""Case B: walk-first vs LLL-first on the 200 survivors probed both ways (laptop seconds; stratified sample, not population-weighted)."""
import json
W = {tuple(r['Q']): r for r in map(json.loads, open('probe_B_walk2k.jsonl'))}
L = {tuple(r['Q']): r for r in map(json.loads, open('probe_B_lll300k.jsonl'))}
both = [(W[k], L[k]) for k in W if k in L]
print('n =', len(both))
def show(name, sel):
    v = [(w, l) for w, l in both if sel(w)]
    if not v: return
    cut = [(w, l) for w, l in v if not w['walk_complete']]
    lll_fail = [(w, l) for w, l in v if l['lll_status'] != 'EMPTY']
    wf = sum(w['walk_sec'] + (l['lll_sec'] if not w['walk_complete'] else 0) for w, l in v)
    lf = sum(l['lll_sec'] + (w['walk_sec'] if l['lll_status'] != 'EMPTY' else 0) for w, l in v)
    print('%-34s n=%3d  walk cut at 2,000: %3d  LLL >300k: %3d  (both: %2d)   walk-first %.0f s   LLL-first %.0f s' % (name, len(v), len(cut), len(lll_fail),
          sum(1 for w, l in cut if l['lll_status'] != 'EMPTY'), wf, lf))
show('all', lambda w: True)
show('L*F0 < 3', lambda w: w['L'] * w['F0'] < 3 - 1e-9)
show('L*F0 >= 3', lambda w: w['L'] * w['F0'] >= 3 - 1e-9)
show('L*F0 >= 3, L >= 4', lambda w: w['L'] * w['F0'] >= 3 - 1e-9 and w['L'] >= 4)
show('L*F0 >= 3, L <= 3', lambda w: w['L'] * w['F0'] >= 3 - 1e-9 and w['L'] <= 3)
show('L*F0 >= 3, L <= 3, |Q0| = 1', lambda w: w['L'] * w['F0'] >= 3 - 1e-9 and w['L'] <= 3 and abs(w['q0']) == 1)
show('L*F0 >= 3, L <= 3, |Q0| > 1', lambda w: w['L'] * w['F0'] >= 3 - 1e-9 and w['L'] <= 3 and abs(w['q0']) > 1)
show('L*F0 >= 3, |Q0| = 1 (any L)', lambda w: w['L'] * w['F0'] >= 3 - 1e-9 and abs(w['q0']) == 1)
show('L*F0 >= 3, |Q0| > 1 (any L)', lambda w: w['L'] * w['F0'] >= 3 - 1e-9 and abs(w['q0']) > 1)
