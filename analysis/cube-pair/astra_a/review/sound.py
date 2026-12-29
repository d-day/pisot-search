# Reviewer soundness test: evaluate the kernel_a.md bounds on REAL Pisot units (any trace -k),
# where a sound necessary inequality must never go negative. Independent code (floats, numpy).
import sys, math, itertools, random
import numpy as np
from fractions import Fraction as Fr

Z3 = 1.2020569031595942
def Hs(M, j, _c={}):
    if (M, j) not in _c:
        R = 3000
        s = sum(j*j/(i*(M*M*i*i-j*j)) for i in range(1, R+1))
        t3 = Z3 - sum(1.0/i**3 for i in range(1, R+1))
        _c[M, j] = s + j*j/M**2*t3
    return _c[M, j]
def kern(M, _c={}):
    if M not in _c:
        H1 = Hs(M, 1); v = 1 - math.log(M) + H1; p = (v + math.log(M))/M
        w = [0.0] + [max(0.0, 1.0/k - 2.0/M) + 2*(M-k)*(Hs(M, min(k, M-k)) - H1)/M**2 for k in range(1, M-1)]
        _c[M] = (p, v, w)
    return _c[M]

def pdiv(a, r):  # divide descending int poly a by (z - r), exact
    out = [a[0]]
    for c in a[1:]:
        out.append(c + r*out[-1])
    assert out[-1] == 0, "not divisible"
    return out[:-1]
def xl(c, x):  # c*log(x) with 0 log 0 = 0
    return 0.0 if c == 0 else c*math.log(x)

def analyse(P):
    """P descending ints, monic. Returns dict of case data or None."""
    d = len(P)-1; s = P[-1]; k = P[1]
    Ps = P[::-1]
    D = [a - s*b for a, b in zip(Ps, P)]
    assert D[0] == 0 and D[-1] == 0
    H = D[1:-1]                      # degree d-2, descending
    if H[0] == 0: return None
    eps = 1 if s == 1 else 0
    delta = (d-2-eps) % 2
    t = (d-2-eps-delta)//2
    G = H
    if eps: G = pdiv(G, 1)
    if delta: G = pdiv(G, -1)
    if G[0] < 0: G = [-x for x in G]
    assert G == G[::-1] and len(G) == 2*t+1
    L = G[0]
    # f: divisibility by z^2+z+1
    rem = list(G)
    for i in range(len(rem)-2):
        q = rem[i]; rem[i+1] -= q; rem[i+2] -= q; rem[i] = 0
    f = 1 if rem[-1] == 0 and rem[-2] == 0 else 0
    return dict(d=d, s=s, k=k, eps=eps, delta=delta, t=t, G=G, L=L, f=f, H=H, D=D, Ps=Ps)

def poles(info):
    z = np.roots(np.array(info['H'], dtype=float))
    Dp = np.polyder(np.array(info['D'], dtype=float))
    r = -np.polyval(np.array(info['Ps'], dtype=float), z)/(z*np.polyval(Dp, z))
    return z, r

def bound_terms(info, lam, mu, eta=None, variant=None):
    """Return (const, offsets function) for kernel_a s2 (eta None) or s3. variant = deliberately broken control."""
    eps, delta, t, L, f, k = (info[x] for x in ('eps', 'delta', 't', 'L', 'f', 'k'))
    M = 2*t; A1 = info['G'][1]
    W = 2*A1/L**2 - 2*(k+eps-delta)/L - 1
    if variant == 'massA1forA0' : W = 2*A1/L**2 - 2*k/L - 1
    Dg = M + eps + delta + 2
    a = delta + lam; b = 2*f + mu
    p, v, w = kern(M)
    if eta is None:
        N = M + eps - 2*f
        if variant == 'Noff': N = M - 2*f
        T = N + (a+b)/2; S = a*a/4 + b*b/8; I = b*b*math.log(3)/16
        J = N + delta*lam + f*mu; U = Dg + N + lam + mu - J
        E = xl(lam, lam) if delta else -lam*math.log(2)
        if variant == 'X4' and not delta: E = -lam*math.log(4)
        if f: E += xl(mu, mu*math.sqrt(3)/2)
        else: E += -eps*mu*math.log(3)/2
        if variant == 'Y3' and not f: E += -mu*math.log(3)/2   # pretends Y>=3^{(eps+1)/2}
        if variant == 'cube3' and f: E += mu*math.log(math.sqrt(3))*(-1)  # mu log(mu/2): drops sqrt3
        off = lambda kk: (0 if variant == 'noeps' else eps*(-1)**kk) + a/2 + (mu/2 - f)*math.cos(kk*math.pi/3)
    else:
        assert eps
        dch = 1 + eta
        N = M - 2*f
        T = N + (a+b+dch)/2; S = (a*a+dch*dch)/4 + b*b/8
        I = (b*b/16 + b*dch/4)*math.log(3) + (a*dch/2)*math.log(2)
        J = N + delta*lam + f*mu + eta; U = Dg + N + lam + mu + eta - J
        E = delta*xl(lam, 2*lam) + f*xl(mu, 3*mu/2) + xl(eta, 2**delta*3**f*eta)
        off = lambda kk: a/2 + (mu/2 - f)*math.cos(kk*math.pi/3) + (dch/2)*(-1)**kk
    if W <= 0: return None
    const = p*T*T - v*(N+S) - I + U*math.log(L) + J*math.log(L*W/J) + E
    return const, off, w, W

