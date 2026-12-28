"""Rational stage-1 examples. No enumerator, search or ledger traversal."""
import argparse
import json
from fractions import Fraction as Q
from functools import cache
from math import comb

if not __debug__:
    raise RuntimeError("Run with assertions enabled")

# First Q and A_coeffs_asc in each named archive, truncated BEFORE the leaf.
# Q is descending. The second array is (1+z)^delta G, ascending.
FIXTURES = {
    "A13.1.5": (
        [5, -102, 908, -4640, 15073, -32590, 47790, -47625, 31912, -14056, 3918, -649, 57],
        [5, 33, 113, 269, 507, 815, 1173, 1564, 1976, 2391, 2777, 3095, 3315]),
    "A13.1.6": (
        [6, -120, 1046, -5233, 16662, -35412, 51298, -50885, 34309, -15433, 4479, -791, 76],
        [6, 42, 152, 375, 707, 1082, 1396, 1560, 1541, 1362, 1079, 762, 487]),
    "A13.0.5": (
        [5, -100, 867, -4287, 13391, -27676, 38579, -36357, 22929, -9468, 2467, -381, 31],
        [5, 30, 92, 187, 278, 312, 261, 148, 32, -38, -52, -34, -13]),
    "A13.0.6": (
        [6, -117, 990, -4781, 14592, -29471, 40141, -36961, 22788, -9220, 2367, -364, 30],
        [6, 39, 132, 307, 554, 833, 1103, 1348, 1575, 1787, 1970, 2103, 2178]),
}

PICKS = {
    ("A1", 0): ((6, 0), (10, 28), (20, 0), (16, 16)),
    ("A1", 1): ((12, 20), (16, 10), (6, 24), (24, 4)),
    ("B0", 0): ((4, 2), (10, 28), (20, 0), (16, 16)),
    ("B0", 1): ((4, 4), (12, 20), (16, 10), (6, 24)),
    ("A0", 0): ((4, 2), (10, 28), (20, 0), (16, 16)),
    ("A0", 1): ((4, 4), (12, 20), (16, 10), (6, 24)),
}

# Regression values for this table only, not masks from an instrumented search.
EXPECTED = {
    "A13.1.5": [15]*12,
    "A13.1.6": [15]*12,
    "A13.0.5": [3]*10 + [1]*2,
    "A13.0.6": [3]*9 + [1]*3,
}


@cache
def ln(x):
    """Enclose ln(x) by range reduction and 2 atanh((x-1)/(x+1))."""
    x = Q(x)
    assert x > 0
    if x < 1:
        lo, hi = ln(1 / x)
        return -hi, -lo
    if x > 2:
        return tuple(a + b for a, b in zip(ln(x / 2), ln(2)))
    z = (x - 1) / (x + 1)
    lo = sum(2 * z**i / i for i in range(1, 32, 2))
    return lo, lo + 2 * z**33 / (33 * (1 - z*z))


