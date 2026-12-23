"""certify.py (exact intervals) vs pb.py (float): same number?"""
import sys, random, time
sys.path.insert(0, sys.argv[1])
from fractions import Fraction as Fr
import numpy as np
import pb, certify
random.seed(5)
worst = 0.0; n = 0; t0 = time.time()
for trial in range(60):
    case = random.choice(['A0', 'A1', 'B0', 'B1']); L = random.randint(2, 9); mask = random.randrange(8)
    variant = random.choice(['old', 'circ', 'disc']); M = random.choice([12, 24, 36, 48])
    cf = pb.Cell(case, L, mask); ce = certify.Cell(14, case, L, mask)
    assert (cf.lo, cf.hi, cf.N, cf.deg) == (ce.lo, ce.hi, ce.N, ce.deg)
    tau = Fr(random.randint(5, 4000), 16)
    lam = [Fr(random.randint(0, 600), 8) for _ in range(5)]
    if variant != 'old':
        lam = [max(l, Fr(2)) if j in cf.J else l for j, l in enumerate(lam)]
    deg = random.randint(0, M-2)
    P = [Fr(random.randint(-400, 400), 512) for _ in range(deg+1)]
    W = certify.Witness(ce, variant, M, tau, lam, [P])
    for rep in range(4):
        nfix = random.randint(1, min(6, M-2))
        A = [random.randint(cf.lo, cf.hi)] + [random.randint(-60, 400) for _ in range(nfix-1)]
        ex = float(W.upper(A))
        fl = pb.bound(cf, variant, M, float(tau), [float(x) for x in lam], [float(x) for x in P], cf.moments(A), A[0])
        d = abs(ex-fl)/max(1.0, abs(fl)); worst = max(worst, d); n += 1
        if d > 1e-8: print('MISMATCH', case, L, mask, variant, M, A, ex, fl)
print('compared', n, 'evaluations; worst relative difference %.3e; %.1fs' % (worst, time.time()-t0))
# interval sanity: logs and kernel
import math
for x in (Fr(1,7), Fr(3), Fr(1000001, 1000), Fr(2)):
    iv = certify.ln(x); assert iv.lower() <= iv.upper(); assert abs(float(iv.upper())-math.log(x)) < 1e-14
    print('ln', x, 'width %.2e' % float(iv.upper()-iv.lower()))
p, v, w = certify.kernel(48)
pf, vf, wf = pb.kernel(48)
print('kernel M=48: p width %.2e, |p-pf| %.2e, |v-vf| %.2e, max|w-wf| %.2e, max w width %.2e' % (
    float(p.upper()-p.lower()), abs(float(p.upper())-pf), abs(float(v.upper())-vf),
    max(abs(float(w[k].upper())-wf[k]) for k in range(1, 47)), max(float(w[k].upper()-w[k].lower()) for k in range(1, 47))))
