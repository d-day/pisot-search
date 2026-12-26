"""python rs_fallback.py LIB OUTDIR nproc [t]
gen/fallback.py with each attempt done by the certsearch binary (`certsearch one`).  Same arguments, file names
and result files.  LIB is not used (kept so that the command lines stay the same)."""
import sys, json, os, glob, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from multiprocessing import Pool
import rsbin
GSETS = [(), ('c5',), ('c7',), ('c5', 'c7'), ('c5', 'c7', 'c9'), ('c5', 'c7', 'c8', 'c12'),
         ('c5', 'c7', 'c11'), ('c5', 'c7', 'c14', 'c18')]
REFUSALS = bool(os.environ.get('T14CUTS_FBREFUSALS'))    # diagnosis only: a run error's status also says how many certificates the
                                                           # exact judge was asked about and why it refused them (compare.py sets it)
QUICK = int(os.environ.get('T14CUTS_FBQUICK', '0'))      # quick sweep: node limit per set, sets () and (c5,c7) only;
                                                           # a survivor of the quick sweep leaves no result file, so the full pass retries it
def attempt(T, case, L, mask, cls, A1, tmp, mx, gs):
    out, err = rsbin.call(['one', T, case, L, mask, '%d%d' % tuple(cls), A1, tmp, mx, rsbin.gl(gs)])
    if err is not None or out is None:
        return 'error %s' % (err,), (out or {}).get('solves', 0)
    if REFUSALS and out['result'].startswith('error'):
        st = out.get('stats') or {}
        return '%s [judge: asked %s, refused %s; reasons %s; largest gap of the last empty cell %s; exact candidates %s]' % (
            out['result'], st.get('judged'), st.get('refused'), json.dumps(st.get('refusals'), sort_keys=True), st.get('empty_margin'),
            json.dumps(st.get('exact'), sort_keys=True)), out['solves']
    return out['result'], out['solves']
def job(a):
    T, case, L, mask, cls, A1, outdir, tried = a
    name = 'fb_t%d_%s_L%d_m%d_c%d%d_%d' % (T, case, L, mask, cls[0], cls[1], A1)
    resfile = os.path.join(outdir, name + '.res.json')
    if os.path.exists(resfile):
        return json.load(open(resfile))
    t0 = time.time(); won = None; log = []
    for gs in ([(), ('c5', 'c7')] if QUICK else GSETS):
        if list(gs) == list(tried):
            continue
        tmp = os.path.join(outdir, name + '.tmp')
        r, nsolve = attempt(T, case, L, mask, cls, A1, tmp, QUICK or 60000, gs)
        log.append([list(gs), r, nsolve])
        if r == 'excluded':
            os.replace(tmp, os.path.join(outdir, name + '.jsonl')); won = list(gs); break
        if os.path.exists(tmp): os.remove(tmp)
    res = dict(case=case, L=L, mask=mask, cls=list(cls), A1=A1, won=won, log=log, sec=round(time.time() - t0, 1))
    if QUICK and won is None:
        return res
    rsbin.save(resfile, res)
    return res
if __name__ == '__main__':
    print(rsbin.describe(), flush=True)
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
    print('fallback jobs', len(jobs), 'binary', rsbin.BIN, flush=True)
    won = 0
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            won += r['won'] is not None
            print('%s L=%d mask=%d cls=%s A1=%d: %s %s %.0fs' % (r['case'], r['L'], r['mask'], r['cls'], r['A1'],
                  'EXCLUDED with %s' % r['won'] if r['won'] is not None else 'still survives', [x[1][:9] for x in r['log']], r['sec']), flush=True)
    print('DONE fallback: %d of %d survivors excluded' % (won, len(jobs)), flush=True)
