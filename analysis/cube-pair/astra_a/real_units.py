"""Real Pisot units through the A1B0 and A0 cube-pair bound of kernel_a.md section 2.

Standard library only. Used by analysis/test_cube_pair_real_units_a.py and by
real_units_gen.py, which writes the fixed data file real_units_a.txt.

What each step proves, and how:

- Pisot unit (exact): monic, constant term +-1, and the Schur-Cohn form
  (p*(z)p*(w) - p(z)p(w)) / (1 - zw) of P is nonsingular with exactly one negative
  eigenvalue. Nonsingular means P has no root on the unit circle and no pair of roots
  z, 1/conj(z); then the form has as many positive eigenvalues as P has roots inside
  the circle and as many negative ones as outside (Schur-Cohn, Krein-Naimark). The
  signs come from the leading principal minors (Jacobi's rule), computed by
  fraction-free Gaussian elimination (Bareiss) in exact integers.
- Outside root theta > 1 (exact): P(1) < 0. Otherwise theta < -1 and the mass
  identity has the other sign (REVIEW.md), so such a unit is refused.
- Poles on the circle (exact): G = z^t Q(2 + z + 1/z), and Q has t simple roots in the
  open interval (0, 4) by a Sturm sequence, with Q(0) and Q(4) nonzero. So H, which is
  G times (z-1)^eps (z+1)^delta, has 2t + eps + delta simple roots on the circle.
- Residues and the mass formula (floating point, tolerance 1e-6 as review/sound.py):
  each root of Q is isolated exactly, bisected to about 1e-18 with exact signs, and the
  residues -P*(z) / (z D'(z)) are summed in complex floats.
- Score (exact intervals): kernel_a.md section 2's B_j at the section 5 picks, built from
  check_a.py's own log and kernel enclosures; score_bounds equals check_a.scores exactly
  at trace -2 (the test checks this).
"""
import cmath
import math
import os
import sys
from fractions import Fraction as Q

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_a  # noqa: E402  (ASTRA's checker, read-only)

CASES = {"A1": (1, 1), "B0": (0, 0), "A0": (1, 0), "B1": (0, 1)}
CASE_OF = {v: k for k, v in CASES.items()}


class Reject(Exception):
    """The polynomial cannot be used; the message says why."""


# ---------- integer polynomials, descending coefficient lists ----------

def peval(P, x):
    v = 0
    for c in P:
        v = v * x + c
    return v


def pdiv_linear(a, r):
    """Divide descending a by (z - r) exactly; Reject if it does not divide."""
    out = [a[0]]
    for c in a[1:]:
        out.append(c + r * out[-1])
    if out[-1] != 0:
        raise Reject("not divisible by z - %d" % r)
    return out[:-1]


def pderiv(P):
    d = len(P) - 1
    return [c * (d - i) for i, c in enumerate(P[:-1])]


# ---------- Pisot test: Schur-Cohn form, exact ----------

