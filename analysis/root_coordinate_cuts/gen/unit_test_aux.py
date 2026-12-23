"""Real-unit test for the auxiliary polynomials:
     python unit_test_aux.py LIB units.json POLYS [SETS [MAXNODES [slice nslices]]]
 POLYS: "all" or a comma list (c8,c12,...).  SETS: "-" or sets separated by ';' (none;c5,c7,c8,c12;c5,c7,c11).
 Set T14CUTS_M3=1 to let the search use the residue split modulo 3 (section 14).
 (1) For every unit and every polynomial q_g of POLYS, alone: its state from exact resultants; the unit's own
     root configuration in the pattern that declares q_g with cuts at all its roots must be accepted, must not
     be "empty", every sign the pattern claims must hold, and every constraint value (n, X_j, W_j, XG, WG)
     must agree with the same quantity computed in exact integers (so it is >= 0).  The parity class used is
     the class of the pattern's own U (after dividing out q_g in state q), as in certify2.qlabels.
 (2) For every set of SETS: the certificate search at the unit's own (t, case, L, mask, class, A_1) must not
     find an exclusion.  A search that runs out of nodes is counted as "not decided", not as a pass."""
import sys, json, math
sys.path.insert(0, sys.argv[1])
import numpy as np
import rootgen as R
import certify2 as C
from qw_tools import peval, divexact
from decimal import Decimal, getcontext
getcontext().prec = 60


def polish(poly, roots):
    """the float roots of an integer polynomial, refined by Newton steps in 60-digit arithmetic"""
    P = [Decimal(int(c)) for c in poly]; n = len(P) - 1
    dP = [P[i] * (n - i) for i in range(n)]
    def ev(q, x):
        r = Decimal(0)
        for c in q: r = r * x + c
        return r
    out = []
    for r in roots:
        x = Decimal(float(r))
        for _ in range(9):
            d = ev(dP, x)
            if d == 0: break
            x -= ev(P, x) / d
        out.append(x)
    return sorted(out)


def dln(fr):
    fr = C.Fr(fr)
    return (Decimal(fr.numerator) / Decimal(fr.denominator)).ln()


