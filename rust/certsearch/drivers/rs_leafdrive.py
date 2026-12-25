"""python rs_leafdrive.py LIB RESULTS.jsonl OUTDIR nproc GROUPSETS(e.g. "-;c5,c7": tried in this order) [tmin tmax] [limit per cell]
gen/leafdrive.py with the search of one chunk done by the certsearch binary (`certsearch leaf`).  Same arguments,
file names and result files; resumable per chunk.  LIB is not used."""
import sys, json, os, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from multiprocessing import Pool
import rsbin

def job(a):
    name, t, case, L, Qs, outdir, groups = a
    resfile = os.path.join(outdir, name + '.res.json')
    if os.path.exists(resfile):
        return json.load(open(resfile))
    t0 = time.time()
    jobfile = os.path.join(outdir, name + '.job.json')
    json.dump(dict(name=name, t=t, case=case, L=L, Qs=Qs, outdir=outdir, groups=[list(g) for g in groups]), open(jobfile, 'w'))
    _out, err = rsbin.call(['leaf', jobfile])
    if os.path.exists(jobfile): os.remove(jobfile)
    if os.path.exists(resfile):
        return json.load(open(resfile))
    # the binary died: nothing is decided for this chunk, and its certificate file may end in a cut-off line
    rsbin.drop_partial(os.path.join(outdir, name + '.jsonl'))
    res = dict(name=name, t=t, case=case, L=L, n=len(Qs), counts={'error': len(Qs)}, records=0, sec=round(time.time() - t0, 1),
               not_killed=[['error: %s' % (err or 'certsearch wrote no result'), Q] for Q in Qs])
    rsbin.save(resfile, res)
    return res

if __name__ == '__main__':
    print(rsbin.describe(), flush=True)
    src, outdir, nproc = sys.argv[2], sys.argv[3], int(sys.argv[4])
    groups = [tuple(g for g in part.split(',') if g and g != '-') for part in sys.argv[5].split(';')]
    tmin, tmax = (int(sys.argv[6]), int(sys.argv[7])) if len(sys.argv) > 7 else (9, 13)
    limit = int(sys.argv[8]) if len(sys.argv) > 8 else None
    os.makedirs(outdir, exist_ok=True)
    jobs = []
    for line in open(src):
        r = json.loads(line)
        t = int(r['t'])
        if not (tmin <= t <= tmax): continue
        sv = r['survivors'] if isinstance(r['survivors'], list) else json.loads(r['survivors'])
        if not sv: continue
        Qs = [q['Q'] if isinstance(q, dict) else q for q in sv]
        if limit: Qs = Qs[:limit]
        case = r['case'] + str(r['delta']); L = int(r['L'])
        CH = 400
        for c in range(0, len(Qs), CH):
            jobs.append(('leaf_t%d_%s_L%d_%04d' % (t, case, L, c // CH), t, case, L, Qs[c:c + CH], outdir, groups))
    jobs.sort(key=lambda j: (-j[1], j[0]))
    print('chunks', len(jobs), 'leaves', sum(len(j[4]) for j in jobs), 'groups', groups, 'binary', rsbin.BIN, flush=True)
    tot = {}; n = 0; t0 = time.time()
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            n += r['n']
            for k, v in r['counts'].items(): tot[k] = tot.get(k, 0) + v
            print('%s n=%d %s %.0fs | total %d %s' % (r['name'], r['n'], r['counts'], r['sec'], n, tot), flush=True)
    print('DONE leaves %d %s wall %.0fs' % (n, tot, time.time() - t0), flush=True)
