# Reviewer: independent mpmath recomputation of kernel_a.md masks and examples (no code from check_a.py).
from mpmath import mp, mpf, log, sqrt, cos, pi, zeta, binomial
mp.dps = 50
def Hs(M, j, _c={}):
    if (M, j) not in _c:
        R = 2000
        s = sum(mpf(j*j)/(i*(M*M*i*i-j*j)) for i in range(1, R+1))
        # tail: sum_{i>R} (j^2/M^2)/i^3 * 1/(1-j^2/(M^2 i^2)) expanded to 4 terms
        x = mpf(j*j)/(M*M)
        for n in range(1, 7):
            s += x**n*(zeta(2*n+1) - sum(mpf(1)/i**(2*n+1) for i in range(1, R+1)))
        _c[M, j] = s
    return _c[M, j]
def xl(c, x): return mpf(0) if c == 0 else c*log(x)
def score_seq(t, Qpre_or_A, case, f, lam, mu, eta=None, fromA=False):
    eps, delta = {"A1": (1, 1), "B0": (0, 0), "A0": (1, 0), "B1": (0, 1)}[case]
    M = 2*t
    if fromA: A = [mpf(x) for x in Qpre_or_A]
    else:
        q = Qpre_or_A
        A = [sum(q[i]*binomial(2*(t-i), k-i) for i in range(k+1)) for k in range(len(q))]
    L = A[0]
    W = 2*A[1]/L**2 - 2*(2+eps-delta)/L - 1
    D = M+eps+delta+2
    a = delta+lam; b = 2*f+mu
    H1 = Hs(M, 1); v = 1-log(M)+H1; p = (v+log(M))/M
    if eta is None:
        N = M+eps-2*f; T = N+mpf(a+b)/2; S = mpf(a*a)/4+mpf(b*b)/8; I = mpf(b*b)*log(3)/16
        J = N+delta*lam+f*mu; U = D+N+lam+mu-J
        E = (xl(lam, lam) if delta else -lam*log(2)) + (xl(mu, mu*sqrt(3)/2) if f else -eps*mu*log(3)/2)
        off = lambda k: eps*(-1)**k + mpf(a)/2 + (mpf(mu)/2-f)*cos(k*pi/3)
    else:
        d = 1+mpf(eta); N = M-2*f; T = N+(a+b+d)/2; S = (a*a+d*d)/4+mpf(b*b)/8
        I = (mpf(b*b)/16+b*d/4)*log(3)+(a*d/2)*log(2)
        J = N+delta*lam+f*mu+eta; U = D+N+lam+mu+eta-J
        E = delta*xl(lam, 2*lam)+f*xl(mu, mpf(3)*mu/2)+xl(eta, 2**delta*3**f*mpf(eta))
        off = lambda k: mpf(a)/2 + (mpf(mu)/2-f)*cos(k*pi/3) + (d/2)*(-1)**k
    B = p*T*T - v*(N+S) - I + U*log(L) + J*log(L*W/J) + E
    c = [None]
    out = []
    for k in range(1, len(A)):
        c.append((-k*A[k]-sum(A[i]*c[k-i] for i in range(1, k)))/A[0])
        w = max(mpf(0), mpf(1)/k-mpf(2)/M) + 2*(M-k)*(Hs(M, min(k, M-k))-H1)/M**2
        y = (-1)**k*c[k] + off(k)
        B -= w*y*y
        out.append((B, J))
    return out
PICKS = {("A1", 0): ((6, 0), (10, 28), (20, 0), (16, 16)), ("A1", 1): ((12, 20), (16, 10), (6, 24), (24, 4)),
         ("B0", 0): ((4, 2), (10, 28), (20, 0), (16, 16)), ("B0", 1): ((4, 4), (12, 20), (16, 10), (6, 24)),
         ("A0", 0): ((4, 2), (10, 28), (20, 0), (16, 16)), ("A0", 1): ((4, 4), (12, 20), (16, 10), (6, 24))}
FIX = {"A13.1.5": [5, -102, 908, -4640, 15073, -32590, 47790, -47625, 31912, -14056, 3918, -649, 57],
       "A13.1.6": [6, -120, 1046, -5233, 16662, -35412, 51298, -50885, 34309, -15433, 4479, -791, 76],
       "A13.0.5": [5, -100, 867, -4287, 13391, -27676, 38579, -36357, 22929, -9468, 2467, -381, 31],
       "A13.0.6": [6, -117, 990, -4781, 14592, -29471, 40141, -36961, 22788, -9220, 2367, -364, 30]}
for name, q in FIX.items():
    t, delta, L = map(int, name[1:].split("."))
    cases = ("A1", "B0") if delta else ("A0",)
    masks = [(1 << 2*len(cases))-1]*(t-1)
    near = mpf(10)**9; detail = []
    for ci, case in enumerate(cases):
        for f in (0, 1):
            best = [mpf(10)**9]*(t-1)
            for lam, mu in PICKS[case, f]:
                for j, (B, J) in enumerate(score_seq(t, q, case, f, lam, mu)):
                    thr = -mpf(10)**-5 - J*log(1+mpf(10)**-6)
                    best[j] = min(best[j], B)
                    near = min(near, abs(B - thr), abs(B))
                    if B < thr: masks[j] &= ~(1 << (2*ci+f))
            detail.append((case, f, [float(x) for x in best]))
    print(name, "masks (my threshold B < -1e-5 - J log(1+1e-6)):", masks, " closest |B| or |B-thr|: %.3g" % float(near))
    for case, f, best in detail:
        print("    %s f%d min score over 4 picks by depth:" % (case, f), " ".join("%.2f" % x for x in best))
print("--- section 4 examples (1000 x score)")
for t, A in ((13, [7, 40]), (16, [6, 31])):
    print(t, A, [float(1000*score_seq(t, A, "B0", f, l, m, fromA=True)[0][0]) for f, l, m in ((0, 0, 0), (0, 4, 2), (1, 4, 4))],
          "A1 picks0 f0,f1:", [float(1000*score_seq(t, A, "A1", f, *PICKS["A1", f][0], fromA=True)[0][0]) for f in (0, 1)])
print("--- section 3 examples (1000 x score), eta = keep, 1, 0, 1/64, and a scan")
for t, A, case, lam in ((13, [6, 32], "A1", 6), (16, [6, 37], "A0", 0)):
    print(case, t, A, [float(1000*score_seq(t, A, case, 0, lam, 0, e, fromA=True)[0][0]) for e in (None, 1, 0, mpf(1)/64)],
          "scan eta:", [(e, round(float(1000*score_seq(t, A, case, 0, lam, 0, e, fromA=True)[0][0]), 1)) for e in (0.001, 0.005, 0.01, 0.03, 0.1, 0.3)])
