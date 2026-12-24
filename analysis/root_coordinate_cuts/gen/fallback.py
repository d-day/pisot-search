"""python fallback.py LIB OUTDIR nproc [t]
Second pass over the survivors of drive2.py.  A survivor of the search is not a proof of anything: the
search can stop on a numerically undecided cell.  Every surviving (case, L, mask, class, A_1) is retried
with smaller and larger sets of auxiliary polynomials; any success is a normal certificate tree (the
checker accepts trees built with different sets).  Results: OUTDIR/fb_*.jsonl and fb_*.res.json."""
import sys, json, os, glob, time
sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool
GSETS = [(), ('c5',), ('c7',), ('c5', 'c7'), ('c5', 'c7', 'c9'), ('c5', 'c7', 'c8', 'c12'),
         ('c5', 'c7', 'c11'), ('c5', 'c7', 'c14', 'c18')]      # the last two were added after the first t = 14 pass
QUICK = int(os.environ.get('T14CUTS_FBQUICK', '0'))      # quick sweep: node limit per set, sets () and (c5,c7) only;
                                                           # a survivor of the quick sweep leaves no result file, so the full pass retries it
def job(a):
    T, case, L, mask, cls, A1, outdir, tried = a
    import rootgen as R
    name = 'fb_t%d_%s_L%d_m%d_c%d%d_%d' % (T, case, L, mask, cls[0], cls[1], A1)
    resfile = os.path.join(outdir, name + '.res.json')
    if os.path.exists(resfile):
        return json.load(open(resfile))
    t0 = time.time(); won = None; log = []
    for gs in ([(), ('c5', 'c7')] if QUICK else GSETS):
        if list(gs) == list(tried):
            continue
        tmp = os.path.join(outdir, name + '.tmp')
        with open(tmp, 'w') as fh:
            s = R.Search(T, case, L, mask, cls, out=fh, maxnodes=QUICK or 60000, groups=gs)
            try:
                exc, surv = s.decide(A1, A1); r = 'excluded' if exc else 'survives'
            except Exception as ex:
                r = 'error %r' % (ex,)
        log.append([list(gs), r, s.nsolve])
        if r == 'excluded':
            os.replace(tmp, os.path.join(outdir, name + '.jsonl')); won = list(gs); break
        os.remove(tmp)
    res = dict(case=case, L=L, mask=mask, cls=list(cls), A1=A1, won=won, log=log, sec=round(time.time() - t0, 1))
    if QUICK and won is None:
        return res
    json.dump(res, open(resfile + '.tmp', 'w')); os.replace(resfile + '.tmp', resfile)
    return res
if __name__ == '__main__':
    outdir, nproc = sys.argv[2], int(sys.argv[3]); T = int(sys.argv[4]) if len(sys.argv) > 4 else 14
    jobs = []
    for f in sorted(glob.glob(os.path.join(outdir, 'root_t%d_*.res.json' % T))):
        r = json.load(open(f))
        if r['L'] < int(os.environ.get('T14CUTS_LMIN', '0')): continue      # optional: only cells with L >= LMIN
        for a in sorted(int(x) for x in r['survivors']):
            jobs.append((T, r['case'], r['L'], r['mask'], tuple(r['cls']), a, outdir, r['groups']))
        if r.get('err'):
            for a in range(r['lo'], r['hi'] + 1):
                jobs.append((T, r['case'], r['L'], r['mask'], tuple(r['cls']), a, outdir, []))
    jobs.sort(key=lambda j: (-j[2], j[1], j[3]))
    print('fallback jobs', len(jobs), flush=True)
    won = 0
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            won += r['won'] is not None
            print('%s L=%d mask=%d cls=%s A1=%d: %s %s %.0fs' % (r['case'], r['L'], r['mask'], r['cls'], r['A1'],
                  'EXCLUDED with %s' % r['won'] if r['won'] is not None else 'still survives', [x[1][:9] for x in r['log']], r['sec']), flush=True)
    print('DONE fallback: %d of %d survivors excluded' % (won, len(jobs)), flush=True)
