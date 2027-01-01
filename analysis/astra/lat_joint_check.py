#!/usr/bin/env python3
"""Checks for docs/reviews/elbowroom_A6_lat_joint.md (joint use of the tail penalty and the lattice search).

  python analysis/astra/lat_joint_check.py

Pure Python, exact fractions, a few seconds. It does not run enum_q and touches no grid cell.

  part 1  ASTRA's two-column example, in exact arithmetic.
  part 2  Lemma A: for ANY vectors v_0..v_u, sum_j (v_j.r)^2 <= G ||r||^2, where G is the
          largest absolute row sum of their Gram matrix. Random exact test, and an example
          showing the factor is needed to first order.
  part 3  Lemma B: if the real least-squares minimiser lies in the box, the boxed dual value
          is at most the unrestricted minimum, for ANY dual vector. Random exact test, and a
          count of violations once the minimiser is outside the box.
  part 4  A MODEL of the code's own projection (the Gram-Schmidt of tp_node_prepare, TP_PROJECT,
          tp_pen, the capture block and the radius of lat_prune) on synthetic inputs whose
          residual is zero and whose minimiser is outside the box. Double steps are Python
          floats; steps the C code does in long double are done exactly. This is a model of
          the arithmetic, not the compiled program, and the inputs are not search nodes.
"""
import itertools, math, random, sys
from fractions import Fraction as Fr

EPS_D = 2.220446049250313e-16
EPS_LD = 1.0842021724855044e-19


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


# ---------------------------------------------------------------- part 1
def part1():
    C = [(1, 0, 0), (0, 1, 0)]
    a = (2, 0, 1)
    lam = (1, 0, 1)
    box = (1, 1)
    boxed = Fr(max(abs(dot(lam, a)) - sum(B * abs(dot(lam, c)) for B, c in zip(box, C)), 0)) ** 2 / dot(lam, lam)
    unrestricted = Fr(a[2]) ** 2
    T = Fr(21, 10)

    def full(x):
        r = [a[i] + x[0] * C[0][i] + x[1] * C[1][i] for i in range(3)]
        return Fr(dot(r, r))

    def proj(x):
        return Fr((a[0] + x[0]) ** 2 + (a[1] + x[1]) ** 2)
    pts = list(itertools.product((-1, 0, 1), repeat=2))
    best = min(pts, key=full)
    alive_truth = [x for x in pts if full(x) <= T]
    alive_code = [x for x in pts if proj(x) <= T - boxed]
    gram01 = Fr(1, 2)                      # (lam/|lam| . e1)^2
    print('part 1  ASTRA example')
    print(f'  boxed dual value            {boxed}   (ASTRA: 2)')
    print(f'  unrestricted minimum        {unrestricted}   (ASTRA: 1)')
    print(f'  best box point              {best}, full cost {full(best)}, projected cost {proj(best)}')
    print(f'  budget                      {float(T)}')
    print(f'  points meeting the budget   {alive_truth}')
    print(f'  points the combined rule keeps (projected cost <= budget - boxed dual): {alive_code}')
    print(f'  (lambda/|lambda| . e1)^2 =  {gram01}: the dual vector is 45 degrees from a projected direction')
    assert boxed == 2 and unrestricted == 1 and alive_truth == [(-1, 0)] and alive_code == []
    # Lemma A on the same data: Gram row sum 1 + 1/sqrt 2; the rule with that factor keeps the point
    G = 1 + math.sqrt(0.5)
    kept = [x for x in pts if float(proj(x)) <= G * float(T) - float(boxed)]
    print(f'  with the Lemma A factor {G:.4f}: kept {kept}')
    assert (-1, 0) in kept
    return 1


