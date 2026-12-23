#!/usr/bin/env python3
"""
Verify claim 4 (L=1 cyclotomic scan), trace -2.

Setup (from handoff, taken as given):
  c0=+1: T=P*-P = z(z-1)A, deg A = d-3, L=1, A reciprocal, roots simple on |z|=1
  c0=-1: S=P*+P = -z A,    deg A = d-2, L=1, A reciprocal, roots simple on |z|=1
Kronecker: A monic integer, all roots on unit circle, A(0)=1 (reciprocal, lc 1)
  => A = prod_{n in D} Phi_n, distinct n (simple roots), n>=2
     (Phi_1=z-1 is anti-reciprocal; all Phi_n, n>=2, are reciprocal;
      in c0=+1 case Phi_1 would also double the root z=1 of T).
  deg A = sum phi(n) <= 35  (d<=38 for c0=+1; d<=37 for c0=-1).
  phi(n)<=35 => prime factors p of n satisfy (p-1)|phi(n) => p<=31, and
  n/phi(n)=prod p/(p-1) <= prod_{p<=31} p/(p-1)=6.5423 => n<=228.

a1 = A'(0) = coeff of z. Reciprocal => = coeff of z^{m-1} = -sum roots
   = -sum_{n in D} mu(n)   (sum of primitive n-th roots = mu(n), n>=2).
F0 = 2*a1-7 (c0=+1),  2*a1-5 (c0=-1)   [L=1 in handoff formulas]

AM-GM LB: for each irreducible factor g=Phi_n (e=phi(n), lc=1),
  sum_{g(zeta)=0} r_zeta >= e / (prod |D'(zeta)|)^{1/e},
  D=T (c0=+1) or S (c0=-1), plus r_1 >= 1/|A(1)| for c0=+1.
At a root zeta of A:  c0=+1: |T'(zeta)| = |zeta-1|*|A'(zeta)|;
                      c0=-1: |S'(zeta)| = |A'(zeta)|.
A'(zeta)=Phi_n'(zeta)*prod_{m in D, m!=n} Phi_m(zeta), so
  prod_{Phi_n(zeta)=0}|A'(zeta)|
      = |disc(Phi_n)| * prod_{m!=n} |Res(Phi_n,Phi_m)|,
  prod |zeta-1| = |Phi_n(1)|.
Exact ingredients (all verified against sympy below for every n,m in range):
  |disc(Phi_n)| = n^phi(n) / prod_{p|n} p^{phi(n)/(p-1)}
  Res(Phi_n,Phi_m) = p^{phi(min)} if max/min = p^k (prime power, k>=1), else 1
                     (for n!=m; Apostol)
  Phi_n(1) = p if n=p^k prime power, else 1   (n>1)
Scan in float (log domain); top candidates recomputed exactly (big ints + mpmath).
Also: Phi_1-included variant scan (violates reciprocity; c0=+1 also double root).
"""
import json, math, time
from fractions import Fraction
from math import gcd

import mpmath as mp
mp.mp.dps = 80

t0 = time.time()

def phi(n):
    return sum(1 for k in range(1, n + 1) if gcd(k, n) == 1)

def prime_factors(n):
    fs, d = {}, 2
    while d * d <= n:
        while n % d == 0:
            fs[d] = fs.get(d, 0) + 1; n //= d
        d += 1 if d == 2 else 2
    if n > 1: fs[n] = fs.get(n, 0) + 1
    return fs

def mu(n):
    if n == 1: return 1
    fs = prime_factors(n)
    if any(e > 1 for e in fs.values()): return 0
    return (-1) ** len(fs)

def phi_at_1(n):
    if n == 1: return 0
    fs = prime_factors(n)
    return next(iter(fs)) if len(fs) == 1 else 1

