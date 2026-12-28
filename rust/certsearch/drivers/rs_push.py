"""python rs_push.py LIB OUTDIR nproc t LMIN MAXNODES "set1;set2;..."
gen/push.py with each attempt done by the certsearch binary (`certsearch one`).  Same arguments, file names,
result files and environment (T14CUTS_SUFFIX, T14CUTS_LMAX).  LIB is not used."""
import sys, json, os, glob, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from multiprocessing import Pool
import rsbin
REFUSALS = bool(os.environ.get('T14CUTS_FBREFUSALS'))    # diagnosis only: a run error's status also says what the exact judge refused (compare.py sets it)
def job(a):
    T, case, L, mask, cls, A1, outdir, gsets, mx = a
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
        rsbin.clear_diag(tmp)
        out, err = rsbin.call(['one', T, case, L, mask, '%d%d' % tuple(cls), A1, tmp, mx, rsbin.gl(gs)])
        if err is not None or out is None:
            r, nsolve = 'error %s' % (err,), (out or {}).get('solves', 0)
        else:
            r, nsolve = out['result'], out['solves']
            if REFUSALS and r.startswith('error'):
                r += rsbin.refusal_suffix(out)
        if rsbin.diag_on():
            rsbin.keep_diag(tmp, outdir, name, rsbin.set_tag(gs), r)
        log.append([list(gs), r, nsolve, round(time.time() - t0, 1)])
        if r == 'excluded':
            os.replace(tmp, os.path.join(outdir, name + '.jsonl')); won = list(gs); break
        if os.path.exists(tmp): os.remove(tmp)
    res = dict(case=case, L=L, mask=mask, cls=list(cls), A1=A1, won=won, log=log, sec=round(time.time() - t0, 1) + (old['sec'] if old else 0))
    rsbin.save(resfile, res)
    return res
if __name__ == '__main__':
    print(rsbin.describe(), flush=True)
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
    print('push jobs', len(jobs), 'sets', gsets, 'maxnodes', mx, 'binary', rsbin.BIN, flush=True)
    won = 0
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            won += r['won'] is not None
            print('%s L=%d mask=%d cls=%s A1=%d: %s %s %.0fs' % (r['case'], r['L'], r['mask'], r['cls'], r['A1'],
                  'EXCLUDED with %s' % r['won'] if r['won'] is not None else 'not excluded', [(','.join(x[0]), x[1][:9], x[2]) for x in r['log']], r['sec']), flush=True)
    print('DONE push: %d of %d excluded' % (won, len(jobs)), flush=True)
