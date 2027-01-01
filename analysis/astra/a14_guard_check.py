"""Non-grid arithmetic witnesses for the A.14 scalar derivative guards."""

from fractions import Fraction
from math import comb
import sys


def require(ok, why):
    if not ok:
        raise ArithmeticError(why)


def multiply(a, b):
    out = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            out[i + j] += x * y
    return out


def fixture(t):
    # Descending coefficients in y. The root test below certifies the factors
    # together, without assuming a cyclotomic table or using approximate roots.
    q = [2, -1]
    for factor in ([1, -1], [1, -3, 1], [1, -5, 6, -1],
                   [1, -9, 28, -35, 15, -1]):
        q = multiply(q, factor)
    if t in (14, 17):
        q = multiply(q, [1, -4, 2])
    if t in (15, 17):
        q = multiply(q, [1, -6, 9, -1])
    if t == 16:
        q = multiply(q, [1, -8, 20, -16, 2])
    require(len(q) == t + 1 and 4*t + q[1] == 11, "degree or trace slice")

    # Lift H and J=-z(z+1)H in ascending powers, padding through d.
    h = [0] * (2*t + 1)
    for i, a in enumerate(q):
        for j in range(2*(t-i) + 1):
            h[i+j] += a * comb(2*(t-i), j)
    target = [0] + multiply(h, [-1, -1]) + [0]
    p = [-1, -4] + [0]*t + target[t+2:-2] + [2, 1]
    require([a+b for a, b in zip(p, reversed(p))] == target, "B1 lift")
    return q


def horner(a, x):
    v = 0
    for c in a:
        v = v*x + c
    return v


def scalar_roots(g, prior, left, right):
    # enum_q.c scalar path, no contraction. In this model right = Ewn.
    rr = []
    for lo, hi, flo, fhi in zip([0.] + prior, prior + [4.], left, left[1:] + [right]):
        require(flo*fhi < 0, "scalar bracket")
        x = (lo + hi)/2
        for _ in range(40):
            if hi - lo <= 1e-12:
                break
            fm = fp = 0.
            for a in g:
                fp, fm = fp*x + fm, fm*x + a
            if fm == 0:
                lo = hi = x
                break
            if (fm > 0) == (flo > 0):
                lo = x
            else:
                hi = x
            xn = x - fm/fp if fp else (lo + hi)/2
            x = xn if lo < xn < hi else (lo + hi)/2
        rr.append((lo + hi)/2)
    require(rr[-1] < 4 - 1e-10 and all(b-a >= 1e-8 for a, b in zip(rr, rr[1:])),
            "scalar spacing")
    return rr


def exact_intervals(a, guesses):
    # Disjoint strict sign changes exhaust the degree. Integers represent
    # multiples of 2^-96. No assumed forward accuracy of the guesses.
    scale = 1 << 96
    scaled = [c * scale**i for i, c in enumerate(a)]
    ends = [0] + [int((x+y)*scale/2) for x, y in zip(guesses, guesses[1:])] + [4*scale]
    for lo, hi in zip(ends, ends[1:]):
        vl = horner(scaled, lo)
        require(lo < hi and vl*horner(scaled, hi) < 0, "exact bracket")
        while hi - lo > 1:
            mid = (lo + hi)//2
            vm = horner(scaled, mid)
            if vm == 0:
                lo = hi = mid
            elif vl*vm > 0:
                lo = mid
            else:
                hi = mid
        yield Fraction(lo, scale), Fraction(hi, scale)


def interval_cap(t):
    # Monic successive derivatives p_j of the maximizer on [-1,1].
    endpoint = resultant = product = Fraction(1)
    for j in range(1, t+1):
        if j > 1:
            resultant *= endpoint**2 * Fraction(j-1, 2*t-j-1)**(j-1)
            product *= Fraction(j**j * (j-2)**(j-2), (2*j-3)**(2*j-3))
        endpoint *= Fraction(2*(t-j), 2*t-j-1)
    require(t**t * resultant == product, "Schur product")


def check(t):
    q = fixture(t)
    L = q[0]
    g, roots = [float(t), q[1]/L], [-q[1]/L/t]
    best = (0,)
    for n in range(2, t+1):
        h = [(t-n+1)*v/(n-i) for i, v in enumerate(g)] + [0.]
        c = q[n]/L
        g = h[:-1] + [c]
        exact = [q[i]*comb(t-i, n-i) for i in range(n+1)]
        require([L*v for v in g] == exact, "coefficient rounding")
        derivative = [a*(n-i) for i, a in enumerate(exact[:-1])]
        slope = horner(list(map(abs, derivative)), 4)
        left = [c]
        for i, (lo, hi) in enumerate(exact_intervals(derivative, roots), 1):
            hv = horner(h, roots[i-1])
            v = hv + c
            left.append(v)
            value = horner(exact, lo)
            radius = slope*(hi-lo)
            require((-1)**(n-i)*value > radius, "exact sign")
            require((-1)**(n-i)*v > 1e-13, "scalar sign")
            # L=2. Check both the sign guard and the unshifted interval operand.
            error = Fraction(L*v) - value
            interval_error = Fraction(L*hv) + q[n] - value
            lower = min(abs(error), abs(interval_error)) - radius
            best = max(best, (lower, n, i, roots[i-1], L*v, error, interval_error, radius))
        ew = horner(exact, 4)
        require(ew > 0 and (-1)**n*q[n] > 0, "endpoint")
        if n < t:
            roots = scalar_roots(g, roots, left, ew*(1/(L*comb(t, n))))
    lower, n, i, x, v, error, interval_error, radius = best
    require(lower > Fraction(1, 10**7), "error did not exceed shift")
    reported = {14: "4.69e-7", 15: "2.76e-6", 16: "3.16e-5", 17: "1.84e-4"}
    require(lower > Fraction(reported[t]), "reported lower bound")
    if t == 14:
        require(radius < Fraction(4, 10**18), "reported radius")
        # A separate counterexample to generic RAW rational ceiling handling.
        ceiling = Fraction(450000000000001, 20000000000000)
        require(Fraction(-q[1], L) < ceiling and
                -q[1]/L >= float(ceiling) - 1e-12, "RAW ceiling example")
    print(f"t={t} n={n} i={i} x={x.hex()} value={v.hex()} "
          f"sign={float(error):+.10g} interval={float(interval_error):+.10g} "
          f"radius={float(radius):.2g}")


if __name__ == "__main__":
    require(sys.float_info.mant_dig == 53 and sys.float_info.rounds == 1, "need binary64")
    require(120*5**17 < 2**47 and 120*9**17 < 2**61, "coefficient limits")
    for degree in range(2, 18):
        interval_cap(degree)
    print("Schur products agree for t=2..17")
    for degree in range(14, 18):
        check(degree)
