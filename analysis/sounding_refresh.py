#!/usr/bin/env python3
"""Refresh Cutboard sampled data with one command.

Runs a Sounding (Knuth path sampling via sounding_run.cell) over the
requested t/L scope and merges results into docs/sampler_data.json.
Hand-maintained fields (boxes, validation, t14_verdict, cell states,
cells outside the sampled scope) are preserved, never clobbered.

  python3 analysis/sounding_refresh.py --dry-run
  python3 analysis/sounding_refresh.py --enum-q ./enum_q \
      --paths-per-slice 2000 --t-min 14 --t-max 14

Dry-run prints the plan and a modelled estimate from measured path
cost (default 1.7 ms/path from the 2026-12-28 local sounding:
1,524 core-sec / 892,200 paths) and spends nothing.
"""
import argparse
import datetime
import json
import math
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sounding_run  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA = os.path.join(REPO, "docs", "sampler_data.json")
MEASURED_SEC_PER_PATH = 1524 / 892200
CASES = [("A", 0), ("A", 1), ("B", 0), ("B", 1)]


def slice_count(t, L):
    hi = float(sounding_run.ceiling("B", t, 1, L) * L)
    return len([e for e in range(max(1, int(hi * 0.70)),
                                  int(math.ceil(hi))) if e < hi])


def plan(t_min, t_max, l_min, l_max, paths, shadow):
    cells = [(t, L) for t in range(t_min, t_max + 1)
             for L in range(l_min, l_max + 1)]
    slices = sum(slice_count(t, L) for t, L in cells) * len(CASES)
    shadow_cells = [(t, L) for t, L in cells if 4 <= L <= 7] if shadow else []
    slices += sum(slice_count(t, L) for t, L in shadow_cells)
    total_paths = slices * paths
    return {"cells": len(cells), "slices": slices, "paths": total_paths,
            "core_hours_modelled": total_paths * MEASURED_SEC_PER_PATH / 3600,
            "basis": "modelled from measured 1.7ms/path, 2026-12-28 local"}


def merge(data, sampled, shadow, meta):
    """Merge sampled cells into existing data dict in place."""
    by_key = {(c["t"], c["L"]): c for c in data["cells"]}
    for (t, L), agg in sampled.items():
        cell = by_key.setdefault((t, L), {"t": t, "L": L, "state": "probed"})
        cell.update({
            "provenance": meta["label"],
            "sampled_log10": round(math.log10(agg["mean"]), 2),
            "sampled_rel_se": round(agg["se"] / agg["mean"], 3),
            "paths": agg["paths"],
            "width_log10": [round(math.log10(w), 2) if w > 0 else None
                            for w in agg["width"]],
            "quadrants": {k: round(math.log10(v), 2)
                          for k, v in agg["quadrants"].items() if v > 0},
        })
    data["cells"] = [by_key[k] for k in sorted(by_key)]
    for row in data.get("progress", []):
        cells = [sampled[(row["t"], L)] for L in range(2, 9)
                 if (row["t"], L) in sampled]
        if len(cells) == 7:
            mean = sum(c["mean"] for c in cells)
            se = math.sqrt(sum(c["se"] ** 2 for c in cells))
            row.update({"current_log10": round(math.log10(mean), 2),
                        "verified_log10": round(math.log10(mean), 2),
                        "paths": sum(c["paths"] for c in cells),
                        "rel_se": round(se / mean, 3),
                        "provenance": meta["label"] + " L2-8"})
    data["generated"] = meta["generated"]
    data["honesty"] = (
        "Cut names/statuses/owners real from audit docs. "
        f"t={meta['t_min']}-{meta['t_max']} L={meta['l_min']}-{meta['l_max']} "
        f"sampled ({meta['paths']:,} paths, {meta['paths_per_slice']}/E1 "
        "slice, all 4 cases); L>=9 from real caps, not sampled. "
        "Proposed shrink not-yet-measured unless rows say sampled/measured.")
    data["sounding"] = {k: meta[k] for k in
                        ("where", "paths", "paths_per_slice", "wall_sec",
                         "label", "generated")}
    if shadow:
        data["sounding"]["shadow_median_saved_frac"] = {
            name: round(statistics.median(
                s["saved_frac"][name] for s in shadow), 3)
            for name in shadow[0]["saved_frac"]}
    return data


