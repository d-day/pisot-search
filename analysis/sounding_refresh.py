#!/usr/bin/env python3
"""Refresh Cutboard sampled data with one command.

Runs a Sounding (Knuth path sampling via sounding_run.cell) over the
requested t/L scope (default t=8-17, L=2-8: the closed rows t=8-13 are
sampled too, so they can be read against their exact ledger counts) and
merges results into docs/sampler_data.json.
Hand-maintained fields (boxes, validation, t14_verdict, cell states,
cells outside the sampled scope) are preserved, never clobbered.

  python3 analysis/sounding_refresh.py --dry-run
  python3 analysis/sounding_refresh.py --enum-q ./enum_q \
      --paths-per-slice 2000 --t-min 14 --t-max 14
  python3 analysis/sounding_refresh.py --write-exact-overlay
  python3 analysis/sounding_refresh.py --migrate-run sampler-2 --label fleet-20000
  python3 analysis/sounding_refresh.py --enum-q ./enum_q \
      --label fleet-2000 --pin-baseline

With --label the run also writes a new immutable sample file
docs/samples/<date>-<label>.json and appends docs/samples/index.json;
an existing sample is never overwritten (the run refuses up front).
Without --label only the sampler_data.json merge happens, as before.

Dry-run prints the plan, per-row path counts and a modelled estimate
from measured path cost, and spends nothing. Two measured bases are
shown, both labelled modelled: the 2026-12-28 local sounding
(1,524 core-sec over 1,073,200 paths including shadow slices) and the
2026-12-29 fleet sampler-1 run (1,944 core-sec over 10,732,000 paths
including shadow slices). Neither is billed cost, and per-path cost
falls at low t, so the t=8-13 part is an overestimate on either basis.

Closed-row calibration: docs/certified_exact.json holds the exact
ledger node counts for the CERTIFIED rows t=8-13 (see exact_overlay
below for what they do and do not measure). Sample files and the
sampler_data merge carry them as exact_* fields beside the sampled
values; --write-exact-overlay rebuilds that file from the ledger.
"""
import argparse
import datetime
import gzip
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
DEFAULT_EXACT = os.path.join(REPO, "docs", "certified_exact.json")
DEFAULT_RUNS = os.path.join(REPO, "docs", "sampler_runs.json")
DEFAULT_CERTIFIED = os.path.join(REPO, "docs", "certified_rows.json")
# Set per slice by sounding_run.cell, so not part of a sample's settings.
PER_SLICE_ENV = {"ENUM_Q_MODE", "ENUM_Q_SAMPLE_PATHS",
                 "ENUM_Q_SAMPLE_SEED", "ENUM_Q_SHADOW"}
# Measured path costs, shadow slices included in both path counts.
LOCAL_SEC_PER_PATH = 1524 / 1073200    # 2026-12-28 local, 200/slice
FLEET_SEC_PER_PATH = 1944 / 10732000   # 2026-12-29 sampler-1, 2000/slice
MEASURED_SEC_PER_PATH = LOCAL_SEC_PER_PATH
CASES = [("A", 0), ("A", 1), ("B", 0), ("B", 1)]


def slice_count(t, L, case="B", delta=1):
    hi = float(sounding_run.ceiling(case, t, delta, L) * L)
    return len([e for e in range(max(1, int(hi * 0.70)),
                                  int(math.ceil(hi))) if e < hi])


