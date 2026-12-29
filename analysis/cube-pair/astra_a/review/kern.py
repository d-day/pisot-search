# Independent numeric check of kernel.md section 5 formulas (reviewer scratch).
from mpmath import mp, mpf, log, sin, cos, pi, nsum, inf, zeta
mp.dps = 40
def H(M, j):
    # sum_{i>=1} j^2/(i (M^2 i^2 - j^2)), accelerate: direct 20000 terms + tail integral estimate
    s = mpf(0)
    R = 4000
    for i in range(1, R+1):
        s += mpf(j*j)/(i*(M*M*i*i-j*j))
    # tail ~ j^2/M^2 * sum 1/i^3 (1 + j^2/(M^2 i^2)+...) : use zeta tails
    t3 = zeta(3) - sum(mpf(1)/i**3 for i in range(1, R+1))
    t5 = zeta(5) - sum(mpf(1)/i**5 for i in range(1, R+1))
    s += mpf(j*j)/M**2*t3 + mpf(j**4)/M**4*t5
    return s
def kernel(M):
    H1 = H(M, 1)
    v = 1 - log(M) + H1
    p = (v + log(M))/M
    w = [None]
    for k in range(1, M-1):
        w.append(max(mpf(0), mpf(1)/k - mpf(2)/M) + 2*(M-k)*(H(M, min(k, M-k)) - H1)/M**2)
    return p, v, w
def K(p, w, th):
    return p - sum(w[k]*cos(k*th) for k in range(1, len(w)))
def dK(p, w, th):
    return sum(k*w[k]*sin(k*th) for k in range(1, len(w)))
for M in list(range(4, 42, 2)) + [52, 68]:
    p, v, w = kernel(M)
    e1 = max(abs(K(p, w, 2*pi*j/M) - log(2*sin(pi*j/M))) for j in range(1, M))
    e2 = max(abs(dK(p, w, 2*pi*j/M) - cos(pi*j/M)/(2*sin(pi*j/M))) for j in range(1, M))
    e0 = abs(K(p, w, 0) - v)
    G = 4000
    mn = min(K(p, w, 2*pi*(g+mpf(1)/2)/G) - log(2*sin(pi*(g+mpf(1)/2)/G)) for g in range(G))
    print(M, "interp err %.1e deriv err %.1e K(0)-v %.1e  min(K-log) on grid %.3e  min w %.3e max w %.3f" % (e1, e2, e0, mn, min(w[1:]), max(w[1:])), flush=True)
