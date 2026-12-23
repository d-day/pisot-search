import sys, json, collections
sys.path.insert(0, sys.argv[1])
import leaf
c = collections.Counter()
for line in open(sys.argv[2]):
    r = json.loads(line)
    o = leaf.leaf(r['case'], r['delta'], r['t'], r['L'], r['Q'])
    key = (r['case']+str(r['delta']), r['t'], r['L'])
    c[key + ('hard',)] += 1
    if o and o['new'] >= -1e-9 and o['old'] >= -1e-9: c[key + ('pass identity',)] += 1
for k in sorted(c): print(k, c[k])
# by LLL status in the main results file
c = collections.Counter()
for line in open(sys.argv[3]):
    try: r = json.loads(line)
    except Exception: continue
    if r['t'] < 12: continue
    for s in r['survivors']:
        o = leaf.leaf(r['case'], r['delta'], r['t'], r['L'], s['Q'])
        st = s.get('lll_status')
        c[(r['t'], r['case']+str(r['delta']), st, 'stored')] += 1
        if o and o['new'] >= -1e-9 and o['old'] >= -1e-9: c[(r['t'], r['case']+str(r['delta']), st, 'pass identity')] += 1
for k in sorted(c, key=str): print(k, c[k])
