#!/usr/bin/env python3
"""The Sounding (tree sampler) as one program job (docs/JOBS.md, "Program jobs").

  python3 sounding_job.py OUT [--workers N] [--paths-per-slice P] [--t-min 8 --t-max 17]
                          [--l-min 2 --l-max 8] [--shadow cube-pair,endpoint-dual]
                          [--limit-min 60] [--enum-q BIN] [--where fleet] [--dry-run]
                          [--arm prod|raw|companion] [--seed-base 1000]

Builds enum_q from this checkout (unless --enum-q names a binary), then samples one (t, L)
cell at a time with analysis/sounding_refresh.sample_unit, `--workers` slices at once.
Sampling measures tree size only, never whether a cut is safe, and nothing here counts toward
the proof (docs/SAMPLER.md, "What it cannot show").

Output, all under OUT, every file written whole (temporary name, then renamed) so a stop loses
no finished cell:
  cells/tTT_LL.json   one finished cell: sampled estimate, B1 shadow row at L=4-7
  sampler_data.json   at the end: docs/sampler_data.json of this commit with the cells merged in
  summary.json        at the end: verdict, counts, commit, enum_q sha256, wall time

Dashboard: inside a program job (the runner leaves program.json in the folder above OUT, or give --feed DIR)
it writes the cell files the dashboard reads, with `sampled: true`: each quadrant (case, t, delta, L) is
active while it is sampled and done when it ends, drawn as dots, never as a searched cell
(analysis/sampler_feed.py). A failure to write them never fails the run.

--arm picks the tree (analysis/sounding_run.py, ARMS; looking-glass phase 0, PR 865): prod is the
production tree and the default; raw and companion are comparison trees. A raw or companion run
writes its cells and summary.json but never sampler_data.json, so it cannot be merged as if it
were the production sample. --seed-base moves every slice's seed (seed = base + E1), for the
second seed half of an A/B comparison.

Merging into the repository's docs/sampler_data.json is a separate step, by hand, after the
numbers are read: this program never edits the checkout.

Restart: a cell with a file under cells/ is skipped, so PISOT_RESUME=1 needs no special case.
Abandon rule: past --limit-min minutes no new cell is started; the run ends INCOMPLETE and
merges nothing, so a part-run never looks like a whole one.

Exit status, read by the job loop: 0 every cell done and merged, 4 INCOMPLETE (limit reached),
75 stopped on request (SIGTERM; started again it skips the finished cells), 1 enum_q could not
be built, 2 bad arguments.
"""
import argparse
import datetime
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

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import sounding_refresh as sr  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'cluster'))
import enum_q_flags  # noqa: E402
from sampler_feed import SamplerFeed  # noqa: E402

REPO = os.path.dirname(HERE)
ENUM_Q_C = os.path.join(REPO, "muse-resume", "pipeline", "enum_q.c")
BUILD = ["gcc", "-O3", "-fno-math-errno", "-march=native"]  # as cluster/node/test_code.sh
EXIT_STOPPED = 75
EXIT_INCOMPLETE = 4

stop_requested = False


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=1)
        f.write("\n")
    os.replace(tmp, path)


def build_enum_q(dest_dir):
    exe = os.path.join(dest_dir, "enum_q")
    # A test build (Sounding jobs measure, they prove nothing), compiled like the others with
    # only enum_q_flags.ENV_KEPT (no CPATH, LPATH, ...).
    proc = subprocess.run(BUILD + ["-o", exe, ENUM_Q_C, "-lm"],
                          capture_output=True, text=True, env=enum_q_flags.compiler_env())
    if proc.returncode:
        log("enum_q build failed:", proc.stderr[-500:])
        return None
    return exe


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def git_commit():
    try:
        return subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def cell_path(out, t, L):
    return os.path.join(out, "cells", f"t{t:02d}_L{L:02d}.json")


def load_done(out, units):
    done = {}
    for t, L in units:
        try:
            with open(cell_path(out, t, L)) as f:
                done[(t, L)] = json.load(f)
        except (OSError, ValueError):
            pass
    return done


def finish(out, args, done, wall, commit, exe_sha):
    """Merge the finished cells into a copy of docs/sampler_data.json under OUT (prod arm only)."""
    if args.arm != "prod":
        write_json(os.path.join(out, "summary.json"), {
            "verdict": "DONE", "arm": args.arm, "seed_base": args.seed_base, "merged": False,
            "cells": len(done), "paths": sum(v["sampled"]["paths"] for v in done.values()),
            "paths_per_slice": args.paths_per_slice, "workers": args.workers,
            "wall_sec": round(wall), "commit": commit, "enum_q_sha256": exe_sha})
        return
    with open(sr.DEFAULT_DATA) as f:
        data = json.load(f)
    sampled = {k: v["sampled"] for k, v in done.items()}
    shadow = [v["shadow"] for v in done.values() if v["shadow"]]
    meta = {"generated": datetime.datetime.now(datetime.timezone.utc)
            .strftime("%Y-%m-%d sounding-job"),
            "label": "sampled-fleet", "where": args.where,
            "paths": sum(c["paths"] for c in sampled.values()),
            "paths_per_slice": args.paths_per_slice, "wall_sec": round(wall),
            "t_min": args.t_min, "t_max": args.t_max,
            "l_min": args.l_min, "l_max": args.l_max}
    sr.merge(data, sampled, shadow, meta, sr.load_exact_overlay())
    write_json(os.path.join(out, "sampler_data.json"), data)
    write_json(os.path.join(out, "summary.json"), {
        "verdict": "DONE", "cells": len(done), "paths": meta["paths"],
        "paths_per_slice": args.paths_per_slice, "workers": args.workers,
        "wall_sec": meta["wall_sec"], "commit": commit, "enum_q_sha256": exe_sha,
        "shadow": args.shadow, "arm": args.arm, "seed_base": args.seed_base})


