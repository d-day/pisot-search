# Component-integrality test (generalizes ASTRA Round 2 component lemma to L >= 2):
# a set J of monic (cyclotomic) factors of H with |Res(J, D/J)| = 1 carries a positive
# INTEGER total mass, and an EVEN one if J(1) is odd.
import json, sys
from sympy import Poly, symbols, factor_list, resultant, expand
z, y = symbols('z y')
fac = json.load(open('fac.json'))
d = json.load(open(sys.argv[1]))['amgm_survivors_stage1_certificates']
def Hpoly(Q, t, case, delta):
    q = Poly(Q, y).as_expr()
    A = expand(z**t * q.subs(y, 2 + z + 1/z))
    A = expand(A * (1 + z)**delta)
    if case == 'A': A = expand(A * (z - 1))
    return Poly(A, z)
stats = dict(n=0, with_monic_comp=0, killed=0)
examples = []
for s in d:
    H = Hpoly(s['Q'], s['t'], s['case'], s['delta'])
    c, fl = factor_list(H.as_expr())
    fs = [Poly(f, z) for f, e in fl]
    n = len(fs)
    # graph: link i-j if |Res| > 1; also mark factors linked to z (Res(f,z)=f(0)) or non-monic
    bad = [abs(f.LC()) != 1 or abs(f.eval(0)) != 1 for f in fs]
    adj = {i: set() for i in range(n)}
    for i in range(n):
        for j in range(i+1, n):
            if abs(resultant(fs[i].as_expr(), fs[j].as_expr(), z)) != 1:
                adj[i].add(j); adj[j].add(i)
    seen = set(); comps = []
    for i in range(n):
        if i in seen: continue
        stack = [i]; comp = set()
        while stack:
            k = stack.pop()
            if k in comp: continue
            comp.add(k); stack.extend(adj[k] - comp)
        seen |= comp; comps.append(comp)
    stats['n'] += 1
    floor = 0
    mon = []
    for comp in comps:
        if any(bad[k] for k in comp): continue
        J = Poly(1, z)
        for k in comp: J = J * fs[k]
        b = 2 if J.eval(1) % 2 == 1 else 1
        floor += b; mon.append((str(J.as_expr())[:40], b))
    if mon:
        stats['with_monic_comp'] += 1
        if floor > s['F0'] + 1e-12:
            stats['killed'] += 1
            if len(examples) < 5: examples.append((s['case'], s['t'], s['delta'], s['L'], s['F0'], mon))
print(stats)
for e in examples: print(e)
