"""python probe_groups2.py LIB nproc [maxnodes]: do more auxiliary polynomials close the L = 6 window centres?"""
import sys, time; sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool
def job(a):
    case, L, mask, cls, A1, groups, mx = a
    import rootgen as R
    t0 = time.time()
    s = R.Search(14, case, L, mask, cls, groups=groups, maxnodes=mx)
    try:
        exc, surv = s.decide(A1, A1); r = 'EXCLUDED' if exc else 'survives'
    except RuntimeError as ex:
        r = 'undecided (%s)' % str(ex)[:40]
    return '%s L=%d mask=%d cls=%s A1=%d %-40s %-10s solves %6d %5.0fs' % (case, L, mask, cls, A1, ','.join(groups), r, s.nsolve, time.time()-t0)
if __name__ == '__main__':
    mx = int(sys.argv[3]) if len(sys.argv) > 3 else 20000
    cells = [('A0', 6, 0, (1, 1), 42), ('A1', 6, 0, (1, 1), 38), ('B0', 6, 0, (0, 0), 35), ('B1', 6, 0, (1, 0), 32),
             ('A0', 6, 0, (1, 1), 39), ('B1', 6, 0, (1, 0), 30)]
    gsets = [('c5', 'c7', 'c11'), ('c5', 'c7', 'c13'), ('c5', 'c7', 'c11', 'c13'), ('c5', 'c7', 'c9', 'c11'),
             ('c5', 'c7', 'c15'), ('c5', 'c7', 'c16'), ('c5', 'c7', 'c20'), ('c5', 'c7', 'c24'), ('c5', 'c7', 'c30')]
    jobs = [c + (g, mx) for c in cells for g in gsets]
    with Pool(int(sys.argv[2])) as p:
        for r in p.imap_unordered(job, jobs): print(r, flush=True)