units = json.load(open(sys.argv[2]))
POLYS = sorted(C.GROUPS) if sys.argv[3] == 'all' else [g for g in sys.argv[3].split(',') if g and g != '-']
SETS = [tuple(x for x in s.split(',') if x and x != 'none') for s in sys.argv[4].split(';') if s and s != '-'] if len(sys.argv) > 4 else []
MX = int(sys.argv[5]) if len(sys.argv) > 5 else 3000
if len(sys.argv) > 7: units = units[int(sys.argv[6])::int(sys.argv[7])]
TOL = Decimal('1e-18')       # the points of the auxiliary polynomials are known to 2^-90 only
bad = dict(rules=0, pattern=0, sign=0, value=0, equality=0, empty=0, label=0, m3=0)
nm3 = 0
nconf = 0; states = {}; worst = 0.0
for u in units:
    case, L, t, k = u['case'], u['L'], u['t'], u['k']
    Q, Wt = [int(c) for c in u['Q']], [int(c) for c in u['Wt']]
    mask = sum(1 << (j - 1) for j in (1, 2, 3) if peval(Q, j) == 0)
    J = C.sites_of(mask)
    U0 = list(Q)
    for j in J: U0 = divexact(U0, [1, -j])
    cls0 = (abs(peval(U0, 0)) % 2, abs(peval(U0, 1)) % 2)
    A1 = 2 * t * L + Q[1]
    C.TRACE_K = k
    v = np.sort(np.roots(Wt).real)
    # residue states modulo 3 (section 14): exact integers.  The unit's own state must be one of the three
    # children of the split, and the lower bounds that rules() attaches to it must hold.
    y0 = np.sort(np.roots(U0).real) if len(U0) > 1 else np.array([])
    cnt0 = tuple(int(np.sum((y0 > a) & (y0 < a + 1))) for a in range(4))
    for arg, (a, b) in C.M3PAIRS.items():
        ua, ub = peval(U0, a), peval(U0, b)
        M3 = C.M3MOD[arg]
        st3 = '%d%d' % (abs(ua) % M3, abs(ub) % M3)
        nm3 += 1
        if (ua - ub) % M3:
            bad['m3'] += 1; print('M3: U(a) != U(b) mod 3 ?!', u['P'], arg, ua, ub)
        rl3 = C.rules(case, mask, {arg: st3}, cls0)
        if rl3 is None or abs(ua) < rl3[0][a] or abs(ub) < rl3[0][b]:
            bad['m3'] += 1; print('M3: bound violated at a real unit', u['P'], case, mask, arg, st3, ua, ub, rl3 and rl3[0])
        kids = C.children(t, case, L, mask, ((), ('s1', 's2', 's3'), cnt0, ()), ('g', arg))
        if sum(cnt0) != t - len(J) or st3 not in [dict(kk[0])[arg] for kk in kids]:
            bad['m3'] += 1; print('M3: the state of a real unit is not a child of the split', u['P'], case, mask, arg, st3, cnt0, [dict(kk[0])[arg] for kk in kids])
    for g in POLYS:
        q = C.GROUPS[g]
        if len(q) - 1 > t + 2: continue                      # cannot be declared in so small a pattern; state n only
        st = 'q' if C.resultant(tuple(U0), q) == 0 else ('w' if C.resultant(tuple(Wt), q) == 0 else 'n')
        states[(g, st)] = states.get((g, st), 0) + 1
        U = divexact(U0, list(q)) if st == 'q' else U0
        cls = (abs(peval(U, 0)) % 2, abs(peval(U, 1)) % 2)
        if st == 'q' and cls not in C.qlabels(cls0, g):
            bad['label'] += 1; print('LABEL: class of U/q not among qlabels', u['P'], g, cls0, cls)
        rl = C.rules(case, mask, {g: st}, cls)
        if rl is None:
            bad['rules'] += 1; print('RULES: impossible class occurs', u['P'], case, mask, g, st, cls); continue
        xmin, wmin, xg, wg = rl
        gp = [float(C.PT[p][0]) for p in C.GPTS[g]]
        yf = np.sort(np.roots(U).real) if len(U) > 1 else np.array([])
        Wf = divexact(Wt, list(q)) if st == 'w' else Wt
        vf = np.sort(np.roots(Wf).real) if len(Wf) > 1 else np.array([])
        cuts = sorted(['s1', 's2', 's3'] + list(C.GPTS[g]), key=lambda p: float(C.PT[p][0]))
        edges = [0.0] + [float(C.PT[p][0]) for p in cuts] + [4.0]
        counts = [int(np.sum((yf > a) & (yf < b))) for a, b in zip(edges, edges[1:])]
        try:
            pat0 = C.Pat(t, case, L, mask, {g: st}, cuts, counts, {})
            wpos = {}
            for j in sorted(wmin):
                p = 's%d' % j
                if p in pat0.rootpos or j == 0: continue
                wpos[p] = int(np.sum(v < j))
            if st == 'n':
                for p, x in zip(C.GPTS[g], gp): wpos[p] = int(np.sum(v < x))
            pat = C.Pat(t, case, L, mask, {g: st}, cuts, counts, wpos)
            assert not pat.impossible, 'pattern marked impossible'
        except (AssertionError, C.Incomplete) as ex:
            bad['pattern'] += 1; print('PATTERN of a real unit rejected:', repr(ex), u['P'], case, mask, g, st, counts); continue
        nconf += 1
        x = polish(U, yf) + polish(Wf, vf)
        if len(x) != pat.n:
            bad['pattern'] += 1; print('PATTERN: wrong number of free roots', u['P'], g, st, len(x), pat.n); continue
        exact = {'n': abs(u['n'])}
        for j in range(5): exact['X%d' % j] = C.Fr(abs(peval(U, j)), xmin[j])
        for j, w in wmin.items(): exact['W%d' % j] = C.Fr(abs(peval(Wt, j)), w)
        if g in xg: exact['XG' + g] = abs(C.resultant(tuple(U), q))
        if g in wg: exact['WG' + g] = abs(C.resultant(tuple(Wt), q))
        for nm, ex in exact.items():
            if ex < 1:
                bad['value'] += 1; print('EXACT value below 1 at a real unit', nm, ex, u['P'], case, L, mask, g, st); continue
            fac, atoms = pat.constraint(nm, rl)
            val = dln(fac); ok = True
            dec = lambda fr: Decimal(C.Fr(fr).numerator) / Decimal(C.Fr(fr).denominator)
            for a in atoms:
                if a[0] == 'd':
                    ds = [(x[a[1]] - (x[a[2]] if a[2] is not None else dec(a[3])), a[4])]
                else:
                    ds = [(x[a[1]] - dec(C.PT[p][0]), sg) for p, sg in zip(C.GPTS[a[2]], a[3])]
                for d, sg in ds:
                    if d * sg <= 0: ok = False
                    else: val += abs(d).ln()
            if not ok:
                bad['sign'] += 1; print('SIGN wrong at a real unit', nm, u['P'], case, L, mask, g, st); continue
            dev = abs(val - dln(ex)); worst = max(worst, float(dev))
            if dev > TOL * (1 + abs(val)):
                bad['value'] += 1; print('VALUE differs from the exact one', nm, float(val), float(dln(ex)), u['P'], case, L, mask, g, st)
        nyf = len(yf)
        if abs(float(pat.cvf) - float(sum(x[nyf:]))) > 1e-9 or abs(float(pat.b1 - C.Fr(A1, L)) - float(sum(x[:nyf]))) > 1e-9:
            bad['equality'] += 1; print('EQUALITY wrong at a real unit', u['P'], g, st)
        if pat.empty(A1):
            bad['empty'] += 1; print('EMPTY claimed for a real unit', u['P'], g, st)
print('units %d, polynomials %s' % (len(units), ','.join(POLYS)))
print('own configurations checked %d, residue states checked %d; failures %s; largest |value - exact| %.2e' % (nconf, nm3, bad, worst))
print('states met (polynomial, state): %s' % sorted(states.items()))
for gs in SETS:
    searched = excl = undec = 0
    for u in units:
        case, L, t, k = u['case'], u['L'], u['t'], u['k']
        Q = [int(c) for c in u['Q']]
        mask = sum(1 << (j - 1) for j in (1, 2, 3) if peval(Q, j) == 0)
        J = C.sites_of(mask)
        if t - len(J) < 1: continue
        U0 = list(Q)
        for j in J: U0 = divexact(U0, [1, -j])
        cls0 = (abs(peval(U0, 0)) % 2, abs(peval(U0, 1)) % 2)
        A1 = 2 * t * L + Q[1]
        C.TRACE_K = k
        s = R.Search(t, case, L, mask, cls0, groups=gs, maxnodes=MX)
        searched += 1
        try:
            exc, surv = s.decide(A1, A1)
        except RuntimeError:
            undec += 1; continue
        if exc:
            excl += 1; print('EXCLUDED A REAL UNIT', u['P'], case, L, mask, cls0, A1, 'set', gs, 'records', len(s.records))
    print('search with %s: searched %d, not decided within %d nodes %d, REAL UNITS EXCLUDED %d' % (','.join(gs) or '(none)', searched, MX, undec, excl), flush=True)
