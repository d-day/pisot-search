import sys, json, math, time
sys.path.insert(0, sys.argv[1])
import numpy as np
import pb
np.set_printoptions(linewidth=200, precision=4, suppress=True)
rng = np.random.default_rng(1)
cell = pb.Cell('B1', 9, 0)
M = 36
p, v, w = pb.kernel(M)
K = M-2
# kernel sanity: K_M(th) >= log|2 sin(th/2)| and interpolation at M-th roots
th = np.linspace(1e-4, 2*np.pi-1e-4, 20001)
Kth = p - sum(w[k]*np.cos(k*th) for k in range(1, K+1))
print('min(K - log) on grid', np.min(Kth - np.log(np.abs(2*np.sin(th/2)))))
tj = 2*np.pi*np.arange(1, M)/M
print('max |K - log| at M-th roots', np.max(np.abs(p - sum(w[k]*np.cos(k*tj) for k in range(1,K+1)) - np.log(2*np.sin(tj/2)))))
print('K(0) vs v', p - w[1:].sum(), v)
def test(lam, trials=2000):
    worst = 1e9
    q = (np.array(cell.r) + np.array(lam))/2
    for _ in range(trials):
        t = 14
        ang = np.sort(rng.uniform(0, np.pi, t))
        pts = np.concatenate([np.exp(1j*ang), np.exp(-1j*ang)])   # w-coordinates
        N = len(pts)
        diff = np.abs(pts[:, None] - pts[None, :]); np.fill_diagonal(diff, 1.0)
        logDelta = np.sum(np.log(diff))
        cross = 0.0
        for j in range(5):
            for b in pb.site_points(j):
                cross += 2*(q[j]/pb.SIZE[j])*np.sum(np.log(np.abs(pts - b)))
        I = float(q @ cell.I @ q)
        T = N + q.sum(); S = float(np.sum(q*q/np.array(pb.SIZE)))
        m = np.array([np.sum(pts**k).real for k in range(K+1)])
        s = cell.C(K) @ q
        rhs = p*T*T - v*(N+S) - float(np.sum(w[1:]*(m[1:]+s[1:])**2))
        worst = min(worst, rhs - (logDelta + cross + I))
    return worst
print('energy inequality slack (must be >= 0), no charge:', test([0,0,0,0,0]))
print('charges lam=[3,2,1,1,1]:', test([3,2,1,1,1]))
print('charges lam=[32.9,23.4,3.7,0,0]:', test([32.9,23.4,3.7,0,0]))