def disc_abs(n):
    if n == 1: return 1
    e = phi(n)
    # exponent e/(p-1) is an integer for p|n (incl. n=2: e=1, p-1=1)
    val = Fraction(n ** e, 1)
    for p in prime_factors(n):
        assert e % (p - 1) == 0, (n, p, e)
        val /= p ** (e // (p - 1))
    assert val.denominator == 1
    return int(val)

def is_prime_power_ratio(a, b):
    """return p if a/b = p^k, k>=1, else None. Assume a>b, b|a needed."""
    if a % b: return None
    r = a // b
    fs = prime_factors(r)
    return next(iter(fs)) if len(fs) == 1 else None

def resultant_cyc(n, m):
    if n == m: return 0
    if n == 1: return phi_at_1(m)
    if m == 1: return phi_at_1(n)
    lo, hi = min(n, m), max(n, m)
    p = is_prime_power_ratio(hi, lo)
    return p ** phi(lo) if p else 1

NS = [n for n in range(2, 229) if phi(n) <= 35]
assert max(NS) == 120 and len(NS) == 63, (len(NS), max(NS))
PHI = {n: phi(n) for n in NS}
MU = {n: mu(n) for n in NS}
LOGDISC = {n: math.log(disc_abs(n)) for n in NS}
LOGPHI1 = {n: math.log(phi_at_1(n)) for n in NS}
LOGRES = {(n, m): math.log(resultant_cyc(n, m)) for n in NS for m in NS if n != m}

# ---------- exact verification of ingredients vs sympy ----------
from sympy import symbols, cyclotomic_poly, resultant as sp_resultant, discriminant, Poly
z = symbols('z')
polys = {n: cyclotomic_poly(n, z) for n in NS}
for n in NS:
    p = Poly(polys[n], z)
    assert p.degree() == PHI[n] and p.all_coeffs()[0] == 1 and p.all_coeffs()[-1] == 1
    assert abs(int(discriminant(polys[n], z))) == disc_abs(n), n
    assert int(polys[n].subs(z, 1)) == phi_at_1(n), n
    # sum of roots = -coeff z^{e-1} = mu(n)  (e>=2; n=2: root -1, mu=-1)
    assert -int(p.all_coeffs()[1]) == MU[n], n
    # reciprocal: z^e Phi_n(1/z) == Phi_n(z)
    assert Poly(z**PHI[n] * polys[n].subs(z, 1/z), z) == p, n
npairs = 0
for i, n in enumerate(NS):
    for m in NS[i+1:]:
        assert abs(int(sp_resultant(polys[n], polys[m], z))) == resultant_cyc(n, m), (n, m)
        npairs += 1
print(f"ingredients verified vs sympy: {len(NS)} cyclotomics, {npairs} resultant pairs, "
      f"{time.time()-t0:.1f}s")

# ---------- scan ----------
def lb_float(D, case):
    """D: tuple of n>=2. case '+' or '-'."""
    total = 0.0
    for n in D:
        e = PHI[n]
        logprod = LOGDISC[n] + sum(LOGRES[(n, m)] for m in D if m != n)
        if case == '+': logprod += LOGPHI1[n]
        total += e * math.exp(-logprod / e)
    if case == '+':
        total += 1.0 / math.prod(phi_at_1(n) for n in D) if D else 1.0
    return total

def lb_exact(D, case):
    """Exact-integer prod|D'| per factor, mpmath sum. Returns (LB, per-factor list)."""
    terms = []
    for n in D:
        e = PHI[n]
        prod = disc_abs(n)
        for m in D:
            if m != n: prod *= resultant_cyc(n, m)
        if case == '+': prod *= phi_at_1(n)
        terms.append((n, e, prod, e * mp.power(mp.mpf(prod), mp.mpf(-1) / e)))
    total = sum(t[3] for t in terms)
    r1 = None
    if case == '+':
        a1_at1 = math.prod(phi_at_1(n) for n in D) if D else 1
        r1 = mp.mpf(1) / a1_at1
        total += r1
    return total, terms, r1

results = {}   # case -> list of (slack, deg, D, a1, F0, LB)
counts_by_deg = {}
subsets = []
def rec(i, deg, D):
    subsets.append((deg, tuple(D)))
    for j in range(i, len(NS)):
        n = NS[j]
        if deg + PHI[n] <= 35:
            D.append(n); rec(j + 1, deg + PHI[n], D); D.pop()
rec(0, 0, [])
for deg, D in subsets:
    counts_by_deg[deg] = counts_by_deg.get(deg, 0) + 1
print(f"subsets deg<=35: {len(subsets)} (incl. empty); by degree: "
      f"{[counts_by_deg.get(d,0) for d in range(36)]}")

for case, f0off in [('+', 7), ('-', 5)]:
    rows = []
    for deg, D in subsets:
        a1 = -sum(MU[n] for n in D)
        F0 = 2 * a1 - f0off
        LB = lb_float(D, case)
        rows.append((F0 - LB, deg, D, a1, F0, LB))
    rows.sort(reverse=True)
    results[case] = rows
    surv = [r for r in rows if r[0] >= 0]
    print(f"\n=== c0={case}1, L=1: survivors (LB<=F0) among {len(rows)} subsets: {len(surv)}")
    for slack, deg, D, a1, F0, LB in surv:
        d = deg + 3 if case == '+' else deg + 2
        print(f"  d={d} degA={deg} D={list(D)} a1={a1} F0={F0} LB={LB:.6f} slack={slack:.6f}")
    print("  top-8 by slack overall:")
    for slack, deg, D, a1, F0, LB in rows[:8]:
        d = deg + 3 if case == '+' else deg + 2
        print(f"    d={d} degA={deg} D={list(D)} a1={a1} F0={F0} LB={LB:.6f} slack={slack:.6f}")
    for maxdeg, label in [(34, 'degA<=34'), (35, 'degA=35 only')]:
        sub = [r for r in rows if r[1] <= maxdeg] if maxdeg == 34 else [r for r in rows if r[1] == 35]
        sub.sort(reverse=True)
        print(f"  best slack {label}: {sub[0][0]:.6f} at D={list(sub[0][2])} "
              f"(degA={sub[0][1]}, F0={sub[0][4]}, LB={sub[0][5]:.6f}); "
              f"2nd: {sub[1][0]:.6f} D={list(sub[1][2])}")

# exact recomputation of top candidates + claimed survivor
print("\n=== exact recomputation (big-int prod|D'|, 80-digit mpmath) ===")
exact_out = {}
for case in '+-':
    cands = []
    seen = set()
    for r in results[case][:5] + [r for r in results[case] if r[0] >= 0]:
        if r[2] not in seen:
            seen.add(r[2]); cands.append(r)
    for slack, deg, D, a1, F0, LBf in cands:
        LB, terms, r1 = lb_exact(D, case)
        print(f"c0={case}1 D={list(D)} degA={deg} a1={a1} F0={F0} "
              f"LB_exact={mp.nstr(LB, 15)} slack={mp.nstr(F0-LB, 15)}"
              + (f" r1>={mp.nstr(r1,10)}" if r1 is not None else ""))
        for n, e, prod, term in terms:
            print(f"    Phi_{n}: e={e} prod|D'|={prod} term={mp.nstr(term, 12)}")
        exact_out[f"{case}:{','.join(map(str,D))}"] = {
            "degA": deg, "a1": a1, "F0": F0, "LB": mp.nstr(LB, 20),
            "slack": mp.nstr(F0 - LB, 20)}

# ---------- direct check on A2 / A1 via sympy Res(Phi_p, D') ----------
print("\n=== direct sympy check: A2=[2][3][5][7][11][13], A1=[2][3][5][7] ===")
def bracket(p):  # [p] = 1+z+...+z^{p-1} = Phi_p for prime p
    return sum(z**k for k in range(p))
for name, primes in [("A2", [2,3,5,7,11,13]), ("A1", [2,3,5,7])]:
    A = Poly(1, z)
    for p in primes: A = A * Poly(bracket(p), z)
    a1 = int(A.all_coeffs()[-2])  # coeff of z^1
    print(f"{name}: degA={A.degree()} a1=A'(0)={a1} A(1)={int(A.eval(1))} A(-1)={int(A.eval(-1))} "
          f"A(0)={int(A.eval(0))} reciprocal={Poly(z**A.degree()*A.as_expr().subs(z,1/z),z)==A}")
    for case in '+-':
        Dpoly = z*(z-1)*A.as_expr() if case == '+' else -z*A.as_expr()
        Dp = Poly(Dpoly, z).diff().as_expr()
        tot = mp.mpf(0)
        for p in primes:
            res = abs(int(sp_resultant(polys[p], Dp, z)))  # = prod |D'(zeta)|, Phi_p monic
            e = p - 1
            term = e * mp.power(mp.mpf(res), mp.mpf(-1)/e)
            tot += term
            print(f"  c0={case}1 Phi_{p}: prod|D'|={res} term={mp.nstr(term,12)}")
        if case == '+':
            tot += mp.mpf(1)/int(A.eval(1))
            print(f"  c0=+1 r1>=1/A(1)=1/{int(A.eval(1))}")
        F0 = 2*a1 - (7 if case == '+' else 5)
        print(f"  c0={case}1 LB_direct={mp.nstr(tot,15)} F0(trace-2 formula)={F0} "
              f"slack={mp.nstr(F0-tot,15)}")

# ---------- sanity: trace -1 analogue (budget formula inferred, not in handoff) ----------
# Pattern F0 = 2*a1-(2k+3) (c0=+1), 2*a1-(2k+1) (c0=-1) gives k=2 handoff values;
# for k=1: c0=+1 F0=2*a1-5, degA=d-3<=13 for d<=16; c0=-1 F0=2*a1-3, degA<=14.
print("\n=== sanity: trace-1 analogue with inferred F0 (2a1-5 / 2a1-3) ===")
for case, off, maxdeg in [('+', 5, 13), ('-', 3, 14)]:
    rows = []
    for deg, D in subsets:
        if deg > maxdeg: continue
        a1 = -sum(MU[n] for n in D); F0 = 2 * a1 - off
        LB = lb_float(D, case)
        rows.append((F0 - LB, deg, D, a1, F0, LB))
    rows.sort(reverse=True)
    surv = [r for r in rows if r[0] >= 0]
    print(f"c0={case}1 degA<={maxdeg}: {len(rows)} subsets, survivors {len(surv)}: "
          + "; ".join(f"D={list(r[2])} degA={r[1]} F0={r[4]} LB={r[5]:.6f} slack={r[0]:.6f}"
                      for r in surv)
          + f" | best non-survivor slack {rows[len(surv)][0]:.6f} D={list(rows[len(surv)][2])}")

# ---------- Phi_1 variant (reciprocity-violating) ----------
print("\n=== variant: Phi_1 allowed (n=1 in D) ===")
print("c0=+1: T=z(z-1)A then has double root z=1, D'(1)=0, r1 bound infinite: no survivors.")
# c0=-1: formulas extend: mu(1)=1, disc=1, Res(Phi_1,Phi_m)=Phi_m(1), Res(Phi_n,Phi_1)=Phi_n(1)
rows = []
for deg, D in subsets:
    if deg + 1 > 35: continue
    D1 = (1,) + D
    a1 = -1 - sum(MU[n] for n in D)
    F0 = 2 * a1 - 5
    LB = 1.0 / (math.prod(phi_at_1(n) for n in D) if D else 1)  # Phi_1 factor, e=1
    for n in D:
        e = PHI[n]
        logprod = LOGDISC[n] + LOGPHI1[n] + sum(LOGRES[(n, m)] for m in D if m != n)
        LB += e * math.exp(-logprod / e)
    rows.append((F0 - LB, deg + 1, D1, a1, F0, LB))
rows.sort(reverse=True)
surv = [r for r in rows if r[0] >= 0]
print(f"c0=-1 with Phi_1: {len(rows)} subsets degA<=35, survivors: {len(surv)}; "
      f"best slack {rows[0][0]:.6f} at D={list(rows[0][2])} F0={rows[0][4]} LB={rows[0][5]:.6f}")

print(f"\ntotal time {time.time()-t0:.1f}s")
with open("results.json", "w") as f:
    json.dump({"n_subsets": len(subsets), "counts_by_deg": counts_by_deg,
               "exact": exact_out,
               "survivors": {c: [{"degA": r[1], "D": list(r[2]), "a1": r[3],
                                  "F0": r[4], "LB_float": r[5], "slack_float": r[0]}
                                 for r in results[c] if r[0] >= 0] for c in '+-'},
               "top8": {c: [{"degA": r[1], "D": list(r[2]), "a1": r[3], "F0": r[4],
                             "LB_float": r[5], "slack_float": r[0]} for r in results[c][:8]]
                        for c in '+-'}},
              f, indent=1)
print("wrote results.json")
