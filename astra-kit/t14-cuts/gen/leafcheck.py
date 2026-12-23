"""The leaf inequality (with the identity) on REAL Pisot units: slack must be >= 0 for every one.
Also reports the exact slack n^2 * (other integer factors) hides, to show how tight it is."""
import sys, json, math, collections
sys.path.insert(0, sys.argv[1])
import numpy as np
import pb, leaf

def Q_from_H0(H0):
    """H0 (leading first, palindromic, degree 2t) = z^t Q((z+1)^2/z)  ->  Q (leading first), exact integers."""
    t = (len(H0)-1)//2
    rem = list(H0)                      # coefficients, leading first, degree 2t
    Q = [0]*(t+1)
    # peel from the top: leading part of z^(t-k)(z+1)^(2k) is z^(t+k)
    from math import comb
    cur = {i: c for i, c in enumerate(rem[::-1])}        # ascending index -> coeff
    for k in range(t, -1, -1):
        c = cur.get(t+k, 0)
        Q[t-k] = c
        for i in range(2*k+1):
            cur[t-k+i] = cur.get(t-k+i, 0) - c*comb(2*k, i)
    assert all(v == 0 for v in cur.values()), 'H0 is not of the form z^t Q(2+z+1/z)'
    return Q

units = json.load(open(sys.argv[2]))
n = 0; worst = {}; bad = 0; tight = []; nontriv = []
for u in units:
    c, H0, L, case, mask, t = u['c'], u['H0'], u['L'], u['case'], u['mask'], u['t']
    try:
        Q = Q_from_H0(H0)
    except AssertionError:
        continue
    k = c[1]
    if t - bin(mask).count('1') < 1: continue          # nothing left after stripping
    # leaf.leaf builds pb.Cell with trace 2; redo F with the unit's own trace
    orig = pb.Cell
    pb.Cell = lambda name, L_, mask_, t=14, k_=k: orig(name, L_, mask_, t=t, k=k_)
    try:
        o = leaf.leaf(case[0], int(case[1]), t, L, Q)
    finally:
        pb.Cell = orig
    if o is None: continue
    assert o['mask'] == mask, (o['mask'], mask)
    n += 1
    key = (case, mask)
    if o['new'] < worst.get(key, (1e9,))[0]: worst[key] = (round(o['new'], 4), round(o['old'], 4), c)
    if o['lognum'] > 1e-9:
        nontriv.append((o['new'], o['lognum'], case, mask, c))
    if o['new'] < -1e-7:
        bad += 1; print('!!! REAL UNIT REJECTED', case, mask, L, t, o['new'], o['old'], c)
print('real units tested', n, 'rejected by the identity leaf test:', bad)
nontriv.sort()
print('units with numerator > 1:', len(nontriv), '; smallest slack among them: %.4f (log numerator %.3f, %s mask %d) %s' % nontriv[0])
print('  next:', [(round(a, 3), round(b, 2), c, m) for a, b, c, m, _ in nontriv[1:6]])
for k in sorted(worst): print(k, 'smallest slack new %.4f (old %.4f)' % worst[k][:2], worst[k][2])