def plan(t_min, t_max, l_min, l_max, paths, shadow):
    """Slices/paths per row and in total, with modelled core-hours.

    paths counts every path walked, shadow slices included; sampled_paths
    is the four-case part a sample records as its path count. The two
    core-hour figures are modelled from the measured bases above, not
    billed, and overstate low t where paths are shallower.
    """
    rows = []
    for t in range(t_min, t_max + 1):
        cells = [(t, L) for L in range(l_min, l_max + 1)]
        slices = sum(slice_count(t, L, case, delta)
                     for t, L in cells for case, delta in CASES)
        shadow_slices = (sum(slice_count(t, L) for t, L in cells
                             if 4 <= L <= 7) if shadow else 0)
        rows.append({"t": t, "cells": len(cells), "slices": slices,
                     "shadow_slices": shadow_slices,
                     "sampled_paths": slices * paths,
                     "shadow_paths": shadow_slices * paths,
                     "paths": (slices + shadow_slices) * paths})
    total = sum(r["paths"] for r in rows)
    return {"scope": {"t_min": t_min, "t_max": t_max,
                      "l_min": l_min, "l_max": l_max},
            "paths_per_slice": paths,
            "cells": sum(r["cells"] for r in rows),
            "slices": sum(r["slices"] + r["shadow_slices"] for r in rows),
            "sampled_paths": sum(r["sampled_paths"] for r in rows),
            "shadow_paths": sum(r["shadow_paths"] for r in rows),
            "paths": total, "rows": rows,
            "core_hours_modelled": total * LOCAL_SEC_PER_PATH / 3600,
            "core_hours_modelled_fleet_basis":
                total * FLEET_SEC_PER_PATH / 3600,
            "basis": "modelled, not billed: local basis 1.42ms/path "
                     "(1524 core-sec / 1,073,200 paths incl. shadow, "
                     "2026-12-28 local t=14-17); fleet basis 0.18ms/path "
                     "(1944 core-sec / 10,732,000 paths incl. shadow, "
                     "2026-12-29 sampler-1 t=14-17); per-path cost falls "
                     "at low t, so t=8-13 is overestimated on both"}



# --- Closed-row calibration: exact ledger counts for CERTIFIED rows -------
# Source: nodes_total in the committed ledger (q_search_results.jsonl plus
# the per-cell archive under ledger/), for rows docs/certified_rows.json
# lists as CERTIFIED, t=8-13, L=2-8. These are exact counts of nodes the
# historical proof runs visited. They are NOT the quantity the sampler
# estimates, in four ways the overlay states wherever it is shown:
#   * whole cell, all E1; the sampler sums only E1 in [0.70, 1.00)*ceiling*L;
#   * cuts and enum_q version as they were when each cell ran (they differ
#     across rows), with no shadow exclusion;
#   * split runs sum subtask nodes_total, recounting shared prefixes;
#   * B0 often has no count of its own: A1 and B0 share one enumeration
#     (qcache_hit), so B0 carries the shared A1/B0 tree count, labelled.
# A quadrant with no ledger record (capped out of the certified universe,
# e.g. A1 at t=9 L=7-8) makes the cell exact_complete=false and its
# exact_nodes null: a partial sum would read as a whole-cell count.
# The compact result is committed as docs/certified_exact.json so merges
# never rescan the ledger (the t=13 archive alone is tens of MB of
# survivors); --write-exact-overlay rebuilds it.

EXACT_SOURCE = ("ledger nodes_total: muse-resume/pipeline/"
                "q_search_results.jsonl + muse-resume/pipeline/ledger/ "
                "archive, rows CERTIFIED in docs/certified_rows.json")
EXACT_COMPARABILITY = (
    "exact_* is nodes visited by the historical proof runs: whole cell "
    "(all E1), cuts/version as run then, split runs recount shared "
    "prefixes, B0 often the shared A1/B0 tree. Sampled is the E1 band "
    "[0.70,1.00)*ceiling*L under current cuts with shadow cuts excluded. "
    "Read exact vs sampled as order-of-magnitude calibration, not a ratio "
    "verdict on the sampler.")
_LEDGER_HEAD = re.compile(
    r'^\{"case": "([AB])", "t": (\d+), "delta": (\d+), "L": (\d+),')
_SPLIT_NODES = re.compile(r'"split": \{[^}]*"nodes_total": (\d+)')
_STDERR_NODES = re.compile(r'nodes_total=(\d+)')