# ---------------------------------------------------------------- part 2
def part2(rng, trials=4000):
    worst = Fr(0)
    for _ in range(trials):
        nr = rng.randint(2, 6)
        k = rng.randint(1, nr + 1)
        V = [[Fr(rng.randint(-9, 9), rng.randint(1, 9)) for _ in range(nr)] for _ in range(k)]
        r = [Fr(rng.randint(-9, 9), rng.randint(1, 9)) for _ in range(nr)]
        G = max(sum(abs(dot(V[i], V[j])) for j in range(k)) for i in range(k))
        lhs = sum(dot(v, r) ** 2 for v in V)
        rhs = G * dot(r, r)
        assert lhs <= rhs
        if rhs:
            worst = max(worst, lhs / rhs)
    print('part 2  Lemma A (Gram factor)')
    print(f'  {trials} random exact trials, sum (v_j.r)^2 <= G |r|^2 in all; largest ratio {float(worst):.4f}')
    for e in (1e-1, 1e-3, 1e-6):
        v0 = (e / math.hypot(e, 1), 1 / math.hypot(e, 1))
        r = (1.0, 1.0)
        ratio = (dot(v0, r) ** 2 + r[0] ** 2) / dot(r, r)
        print(f'  unit vectors with inner product {e / math.hypot(e, 1):.3e}: sum/|r|^2 = 1 + {ratio - 1:.3e}')
    return trials


# ---------------------------------------------------------------- part 3
def solve(M, h):
    n = len(M)
    A = [row[:] + [h[i]] for i, row in enumerate(M)]
    for i in range(n):
        p = next((j for j in range(i, n) if A[j][i] != 0), None)
        if p is None:
            return None
        A[i], A[p] = A[p], A[i]
        for j in range(n):
            if j != i and A[j][i] != 0:
                f = A[j][i] / A[i][i]
                A[j] = [x - f * y for x, y in zip(A[j], A[i])]
    return [A[i][n] / A[i][i] for i in range(n)]


def part3(rng, trials=4000):
    inside = outside = viol_out = 0
    for _ in range(trials):
        u = rng.randint(1, 3)
        nr = u + rng.randint(1, 3)
        C = [[Fr(rng.randint(-9, 9), rng.randint(1, 5)) for _ in range(nr)] for _ in range(u)]
        b = [Fr(rng.randint(-30, 30), rng.randint(1, 5)) for _ in range(nr)]
        lam = [Fr(rng.randint(-9, 9), rng.randint(1, 5)) for _ in range(nr)]
        if not any(lam):
            continue
        xs = solve([[dot(C[i], C[j]) for j in range(u)] for i in range(u)], [-dot(C[i], b) for i in range(u)])
        if xs is None:
            continue
        res = [b[a] + sum(xs[i] * C[i][a] for i in range(u)) for a in range(nr)]
        c0 = dot(res, res)

        def boxed(box):
            num = abs(dot(lam, b)) - sum(B * abs(dot(lam, C[i])) for i, B in enumerate(box))
            return (num * num / dot(lam, lam)) if num > 0 else Fr(0)
        box_in = [abs(x) + Fr(rng.randint(0, 3), 2) for x in xs]
        assert boxed(box_in) <= c0
        inside += 1
        box_out = [abs(x) * Fr(rng.randint(0, 9), 10) for x in xs]
        outside += 1
        if boxed(box_out) > c0:
            viol_out += 1
    print('part 3  Lemma B (minimiser in the box)')
    print(f'  minimiser inside the box:  {inside} exact trials, boxed dual > unrestricted minimum in 0')
    print(f'  minimiser outside the box: {outside} exact trials, boxed dual > unrestricted minimum in {viol_out}')
    assert viol_out > 0
    return inside


