import sys, time, math
sys.path.insert(0, sys.argv[1])
import numpy as np
import bb
from multiprocessing import Pool
t = 14
def job(spec):
    case, L, A1 = spec.split(':'); L = int(L); A1 = int(A1)
    rows = []
    for fam in ('old', 'new'):
        for parE in (1, 0):
            for parO in (1, 0):
                t0 = time.time()
                val, info = bb.root_value(case, L, t, 0, A1, parE, parO, fam)
                if info is None: continue
                b = info['best']
                desc = ''
                if b:
                    desc = 'X=%s W=%s pat=%s%s wpos=%s' % (['%.2f' % b['sv'][j]['X'] for j in range(5)], ['%.2f' % b['sv'][j]['W'] for j in range(5)],
                                                    b['node'].cuts, b['node'].counts, b['node'].wpos)
                rows.append('%s L=%d A1=%d %s E=%s O=%s value %8.3f nodes %4d %5.1fs %s' % (case, L, A1, fam, 'odd' if parE else 'even',
                            'odd' if parO else 'even', val, info['nodes'], time.time()-t0, desc))
    return rows
if __name__ == '__main__':
    with Pool(8) as p:
        for rows in p.imap(job, sys.argv[2:]):
            for r in rows: print(r, flush=True)
            print()
