import sys, time; sys.path.insert(0, sys.argv[1])
from multiprocessing import Pool
def job(a):
    case, L, mask, cls, A1, groups = a
    import rootgen as R
    t0 = time.time()
    s = R.Search(14, case, L, mask, cls, groups=groups, maxnodes=6000)
    try:
        exc, surv = s.decide(A1, A1); r = 'EXCLUDED' if exc else 'survives'
    except RuntimeError as ex:
        r = 'undecided (%s)' % str(ex)[:40]
    return '%s L=%d mask=%d cls=%s A1=%d %-28s %-10s solves %5d %4.0fs' % (case, L, mask, cls, A1, ','.join(groups), r, s.nsolve, time.time()-t0)
if __name__ == '__main__':
    cells = [('A0', 6, 0, (1, 1), 42), ('A1', 6, 0, (1, 1), 38), ('B0', 6, 0, (0, 0), 35), ('B1', 6, 0, (1, 0), 32)]
    gsets = [('c5', 'c7'), ('c5', 'c7', 'c8'), ('c5', 'c7', 'c9'), ('c5', 'c7', 'c10'), ('c5', 'c7', 'c12'), ('c5', 'c7', 'c8', 'c9', 'c10', 'c12')]
    jobs = [c + (g,) for c in cells for g in gsets]
    with Pool(int(sys.argv[2]) if len(sys.argv) > 2 else 8) as p:
        for r in p.imap_unordered(job, jobs): print(r, flush=True)
