#!/usr/bin/env python3
"""Run a local Sounding: sample t=8-17, L=2-8, all four cases.

Each (case, t, L) cell is summed over fixed-E1 slices in the feasible
band E1 in [0.70, 1.00) * ceiling * L, 200 paths per slice by default.
B1 peak cells also get a shadow run (cube-pair, endpoint-dual), whose
sampled tree excludes those cuts. Output is JSON on stdout; the
Cutboard data file records the aggregates derived from it.

This runs wherever it is invoked. The 2026-12-28 sounding ran on a
local VM, not the fleet: fleet nodes were all stopped and AWS nodes
were near their shown budgets, so no cloud machine was launched.
Modelled fleet cost for the same work is cents (see docs/SOUNDING.md).
"""
import argparse
import json
import math
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sampler import aggregate, parse_paths  # noqa: E402


# Which tree a slice samples (looking-glass phase 0, PR 865). Measurement only; none of them is a proof run.
#   prod      : the production tree, ENUM_Q_MODE=<case><delta> (the default, as before)
#   raw       : the same Q slices with case-independent prunes only (ENUM_Q_MODE=RAW)
#   companion : a floor for the companion search, see companion_slice
ARMS = ("prod", "raw", "companion")


def ceiling(case, t, delta, L):
    return Fraction(4 * t + 2 * delta - 2 * (3 if case == "A" else 2) - L, 2)


def companion_slice(case, delta, t, L):
    """(m, E1) of the companion W~ = sW of a trace -2 cell (case, delta, t, L).

    W~ has degree m = t + e + delta (e = 1 in case A), leading coefficient 2, and by D1 of
    docs/T16_T17_CUT_PROPOSALS.md w_1 = L + 2k - 4m - 2(e - delta) with k = 2, so its root sum
    times 2 is E1 = 4m + 2(e - delta) - L - 4 (checked on all 937 units of
    analysis/root_coordinate_cuts/data/units1.json). Sampled in RAW mode, the tree keeps every root
    in (0, 4); the true companion may have its top root above 4, so this tree is a floor.
    """
    e = 1 if case == "A" else 0
    m = t + e + delta
    return m, 4 * m + 2 * (e - delta) - L - 4


def run_slice(job):
    enum_q, case, delta, t, L, e1, paths, shadow = job[:8]
    arm, seed_base = job[8:] if len(job) > 8 else ("prod", 1000)
    tq, Lq, c, mode = t, L, ceiling(case, t, delta, L), f"{case}{delta}"
    if arm == "raw":
        mode = "RAW"
    elif arm == "companion":
        tq, e1 = companion_slice(case, delta, t, L)
        Lq, c, mode = 2, Fraction(e1 + 1, 2), "RAW"
    env = dict(os.environ, ENUM_Q_MODE=mode,
               ENUM_Q_SAMPLE_PATHS=str(paths),
               ENUM_Q_SAMPLE_SEED=str(seed_base + e1))
    if shadow:
        env["ENUM_Q_SHADOW"] = shadow
    start = time.time()
    proc = subprocess.run(
        [enum_q, str(tq), str(Lq), str(c.numerator), str(c.denominator),
         str(e1), str(e1), "1", "0", "1", "0"],
        env=env, capture_output=True, text=True, timeout=900)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-500:])
    _, parsed = parse_paths(proc.stdout)
    est = aggregate(parsed, [s for s in shadow.split(",") if s])
    return {"case": case, "delta": delta, "t": t, "L": L, "e1": e1, "arm": arm,
            "paths": paths, "sec": time.time() - start,
            "mean": est["nodes"]["mean"], "se": est["nodes"]["se"],
            "width": est["width_by_depth"],
            "shadow": {k: v["saved_frac"] for k, v in est["shadow"].items()},
            "shadow_all": est.get("shadow_all_saved_frac")}


def cell(enum_q, case, delta, t, L, paths, shadow="", workers=4, arm="prod", seed_base=1000):
    if arm not in ARMS:
        raise ValueError(f"unknown arm {arm!r}; one of {ARMS}")
    if arm == "companion":       # one slice: D1 fixes the companion's root sum
        e1s = [None]
    else:
        hi = float(ceiling(case, t, delta, L) * L)
        e1s = [e for e in range(max(1, int(hi * 0.70)), int(math.ceil(hi)))
               if e < hi]
    jobs = [(enum_q, case, delta, t, L, e, paths, shadow, arm, seed_base) for e in e1s]
    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(run_slice, jobs))
    depth = max(len(r["width"]) for r in res)     # m > t for the companion
    return {"case": case, "delta": delta, "t": t, "L": L, "arm": arm,
            "mean": sum(r["mean"] for r in res),
            "se": math.sqrt(sum(r["se"] ** 2 for r in res)),
            "width": [sum(r["width"][d] for r in res if d < len(r["width"])) for d in range(depth)],
            "paths": sum(r["paths"] for r in res),
            "sec": sum(r["sec"] for r in res), "slices": res}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--enum-q", default="./enum_q")
    ap.add_argument("--paths-per-slice", type=int, default=200)
    ap.add_argument("--t-min", type=int, default=8)
    ap.add_argument("--t-max", type=int, default=17)
    ap.add_argument("--l-min", type=int, default=2)
    ap.add_argument("--l-max", type=int, default=8)
    args = ap.parse_args(argv)
    out = {"cells": [], "shadow_b1": [], "started": time.time()}
    for t in range(args.t_min, args.t_max + 1):
        for L in range(args.l_min, args.l_max + 1):
            for case, delta in [("A", 0), ("A", 1), ("B", 0), ("B", 1)]:
                r = cell(args.enum_q, case, delta, t, L,
                         args.paths_per_slice)
                r.pop("slices")
                out["cells"].append(r)
                print(t, L, case, delta, f"{r['mean']:.4g}", flush=True)
            if 4 <= L <= 7:
                r = cell(args.enum_q, "B", 1, t, L, args.paths_per_slice,
                         "cube-pair,endpoint-dual")
                tot = r["mean"]
                saved = {name: sum(x["mean"] * x["shadow"].get(name, 0)
                                   for x in r["slices"]) / tot
                         for name in ("cube-pair", "endpoint-dual")}
                out["shadow_b1"].append(
                    {"t": t, "L": L, "mean_without": tot, "se": r["se"],
                     "paths": r["paths"], "saved_frac": saved,
                     "all_saved_frac": sum(
                         x["mean"] * (x["shadow_all"] or 0)
                         for x in r["slices"]) / tot})
    out["wall"] = time.time() - out["started"]
    json.dump(out, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