def schur_cohn(P):
    """(roots inside, roots outside) of descending integer P, or None if the form is
    singular or a leading minor is zero in both orders tried."""
    a = list(reversed(P))  # ascending
    n = len(a) - 1
    b = list(reversed(a))  # p*(z) ascending
    N = [[b[i] * b[j] - a[i] * a[j] for j in range(n + 1)] for i in range(n + 1)]
    S = [[0] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            S[i][j] = N[i][j] + (S[i - 1][j - 1] if i and j else 0)
    inertia = _inertia(S)
    if inertia is None:
        return None
    pos, neg = inertia
    return pos, neg


def _inertia(S):
    """(positive, negative) eigenvalue counts of a symmetric integer matrix, or None if it
    is singular. Symmetric elimination by exact congruences (Sylvester's law of inertia):
    a nonzero diagonal pivot contributes its sign and leaves its Schur complement; if every
    remaining diagonal entry is zero, adding row and column j to i (a unimodular congruence)
    makes A_ii = 2 A_ij nonzero. Fraction-free (Bareiss): the stored matrix is the Schur
    complement times the previous pivot `prev`, a leading minor, and the division is exact."""
    A = [list(row) for row in S]
    pos = neg = 0
    prev = 1
    while A:
        n = len(A)
        p = next((i for i in range(n) if A[i][i] != 0), None)
        if p is not None:
            piv = A[p][p]
            if (piv > 0) == (prev > 0):
                pos += 1
            else:
                neg += 1
            rest = [i for i in range(n) if i != p]
            new = []
            for i in rest:
                row, aip = [], A[i][p]
                for j in rest:
                    v, r = divmod(piv * A[i][j] - aip * A[p][j], prev)
                    assert r == 0
                    row.append(v)
                new.append(row)
            A, prev = new, piv
            continue
        pair = next(((i, j) for i in range(n) for j in range(i + 1, n) if A[i][j] != 0), None)
        if pair is None:
            return None  # zero block left: singular
        i, j = pair
        # Rows i + j and i - j make the diagonal nonzero: (e_i + e_j)^T A (e_i + e_j) = 2 A_ij.
        for c in range(n):
            A[i][c] += A[j][c]
        for r in range(n):
            A[r][i] += A[r][j]
    return pos, neg


def is_pisot(P):
    """Exactly one root outside the unit circle, none on it (any constant term)."""
    if P[0] != 1 or P[-1] == 0:
        return False
    sc = schur_cohn(P)
    return sc is not None and sc[1] == 1


# ---------- the cube-pair decomposition (review/sound.py analyse, exact) ----------

def decompose(P):
    """kernel_a.md's data for a monic P with P(0) = +-1: case, t, L, f, G, k, ..."""
    d, s, k = len(P) - 1, P[-1], P[1]
    if s not in (1, -1):
        raise Reject("not a unit")
    Ps = P[::-1]
    D = [x - s * y for x, y in zip(Ps, P)]
    assert D[0] == 0 and D[-1] == 0
    H = D[1:-1]
    if H[0] == 0:
        raise Reject("H drops degree")
    eps = 1 if s == 1 else 0
    delta = (d - 2 - eps) % 2
    t = (d - 2 - eps - delta) // 2
    G = H
    if eps:
        G = pdiv_linear(G, 1)
    if delta:
        G = pdiv_linear(G, -1)
    if G[0] < 0:
        G = [-x for x in G]
    if G != G[::-1] or len(G) != 2 * t + 1:
        raise Reject("G not palindromic of degree 2t")
    rem = list(G)
    for i in range(len(rem) - 2):
        q = rem[i]
        rem[i + 1] -= q
        rem[i + 2] -= q
        rem[i] = 0
    f = 1 if rem[-1] == 0 and rem[-2] == 0 else 0
    return dict(d=d, s=s, k=k, trace=-k, eps=eps, delta=delta, t=t, L=G[0], f=f,
                case=CASE_OF[eps, delta], G=G, H=H, D=D, Ps=Ps)


def q_from_g(G, t):
    """Q (descending, degree t) with G = z^t Q(2 + z + 1/z); checks every coefficient."""
    q = []
    for k in range(t + 1):
        q.append(G[k] - sum(q[i] * math.comb(2 * (t - i), k - i) for i in range(k)))
    for k in range(2 * t + 1):
        assert G[k] == sum(q[i] * math.comb(2 * (t - i), k - i)
                           for i in range(t + 1) if 0 <= k - i <= 2 * (t - i))
    return q


def mass_general(case, L, A1, k):
    """W for any trace -k (sound.py): 2 A_1 / L^2 - 2 (k + eps - delta) / L - 1."""
    eps, delta = CASES[case]
    return Q(2 * A1 - 2 * (k + eps - delta) * L - L * L, L * L)


# ---------- Sturm sequence on Q over (0, 4) ----------

def _prem(a, b):
    """Remainder of a by b (descending Fractions)."""
    a = list(a)
    while len(a) >= len(b) and any(a):
        c = a[0] / b[0]
        for i in range(len(b)):
            a[i] -= c * b[i]
        a.pop(0)
    while a and a[0] == 0:
        a.pop(0)
    return a


def _primitive(p):
    """Scale by a positive rational to small integers (keeps signs)."""
    den = 1
    for c in p:
        den = den * c.denominator // math.gcd(den, c.denominator)
    ints = [int(c * den) for c in p]
    g = 0
    for c in ints:
        g = math.gcd(g, c)
    return [c // g for c in ints]


def sturm_chain(q):
    chain = [list(q), _primitive([Q(c) for c in pderiv(q)])]
    while True:
        r = _prem([Q(c) for c in chain[-2]], [Q(c) for c in chain[-1]])
        if not r:
            break
        chain.append(_primitive([-c for c in r]))
    return chain


def qsign(p, x):
    """Sign of the integer polynomial p (descending) at the rational x, in integers."""
    n, m = x.numerator, x.denominator
    v, mp = 0, 1
    for c in p:
        v = v * n + c * mp
        mp *= m
    # now v = m^deg p(n/m), and m > 0
    return (v > 0) - (v < 0)


def sign_changes(chain, x):
    vals = [qsign(p, x) for p in chain]
    vals = [v for v in vals if v != 0]
    return sum(1 for u, v in zip(vals, vals[1:]) if (u > 0) != (v > 0))


def circle_poles(q):
    """Exact: Q has deg(Q) simple roots in (0, 4). Returns isolated root values (floats)."""
    t = len(q) - 1
    if peval(q, 0) == 0 or peval(q, 4) == 0:
        raise Reject("G has a root at z = -1 or z = 1")
    chain = sturm_chain(q)
    if len(chain[-1]) != 1:
        raise Reject("Q has a repeated root")
    if sign_changes(chain, Q(0)) - sign_changes(chain, Q(4)) != t:
        raise Reject("Q has a root outside (0, 4): a pole off the unit circle")
    # Isolate with the chain, then bisect each root with exact signs of Q.
    stack, isolated = [(Q(0), Q(4))], []
    while stack:
        lo, hi = stack.pop()
        n = sign_changes(chain, lo) - sign_changes(chain, hi)
        if n == 0:
            continue
        if n == 1:
            isolated.append((lo, hi))
            continue
        # Split at a point that is not a root (Q(2) = 0 is allowed: z = +-i), so the
        # Sturm counts on (lo, mid] and (mid, hi] stay exact.
        mid = next(m for m in (lo + (hi - lo) * Q(k, 11) for k in (5, 6, 4, 7, 3)) if qsign(q, m) != 0)
        stack += [(lo, mid), (mid, hi)]
    roots = []
    for lo, hi in isolated:
        slo = qsign(q, lo) > 0
        for _ in range(64):
            mid = (lo + hi) / 2
            v = qsign(q, mid)
            if v == 0:
                lo = hi = mid
                break
            if (v > 0) == slo:
                lo = mid
            else:
                hi = mid
        roots.append(float((lo + hi) / 2))
    return sorted(roots)


def residues(info, yroots):
    """Poles of H on the circle (from Q's roots, plus +1 if eps, -1 if delta) and the
    residues -P*(z) / (z D'(z)) at them, in complex floats."""
    poles = []
    for y in yroots:
        c = y / 2 - 1  # y = 2 + 2 cos(phi)
        s = math.sqrt(max(0.0, 1 - c * c))
        poles += [complex(c, s), complex(c, -s)]
    if info["eps"]:
        poles.append(1 + 0j)
    if info["delta"]:
        poles.append(-1 + 0j)
    Dp = pderiv(info["D"])
    return poles, [-peval(info["Ps"], z) / (z * peval(Dp, z)) for z in poles]


# ---------- the score, kernel_a.md section 2 (and section 3 with eta) ----------

def bit_counts(case, f, t, remove=0, M=None):
    """N (roots left after removing the poles charged separately) and D (degree of P)."""
    eps, delta = CASES[case]
    M = 2 * t if M is None else M
    return M + eps - 2 * f - remove, M + eps + delta + 2


def score_bounds(t, A, case, f, lam, mu, W, k, eta=None, M=None, n_shift=0, odd_ok=False,
                 mass_check=True):
    """Yield (lower, upper, J) for B_j, j = 1 .. len(A)-1, for a polynomial of trace -k.

    A is the ascending coefficient prefix of G. This is check_a.scores with the mass W and
    the trace passed in instead of fixed at trace -2. M, n_shift, odd_ok and mass_check
    are for the mutation controls only; production is M = 2t, n_shift = 0, an odd M is
    refused, and the first moment must agree with W (the mass identity)."""
    eps, delta = CASES[case]
    remove = int(eta is not None)
    assert remove <= eps and f in (0, 1) and 2 <= len(A) <= t
    eta = 0 if eta is None else eta
    assert min(lam, mu, eta) >= 0
    L = A[0]
    M = 2 * t if M is None else M
    if M % 2 and not odd_ok:
        raise ValueError("kernel order M must be even (kernel_a.md premise)")
    if W <= 0:
        raise ValueError("mass W must be positive")
    N, D = bit_counts(case, f, t, remove, M)
    N += n_shift
    a, b, d = delta + lam, 2 * f + mu, remove + eta
    T = N + Q(a + b + d, 2)
    S = Q(a * a + d * d, 4) + Q(b * b, 8)
    J = N + delta * lam + f * mu + eta
    U = D + N + lam + mu + eta - J
    B = T * T / M - N - S
    ln, series = check_a.ln, check_a.series

    def bound(upper):
        def logterm(c, x):
            return c * ln(x)[upper if c > 0 else 1 - upper] if c else 0

        z = B * (1 + series(M, 1)[upper if B >= 0 else 1 - upper]) + logterm(N + S, M)
        z += logterm(U, L) + logterm(J, L * W / J)
        z += logterm(-Q(a * d, 2), 2) + logterm(-Q(b * b, 16) - Q(b * d, 4), 3)
        if delta:
            z += logterm(lam, lam * 2**remove)
        elif not remove:
            z += logterm(-lam, 2)
        if f:
            z += logterm(mu, Q(mu, 2)) + logterm(Q(mu * (1 + remove), 2), 3)
        else:
            z += logterm(-Q((eps - remove) * mu, 2), 3)
        return z + logterm(eta, eta * 2**delta * 3**f)

    lo, hi = bound(0), bound(1)
    c, cr = check_a.newton(A), check_a.moments(A, eps, f, remove)
    for kk in range(1, len(A)):
        s, h = (-1)**kk, check_a.cos3(kk)
        y = s * c[kk] + (eps - remove) * s + Q(a, 2) + (Q(mu, 2) - f) * h + Q(d, 2) * s
        assert y == s * cr[kk] + (a + b * h + d * s) / 2
        if kk == 1 and mass_check:
            C = 2 - delta - f + remove + Q(a - d, 2) + Q(b, 4)
            # check_a's identity at trace -2, with (k - 2) for the general trace -k
            assert y == C + (k - 2) + L * (1 + W) / 2
        wl, wh = check_a.weights(M, kk)
        lo -= wh * y * y
        hi -= wl * y * y
        assert lo <= hi
        yield lo, hi, J


# ---------- one unit, end to end ----------

def verify_unit(P, tol=1e-6, tamper=None):
    """All checks on one polynomial. Returns the decomposition plus the pole data.
    Raises Reject (not usable) or AssertionError (a claim fails). `tamper` lets a
    mutation control alter the residue list before it is checked."""
    P = list(P)
    if P[0] != 1:
        raise Reject("not monic")
    if abs(P[-1]) != 1:
        raise Reject("not a unit")
    if not is_pisot(P):
        raise Reject("not Pisot")
    if peval(P, 1) >= 0:
        raise Reject("outside root is below -1")
    info = decompose(P)
    t = info["t"]
    q = q_from_g(info["G"], t)
    yroots = circle_poles(q)
    poles, res = residues(info, yroots)
    if tamper is not None:
        res = tamper(res)
    W = mass_general(info["case"], info["L"], info["G"][1], info["k"])
    scale = 1 + sum(abs(r) for r in res)
    assert all(abs(r.imag) < tol * scale for r in res), "residue not real"
    assert all(r.real > 0 for r in res), "residue not positive"
    Wn = sum(r.real for r in res)
    assert abs(Wn - float(W)) < tol * (1 + abs(float(W))), ("mass formula", Wn, float(W))
    # Counts that kernel_a.md's tables take as given, read off the actual poles.
    omega = cmath.exp(2j * math.pi / 3)
    n_left = sum(1 for z in poles if abs(z + 1) > 1e-9
                 and not (info["f"] and min(abs(z - omega), abs(z - omega.conjugate())) < 1e-9))
    assert info["f"] == 0 or sum(1 for z in poles if min(abs(z - omega), abs(z - omega.conjugate())) < 1e-9) == 2
    info.update(Q=q, poles=poles, residues=res, W=W, Wnum=Wn, n_left=n_left)
    return info


def score_unit(info, picks=None, **knobs):
    """Lowest exact lower bound over the picks and depths 1 .. t-1, with its argument."""
    case, f, t = info["case"], info["f"], info["t"]
    picks = check_a.PICKS[case, f] if picks is None else picks
    A = info["G"][:t]
    W = knobs.get("W", info["W"])
    kw = {k: v for k, v in knobs.items() if k not in ("W", "M_shift")}
    if "M_shift" in knobs:
        kw["M"] = 2 * t + knobs["M_shift"]
    worst = None
    for lam, mu in picks:
        for j, (lo, hi, J) in enumerate(score_bounds(t, A, case, f, lam, mu, W, info["k"], **kw), 1):
            if worst is None or lo < worst[0]:
                worst = (lo, hi, (lam, mu), j)
    return worst