def main(argv=None):
    global stop_requested
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", help="output folder ({out} in a program job)")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 4,
                    help="slices sampled at once ({workers} in a program job)")
    ap.add_argument("--paths-per-slice", type=int, default=2000)
    ap.add_argument("--t-min", type=int, default=8,
                    help="first row sampled (default 8: closed rows too)")
    ap.add_argument("--t-max", type=int, default=17)
    ap.add_argument("--l-min", type=int, default=2)
    ap.add_argument("--l-max", type=int, default=8)
    ap.add_argument("--shadow", default="cube-pair,endpoint-dual",
                    help="comma list, empty disables")
    ap.add_argument("--limit-min", type=float, default=60.0,
                    help="start no new cell after this many minutes (abandon rule)")
    ap.add_argument("--enum-q", help="a built enum_q; default: build it from this checkout")
    ap.add_argument("--where", default="fleet")
    ap.add_argument("--feed", help="the run folder for the dashboard's cell files (default: the folder "
                    "above OUT, when the program runner left program.json there)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan, run nothing")
    ap.add_argument("--arm", choices=sr.sounding_run.ARMS, default="prod",
                    help="which tree to sample (default prod); raw and companion runs merge nothing")
    ap.add_argument("--seed-base", type=int, default=1000, help="seed of a slice = this + E1")
    try:
        args = ap.parse_args(argv)
    except SystemExit:
        return 2
    if args.workers < 1 or args.t_min > args.t_max or args.l_min > args.l_max:
        print("bad arguments: need workers >= 1 and min <= max", file=sys.stderr)
        return 2

    p = sr.plan(args.t_min, args.t_max, args.l_min, args.l_max,
                args.paths_per_slice, args.shadow)
    log("plan", json.dumps(p), "arm", args.arm, "seed_base", args.seed_base)
    if args.dry_run:
        log("dry-run: nothing built, nothing sampled, nothing written")
        return 0

    def on_term(signum, frame):
        global stop_requested
        stop_requested = True
        log("stop requested: finishing the cell in hand, then exit", EXIT_STOPPED)
    signal.signal(signal.SIGTERM, on_term)

    out = args.out
    os.makedirs(os.path.join(out, "cells"), exist_ok=True)
    units = [(t, L) for t in range(args.t_min, args.t_max + 1)
             for L in range(args.l_min, args.l_max + 1)]
    # The dashboard's cell files (AGENTS.md, CELL-VISIBLE), as rust/certsearch/suite.py writes them.
    folder = os.path.abspath(args.feed) if args.feed else os.path.dirname(os.path.abspath(out))
    feed = None
    if args.feed or os.path.exists(os.path.join(folder, "program.json")):
        feed = SamplerFeed(folder, units)
        feed.start("building")
        feed.heartbeat()
    scratch = tempfile.mkdtemp(prefix="sounding-")
    try:
        exe = args.enum_q or build_enum_q(scratch)
        if not exe:
            if feed:
                feed.finish("FAILED")
            return 1
        exe_sha = sha256(exe)
        commit = git_commit()
        log("enum_q", exe_sha[:12], "commit", commit[:12], "workers", args.workers)

        done = load_done(out, units)
        if done:
            log(f"resume: {len(done)} of {len(units)} cells already finished")
            if feed:
                for t, L in done:
                    feed.restore(t, L)
        start = time.time()
        fresh = 0
        for t, L in units:
            if (t, L) in done:
                continue
            if stop_requested:
                if feed:
                    feed.finish("stopped")
                return EXIT_STOPPED
            if (time.time() - start) / 60 >= args.limit_min:
                log(f"limit {args.limit_min:g} min reached with {len(units) - len(done)} "
                    "cells left: INCOMPLETE, nothing merged")
                write_json(os.path.join(out, "summary.json"), {
                    "verdict": "INCOMPLETE", "cells": len(done), "of": len(units),
                    "limit_min": args.limit_min, "commit": commit})
                if feed:
                    feed.finish("INCOMPLETE")
                return EXIT_INCOMPLETE
            began = time.time()
            hooks = {}
            if feed:
                hooks = {"on_begin": lambda c, d, t=t, L=L: feed.begin(t, L, c, d),
                         "on_done": lambda c, d, sec, t=t, L=L: feed.done(t, L, c, d, sec)}
            sampled, row = sr.sample_unit(exe, t, L, args.paths_per_slice,
                                          args.shadow, args.workers, **hooks,
                                          arm=args.arm, seed_base=args.seed_base)
            done[(t, L)] = {"t": t, "L": L, "sampled": sampled, "shadow": row,
                            "sec": time.time() - began}
            write_json(cell_path(out, t, L), done[(t, L)])
            if feed:
                feed.unit_done(t, L, done[(t, L)]["sec"])
            fresh += 1
            left = len(units) - len(done)
            eta = (time.time() - start) / fresh * left
            log(f"cell {len(done)}/{len(units)} t={t} L={L} "
                f"10^{math.log10(sampled['mean']):.2f} "
                f"+-{sampled['se'] / sampled['mean']:.1%} "
                f"{done[(t, L)]['sec']:.0f}s, about {eta / 60:.1f} min left")
        finish(out, args, done, time.time() - start, commit, exe_sha)
        log("DONE:", len(done), "cells", "merged into " + os.path.join(out, "sampler_data.json")
            if args.arm == "prod" else f"of arm {args.arm}, not merged")
        if feed:
            feed.finish("passed")
        return 0
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