def ledger_record_nodes(text):
    """(key, nodes, how) from one ledger record's JSON text, or None.

    Regex, not json.loads: archive records carry megabytes of survivors
    this does not need. how is "split", "stderr", or "qcache_hit" (B0
    filtered the shared A1/B0 cache and visited no tree of its own);
    nodes is None when the record carries no count.
    """
    m = _LEDGER_HEAD.match(text)
    if not m:
        return None
    key = (m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)))
    m = _SPLIT_NODES.search(text)
    if m and int(m.group(1)) > 0:
        return key, int(m.group(1)), "split"
    m = _STDERR_NODES.search(text)
    if m and int(m.group(1)) > 0:
        return key, int(m.group(1)), "stderr"
    if '"qcache_hit": true' in text or '"stderr": "qcache_hit"' in text:
        return key, None, "qcache_hit"
    return key, None, "unrecorded"


def build_exact_overlay(records, certified_ts, t_min=8, t_max=13,
                        l_min=2, l_max=8):
    """Exact overlay dict from ledger_record_nodes triples.

    Only CERTIFIED rows in scope get exact fields. Duplicate records of a
    quadrant that disagree on nodes make the cell incomplete, named in
    exact_missing, rather than picking one.
    """
    by_key = {}
    for key, nodes, how in records:
        by_key.setdefault(key, []).append((nodes, how))
    cells, rows = [], []
    for t in range(t_min, t_max + 1):
        if t not in certified_ts:
            continue
        row_cells = []
        for L in range(l_min, l_max + 1):
            quads, missing, shared_b0 = {}, [], False
            for case, delta in CASES:
                name = f"{case}{delta}"
                recs = by_key.get((case, t, delta, L), [])
                counted = {(n, h) for n, h in recs if n}
                if len({n for n, _ in counted}) > 1:
                    missing.append(name + " (duplicate records disagree)")
                elif counted:
                    nodes, how = sorted(counted)[0]
                    quads[name] = {"nodes": nodes,
                                   "log10": round(math.log10(nodes), 2),
                                   "from": how}
                elif name == "B0" and "A1" in quads:
                    # Shared A1/B0 enumeration: same ceiling, one tree.
                    quads[name] = {"nodes": quads["A1"]["nodes"],
                                   "log10": quads["A1"]["log10"],
                                   "from": "shared A1/B0 tree (qcache_hit)"}
                    shared_b0 = True
                else:
                    missing.append(name)
            complete = not missing
            total = sum(q["nodes"] for q in quads.values()) if complete else None
            cell = {"t": t, "L": L, "exact_nodes": total,
                    "exact_log10": round(math.log10(total), 2) if total else None,
                    "exact_complete": complete, "exact_missing": missing,
                    "exact_quadrants": quads, "exact_b0_shared": shared_b0}
            cells.append(cell)
            row_cells.append(cell)
        complete = all(c["exact_complete"] for c in row_cells)
        total = (sum(c["exact_nodes"] for c in row_cells)
                 if complete else None)
        rows.append({"t": t, "exact_nodes": total,
                     "exact_log10": round(math.log10(total), 2) if total else None,
                     "exact_complete": complete,
                     "exact_missing_cells": [[c["t"], c["L"]] for c in row_cells
                                             if not c["exact_complete"]]})
    return {"generated_by": "analysis/sounding_refresh.py --write-exact-overlay",
            "source": EXACT_SOURCE, "comparability": EXACT_COMPARABILITY,
            "certified_rows": sorted(t for t in certified_ts
                                     if t_min <= t <= t_max),
            "scope": {"t_min": t_min, "t_max": t_max,
                      "l_min": l_min, "l_max": l_max},
            "cells": cells, "rows": rows}


