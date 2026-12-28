#!/usr/bin/env python3
"""Finish the last two enum_q gate items on one quiet cloud node:
  1. Trace -1 d <= 16 C-level parity (266 tasks, base_pgo vs new_pgo) + LEAF_DISC_SELFTEST.
  2. Clean single-core alternating A/B (5 repeats): PGO vs PGO and no-PGO vs no-PGO.

Usage: run_finish.py {out} {workers} {code}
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


def run(cmd, env=None, cwd=None, input_text=None, timeout=300):
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, env=env, cwd=cwd, input=input_text,
                           capture_output=True, text=True, timeout=timeout)
        return p, time.perf_counter() - t0
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", f"timeout after {timeout}s"), time.perf_counter() - t0


def norm_stderr(s):
    s = re.sub(r" elapsed=\d+", "", s.strip())
    s = re.sub(r" ep_fast_accept=\d+ ep_fast_fallback=\d+", "", s)
    return s


def save_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def main():
    if len(sys.argv) < 4:
        print("usage: run_finish.py <out> <workers> <code>", file=sys.stderr)
        return 2
    out_dir, _workers, code_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    gate_dir = os.path.join(code_dir, "analysis", "enumq_gate")
    base_src = os.path.join(gate_dir, "enum_q_base.c")
    new_src = os.path.join(gate_dir, "enum_q_new.c")
    pipe_dir = os.path.join(code_dir, "muse-resume", "pipeline")
    sys.path.insert(0, pipe_dir)
    import bench_trace1  # noqa: E402
    import q_search  # noqa: E402

    work = tempfile.mkdtemp(prefix="eqf_")
    report = {
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "machine": platform.machine(),
        "cpu": "",
        "builds": {},
        "trace1_d16": {},
        "selftest": {},
        "bench_pgo": [],
        "bench_nopgo": [],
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
        pg, _ = run(["gcc", "--version"], timeout=30)
        print(f"cpu={report['cpu']} gcc={pg.stdout.splitlines()[0] if pg.stdout else '?'}", flush=True)

        bins = {}

        def build_plain(name, src, flags):
            dst = os.path.join(work, name)
            p, dt = run(["gcc"] + flags + ["-o", dst, src, "-lm"], timeout=180)
            ok = p.returncode == 0
            report["builds"][name] = {"ok": ok, "sec": round(dt, 2), "stderr": p.stderr.strip()[:500]}
            print(f"build {name}: {'OK' if ok else 'FAIL'} ({dt:.1f}s)", flush=True)
            if ok:
                bins[name] = dst
            else:
                fail(f"build {name}")

        def build_pgo(name, src):
            pgo_dir = os.path.join(work, f"pgo_{name}")
            os.makedirs(pgo_dir, exist_ok=True)
            dst = os.path.join(work, name)
            p1, d1 = run(["gcc", "-O3", "-fno-math-errno", "-march=native",
                          f"-fprofile-generate={pgo_dir}", "-o", dst, src, "-lm"], timeout=180)
            if p1.returncode != 0:
                fail(f"pgo gen {name}: {p1.stderr[:300]}")
                return
            for m, args in (("B1", ["9", "4", "15", "1"]), ("A1B0", ["8", "3", "25", "2"])):
                run([dst] + args, env=dict(os.environ, ENUM_Q_MODE=m, ENUM_Q_TRACE="2"), timeout=180)
            p2, d2 = run(["gcc", "-O3", "-fno-math-errno", "-march=native",
                          f"-fprofile-use={pgo_dir}", "-fprofile-correction", "-o", dst, src, "-lm"], timeout=180)
            ok = p2.returncode == 0
            report["builds"][name] = {"ok": ok, "sec": round(d1 + d2, 2), "stderr": p2.stderr.strip()[:500]}
            print(f"build {name} (PGO): {'OK' if ok else 'FAIL'} ({d1 + d2:.1f}s)", flush=True)
            if ok:
                bins[name] = dst
            else:
                fail(f"pgo use {name}")

        build_plain("base_native", base_src, ["-O3", "-fno-math-errno", "-march=native"])
        build_plain("new_native", new_src, ["-O3", "-fno-math-errno", "-march=native", "-Wall", "-Wextra"])
        build_pgo("base_pgo", base_src)
        build_pgo("new_pgo", new_src)
        build_plain("new_selftest", new_src, ["-O3", "-fno-math-errno", "-march=native", "-DLEAF_DISC_SELFTEST"])
        flush()

        # 1. Trace -1 d <= 16 C-level parity (6-tuple: case, t, delta, L, d, c)
        tasks16 = bench_trace1.build_task_list(16)
        diffs16 = 0
        for case, t, dl, L, _d, c in tasks16:
            mode = q_search._enum_q_mode(case, dl)
            ev = dict(os.environ, ENUM_Q_MODE=mode, ENUM_Q_TRACE="1")
            args = [str(t), str(L), str(c.numerator), str(c.denominator)]
            pb, _ = run([bins["base_pgo"]] + args, env=ev, timeout=120)
            pn, _ = run([bins["new_pgo"]] + args, env=ev, timeout=120)
            if (pb.returncode != 0 or pn.returncode != 0
                    or pb.stdout != pn.stdout
                    or norm_stderr(pb.stderr) != norm_stderr(pn.stderr)):
                diffs16 += 1
                if diffs16 <= 5:
                    print(f"  DIFF {case}{t}.{dl}.{L}: rc={pb.returncode}/{pn.returncode}", flush=True)
        report["trace1_d16"] = {"ok": diffs16 == 0, "tasks": len(tasks16), "diffs": diffs16}
        print(f"trace1 d<=16 C-level: {len(tasks16) - diffs16}/{len(tasks16)} OK (diffs={diffs16})", flush=True)
        if diffs16:
            fail(f"trace1 d<=16 diffs={diffs16}")
        flush()

        # 2. LEAF_DISC_SELFTEST smoke
        sample_q = "3 -43 253 -792 1432 -1523 934 -313 51 -3\n2 -33 228 -860 1937 -2679 2258 -1119 306 -41 2\n"
        ps, _ = run([bins["new_selftest"]], input_text=sample_q, timeout=30)
        lines_s = [ln.strip() for ln in ps.stdout.splitlines() if ln.strip()]
        st_ok = ps.returncode == 0 and len(lines_s) == 2 and all(x not in ("ERROR", "NONE") for x in lines_s)
        report["selftest"] = {"ok": st_ok, "output": lines_s}
        print(f"LEAF_DISC_SELFTEST: {'OK' if st_ok else 'FAIL'} {lines_s}", flush=True)
        if not st_ok:
            fail("LEAF_DISC_SELFTEST failed")
        flush()

        # 3. Clean single-core alternating A/B (5 pairs each, PGO vs PGO and no-PGO vs no-PGO)
        bench_cells = [
            ("B1_10_3", "B1", ["10", "3", "35", "2"]),
            ("B1_10_4", "B1", ["10", "4", "17", "1"]),
            ("A1B0_9_4", "A1B0", ["9", "4", "14", "1"]),
            ("A1B0_10_4_e55", "A1B0", ["10", "4", "16", "1", "55", "55", "1", "0", "1", "0"]),
            ("B0_10_4_e55", "B0", ["10", "4", "16", "1", "55", "55", "1", "0", "1", "0"]),
            ("A1B0_9_7", "A1B0", ["9", "7", "25", "2"]),
        ]

        def run_ab(bucket, bname, nname):
            for lbl, m, args in bench_cells:
                ev = dict(os.environ, ENUM_Q_MODE=m, ENUM_Q_TRACE="2")
                bt, nt = [], []
                nodes = 0
                ep_info = ""
                for r_i in range(5):
                    if r_i % 2 == 0:
                        pb, db = run([bins[bname]] + args, env=ev, timeout=300)
                        pn, dn = run([bins[nname]] + args, env=ev, timeout=300)
                    else:
                        pn, dn = run([bins[nname]] + args, env=ev, timeout=300)
                        pb, db = run([bins[bname]] + args, env=ev, timeout=300)
                    bt.append(round(db, 4))
                    nt.append(round(dn, 4))
                    if not nodes:
                        mm = re.search(r"nodes_total=(\d+)", pn.stderr)
                        if mm:
                            nodes = int(mm.group(1))
                        me = re.search(r"ep_fast_accept=(\d+) ep_fast_fallback=(\d+)", pn.stderr)
                        if me:
                            ep_info = f"{me.group(1)}/{me.group(2)}"
                    if pb.returncode != 0 or pn.returncode != 0 or pb.stdout != pn.stdout or norm_stderr(pb.stderr) != norm_stderr(pn.stderr):
                        fail(f"bench parity {lbl} {bname} vs {nname}")
                bmed = statistics.median(bt)
                nmed = statistics.median(nt)
                spd = bmed / nmed if nmed > 0 else 0
                pct = 100.0 * (nmed - bmed) / bmed if bmed > 0 else 0.0
                row = {
                    "cell": lbl, "nodes": nodes, "ep_fast": ep_info,
                    "base_s": bt, "new_s": nt,
                    "base_med_s": round(bmed, 4), "new_med_s": round(nmed, 4),
                    "speedup": round(spd, 4), "pct": round(pct, 2),
                }
                bucket.append(row)
                print(f"bench {bname} vs {nname} {lbl}: {bmed:.3f}s -> {nmed:.3f}s ({spd:.3f}x, {pct:+.1f}%) ep={ep_info}", flush=True)
            flush()

        run_ab(report["bench_pgo"], "base_pgo", "new_pgo")
        run_ab(report["bench_nopgo"], "base_native", "new_native")

        md = [
            f"# enum_q gate finish: main (482c2bc) vs PR #582+#586 (2591226)",
            f"",
            f"- CPU: `{report['cpu']}` (`{platform.machine()}`)",
            f"- Failures: **{len(report['failures'])}**",
            f"- Trace `-1` `d<=16`: **{report['trace1_d16']['tasks'] - report['trace1_d16']['diffs']}/{report['trace1_d16']['tasks']}**",
            f"- `LEAF_DISC_SELFTEST`: **`{'OK' if report['selftest']['ok'] else 'FAIL'}`**",
            f"",
            f"## PGO vs PGO (5 alternating pairs, single core)",
            f"",
            f"| Cell | base -> new | Speedup |",
            f"|---|---|---|",
        ]
        for r in report["bench_pgo"]:
            md.append(f"| `{r['cell']}` | `{r['base_med_s']:.3f}s -> {r['new_med_s']:.3f}s` | `{r['speedup']:.3f}x` (`{r['pct']:+.1f}%`) |")
        md += [
            f"",
            f"## no-PGO vs no-PGO (5 alternating pairs, single core)",
            f"",
            f"| Cell | base -> new | Speedup |",
            f"|---|---|---|",
        ]
        for r in report["bench_nopgo"]:
            md.append(f"| `{r['cell']}` | `{r['base_med_s']:.3f}s -> {r['new_med_s']:.3f}s` | `{r['speedup']:.3f}x` (`{r['pct']:+.1f}%`) |")
        with open(os.path.join(out_dir, "summary.md"), "w") as f:
            f.write("\n".join(md) + "\n")
        flush()
        return 3 if report["failures"] else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
