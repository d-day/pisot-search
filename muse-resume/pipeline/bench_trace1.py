#!/usr/bin/env python3
"""End-to-end trace -1 (D(1) = 16) correctness & speedup benchmark.

Runs completely isolated from trace -2 ledgers/checkpoints (no writes to
q_search_results.jsonl, q_search_checkpoint/,).

Benchmarks:
  1. Stage-1 / L=1 control: verifies the unique d=16 trace -1 witness
     A1 = [2][3][5][7] (case A, L=1, F0=3.0) survives AM-GM.
  2. Full unconditional Stage-2 L>=2 sweep for trace -1 (d <= 15 by default;
     pass --d-max 16 to include d=16): compares ENUM_Q_MODE=RAW vs full v0.2
     in-tree pruning (ENUM_Q_MODE=A0/A1/B0/B1 + ENUM_Q_TRACE=1), verifying
     identical survivors and measuring exact node & wall-time speedup.
  3. factor_branch.py cross-check: verifies exact Q_count & survivor equality
     between factored and unfactored enumeration on representative trace -1 tasks.

Usage (on Linux / EPYC after rebuilding enum_q):
  cd muse-resume/pipeline
  python3 bench_trace1.py                # full trace -1 benchmark (d <= 15)
  python3 bench_trace1.py --d-max 16     # also include degree 16 L >= 2
  python3 bench_trace1.py --plan-only    # print task table without running binaries
"""
import argparse, os, re, subprocess, sys, time
from fractions import Fraction

BASE = os.path.dirname(os.path.abspath(__file__))


def ceiling_tr1(case, t, delta, L):
    if case == 'A':
        return Fraction(4 * t + 2 * delta - 4 - L, 2)
    return Fraction(4 * t + 2 * delta - 2 - L, 2)


def degree_d(case, t, delta):
    return 2 * t + delta + (3 if case == 'A' else 2)


def build_task_list(d_max):
    tasks = []
    t_max = (d_max - 2) // 2
    for t in range(1, t_max + 1):
        for case in ('A', 'B'):
            for delta in (0, 1):
                d = degree_d(case, t, delta)
                if d > d_max:
                    continue
                for L in range(2, 61):
                    c = ceiling_tr1(case, t, delta, L)
                    if c > 0:
                        tasks.append((case, t, delta, L, d, c))
    return tasks


def parse_enum_q_nodes(stderr):
    m = re.search(r'nodes_total=(\d+)', stderr)
    return int(m.group(1)) if m else 0


