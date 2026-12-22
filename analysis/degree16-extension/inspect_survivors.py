# Rebuild P from each SURVIVOR / P_outside_1 pair and describe it exactly.
# usage: python3 inspect_survivors.py notes.jsonl   (needs python-flint)
import sys, json
from flint import fmpz_poly, ctx
ctx.prec = 200
N = 9
W = [1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1]
def lift(c, s):
    q = sum((fmpz_poly([1, 1]) ** (2 * (N - i))) * fmpz_poly([0] * i + [1]) * c[i] for i in range(N + 1))
    return q * fmpz_poly([s, 1])
seen = {}
for line in open(sys.argv[1]):
    n = json.loads(line)
    if n['kind'] not in ('SURVIVOR', 'P_outside_1'):
        continue
    key = (tuple(n['a']), tuple(n['b']))
    seen.setdefault(key, []).append(n['kind'])
for (a, b), kinds in seen.items():
    F = lift(list(a), -1) + lift(list(b), 1)
    co = [int(x) // 2 for x in F.coeffs()]
    while co[0] == 0:
        co = co[1:]
    P = fmpz_poly(co)
    desc = [int(x) for x in reversed(P.coeffs())]
    roots = [(r, m) for r, m in P.complex_roots()]
    out = [r for r, m in roots if abs(r) > 1]
    others = max(float(abs(r).mid()) for r, m in roots if not abs(r) > 1)
    print('kinds:', kinds)
    print('  a =', list(a)); print('  b =', list(b))
    print('  P (x^d..x^0) =', desc)
    print('  degree', P.degree(), ' trace', -desc[1], ' P(0) =', desc[-1], ' is P_1:', desc == W)
    print('  factor:', P.factor())
    print('  roots outside:', out, ' max |other| =', others)