def sample_unit(enum_q, t, L, paths, shadow, workers=4, on_begin=None, on_done=None):
    """Sample one (t, L) cell: the four cases, plus the B1 shadow run at L=4-7.

    Returns (sampled, shadow_row). sampled is the dict merge() takes; shadow_row
    is None when no shadow run applies. on_begin(case, delta) and
    on_done(case, delta, seconds) say which quadrant is being sampled, so a
    caller can show it (analysis/sampler_feed.py); B1 is done after its shadow run.
    """
    shadowed = bool(shadow) and 4 <= L <= 7
    quads, mean, var, total, width = {}, 0.0, 0.0, 0, [0.0] * t
    for case, delta in CASES:
        began = time.time()
        if on_begin:
            on_begin(case, delta)
        r = sounding_run.cell(enum_q, case, delta, t, L, paths, workers=workers)
        quads[f"{case}{delta}"] = r["mean"]
        mean += r["mean"]; var += r["se"] ** 2; total += r["paths"]
        width = [a + b for a, b in zip(width, r["width"])]
        if on_done and not (shadowed and (case, delta) == CASES[-1]):
            on_done(case, delta, time.time() - began)
    sampled = {"mean": mean, "se": math.sqrt(var), "paths": total,
               "width": width, "quadrants": quads}
    row = None
    if shadowed:
        r = sounding_run.cell(enum_q, "B", 1, t, L, paths, shadow,
                              workers=workers)
        tot = r["mean"]
        row = {"t": t, "L": L, "saved_frac": {
            name: sum(x["mean"] * x["shadow"].get(name, 0)
                      for x in r["slices"]) / tot
            for name in shadow.split(",")}}
        if on_done:
            on_done(*CASES[-1], time.time() - began)
    return sampled, row


def run(args):
    p = plan(args.t_min, args.t_max, args.l_min, args.l_max,
             args.paths_per_slice, args.shadow)
    print(json.dumps({"plan": p}, indent=1))
    if args.dry_run:
        print("dry-run: nothing sampled, nothing written")
        return 0
    sampled, shadow, start = {}, [], time.time()
    for t in range(args.t_min, args.t_max + 1):
        for L in range(args.l_min, args.l_max + 1):
            sampled[(t, L)], row = sample_unit(
                args.enum_q, t, L, args.paths_per_slice, args.shadow)
            agg = sampled[(t, L)]
            print(t, L, f"10^{math.log10(agg['mean']):.2f}",
                  f"+-{agg['se'] / agg['mean']:.1%}", flush=True)
            if row:
                shadow.append(row)
    with open(args.data) as f:
        data = json.load(f)
    meta = {"generated": datetime.datetime.now(datetime.timezone.utc)
            .strftime("%Y-%m-%d sounding-refresh"),
            "label": "sampled-refresh", "where": args.where,
            "paths": sum(c["paths"] for c in sampled.values()),
            "paths_per_slice": args.paths_per_slice,
            "wall_sec": round(time.time() - start),
            "t_min": args.t_min, "t_max": args.t_max,
            "l_min": args.l_min, "l_max": args.l_max}
    merge(data, sampled, shadow, meta)
    with open(args.data, "w") as f:
        json.dump(data, f, indent=1)
        f.write("\n")
    print("wrote", args.data)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--enum-q", default="./enum_q")
    ap.add_argument("--data", default=DEFAULT_DATA)
    ap.add_argument("--paths-per-slice", type=int, default=2000)
    ap.add_argument("--t-min", type=int, default=14)
    ap.add_argument("--t-max", type=int, default=17)
    ap.add_argument("--l-min", type=int, default=2)
    ap.add_argument("--l-max", type=int, default=8)
    ap.add_argument("--shadow", default="cube-pair,endpoint-dual",
                    help="comma list, empty disables")
    ap.add_argument("--where", default="local")
    ap.add_argument("--dry-run", action="store_true")
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
