#!/usr/bin/env python3
"""Cloud exact replay of enum_q's ENUM_Q_CUBE_PAIR=2 decisions at t=14 (L=4..7).

Usage: run_t14_cp_replay.py {out} {workers} {code}
"""
import concurrent.futures
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time


def run(cmd, env=None, timeout=180):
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
    out_dir, workers_s, code_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    workers = max(1, min(int(workers_s or "4"), 12))
    os.makedirs(out_dir, exist_ok=True)

    pipe_dir = os.path.join(code_dir, "muse-resume", "pipeline")
    src = os.path.join(pipe_dir, "enum_q.c")
    replay_py = os.path.join(code_dir, "analysis", "cube-pair", "replay_c.py")
    sys.path.insert(0, pipe_dir)
    import q_search  # noqa: E402

    work = tempfile.mkdtemp(prefix="t14cp_")
    report = {
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "cpu": "",
        "machine": platform.machine(),
        "slices": [],
        "control": None,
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
        print(f"cpu={report['cpu']} arch={platform.machine()} workers={workers}", flush=True)

        # Build enum_q (exact production flags, -O3 -fno-math-errno -march=native)
        exe = os.path.join(work, "enum_q")
        p_b, d_b = run(["gcc", "-O3", "-fno-math-errno", "-march=native", "-o", exe, src, "-lm"], timeout=180)
        if p_b.returncode != 0:
            fail(f"build enum_q: {p_b.stderr[:300]}")
            flush()
            return 3
        print(f"build enum_q OK ({d_b:.1f}s)", flush=True)

        # Build broken control (value < -1e-5 -> value < 5.0 inside cp_cut)
        with open(src) as f:
            src_txt = f.read()
        needle = "if(isfinite(value) && value < -1e-5){mask&=~(1<<f); break;}"
        if src_txt.count(needle) != 1:
            fail(f"control needle count={src_txt.count(needle)}")
            flush()
            return 3
        ctrl_src = os.path.join(work, "enum_q_ctrl.c")
        with open(ctrl_src, "w") as f:
            f.write(src_txt.replace(needle, "if(isfinite(value) && value < 5.0){mask&=~(1<<f); break;}"))
        exe_ctrl = os.path.join(work, "enum_q_ctrl")
        p_c, d_c = run(["gcc", "-O3", "-fno-math-errno", "-march=native", "-o", exe_ctrl, ctrl_src, "-lm"], timeout=180)
        if p_c.returncode != 0:
            fail(f"build control: {p_c.stderr[:300]}")
            flush()
            return 3
        print(f"build control OK ({d_c:.1f}s)", flush=True)

        # Pick 3 active slices per L in 4..7 at t=14:
        #   - 1 start window using max_nodes=25000
        #   - 2 deeper e1 windows found by probing e1 ranges where cube_pair_cuts > 0
        tasks = []
        ceilings = {}
        for L in (4, 5, 6, 7):
            c = q_search.ceiling("B", 14, 1, L, trace_k=2)
            ceilings[L] = (str(c.numerator), str(c.denominator))
            tasks.append((f"B14.1.{L}_head", exe, L, [str(25000)], False))
            # Scan candidate e1 values using a quick 2-second probe (no trace file)
            cands = []
            # In enum_q for B1 t=14: E1 = L * e1; typical active e1 sits near [L*15 .. L*25]
            lo_e = max(1, int(L * 14))
            hi_e = int(L * 26)
            step = max(1, (hi_e - lo_e) // 16)
            probe_vals = list(range(lo_e, hi_e + 1, step))
            for e1 in probe_vals:
                ev = dict(os.environ, ENUM_Q_MODE="B1", ENUM_Q_TRACE="2",
                          ENUM_Q_CUBE_PAIR="2", ENUM_Q_MAX_SEC="1")
                pp, _ = run([exe, "14", str(L), ceilings[L][0], ceilings[L][1],
                             str(e1), str(e1), "1", "0", "1", "0"], env=ev, timeout=10)
                cuts = parse_counter(pp.stderr, "cube_pair_cuts")
                nt = parse_counter(pp.stderr, "nodes_total")
                if cuts > 0 and nt > 0:
                    cands.append((cuts, nt, e1))
            cands.sort(reverse=True)
            picked = []
            for cuts, nt, e1 in cands:
                if len(picked) >= 2:
                    break
                if all(abs(e1 - pe) >= max(2, step) for pe in picked):
                    picked.append(e1)
            print(f"L={L} ceiling={c.numerator}/{c.denominator} probed={len(probe_vals)} active={len(cands)} picked_e1={picked}", flush=True)
            for idx, e1 in enumerate(picked):
                # Use max_sec=1 or narrow e1..e1 with cap by running python Popen?
                # Better: let enum_q run e1..e1 with ENUM_Q_MAX_SEC=1? No, check complete lines only!
                tasks.append((f"B14.1.{L}_e{e1}", exe, L,
                              [str(e1), str(e1), "1", "0", "1", "0"], False))

        # Add one broken control on B14.1.6_head (max_nodes=10000)
        tasks.append(("CONTROL_B14.1.6_broken", exe_ctrl, 6, ["10000"], True))
        flush()

        def run_one(item):
            lbl, bin_path, L, extra_args, is_ctrl = item
            trace_path = os.path.join(work, f"{lbl}.trace")
            cnum, cden = ceilings[L]
            ev = dict(os.environ, ENUM_Q_MODE="B1", ENUM_Q_TRACE="2",
                      ENUM_Q_CUBE_PAIR="2", ENUM_Q_CUBE_PAIR_TRACE=trace_path)
            if len(extra_args) > 1:
                ev["ENUM_Q_MAX_SEC"] = "1"
            p_eq, d_eq = run([bin_path, "14", str(L), cnum, cden] + extra_args, env=ev, timeout=60)
            cp_cuts = parse_counter(p_eq.stderr, "cube_pair_cuts")
            nt = parse_counter(p_eq.stderr, "nodes_total")
            ep_acc = parse_counter(p_eq.stderr, "ep_fast_accept")
            ep_fb = parse_counter(p_eq.stderr, "ep_fast_fallback")

            # If trace is huge, trim cleanly at a newline after 120,000 CP lines so replay finishes fast
            max_lines = 120000
            kept = 0
            trimmed_path = trace_path + ".trim"
            if os.path.exists(trace_path):
                with open(trace_path, "r", errors="replace") as fin, open(trimmed_path, "w") as fout:
                    for ln in fin:
                        if not ln.endswith("\n"):
                            break
                        if ln.startswith("CP "):
                            fout.write(ln)
                            kept += 1
                            if kept >= max_lines:
                                break
                os.remove(trace_path)
            if kept == 0:
                if os.path.exists(trimmed_path):
                    os.remove(trimmed_path)
                return {
                    "label": lbl, "L": L, "is_ctrl": is_ctrl, "eq_rc": p_eq.returncode,
                    "eq_s": round(d_eq, 2), "nodes": nt, "cp_cuts": cp_cuts,
                    "ep_acc": ep_acc, "ep_fb": ep_fb, "trace_lines": 0, "replay": None,
                }

            p_rp, d_rp = run([sys.executable, replay_py, trimmed_path], timeout=300)
            os.remove(trimmed_path)
            summary = None
            for ln in reversed(p_rp.stdout.splitlines()):
                if ln.startswith("{"):
                    try:
                        summary = json.loads(ln)
                        break
                    except Exception:
                        pass
            return {
                "label": lbl, "L": L, "is_ctrl": is_ctrl,
                "eq_rc": p_eq.returncode, "eq_s": round(d_eq, 2),
                "rp_rc": p_rp.returncode, "rp_s": round(d_rp, 2),
                "nodes": nt, "cp_cuts": cp_cuts, "ep_acc": ep_acc, "ep_fb": ep_fb,
                "trace_lines": kept, "replay": summary,
                "rp_err": (p_rp.stderr[:250] if p_rp.returncode != 0 and not is_ctrl else ""),
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            for res in ex.map(run_one, tasks):
                lbl = res["label"]
                rp = res.get("replay") or {}
                if res["is_ctrl"]:
                    report["control"] = res
                    wp = rp.get("wrong_prunes", 0)
                    wl = rp.get("wrong_local", 0)
                    ok_ctrl = res.get("rp_rc") == 1 and (wp > 0 or wl > 0)
                    print(f"CTRL {lbl}: lines={res['trace_lines']} rp_rc={res.get('rp_rc')} wrong_prunes={wp} wrong_local={wl} ({res.get('rp_s')}s)", flush=True)
                    if not ok_ctrl:
                        fail(f"broken control did not trigger wrong_prunes: {res}")
                else:
                    report["slices"].append(res)
                    print(
                        f"{lbl}: lines={res['trace_lines']} prunes={rp.get('prunes',0)} "
                        f"wrong={rp.get('wrong_prunes',0)}/{rp.get('wrong_local',0)} "
                        f"tightest={rp.get('tightest_kill')} gap={rp.get('max_value_gap_padded')} "
                        f"ep={res['ep_acc']}/{res['ep_fb']} rp_rc={res.get('rp_rc')} ({res.get('rp_s')}s)",
                        flush=True,
                    )
                    if res["trace_lines"] > 0:
                        if res.get("rp_rc") != 0 or rp.get("wrong_prunes", 0) or rp.get("wrong_local", 0) or rp.get("a_mismatch", 0) or rp.get("bad", 0):
                            fail(f"replay failed on {lbl}: {rp.get('examples', [])[:2]}")
                flush()

        tot_lines = sum(s["trace_lines"] for s in report["slices"])
        tot_prunes = sum((s.get("replay") or {}).get("prunes", 0) for s in report["slices"])
        tot_wrong = sum((s.get("replay") or {}).get("wrong_prunes", 0) + (s.get("replay") or {}).get("wrong_local", 0) for s in report["slices"])
        if tot_lines == 0:
            fail("zero trace lines replayed")

        # Aggregate tightest kill & max padded gap across all real slices
        tightests = [(s["replay"]["tightest_kill"], s["label"]) for s in report["slices"] if s.get("replay") and s["replay"].get("tightest_kill") is not None]
        worst_tk = max(tightests) if tightests else None
        worst_gap = max((s["replay"]["max_value_gap_padded"] for s in report["slices"] if s.get("replay")), default=0.0)
        tot_ea = sum(s["ep_acc"] for s in report["slices"])
        tot_ef = sum(s["ep_fb"] for s in report["slices"])
        report["totals"] = {
            "lines": tot_lines,
            "prunes": tot_prunes,
            "wrong": tot_wrong,
            "tightest_kill": worst_tk[0] if worst_tk else None,
            "tightest_kill_slice": worst_tk[1] if worst_tk else None,
            "max_value_gap_padded": worst_gap,
            "ep_acc": tot_ea,
            "ep_fb": tot_ef,
        }

        md = [
            f"# `t = 14` `ENUM_Q_CUBE_PAIR=2` exact replay (`gcs-cent1`)",
            f"",
            f"- CPU: `{report['cpu']}` (`{platform.machine()}`)",
            f"- Total `cp_cut` calls replayed: **`{tot_lines:,}`**",
            f"- Total prunes: **`{tot_prunes:,}`**",
            f"- Wrong prunes / wrong local: **`{tot_wrong}`**",
            f"- Tightest kill: **`{worst_tk[0]}`** (`{worst_tk[1]}`)" if worst_tk else "- Tightest kill: `None`",
            f"- Max padded float-vs-exact gap: **`{worst_gap:.3e}`**",
            f"- O3 `ep_fast` (`t=14` slices): **`{tot_ea:,}` accept / `{tot_ef:,}` fallback**",
            f"- Broken control (`value < 5.0`): `wrong_prunes={((report['control'] or {}).get('replay') or {}).get('wrong_prunes', 0)}`",
            f"- Failures: **{len(report['failures'])}**",
            f"",
            f"| Slice | Calls / prunes | Wrong / tightest |",
            f"|---|---|---|",
        ]
        for s in report["slices"]:
            rp = s.get("replay") or {}
            tk = rp.get("tightest_kill")
            tk_s = f"{tk:.3e}" if isinstance(tk, (int, float)) else "-"
            md.append(f"| `{s['label']}` | `{s['trace_lines']:,} / {rp.get('prunes',0):,}` | `{rp.get('wrong_prunes',0)}+{rp.get('wrong_local',0)} / {tk_s}` |")
        with open(os.path.join(out_dir, "summary.md"), "w") as f:
            f.write("\n".join(md) + "\n")
        flush()
        return 3 if report["failures"] else 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
