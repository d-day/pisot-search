#!/usr/bin/env python3
"""Cloud parity + PGO A/B gate for enum_q PR #582 (4fef311) + PR #586 (2591226) vs main (482c2bc).

Usage: run_gate.py {out} {workers} {code}
Writes env.txt, summary.md, and results.json under {out}.
Exits 0 if every parity check passes, 3 if any check fails.
"""
import hashlib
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


def run(cmd, env=None, cwd=None, input_text=None, timeout=600):
    t0 = time.perf_counter()
    try:
        p = subprocess.run(
            cmd,
            env=env,
            cwd=cwd,
            input=input_text,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        dt = time.perf_counter() - t0
        return p, dt
    except subprocess.TimeoutExpired:
        dt = time.perf_counter() - t0
        return subprocess.CompletedProcess(cmd, 124, "", f"timeout after {timeout}s"), dt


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
        print("usage: run_gate.py <out> <workers> <code>", file=sys.stderr)
        return 2
    out_dir, _workers, code_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    gate_dir = os.path.join(code_dir, "analysis", "enumq_gate")
    base_src = os.path.join(gate_dir, "enum_q_base.c")
    new_src = os.path.join(gate_dir, "enum_q_new.c")
    pipe_dir = os.path.join(code_dir, "muse-resume", "pipeline")
    sys.path.insert(0, pipe_dir)
    import q_search  # noqa: E402

    work = tempfile.mkdtemp(prefix="eqg_")
    report = {
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "machine": platform.machine(),
        "builds": {},
        "parity": [],
        "smode": [],
        "tp_fast": [],
        "cube_pair_deep": [],
        "resume": {},
        "trace1_d15": {},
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
        # 1. Environment snapshot
        env_lines = []
        for label, cmd in (
            ("uname", ["uname", "-a"]),
            ("lscpu", ["lscpu"]),
            ("gcc", ["gcc", "--version"]),
            ("python", [sys.executable, "--version"]),
        ):
            try:
                p, _ = run(cmd, timeout=30)
                env_lines.append(f"=== {label} ===\n{p.stdout}{p.stderr}")
            except Exception as e:
                env_lines.append(f"=== {label} === ERROR: {e}")
        clang = shutil.which("clang")
        if clang:
            p, _ = run([clang, "--version"], timeout=30)
            env_lines.append(f"=== clang ===\n{p.stdout}")
        with open(os.path.join(out_dir, "env.txt"), "w") as f:
            f.write("\n".join(env_lines))
        print(f"env captured (clang={bool(clang)}, arch={platform.machine()})", flush=True)

        # 2. Builds
        is_x86 = platform.machine() in ("x86_64", "AMD64")
        bins = {}

        def compile_bin(name, src, flags):
            dst = os.path.join(work, name)
            cmd = ["gcc"] + flags + ["-o", dst, src, "-lm"]
            p, dt = run(cmd, timeout=180)
            ok = p.returncode == 0
            report["builds"][name] = {
                "ok": ok,
                "sec": round(dt, 2),
                "flags": " ".join(flags),
                "stderr": p.stderr.strip()[:1000],
            }
            print(f"build {name}: {'OK' if ok else 'FAIL'} ({dt:.1f}s) {p.stderr.strip()[:120]}", flush=True)
            if ok:
                bins[name] = dst
            else:
                fail(f"build failed: {name}")

        def compile_pgo(name, src):
            pgo_dir = os.path.join(work, f"pgo_{name}")
            os.makedirs(pgo_dir, exist_ok=True)
            dst = os.path.join(work, name)
            gen_flags = ["-O3", "-fno-math-errno", "-march=native", "-fprofile-generate=" + pgo_dir]
            use_flags = ["-O3", "-fno-math-errno", "-march=native", "-fprofile-use=" + pgo_dir, "-fprofile-correction"]
            p1, dt1 = run(["gcc"] + gen_flags + ["-o", dst, src, "-lm"], timeout=180)
            if p1.returncode != 0:
                report["builds"][name] = {"ok": False, "stage": "gen", "stderr": p1.stderr.strip()[:1000]}
                fail(f"pgo gen failed: {name}")
                return
            for mode, args in (("B1", ["9", "4", "15", "1"]), ("A1B0", ["8", "3", "25", "2"])):
                ev = dict(os.environ, ENUM_Q_MODE=mode, ENUM_Q_TRACE="2")
                run([dst] + args, env=ev, timeout=180)
            p2, dt2 = run(["gcc"] + use_flags + ["-o", dst, src, "-lm"], timeout=180)
            ok = p2.returncode == 0
            report["builds"][name] = {
                "ok": ok,
                "sec": round(dt1 + dt2, 2),
                "flags": " ".join(use_flags),
                "stderr": p2.stderr.strip()[:1000],
            }
            print(f"build {name} (PGO): {'OK' if ok else 'FAIL'} ({dt1 + dt2:.1f}s) {p2.stderr.strip()[:120]}", flush=True)
            if ok:
                bins[name] = dst
            else:
                fail(f"pgo use failed: {name}")

        compile_bin("base_native", base_src, ["-O3", "-fno-math-errno", "-march=native"])
        compile_bin("new_native", new_src, ["-O3", "-fno-math-errno", "-march=native", "-Wall", "-Wextra"])
        if is_x86:
            compile_bin("new_v3", new_src, ["-O3", "-fno-math-errno", "-march=x86-64-v3", "-Wall", "-Wextra"])
            compile_bin("new_x86", new_src, ["-O3", "-fno-math-errno", "-march=x86-64", "-Wall", "-Wextra"])
            compile_bin("new_nofma", new_src, ["-O3", "-fno-math-errno", "-march=x86-64-v3", "-mno-fma"])
        compile_pgo("base_pgo", base_src)
        compile_pgo("new_pgo", new_src)
        compile_bin("new_selftest", new_src, ["-O3", "-fno-math-errno", "-march=native", "-DLEAF_DISC_SELFTEST"])
        if clang:
            dst = os.path.join(work, "new_clang")
            p, dt = run([clang, "-O3", "-fno-math-errno", "-march=native", "-o", dst, new_src, "-lm"], timeout=180)
            report["builds"]["new_clang"] = {"ok": p.returncode == 0, "sec": round(dt, 2), "stderr": p.stderr.strip()[:1000]}
            print(f"build new_clang: {'OK' if p.returncode == 0 else 'FAIL'} ({dt:.1f}s)", flush=True)
            if p.returncode != 0:
                fail("clang build failed")
            else:
                bins["new_clang"] = dst
        flush()

        cmp_targets = [k for k in ("new_native", "new_v3", "new_x86", "new_nofma", "new_pgo", "new_clang") if k in bins]

        def check_case(bucket, label, mode, args, extra_env=None, require_substr=None, targets=None, base_name="base_native"):
            ev = dict(os.environ, ENUM_Q_MODE=mode, ENUM_Q_TRACE="2")
            if extra_env:
                ev.update(extra_env)
            pb, _ = run([bins[base_name]] + args, env=ev, timeout=300)
            if pb.returncode != 0:
                fail(f"{label} base exited {pb.returncode}: {pb.stderr[-200:]}")
                return None
            b_sha = hashlib.sha256(pb.stdout.encode()).hexdigest()[:16]
            b_err = norm_stderr(pb.stderr)
            rec = {"label": label, "mode": mode, "args": args, "base_sha": b_sha, "checks": {}, "ok": True}
            if require_substr and require_substr not in pb.stderr:
                rec["note"] = f"base missing {require_substr}"
            for tname in (targets if targets is not None else cmp_targets):
                pn, _ = run([bins[tname]] + args, env=ev, timeout=300)
                n_sha = hashlib.sha256(pn.stdout.encode()).hexdigest()[:16]
                n_err = norm_stderr(pn.stderr)
                ok = pn.returncode == 0 and n_sha == b_sha and n_err == b_err
                rec["checks"][tname] = {"ok": ok, "sha": n_sha}
                if not ok:
                    rec["ok"] = False
                    fail(f"parity {label} {tname}: rc={pn.returncode} sha={n_sha}!={b_sha}")
            m_ep = re.search(r"ep_fast_accept=(\d+) ep_fast_fallback=(\d+)", pb.stderr + " ")
            if tname := ("new_pgo" if "new_pgo" in bins else "new_native"):
                pn2, _ = run([bins[tname]] + args, env=ev, timeout=300)
                m_ep = re.search(r"ep_fast_accept=(\d+) ep_fast_fallback=(\d+)", pn2.stderr)
                if m_ep:
                    rec["ep_fast"] = f"{m_ep.group(1)}/{m_ep.group(2)}"
                m_cp = re.search(r"cube_pair_cuts=(\d+)", pn2.stderr)
                if m_cp:
                    rec["cube_pair_cuts"] = int(m_cp.group(1))
                rec["stderr_sample"] = pn2.stderr.strip()[:400]
            bucket.append(rec)
            print(f"parity {label}: {'OK' if rec['ok'] else 'FAIL'} sha={b_sha}", flush=True)
            return rec

        # 3. Core trace -2 matrix
        core_cells = [
            ("B1_9_4", "B1", ["9", "4", "15", "1"]),
            ("B1_10_3", "B1", ["10", "3", "35", "2"]),
            ("B1_10_4", "B1", ["10", "4", "17", "1"]),
            ("A1B0_9_4", "A1B0", ["9", "4", "14", "1"]),
            ("A1B0_10_4_e50", "A1B0", ["10", "4", "16", "1", "50", "50", "1", "0", "1", "0"]),
            ("B0_10_4_e55", "B0", ["10", "4", "16", "1", "55", "55", "1", "0", "1", "0"]),
            ("A0_10_4_e55", "A0", ["10", "4", "15", "1", "55", "55", "1", "0", "1", "0"]),
            ("B1_9_7", "B1", ["9", "7", "27", "2"]),
            ("B1_10_7_e100", "B1", ["10", "7", "31", "2", "100", "100", "1", "0", "1", "0"]),
        ]
        for lbl, m, args in core_cells:
            check_case(report["parity"], lbl, m, args)
        flush()

        # 4. smode (ENUM_Q_F / ENUM_Q_S)
        for m, dl, tt, LL in (("B1", 1, 7, 2), ("B0", 0, 7, 2), ("A1", 1, 7, 2), ("A0", 0, 7, 2),
                              ("B1", 1, 8, 3), ("A1", 1, 8, 3), ("B0", 0, 8, 3), ("A0", 0, 8, 3)):
            case = m[0]
            c = q_search.ceiling(case, tt, dl, LL, trace_k=2)
            for ss in ("3", ""):
                lbl = f"smode_{m}_t{tt}L{LL}_S{ss or 'empty'}"
                check_case(
                    report["smode"],
                    lbl,
                    m,
                    [str(tt), str(LL), str(c.numerator), str(c.denominator)],
                    extra_env={"ENUM_Q_F": "3,4,5", "ENUM_Q_S": ss},
                    targets=[k for k in ("new_native", "new_pgo") if k in bins],
                )
        flush()

        # 5. ENUM_Q_TP_FAST=1 parity
        for lbl, m, args in (
            ("tpfast_B1_9_4", "B1", ["9", "4", "15", "1"]),
            ("tpfast_B1_10_3", "B1", ["10", "3", "35", "2"]),
            ("tpfast_A1B0_9_4", "A1B0", ["9", "4", "14", "1"]),
            ("tpfast_A1B0_9_7", "A1B0", ["9", "7", "25", "2"]),
        ):
            check_case(
                report["tp_fast"],
                lbl,
                m,
                args,
                extra_env={"ENUM_Q_TP_FAST": "1"},
                targets=[k for k in ("new_native", "new_pgo") if k in bins],
            )
        flush()

        # 6. Deep ENUM_Q_CUBE_PAIR=2 past level 1 (use fast B1 t=13 L=4 slices)
        deep_hits = 0
        c13_4 = q_search.ceiling("B", 13, 1, 4, trace_k=2)
        for e1 in (70, 74, 78, 82, 86, 90, 94):
            rec = check_case(
                report["cube_pair_deep"],
                f"cp_B1_13_4_e{e1}",
                "B1",
                ["13", "4", str(c13_4.numerator), str(c13_4.denominator), str(e1), str(e1), "1", "0", "1", "0"],
                extra_env={"ENUM_Q_CUBE_PAIR": "2"},
                targets=[k for k in ("new_native", "new_pgo") if k in bins],
            )
            if rec and any(f"cube_pair_{d}=" in rec.get("stderr_sample", "") for d in range(2, 13)):
                deep_hits += 1
        print(f"cube_pair deep-level slices hit: {deep_hits}/7", flush=True)
        flush()

        # 7. Resume / ENUM_Q_MAX_SEC test
        ref_p, _ = run([bins["new_pgo"], "10", "3", "35", "2"], env=dict(os.environ, ENUM_Q_MODE="B1", ENUM_Q_TRACE="2"))
        ref_lines = sorted(ln for ln in ref_p.stdout.splitlines() if ln.strip())
        ceil = q_search.ceiling("B", 10, 1, 3, trace_k=2)
        queue = [[[1, None], [1, None], [1, None]]]
        collected = []
        resumes = 0
        steps = 0
        while queue and steps < 200:
            steps += 1
            spec = queue.pop(0)
            ranges = q_search._spec_ranges(spec)
            cur_in = q_search._spec_resume(spec)
            args = ["10", "3", str(ceil.numerator), str(ceil.denominator)]
            for lo, hi in ranges:
                args += [str(lo), str(hi or 0)]
            ev = dict(os.environ, ENUM_Q_MODE="B1", ENUM_Q_TRACE="2", ENUM_Q_MAX_SEC="1")
            if cur_in:
                ev["ENUM_Q_RESUME"] = ",".join(str(x) for x in cur_in)
            p, _ = run([bins["new_pgo"]] + args, env=ev, timeout=60)
            if p.returncode != 0:
                fail(f"resume step {steps} exited {p.returncode}")
                break
            collected.extend(ln for ln in p.stdout.splitlines() if ln.strip())
            m = re.search(r"RESUME_CURSOR((?:\s+-?\d+)+)", p.stderr)
            if m:
                resumes += 1
                rc = [int(x) for x in m.group(1).split()]
                queue[0:0] = q_search._continue_specs(spec, rc, 10, 3, ceil)
        res_ok = (not queue) and (sorted(collected) == ref_lines)
        report["resume"] = {
            "ok": res_ok,
            "steps": steps,
            "resumes": resumes,
            "lines_ref": len(ref_lines),
            "lines_got": len(collected),
        }
        print(f"resume test: {'OK' if res_ok else 'FAIL'} steps={steps} resumes={resumes} lines={len(collected)}/{len(ref_lines)}", flush=True)
        if not res_ok:
            fail("resume test mismatch")
        flush()

        # 8. bench_trace1.py (d<=15) using new_pgo inside temp copy
        bt_dir = os.path.join(work, "pipe_copy")
        shutil.copytree(pipe_dir, bt_dir, ignore=shutil.ignore_patterns("q_search_results.jsonl", "ledger", "q_search_checkpoint", "__pycache__"))
        shutil.copy2(bins["new_pgo"], os.path.join(bt_dir, "enum_q"))
        os.chmod(os.path.join(bt_dir, "enum_q"), 0o755)
        p_bt, dt_bt = run([sys.executable, "bench_trace1.py"], cwd=bt_dir, timeout=600)
        bt_ok = p_bt.returncode == 0
        report["trace1_d15"] = {"ok": bt_ok, "sec": round(dt_bt, 1), "tail": p_bt.stdout[-600:] + p_bt.stderr[-400:]}
        print(f"bench_trace1.py: {'OK' if bt_ok else 'FAIL'} ({dt_bt:.1f}s)", flush=True)
        if not bt_ok:
            fail("bench_trace1.py failed")
        flush()

        # 9. Trace -1 d<=16 C-level (266 tasks) base_pgo vs new_pgo
        sys.path.insert(0, bt_dir)
        import bench_trace1  # noqa: E402
        tasks16 = bench_trace1.build_task_list(16)
        diffs16 = 0
        for case, t, dl, L in tasks16:
            c = q_search.ceiling(case, t, dl, L, trace_k=1)
            mode = q_search._enum_q_mode(case, dl)
            ev = dict(os.environ, ENUM_Q_MODE=mode, ENUM_Q_TRACE="1")
            args = [str(t), str(L), str(c.numerator), str(c.denominator)]
            pb, _ = run([bins["base_pgo"]] + args, env=ev, timeout=120)
            pn, _ = run([bins["new_pgo"]] + args, env=ev, timeout=120)
            if pb.returncode != 0 or pn.returncode != 0 or pb.stdout != pn.stdout or norm_stderr(pb.stderr) != norm_stderr(pn.stderr):
                diffs16 += 1
        report["trace1_d16"] = {"ok": diffs16 == 0, "tasks": len(tasks16), "diffs": diffs16}
        print(f"trace1 d<=16 C-level: {len(tasks16) - diffs16}/{len(tasks16)} OK (diffs={diffs16})", flush=True)
        if diffs16:
            fail(f"trace1 d<=16 diffs={diffs16}")
        flush()

        # 10. LEAF_DISC_SELFTEST smoke
        sample_q = "3 -43 253 -792 1432 -1523 934 -313 51 -3\n2 -33 228 -860 1937 -2679 2258 -1119 306 -41 2\n"
        ps, _ = run([bins["new_selftest"]], input_text=sample_q, timeout=30)
        lines_s = [ln.strip() for ln in ps.stdout.splitlines() if ln.strip()]
        st_ok = ps.returncode == 0 and len(lines_s) == 2 and all(x not in ("ERROR", "NONE") for x in lines_s)
        report["selftest"] = {"ok": st_ok, "output": lines_s}
        print(f"LEAF_DISC_SELFTEST: {'OK' if st_ok else 'FAIL'} {lines_s}", flush=True)
        if not st_ok:
            fail("LEAF_DISC_SELFTEST failed")
        flush()

        # 11. Quiet single-core alternating A/B benchmarks (PGO vs PGO, and no-PGO vs no-PGO)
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
                for _ in range(3):
                    pb, db = run([bins[bname]] + args, env=ev, timeout=300)
                    pn, dn = run([bins[nname]] + args, env=ev, timeout=300)
                    bt.append(round(db, 4))
                    nt.append(round(dn, 4))
                    if not nodes:
                        mm = re.search(r"nodes_total=(\d+)", pn.stderr)
                        if mm:
                            nodes = int(mm.group(1))
                    if pb.stdout != pn.stdout:
                        fail(f"bench parity {lbl} {bname} vs {nname}")
                bmed = statistics.median(bt)
                nmed = statistics.median(nt)
                spd = bmed / nmed if nmed > 0 else 0
                row = {
                    "cell": lbl,
                    "nodes": nodes,
                    "base_s": bt,
                    "new_s": nt,
                    "base_med_s": round(bmed, 4),
                    "new_med_s": round(nmed, 4),
                    "speedup": round(spd, 4),
                    "pct": round(100.0 * (nmed - bmed) / bmed, 2) if bmed > 0 else 0.0,
                }
                bucket.append(row)
                print(f"bench {bname} vs {nname} {lbl}: {bmed:.3f}s -> {nmed:.3f}s ({spd:.3f}x, {row['pct']:+.1f}%)", flush=True)
            flush()

        run_ab(report["bench_pgo"], "base_pgo", "new_pgo")
        run_ab(report["bench_nopgo"], "base_native", "new_native")

        # 12. Write summary.md
        md = [
            f"# enum_q gate: main (482c2bc) vs PR #582+#586 (2591226)",
            f"",
            f"- Arch: `{platform.machine()}`",
            f"- Failures: **{len(report['failures'])}**",
            f"- Builds OK: {sum(1 for v in report['builds'].values() if v['ok'])}/{len(report['builds'])}",
            f"- Core parity: {sum(1 for r in report['parity'] if r['ok'])}/{len(report['parity'])}",
            f"- `smode`: {sum(1 for r in report['smode'] if r['ok'])}/{len(report['smode'])}",
            f"- `ENUM_Q_TP_FAST=1`: {sum(1 for r in report['tp_fast'] if r['ok'])}/{len(report['tp_fast'])}",
            f"- Deep `CUBE_PAIR=2`: {sum(1 for r in report['cube_pair_deep'] if r['ok'])}/{len(report['cube_pair_deep'])} ({deep_hits} slices hit depth >= 2)",
            f"- Resume (`ENUM_Q_MAX_SEC=1`): `{'OK' if report['resume']['ok'] else 'FAIL'}` ({report['resume']['resumes']} resumes)",
            f"- `bench_trace1.py` (`d<=15`): `{'OK' if report['trace1_d15']['ok'] else 'FAIL'}`",
            f"- Trace `-1` `d<=16`: {report['trace1_d16']['tasks'] - report['trace1_d16']['diffs']}/{report['trace1_d16']['tasks']}",
            f"- `LEAF_DISC_SELFTEST`: `{'OK' if report['selftest']['ok'] else 'FAIL'}`",
            f"",
            f"## PGO A/B (3 alternating pairs, single core)",
            f"",
            f"| Cell | base -> new | Speedup |",
            f"|---|---|---|",
        ]
        for r in report["bench_pgo"]:
            md.append(f"| `{r['cell']}` | `{r['base_med_s']:.3f}s -> {r['new_med_s']:.3f}s` | `{r['speedup']:.3f}x` (`{r['pct']:+.1f}%`) |")
        md += [
            f"",
            f"## no-PGO A/B (3 alternating pairs, single core)",
            f"",
            f"| Cell | base -> new | Speedup |",
            f"|---|---|---|",
        ]
        for r in report["bench_nopgo"]:
            md.append(f"| `{r['cell']}` | `{r['base_med_s']:.3f}s -> {r['new_med_s']:.3f}s` | `{r['speedup']:.3f}x` (`{r['pct']:+.1f}%`) |")
        if report["failures"]:
            md += ["", "## Failures", ""] + [f"- {x}" for x in report["failures"]]
        with open(os.path.join(out_dir, "summary.md"), "w") as f:
            f.write("\n".join(md) + "\n")
        flush()
        return 3 if report["failures"] else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
