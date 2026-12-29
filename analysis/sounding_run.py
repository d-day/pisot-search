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


def ceiling(case, t, delta, L):
    return Fraction(4 * t + 2 * delta - 2 * (3 if case == "A" else 2) - L, 2)


def run_slice(job):
    enum_q, case, delta, t, L, e1, paths, shadow = job
    c = ceiling(case, t, delta, L)
    env = dict(os.environ, ENUM_Q_MODE=f"{case}{delta}",
               ENUM_Q_SAMPLE_PATHS=str(paths),
               ENUM_Q_SAMPLE_SEED=str(1000 + e1))
    if shadow:
        env["ENUM_Q_SHADOW"] = shadow
    start = time.time()
    proc = subprocess.run(
        [enum_q, str(t), str(L), str(c.numerator), str(c.denominator),
         str(e1), str(e1), "1", "0", "1", "0"],
        env=env, capture_output=True, text=True, timeout=900)
    if proc.returncode:
        raise RuntimeError(proc.stderr[-500:])
    _, parsed = parse_paths(proc.stdout)
    est = aggregate(parsed, [s for s in shadow.split(",") if s])
    return {"case": case, "delta": delta, "t": t, "L": L, "e1": e1,
            "paths": paths, "sec": time.time() - start,
            "mean": est["nodes"]["mean"], "se": est["nodes"]["se"],
            "width": est["width_by_depth"],
            "shadow": {k: v["saved_frac"] for k, v in est["shadow"].items()},
            "shadow_all": est.get("shadow_all_saved_frac")}


def cell(enum_q, case, delta, t, L, paths, shadow="", workers=4):
    hi = float(ceiling(case, t, delta, L) * L)
    e1s = [e for e in range(max(1, int(hi * 0.70)), int(math.ceil(hi)))
           if e < hi]
    jobs = [(enum_q, case, delta, t, L, e, paths, shadow) for e in e1s]
    with ThreadPoolExecutor(workers) as pool:
        res = list(pool.map(run_slice, jobs))
    return {"case": case, "delta": delta, "t": t, "L": L,
            "mean": sum(r["mean"] for r in res),
            "se": math.sqrt(sum(r["se"] ** 2 for r in res)),
            "width": [sum(r["width"][d] for r in res) for d in range(t)],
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
