"""Proposal 2, tail coupling (n >= 7): are the moments m_k, n < k <= 2n+1, really the stated affine
functions of the unknown coefficients A_{n+1..14} of the palindromic H0?  Uses the proposal's own
Branch.tail (python -I, copy of its script) against moments computed from scratch (numpy roots)."""
import sys, random
sys.path.insert(0, sys.argv[1])
import numpy as np
sys.path.insert(0, sys.argv[2])
import t14_orig as T
random.seed(4)
worst = 0.0; cnt = 0
for trial in range(300):
    case = random.choice(['A0', 'A1', 'B0', 'B1']); L = random.randint(2, 9); mask = random.randrange(8)
    n = random.randint(7, 13); M = random.choice([32, 44, 56])
    A = [random.randint(-40, 200) for _ in range(14)]
    b0 = T.Branch(case, L, mask, M=M)
    A[0] = random.randint(b0.lo, b0.hi)
    br = T.Branch(case, L, mask, M=M, A=tuple(A[:n]))
    # true moments of all 28 roots of H0 in w = -z, then remove stripped orbits
    H0 = [L] + A + A[-2::-1] + [L]
    rts = np.roots(H0)
    for i, (const, row) in enumerate(br.tail):
        k = n+1+i
        true = float(np.real(np.sum((-rts)**k))) - br.rem[k]
        pred = const - br.rem[k] + sum(c*a for c, a in zip(row, A[n:]))
        scale = max(1.0, abs(true))
        worst = max(worst, abs(true-pred)/scale); cnt += 1
print('moments compared', cnt, 'worst relative difference %.2e' % worst)
