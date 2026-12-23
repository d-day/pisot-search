"""Level-2 soundness test on REAL Pisot units:  python unit_test2.py LIB units.json [GROUPS] [i n]
 (1) exact: A_1, A_2 read off H_0 = z^t Q(2 + z + 1/z) computed by polynomial arithmetic; certify2.c2_of(A_1, A_2)
     equals the sum of the squares of the roots of Q (Newton, exact); A_2 lies in certify2.a2_range(A_1);
 (2) the level-2 search at the unit's own (t, case, L, mask, class, A_1) and its own A_2 must NOT exclude it."""
import sys, json
sys.path.insert(0, sys.argv[1])
import rootgen as R
import certify2 as C
from qw_tools import peval, divexact
units = json.load(open(sys.argv[2]))
GR = tuple(g for g in sys.argv[3].split(',') if g and g != '-') if len(sys.argv) > 3 else ()
if len(sys.argv) > 5: units = units[int(sys.argv[4])::int(sys.argv[5])]
def pmul(a, b):
    r = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b): r[i + j] += x * y
    return r
n = bad_id = bad_search = searched = errors = 0
for u in units:
    case, L, t, k, Q = u['case'], u['L'], u['t'], u['k'], [int(c) for c in u['Q']]
    if t < 2: continue
    n += 1
    H = [0] * (2 * t + 1)                      # z^t Q(2 + z + 1/z) = sum_k q_k z^k (z + 1)^(2(t - k)), descending
    for kq, q in enumerate(Q):
        term = [1]
        for _ in range(2 * (t - kq)): term = pmul(term, [1, 1])
        for i, c in enumerate(term): H[kq + i] += q * c
    assert H[0] == L and H == H[::-1], 'H_0 is not palindromic'
    A1, A2 = H[1], H[2]
    c2 = C.c2_of(t, L, A1, A2)
    exact = C.Fr(Q[1] * Q[1], L * L) - C.Fr(2 * Q[2], L)
    bmin, bmax = C.a2_range(t, L, A1)
    if c2 != exact or not (bmin <= A2 <= bmax):
        bad_id += 1; print('IDENTITY fails at a real unit', u['P'], A1, A2, c2, exact, bmin, bmax); continue
    mask = sum(1 << (j - 1) for j in (1, 2, 3) if peval(Q, j) == 0)
    J = C.sites_of(mask)
    U = list(Q)
    for j in J: U = divexact(U, [1, -j])
    if t - len(J) < 1: continue
    cls = (abs(peval(U, 0)) % 2, abs(peval(U, 1)) % 2)
    C.TRACE_K = k
    s = R.Search2(t, case, L, mask, cls, A1, groups=GR, maxnodes=20000)
    searched += 1
    try:
        exc, surv = s.decide2(A2, A2)
    except Exception as ex:
        errors += 1; print('search error', repr(ex)[:120], u['P'][:8]); continue
    if exc:
        bad_search += 1; print('EXCLUDED A REAL UNIT AT LEVEL 2', u['P'], case, L, mask, cls, A1, A2)
print('units %d: identity failures %d; searched %d, errors %d (counted as not excluded), real units excluded %d' % (n, bad_id, searched, errors, bad_search))
