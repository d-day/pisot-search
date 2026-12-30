#!/usr/bin/env python3
"""Refresh Cutboard sampled data with one command.

Runs a Sounding (Knuth path sampling via sounding_run.cell) over the
requested t/L scope and merges results into docs/sampler_data.json.
Hand-maintained fields (boxes, validation, t14_verdict, cell states,
cells outside the sampled scope) are preserved, never clobbered.

  python3 analysis/sounding_refresh.py --dry-run
  python3 analysis/sounding_refresh.py --enum-q ./enum_q \
      --paths-per-slice 2000 --t-min 14 --t-max 14
  python3 analysis/sounding_refresh.py --enum-q ./enum_q \
      --label fleet-2000 --pin-baseline

With --label the run also writes a new immutable sample file
docs/samples/<date>-<label>.json and appends docs/samples/index.json;
an existing sample is never overwritten (the run refuses up front).
Without --label only the sampler_data.json merge happens, as before.

Dry-run prints the plan and a modelled estimate from measured path
cost (default 1.7 ms/path from the 2026-12-28 local sounding:
1,524 core-sec / 892,200 paths) and spends nothing.
"""
import argparse
import datetime
import json
import math
import os
import re
import subprocess
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sounding_run  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATA = os.path.join(REPO, "docs", "sampler_data.json")
DEFAULT_SAMPLES = os.path.join(REPO, "docs", "samples")
# Set per slice by sounding_run.cell, so not part of a sample's settings.
PER_SLICE_ENV = {"ENUM_Q_MODE", "ENUM_Q_SAMPLE_PATHS",
                 "ENUM_Q_SAMPLE_SEED", "ENUM_Q_SHADOW"}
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


# --- Sample library: immutable samples under docs/samples/ -----------------
# One file per sample, <date>-<label>.json, never overwritten once written,
# plus index.json (a list, oldest first) naming every sample. A later PR
# reads the index to offer A/B comparisons; this module only writes it.

def slugify(label):
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    if not slug:
        raise ValueError(f"label {label!r} has no usable characters")
    return slug


def sample_id(date, label):
    return f"{date}-{slugify(label)}"


def parse_settings(items):
    """--settings KEY=VALUE items; ENUM_Q_* only, so nothing else leaks in."""
    settings = {}
    for item in items or []:
        key, eq, value = item.partition("=")
        if not eq or not key.startswith("ENUM_Q_"):
            raise ValueError(
                f"--settings wants ENUM_Q_NAME=value, got {item!r}")
        settings[key] = value
    return settings


def capture_env_settings(env=None, extra=None):
    """ENUM_Q_* settings a run actually used: environment plus --settings."""
    env = os.environ if env is None else env
    settings = {k: v for k, v in sorted(env.items())
                if k.startswith("ENUM_Q_") and k not in PER_SLICE_ENV}
    settings.update(extra or {})
    return settings


def enum_q_version(repo=REPO):
    path = os.path.join(repo, "muse-resume", "pipeline", "q_search.py")
    try:
        with open(path) as f:
            m = re.search(r"^ENUM_Q_VERSION = (\d+)", f.read(), re.M)
    except OSError:
        return None
    return int(m.group(1)) if m else None


