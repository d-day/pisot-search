"""Soundness test on REAL Pisot units (any trace):  python unit_test.py LIB units.json
 (1) exact integers: every lower bound of certify2.rules holds at the unit (|U(j)|, |W~(j)|, n >= 1);
 (2) the certificate search, run at the unit's own (t, case, L, mask, class, A_1), must NOT find an exclusion,
     and the unit's own root configuration must be feasible for its complete pattern."""
import sys, json, math
sys.path.insert(0, sys.argv[1])
import numpy as np
import rootgen as R
import certify2 as C
from qw_tools import peval, divexact

units = json.load(open(sys.argv[2]))
GR = tuple(g for g in sys.argv[3].split(',') if g and g != '-') if len(sys.argv) > 3 else ()
if len(sys.argv) > 5: units = units[int(sys.argv[4])::int(sys.argv[5])]      # slice i of n, for parallel runs
states = {}
nunits = bad_rules = bad_search = bad_point = searched = 0
minf = {}
for u in units:
    case, L, t, k = u['case'], u['L'], u['t'], u['k']
    Q, Wt = u['Q'], u['Wt']
    e, dl = C.CASES[case]
    mask = sum(1 << (j-1) for j in (1, 2, 3) if peval(Q, j) == 0)
    J = C.sites_of(mask)
    U = list(Q)
    for j in J: U = divexact(U, [1, -j])
    cls = (abs(peval(U, 0)) % 2, abs(peval(U, 1)) % 2)
    assert all(abs(peval(U, j)) % 2 == cls[j % 2] for j in range(5))
    nunits += 1
    rl = C.rules(case, mask, {}, cls)
    if rl is None:
        bad_rules += 1; print('RULES: impossible class occurs', u['P'], case, mask, cls); continue
    xmin, wmin, _xg, _wg = rl
    for g in GR:
        rq = C.resultant(tuple(Q), C.GROUPS[g]); rw = C.resultant(tuple(Wt), C.GROUPS[g])
        states[(g, 'q' if rq == 0 else ('w' if rw == 0 else 'n'))] = states.get((g, 'q' if rq == 0 else ('w' if rw == 0 else 'n')), 0) + 1
    okr = u['n'] >= 1
    for j in range(5):
        if abs(peval(U, j)) < xmin[j]: okr = False
    for j, w in wmin.items():
        if abs(peval(Wt, j)) < w: okr = False
    if not okr:
        bad_rules += 1; print('RULES violated', u['P'], case, L, mask, cls, [peval(U, j) for j in range(5)], [peval(Wt, j) for j in range(5)], wmin)
    A1 = 2*t*L + Q[1]
    C.TRACE_K = k
    # the unit's own configuration in its complete pattern
    y = np.sort(np.roots(Q).real); v = np.sort(np.roots(Wt).real)
    yf = np.array([r for r in y if min(abs(r - j) for j in J) > 1e-7]) if J else y
    if len(yf) != t - len(J): continue
    cuts = ['s1', 's2', 's3']
    counts = [int(np.sum((yf > a) & (yf < b))) for a, b in zip([0, 1, 2, 3], [1, 2, 3, 4])]
    try:
        pat0 = C.Pat(t, case, L, mask, {}, cuts, counts, {})
        wpos = {}
        for j in sorted(wmin):
            if 's%d' % j in pat0.rootpos or j == 0: continue
            wpos['s%d' % j] = int(np.sum(v < j))
        pat = C.Pat(t, case, L, mask, {}, cuts, counts, wpos)
    except AssertionError as ex:
        bad_point += 1; print('PATTERN of a real unit rejected:', ex, u['P'], case, mask, counts); continue
    x = np.concatenate([yf, v])
    names = ['n'] + ['X%d' % j for j in range(5)] + ['W%d' % j for j in sorted(wmin)]
    for nm in names:
        fac, atoms = pat.constraint(nm, rl)
        val = math.log(fac)
        for _d, i, j, c, sg in atoms:
            d = x[i] - (x[j] if j is not None else float(c))
            if d*sg <= 0: bad_point += 1; print('SIGN wrong at a real unit', nm, u['P']); break
            val += math.log(abs(d))
        else:
            minf[nm] = min(minf.get(nm, 9e9), val)
            if val < -1e-6: bad_point += 1; print('CONSTRAINT violated at a real unit', nm, val, u['P'], case, L, mask)
    if abs(float(pat.cv) - v.sum()) > 1e-6 or abs(float(pat.b1 - C.Fr(A1, L)) - yf.sum()) > 1e-6:
        bad_point += 1; print('EQUALITY wrong at a real unit', u['P'])
    if pat.empty(A1):
        bad_point += 1; print('EMPTY claimed for a real unit', u['P'])
    if t - len(J) < 1: continue
    s = R.Search(t, case, L, mask, cls, groups=GR)
    searched += 1
    try:
        exc, surv = s.decide(A1, A1)
    except RuntimeError as ex:
        print('search error', ex, u['P']); continue
    if exc:
        bad_search += 1
        print('EXCLUDED A REAL UNIT', u['P'], case, L, mask, cls, A1, 'leaves', len(s.records))
print('units %d: rule violations %d, own-configuration failures %d; searched %d, real units excluded %d' % (
    nunits, bad_rules, bad_point, searched, bad_search))
print('group states among the units:', states)
print('smallest constraint value at a real unit (>= 0 required):', {k: round(v, 6) for k, v in sorted(minf.items())})
