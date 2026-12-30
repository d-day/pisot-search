#!/usr/bin/env python3
"""Rough size of the trace -2 non-unit search, as one program job (analysis/nonunit/README.md).

  python3 nonunit_job.py OUT [--workers N] [--paths 1000000] [--m-min 7 --m-max 18]
                         [--k-min 1 --k-max 10] [--ymin -22] [--seed-base 1000] [--limit-min 30]
                         [--nu BIN] [--dry-run]

Builds nu_sample.c from this checkout (unless --nu names a binary), then samples one (m, k) cell at a
time: m is the half-degree of D = P* - sign(c0) P, k = |c0| - 1 its leading coefficient. Each cell's
paths are split over --workers processes with different seeds; the spread between them is the
convergence check. Measurement only: nothing here counts toward the proof.

Output under OUT, each file written whole (temporary name, then renamed):
  cells/mMM_kKK.json  one finished cell
  summary.json        at the end: verdict, totals, commit, binary sha256, wall time

Dashboard: inside a program job it writes stages.json (cells done of all, the cell now, ETA), sampled.
Non-unit cells have no square on the unit grid, so none is drawn (README, "Dashboard").

Restart: a cell with a file under cells/ is skipped. Abandon rule: past --limit-min minutes no new cell
starts and the run ends INCOMPLETE. Exits: 0 done, 4 INCOMPLETE, 75 stopped (SIGTERM), 1 build failed,
2 bad arguments.
"""
import argparse
import hashlib
import json
import math
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "cluster"))
from job_helpers import DashboardFeed  # noqa: E402

SRC = os.path.join(HERE, "nu_sample.c")
BUILD = ["gcc", "-O3", "-fno-math-errno", "-march=native"]
EXIT_STOPPED, EXIT_INCOMPLETE = 75, 4
TARGET_RSE = 0.10
stop_requested = False


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def degrees(m, k):
    """The (c0, d) pairs, 16 <= d <= 37, whose half-form lands in cell (m, k) (README, "Cells")."""
    out = []
    for c0 in (k + 1, -(k + 1)):
        for d in range(16, 38):
            if c0 > 0:   # D anti-reciprocal: (z - 1), and (z + 1) too when d is even
                mm = (d - 1) // 2 if d % 2 else (d - 2) // 2
            else:        # D reciprocal: (z + 1) when d is odd
                mm = (d - 1) // 2 if d % 2 else d // 2
            if mm == m:
                out.append([c0, d])
    return out


def run_chunk(job):
    exe, m, k, ymin, paths, seed = job
    p = subprocess.run([exe, str(m), str(k), repr(ymin), str(paths), str(seed)],
                       capture_output=True, text=True, timeout=3600)
    if p.returncode:
        raise RuntimeError(p.stderr[-300:])
    return json.loads(p.stdout)


def rse_need(mean, se, paths):
    """Paths needed for TARGET_RSE, if the spread stays as measured; None when nothing was seen."""
    if mean <= 0:
        return None
    return math.ceil(paths * (se / mean / TARGET_RSE) ** 2)


def sample_cell(exe, m, k, ymin, paths, workers, seed_base):
    chunks = max(1, min(workers, paths))
    per = paths // chunks
    jobs = [(exe, m, k, ymin, per, seed_base + 1000 * m + 37 * k + i) for i in range(chunks)]
    with ThreadPoolExecutor(chunks) as pool:
        res = list(pool.map(run_chunk, jobs))
    n = len(res)
    out = {"m": m, "k": k, "c0_d": degrees(m, k), "ymin": ymin, "paths": per * n, "chunks": n,
           "core_sec": round(sum(r["sec"] for r in res), 3)}
    for key in ("nodes", "leaves"):
        mean = sum(r[key] for r in res) / n
        se = math.sqrt(sum(r[key + "_se"] ** 2 for r in res)) / n
        out[key] = mean
        out[key + "_se"] = se
        out[key + "_log10"] = round(math.log10(mean), 3) if mean > 0 else None
        out[key + "_chunk_log10"] = [round(math.log10(r[key]), 2) if r[key] > 0 else None for r in res]
        out[key + "_paths_for_10pct"] = rse_need(mean, se, per * n)
    out["reached_leaf"] = sum(r["reached_leaf"] for r in res)
    out["width"] = [sum(r["width"][j] for r in res) / n for j in range(m)]
    return out