# ---------------------------------------------------------------- part 4
def model(C, b, box, fast):
    """Model of tp_node_prepare (one member, unit weights, X = 0), tp_pen and the lattice capture.

    C: u columns of nr floats. b: nr floats. Returns (pen, Qd, Rd, y0, err, rho)."""
    u, nr = len(C), len(b)
    Qd, Rd = [], [[0.0] * u for _ in range(u)]
    for i in range(u):
        col = C[i][:]
        nrm0 = sum(x * x for x in col)
        rr = [0.0] * len(Qd)
        for z, q in enumerate(Qd):
            d = sum(q[a] * col[a] for a in range(nr))
            col = [col[a] - d * q[a] for a in range(nr)]
            rr[z] = d
        nrm = sum(x * x for x in col)
        if nrm < 0.25 * nrm0 and nrm > 1e-24 * nrm0:
            for z, q in enumerate(Qd):
                d = sum(q[a] * col[a] for a in range(nr))
                col = [col[a] - d * q[a] for a in range(nr)]
                rr[z] += d
            nrm = sum(x * x for x in col)
        assert nrm > 1e-20 * nrm0
        nrm = math.sqrt(nrm)
        inv = 1.0 / nrm
        for z in range(len(Qd)):
            Rd[z][i] = rr[z]
        Rd[i][i] = nrm
        Qd.append([x * inv for x in col])
    # TP_PROJECT(b)
    w = b[:]
    wn0 = sum(x * x for x in w)
    for q in Qd:
        d = sum(q[a] * w[a] for a in range(nr))
        w = [w[a] - d * q[a] for a in range(nr)]
    wn1 = sum(x * x for x in w)
    if wn1 < 0.25 * wn0 and wn1 > 0.0:
        for q in Qd:
            d = sum(q[a] * w[a] for a in range(nr))
            w = [w[a] - d * q[a] for a in range(nr)]
    rho = [Fr(x) for x in w]
    Cx = [[Fr(x) for x in c] for c in C]
    bx = [Fr(x) for x in b]
    if not fast:                                   # refinement, long double steps done exactly
        g = [float(dot(Cx[z], rho)) for z in range(u)]
        y = [0.0] * u
        for z in range(u):
            s = g[z]
            for k in range(z):
                s -= Rd[k][z] * y[k]
            y[z] = s / Rd[z][z]
        for z in range(u - 1, -1, -1):
            s = y[z]
            for k in range(z + 1, u):
                s -= Rd[z][k] * y[k]
            y[z] = s / Rd[z][z]
        for z in range(u):
            rho = [rho[a] - Fr(y[z]) * Cx[z][a] for a in range(nr)]
    gam = Fr(256 * (EPS_D if fast else EPS_LD))
    n0 = dot(rho, bx)
    a0 = sum(abs(rho[a] * bx[a]) for a in range(nr))
    d0 = dot(rho, rho)
    e0 = gam * a0
    for i in range(u):
        eb = dot(rho, Cx[i])
        sb = sum(abs(rho[a] * Cx[i][a]) for a in range(nr))
        e0 += (abs(eb) + gam * sb) * box[i]
    if fast:                                       # tp_pen, fast branch, X = 0
        n0f, e0f, d0f = float(n0), float(e0), float(d0)
        pad = 1e-12 * (abs(n0f) + 1.0)
        num = abs(n0f) - (e0f + pad)
        den = d0f + 2.7755575615628914e-17 * d0f + 1e-12 * (abs(d0f) + 1.0)
        pen = 0.0 if (num <= 0.0 or den <= 0.0) else num * num / den * (1.0 - 1e-9)
    else:                                          # slow branch, done exactly
        num = abs(n0) - e0
        den = d0 + Fr(2.7755575615628914e-17) * d0
        pen = 0.0 if (num <= 0 or den <= 0) else float(num * num / den * (1 - Fr(1e-12)))
    y0, err = [], []
    for z in range(u):
        qz = [Fr(x) for x in Qd[z]]
        y0.append(float(dot(qz, bx)))
        ez = sum(abs(dot(qz, Cx[i]) - Fr(Rd[z][i] if i >= z else 0.0)) * box[i] for i in range(u))
        err.append(float(ez) + 1e-7)
    return pen, Qd, Rd, y0, err, rho


