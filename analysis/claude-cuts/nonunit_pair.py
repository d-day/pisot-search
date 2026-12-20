# For true Pisot (beta>0) non-units, s=sign(c0), D=P*-sP: check location of the off-circle pair.
# Prediction: if D(-1) != 0 (d odd & c0>=2, or d even & c0<=-2) the pair is negative (x < -1).
import numpy as np, random
rng = random.Random(7)
def gen(d, c0):
    while True:
        cs = [rng.randint(-2,2) for _ in range(d-2)]
        a = -(sum(map(abs,cs)) + abs(c0) + 1 + rng.randint(0,3))   # beta ~ |a| > 0
        P = np.array([1, a] + cs + [c0], dtype=float)
        r = np.roots(P); out = [x for x in r if abs(x) > 1+1e-9]
        if len(out)==1 and out[0].real > 1 and abs(out[0].imag)<1e-9 and min(abs(abs(x)-1) for x in r)>1e-6:
            return P
from collections import Counter
res = Counter()
for _ in range(600):
    d = rng.randint(5,17); c0 = rng.choice([2,3,4,6,-2,-3,-4,-6]); s = 1 if c0>0 else -1
    P = gen(d,c0); D = P[::-1] - s*P
    r = np.roots(D); off = [z for z in r if abs(abs(z)-1) > 1e-7]
    x = max(off, key=abs).real
    forced = abs(np.polyval(D,-1)) < 1e-6
    res[(('c0>0' if c0>0 else 'c0<0'), ('d even' if d%2==0 else 'd odd'), 'D(-1)=0' if forced else 'D(-1)!=0', 'x<-1' if x < -1 else 'x>1')] += 1
for k,v in sorted(res.items()): print(v, k)
