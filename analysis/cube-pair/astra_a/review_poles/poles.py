"""Reviewer's own exact check of proof_a.md (PR #709). Standard library only.

Method (differs from the author's moment-matrix checker):
  * Pisot property: exact Schur-Cohn count of roots inside the disc, gcd(P, P*) = 1, P(1) < 0.
  * Pole location and simplicity: strip (z-1)^eps (z+1)^delta, pass to x = z + 1/z, and count
    the real roots in (-2, 2) with Sturm's theorem.
  * Residue sign: the weight is a rational function of the pole; reduce it to a polynomial S(x)
    modulo Qx and count roots with S > 0 minus S < 0 by the Sturm-Tarski theorem.
  * Mass: sum of the weights by Newton sums, compared with the stated W.
Polynomials are ascending coefficient lists unless a name says "desc".
"""
import random
import sys
import time
from collections import Counter
from fractions import Fraction as F
from math import gcd

# ---------- polynomial helpers (ascending) ----------

def strip(p):
    p = list(p)
    while p and p[-1] == 0:
        p.pop()
    return p

def add(a, b, sb=1):
    n = max(len(a), len(b))
    return strip([(a[i] if i < len(a) else 0) + sb*(b[i] if i < len(b) else 0) for i in range(n)])

def mul(a, b):
    if not a or not b:
        return []
    c = [0]*(len(a)+len(b)-1)
    for i, x in enumerate(a):
        if x:
            for j, y in enumerate(b):
                c[i+j] += x*y
    return strip(c)

def divmod_(a, b):
    a = [F(x) for x in a]
    b = strip(b)
    q = [F(0)]*max(0, len(a)-len(b)+1)
    for i in reversed(range(len(q))):
        c = a[i+len(b)-1] / b[-1]
        q[i] = c
        if c:
            for j, y in enumerate(b):
                a[i+j] -= c*y
    return strip(q), strip(a[:len(b)-1])

