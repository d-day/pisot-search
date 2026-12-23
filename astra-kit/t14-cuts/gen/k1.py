import sys, time, math
sys.path.insert(0, sys.argv[1])
import numpy as np
import pb, pbd, klp
case, L, mask, a = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
variant = sys.argv[6]
cell = pb.Cell(case, L, mask)
mom = cell.moments([a])
for K in [int(z) for z in sys.argv[7].split(',')]:
    t0 = time.time()
    M0 = K+2
    val0, x = pbd.optimise_fast(cell, variant, M0, mom, a)
    print('K=%d  Hermite K_%d: %.4f' % (K, M0, val0), flush=True)
    name = 'lp%d' % K
    for rnd in range(4):
        tau = math.exp(x[0]); lam = x[1:6]
        best = klp.optimise_kernel(cell, variant, tau, lam, mom, a, K, name=name, verbose=(rnd == 0 and len(sys.argv) > 8),
                                   init=None if rnd == 0 else (pb.CUSTOM[name][0], pb.CUSTOM[name][2]))
        val, x = pbd.optimise_fast(cell, variant, name, mom, a, x0=x)
        print('  round %d: kernel LP -> %.4f ; re-optimised (tau, lam) -> %.4f   (%.0fs)' % (rnd, best[0], val, time.time()-t0), flush=True)
    p, v, w = pb.CUSTOM[name]
    print('  p %.5f v %.5f  w[1..8]' % (p, v), np.round(w[1:9], 4), ' #w<1e-5:', int(np.sum(w[1:] < 1e-5)))
