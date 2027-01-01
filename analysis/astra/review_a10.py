"""Independent replay of the fixed A.10 inequalities. See docs/reviews/no-fly-zone_A10_astra_review.md."""

import ast
import json
from collections import defaultdict
from fractions import Fraction as Q
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
PIPELINE = HERE.parents[1] / "muse-resume" / "pipeline"


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


@lru_cache(None)
def small_log(x):
    """Enclose log x for 1 <= x <= 2 using the odd powers of (x-1)/(x+1)."""
    require(1 <= x <= 2, x)
    z = (x - 1) / (x + 1)
    power = z
    total = Q(0)
    for k in range(1, 26, 2):
        total += 2 * power / k
        power *= z * z
    return total, total + 2 * power / (27 * (1 - z * z))


@lru_cache(None)
def log_bounds(x):
    require(x > 0, x)
    e = x.numerator.bit_length() - x.denominator.bit_length()
    if x < Q(2) ** e:
        e -= 1
    lo, hi = small_log(x / Q(2) ** e)
    left, right = (e * v for v in small_log(Q(2)))
    return lo + min(left, right), hi + max(left, right)


@lru_cache(None)
def weight(m, k):
    # Positive terms after folding onto the lower frequency. Drop the tail.
    j = min(k, m - k)
    w = max(Q(0), Q(1, k) - Q(2, m))
    for i in range(1, 13):
        square = (m * i) ** 2
        w += Q(2 * (m - k), m * m * i) * (
            Q(j * j, square - j * j) - Q(1, square - 1))
    require(w > 0, (m, k))
    return w


def bound(row):
    """Upper bounds on the necessary expression and its derivative at L0."""
    for key in ("n", "d", "L", "f", "M", "h"):
        require(type(row[key]) is int, key)
    n, d, L, f, m = (row[k] for k in ("n", "d", "L", "f", "M"))
    split = "g4" in row
    g = row.get("g4", 0)
    require(type(g) is int and g in (0, 1) and f in (0, 1), "factor flags")
    require(d in (0, 1) and 4 <= n <= 23 and L >= 2 and m >= 4, "domain")
    require(not split or (n, d, f) == (6, 0, 0), "unexpected fourth roots")
    v = row["v"]
    require(len(v) == m + 1 + split and all(type(i) is int for i in v), "vector")
    h, ell, u, *p = [Q(i, 10**6) for i in [row["h"], *v]]
    j = p.pop(0) if split else Q(0)
    require(min(h, ell, u) > 0 and (not split or j > 0), "multipliers")
    N = n - 2 * (f + g)
    require(N > 0, "empty free set")
    a, b, c = d + ell, 2 * f + u, 2 * g + j
    diagonal = N + a*a/4 + (b*b + c*c)/8
    mass = N + (a + b + c)/2
    B = mass**2 / m - diagonal
    # 1 <= m times the constant Fourier coefficient <= 1 + 3/(m^2-1).
    upper = B + max(B, 0) * Q(3, m*m - 1)
    logs = defaultdict(Q)
    logs[m] += diagonal
    logs[3] -= b*b/16
    logs[2] -= a*c/4 + c*c/8

    # Each present group contributes to the mass sharing F. An absent
    # group gives an integer evaluation instead, adding to the log L term.
    R = Q(N)
    H = Q(n + d + 2)
    for present, v_i in ((d, ell), (f, u), (g, j)):
        if present:
            R += v_i
            logs[v_i] += v_i
        else:
            H += v_i
    logs[2] += ell * (g + d - 1)
    logs[3] += u * Q(f - (1 - f) * (n % 2), 2)
    logs[2] -= f * u + (1 - g) * j
    logs[L] += H

    # Add a sum of squares on the free roots and complete each square.
    corr = [sum(x*y for x, y in zip(p, p[k:])) for k in range(m - 1)]
    upper += N * corr[0]
    for k in range(1, m - 1):
        twice_fixed = a + b * Q((2, 1, -1, -2, -1, 1)[k % 6], 2)
        twice_fixed += c * (1, 0, -1, 0)[k % 4]
        upper -= twice_fixed * corr[k]
        if k >= 2:
            upper += corr[k]**2 / weight(m, k)
    w = weight(m, 1)
    rate = w * h
    base = 2 - d - f + a/2 + b/4 + Q(L, 2)
    upper += (rate + corr[1])**2 / w - 2 * rate * base - R
    logs[rate] -= R
    for x, coefficient in logs.items():
        upper += coefficient * log_bounds(Q(x))[coefficient > 0]
    return upper, H / L - rate


def worker_tables():
    """Read data from the worker without importing its job machinery."""
    names = {"CLAIMED", "CASE_DELTA_ORDER", "ASTRA_EXCL_L", "ROOT_EXCL_L", "COORD_EXCL_L"}
    result = {}
    for node in ast.walk(ast.parse((PIPELINE / "worker.py").read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in names:
                    require(target.id not in result, target.id)
                    result[target.id] = ast.literal_eval(node.value)
    require(result.keys() == names, "missing worker data")
    return result


def main():
    tables = worker_tables()
    cases = tables["CASE_DELTA_ORDER"]
    require(sorted(cases) == [(s, d) for s in "AB" for d in range(2)], cases)
    for name, table in tables.items():
        if name.endswith("_EXCL_L"):
            require(all(key[0] > 11 for key in table), name)

    rows = json.loads((HERE / "caps_low_witnesses.json").read_text(encoding="utf-8"))
    groups = defaultdict(dict)
    for index, row in enumerate(rows, 1):
        value, slope = bound(row)
        n, d = row["n"], row["d"]
        key = (n // 2, "BA"[n % 2], d)
        mask = (row["f"], row.get("g4"))
        require(mask not in groups[key], ("duplicate", index))
        groups[key][mask] = (row["L"], value, slope, index)

    failed = skipped = 0
    values, slopes = [], []
    print("branch  status  L0  first_skip  records (1-based)")
    for t in range(2, 12):
        for case, d in sorted(cases):
            degree = 2*t + d + 2 + (case == "A")
            first = 1 + next((ca if case == "A" else cb)
                             for limit, ca, cb in tables["CLAIMED"] if degree <= limit)
            # Count the interval analytically using q_search.ceiling > 0.
            last = min(60, 4*t + 2*d - 5 - 2*(case == "A"))
            skipped += max(0, last - first + 1)
            group = groups.pop((t, case, d), {})
            for _, value, slope, index in group.values():
                values.append((value, index))
                slopes.append((slope, index))
            masks = {(0, 0), (0, 1), (1, None)} if (t, case, d) == (3, "B", 0) else {
                (0, None), (1, None)}
            start = max((r[0] for r in group.values()), default=0)
            ok = (group.keys() == masks and start <= first
                  and all(z < 0 and slope <= 0 for _, z, slope, _ in group.values()))
            failed += not ok
            print(f"{case}{t}.{d}     {'PASS' if ok else 'FAIL'}    {start}   {first}          "
                  + ",".join(str(r[3]) for r in group.values()))
    require(not groups and not failed and len(rows) == 81, (list(groups), failed, len(rows)))
    print(f"PASS: 81 inequalities, 40 complete branches, {skipped} eligible skips")
    for label, results in (("value", values), ("slope", slopes)):
        worst, index = max(results)
        # Round outward even for the displayed summaries.
        print(f"largest {label} <= {-(-worst * 10**6 // 1)}/1000000 (record {index})")


if __name__ == "__main__":
    main()
