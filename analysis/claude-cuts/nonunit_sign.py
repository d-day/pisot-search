# Sanity check of the non-unit sign lemma on random Pisot polynomials with |c0|>=2.
# Claim: for s = sign(c0), D = P* - s P has leading coefficient c0 - s (|.| = |c0|-1),
# exactly d-2 roots on |z|=1 and one real reciprocal pair off the circle, and the
# pair "mass" a = -P*(x)/(x D'(x)) is negative with sum of all masses = (1+s c0)/(1-s c0).
import numpy as np, random
rng = random.Random(1)
def pisot_random(d, c0):
    # Brauer-type: z^d + a z^{d-1} + ... with |a| > 1 + sum|others| gives one dominant root
    while True:
        cs = [rng.randint(-2,2) for _ in range(d-2)]
        rest = sum(abs(c) for c in cs) + abs(c0)
        a = -(rest + 1 + rng.randint(0,2)) * rng.choice([1,-1])
        P = [1, a] + cs + [c0]          # descending
        r = np.roots(P)
        out = [x for x in r if abs(x) > 1 + 1e-9]
        if len(out) == 1 and abs(out[0].imag) < 1e-9 and min(abs(abs(x)-1) for x in r) > 1e-6:
            return np.array(P, dtype=float)
def check(P):
    d = len(P)-1; c0 = P[-1]; s = 1 if c0 > 0 else -1
    Ps = P[::-1]                          # P* descending
    D = Ps - s*P
    lead = D[0]
    r = np.roots(D)
    on = [z for z in r if abs(abs(z)-1) < 1e-7]
    off = [z for z in r if abs(abs(z)-1) >= 1e-7]
    dD = np.polyder(D)
    def mass(z): return -np.polyval(Ps, z)/(z*np.polyval(dD, z))
    circ = [mass(z).real for z in on]
    pair = [mass(z) for z in off]
    tot = sum(mass(z) for z in r)
    return dict(d=d, c0=int(c0), lead=int(round(lead)), n_on=len(on), off=[complex(round(z.real,4),round(z.imag,4)) for z in off],
                min_circle_mass=min(circ) if circ else None, pair_mass=[complex(round(m.real,5),round(m.imag,5)) for m in pair],
                total=complex(round(tot.real,6), round(tot.imag,6)), predicted=(1+s*c0)/(1-s*c0))
bad = 0
for trial in range(300):
    d = rng.randint(5, 16); c0 = rng.choice([2,-2,3,-3,4,5,-5,7])
    P = pisot_random(d, c0)
    r = check(P)
    ok = (abs(r['lead']) == abs(c0)-1 and r['n_on'] == d-2 and len(r['off']) == 2
          and all(abs(z.imag) < 1e-6 for z in r['off']) and r['min_circle_mass'] > 0
          and all(m.real < 0 for m in r['pair_mass']) and abs(r['total'].real - r['predicted']) < 1e-5)
    if not ok:
        bad += 1
        if bad < 5: print('FAIL', r)
    elif trial < 3: print('ok', r)
print('trials 300, failures', bad)

# Kronecker structure for |c0| = 2: D = P* - sign(c0) P is monic up to sign, so
# D = (product of cyclotomics) * (one Salem or reciprocal-quadratic factor)
from sympy import Poly, symbols, factor_list
z = symbols('z')
cnt = 0; shapes = {}
for trial in range(200):
    d = rng.randint(6, 18); c0 = rng.choice([2,-2])
    P = pisot_random(d, c0); s = 1 if c0 > 0 else -1
    D = [int(round(v)) for v in (P[::-1] - s*P)]
    c, fl = factor_list(Poly(D, z).as_expr())
    kinds = []
    for f, e in fl:
        p = Poly(f, z); rts = np.roots([float(v) for v in p.all_coeffs()])
        n_off = sum(abs(abs(x)-1) > 1e-7 for x in rts)
        kinds.append(('cyclo' if n_off == 0 else f'offcircle{n_off}', p.degree(), e))
    key = tuple(sorted(k[0] for k in kinds))
    shapes[key] = shapes.get(key, 0) + 1
print('|c0|=2 factor shapes of D (counts):')
for k, v in sorted(shapes.items(), key=lambda x: -x[1])[:10]: print(v, k)
