"""python rs_drive2.py LIB WINDOWS.json OUTDIR nproc GROUPS(comma list or -) L [L ...]
gen/drive2.py with the search of one job done by the certsearch binary (`certsearch root`).  Same arguments, same
file names, same result files (with two more fields, "stats" and nothing else changed); resumable in the same way.
LIB is still needed: the list of jobs is made with certify2.classes and certify2.rules, as in drive2.py."""
import sys, json, os, time
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from multiprocessing import Pool
import rsbin
T = int(os.environ.get('T14CUTS_T', '14'))        # the t of the WINDOWS file keys ('t=14 A0 L=8')
def runs(l):
    l = sorted(l); out = []; a = b = l[0]
    for x in l[1:]:
        if x == b+1: b = x
        else: out.append((a, b)); a = b = x
    out.append((a, b)); return out
def job(args):
    case, L, mask, cls, lo, hi, outdir, maxnodes, groups = args
    name = 'root_t%d_%s_L%d_m%d_c%d%d_%d_%d' % (T, case, L, mask, cls[0], cls[1], lo, hi)
    resfile = os.path.join(outdir, name + '.res.json')
    if os.path.exists(resfile):
        return json.load(open(resfile))
    t0 = time.time()
    _out, err = rsbin.call(['root', T, case, L, mask, '%d%d' % tuple(cls), lo, hi, outdir, maxnodes, rsbin.gl(groups)])
    if os.path.exists(resfile):
        return json.load(open(resfile))
    # the binary died before it wrote its result: the same record drive2.py writes after an exception.
    # Its certificate file may end in a cut-off line, so it goes (nothing is claimed from this job).
    rsbin.drop_partial(os.path.join(outdir, name + '.jsonl'))
    res = dict(case=case, L=L, mask=mask, cls=list(cls), lo=lo, hi=hi, groups=list(groups), excluded=[], survivors={},
               err=err or 'certsearch wrote no result', leaves=0, solves=0, sec=round(time.time()-t0, 1), file=name + '.jsonl')
    rsbin.save(resfile, res)
    return res
if __name__ == '__main__':
    print(rsbin.describe(), flush=True)
    import certify2 as C
    win = json.load(open(sys.argv[2])); outdir = sys.argv[3]; nproc = int(sys.argv[4])
    GROUPS = tuple(g for g in sys.argv[5].split(',') if g and g != '-'); Ls = [int(x) for x in sys.argv[6:]]
    os.makedirs(outdir, exist_ok=True)
    jobs = []
    for key, w in win.items():
        tt, case, Ltxt = key.split(); L = int(Ltxt[2:])
        if tt != 't=%d' % T or L not in Ls: continue
        for mask, alive in sorted(w['alive'].items()):
            for lo, hi in runs(alive):
                for cls in C.classes(case, int(mask)):
                    if C.rules(case, int(mask), {}, cls) is None: continue
                    jobs.append((case, L, int(mask), cls, lo, hi, outdir, 400000, GROUPS))
    jobs.sort(key=lambda j: (-j[1], j[0], j[2]))
    print('jobs', len(jobs), 'groups', GROUPS, 'binary', rsbin.BIN, flush=True)
    res = []
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            res.append(r)
            print('%s L=%d mask=%d cls=%s [%d..%d]: excluded %d survivors %s leaves %d solves %d %.0fs %s' % (
                r['case'], r['L'], r['mask'], r['cls'], r['lo'], r['hi'], len(r['excluded']), sorted(int(a) for a in r['survivors']), r['leaves'], r['solves'], r['sec'], r['err'] or ''), flush=True)
    json.dump(res, open(os.path.join(outdir, 'summary_L%s.json' % '_'.join(map(str, Ls))), 'w'))
    print('done', flush=True)
