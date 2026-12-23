"""python push.py LIB OUTDIR nproc t LMIN MAXNODES "set1;set2;..."
Third pass: every (case, L >= LMIN, mask, class, A_1) that still survives drive2.py and fallback.py is retried
with the given sets of auxiliary polynomials (comma lists, tried in order) and a larger node budget.
A success is an ordinary certificate tree, written as OUTDIR/fb_..._x.jsonl (picked up by collect.py and
recheck.py); nothing here is a proof by itself.
Environment: T14CUTS_SUFFIX (default x) names a separate pass, so that two passes with different sets can run
at the same time; T14CUTS_LMAX limits the cells to L <= LMAX."""
import sys, json, os, glob, time
sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool
def job(a):
    T, case, L, mask, cls, A1, outdir, gsets, mx = a
    import rootgen as R
    name = 'fb_t%d_%s_L%d_m%d_c%d%d_%d_%s' % (T, case, L, mask, cls[0], cls[1], A1, os.environ.get('T14CUTS_SUFFIX', 'x'))
    resfile = os.path.join(outdir, name + '.res.json')
    old = json.load(open(resfile)) if os.path.exists(resfile) else None
    if old and old['won'] is not None:
        return old
    done = [tuple(x[0]) for x in old['log']] if old else []
    log = list(old['log']) if old else []
    t0 = time.time(); won = None
    for gs in gsets:
        if tuple(gs) in done: continue
        tmp = os.path.join(outdir, name + '.tmp')
        with open(tmp, 'w') as fh:
            s = R.Search(T, case, L, mask, cls, out=fh, maxnodes=mx, groups=gs)
            try:
                exc, surv = s.decide(A1, A1); r = 'excluded' if exc else 'survives'
            except Exception as ex:
                r = 'error %r' % (ex,)
        log.append([list(gs), r, s.nsolve, round(time.time() - t0, 1)])
        if r == 'excluded':
            os.replace(tmp, os.path.join(outdir, name + '.jsonl')); won = list(gs); break
        os.remove(tmp)
    res = dict(case=case, L=L, mask=mask, cls=list(cls), A1=A1, won=won, log=log, sec=round(time.time() - t0, 1) + (old['sec'] if old else 0))
    json.dump(res, open(resfile + '.tmp', 'w')); os.replace(resfile + '.tmp', resfile)
    return res
if __name__ == '__main__':
    outdir, nproc, T, lmin, mx = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6])
    gsets = [tuple(g for g in part.split(',') if g and g != '-') for part in sys.argv[7].split(';')]
    surv = set()
    for f in glob.glob(os.path.join(outdir, 'root_t%d_*.res.json' % T)):
        r = json.load(open(f))
        if r['L'] < lmin: continue
        for a in r['survivors']: surv.add((r['case'], r['L'], r['mask'], tuple(r['cls']), int(a)))
        if r.get('err'):
            for a in range(r['lo'], r['hi'] + 1): surv.add((r['case'], r['L'], r['mask'], tuple(r['cls']), a))
    for f in glob.glob(os.path.join(outdir, 'fb_t%d_*.res.json' % T)):
        r = json.load(open(f))
        if r['won'] is not None: surv.discard((r['case'], r['L'], r['mask'], tuple(r['cls']), r['A1']))
    lmax = int(os.environ.get('T14CUTS_LMAX', '99'))        # optional: only cells with LMIN <= L <= LMAX
    jobs = [(T,) + k + (outdir, gsets, mx) for k in sorted(surv, key=lambda k: (-k[1], k[0], k[2], k[4])) if k[1] <= lmax]
    print('push jobs', len(jobs), 'sets', gsets, 'maxnodes', mx, flush=True)
    won = 0
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            won += r['won'] is not None
            print('%s L=%d mask=%d cls=%s A1=%d: %s %s %.0fs' % (r['case'], r['L'], r['mask'], r['cls'], r['A1'],
                  'EXCLUDED with %s' % r['won'] if r['won'] is not None else 'not excluded', [(','.join(x[0]), x[1][:9], x[2]) for x in r['log']], r['sec']), flush=True)
    print('DONE push: %d of %d excluded' % (won, len(jobs)), flush=True)