def scan_ledger_exact(repo=REPO):
    """Rebuild the exact overlay from the committed ledger and archive."""
    with open(os.path.join(repo, "docs", "certified_rows.json")) as f:
        certified = json.load(f)
    certified_ts = {r["t"] for r in certified["certified"]}
    records = []
    ledger = os.path.join(repo, "muse-resume", "pipeline",
                          "q_search_results.jsonl")
    with open(ledger) as f:
        for line in f:
            got = ledger_record_nodes(line)
            if got and 8 <= got[0][1] <= 13:
                records.append(got)
    archive = os.path.join(repo, "muse-resume", "pipeline", "ledger")
    for root, _dirs, files in os.walk(archive):
        for name in sorted(files):
            if name.endswith(".json.gz"):
                with gzip.open(os.path.join(root, name), "rt") as f:
                    got = ledger_record_nodes(f.read())
                if got and 8 <= got[0][1] <= 13:
                    records.append(got)
    overlay = build_exact_overlay(records, certified_ts)
    overlay["ledger_sha256"] = certified["inputs"]["ledger"]["sha256"]
    overlay["ledger_records"] = certified["inputs"]["ledger"]["records"]
    return overlay


def load_exact_overlay(path=DEFAULT_EXACT):
    """Committed exact overlay, or None when it has not been built."""
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def exact_cell_fields(overlay, t, L):
    """exact_* fields for one cell, or {} when no exact count applies."""
    if not overlay:
        return {}
    for cell in overlay["cells"]:
        if cell["t"] == t and cell["L"] == L:
            return {k: cell[k] for k in
                    ("exact_nodes", "exact_log10", "exact_complete",
                     "exact_missing", "exact_quadrants", "exact_b0_shared")}
    return {}


def exact_row_fields(overlay, t):
    if not overlay:
        return {}
    for row in overlay["rows"]:
        if row["t"] == t:
            return {k: row[k] for k in
                    ("exact_nodes", "exact_log10", "exact_complete",
                     "exact_missing_cells")}
    return {}


def exact_overlay_note(overlay, scope):
    """Metadata block naming the overlay a sample does or does not carry."""
    if overlay and scope["t_min"] <= 13:
        return {"source": overlay["source"],
                "comparability": overlay["comparability"],
                "certified_rows": overlay["certified_rows"]}
    return {"source": None,
            "comparability": "no exact overlay: scope has no CERTIFIED "
                             "row (t=8-13) in it",
            "certified_rows": overlay["certified_rows"] if overlay else []}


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


def build_sample(meta, sampled, shadow, exact=None):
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
            "paths": agg["paths"],
            **exact_cell_fields(exact, t, L)})
    row_totals = []
    for t in sorted({t for t, _ in sampled}):
        aggs = [sampled[k] for k in sorted(sampled) if k[0] == t]
        mean = sum(a["mean"] for a in aggs)
        se = math.sqrt(sum(a["se"] ** 2 for a in aggs))
        row_totals.append({"t": t, "log10": round(math.log10(mean), 2),
                           "rel_se": round(se / mean, 3),
                           "paths": sum(a["paths"] for a in aggs),
                           **exact_row_fields(exact, t)})
    cuts = list(shadow[0]["saved_frac"]) if shadow else meta.get("shadow", [])
    meta = {**meta, "exact_overlay": exact_overlay_note(exact, meta["scope"])}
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
    meta["exact_overlay"] = exact_overlay_note(load_exact_overlay(),
                                               meta["scope"])
    row_totals = [{"t": r["t"], "log10": r["current_log10"],
                   "rel_se": r["rel_se"], "paths": r["paths"]}
                  for r in data.get("progress", []) if r["t"] in ts]
    return {"id": meta["id"], "metadata": meta, "cells": cells,
            "row_totals": row_totals,
            "shadow": _shadow_block(meta["shadow"], [],
                                    snd.get("shadow_median_saved_frac"))}



