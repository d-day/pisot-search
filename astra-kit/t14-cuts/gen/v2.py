"""The tightest real unit found by v1.py: exact value of the bound for the best witnesses."""
import sys, math
sys.path.insert(0, sys.argv[1])
import numpy as np
import pb, pbd, mkcert, certify
from ident_tools import decompose
c = [1, -1, -1, 0, 0, 0, 1, 0, -1]
H0, L, e, dl = decompose(c)
t = (len(H0)-1)//2
case = 'AB'[1-e]+str(dl)
print('P =', c, ' H0 =', H0, ' case', case, 'L', L, 't', t)
rts = np.roots(H0); print(' roots of H0: angles/pi', np.round(np.sort(np.angle(rts))/np.pi, 4), ' |roots|', np.round(np.abs(rts), 6))
mask = 2
cell = pb.Cell(case, L, mask, t=t, k=c[1]); ce = certify.Cell(t, case, L, mask, c[1])
A = H0[1:t+1]
print(' N', cell.N, 'F', cell.F(A[0]), 'prefix', A)
for n in (1, 2, 3):
    for variant in ('old', 'circ', 'disc'):
        for M in (12, 24, 36, 48):
            if M-2 < n: continue
            best = None
            for G in (400, 2000):
                val, x = pbd.optimise_fast(cell, variant, M, cell.moments(A[:n]), A[0], G=G)
                _, _, pval, cert = mkcert.make_witness(cell, variant, M, A[:n-1], A[n-1], x0=x)
                ex = float(certify.witness_from(cert, ce).upper(A[:n]))
                if best is None or ex < best[0]: best = (ex, val, G)
            print('  n=%d %-4s M=%2d  exact bound %.6f   (float grid value %.6f, G=%d)' % (n, variant, M, best[0], best[1], best[2]), flush=True)
