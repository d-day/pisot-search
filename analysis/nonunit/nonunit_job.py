#!/usr/bin/env python3
"""Rough size of the trace -2 non-unit search, as one program job (analysis/nonunit/README.md).

  python3 nonunit_job.py OUT [--workers N] [--paths 1000000] [--m-min 7 --m-max 18]
                         [--k-min 1 --k-max 10] [--ymin -22] [--seed-base 1000] [--limit-min 30]
                         [--nu BIN] [--dry-run]
                         [--method knuth|is] [--particles 20000 --reps 8 --chunks 4]
                         [--table-samples 4000 --table-seed 1]

Builds nu_sample.c from this checkout (unless --nu names a binary), then samples one (m, k) cell at a
time: m is the half-degree of D = P* - sign(c0) P, k = |c0| - 1 its leading coefficient. Each cell's
paths are split over --workers processes with different seeds; the spread between them is the
convergence check. Measurement only: nothing here counts toward the proof.

--method is uses the weighted sampler nu_is.c instead (README, "Weighted sampler"). It first builds one
slice table per depth J with nu_table.py (fixed seed, saved under OUT/tables/ with its sha256), then for
each cell runs every depth J = 1..m as --chunks processes of --reps populations of --particles each. Per
depth it pools the replicates (mean, SE, top_share) and, if mpmath is installed, compares with the
continuous volume V_J (nu_volume.py). nodes = sum over J, leaves = depth m.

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
SRC_IS = os.path.join(HERE, "nu_is.c")
TABLE = os.path.join(HERE, "nu_table.py")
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


def run_is(job):
    exe, m, k, ymin, n, reps, seed, J, table = job
    p = subprocess.run([exe, str(m), str(k), repr(ymin), str(n), str(reps), str(seed), str(J), table],
                       capture_output=True, text=True, timeout=6 * 3600)
    if p.returncode:
        raise RuntimeError(p.stderr[-300:])
    return json.loads(p.stdout)


def volume(m, k, ymin):
    """V_J for J = 1..m from nu_volume.py, or None when mpmath is missing."""
    try:
        sys.path.insert(0, HERE)
        import nu_volume
    except ImportError:
        return None
    return [float(nu_volume.V(m, k, ymin, j)[0]) for j in range(1, m + 1)]


def build_tables(out, ymin, depths, samples, seed, workers):
    """One table per depth J >= 2 (depth 1 has a single interval: no table needed). Returns {J: (path, sha)}."""
    tdir = os.path.join(out, "tables")
    os.makedirs(tdir, exist_ok=True)

    def one(J):
        path = os.path.join(tdir, f"Y{ymin:g}_J{J:02d}_s{samples}_seed{seed}.txt")
        if not os.path.exists(path):
            tmp = path + ".tmp"
            p = subprocess.run([sys.executable, TABLE, repr(ymin), str(J), str(samples), str(seed), tmp],
                               capture_output=True, text=True)
            if p.returncode:
                raise RuntimeError(p.stderr[-300:])
            os.replace(tmp, path)
        with open(path, "rb") as f:
            return J, (path, hashlib.sha256(f.read()).hexdigest())
    with ThreadPoolExecutor(max(1, workers)) as pool:
        return dict(pool.map(one, [J for J in depths if J >= 2]))


def sample_cell_is(exe, m, k, ymin, a, tables):
    jobs = []
    for J in range(1, m + 1):
        table = tables[J][0] if J in tables else "-"
        for i in range(a.chunks):
            jobs.append((exe, m, k, ymin, a.particles, a.reps,
                         a.seed_base + 100000 * m + 1000 * k + 50 * J + i, J, table))
    with ThreadPoolExecutor(a.workers) as pool:
        res = list(pool.map(run_is, jobs))
    vol = volume(m, k, ymin)
    out = {"m": m, "k": k, "c0_d": degrees(m, k), "ymin": ymin, "method": "is",
           "particles": a.particles, "reps": a.reps, "chunks": a.chunks,
           "core_sec": round(sum(r["sec"] for r in res), 3), "depths": []}
    nodes, var = 0.0, 0.0
    for J in range(1, m + 1):
        rs = [r for r in res if r["J"] == J]
        ws = [w for r in rs for w in r["reps_W"]]
        n = len(ws)
        mean = sum(ws) / n
        sd2 = sum((w - mean) ** 2 for w in ws) / (n - 1) if n > 1 else 0.0
        se = math.sqrt(sd2 / n)
        top = max(ws) / sum(ws) if sum(ws) > 0 else 0.0
        d = {"J": J, "mean": mean, "se": se, "rse": round(se / mean, 4) if mean > 0 else None,
             "top_share": round(top, 4), "converged": top <= 0.5 and mean > 0,
             "chunk_log10": [round(math.log10(r["mean"]), 2) if r["mean"] > 0 else None for r in rs],
             "table_sha256": tables[J][1] if J in tables else None}
        if vol:
            d["V"] = vol[J - 1]
            d["ratio_to_V"] = round(mean / vol[J - 1], 4)
        out["depths"].append(d)
        nodes += mean
        var += sd2 / n
    out["nodes"] = nodes
    out["nodes_se"] = math.sqrt(var)
    out["nodes_log10"] = round(math.log10(nodes), 3) if nodes > 0 else None
    out["leaves"] = out["depths"][-1]["mean"]
    out["leaves_se"] = out["depths"][-1]["se"]
    out["leaves_log10"] = round(math.log10(out["leaves"]), 3) if out["leaves"] > 0 else None
    out["all_converged"] = all(d["converged"] for d in out["depths"])
    if vol:
        out["V_nodes_log10"] = round(math.log10(sum(vol)), 3)
        out["V_leaves_log10"] = round(math.log10(vol[-1]), 3)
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
    ap.add_argument("--method", choices=("knuth", "is"), default="knuth")
    ap.add_argument("--particles", type=int, default=20000, help="is: particles per population")
    ap.add_argument("--reps", type=int, default=8, help="is: populations per process")
    ap.add_argument("--chunks", type=int, default=4, help="is: processes per depth")
    ap.add_argument("--table-samples", type=int, default=4000)
    ap.add_argument("--table-seed", type=int, default=1)
    try:
        a = ap.parse_args(argv)
    except SystemExit:
        return 2
    if a.workers < 1 or a.paths < 1 or a.m_min > a.m_max or a.k_min > a.k_max or a.m_min < 1 \
            or a.k_min < 1 or a.ymin > 0 or a.particles < 1 or a.reps < 2 or a.chunks < 1 \
            or a.table_samples < 1 or (a.method == "is" and a.ymin == 0):
        print("bad arguments", file=sys.stderr)
        return 2
    cells = [(m, k) for m in range(a.m_min, a.m_max + 1) for k in range(a.k_min, a.k_max + 1)]
    if a.method == "is":
        log(f"plan: {len(cells)} cells, weighted sampler, every depth: {a.chunks} x {a.reps} x "
            f"{a.particles:,} particles, tables of {a.table_samples} samples, ymin {a.ymin}, workers {a.workers}")
    else:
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
            exe = os.path.join(scratch, "nu_" + a.method)
            p = subprocess.run(BUILD + ["-o", exe, SRC_IS if a.method == "is" else SRC, "-lm"],
                               capture_output=True, text=True)
            if p.returncode:
                log("build failed:", p.stderr[-500:])
                feed.update(result="FAILED")
                return 1
        with open(exe, "rb") as f:
            exe_sha = hashlib.sha256(f.read()).hexdigest()
        commit = subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                                capture_output=True, text=True).stdout.strip()
        log(os.path.basename(exe), exe_sha[:12], "commit", commit[:12])
        tables = {}
        if a.method == "is":
            feed.update(now="tables")
            tables = build_tables(a.out, a.ymin, range(2, a.m_max + 1), a.table_samples, a.table_seed,
                                  a.workers)
            log("tables", {J: v[1][:12] for J, v in sorted(tables.items())})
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
            if a.method == "is":
                c = sample_cell_is(exe, m, k, a.ymin, a, tables)
            else:
                c = sample_cell(exe, m, k, a.ymin, a.paths, a.workers, a.seed_base)
            c["sec"] = round(time.time() - began, 2)
            write_json(path, c)
            done[(m, k)] = c
            feed.record_step(c["sec"])
            feed.update(now="")
            if a.method == "is":
                log(f"cell {len(done)}/{len(cells)} m={m} k={k} nodes 10^{c['nodes_log10']} "
                    f"+-{c['nodes_se'] / c['nodes']:.0%} leaves 10^{c['leaves_log10']} "
                    f"(V 10^{c.get('V_nodes_log10')} / 10^{c.get('V_leaves_log10')}) "
                    f"converged {c['all_converged']} {c['sec']:.0f}s")
            else:
                log(f"cell {len(done)}/{len(cells)} m={m} k={k} nodes 10^{c['nodes_log10']} "
                    f"+-{c['nodes_se'] / c['nodes']:.0%} leaves "
                    f"{'10^%s' % c['leaves_log10'] if c['leaves_log10'] is not None else 'none seen'} "
                    f"({c['reached_leaf']} paths reached a leaf) {c['sec']:.0f}s")
        tot = sum(c["nodes"] for c in done.values())
        write_json(os.path.join(a.out, "summary.json"), {
            "verdict": "DONE", "cells": len(done), "method": a.method, "ymin": a.ymin,
            "paths_per_cell": a.paths if a.method == "knuth" else None,
            "particles": a.particles if a.method == "is" else None,
            "tables": {str(J): v[1] for J, v in sorted(tables.items())},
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