def sample_from_sampler_runs(doc, run_id, label, date=None):
    """Migrate one docs/sampler_runs.json run into the sample library.

    That file keeps only per-cell log10/rel_se/paths, so quadrants, width,
    shadow, settings, git sha and cpu are absent and named as gaps in
    metadata["notes"], never invented. Row totals are derived from the
    rounded per-cell values and labelled derived. Raises ValueError when
    the run is absent or its cells do not form a complete t x L grid.
    """
    runs = [r for r in doc.get("runs", []) if r.get("id") == run_id]
    if not runs:
        raise ValueError(f"no run {run_id!r} in sampler_runs.json")
    run = runs[0]
    cells = sorted(run["cells"], key=lambda c: (c["t"], c["L"]))
    ts = sorted({c["t"] for c in cells})
    ls = sorted({c["L"] for c in cells})
    if [(c["t"], c["L"]) for c in cells] != [(t, L) for t in ts for L in ls]:
        raise ValueError(f"run {run_id} cells are not a complete grid: "
                         f"{len(cells)} cells for t={ts} L={ls}")
    if sum(c["paths"] for c in cells) != run["paths"]:
        raise ValueError(f"run {run_id} cell paths sum to "
                         f"{sum(c['paths'] for c in cells)}, not {run['paths']}")
    exact = load_exact_overlay()
    date = date or run["date"]
    scope = {"t_min": ts[0], "t_max": ts[-1], "l_min": ls[0], "l_max": ls[-1]}
    meta = {
        "id": sample_id(date, label), "date": date, "label": slugify(label),
        "timestamp": date, "git_sha": None, "enum_q_version": None,
        "settings": {}, "paths_per_slice": run["paths_per_slice"],
        "paths": run["paths"],
        "seed": {"scheme": "1000+e1 (sounding_job default; not recorded "
                           "in sampler_runs.json)", "base": 1000},
        "scope": scope, "shadow": [], "where": run["where"],
        "wall_sec": run.get("wall_sec"), "cpu_sec": None,
        "migrated_from": f"docs/sampler_runs.json run {run_id}",
        "exact_overlay": exact_overlay_note(exact, scope),
        "notes": ["per-cell quadrants, width and shadow were not kept in "
                  "sampler_runs.json; cells carry log10/rel_se/paths only",
                  "env settings, git_sha, ENUM_Q_VERSION and cpu_sec were "
                  "not recorded for this run; settings {} is unknown, not "
                  "a measured capture of defaults",
                  "row totals derived from the rounded per-cell log10/"
                  "rel_se in sampler_runs.json"],
    }
    out_cells = [{"t": c["t"], "L": c["L"], "log10": c["log10"],
                  "rel_se": c["rel_se"], "quadrants": {},
                  "width_log10": [], "paths": c["paths"],
                  **exact_cell_fields(exact, c["t"], c["L"])}
                 for c in cells]
    row_totals = []
    for t in ts:
        row = [c for c in cells if c["t"] == t]
        mean = sum(10 ** c["log10"] for c in row)
        se = math.sqrt(sum((c["rel_se"] * 10 ** c["log10"]) ** 2
                           for c in row))
        row_totals.append({"t": t, "log10": round(math.log10(mean), 2),
                           "rel_se": round(se / mean, 3),
                           "paths": sum(c["paths"] for c in row),
                           **exact_row_fields(exact, t)})
    return {"id": meta["id"], "metadata": meta, "cells": out_cells,
            "row_totals": row_totals,
            "shadow": _shadow_block([], [])}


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


def merge(data, sampled, shadow, meta, exact=None):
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
    if exact:
        # Exact beside sampled, and on closed-row cells not sampled this
        # run too, so the board never shows one without the other where
        # both exist. Sampled fields are never overwritten by exact ones.
        for (t, L), cell in by_key.items():
            cell.update(exact_cell_fields(exact, t, L))
        data["exact_overlay"] = {
            "source": exact["source"],
            "comparability": exact["comparability"],
            "certified_rows": exact["certified_rows"],
            "rows": exact["rows"]}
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
        "exact_* on t=8-13 is ledger nodes visited by the proof runs, "
        "not the sampled quantity (see exact_overlay.comparability). "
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