GRID = [0, 0.5, 1, 2, 4, 6, 10, 16, 24]
ETAS = [None, 0, 1/64, 0.5, 1, 3]
PICKS = [(6, 0), (10, 28), (20, 0), (16, 16), (12, 20), (16, 10), (6, 24), (24, 4), (4, 2), (4, 4), (4, 32), (40, 40)]
PAIRS = [(l, m) for l in GRID for m in GRID] + PICKS
VARS = [None, 'massA1forA0', 'Noff', 'X4', 'Y3', 'cube3', 'noeps']

def test(P, stats):
    info = analyse(P)
    if info is None or info['t'] < 2: return
    eps, delta, t, L, f = (info[x] for x in ('eps', 'delta', 't', 'L', 'f'))
    z, r = poles(info)
    assert np.max(np.abs(np.abs(z)-1)) < 1e-6, "poles off circle"
    assert np.max(np.abs(r.imag)) < 1e-6 and np.min(r.real) > 0, ("residue not positive", P)
    Wn = float(np.sum(r.real))
    A1 = info['G'][1]
    Wf = 2*A1/L**2 - 2*(info['k']+eps-delta)/L - 1
    assert abs(Wn-Wf) < 1e-6*(1+abs(Wf)), ("mass formula", P, Wn, Wf)
    gz = np.roots(np.array(info['G'], dtype=float))
    M = 2*t
    c = [None] + [float(np.sum(gz**kk).real) for kk in range(1, M-1)]
    key = "AB"[1-eps] + str(delta) + "f" + str(f)
    stats.setdefault(key, dict(n=0, minB=1e9, arg=None, Lset=set(), tset=set()))
    st = stats[key]; st['n'] += 1; st['Lset'].add(L); st['tset'].add(t)
    if t >= 13: stats.setdefault('BIG', []).append((key, t, L))
    for var in VARS:
        for lam, mu in PAIRS:
            if True:
                for eta in ETAS:
                    if eta is not None and (not eps or var is not None): continue
                    bt = bound_terms(info, lam, mu, eta, var)
                    if bt is None: continue
                    B, off, w, W = bt
                    for j in range(1, M-1):
                        y = (-1)**j*c[j] + off(j)
                        B -= w[j]*y*y
                        if var is None:
                            if j < t and B < st['minB']:
                                st['minB'] = B; st['arg'] = (P, lam, mu, eta, j)
                            if B < -1e-7:
                                stats.setdefault('VIOL', []).append((key, P, lam, mu, eta, j, B))
                        elif j == t-1:
                            if B < -1e-7: stats.setdefault('ctl_'+var, set()).add(tuple(P))
                            break

def is_pisot_unit_batch(C):
    """C: (n,d+1) int array descending monic. returns mask of Pisot (1 root outside, rest strictly inside)."""
    n, d1 = C.shape; d = d1-1
    comp = np.zeros((n, d, d))
    comp[:, 0, :] = -C[:, 1:]
    idx = np.arange(d-1)
    comp[:, idx+1, idx] = 1
    ev = np.abs(np.linalg.eigvals(comp))
    out = (ev > 1+1e-7).sum(axis=1); mid = ((ev >= 1-1e-7) & (ev <= 1+1e-7)).sum(axis=1)
    return (out == 1) & (mid == 0)