def git_sha(repo=REPO):
    try:
        out = subprocess.run(["git", "-C", repo, "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None


def _shadow_block(cuts, per_cell, median=None):
    if median is None and per_cell:
        median = {name: round(statistics.median(
            r["saved_frac"][name] for r in per_cell), 3) for name in cuts}
    return {"cuts": list(cuts), "median_saved_frac": median or {},
            "per_cell": per_cell}


def build_sample(meta, sampled, shadow):
    """Sample dict from sampled aggregates, as sample_unit returns them."""
    cells = []
    for (t, L), agg in sorted(sampled.items()):
        cells.append({
            "t": t, "L": L,
            "log10": round(math.log10(agg["mean"]), 2),
            "rel_se": round(agg["se"] / agg["mean"], 3),
            "quadrants": {k: round(math.log10(v), 2)
                          for k, v in agg["quadrants"].items() if v > 0},
            "width_log10": [round(math.log10(w), 2) if w > 0 else None
                            for w in agg["width"]],
            "paths": agg["paths"]})
    row_totals = []
    for t in sorted({t for t, _ in sampled}):
        aggs = [sampled[k] for k in sorted(sampled) if k[0] == t]
        mean = sum(a["mean"] for a in aggs)
        se = math.sqrt(sum(a["se"] ** 2 for a in aggs))
        row_totals.append({"t": t, "log10": round(math.log10(mean), 2),
                           "rel_se": round(se / mean, 3),
                           "paths": sum(a["paths"] for a in aggs)})
    cuts = list(shadow[0]["saved_frac"]) if shadow else meta.get("shadow", [])
    return {"id": meta["id"], "metadata": meta, "cells": cells,
            "row_totals": row_totals,
            "shadow": _shadow_block(cuts, shadow or [])}


def sample_from_sampler_data(data, label, date, pin_note=None):
    """Migrate the sample already baked into sampler_data.json, as-is.

    Cell and row values are copied, not recomputed; anything the old file
    did not record (env settings, per-cell shadow) stays empty and is
    named in metadata["notes"] instead of being invented.
    """
    snd = data["sounding"]
    cells = [{"t": c["t"], "L": c["L"], "log10": c["sampled_log10"],
              "rel_se": c["sampled_rel_se"], "quadrants": c["quadrants"],
              "width_log10": c["width_log10"], "paths": c["paths"]}
             for c in data["cells"] if "sampled_log10" in c]
    cells.sort(key=lambda c: (c["t"], c["L"]))
    ts = sorted({c["t"] for c in cells})
    ls = sorted({c["L"] for c in cells})
    meta = {
        "id": sample_id(date, label), "date": date, "label": slugify(label),
        "timestamp": date,
        "git_sha": snd.get("commit"),
        "enum_q_version": enum_q_version(),
        "settings": {},
        "paths_per_slice": snd["paths_per_slice"],
        "paths": snd["paths"],
        "seed": {"scheme": "1000+e1", "base": 1000},
        "scope": {"t_min": ts[0], "t_max": ts[-1],
                  "l_min": ls[0], "l_max": ls[-1]},
        "shadow": sorted(snd.get("shadow_median_saved_frac", {})),
        "where": snd["where"], "wall_sec": snd.get("wall_sec"),
        "cpu_sec": snd.get("cpu_sec"),
        "migrated_from": "docs/sampler_data.json",
        "notes": ["env settings and per-cell shadow were not recorded "
                  "for this run; settings {} means enum_q defaults at "
                  "git_sha, not a measured capture"],
    }
    if pin_note:
        meta["notes"].append(pin_note)
    row_totals = [{"t": r["t"], "log10": r["current_log10"],
                   "rel_se": r["rel_se"], "paths": r["paths"]}
                  for r in data.get("progress", []) if r["t"] in ts]
    return {"id": meta["id"], "metadata": meta, "cells": cells,
            "row_totals": row_totals,
            "shadow": _shadow_block(meta["shadow"], [],
                                    snd.get("shadow_median_saved_frac"))}


def read_index(samples_dir):
    path = os.path.join(samples_dir, "index.json")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return json.load(f)


def check_sample_free(samples_dir, sid):
    """Refuse before any sampling if this sample id is already taken."""
    if os.path.exists(os.path.join(samples_dir, sid + ".json")):
        raise FileExistsError(
            f"sample {sid} already exists; samples are immutable, "
            "pick a new --label")
    if any(e["id"] == sid for e in read_index(samples_dir)):
        raise FileExistsError(
            f"sample {sid} is already in the index; pick a new --label")


def write_sample(samples_dir, sample, pin_baseline=False):
    """Write one immutable sample file and append its index entry."""
    meta = sample["metadata"]
    sid = sample["id"]
    check_sample_free(samples_dir, sid)
    os.makedirs(samples_dir, exist_ok=True)
    path = os.path.join(samples_dir, sid + ".json")
    with open(path, "x") as f:  # "x": never overwrite, even racing
        json.dump(sample, f, indent=1)
        f.write("\n")
    index = read_index(samples_dir)
    if pin_baseline:
        for entry in index:
            entry["pinned_baseline"] = False
    index.append({
        "id": sid, "date": meta["date"], "label": meta["label"],
        "paths_per_slice": meta["paths_per_slice"],
        "enum_q_version": meta["enum_q_version"],
        "settings": meta["settings"], "scope": meta["scope"],
        "file": sid + ".json", "pinned_baseline": bool(pin_baseline)})
    with open(os.path.join(samples_dir, "index.json"), "w") as f:
        json.dump(index, f, indent=1)
        f.write("\n")
    return path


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
    settings = parse_settings(args.settings)
    date = args.date or datetime.datetime.now(
        datetime.timezone.utc).strftime("%Y-%m-%d")
    if args.pin_baseline and not args.label:
        print("--pin-baseline needs --label", file=sys.stderr)
        return 2
    if args.migrate_current:
        if not args.label:
            print("--migrate-current needs --label", file=sys.stderr)
            return 2
        sid = sample_id(date, args.label)
        check_sample_free(args.samples_dir, sid)
        with open(args.data) as f:
            sample = sample_from_sampler_data(json.load(f), args.label, date)
        if args.dry_run:
            print(f"dry-run: would write sample {sid}, nothing written")
            return 0
        print("wrote", write_sample(args.samples_dir, sample,
                                    args.pin_baseline))
        return 0
    sid = sample_id(date, args.label) if args.label else None
    if sid:
        # Refuse before sampling, not after: a taken label wastes no paths.
        check_sample_free(args.samples_dir, sid)
    p = plan(args.t_min, args.t_max, args.l_min, args.l_max,
             args.paths_per_slice, args.shadow)
    print(json.dumps({"plan": p}, indent=1))
    if args.dry_run:
        print("dry-run: nothing sampled, nothing written")
        return 0
    os.environ.update(settings)  # sounding_run passes os.environ to enum_q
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
    wall = round(time.time() - start)
    if sid:
        meta = {
            "id": sid, "date": date, "label": slugify(args.label),
            "timestamp": datetime.datetime.now(datetime.timezone.utc)
                .isoformat(timespec="seconds"),
            "git_sha": git_sha(), "enum_q_version": enum_q_version(),
            "settings": capture_env_settings(extra=settings),
            "paths_per_slice": args.paths_per_slice,
            "paths": sum(c["paths"] for c in sampled.values()),
            "seed": {"scheme": "1000+e1", "base": 1000},
            "scope": {"t_min": args.t_min, "t_max": args.t_max,
                      "l_min": args.l_min, "l_max": args.l_max},
            "shadow": [c for c in args.shadow.split(",") if c],
            "where": args.where, "wall_sec": wall, "cpu_sec": None}
        print("wrote", write_sample(
            args.samples_dir, build_sample(meta, sampled, shadow),
            args.pin_baseline))
    with open(args.data) as f:
        data = json.load(f)
    meta = {"generated": datetime.datetime.now(datetime.timezone.utc)
            .strftime("%Y-%m-%d sounding-refresh"),
            "label": "sampled-refresh", "where": args.where,
            "paths": sum(c["paths"] for c in sampled.values()),
            "paths_per_slice": args.paths_per_slice,
            "wall_sec": wall,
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
    ap.add_argument("--label", default=None,
                    help="also write immutable docs/samples/<date>-<label>.json")
    ap.add_argument("--pin-baseline", action="store_true",
                    help="mark the new sample as the pinned baseline")
    ap.add_argument("--settings", action="append", default=[],
                    metavar="ENUM_Q_NAME=value",
                    help="enum_q setting for this run; recorded in the sample")
    ap.add_argument("--samples-dir", default=DEFAULT_SAMPLES)
    ap.add_argument("--date", default=None,
                    help="sample date YYYY-MM-DD (default: today, UTC)")
    ap.add_argument("--migrate-current", action="store_true",
                    help="write the sample already in --data as a library "
                         "entry; samples nothing")
    ap.add_argument("--dry-run", action="store_true")
    try:
        return run(ap.parse_args(argv))
    except (FileExistsError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
