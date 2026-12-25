"""python redo_errors.py LIB OUTDIR nproc t
Re-runs the root jobs whose result file records a crash of the search (nothing in such a job counts as
excluded).  Same job function as drive2.py; the old .res.json and .jsonl of those jobs are replaced.
Jobs that only ran out of their node budget are left alone."""
import sys, json, os, glob
sys.path.insert(0, sys.argv[1])
outdir, nproc, T = sys.argv[2], int(sys.argv[3]), sys.argv[4]
os.environ['T14CUTS_T'] = T
# The engine is chosen in one place, gen/engine.py (T14CUTS_ENGINE: rust, the default, or python), and the run
# stops if it cannot be used. To redo jobs of a folder that the Python search made, ask for it: T14CUTS_ENGINE=python.
import engine                      # next to this script
try:
    ENGINE, drive2 = engine.import_driver('drive2')
except engine.EngineError as ex:
    raise SystemExit('ERROR: %s' % ex)
print(ENGINE.line(), flush=True)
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
