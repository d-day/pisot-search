"""Write real_units_a.txt: a fixed list of real Pisot units for the A1B0/A0 soundness test.

    python3 analysis/cube-pair/astra_a/real_units_gen.py            # rewrite the file
    python3 analysis/cube-pair/astra_a/real_units_gen.py --check    # fail if it would change

Standard library only, no randomness: the candidates are fixed formulas and the choice
is "first candidate in a fixed order", so the output is the same on every machine.
It runs in well under a minute.

Candidates (each made monic with constant term +-1, and reflected z -> -z when P(1) > 0
so that the outside root is above 1):

- `regime`: the reviewer's production-regime family (scratch regime.py, math-fable):
  z^d - a z^(d-1) plus a small tail, d = 28..38, a = 3..10. Its trace is a, its t is
  12..18 and its L is about a.
- `sound`: the deterministic part of review/sound.py's list: McKee-Smyth's degree-16
  unit, the degree-38 trace -2 polynomial P_2, and the families z^n base +- tail,
  n = 3..33. sound.py's random search needs numpy and a seed and is not used.

Only units whose case is A1, B0 or A0 are kept (B1 has its own cut). A candidate is kept
only if real_units.is_pisot says it is Pisot (exact Schur-Cohn test). Nothing else is
checked here: a unit that fails the mass formula or the score must reach the test.

Choice, in this order, with no unit used twice:

1. `grid`: for each trace 3..10, t 13..18, L 4..8, the first Pisot candidate in that
   bucket, preferring the case (A1, B0, A0) rotated by trace + t + L.
2. `f1`: for each case, `regime` units with f = 1 (Q(1) = 0), t >= 13 and L >= 4,
   until that case has 12.
3. `edge`: for each trace, the first unit with t = 12, one with L = 3, one with L = 9
   and one with L = 10 (just outside the production regime t >= 13, L 4..8).
4. `sound`: P_1, P_2 and every third Pisot unit of the families, in order, up to 40.
"""
import argparse
import itertools
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import real_units as R  # noqa: E402

OUT = os.path.join(HERE, "real_units_a.txt")
CASE_ORDER = ("A1", "B0", "A0")


def padd(a, b, sb=1):
    n = max(len(a), len(b))
    a = [0] * (n - len(a)) + a
    b = [0] * (n - len(b)) + b
    return [x + sb * y for x, y in zip(a, b)]


def pmul(a, b):
    out = [0] * (len(a) + len(b) - 1)
    for i, x in enumerate(a):
        for j, y in enumerate(b):
            out[i + j] += x * y
    return out


