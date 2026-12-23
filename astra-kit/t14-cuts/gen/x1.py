import sys, json, math
sys.path.insert(0, sys.argv[1])
import numpy as np
import pb, t14_orig
# 1. cross-check my 'old' variant against the proposal's score at its own witnesses (root, peak A1)
mx = 0
n = 0
for line in open(sys.argv[2]):
    d = json.loads(line)
    if d['L'] not in (9, 6, 4): continue
    b = t14_orig.Branch(d['case'], d['L'], d['mask'], d['M'], d['degree'])
    x = d['witness']
    val, _ = b.score(x)
    opt, a = b.peak
    cell = pb.Cell(d['case'], d['L'], d['mask'])
    mine = pb.bound(cell, 'old', d['M'], math.exp(x[0]), x[1:6], x[6:], cell.moments([a]), a)
    # the proposal has no parity bonus for B1/A0 endpoint numerators; mine may be lower there
    mx = max(mx, mine - val); n += 1
    if abs(mine - val) > 1e-6:
        print('diff', d['case'], d['L'], d['mask'], round(val, 6), round(mine, 6))
print('compared', n, 'max (mine - proposal)', mx)
