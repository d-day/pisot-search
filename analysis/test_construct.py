import cmath, math

def mul(a, b):
    res = [0]*(len(a)+len(b)-1)
    for i, x in enumerate(a):
        for j, y in enumerate(b): res[i+j] += x*y
    return res

def add(a, b, sign=1):
    n = max(len(a), len(b))
    res = [0]*n
    for i in range(len(a)): res[i] += a[i]
    for i in range(len(b)): res[i] += sign*b[i]
    while len(res) > 1 and res[-1] == 0: res.pop()
    return res

def eval_poly(p, z):
    s = 0j
    for c in reversed(p): s = s*z + c
    return s

def durand_kerner(p, max_iter=6000, tol=1e-13):
    d = len(p) - 1
    lc = float(p[-1])
    q = [c / lc for c in p]
    roots = [cmath.exp(2j * math.pi * k / d + 0.123456j) * (0.9 + 0.2 * (k % 3)) for k in range(d)]
    for _ in range(max_iter):
        max_diff = 0.0
        for i in range(d):
            val = eval_poly(q, roots[i])
            denom = 1.0 + 0j
            for j in range(d):
                if i != j: denom *= (roots[i] - roots[j])
            if abs(denom) < 1e-30:
                roots[i] += 1e-6 * cmath.exp(1j * i)
                continue
            delta = val / denom
            roots[i] -= delta
            if abs(delta) > max_diff: max_diff = abs(delta)
        if max_diff < tol: break
    return roots

def test_F(primes, m, a, b, c, verbose=False):
    # F(z) = -c*(1-z^2)/(a - b*z + a*z^2) + sum (1+z^p)/(1-z^p) - m*(1+z)/(1-z)
    # Note: require |b| > 2*a > 0, c > 0, sum(1/p) > m
    q = [a, -b, a]
    prods = [[1]*p for p in primes]
    prod_all = [1]
    for pr in prods:
        prod_all = mul(prod_all, pr)
    T = mul(mul(q, [-1, 1]), prod_all)
    S = mul(mul([-c, 0, c], [-1, 1]), prod_all)
    for idx, p in enumerate(primes):
        other = [1]
        for j, pr in enumerate(prods):
            if j != idx: other = mul(other, pr)
        one_plus_zp = [0]*(p+1)
        one_plus_zp[0] = -1
        one_plus_zp[p] = -1
        S = add(S, mul(mul(one_plus_zp, q), other))
    if m != 0:
        S = add(S, mul(mul([m, m], q), prod_all))
    
    # Try both P = S - T and P = S + T (remember P* = S+T, P = S-T; either could be monic!)
    for label, poly in [("S-T", add(S, T, -1)), ("S+T", add(S, T, 1))]:
        # strip trailing zeros
        while len(poly) > 1 and poly[-1] == 0:
            poly.pop()
        if len(poly) < 3 or poly[0] == 0:
            continue
        g = math.gcd(*[abs(x) for x in poly if x != 0])
        poly = [x // g for x in poly]
        if poly[-1] < 0:
            poly = [-x for x in poly]
        if poly[-1] != 1:
            continue
        if abs(poly[0]) < 2:
            continue
        tr = -poly[-2]
        if tr > 0:
            continue # only interested in trace <= 0!
        rs = durand_kerner(poly)
        out = [r for r in rs if abs(r) > 1.0 + 1e-6]
        on = [r for r in rs if abs(abs(r) - 1.0) <= 1e-6]
        if len(out) == 1 and len(on) == 0 and abs(out[0].imag) < 1e-6 and out[0].real > 1.0:
            print(f"HIT PISOT! {label} primes={primes} m={m} (a,b,c)=({a},{b},{c}) => deg={len(poly)-1} c0={poly[0]} tr={tr} beta={out[0].real:.6f}")
            if verbose or tr <= -1:
                print(f"   P = {poly}")

# Scan! A search of several minutes with no assertions, so it runs only by hand:
# `make test` imports this file and must not start it.
if __name__ == '__main__':
    prime_sets = [
        [2], [2, 3], [2, 3, 5], [2, 3, 5, 7], [2, 3, 5, 7, 11], [2, 3, 5, 7, 13],
        [3, 5, 7], [2, 5, 7], [2, 3, 7], [2, 3, 5, 11], [2, 3, 5, 7, 11, 13]
    ]
    for primes in prime_sets:
        s_inv = sum(1.0/p for p in primes)
        r = len(primes)
        for m in [0, 1]:
            if s_inv <= m + 1e-9:
                continue
            for a in range(1, 6):
                # We need P*(0) = +-1 or P(0) = +-1, so c = a*(r - m +- 1) +- 2 (or +- 1)
                c_cands = set()
                for shift in [-1, 1]:
                    for delta in [-2, -1, 1, 2]:
                        cv = a * (r - m + shift) + delta
                        if cv > 0:
                            c_cands.add(cv)
                for b in list(range(-12, -2*a)) + list(range(2*a + 1, 13)):
                    for c in c_cands:
                        test_F(primes, m, a, b, c)
