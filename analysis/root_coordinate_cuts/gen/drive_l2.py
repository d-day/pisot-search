"""python drive_l2.py LIB OUTDIR nproc t MAXNODES L [L ...]
Level 2: for every (case, L, mask, class, A_1) that survives the root passes (drive2, fallback, push), decide
every admissible A_2 (certify2.a2_range) with rootgen.Search2.  Output per cell:
OUTDIR/l2_t<T>_<case>_L<L>_m<mask>_c<cls>_<A1>.jsonl (certificates + splits) and .res.json
(excluded A_2, surviving A_2).  A float search: only the certificates it writes mean anything."""
import sys, json, os, glob, time
sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool
def job(a):
    T, case, L, mask, cls, A1, outdir, groups, mx = a
    import rootgen as R, certify2 as C
    name = 'l2_t%d_%s_L%d_m%d_c%d%d_%d' % (T, case, L, mask, cls[0], cls[1], A1)
    outdir = os.environ.get('T14CUTS_L2OUT', outdir)      # optional: write somewhere else (trial runs)
    os.makedirs(outdir, exist_ok=True)
    resfile = os.path.join(outdir, name + '.res.json')
    if os.path.exists(resfile):
        return json.load(open(resfile))
    t0 = time.time(); err = None
    bmin, bmax = C.a2_range(T, L, A1)
    exc, surv = [], {}
    with open(os.path.join(outdir, name + '.jsonl'), 'w') as fh:
        s = R.Search2(T, case, L, mask, cls, A1, out=fh, maxnodes=mx, groups=groups)
        try:
            exc, surv = s.decide2(bmin, bmax)
        except Exception as ex:
            err = repr(ex)[:300]
    res = dict(t=T, case=case, L=L, mask=mask, cls=list(cls), A1=A1, groups=list(groups), bmin=bmin, bmax=bmax,
               excluded=sorted(exc), survivors=sorted(int(b) for b in surv), err=err, solves=s.nsolve, records=len(s.records),
               wit={str(b): {k: w[k] for k in ('s', 'slop', 'status')} for b, w in surv.items() if w}, sec=round(time.time() - t0, 1))
    json.dump(res, open(resfile + '.tmp', 'w')); os.replace(resfile + '.tmp', resfile)
    return res
if __name__ == '__main__':
    outdir, nproc, T, mx = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    Ls = [int(x) for x in sys.argv[6:]]
    surv = {}
    for f in glob.glob(os.path.join(outdir, 'root_t%d_*.res.json' % T)):
        r = json.load(open(f))
        if r['L'] not in Ls: continue
        for a in r['survivors']: surv[(r['case'], r['L'], r['mask'], tuple(r['cls']), int(a))] = tuple(r['groups'])
    fbs = [json.load(open(f)) for f in glob.glob(os.path.join(outdir, 'fb_t%d_*.res.json' % T))]
    won = {(r['case'], r['L'], r['mask'], tuple(r['cls']), r['A1']) for r in fbs if r.get('won') is not None}
    for r in fbs:                               # several retry files can exist for one class; one success is enough
        if r['L'] not in Ls: continue
        k = (r['case'], r['L'], r['mask'], tuple(r['cls']), r['A1'])
        if k in won: surv.pop(k, None)
        else: surv.setdefault(k, ('c5', 'c7'))      # an A_1 of a stopped or crashed root job that its own retry left alive
    only = os.environ.get('T14CUTS_ONLY')            # optional filter "case:mask:A1", for tests
    jobs = [(T,) + k + (outdir, g, mx) for k, g in sorted(surv.items(), key=lambda kv: (-kv[0][1], kv[0]))
            if not only or only == '%s:%d:%d' % (k[0], k[2], k[4])]
    print('level-2 jobs', len(jobs), flush=True)
    tot = [0, 0, 0]
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            n = r['bmax'] - r['bmin'] + 1
            tot[0] += n; tot[1] += len(r['excluded']); tot[2] += 1
            print('%s L=%d mask=%d cls=%s A1=%d: A_2 %d..%d (%d): excluded %d, survive %s, solves %d, records %d, %.0fs %s' % (
                r['case'], r['L'], r['mask'], r['cls'], r['A1'], r['bmin'], r['bmax'], n, len(r['excluded']), r['survivors'],
                r['solves'], r['records'], r['sec'], r['err'] or ''), flush=True)
    print('DONE level 2: %d jobs, A_2 values %d, excluded %d' % (tot[2], tot[0], tot[1]), flush=True)
