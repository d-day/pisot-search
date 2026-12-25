"""Soundness test of the LEAF test on real Pisot units (any trace):
   python leaf_unit_test.py LIB units.json [groups] [nproc]
The leaf search is run at every real unit's own (t, case, L, Q) with the unit's own trace; it must NOT
return 'killed'.  A single kill of a real unit invalidates the inequality."""
import sys, json, time
sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool

def job(a):
    u, GR = a
    import leafgen as G, certify2 as C
    C.TRACE_K = u['k']
    s = G.LeafSearch(u['t'], u['case'], u['L'], u['Q'], groups=GR)
    try:
        r = s.run()
    except Exception as ex:
        r = 'exception: %r' % (ex,)
    return (r, u['P'], u['case'], u['L'], u['t'], u['k'], s.nsolve)

if __name__ == '__main__':
    units = json.load(open(sys.argv[2]))
    GR = tuple(g for g in sys.argv[3].split(',') if g and g != '-') if len(sys.argv) > 3 else ()
    nproc = int(sys.argv[4]) if len(sys.argv) > 4 else 4
    t0 = time.time(); cnt = {}; bad = []
    with Pool(nproc, maxtasksperchild=50) as p:
        for r in p.imap_unordered(job, [(u, GR) for u in units if u['t'] >= 1], chunksize=4):
            k = r[0].split(':')[0]
            cnt[k] = cnt.get(k, 0) + 1
            if k != 'survives':
                bad.append(r); print('NOT survives:', r, flush=True)
    print('leaf unit test, groups %s: %d units, %s, REAL UNITS KILLED %d, %.0fs' % (GR, sum(cnt.values()), cnt, cnt.get('killed', 0), time.time() - t0), flush=True)
