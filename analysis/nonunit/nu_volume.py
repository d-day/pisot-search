#!/usr/bin/env python3
"""Continuous volume V_j of the depth-j region of the non-unit tree (math-fable, 2026-12-30).

  python3 nu_volume.py m k Y

V_j is the Lebesgue volume of the set of real depth-j prefixes that the interlacing rules allow: a change
of variables to the roots of g_j, the Selberg integral S_n(1, 1, 1/2) for roots in (0, 4), and the
average of a characteristic polynomial (a Jacobi polynomial, Aomoto) for one root in (Y, 0). It is a
reference for the sampler, not a count: on the exact cells it is 0.7-4.6 % above the node counts.
Needs mpmath.
"""
import sys

from mpmath import mp, mpf, gamma, binomial, quad, jacobi, factorial, log10

mp.dps = 30
def selberg(n):  # S_n(1,1,1/2)
    p = mpf(1)
    for i in range(n):
        p *= gamma(1 + mpf(i)/2)**2 * gamma(1 + mpf(i+1)/2) / (gamma(2 + mpf(n+i-1)/2) * gamma(mpf(3)/2))
    return p
def A(j):  # ordered roots in (0,4), integral of Vandermonde
    if j == 0: return mpf(1)
    return mpf(4)**(j*(j+1)//2) * selberg(j) / factorial(j)
def monic_char(n, t):  # E prod (r_b - t), r in (0,4)^n with density ~ |Vandermonde|, t<0
    if n == 0: return mpf(1)
    lead = gamma(2*n+3) / (2**n * factorial(n) * gamma(n+3)) * 2**n   # |coeff of x^n| in P_n^{(1,1)}(1-2x)
    x = t/4
    return mpf(4)**n * abs(jacobi(n, 1, 1, 1-2*x)) / lead
def V(m, k, Y, j):
    """(V_j, its part with every root in (0, 4))."""
    Y = mpf(Y)
    L = k * binomial(m, j)
    scale = mpf(1)
    for i in range(1, j+1): scale *= L / binomial(m-i, m-j)
    B = A(j-1) * quad(lambda t: monic_char(j-1, t), [Y, Y/2, Y/8, 0]) if Y < 0 else 0
    return scale * (A(j) + B), scale * A(j)


def main(argv):
    m, k, Y = int(argv[1]), int(argv[2]), mpf(argv[3])
    tot = 0
    for j in range(1, m + 1):
        v, v0 = V(m, k, Y, j)
        tot += v
        print(j, "V=%.4e" % float(v), "log10=%.2f" % float(log10(v)), " all-in-(0,4) part=%.3e" % float(v0))
    print("total log10 = %.3f" % float(log10(tot)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