def regime_candidates():
    """review regime.py's family, same order."""
    for d in range(28, 39):
        for a in range(3, 11):
            base = [1, -a] + [0] * (d - 1)
            tails = [[1], [-1]]
            for j in (1, 2, 3, 5, d // 2, d - 3, d - 2):
                for cj in (1, -1, 2, -2):
                    for c0 in (1, -1):
                        tl = [0] * (d + 1)
                        tl[d - j] = cj
                        tl[d] = c0
                        tails.append(tl)
            for i, j in ((1, 2), (1, 3), (2, 5), (1, d - 2), (3, d - 3)):
                for ci, cj, c0 in itertools.product((1, -1), (1, -1), (1, -1)):
                    tl = [0] * (d + 1)
                    tl[d - i] += ci
                    tl[d - j] += cj
                    tl[d] = c0
                    tails.append(tl)
            for tl in tails:
                yield padd(base, tl)


def sound_candidates():
    """review/sound.py's named examples and families, same order."""
    cyc = lambda p: [1] * p  # noqa: E731
    P1 = [1, 1, -1, -4, -6, -7, -7, -7, -6, -4, -2, -1, 0, 1, 2, 2, 1]
    A1p = pmul(pmul(cyc(2), cyc(3)), pmul(cyc(5), cyc(7)))
    P2 = padd(pmul(pmul(cyc(11), cyc(13)), P1), pmul([1, 0], pmul(A1p, cyc(24))), -1)
    yield "P1", P1
    yield "P2", P2
    families = (
        ([1, -1, -1], ([1, 0, -1], [1], [-1], [1, 0, 1])),
        ([1, 0, -1, -1], ([1, 0, -1], [1], [-1], [1, -1], [1, 1, 0, -1], [1, 0, 0, -1])),
        ([1, -1, 0, -1], ([1], [-1], [1, 0, -1])),
        ([1, -2, 1, -1], ([1], [-1], [1, -1], [1, 0, -1])),
        ([1, -2, -1], ([1], [-1], [1, 1], [1, 0, -1])),
        ([1, -3, 1], ([1], [-1], [1, -1])))
    for n in range(3, 34):
        for base, tails in families:
            for tl in tails:
                for sg in (1, -1):
                    yield "family", padd(base + [0] * n, tl, sg)


def orient(P):
    """Monic, constant +-1, outside root above 1 if Pisot: reflect when P(1) > 0."""
    if P[0] != 1 or abs(P[-1]) != 1:
        return None
    if R.peval(P, 1) > 0:
        d = len(P) - 1
        P = [c * (-1) ** i for i, c in enumerate(P)]
        if P[0] != 1:
            P = [-c for c in P]
        assert P[0] == 1 and len(P) == d + 1
    return P


def describe(P):
    try:
        info = R.decompose(P)
    except R.Reject:
        return None
    if info["case"] not in CASE_ORDER or info["t"] < 2:
        return None
    return info


def build():
    pisot_cache = {}

    def pisot(P):
        key = tuple(P)
        if key not in pisot_cache:
            pisot_cache[key] = R.is_pisot(P)
        return pisot_cache[key]

    pool, seen = [], set()
    for P in regime_candidates():
        P = orient(P)
        if P is None or tuple(P) in seen:
            continue
        seen.add(tuple(P))
        info = describe(P)
        if info is not None:
            pool.append((P, info))

    chosen, used = [], set()

    def take(P, info, why):
        used.add(tuple(P))
        chosen.append((why, P, info))

    # 1. grid
    for trace in range(3, 11):
        for t in range(13, 19):
            for L in range(4, 9):
                rot = (trace + t + L) % 3
                prefs = CASE_ORDER[rot:] + CASE_ORDER[:rot]
                bucket = [(P, i) for P, i in pool
                          if i["trace"] == trace and i["t"] == t and i["L"] == L]
                bucket.sort(key=lambda pi: prefs.index(pi[1]["case"]))  # stable
                for P, info in bucket:
                    if tuple(P) not in used and pisot(P):
                        take(P, info, "grid")
                        break
    # 2. f1
    for case in CASE_ORDER:
        have = sum(1 for _, _, i in chosen if i["case"] == case and i["f"] == 1)
        for P, info in pool:
            if have >= 12:
                break
            if (info["case"] == case and info["f"] == 1 and info["t"] >= 13 and info["L"] >= 4
                    and tuple(P) not in used and pisot(P)):
                take(P, info, "f1")
                have += 1
    # 3. edge
    for trace in range(3, 11):
        for test in (lambda i: i["t"] == 12 and 4 <= i["L"] <= 8,
                     lambda i: i["t"] >= 13 and i["L"] == 3,
                     lambda i: i["t"] >= 13 and i["L"] == 9,
                     lambda i: i["t"] >= 13 and i["L"] == 10):
            for P, info in pool:
                if info["trace"] == trace and test(info) and tuple(P) not in used and pisot(P):
                    take(P, info, "edge")
                    break
    # 4. sound
    n_family = n_sound = 0
    for name, P in sound_candidates():
        P = orient(P)
        if P is None or tuple(P) in used:
            continue
        info = describe(P)
        if info is None or not pisot(P):
            continue
        if name == "family":
            n_family += 1
            if n_family % 3:
                continue
        if n_sound >= 40:
            break
        take(P, info, "sound" if name == "family" else "sound-" + name)
        n_sound += 1
    return chosen


HEADER = """\
# Real Pisot units for analysis/test_cube_pair_real_units_a.py (kernel_a.md section 2).
# Written by analysis/cube-pair/astra_a/real_units_gen.py; do not edit by hand.
# Rebuild: python3 analysis/cube-pair/astra_a/real_units_gen.py  (no randomness, stdlib only)
# Candidates: the reviewer's regime family z^d - a z^(d-1) + small tail (d 28..38, a 3..10)
# and the deterministic families of review/sound.py; choice rules are in the generator.
# Each unit is monic, has constant term +-1, is Pisot by an exact Schur-Cohn test and has
# its outside root above 1. The test re-derives every field below and re-checks Pisot.
# Columns: source trace t L case f degree coefficients (descending, comma-separated)
"""


def render(chosen):
    lines = [HEADER.rstrip("\n")]
    for why, P, i in chosen:
        lines.append("%s %d %d %d %s %d %d %s" % (
            why, i["trace"], i["t"], i["L"], i["case"], i["f"], i["d"], ",".join(map(str, P))))
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if the file would change")
    args = ap.parse_args()
    text = render(build())
    if args.check:
        with open(OUT, encoding="utf-8") as fh:
            same = fh.read() == text
        print("real_units_a.txt is", "up to date" if same else "OUT OF DATE")
        sys.exit(0 if same else 1)
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print("wrote", OUT, len(text.splitlines()) - HEADER.count("\n"), "units")


if __name__ == "__main__":
    main()
