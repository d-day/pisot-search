#!/usr/bin/env python3
"""Cloud PGO=1 benchmark & parity check for ENUM_Q_TP_FAST=1 and ENUM_Q_CUBE_PAIR=2
on top of merged main (e63716bb = #582 + #586 + #621).

Usage: run_phase2_bench.py {out} {workers} {code}
"""
import json
import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time


def run(cmd, env=None, timeout=120):
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout)
        return p, time.perf_counter() - t0
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timeout {timeout}s"), time.perf_counter() - t0


def parse_counter(stderr, name):
    m = re.search(rf"\b{name}=(\d+)", stderr)
    return int(m.group(1)) if m else 0


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def main():
    out_dir, _workers, code_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    src = os.path.join(code_dir, "muse-resume", "pipeline", "enum_q.c")
    pipe_dir = os.path.join(code_dir, "muse-resume", "pipeline")
    sys.path.insert(0, pipe_dir)
    import q_search  # noqa: E402

    work = tempfile.mkdtemp(prefix="eqp2_")
    report = {
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cpu": "",
        "machine": platform.machine(),
        "build": {},
        "tp_only_rows": [],
        "b1_t13_rows": [],
        "failures": [],
    }

    def fail(msg):
        print(f"FAIL: {msg}", flush=True)
        report["failures"].append(msg)

    def flush():
        save_json(os.path.join(out_dir, "results.json"), report)

    try:
        pl, _ = run(["lscpu"], timeout=30)
        for ln in pl.stdout.splitlines():
            if "Model name" in ln:
                report["cpu"] = ln.split(":", 1)[1].strip()
                break
        print(f"cpu={report['cpu']} arch={platform.machine()}", flush=True)

        # Build single PGO=1 binary matching cluster/build_linux.sh
        pgo_dir = os.path.join(work, "pgo")
        os.makedirs(pgo_dir, exist_ok=True)
        exe = os.path.join(work, "enum_q")
        p1, d1 = run(["gcc", "-O3", "-fno-math-errno", "-march=native",
                      f"-fprofile-generate={pgo_dir}", "-o", exe, src, "-lm"], timeout=180)
        if p1.returncode != 0:
            fail(f"pgo gen: {p1.stderr[:300]}")
            flush()
            return 3
        for m, args in (("B1", ["9", "4", "15", "1"]), ("A1B0", ["8", "3", "25", "2"])):
            run([exe] + args, env=dict(os.environ, ENUM_Q_MODE=m, ENUM_Q_TRACE="2"), timeout=180)
        p2, d2 = run(["gcc", "-O3", "-fno-math-errno", "-march=native",
                      f"-fprofile-use={pgo_dir}", "-fprofile-correction", "-o", exe, src, "-lm"], timeout=180)
        if p2.returncode != 0:
            fail(f"pgo use: {p2.stderr[:300]}")
            flush()
            return 3
        report["build"] = {"ok": True, "sec": round(d1 + d2, 2)}
        print(f"build PGO OK ({d1 + d2:.1f}s)", flush=True)
        flush()

        def bench_configs(lbl, mode, args, configs, repeats=3, timeout=120):
            # Probe base first so huge slices skip cleanly
            base_ev = dict(os.environ, ENUM_Q_MODE=mode, ENUM_Q_TRACE="2")
            pb0, db0 = run([exe] + args, env=base_ev, timeout=timeout)
            if pb0.returncode != 0:
                print(f"SKIP {lbl}: base rc={pb0.returncode} ({db0:.1f}s) {pb0.stderr.strip()[:120]}", flush=True)
                return None
            ref_out = pb0.stdout
            times = {cname: [] for cname, _ in configs}
            meta = {}
            for r_i in range(repeats):
                order = configs if r_i % 2 == 0 else list(reversed(configs))
                for cname, extra in order:
                    ev = dict(base_ev)
                    ev.update(extra)
                    p, dt = run([exe] + args, env=ev, timeout=timeout)
                    if p.returncode != 0:
                        print(f"  WARN {lbl} {cname}: rc={p.returncode} ({dt:.1f}s)", flush=True)
                        return None
                    if p.stdout != ref_out:
                        fail(f"stdout mismatch {lbl} {cname}")
                    times[cname].append(round(dt, 4))
                    if cname not in meta:
                        meta[cname] = {
                            "nodes": parse_counter(p.stderr, "nodes_total"),
                            "cp_cuts": parse_counter(p.stderr, "cube_pair_cuts"),
                            "ep_acc": parse_counter(p.stderr, "ep_fast_accept"),
                            "ep_fb": parse_counter(p.stderr, "ep_fast_fallback"),
                            "sol": parse_counter(p.stderr, "solutions"),
                        }
            row = {"cell": lbl, "mode": mode, "args": args, "configs": {}}
            bmed = statistics.median(times["base"])
            for cname, _ in configs:
                med = statistics.median(times[cname])
                row["configs"][cname] = {
                    "times_s": times[cname],
                    "med_s": round(med, 4),
                    "speedup": round(bmed / med, 4) if med > 0 else 0.0,
                    "pct": round(100.0 * (med - bmed) / bmed, 2) if bmed > 0 else 0.0,
                    **meta[cname],
                }
            parts = [f"{c}={row['configs'][c]['med_s']:.3f}s({row['configs'][c]['pct']:+.1f}%)" for c, _ in configs]
            print(f"{lbl}: " + " | ".join(parts) + f" | ep={meta['base']['ep_acc']}/{meta['base']['ep_fb']} sol={meta['base']['sol']}", flush=True)
            return row

        # 1. All-mode TP_FAST A/B (5 repeats)
        tp_cfgs = [("base", {}), ("tpfast", {"ENUM_Q_TP_FAST": "1"})]
        for lbl, mode, args in (
            ("A1B0_9_4", "A1B0", ["9", "4", "14", "1"]),
            ("A1B0_10_4_e55", "A1B0", ["10", "4", "16", "1", "55", "55", "1", "0", "1", "0"]),
            ("B0_10_4_e55", "B0", ["10", "4", "16", "1", "55", "55", "1", "0", "1", "0"]),
            ("A1B0_9_7", "A1B0", ["9", "7", "25", "2"]),
            ("B1_10_4", "B1", ["10", "4", "17", "1"]),
        ):
            r = bench_configs(lbl, mode, args, tp_cfgs, repeats=5, timeout=120)
            if r:
                report["tp_only_rows"].append(r)
            flush()

        # 2. B1 t=13 L=4..7 CUBE_PAIR=2 + TP_FAST=1 + BOTH (3 repeats)
        b1_cfgs = [
            ("base", {}),
            ("tpfast", {"ENUM_Q_TP_FAST": "1"}),
            ("cubepair", {"ENUM_Q_CUBE_PAIR": "2"}),
            ("both", {"ENUM_Q_TP_FAST": "1", "ENUM_Q_CUBE_PAIR": "2"}),
        ]
        t13_slices = []
        for LL, e1_list in ((4, (86, 90, 94)), (5, (98, 102, 106)), (6, (104, 108, 112)), (7, (108, 112))):
            c = q_search.ceiling("B", 13, 1, LL, trace_k=2)
            for e1 in e1_list:
                t13_slices.append((f"B1_13_{LL}_e{e1}", "B1",
                                   ["13", str(LL), str(c.numerator), str(c.denominator), str(e1), str(e1), "1", "0", "1", "0"]))
        for lbl, mode, args in t13_slices:
            r = bench_configs(lbl, mode, args, b1_cfgs, repeats=3, timeout=90)
            if r:
                report["b1_t13_rows"].append(r)
            flush()

        # Summary markdown
        md = [
            f"# Phase 2 cloud PGO=1 benchmark (`TP_FAST=1` + `CUBE_PAIR=2`)",
            f"",
            f"- CPU: `{report['cpu']}` (`{platform.machine()}`)",
            f"- Failures: **{len(report['failures'])}**",
            f"",
            f"## All-mode `ENUM_Q_TP_FAST=1` (5 pairs)",
            f"",
            f"| Cell | base -> tpfast | Speedup |",
            f"|---|---|---|",
        ]
        for r in report["tp_only_rows"]:
            b, t = r["configs"]["base"], r["configs"]["tpfast"]
            md.append(f"| `{r['cell']}` | `{b['med_s']:.3f}s -> {t['med_s']:.3f}s` | `{t['speedup']:.3f}x` (`{t['pct']:+.1f}%`) |")
        md += [
            f"",
            f"## `B1 t=13` `TP_FAST` + `CUBE_PAIR` (3 rounds)",
            f"",
            f"| Slice | `base -> both` | `nodes` cut |",
            f"|---|---|---|",
        ]
        for r in report["b1_t13_rows"]:
            b, tp, cp, bo = r["configs"]["base"], r["configs"]["tpfast"], r["configs"]["cubepair"], r["configs"]["both"]
            ncut = 100.0 * (bo["nodes"] - b["nodes"]) / b["nodes"] if b["nodes"] else 0.0
            md.append(f"| `{r['cell']}` | `{b['med_s']:.3f}s -> {bo['med_s']:.3f}s` (`{bo['pct']:+.1f}%`, `{bo['speedup']:.2f}x`) | `{ncut:+.1f}%` (tp `{tp['pct']:+.1f}%`, cp `{cp['pct']:+.1f}%`) |")
        with open(os.path.join(out_dir, "summary.md"), "w") as f:
            f.write("\n".join(md) + "\n")
        flush()
        return 3 if report["failures"] else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
