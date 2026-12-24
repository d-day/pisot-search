"""python redo_errors.py LIB OUTDIR nproc t
Re-runs the root jobs whose result file records a crash of the search (nothing in such a job counts as
excluded).  Same job function as drive2.py; the old .res.json and .jsonl of those jobs are replaced.
Jobs that only ran out of their node budget are left alone."""
import sys, json, os, glob
sys.path.insert(0, sys.argv[1])
outdir, nproc, T = sys.argv[2], int(sys.argv[3]), sys.argv[4]
os.environ['T14CUTS_T'] = T
# The same engine as the drivers that made the files: T14CUTS_ENGINE=python (default) or rust. With rust the
# drivers are in T14CUTS_RS_DIR (default: rust/certsearch/drivers of this checkout).
ENGINE = os.environ.get('T14CUTS_ENGINE', 'python')
if ENGINE == 'rust':
    rs = os.environ.get('T14CUTS_RS_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..',
                                                          'rust', 'certsearch', 'drivers')
    if not os.path.isfile(os.path.join(rs, 'rs_drive2.py')):
        raise SystemExit('ERROR: T14CUTS_ENGINE=rust but no rs_drive2.py in %s' % rs)
    sys.path.insert(0, rs)
    import rs_drive2 as drive2
elif ENGINE == 'python':
    import drive2
else:
    raise SystemExit('ERROR: T14CUTS_ENGINE must be python or rust, not %r' % ENGINE)
print('engine:', ENGINE, flush=True)
from multiprocessing import Pool
if __name__ == '__main__':
    jobs = []
    for f in sorted(glob.glob(os.path.join(outdir, 'root_t%s_*.res.json' % T))):
        r = json.load(open(f))
        if r.get('err') and 'budget' not in r['err']:
            print('redo', os.path.basename(f), r['err'][:90], flush=True)
            os.remove(f)
            jobs.append((r['case'], r['L'], r['mask'], tuple(r['cls']), r['lo'], r['hi'], outdir, 400000, tuple(r['groups'])))
    print('jobs to redo', len(jobs), flush=True)
    if jobs:
        with Pool(min(nproc, len(jobs))) as p:
            for r in p.imap_unordered(drive2.job, jobs):
                print('%s L=%d mask=%d cls=%s [%d..%d]: excluded %d survivors %s leaves %d solves %d %.0fs %s' % (
                    r['case'], r['L'], r['mask'], r['cls'], r['lo'], r['hi'], len(r['excluded']), sorted(int(a) for a in r['survivors']),
                    r['leaves'], r['solves'], r['sec'], r['err'] or ''), flush=True)