@cache
def series(M, j):
    """Both bounds include all rounding and the tail after r terms."""
    r, unit = 4096, 10**22
    lo = Q(sum(unit*j*j // (i*(M*M*i*i-j*j)) for i in range(1, r+1)), unit)
    return lo, lo + Q(r, unit) + Q(j*j, 2*r*r*(M*M-j*j))


@cache
def weights(M, k):
    assert 1 <= k < M // 2
    base = Q(1, k) - Q(2, M)
    if k == 1:
        return base, base
    w = tuple(base + Q(2*(M-k), M*M)*(x-y)
              for x, y in zip(series(M, k), reversed(series(M, 1))))
    assert 0 < w[0] <= w[1]
    return w


def newton(A):
    c = [Q(0)]  # index zero unused
    for k in range(1, len(A)):
        c.append((-k*A[k] - sum(A[i]*c[k-i] for i in range(1, k))) / Q(A[0]))
    return c


def moments(A, eps, f, remove):
    # Formal division works through the prefix even for a hypothetical factor.
    # Use descending coefficients for R_0, so the endpoint factor is z-1.
    R = []
    for i, x in enumerate(A):
        if eps and not remove and i:
            x -= A[i-1]
        if f:
            x -= sum(R[-2:])
        R.append(x)
    return newton(R)


def cos3(k):
    return Q((2, 1, -1, -2, -1, 1)[k % 6], 2)


def mass(case, L, A1):
    return Q(2*A1 - (6 if case == "A0" else 4)*L - L*L, L*L)


def scores(t, A, case, f, lam, mu, eta=None):
    """Yield (lower, upper, J) at every depth. eta=None keeps +1."""
    eps, delta = {"A1": (1, 1), "B0": (0, 0), "A0": (1, 0)}[case]
    remove = int(eta is not None)
    assert remove <= eps and f in (0, 1) and 2 <= len(A) <= t
    eta = 0 if eta is None else eta
    assert min(lam, mu, eta) >= 0
    L, M = A[0], 2*t
    W = mass(case, L, A[1])
    assert W > 0
    N, D = M + eps - 2*f - remove, M + eps + delta + 2
    a, b, d = delta + lam, 2*f + mu, remove + eta
    T = N + Q(a + b + d, 2)
    S = Q(a*a + d*d, 4) + Q(b*b, 8)
    J = N + delta*lam + f*mu + eta
    U = D + N + lam + mu + eta - J
    B = T*T/M - N - S

    def bound(upper):
        def logterm(c, x):
            return c * ln(x)[upper if c > 0 else 1-upper] if c else 0

        z = B*(1 + series(M, 1)[upper if B >= 0 else 1-upper]) + logterm(N+S, M)
        z += logterm(U, L) + logterm(J, L*W/J)
        z += logterm(-Q(a*d, 2), 2) + logterm(-Q(b*b, 16) - Q(b*d, 4), 3)
        if delta:
            z += logterm(lam, lam * 2**remove)
        elif not remove:
            z += logterm(-lam, 2)
        if f:
            z += logterm(mu, Q(mu, 2)) + logterm(Q(mu*(1+remove), 2), 3)
        else:
            z += logterm(-Q((eps-remove)*mu, 2), 3)
        return z + logterm(eta, eta * 2**delta * 3**f)

    lo, hi = bound(0), bound(1)
    c, cr = newton(A), moments(A, eps, f, remove)
    for k in range(1, len(A)):
        s, h = (-1)**k, cos3(k)
        y = s*c[k] + (eps-remove)*s + Q(a, 2) + (Q(mu, 2)-f)*h + Q(d, 2)*s
        assert y == s*cr[k] + (a + b*h + d*s)/2
        if k == 1:
            C = 2 - delta - f + remove + Q(a-d, 2) + Q(b, 4)
            assert y == C + L*(1+W)/2
        wl, wh = weights(M, k)
        lo -= wh*y*y
        hi -= wl*y*y
        assert lo <= hi
        yield lo, hi, J


def example(t, A, case, f, lam, mu, eta=None):
    lo, hi, _ = next(scores(t, A, case, f, lam, mu, eta))
    # Print an outward interval in thousandths, without converting to float.
    return lo*1000 // 1, -((-hi*1000) // 1)


def examples():
    intervals = {}
    for t, A, expected in [
        (13, [7, 40], [(2314, 2315), (-4690, -4689), (-11582, -11581)]),
        (16, [6, 31], [(738, 739), (-4258, -4257), (-11330, -11329)]),
    ]:
        values = [example(t, A, "B0", *choice)
                  for choice in [(0, 0, 0), (0, 4, 2), (1, 4, 4)]]
        assert values == expected
        intervals["B0", t] = values
        # At least one witness per bit of the shared mask.
        for case in ("A1", "B0"):
            for f in (0, 1):
                assert example(t, A, case, f, *PICKS[case, f][0])[1] < 0
    for t, A, case, lam, expected in [
        (13, [6, 32], "A1", 6, [(3500, 3501), (-200, -199), (-212, -211)]),
        (16, [6, 37], "A0", 0, [(1448, 1449), (-924, -923), (-957, -956)]),
    ]:
        values = [example(t, A, case, 0, lam, 0, e) for e in (None, 0, Q(1, 64))]
        assert values == expected
        intervals[case, t] = values
    return intervals


def verify(name, q, saved):
    t, delta, L = map(int, name[1:].split("."))
    assert len(saved) == len(q) == t and q[0] == L
    A = [sum(q[i]*comb(2*(t-i), k-i) for i in range(k+1)) for k in range(t)]
    assert saved == [x + (delta*A[k-1] if k else 0) for k, x in enumerate(A)]
    cases = ("A1", "B0") if delta else ("A0",)
    masks = [(1 << (2*len(cases))) - 1] * (t-1)
    for index, case in enumerate(cases):
        for f in (0, 1):
            bit = 1 << (2*index+f)
            for lam, mu in PICKS[case, f]:
                bounds = list(scores(t, A, case, f, lam, mu))
                if case != "B0":
                    # Removing +1 with excess one must reproduce keeping it.
                    alt = scores(t, A, case, f, lam, mu, 1)
                    for (lo, hi, J), (x, y, K) in zip(bounds, alt, strict=True):
                        assert J == K and max(x, lo) <= min(y, hi)
                for j, (lo, hi, J) in enumerate(bounds):
                    assert hi < 0 or lo >= 0, (name, j, bit, "undecided")
                    if hi < 0:
                        masks[j] &= ~bit
                    # Certify the same sign decision with the exact mass pad.
                    pad = ln(Q(1000001, 1000000))
                    if hi < 0:
                        assert hi + J*pad[1] < -Q(1, 100000)
                    else:
                        assert lo + J*pad[0] >= -Q(1, 100000)
    assert all(a & b == b for a, b in zip(masks, masks[1:]))
    assert masks == EXPECTED[name]
    return {"cell": name, "G": A, "c": [str(x) for x in newton(A)[1:]], "masks": masks}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dump", action="store_true", help="print prefix data as JSON")
    args = parser.parse_args()
    rows = [verify(name, *fixture) for name, fixture in FIXTURES.items()]
    intervals = examples()
    if args.dump:
        print(json.dumps(rows, indent=2))
    else:
        for row in rows:
            print(row["cell"], row["masks"])
        for (case, t), values in intervals.items():
            print(case, t, "1000 x score", values)
