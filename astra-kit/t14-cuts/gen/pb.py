"""Float prototype of the charged-energy necessary condition for trace -2 Pisot units
at half-degree t (default 14).  Written from the derivation, independently of t14.py.

Coordinates: w = -z, sites j=0..4 at angles phi_j = 0, pi/3, pi/2, 2pi/3, pi
(y = 2+z+1/z = j).  A witness is (variant, M, tau, lam[5], P[...]).

Variants
  old  : the proposal's bound            (|Res(R,P*)| >= 1, circle energy)
  circ : resultant identity, circle energy
  disc : resultant identity, pair-reduced ("disc") energy
"""
import math, sys
from functools import lru_cache
import numpy as np

T_DEFAULT = 14
PHI = [0.0, math.pi/3, math.pi/2, 2*math.pi/3, math.pi]
SIZE = [1, 2, 2, 2, 1]


@lru_cache(None)
def kernel(M):
    """p, v, w[0..M-2] of K_M(th) = p - sum_k w_k cos(k th), float (long series)."""
    def H(j):
        s = 0.0
        for i in range(1, 4001):
            s += j*j/(i*((M*i)**2 - j*j))
        # tail  sum_{i>n} j^2/(i (M^2 i^2 - j^2)) ~ j^2/(2 M^2 n^2)
        return s + j*j/(2.0*M*M*4000.5**2)
    H1 = H(1)
    v = 1 - math.log(M) + H1
    p = (v + math.log(M))/M
    w = np.zeros(M-1)
    for k in range(1, M-1):
        w[k] = max(0.0, 1.0/k - 2.0/M) + 2*(M-k)*(H(min(k, M-k)) - H1)/M**2
    return p, v, w


CUSTOM = {}          # name -> (p, v, w[0..K]) for kernels other than K_M (must be majorants, w >= 0)


def kern(M):
    return CUSTOM[M] if M in CUSTOM else kernel(M)


def site_points(j):
    a = PHI[j]
    return [complex(math.cos(a), math.sin(a))] if SIZE[j] == 1 else \
           [complex(math.cos(a), math.sin(a)), complex(math.cos(a), -math.sin(a))]


class Cell:
    def __init__(self, case, L, mask, t=T_DEFAULT, k=2):
        self.case, self.L, self.mask, self.t, self.k = case, L, mask, t, k
        self.e = e = int(case[0] == 'A')
        self.dl = dl = int(case[1])
        self.J = [j for j in (1, 2, 3) if (mask >> (j-1)) & 1]
        self.take = [dl] + [int(j in self.J) for j in (1, 2, 3)] + [e]
        self.r = [a*b for a, b in zip(self.take, SIZE)]
        self.N = 2*t - 2*len(self.J)
        self.deg = 2*t + 2 + e + dl          # degree of P
        self.off = k + e - dl
        self.lo = L*self.off + L*L//2 + 1     # F > 0
        self.hi = 2*t*L - 1
        self.B0 = int(e == 0 and dl == 0)
        self.k0 = math.prod(self.J) if self.J else 1               # kappa_0 = prod j
        self.k4 = math.prod(4-j for j in self.J) if self.J else 1  # kappa_4 = prod (4-j)
        # exact ordered log-distance sums between orbits, per unit charge on each orbit
        self.I = np.zeros((5, 5))
        for i in range(5):
            for j in range(5):
                s = 0.0
                for x in site_points(i):
                    for y in site_points(j):
                        if abs(x-y) > 1e-12:
                            s += math.log(abs(x-y))
                self.I[i, j] = s/(SIZE[i]*SIZE[j])
        # alpha_j = r_j / |B'(beta_j)|
        self.alpha = [0.0]*5
        for i in range(5):
            if self.take[i]:
                b = site_points(i)[0]
                pr = 1.0
                for j in range(5):
                    if self.take[j]:
                        for y in site_points(j):
                            if abs(y-b) > 1e-12:
                                pr *= abs(b-y)
                self.alpha[i] = self.r[i]/pr
        self._C = {}

    def C(self, K):
        """C[k][j] = cos(k phi_j), k = 0..K."""
        if K not in self._C:
            self._C[K] = np.array([[math.cos(k*a) for a in PHI] for k in range(K+1)])
        return self._C[K]

    def F(self, A1):
        L = self.L
        return 2.0*(A1 - L*self.off)/(L*L) - 1.0

    def moments(self, A):
        """m_k (k=1..n) of the remaining polynomial R, from the prefix A_1..A_n of H0."""
        L = self.L
        a = [x/L for x in A]
        p = []
        for k in range(1, len(a)+1):
            s = (-1)**(k-1)*k*a[k-1]
            for i in range(1, k):
                s += (-1)**(i-1)*a[i-1]*p[k-i-1]
            p.append(s)
        return [pk - sum(2*math.cos(k*PHI[j]) for j in self.J) for k, pk in enumerate(p, 1)]


def _best_int(f, xstar, par, xmin=1):
    """max of unimodal f over integers >= xmin with parity par (None/0 even/1 odd)."""
    step = 1 if par is None else 2
    first = xmin
    if par is not None and first % 2 != par:
        first += 1
    if not (xstar > first):
        cands = [first, first+step]
    else:
        k = int(math.floor((xstar-first)/step))
        cands = [first+step*k, first+step*(k+1)]
        if k > 0:
            cands.append(first+step*(k-1))
    return max(f(x) for x in cands)