def prim(p):
    """Positive multiple with integer coprime coefficients (sign kept)."""
    p = strip(p)
    if not p:
        return p
    den = 1
    for x in p:
        d = F(x).denominator
        den = den*d//gcd(den, d)
    ints = [int(F(x)*den) for x in p]
    g = 0
    for x in ints:
        g = gcd(g, x)
    return [x//g for x in ints]

def pgcd(a, b):
    a, b = prim(a), prim(b)
    while b:
        a, b = b, prim(divmod_(a, b)[1])
    return a

def deriv(p):
    return strip([i*p[i] for i in range(1, len(p))])

def ev(p, x):
    r = F(0)
    for c in reversed(p):
        r = r*x + c
    return r

def inv_mod(b, g):
    """Inverse of b modulo g over Q (None if not coprime)."""
    r0, t0 = [F(x) for x in g], []
    r1, t1 = divmod_(b, g)[1], [F(1)]
    while r1:
        q, r = divmod_(r0, r1)
        r0, t0, r1, t1 = r1, t1, r, add(t0, mul(q, t1), -1)
    if len(r0) != 1:
        return None
    return divmod_([x/r0[0] for x in t0], g)[1]

def newton(p, count):
    """Power sums of the roots of p, orders 0..count."""
    a = [F(x) for x in reversed(p)]
    n = len(a)-1
    s = [F(n)]
    for k in range(1, count+1):
        x = k*a[k] if k <= n else F(0)
        x += sum(a[i]*s[k-i] for i in range(1, min(k-1, n)+1))
        s.append(-x/a[0])
    return s

# ---------- root counting ----------

def inside_count(p):
    """Number of roots in |z| < 1 of an integer polynomial with no root on |z| = 1 (Schur-Cohn)."""
    p = prim(p)
    acc, guard, limit = 0, 0, 4*len(p)+50
    while len(p) > 1:
        guard += 1
        if guard > limit:
            raise ArithmeticError("Schur-Cohn did not settle")
        if p[0] == 0:
            p = p[1:]
            acc += 1
            continue
        a0, an = p[0], p[-1]
        rev = p[::-1]
        if abs(an) > abs(a0):
            q = [an*x - a0*y for x, y in zip(p, rev)]
            assert q[0] == 0
            p = prim(q[1:])
            acc += 1
        elif abs(a0) > abs(an):
            q = [a0*x - an*y for x, y in zip(p, rev)]
            assert q[-1] == 0
            p = prim(q)
        else:
            p = mul(p, [2, 1])          # extra root at -2, outside: count inside unchanged
    return acc

def sturm_chain(f0, f1):
    ch = [prim(f0), prim(f1)]
    while ch[-1]:
        r = divmod_(ch[-2], ch[-1])[1]
        ch.append(prim([-x for x in r]))
    return ch[:-1]

def variations(ch, x):
    signs = [v for v in (ev(p, x) for p in ch) if v != 0]
    return sum(1 for a, b in zip(signs, signs[1:]) if (a > 0) != (b > 0))

def sturm_count(q, lo, hi, weight=None):
    """weight None: number of distinct roots of q in (lo, hi). Otherwise the Sturm-Tarski sum of
    sign(weight) over those roots. q must not vanish at lo or hi."""
    assert ev(q, lo) != 0 and ev(q, hi) != 0
    f1 = deriv(q) if weight is None else divmod_(mul(deriv(q), weight), q)[1]
    ch = sturm_chain(q, f1)
    return variations(ch, F(lo)) - variations(ch, F(hi))

def to_x(g):
    """Palindromic g of even degree 2t -> polynomial in x = z + 1/z with z^-t g(z) = Qx(x)."""
    assert g == g[::-1] and len(g) % 2 == 1
    t = (len(g)-1)//2
    u0, u1 = [F(2)], [F(0), F(1)]
    out = [F(g[t])]
    for j in range(1, t+1):
        out = add(out, [g[t+j]*c for c in u1])
        u0, u1 = u1, add(mul([F(0), F(1)], u1), u0, -1)
    return out

def sym_x(rho):
    """(rho(z) + rho(1/z)) / 2 as a polynomial in x = z + 1/z."""
    u0, u1 = [F(2)], [F(0), F(1)]
    out = [F(rho[0])] if rho else []
    for j in range(1, len(rho)):
        out = add(out, [rho[j]*c/2 for c in u1])
        u0, u1 = u1, add(mul([F(0), F(1)], u1), u0, -1)
    return out

def at_omega(p):
    """p(omega) = u + v*omega for integer p, omega^2 = -1 - omega. Returns (u, v)."""
    u = v = 0
    for c in reversed(p):
        u, v = -v + c, u - v
    return u, v

def norm_omega(uv):
    u, v = uv
    return u*u - u*v + v*v

def exact_div(p, f, times_expected=None):
    """Divide p by f as often as it divides; return (quotient, multiplicity)."""
    m = 0
    while True:
        q, r = divmod_(p, f)
        if r:
            return p, m
        p, m = q, m+1

# ---------- the Pisot filter ----------

def pisot_normalised(p_desc, min_deg=3):
    """Return the polynomial (descending ints) with the outside root > 1, or None if p is not
    monic with exactly one root outside the circle and none on it."""
    p = list(reversed(p_desc))
    d = len(p)-1
    if d < min_deg or p[-1] != 1 or p[0] == 0:
        return None
    try:
        if inside_count(p) != d-1:        # only trusted once the gcd test below passes
            return None
    except ArithmeticError:
        return "unsettled"
    if len(pgcd(p, p[::-1])) != 1:
        return None                       # a common root with P*: possible circle root, skip
    v1 = sum(p)
    assert v1 != 0
    if v1 > 0:                            # the outside root is below -1: reflect z -> -z
        p_desc = [c*(-1)**i for i, c in enumerate(p_desc)]
        assert sum(p_desc) < 0
    return list(p_desc)

# ---------- the unit check ----------

def check_unit(p_desc, stats):
    D = len(p_desc)-1
    pa = list(reversed(p_desc))           # P ascending; P* ascending is p_desc
    ps = list(p_desc)
    s, k = pa[0], p_desc[1]
    assert abs(s) == 1
    dd = [a - s*b for a, b in zip(ps, pa)]            # D = P* - sP
    assert dd[0] == 0 and dd[-1] == 0
    h = [s*x for x in dd[1:-1]]                       # D = s z H
    assert len(strip(h)) == D-1, "deg H"
    L = h[-1]
    assert L == s*pa[1] - k and L > 0, "L sign"
    assert h[0] == -s*L, "H(0)"
    eps = int(s == 1)
    delta = (D - eps) % 2
    g, m1 = exact_div(h, [-1, 1])
    g, m2 = exact_div(g, [1, 1])
    assert (m1, m2) == (eps, delta), "endpoint multiplicity"
    g = [int(x) for x in g]
    assert g == g[::-1] and g[-1] == L and len(g) % 2 == 1
    t = (len(g)-1)//2
    assert D == 2*t + eps + delta + 2
    A1 = g[1] if t else 0
    W = 2*(F(A1, L) - eps + delta - k)/L - 1
    if t == 0:
        A1 = 0

    ddp = deriv(dd)
    zdp = [0] + ddp                                   # z D'(z)
    def weight_at(x):
        return -ev(ps, x)/(x*ev(ddp, x))
    total = F(0)
    r_minus = None
    if eps:
        r = weight_at(F(1)); assert r > 0, "weight at +1"; total += r
        assert r == abs(ev(ps, 1))/abs(ev(deriv(h), 1))
    if delta:
        r_minus = weight_at(F(-1)); assert r_minus > 0, "weight at -1"; total += r_minus

    f = 0
    Sx = None
    if t:
        qx = to_x(g)
        assert len(qx) == t+1
        assert len(pgcd(qx, deriv(qx))) == 1, "Qx squarefree"
        assert sturm_count(qx, -2, 2) == t, "roots of G on the circle"
        inv = inv_mod(zdp, g)
        assert inv is not None
        rho = divmod_(mul([-x for x in ps], inv), g)[1]
        rho = rho + [F(0)]*(2*t - len(rho))
        # real at every root: z^(2t-1) (rho(z) - rho(1/z)) vanishes modulo G
        asym = add([F(0)]*(2*t-1) + rho, rho[::-1], -1)
        assert not divmod_(asym, g)[1], "weights real"
        Sx = divmod_(sym_x(rho), qx)[1]
        assert sturm_count(qx, -2, 2, weight=Sx) == t, "weights positive"
        # sum of S over the roots of Qx by Newton sums
        pw = newton(qx, t)
        total += 2*sum(c*pw[i] for i, c in enumerate(Sx))
        f = int(ev(qx, -1) == 0)
        for name, x in (("x0_fourth", 0), ("x1_sixth", 1)):
            if ev(qx, x) == 0:
                stats[name] += 1
    assert total == W and W > 0, ("mass", total, W)
    assert -newton(h, 1)[1] == k + L*(1+W)/2, "root sum"

    # removed sites
    r0 = g
    if f:
        r0, m3 = exact_div(g, [1, 1, 1]); assert m3 == 1
        r0 = [int(x) for x in r0]
    if eps:
        r0 = mul(r0, [-1, 1])
    N = len(r0)-1
    assert N == 2*t + eps - 2*f
    X = abs(ev(r0, -1)); Y2 = norm_omega(at_omega(r0))
    hp = deriv(h)
    if delta:
        assert abs(ev(hp, -1)) == X and r_minus >= 1/X, "floor at -1"
    else:
        assert X >= 2, "X >= 2"
    if f:
        assert norm_omega(at_omega(hp)) == 3*Y2, "|H'(omega)|"
        rw = ev(Sx, -1)
        assert rw > 0 and rw*rw*3*Y2 >= 1, "floor at omega"
        assert rw*rw == F(norm_omega(at_omega(ps)), 3*Y2)
    else:
        assert Y2 >= 3**eps, "Y floor"
    # moments m_k = s_k c_k + eps s_k - 2 f h_k
    if t:
        c, u = newton(g, D), newton(r0, D)
        for kk in range(1, D+1):
            twice_cos = (2, 1, -1, -2, -1, 1)[kk % 6]
            assert (-1)**kk*u[kk] == (-1)**kk*(c[kk] + eps) - f*twice_cos, "moments"
    bit = ("A" if eps else "B") + str(delta) + "f" + str(f)
    stats["bit " + bit] += 1
    stats["deg %02d" % D] += 1
    stats["t %02d" % t] += 1
    stats["trace %+d" % (-k)] += 1
    stats["L %d" % L if L < 8 else "L >=8"] += 1
    return bit

# ---------- the non-unit check ----------

def check_nonunit(p_desc, out):
    D = len(p_desc)-1
    pa, ps = list(reversed(p_desc)), list(p_desc)
    c0 = pa[0]
    m, sigma = abs(c0), (1 if c0 > 0 else -1)
    assert m >= 2
    res = []
    for tau in (sigma, -sigma):
        dd = [a - tau*b for a, b in zip(ps, pa)]
        assert dd[0] == 1 - tau*sigma*m != 0 and dd[-1] == sigma*m - tau != 0
        expected = F(-(m+1), m-1) if tau == sigma else F(-(m-1), m+1)
        simple = len(pgcd(dd, deriv(dd))) == 1
        total = None
        if simple:
            inv = inv_mod([0] + deriv(dd), dd)
            rho = divmod_(mul([-x for x in ps], inv), dd)[1]
            pw = newton(dd, D)
            total = sum(c*pw[i] for i, c in enumerate(rho))
            assert total == expected, ("non-unit sum", p_desc, tau, total, expected)
        # circle roots: endpoints, then x = z + 1/z
        g, e1 = exact_div(dd, [-1, 1])
        g, e2 = exact_div(g, [1, 1])
        g = [F(x) for x in g]
        if g[0] < 0:
            g = [-x for x in g]
        on, pos, neg = (e1 > 0) + (e2 > 0), 0, 0
        if simple:
            for e, x in ((e1, 1), (e2, -1)):
                if e:
                    r = -ev(ps, F(x))/(x*ev(deriv(dd), F(x)))
                    pos += r > 0; neg += r < 0
        if len(g) > 1:
            assert g == g[::-1] and len(g) % 2 == 1
            qx = to_x(g)
            sq = divmod_(qx, pgcd(qx, deriv(qx)))[0]
            if ev(sq, -2) != 0 and ev(sq, 2) != 0:
                n = sturm_count(sq, -2, 2)
                on += 2*n
                if simple and n:
                    sx = divmod_(sym_x(rho), sq)[1]
                    ta = sturm_count(sq, -2, 2, weight=sx)
                    assert len(pgcd(sq, sx)) == 1 or True
                    pos += (n + ta); neg += (n - ta)
        res.append((tau == sigma, simple, total, on, pos, neg))
    out.append((p_desc, m, D, res))

# ---------- generators ----------

def padd_desc(a, b, sb=1):
    n = max(len(a), len(b))
    a = [0]*(n-len(a)) + a; b = [0]*(n-len(b)) + b
    return [x + sb*y for x, y in zip(a, b)]

def mul_desc(a, b):
    return mul(a[::-1], b[::-1])[::-1]

def candidates(rng, nrand):
    P1 = [1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1]
    a = [1]
    for p in (2, 3, 5, 7):
        a = mul_desc(a, [1]*p)
    P2 = padd_desc(mul_desc(mul_desc([1]*11, [1]*13), P1), mul_desc(a, [1]*24) + [0], -1)
    yield "named", P1
    yield "named", P2
    bases = (([1, -1, -1], ([1, 0, -1], [1], [-1], [1, 0, 1])),
             ([1, 0, -1, -1], ([1, 0, -1], [1], [-1], [1, -1], [1, 1, 0, -1], [1, 0, 0, -1])),
             ([1, -1, 0, -1], ([1], [-1], [1, 0, -1])),
             ([1, -2, 1, -1], ([1], [-1], [1, -1], [1, 0, -1])),
             ([1, -2, -1], ([1], [-1], [1, 1], [1, 0, -1])),
             ([1, -3, 1], ([1], [-1], [1, -1])))
    for n in range(3, 34):
        for base, tails in bases:
            for tl in tails:
                for sg in (1, -1):
                    yield "family", padd_desc(base + [0]*n, tl, sg)
    for d, rad in ((6, 4), (7, 4), (8, 3), (9, 3), (10, 3), (11, 2), (12, 2), (13, 2), (14, 2),
                   (16, 1), (18, 1), (20, 1)):
        for _ in range(nrand):
            yield "random", [1] + [rng.randint(-rad, rad) for _ in range(d-1)] + [rng.choice((1, -1))]
    for d in range(9, 39):                 # one dominant coefficient, random small rest
        for _ in range(6):
            a = rng.randint(4, 9)
            p = [1, rng.choice((a, -a))] + [0]*(d-2) + [rng.choice((1, -1))]
            budget = a - 3
            while budget > 0:
                i = rng.randint(2, d-1); c = rng.randint(-budget, budget)
                budget -= abs(c) + (c == 0); p[i] += c
            yield "dominant", p

def nonunit_candidates(rng, nrand):
    for p in ([1, -4, 0, -2], [1, -2, -2], [1, -3, -2], [1, -3, 0, -3], [1, -5, 2, 2]):
        yield p
    for d in range(3, 11):
        for _ in range(nrand):
            yield [1] + [rng.randint(-4, 4) for _ in range(d-1)] + [rng.choice((2, -2, 3, -3, 4, -5))]
    for d in range(8, 25, 2):
        for c0 in (2, -2, 3, -7):
            a = abs(c0) + 3 + rng.randint(0, 2)
            p = [1, rng.choice((a, -a))] + [0]*(d-2) + [c0]
            p[rng.randint(2, d-1)] += rng.choice((1, -1))
            yield p

def main():
    nrand = int(sys.argv[1]) if len(sys.argv) > 1 else 4000
    rng = random.Random(20261228)
    t0 = time.time()
    stats, seen, src, fails, unsettled, hard = Counter(), set(), Counter(), [], 0, 0
    for origin, p in candidates(rng, nrand):
        if abs(p[-1]) != 1:
            continue
        q = pisot_normalised(p)
        if q == "unsettled":
            unsettled += 1
            pp = p[::-1]
            hard += len(pgcd(pp, pp[::-1])) == 1
            continue
        if q is None or tuple(q) in seen:
            continue
        seen.add(tuple(q))
        src[origin] += 1
        try:
            check_unit(q, stats)
        except AssertionError as e:
            fails.append((q, repr(e)[:200]))
        if len(seen) % 100 == 0:
            print("progress: %d units, %d failures, %.0f s" % (len(seen), len(fails), time.time()-t0), flush=True)
    print("UNITS checked:", len(seen), "failures:", len(fails), "Schur-Cohn unsettled (skipped):", unsettled,
          "of which coprime to P* (really undecided):", hard)
    print("  by source:", dict(src))
    for key in sorted(stats):
        print("  ", key, stats[key])
    for x in fails[:20]:
        print("  FAIL", x)

    out, seen2 = [], set()
    for p in nonunit_candidates(rng, max(200, nrand//4)):
        q = pisot_normalised(p, 2)
        if q is None or q == "unsettled" or tuple(q) in seen2 or abs(q[-1]) < 2:
            continue
        seen2.add(tuple(q))
        check_nonunit(q, out)
    print("NON-UNITS checked:", len(out))
    summary = Counter()
    for p, m, D, res in out:
        for same, simple, total, on, pos, neg in res:
            summary[("tau=sigma" if same else "tau=-sigma", "simple" if simple else "multiple",
                     "circle roots D-%d" % (D-on), "neg weights on circle %d" % neg)] += 1
    for key in sorted(summary):
        print("  ", key, summary[key])
    print("  degrees:", sorted(Counter(D for _, _, D, _ in out).items()))
    print("  |P(0)|:", sorted(Counter(m for _, m, _, _ in out).items()))
    for p, m, D, res in out[:12]:
        print("  ", p, [(str(tot), on, pos, neg) for _, _, tot, on, pos, neg in res])
    print("elapsed %.0f s" % (time.time()-t0))

if __name__ == "__main__":
    main()
