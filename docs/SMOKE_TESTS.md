# Smoke-test tiers

*Hanna, 2026-12-21, for Neon.*\
Measurements: current main `d89a671`, gcc -O3 -march=native,
~150k nodes/s/core at t=9–11.\
Whole-t figures for t≥10 are extrapolated from
peak cells; t=8/t=9 measured end-to-end.

## Tiers

These are quick checks of different lengths, run to catch mistakes early.

1. **Fast gate (<10s):** whole t=8 (~5 CPU-s, 58 cells, ~0.62M nodes, 0 Q)
   + B9δ1L4 parity cell (578k nodes, 3.6s, 12 Q, md5 `cd99dd07`).\
   Catches build/mode/lattice/B1-cut regressions; t=8 alone never runs
   Stage-1/LLL (zero survivors), hence the B9 cell.
2. **Smoke (1–2 min):** whole t=9 single-core (~60s, 34 cells, 9.41M nodes,
   18 Q) for algorithm/Stage-1; whole t=10 on 8 cores (~90s, ~90–120M nodes
   est., 220 survivors) for orchestrator/granularity/split changes.\
   At t=9 average subtask is ~11ms CPU, so timeout-splitting never triggers
   at the 120s default — use `--sub-timeout 1` or `2` to exercise it there.\
   t=10 is the first level with production-like load imbalance (peak cells
   A10δ1L5/B10δ0L6 ≈ 17.0M/15.7M nodes, ~110s CPU each) and genuine
   checkpoint/resume + split-on-timeout at default settings.
3. **Algorithm A/B (~100 CPU-s):** {B9δ1L4, B10δ1L4 (5.50M nodes, 36s, 80 Q,
   md5 `881bf29f`), B11δ1L3 (8.50M, 58s, 449 Q, md5 `1576b013`), A10δ1L5}
   — 541 Q total, known md5s; node deltas at t=10–11 are where new culls
   show, t≤9 is a noisy proxy.
4. **Nightly:** whole t=10 (~11 CPU-min) orchestrator soak, or t=11
   peak-band subset for algorithm changes. t=11 whole ≈ 1.5–2h single-core.

Note: ledger historical node counts (t11: 31B) and the dashboard ETA model
are obsolete for sizing tests — current code is ~30–50× fewer nodes.

Trace −1 uniqueness recheck as an extra gate: ~21s single-core minimal
(285 unit tasks d≤16, 545,641 nodes, 638 survivors → 637 EMPTY + 1 FOUND,
β=2.015560585585984); ~60s paranoid (RAW parity + LLL).

## t=1 argv fix (blocks bench_trace1 / generate_certificates end-to-end)

This describes a bug that stopped two scripts from running, and its fix.

`enum_q.c` argv validation rejects t<2, but `bench_trace1.py`
(`build_task_list`, t from 1) and `cluster/generate_certificates.py`
(t in range(1,8)) emit t=1 tasks, so both crash immediately.

Fix: `tv < 2` → `tv < 1` and message `[2,30]` → `[1,30]`.

Verified 2026-12-21 on main d89a671 with the fix applied:
- The only t=1 bench tasks are (B, δ=1, L=2, d=5, ceil=1) and
  (B, δ=1, L=3, d=5, ceil=1/2).
- With the fix: RAW emits one Q each (`2 -1`, `3 -1`); B1 mode emits none;
  `filter_lines(trace_k=1)` prefilter-rejects both RAW Q, so survivor
  parity (RAW vs OPT) holds — no survivor change.
- ASan+UBSan clean on both tasks, RAW and B1 modes.