def main(argv=None):
    global stop_requested
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--paths", type=int, default=1_000_000, help="paths per cell")
    ap.add_argument("--m-min", type=int, default=7)
    ap.add_argument("--m-max", type=int, default=18)
    ap.add_argument("--k-min", type=int, default=1)
    ap.add_argument("--k-max", type=int, default=10)
    ap.add_argument("--ymin", type=float, default=-22.0, help="lowest allowed root (x = -24 gives -22.04)")
    ap.add_argument("--seed-base", type=int, default=1000)
    ap.add_argument("--limit-min", type=float, default=30.0)
    ap.add_argument("--nu", help="a built nu_sample; default: build it from this checkout")
    ap.add_argument("--dry-run", action="store_true")
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.workers < 1 or a.paths < 1 or a.m_min > a.m_max or a.k_min > a.k_max or a.m_min < 1 \
            or a.k_min < 1 or a.ymin > 0:
        print("bad arguments", file=sys.stderr)
        return 2
    cells = [(m, k) for m in range(a.m_min, a.m_max + 1) for k in range(a.k_min, a.k_max + 1)]
    log(f"plan: {len(cells)} cells, {a.paths:,} paths each, ymin {a.ymin}, workers {a.workers}")
    if a.dry_run:
        return 0

    def on_term(signum, frame):
        global stop_requested
        stop_requested = True
        log("stop requested: finishing the cell in hand")
    signal.signal(signal.SIGTERM, on_term)

    os.makedirs(os.path.join(a.out, "cells"), exist_ok=True)
    feed = DashboardFeed(out_dir=a.out, cells=(), total_steps=len(cells), sampled=True)
    feed.update(now="building")
    scratch = tempfile.mkdtemp(prefix="nonunit-")
    try:
        exe = a.nu
        if not exe:
            exe = os.path.join(scratch, "nu_sample")
            p = subprocess.run(BUILD + ["-o", exe, SRC, "-lm"], capture_output=True, text=True)
            if p.returncode:
                log("build failed:", p.stderr[-500:])
                feed.update(result="FAILED")
                return 1
        with open(exe, "rb") as f:
            exe_sha = hashlib.sha256(f.read()).hexdigest()
        commit = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                                capture_output=True, text=True).stdout.strip()
        log("nu_sample", exe_sha[:12], "commit", commit[:12])
        start, done = time.time(), {}
        for m, k in cells:
            path = os.path.join(a.out, "cells", f"m{m:02d}_k{k:02d}.json")
            if os.path.exists(path):
                with open(path) as f:
                    done[(m, k)] = json.load(f)
                feed.record_step(0)
                continue
            if stop_requested:
                feed.update(result="stopped")
                return EXIT_STOPPED
            if (time.time() - start) / 60 >= a.limit_min:
                write_json(os.path.join(a.out, "summary.json"),
                           {"verdict": "INCOMPLETE", "cells": len(done), "of": len(cells), "commit": commit})
                feed.update(result="INCOMPLETE")
                return EXIT_INCOMPLETE
            feed.update(now=f"m{m}-k{k}")
            began = time.time()
            c = sample_cell(exe, m, k, a.ymin, a.paths, a.workers, a.seed_base)
            c["sec"] = round(time.time() - began, 2)
            write_json(path, c)
            done[(m, k)] = c
            feed.record_step(c["sec"])
            feed.update(now="")
            log(f"cell {len(done)}/{len(cells)} m={m} k={k} nodes 10^{c['nodes_log10']} "
                f"+-{c['nodes_se'] / c['nodes']:.0%} leaves "
                f"{'10^%s' % c['leaves_log10'] if c['leaves_log10'] is not None else 'none seen'} "
                f"({c['reached_leaf']} paths reached a leaf) {c['sec']:.0f}s")
        tot = sum(c["nodes"] for c in done.values())
        write_json(os.path.join(a.out, "summary.json"), {
            "verdict": "DONE", "cells": len(done), "paths_per_cell": a.paths, "ymin": a.ymin,
            "nodes_total": tot, "nodes_total_log10": round(math.log10(tot), 3) if tot > 0 else None,
            "leaves_total": sum(c["leaves"] for c in done.values()),
            "wall_sec": round(time.time() - start), "commit": commit, "nu_sha256": exe_sha})
        feed.update(result="passed")
        log("DONE", len(done), "cells, total nodes", f"{tot:.3e}")
        return 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
