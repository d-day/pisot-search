#!/usr/bin/env python3
"""Slice table for nu_is.c, from the continuous model of depth-J nodes (design by math-fable, 2026-12-30).

  python3 nu_table.py Y J SAMPLES SEED OUT

Model: J real roots, one in (Y, 0) and J-1 in (0, 4), with density proportional to the Vandermonde
product, sampled by Metropolis with a fixed seed. For each sample, g_j is the normalized (J-j)-th
derivative of the monic polynomial with those roots (roots of each by bisection between the roots above),
and t_j = (c - lo) / (hi - lo) is the relative position of its constant term c in the interval that the
same sign rules as child_range in nu_is.c allow. The table holds, for each j = 1..J, a histogram of t_j
over B = 128 slices.

t_j does not depend on m or k (it is scale free), so one table per (Y, J) serves every cell. The table
only changes the sampler's variance, never its mean, as long as it is fixed before the run (nu_is.c, P4).
Output: first line "J B", then J lines of B numbers. Pure Python, no libraries.
"""
import math
import random
import sys

B = 128


def build(Y, J, nsamp, seed):
    rnd = random.Random(seed)
    r = [Y / 2] + [4 * (i + 0.5) / (J - 1) for i in range(J - 1)]

    def logd(i, x):
        return sum(math.log(abs(x - r[b])) for b in range(len(r)) if b != i)

    def sweep():
        for i in range(J):
            lo, hi = (Y, 0.0) if i == 0 else (0.0, 4.0)
            x = r[i] + rnd.gauss(0, 0.15 * (hi - lo) if i == 0 else 0.3)
            if not (lo < x < hi):
                continue
            if math.log(rnd.random() or 1e-300) < logd(i, x) - logd(i, r[i]):
                r[i] = x

    def poly_from_roots(rs):
        c = [1.0]
        for x in rs:
            c = [a - x * b for a, b in zip(c + [0.0], [0.0] + c)]
        return c  # descending, monic

    def ev(c, y):
        s = 0.0
        for a in c:
            s = s * y + a
        return s

    def deriv_monic(c):
        n = len(c) - 1
        return [a * (n - i) / n for i, a in enumerate(c[:-1])]

    def bis(c, a, b):
        fa = ev(c, a)
        for _ in range(60):
            mid = 0.5 * (a + b)
            fm = ev(c, mid)
            if (fm > 0) == (fa > 0):
                a, fa = mid, fm
            else:
                b = mid
        return 0.5 * (a + b)

    hist = [[0] * B for _ in range(J + 1)]
    for _ in range(300):
        sweep()
    for _ in range(nsamp):
        for _ in range(15):
            sweep()
        rs = sorted(r)
        polys, roots = {J: poly_from_roots(rs)}, {J: rs}
        for j in range(J - 1, 0, -1):
            polys[j] = deriv_monic(polys[j + 1])
            up = roots[j + 1]
            roots[j] = [bis(polys[j], up[i], up[i + 1]) for i in range(j)]
        for j in range(1, J + 1):
            c = polys[j]
            c0 = c[:-1] + [0.0]
            pts = [Y] + (roots[j - 1] if j > 1 else []) + [4.0]
            lo, hi = -1e300, 1e300
            for i, p in enumerate(pts):
                v = -ev(c0, p)
                if (j - i) % 2 == 0:
                    lo = max(lo, v)
                else:
                    hi = min(hi, v)
            if j >= 2 and roots[j - 1][0] < 0:
                v = -ev(c0, 0.0)
                if (j - 1) % 2 == 0:
                    lo = max(lo, v)
                else:
                    hi = min(hi, v)
            t = (c[-1] - lo) / (hi - lo) if hi > lo else 0.5
            hist[j][min(B - 1, max(0, int(t * B)))] += 1
    return hist


def write(path, J, hist, nsamp):
    with open(path, "w") as f:
        f.write("%d %d\n" % (J, B))
        for j in range(1, J + 1):
            f.write(" ".join("%.6g" % (x / nsamp) for x in hist[j]) + "\n")


def main(argv):
    if len(argv) != 6:
        print(__doc__.splitlines()[2].strip(), file=sys.stderr)
        return 2
    Y, J, nsamp, seed, out = float(argv[1]), int(argv[2]), int(argv[3]), int(argv[4]), argv[5]
    if Y >= 0 or J < 1 or nsamp < 1:
        print("bad arguments: Y < 0, J >= 1, SAMPLES >= 1", file=sys.stderr)
        return 2
    write(out, J, build(Y, J, nsamp, seed), nsamp)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
