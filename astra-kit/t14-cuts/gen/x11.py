"""Primal-dual check of the square-polynomial step at one node.
Primal: min over positive symmetric measures (mass N, first moment m1) of sum_{k>=2} w_k (m_k+s_k)^2.
Dual (what the witness polynomial P claims): -(N R0 + 2 R1 m1 + sum_{k>=2}(R_k^2/w_k - 2 R_k s_k)).
Weak duality requires dual <= primal; equality at the optimum."""
import sys, math
sys.path.insert(0, sys.argv[1])
import numpy as np
from scipy.optimize import nnls
import pb
case, L, A1, M = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
cell = pb.Cell(case, L, 0); N = cell.N
val, x = pb.optimise(cell, 'old', M, cell.moments([A1]), A1, deg=M-2, maxiter=600)
tau = math.exp(x[0]); lam = np.maximum(x[1:6], 0); P = x[6:]
p, v, w = pb.kernel(M); K = M-2
q = (np.array(cell.r)+lam)/2; s = cell.C(K) @ q
R = np.correlate(P, P, 'full')[len(P)-1:]
kk = min(K, len(R)-1)
dual = -(N*R[0] + 2*R[1]*A1/L + float(np.sum(R[2:kk+1]**2/w[2:kk+1] - 2*R[2:kk+1]*s[2:kk+1])))
print('bound', val, 'tau', tau, 'lam', np.round(lam, 3))
# primal by NNLS on a grid of half-circle angles (each grid point = a conjugate pair, weight x >= 0)
G = 4000
ang = (np.arange(G)+0.5)*np.pi/G
rows = [np.sqrt(w[k])*2*np.cos(k*ang) for k in range(2, K+1)]
rhs = [-np.sqrt(w[k])*s[k] for k in range(2, K+1)]
big = 1e4
rows += [big*2*np.ones(G), big*2*np.cos(ang)]
rhs += [big*N, big*A1/L]
xs, rn = nnls(np.array(rows), np.array(rhs), maxiter=20000)
mk = np.array([2*np.sum(xs*np.cos(k*ang)) for k in range(K+1)])
primal = float(np.sum(w[2:K+1]*(mk[2:K+1]+s[2:K+1])**2))
print('mass', mk[0], 'm1', mk[1], 'target', N, A1/L)
print('primal value (feasible measure)  %.4f' % primal)
print('dual value (witness polynomial)  %.4f' % dual, ' -> gap %.4f (must be >= 0)' % (primal-dual))
supp = ang[xs > 1e-9]/np.pi
print('support of the optimal measure (angles/pi):', np.round(supp, 3)[:40], 'atoms', len(supp))