def lattice_keeps(Rd, y0, err, box, S):
    """All integer points the DFS of lat_dfs can reach: |x_i| <= box_i + 1 and total cost <= S."""
    u = len(box)
    rng_ = [range(-int(B) - 1, int(B) + 2) for B in box]
    for x in itertools.product(*rng_):
        tot = 0.0
        for z in range(u):
            s = y0[z] + sum(Rd[z][i] * x[i] for i in range(z + 1, u))
            ez = err[z] + 1e-7 * (abs(y0[z]) + 1.0)
            dv = abs(s + Rd[z][z] * x[z]) - ez
            tot += dv * dv if dv > 0.0 else 0.0
        if tot <= S:
            return True
    return False


def part4(rng, fast, scale, tries=400):
    found = None
    stats = {'tried': 0, 'rho zero': 0, 'pen zero': 0, 'kept': 0, 'wrongly rejected': 0}
    for _ in range(tries):
        C = [[scale * rng.uniform(-1, 1), scale * rng.uniform(-1, 1), 0.0] for _ in range(2)]
        xb = [rng.choice((-1, 1)) * rng.uniform(1.6, 3.4), rng.uniform(-0.4, 0.4)]
        b = [C[0][a] * xb[0] + C[1][a] * xb[1] for a in range(3)]      # in the column span: residual 0
        box = [1, 1]
        stats['tried'] += 1
        pen, Qd, Rd, y0, err, rho = model(C, b, box, fast)
        if not any(rho):
            stats['rho zero'] += 1
        Cx = [[Fr(x) for x in c] for c in C]
        bx = [Fr(x) for x in b]

        def full(x):
            r = [bx[a] + x[0] * Cx[0][a] + x[1] * Cx[1][a] for a in range(3)]
            return dot(r, r)
        D2 = min(full(x) for x in itertools.product((-1, 0, 1), repeat=2))
        M = float(D2) * (1 + 1e-6)                 # a box point meets the budget M
        bnd = M - pen
        S = bnd + 1e-5 * (1.0 + abs(bnd)) + 1e-4   # req = 0
        if pen == 0.0:
            stats['pen zero'] += 1
        if S < 0.0 or not lattice_keeps(Rd, y0, err, box, S):
            stats['wrongly rejected'] += 1
            if found is None:
                q = [Fr(x) for x in Qd[0]]
                nr2 = dot(rho, rho)
                cos2 = float(max(dot(rho, [Fr(x) for x in Qd[z]]) ** 2 for z in range(2)) / nr2) if nr2 else 0.0
                found = dict(C=C, b=b, pen=pen, M=M, D2=float(D2), S=S, rho_norm=math.sqrt(float(nr2)), cos2=cos2)
        else:
            stats['kept'] += 1
    name = ('fast (default)' if fast else 'slow (ENUM_Q_TP_FAST=0)') + f', scale {scale:g}'
    print(f'  {name}: {stats}')
    if found:
        print(f'    first wrong rejection: budget M = {found["M"]:.6g}, least box cost = {found["D2"]:.6g}, '
              f'penalty = {found["pen"]:.6g}, radius S = {found["S"]:.6g}')
        print(f'    |rho| = {found["rho_norm"]:.3e}, largest (rho/|rho| . q_z)^2 = {found["cos2"]:.3f}')
        print(f'    C = {found["C"]}')
        print(f'    b = {found["b"]}')
    return stats


def main():
    rng = random.Random(20261231)
    part1()
    part2(rng)
    part3(rng)
    print('part 4  model of the code projection on synthetic zero-residual inputs, minimiser outside the box')
    s_slow = part4(rng, fast=False, scale=1.0)
    s_fast = part4(rng, fast=True, scale=1.0)
    s_fast_big = part4(rng, fast=True, scale=1e27)
    print('summary: parts 1-3 passed their assertions; part 4 wrong rejections '
          f'slow={s_slow["wrongly rejected"]}, fast={s_fast["wrongly rejected"]}, fast at 1e27={s_fast_big["wrongly rejected"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
