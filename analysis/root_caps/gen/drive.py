"""Root level: for each (case, L, mask) cover the whole A_1 range [lo, hi] with exactly checked
certificates wherever the bound is negative; what is left is the certified A_1 window.

  python drive.py PYLIB out_prefix Ls [masks] [cases] [t]
"""
import sys, json, math, time
PYLIB = sys.argv[1]
sys.path.insert(0, PYLIB)

M_SCAN = 48
M_FULL = (40, 44, 52, 56, 36)


def runs(xs):
    xs = sorted(xs); out = []
    for x in xs:
        if out and x == out[-1][1]+1: out[-1][1] = x
        else: out.append([x, x])
    return out


def cover_root(args):
    case, L, mask, t = args
    sys.path.insert(0, PYLIB)
    import numpy as np
    import pb, pbd, mkcert, certify
    t0 = time.time()
    cell = pb.Cell(case, L, mask, t=t)
    ce = certify.Cell(t, case, L, mask)
    variants = ['old', 'disc'] + (['circ'] if cell.J else [])
    cache = {}

    def ev(a, variant, M, x0=None):
        key = (a, variant, M)
        if key not in cache:
            if x0 is None:                      # warm start from the nearest evaluated neighbour
                near = [(abs(b-a), b) for (b, v, m) in cache if v == variant and m == M and cache[(b, v, m)] is not None]
                if near:
                    x0 = cache[(min(near)[1], variant, M)][1]
            try:
                val, x = pbd.optimise_fast(cell, variant, M, cell.moments([a]), a, x0=x0)
                cache[key] = (float(val), x)
            except Exception:
                cache[key] = None
        return cache[key]

    def best(a, Ms=(M_SCAN,)):
        out = None
        for variant in variants:
            for M in Ms:
                r = ev(a, variant, M)
                if r is not None and (out is None or r[0] < out[0]):
                    out = (r[0], variant, M, r[1])
        return out

    # 1. coarse scan to locate the peak
    prof = {}; peak = -1e18; dead = 0
    for a in range(cell.lo, cell.hi+1, 2):
        b = best(a)
        if b is None: continue
        prof[a] = b[0]
        peak = max(peak, b[0])
        dead = dead+1 if (b[0] < peak-25 and b[0] < -25) else 0
        if dead >= 3: break
    peakA = max(prof, key=prof.get)
    for a in (peakA-1, peakA+1):
        if cell.lo <= a <= cell.hi:
            b = best(a)
            if b is not None:
                prof[a] = b[0]
    peakA = max(prof, key=prof.get)

    # 2. greedy cover, hardest (nearest the peak) first
    unc = set(range(cell.lo, cell.hi+1)); kept = {}; certs = []; nfail = 0
    for a in sorted(unc, key=lambda z: (abs(z-peakA), z)):
        if a not in unc: continue
        b = best(a)
        if b is not None and -3.0 < b[0] < 1.0:
            b = best(a, (M_SCAN,)+M_FULL)
        if b is None or b[0] >= -1e-3:
            kept[a] = None if b is None else round(b[0], 4); unc.discard(a); continue
        done = False
        tried = sorted([(cache[k][0], k[1], k[2], cache[k][1]) for k in cache if k[0] == a and cache[k] is not None],
                       key=lambda z: z[0])
        for val, variant, M, x in tried[:3]:
            if val >= -1e-3: break
            try:
                _, _, pval, cert = mkcert.make_witness(cell, variant, M, [], a, x0=x)
                W = certify.witness_from(cert, ce)
            except Exception as ex:
                nfail += 1; continue
            neg = [A for A in sorted(unc) if W.upper([A]) < 0]
            if a not in neg:
                nfail += 1; continue
            worst = max(float(W.upper([A])) for A in neg)
            for lo_, hi_ in runs(neg):
                c = dict(cert); c['range'] = [lo_, hi_]; c['pivot'] = a
                certs.append(c)
            unc.difference_update(neg); done = True
            break
        if not done:
            kept[a] = round(b[0], 4); unc.discard(a)
    ks = sorted(kept)
    return dict(case=case, L=L, mask=mask, t=t, lo=cell.lo, hi=cell.hi, peak=round(peak, 4), peakA=peakA,
                kept=ks, kept_vals=[kept[a] for a in ks], ncert=len(certs), nfail=nfail,
                sec=round(time.time()-t0, 1)), certs


if __name__ == '__main__':
    from multiprocessing import Pool
    out = sys.argv[2]
    Ls = [int(x) for x in sys.argv[3].split(',')]
    masks = [int(x) for x in sys.argv[4].split(',')] if len(sys.argv) > 4 else list(range(8))
    cases = sys.argv[5].split(',') if len(sys.argv) > 5 else ['A0', 'A1', 'B0', 'B1']
    t = int(sys.argv[6]) if len(sys.argv) > 6 else 14
    tasks = [(c, L, m, t) for L in Ls for m in masks for c in cases]
    with Pool(7) as pool, open(out+'_certs.jsonl', 'a') as fc, open(out+'_summary.jsonl', 'a') as fs:
        for s, certs in pool.imap_unordered(cover_root, tasks):
            for c in certs:
                fc.write(json.dumps(c)+'\n')
            fc.flush()
            fs.write(json.dumps(s)+'\n'); fs.flush()
            print(s['case'], s['L'], s['mask'], 'peak %.3f at %d' % (s['peak'], s['peakA']),
                  'kept', (('%d..%d (%d)' % (s['kept'][0], s['kept'][-1], len(s['kept']))) if s['kept'] else 'NONE'),
                  'certs', s['ncert'], 'fail', s['nfail'], '%.0fs' % s['sec'], flush=True)
