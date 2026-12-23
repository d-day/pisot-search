"""Root-level frontier: for each (case, L, mask) the profile over A_1 of the minimal bound.
Exploration only (float, grid-restricted inner problem)."""
import sys, json, math, time, os
PYLIB = sys.argv[1]
sys.path.insert(0, PYLIB)
import numpy as np

def task(args):
    case, L, mask, step, Ms, variants, t = args
    sys.path.insert(0, PYLIB)
    import pb, pbd
    cell = pb.Cell(case, L, mask, t=t)
    prof = {}
    warm = {}
    dead = 0; seen_peak = False; best_so_far = -1e18
    t0 = time.time()
    for A1 in range(cell.lo, cell.hi+1, step):
        mom = cell.moments([A1])
        best = (1e18, None, None)
        for variant in variants:
            for M in Ms:
                key = (variant, M)
                try:
                    val, x = pbd.optimise_fast(cell, variant, M, mom, A1, x0=warm.get(key))
                except Exception as ex:
                    continue
                warm[key] = x
                if val < best[0]: best = (float(val), variant, M, [float(z) for z in x])
        prof[A1] = best
        if best[0] > best_so_far: best_so_far = best[0]
        if best[0] < best_so_far - 25 and best[0] < -25: dead += 1
        else: dead = 0
        if dead >= 3: break
    pk = max(prof.items(), key=lambda kv: kv[1][0])
    keep = [a for a, b in sorted(prof.items()) if b[0] >= 0]
    return dict(case=case, L=L, mask=mask, t=t, lo=cell.lo, hi=cell.hi, step=step, peak=pk[1][0], peakA=pk[0],
                peak_variant=pk[1][1], peak_M=pk[1][2], keep=[keep[0], keep[-1]] if keep else [],
                nkeep=len(keep), sec=round(time.time()-t0, 1),
                profile={str(a): [round(b[0], 4), b[1], b[2]] for a, b in sorted(prof.items())},
                wit={str(a): b[3] for a, b in sorted(prof.items())})

if __name__ == '__main__':
    from multiprocessing import Pool
    out = sys.argv[2]
    Ls = [int(x) for x in sys.argv[3].split(',')]
    masks = [int(x) for x in sys.argv[4].split(',')]
    step = int(sys.argv[5])
    Ms = [int(x) for x in sys.argv[6].split(',')]
    variants = sys.argv[7].split(',')
    t = int(sys.argv[8]) if len(sys.argv) > 8 else 14
    cases = sys.argv[9].split(',') if len(sys.argv) > 9 else ['A0', 'A1', 'B0', 'B1']
    tasks = [(c, L, m, step, Ms, variants, t) for L in Ls for m in masks for c in cases]
    with Pool(7) as pool, open(out, 'a') as f:
        for r in pool.imap_unordered(task, tasks):
            f.write(json.dumps(r)+'\n'); f.flush()
            print(r['case'], r['L'], r['mask'], 'peak %.3f at A1=%d (%s,M=%d)' % (r['peak'], r['peakA'], r['peak_variant'], r['peak_M']),
                  'keep', r['keep'], 'n', r['nkeep'], 'range', (r['lo'], r['hi']), '%.0fs' % r['sec'], flush=True)
