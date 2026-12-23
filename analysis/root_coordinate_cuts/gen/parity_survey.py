"""python parity_survey.py LIB OUTDIR nproc t L MAXNODES [groups]
Float survey, proves nothing.  For every (case, L, mask, class, A_1) that survives the root passes, collect
ALL surviving patterns (not only the first) and classify them by the parities of the numbers of free roots
in (0,1), (1,2), (2,3), (3,4).  If all four are even, U(0..4) can be (1,1,1,1,1) up to sign: no congruence
between the values of U at the five sites can raise a bound there (DERIVATION2 section 14)."""
import sys, json, os, glob, time
sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool
def job(a):
    T, case, L, mask, cls, A1, groups, mx = a
    import rootgen as R, certify2 as C
    s = R.Search(T, case, L, mask, cls, maxnodes=mx, groups=groups); s.collect = []
    t0 = time.time(); err = None
    try:
        for key in C.initial_keys(T, mask): s.node(key, A1, A1)
    except Exception as ex:
        err = repr(ex)[:80]
    par = {}
    for w in s.collect:
        cuts, counts = list(w['key'][1]), list(w['key'][2])
        if not all(x in cuts for x in ('s1', 's2', 's3')): p = '?'
        else:
            ix = [cuts.index(x) for x in ('s1', 's2', 's3')]
            seg = [sum(counts[:ix[0] + 1]), sum(counts[ix[0] + 1:ix[1] + 1]), sum(counts[ix[1] + 1:ix[2] + 1]), sum(counts[ix[2] + 1:])]
            p = ''.join(str(x % 2) for x in seg)
        res3 = ','.join('%s=%s' % kv for kv in w['key'][0] if kv[0] in C.M3PAIRS)
        par[(p, res3)] = par.get((p, res3), 0) + 1
    return dict(case=case, L=L, mask=mask, cls=list(cls), A1=A1, n=len(s.collect), par=sorted(par.items()), err=err, sec=round(time.time() - t0), solves=s.nsolve)
if __name__ == '__main__':
    outdir, nproc, T, Lw, mx = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6])
    groups = tuple(g for g in (sys.argv[7] if len(sys.argv) > 7 else 'c5,c7').split(',') if g and g != '-')
    surv = set()
    for f in glob.glob(os.path.join(outdir, 'root_t%d_*.res.json' % T)):
        r = json.load(open(f))
        if r['L'] != Lw: continue
        for a in r['survivors']: surv.add((r['case'], r['L'], r['mask'], tuple(r['cls']), int(a)))
    for f in glob.glob(os.path.join(outdir, 'fb_t%d_*.res.json' % T)):
        r = json.load(open(f))
        if r['won'] is not None: surv.discard((r['case'], r['L'], r['mask'], tuple(r['cls']), r['A1']))
    jobs = [(T,) + k + (groups, mx) for k in sorted(surv)]
    print('survey jobs', len(jobs), 'residue splits', bool(os.environ.get('T14CUTS_M3')), flush=True)
    tot = {}
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            alleven = sum(c for (pp, r3), c in r['par'] if pp == '0000')
            for (pp, r3), c in r['par']: tot[pp] = tot.get(pp, 0) + c
            print('%s L=%d mask=%d cls=%s A1=%d: surviving patterns %d, with all four counts even %d; by parity %s %s %ds' % (
                r['case'], r['L'], r['mask'], r['cls'], r['A1'], r['n'], alleven, r['par'], r['err'] or '', r['sec']), flush=True)
    print('TOTAL surviving patterns by parity of the four interval counts:', sorted(tot.items()), flush=True)
