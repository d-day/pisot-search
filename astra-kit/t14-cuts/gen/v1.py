"""Soundness test on real Pisot units (any trace, every vanishing pattern found):
at the unit's own prefix the bound must be >= 0 for EVERY witness.  We search for the most
damaging witness with the same optimiser that produces certificates; anything below 1.0 is
re-evaluated exactly with certify.py."""
import sys, json, random, math
PYLIB = sys.argv[1]
sys.path.insert(0, PYLIB)

def one(u):
    sys.path.insert(0, PYLIB)
    import numpy as np
    import pb, pbd, mkcert, certify
    c, H0, L, case, mask, t = u['c'], u['H0'], u['L'], u['case'], u['mask'], u['t']
    cell = pb.Cell(case, L, mask, t=t, k=c[1])
    A = H0[1:t+1]
    if cell.N < 2 or not cell.F(A[0]) > 0:
        return dict(skip=True, c=c)
    res = []
    for n in sorted({1, 2, t}):
        mom = cell.moments(A[:n])
        for variant in ('old', 'circ', 'disc'):
            for M in (12, 24, 36):
                if M-2 < n: continue
                try:
                    val, x = pbd.optimise_fast(cell, variant, M, mom, A[0])
                except Exception as ex:
                    continue
                exact = None
                if val < 1.0:
                    try:
                        _, _, pval, cert = mkcert.make_witness(cell, variant, M, A[:n-1], A[n-1], x0=x)
                        ce = certify.Cell(t, case, L, mask, c[1])
                        exact = float(certify.witness_from(cert, ce).upper(A[:n]))
                    except Exception as ex:
                        exact = 'err'
                res.append((float(val), variant, M, n, exact))
    return dict(skip=False, c=c, case=case, mask=mask, L=L, t=t, res=res)

if __name__ == '__main__':
    from multiprocessing import Pool
    units = json.load(open(sys.argv[2]))
    random.seed(1)
    pick = [u for u in units if u['mask'] != 0]
    zero = [u for u in units if u['mask'] == 0]
    random.shuffle(zero); pick += zero[:int(sys.argv[3])]
    worst = {}; n = 0; bad = 0; nskip = 0; nexact = 0
    with Pool(int(sys.argv[4])) as pool:
        for r in pool.imap_unordered(one, pick):
            if r['skip']: nskip += 1; continue
            n += 1
            for val, variant, M, nn, exact in r['res']:
                key = (r['mask'], variant)
                if val < worst.get(key, (1e9,))[0]: worst[key] = (round(val, 3), r['case'], r['L'], r['t'], nn, M, r['c'])
                if exact is not None:
                    nexact += 1
                    if exact == 'err' or exact < 0:
                        bad += 1
                        print('!!! NEGATIVE ON A REAL UNIT', r['case'], r['mask'], variant, M, nn, val, exact, r['c'], flush=True)
                elif val < 0:
                    bad += 1
                    print('!!! float negative', r, flush=True)
    print('units tested', n, 'skipped', nskip, 'exact re-evaluations', nexact, 'violations', bad)
    for k in sorted(worst): print('mask %d %-4s smallest bound %8.3f  (%s L=%d t=%d n=%d M=%d) %s' % ((k[0], k[1]) + worst[k][:6] + (worst[k][6],)))
