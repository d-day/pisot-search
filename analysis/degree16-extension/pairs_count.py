# Count parity-matched candidate pairs (a in A_S, b in B_{S+2}, a == b mod 2 coefficientwise),
# the input to the paper's three exclusion tests. Benchmark only.
# usage: python3 pairs_count.py N dir Smin Smax
import sys, os
from collections import Counter
N, d, smin, smax = int(sys.argv[1]), sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
def load(name):
    p = os.path.join(d, name)
    if not os.path.exists(p):
        return None
    return [tuple(int(x) & 1 for x in l.split()) for l in open(p)]
total = 0
for S in range(smin, smax + 1):
    A = load('exact_deg%d_S%d.txt' % (N, S))
    B = load('exactB_deg%d_S%d.txt' % (N, S + 2))
    if A is None or B is None:
        print('S_a=%d: missing lists' % S); continue
    cb = Counter(B)
    n = sum(cb[a] for a in A)
    total += n
    print('S_a=%d |A|=%d |B_%d|=%d parity-matched pairs=%d' % (S, len(A), S + 2, len(B), n))
print('total pairs', total)
