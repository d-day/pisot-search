"""Exact pole checks on explicit polynomials only. See proof_a.md section 6."""
from collections import Counter
from fractions import Fraction as F

if not __debug__:
    raise RuntimeError("Run with assertions enabled")


def mul(a, b):
    c = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            c[i + j] += x * y
    return c


def divide(p, h):
    """Ascending coefficients, exact Euclidean division."""
    rem = p[:]
    q = [0] * (len(p) - len(h) + 1)
    for i in reversed(range(len(q))):
        q[i] = F(rem.pop(), h[-1])
        for j, x in enumerate(h[:-1]):
            rem[i + j] -= x * q[i]
    return q, rem


def moments(p, h):
    # p is descending, hence also P* ascending. h is ascending.
    n = len(h) - 1
    s = p[-1]
    _, v = divide([-s*x for x in p], h)
    # Divide by z modulo h until v represents -s P* z^(-n-2).
    for _ in range(n + 2):
        c = F(v[0], h[0])
        v = [x - c*y for x, y in zip(v[1:] + [0], h[1:])]
    m = {}
    for k in range(-n, n + 1):
        m[k] = v[-1] / h[-1]
        _, v = divide([0] + v, h)
    assert all(m[k] == m[-k] for k in range(n + 1))
    assert all(sum(x*m[i-j] for i, x in enumerate(h)) == 0 for j in range(n + 1))

    # Positive definiteness by exact symmetric elimination.
    a = [[m[i-j] for j in range(n)] for i in range(n)]
    for k in range(n):
        assert a[k][k] > 0
        for i in range(k + 1, n):
            if a[i][k]:
                q = a[i][k] / a[k][k]
                for j in range(k + 1, n):
                    a[i][j] -= q*a[k][j]
    return m


def newton(p, count):
    a = p[::-1]
    sums = [0]
    for k in range(1, count + 1):
        x = k*a[k] if k < len(a) else 0
        x += sum(a[i]*sums[k-i] for i in range(1, min(k, len(a))))
        sums.append(-F(x, a[0]))
    return sums


def check(p):
    d, s = len(p)-1, p[-1]
    assert p[0] == 1 and abs(s) == 1
    h = [s*x-y for x, y in zip(p, reversed(p))][1:-1]
    eps = int(s == 1)
    delta = (d-eps) % 2
    g = h
    for active, factor in ((eps, [-1, 1]), (delta, [1, 1])):
        q, rem = divide(g, factor)
        assert active == (not any(rem))
        if active:
            g = q
    assert g == g[::-1] and g[0] > 0
    L = g[0]
    assert L == s*p[-2]-p[1]
    m = moments(p, h)
    w = 2*(F(g[1], L)-eps+delta-p[1])/L - 1
    assert m[0] == w > 0

    q, rem = divide(g, [1, 1, 1])
    f = int(not any(rem))
    r0 = q if f else g
    if eps:
        r0 = mul(r0, [-1, 1])
    assert len(r0) == len(g) + eps - 2*f
    c, u = newton(g, d), newton(r0, d)
    for k in range(1, d + 1):
        twice_cos = (2, 1, -1, -2, -1, 1)[k % 6]
        assert (-1)**k*u[k] == (-1)**k*(c[k]+eps) - f*twice_cos
    return ("A" if eps else "B") + str(delta) + "f" + str(f), w


def examples():
    # Strict dominance of -a z^(d-1) on the circle, P(1)<0.
    for d in range(8, 39):
        for a in (6, 8, 10):
            for s in (1, -1):
                p = [1, -a] + [0]*(d-2) + [s]
                yield p
                if s == -1 and (d-2) % 3:
                    # Force the cube pair with 2j congruent to d modulo 3.
                    j = next(i for i in range(2, 5) if (2*i-d) % 3 == 0)
                    p = p[:]
                    p[d-j] = -(a//2)
                    yield p


def main():
    counts = Counter(check(p)[0] for p in examples())
    assert len(counts) == 8
    print(sum(counts.values()), "dominant examples", dict(sorted(counts.items())))
    # Same recurrence as analysis/astra/verify.py controls().
    p1 = [1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1]
    a = [1]
    for prime in (2, 3, 5, 7):
        a = mul(a, [1]*prime)
    p2 = [x-y for x, y in zip(mul(p1, mul([1]*11, [1]*13)), [0]+mul(a, [1]*24)+[0])]
    assert len(p2) == 39 and p2[:2] == [1, 2]
    for name, p in (("P_1", p1), ("P_2", p2)):
        bit, w = check(p)
        print(name, bit, "W =", w)


if __name__ == "__main__":
    main()
