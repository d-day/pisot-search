import numpy as np, math
from sound import *
P1 = [1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1]
A1p = pmul(pmul(cyc(2), cyc(3)), pmul(cyc(5), cyc(7)))
P2 = padd(pmul(pmul(cyc(11), cyc(13)), P1), pmul([1, 0], pmul(A1p, cyc(24))), -1)
for nm, P in (("P_1 (deg 16, trace -1)", P1), ("P_2 (deg 38, trace -2)", P2)):
    info = analyse(P); t = info['t']; M = 2*t
    z, r = poles(info)
    print(nm, "case A%d t=%d L=%d f=%d  W=%.6f (formula %.6f) min residue %.4g" % (info['delta'], t, info['L'], info['f'], r.real.sum(), 2*info['G'][1]/info['L']**2-2*(info['k']+1-info['delta'])/info['L']-1, r.real.min()))
    gz = np.roots(np.array(info['G'], dtype=float))
    c = [None]+[float(np.sum(gz**k).real) for k in range(1, M-1)]
    for f in (0, 1):
        info2 = dict(info); info2['f'] = f
        for lam, mu in ((6, 0), (10, 28), (20, 0), (16, 16)) if f == 0 else ((12, 20), (16, 10), (6, 24), (24, 4)):
            for eta in (None, 0, 1/64):
                B, off, w, W = bound_terms(info2, lam, mu, eta)
                seq = []
                for j in range(1, t):
                    y = (-1)**j*c[j]+off(j); B -= w[j]*y*y; seq.append(B)
                print("   bit A1.f%d%s picks (%d,%d) eta=%s: B_1=%.2f  B_{t-1}=%.2f" % (f, " (TRUE bit)" if f == info['f'] else " (false bit)", lam, mu, eta, seq[0], seq[-1]))