def cyc(p):  # [p] = 1+z+...+z^{p-1}
    return [1]*p
def pmul(a, b):
    out = [0]*(len(a)+len(b)-1)
    for i, x in enumerate(a):
        for j, y in enumerate(b): out[i+j] += x*y
    return out
def padd(a, b, sb=1):
    n = max(len(a), len(b)); a = [0]*(n-len(a))+a; b = [0]*(n-len(b))+b
    return [x+sb*y for x, y in zip(a, b)]

if __name__ == "__main__":
    rng = np.random.default_rng(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
    nper = int(sys.argv[2]) if len(sys.argv) > 2 else 200000
    stats = {}; seen = set(); polys = []
    # named examples
    P1 = [1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1]
    A1p = pmul(pmul(cyc(2), cyc(3)), pmul(cyc(5), cyc(7)))
    P2 = padd(pmul(pmul(cyc(11), cyc(13)), P1), pmul([1, 0], pmul(A1p, cyc(24))), -1)
    for nm, P in (("McKee-Smyth deg16 trace -1", P1), ("P_2 deg38 trace -2", P2)):
        ok = is_pisot_unit_batch(np.array([P]))[0]
        info = analyse(P)
        print(nm, "Pisot:", bool(ok), "deg", len(P)-1, "k", P[1], "case", "AB"[1-info['eps']]+str(info['delta']), "t", info['t'], "L", info['L'], "f", info['f'], flush=True)
        if ok: polys.append(P)
    # families z^n * base +- tail
    for n in range(3, 34):
        for base, tails in (([1, -1, -1], ([1, 0, -1], [1], [-1], [1, 0, 1])), ([1, 0, -1, -1], ([1, 0, -1], [1], [-1], [1, -1], [1, 1, 0, -1], [1,0,0,-1])),
                            ([1, -1, 0, -1], ([1], [-1], [1, 0, -1])), ([1,-2,1,-1],([1],[-1],[1,-1],[1,0,-1])), ([1,-2,-1],([1],[-1],[1,1],[1,0,-1])), ([1,-3,1],([1],[-1],[1,-1]))):
            for tl in tails:
                for sg in (1, -1):
                    P = padd(base + [0]*n, tl, sg)
                    if abs(P[-1]) == 1 and is_pisot_unit_batch(np.array([P]))[0]: polys.append(P)
    print("named+family Pisot units:", len(polys), flush=True)
    # random small-coefficient search
    for d, rad in ((6, 4), (7, 4), (8, 3), (9, 3), (10, 3), (11, 2), (12, 2), (13, 2), (14, 2), (16, 1), (18, 1), (20, 1)):
        C = rng.integers(-rad, rad+1, size=(nper, d+1)); C[:, 0] = 1; C[:, -1] = rng.choice([-1, 1], size=nper)
        m = is_pisot_unit_batch(C)
        got = [list(map(int, row)) for row in C[m]]
        print("deg", d, "random Pisot units found", len(got), flush=True)
        polys += got
    polys2 = []
    for P in polys:
        rt = np.roots(np.array(P, dtype=float)); th = rt[np.argmax(np.abs(rt))]
        if th.real < 0: P = [c*(-1)**i for i, c in enumerate(P)]
        polys2.append(P)
    for P in polys2:
        if tuple(P) in seen: continue
        seen.add(tuple(P))
        try:
            test(P, stats)
        except AssertionError as e:
            stats.setdefault('ASSERT', []).append((P, str(e)[:200]))
    print("distinct tested:", len(seen))
    for key in sorted(stats):
        st = stats[key]
        if isinstance(st, dict):
            print(key, "n=%d" % st['n'], "t in", sorted(st['tset']), "L in", sorted(st['Lset'])[:12], "min B_j (j<t) = %.3e" % st['minB'], "at", st['arg'])
        elif key == 'BIG':
            from collections import Counter
            print("t>=13 examples by (bit,t,L):", sorted(Counter(st).items()))
        elif key == 'VIOL':
            print("VIOLATIONS", len(st)); [print("  ", x) for x in st[:20]]
        elif key == 'ASSERT':
            print("ASSERTS", len(st)); [print("  ", x) for x in st[:20]]
        else:
            print(key, "control variant goes negative on", len(st), "real Pisot units")
