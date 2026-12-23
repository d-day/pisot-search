"""python leafdrive.py LIB RESULTS.jsonl OUTDIR nproc GROUPSETS(e.g. "-;c5,c7": tried in this order) [tmin tmax] [limit per cell]
Exact leaf test on the stored survivors of the production search (read-only input).  Resumable per cell."""
import sys, json, os, time
sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool

def job(a):
    name, t, case, L, Qs, outdir, groups = a
    resfile = os.path.join(outdir, name + '.res.json')
    if os.path.exists(resfile):
        return json.load(open(resfile))
    import leafgen as G
    t0 = time.time(); cnt = {}; surv = []; nrec = 0
    with open(os.path.join(outdir, name + '.jsonl'), 'w') as fh:
        for Q in Qs:
            for stage, gs in enumerate(groups):          # cheapest set first; a later set only if the leaf survives
                s = G.LeafSearch(t, case, L, Q, groups=gs)
                try:
                    r = s.run()
                except Exception as ex:
                    r = 'error: %r' % (ex,)
                k = r.split(':')[0]
                if k in ('killed', 'invalid'):
                    break
            if k == 'killed':
                cnt['killed@%d' % stage] = cnt.get('killed@%d' % stage, 0) + 1
            cnt[k] = cnt.get(k, 0) + 1
            if k == 'killed':
                for rec in s.records: fh.write(json.dumps(rec, separators=(',', ':')) + '\n'); nrec += 1
            else:
                surv.append([k, Q])
    res = dict(name=name, t=t, case=case, L=L, n=len(Qs), counts=cnt, records=nrec, sec=round(time.time() - t0, 1), not_killed=surv)
    json.dump(res, open(resfile + '.tmp', 'w')); os.replace(resfile + '.tmp', resfile)
    return res

if __name__ == '__main__':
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
    print('chunks', len(jobs), 'leaves', sum(len(j[4]) for j in jobs), 'groups', groups, flush=True)
    tot = {}; n = 0; t0 = time.time()
    with Pool(nproc) as p:
        for r in p.imap_unordered(job, jobs):
            n += r['n']
            for k, v in r['counts'].items(): tot[k] = tot.get(k, 0) + v
            print('%s n=%d %s %.0fs | total %d %s' % (r['name'], r['n'], r['counts'], r['sec'], n, tot), flush=True)
    print('DONE leaves %d %s wall %.0fs' % (n, tot, time.time() - t0), flush=True)