def bench_stage2(tasks, d_max, timeout):
    import q_search
    from stage1 import A_poly

    print('=== [1] Stage-1 / L=1 Trace -1 Controls ===')
    A1 = A_poly([2, 3, 5, 7])
    c16 = q_search.amgm_filter('A', A1, 16, 1, trace_k=1)
    c15 = q_search.amgm_filter('B', A1, 15, 1, trace_k=1)
    print(f'  d=16 Case A L=1 [2][3][5][7]: F0={c16[0]:.4f}, LB={c16[1]:.4f}, survivor={c16[2]}')
    print(f'  d=15 Case B L=1 [2][3][5][7]: F0={c15[0]:.4f}, LB={c15[1]:.4f}, survivor={c15[2]}')
    assert c16[2] is True and abs(c16[0] - 3.0) < 1e-12, f'Unexpected d16A control: {c16}'

    print(f'\n=== [2] Stage-2 Trace -1 Benchmark (L>=2, d<={d_max}, {len(tasks)} unconditional tasks) ===')
    raw_nodes = opt_nodes = 0
    raw_q = opt_q = 0
    raw_c_t = opt_c_t = 0.0
    raw_f_t = opt_f_t = 0.0
    all_survivors = []

    for case, t, delta, L, d, ceil in tasks:
        t0 = time.time()
        lines_raw, err_raw, _ = q_search._get_Q_lines(
            t, L, ceil, timeout, use_cache=False, mode='RAW', trace_k=1
        )
        dc_raw = time.time() - t0
        t0f = time.time()
        surv_raw, _ = q_search.filter_lines(case, t, delta, L, lines_raw, trace_k=1)
        df_raw = time.time() - t0f

        t1 = time.time()
        lines_opt, err_opt, _ = q_search._get_Q_lines(
            t, L, ceil, timeout, use_cache=False, mode=f'{case}{delta}', trace_k=1
        )
        dc_opt = time.time() - t1
        t1f = time.time()
        surv_opt, _ = q_search.filter_lines(case, t, delta, L, lines_opt, trace_k=1)
        df_opt = time.time() - t1f

        n_raw = parse_enum_q_nodes(err_raw)
        n_opt = parse_enum_q_nodes(err_opt)
        raw_nodes += n_raw; opt_nodes += n_opt
        raw_q += len(lines_raw); opt_q += len(lines_opt)
        raw_c_t += dc_raw; opt_c_t += dc_opt
        raw_f_t += df_raw; opt_f_t += df_opt

        s_raw = sorted(s['Q'] for s in surv_raw)
        s_opt = sorted(s['Q'] for s in surv_opt)
        assert s_raw == s_opt, (
            f'SURVIVOR MISMATCH on ({case}, t={t}, delta={delta}, L={L}): '
            f'RAW={s_raw} vs OPT={s_opt}'
        )
        for s in surv_opt:
            all_survivors.append((case, t, delta, L, d, s))

        if n_raw >= 50000:
            nred = (n_raw / n_opt) if n_opt else float('inf')
            print(f'  ({case},t={t},d={delta},L={L:2d},deg={d:2d}) '
                  f'RAW: {n_raw:8d} nodes / {len(lines_raw):5d} Q (C {dc_raw:.3f}s, py {df_raw:.3f}s) | '
                  f'OPT: {n_opt:7d} nodes / {len(lines_opt):4d} Q (C {dc_opt:.3f}s, py {df_opt:.3f}s) | '
                  f'{nred:6.1f}x nodes | surv={len(s_opt)}')

    raw_tot = raw_c_t + raw_f_t
    opt_tot = opt_c_t + opt_f_t
    node_speedup = (raw_nodes / opt_nodes) if opt_nodes else float('inf')
    c_speedup = (raw_c_t / opt_c_t) if opt_c_t > 0 else float('inf')
    wall_speedup = (raw_tot / opt_tot) if opt_tot > 0 else float('inf')
    print(f'\n  TOTAL Stage-2 (trace -1, d<={d_max}, {len(tasks)} tasks):')
    print(f'    RAW (no in-tree whole_lb): {raw_nodes:,} nodes, {raw_q:,} Q | C={raw_c_t:.3f}s, Python/SymPy={raw_f_t:.3f}s, total={raw_tot:.3f}s')
    print(f'    OPT (v0.2 in-tree prunes): {opt_nodes:,} nodes, {opt_q:,} Q | C={opt_c_t:.3f}s, Python/SymPy={opt_f_t:.3f}s, total={opt_tot:.3f}s')
    print(f'    Speedup: {node_speedup:.2f}x fewer nodes, {raw_q / max(opt_q, 1):.2f}x fewer Q, {c_speedup:.2f}x C enum_q, {wall_speedup:.2f}x total wall')
    print(f'    AM-GM survivors (L>=2, d<={d_max}): {len(all_survivors)} (note: AM-GM pre-simplex survivors; Stage-1 simplex eliminates L>=2 at trace -1)')

    print('\n=== [3] factor_branch.py Exact Partition Cross-Check (Trace -1) ===')
    import factor_branch as fb
    fb_cases = [
        ('A', 4, 1, 2),
        ('B', 4, 1, 4),
        ('A', 5, 1, 2),
        ('B', 5, 1, 4),
        ('A', 6, 0, 2),
    ]
    for case, t, delta, L in fb_cases:
        if degree_d(case, t, delta) > d_max or ceiling_tr1(case, t, delta, L) <= 0:
            continue
        r_raw = q_search.run_case(
            case, t, delta, L, timeout=timeout, checkpoint=False,
            trace_k=1, d_max=d_max, mode_override='RAW'
        )
        r_fb = fb.run_task_factored(case, t, delta, L, timeout=timeout, trace_k=1)
        assert r_raw['Q_count'] == r_fb['Q_count'], (
            f'Q_count mismatch on ({case},{t},{delta},{L}): RAW={r_raw["Q_count"]} vs FB={r_fb["Q_count"]}'
        )
        assert sorted(s['Q'] for s in r_raw['survivors']) == sorted(s['Q'] for s in r_fb['survivors'])
        print(f'  PASS ({case},t={t},d={delta},L={L}): exact Q_count={r_fb["Q_count"]}, surv={len(r_fb["survivors"])}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--d-max', type=int, default=15,
                    help='max polynomial degree d for Stage-2 sweep (default 15; use 16 to include d=16)')
    ap.add_argument('--timeout', type=int, default=120)
    ap.add_argument('--plan-only', action='store_true',
                    help='print unconditional trace -1 Stage-2 task table without running binaries')
    args = ap.parse_args()

    tasks = build_task_list(args.d_max)
    if args.plan_only:
        print(f'Unconditional trace -1 Stage-2 plan (L>=2, d<={args.d_max}): {len(tasks)} tasks')
        by_t = {}
        for case, t, delta, L, d, ceil in tasks:
            by_t.setdefault(t, []).append((case, delta, L, d, float(ceil)))
        for t in sorted(by_t):
            ls = [x[2] for x in by_t[t]]
            print(f'  t={t}: {len(by_t[t]):3d} tasks, L in [{min(ls)}, {max(ls)}], max_ceil={max(x[4] for x in by_t[t]):.1f}')
        return

    bench_stage2(tasks, args.d_max, args.timeout)
    print('\nALL TRACE -1 BENCHMARK CHECKS PASSED!')


if __name__ == '__main__':
    main()