def sample_unit(enum_q, t, L, paths, shadow, workers=4, on_begin=None, on_done=None,
                arm="prod", seed_base=1000):
    """Sample one (t, L) cell: the four cases, plus the B1 shadow run at L=4-7.

    Returns (sampled, shadow_row). sampled is the dict merge() takes; shadow_row
    is None when no shadow run applies. on_begin(case, delta) and
    on_done(case, delta, seconds) say which quadrant is being sampled, so a
    caller can show it (analysis/sampler_feed.py); B1 is done after its shadow run.
    arm and seed_base pick the tree and seeds (sounding_run.ARMS); the shadow run is prod only.
    """
    shadowed = bool(shadow) and 4 <= L <= 7 and arm == "prod"
    quads, mean, var, total, width = {}, 0.0, 0.0, 0, [0.0] * t
    quad_se = {}
    for case, delta in CASES:
        began = time.time()
        if on_begin:
            on_begin(case, delta)
        r = sounding_run.cell(enum_q, case, delta, t, L, paths, workers=workers,
                              arm=arm, seed_base=seed_base)
        quads[f"{case}{delta}"] = r["mean"]
        quad_se[f"{case}{delta}"] = r["se"]
        mean += r["mean"]; var += r["se"] ** 2; total += r["paths"]
        width += [0.0] * (len(r["width"]) - len(width))
        width = [a + b for a, b in zip(width, r["width"] + [0.0] * (len(width) - len(r["width"])))]
        if on_done and not (shadowed and (case, delta) == CASES[-1]):
            on_done(case, delta, time.time() - began)
    sampled = {"mean": mean, "se": math.sqrt(var), "paths": total,
               "width": width, "quadrants": quads}
    if arm != "prod" or seed_base != 1000:
        sampled.update(arm=arm, seed_base=seed_base, quadrant_se=quad_se)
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
    if args.write_exact_overlay:
        overlay = scan_ledger_exact()
        if args.dry_run:
            print(f"dry-run: would write {args.exact} "
                  f"({len(overlay['cells'])} cells), nothing written")
            return 0
        with open(args.exact, "w") as f:
            json.dump(overlay, f, indent=1)
            f.write("\n")
        print("wrote", args.exact)
        return 0
    if args.migrate_run:
        if not args.label:
            print("--migrate-run needs --label", file=sys.stderr)
            return 2
        with open(args.runs) as f:
            sample = sample_from_sampler_runs(json.load(f), args.migrate_run,
                                              args.label, args.date)
        check_sample_free(args.samples_dir, sample["id"])
        if args.dry_run:
            print(f"dry-run: would write sample {sample['id']}, "
                  "nothing written")
            return 0
        print("wrote", write_sample(args.samples_dir, sample,
                                    args.pin_baseline))
        return 0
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
            args.samples_dir, build_sample(meta, sampled, shadow, load_exact_overlay()),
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
    merge(data, sampled, shadow, meta, load_exact_overlay())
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
    ap.add_argument("--t-min", type=int, default=8,
                    help="first row sampled (default 8: closed rows too)")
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
    ap.add_argument("--migrate-run", default=None, metavar="RUN_ID",
                    help="write a docs/sampler_runs.json run as a library "
                         "entry; samples nothing")
    ap.add_argument("--runs", default=DEFAULT_RUNS)
    ap.add_argument("--write-exact-overlay", action="store_true",
                    help="rebuild docs/certified_exact.json from the ledger")
    ap.add_argument("--exact", default=DEFAULT_EXACT)
    ap.add_argument("--dry-run", action="store_true")
    try:
        return run(ap.parse_args(argv))
    except (FileExistsError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