def xsup(cell, variant, tau, lam):
    """sup over the integer unknowns of sum_j Phi_j.  Returns value (may be +inf)."""
    e, dl, J = cell.e, cell.dl, cell.J
    ident = variant != 'old'
    disc = variant == 'disc'
    best = -math.inf
    evens = [0] if (cell.B0 and 2 not in J) else [0, 1]
    for parE in evens:                    # parity of X_0, X_2, X_4  (0 = even)
        q0even = (parE == 0) or (2 in J)  # parity of Q(0) (and Q(4))
        tot_E = 0.0
        for j in (0, 2, 4):
            l = lam[j]
            if j in (0, 4) and cell.take[j]:               # endpoint pole
                pi = 1
                if ident or True:                           # parity bonus is independent of the identity
                    if cell.case == 'B1' and j == 0 and q0even: pi = 2
                    if cell.case == 'A0' and j == 4 and q0even: pi = 2
                c = tau*cell.alpha[j]*pi
                if l <= 0:
                    val = 0.0
                else:
                    val = _best_int(lambda X: -l*math.log(X) - c/X, c/l, parE)
            elif j in (0, 4):                              # endpoint, not a pole
                a = l + (1 if (ident and not disc) else 0)
                xm = 1 if parE else 2
                val = -a*math.log(xm)
            elif j in J:                                   # stripped interior orbit (j = 2)
                val = _strip(cell, ident, tau, l, j, parE)
            else:
                xm = 1 if parE else 2
                val = -l*math.log(xm)
            tot_E += val
        for parO in (0, 1):
            tot = tot_E
            for j in (1, 3):
                l = lam[j]
                if j in J:
                    val = _strip(cell, ident, tau, l, j, parO)
                else:
                    xm = 1 if parO else 2
                    val = -l*math.log(xm)
                tot += val
            best = max(best, tot)
    return best


def _strip(cell, ident, tau, l, j, par):
    c = tau*cell.alpha[j]
    if not ident:
        if l <= 0:
            return 0.0
        return _best_int(lambda X: -l*math.log(X) - c/X, c/l, par)
    if l < 2:
        return math.inf
    def f(X):
        nu = max(1.0, 2.0*X/c)
        return -l*math.log(X) + 2*math.log(nu) - c*nu/X
    return _best_int(f, c/l, par)


def bound(cell, variant, M, tau, lam, P, mom, A1):
    """Upper bound; a negative value excludes the node (cell, mask, prefix)."""
    p, v, w = kern(M)
    K = len(w) - 1
    N, L = cell.N, cell.L
    ident = variant != 'old'
    disc = variant == 'disc'
    lam = np.asarray(lam, float)
    eps = np.array(cell.r, float)
    if ident:
        eps[0] = 2*cell.dl - 1
        eps[4] = 2*cell.e - 1
        if disc:
            eps[0] += 1; eps[4] += 1
    base = np.maximum(eps, 0.0)           # exponent carried by a charge
    q = (base + lam)/2
    T = N + q.sum()
    S = float(np.sum(q*q/np.array(SIZE)))
    val = p*T*T - v*(N+S) - float(q @ cell.I @ q)
    Lexp = cell.deg + N + lam.sum()
    if ident:
        ck = 0.0
        if not cell.e:
            ck -= math.log(cell.k4) - cell.B0*math.log(2)
        if not cell.dl:
            ck -= math.log(cell.k0) - cell.B0*math.log(2)
        val += ck
        if disc:
            Lexp -= (1-cell.dl) + (1-cell.e)
    val += Lexp*math.log(L) - N*(1+math.log(tau)) + tau*cell.F(A1)
    val += xsup(cell, variant, tau, lam)
    P = np.asarray(P, float)
    n = len(mom)
    lin = np.zeros(K+1)
    if len(P):
        R = np.correlate(P, P, 'full')[len(P)-1:]
        val += N*R[0]
        kk = min(K, len(R)-1)
        lin[1:kk+1] += 2*R[1:kk+1]
    if disc:
        val -= N*p
        half = K//2
        ks = np.arange(1, half+1)
        lin[2*ks] += w[ks]
        val += N*float(np.sum(w[half+1:K+1]))     # m_{2k} <= N for 2k > M-2
    s = cell.C(K) @ q                       # s_k = sum_j q_j cos(k phi_j)
    m = np.asarray(mom, float)
    if n:
        val += float(np.sum(-w[1:n+1]*(m + s[1:n+1])**2 + lin[1:n+1]*m))
    val += float(np.sum(lin[n+1:]**2/(4*w[n+1:K+1]) - lin[n+1:]*s[n+1:K+1]))
    return val


def optimise(cell, variant, M, mom, A1, deg=24, x0=None, maxiter=400):
    from scipy.optimize import minimize
    nP = deg+1
    lbd = [2.0 if (variant != 'old' and j in cell.J) else 0.0 for j in range(5)]
    def f(x):
        tau = math.exp(x[0])
        lam = np.maximum(x[1:6], lbd)
        return bound(cell, variant, M, tau, lam, x[6:], mom, A1)
    if x0 is None:
        x0 = np.concatenate([[math.log(8*cell.L)], [6, 4, 2, 2, 1],
                             [0.3*(-1)**i*(1-i/(nP)) for i in range(nP)]])
        x0[1:6] = np.maximum(x0[1:6], lbd)
    bnds = [(None, None)] + [(lb, 200.0) for lb in lbd] + [(None, None)]*nP
    best = None
    res = minimize(f, x0, method='L-BFGS-B', bounds=bnds, options=dict(maxiter=maxiter, maxfun=200000))
    return res.fun, res.x
