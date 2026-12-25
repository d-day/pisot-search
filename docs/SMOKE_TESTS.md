# Smoke-test tiers

This note defines four short verification tiers for catching build, pruning, and scheduler regressions before running large paid jobs.\
Author: Hanna (`2026-12-21`, for Neon); measured on `main` at `d89a671`, `gcc -O3 -march=native`, ~150k nodes/s/core at `t=9..11` (`t=8..9` measured end-to-end; `t >= 10` extrapolated from peak cells).

## Terms

These short names appear in the tier definitions and bug fix below.

| Term | Meaning |
| :--- | :--- |
| Parity cell | Small cell with known exact `Q` output and MD5 hash used to verify zero dropped candidates. |
| Timeout-splitting | Splitting a long subtask when it hits `--sub-timeout` so other cores can share its tail. |
| `RAW` vs `OPT` | Unpruned reference enumeration vs optimized pruned enumeration; both must agree on survivors. |

## Test tiers

Historical ledger node counts (`t=11`: 31B) and old dashboard ETA models are obsolete for sizing tests because current code searches ~30–50× fewer nodes.

| Tier | Runtime | Workload | What it catches / notes |
| :--- | :--- | :--- | :--- |
| 1. Fast gate | `< 10 s` | Whole `t=8` (~5 CPU-s, 58 cells, ~0.62M nodes, 0 $Q$) + `B9δ1L4` (578k nodes, 3.6 s, 12 $Q$, MD5 `cd99dd07`) | Build, mode, lattice, and `B1`-cut regressions (`t=8` alone has 0 survivors so never exercises Stage-1/LLL). |
| 2. Smoke | 1–2 min | Whole `t=9` single-core (~60 s, 34 cells, 9.41M nodes, 18 $Q$); or whole `t=10` on 8 cores (~90 s, ~90–120M nodes, 220 survivors) | `t=9`: algorithm/Stage-1 (avg subtask ~11 ms, so pass `--sub-timeout 1` or `2` to trigger splits). `t=10`: first level with real imbalance (`A10δ1L5` ~17.0M, `B10δ0L6` ~15.7M, ~110 s CPU each) and default checkpoint/split behavior. |
| 3. Algorithm A/B | ~100 CPU-s | `B9δ1L4`, `B10δ1L4` (5.50M, 36 s, 80 $Q$, MD5 `881bf29f`), `B11δ1L3` (8.50M, 58 s, 449 $Q$, MD5 `1576b013`), `A10δ1L5` (541 $Q$ total) | Reliable node-count comparison for new cuts (`t <= 9` is too noisy). |
| 4. Nightly | ~11 CPU-min – 2 h | Whole `t=10` (~11 CPU-min) orchestrator soak, or `t=11` peak-band subset (whole `t=11` ~1.5–2 h single-core) | Long orchestrator and algorithm regression checks. |
| Extra: Trace −1 gate | ~21 s / ~60 s | 285 unit tasks `d <= 16` (545,641 nodes, 638 survivors → 637 `EMPTY` + 1 `FOUND`, `β = 2.015560585585984`) | ~21 s single-core minimal; ~60 s paranoid (`RAW` parity + LLL). |

## `t = 1` argv fix (blocks `bench_trace1` and `generate_certificates`)

`enum_q.c` rejected `t < 2`, causing `bench_trace1.py` (`build_task_list`, `t` from 1) and `cluster/generate_certificates.py` (`t` in `range(1, 8)`) to crash immediately.\
Fix: change `tv < 2` to `tv < 1` and message `[2,30]` to `[1,30]`.

| Verification (`2026-12-21`, `d89a671`) | Observed result |
| :--- | :--- |
| Affected tasks | Only `(B, δ=1, L=2, d=5, ceil=1)` and `(B, δ=1, L=3, d=5, ceil=1/2)`. |
| Parity (`RAW` vs `OPT`) | `RAW` emits 1 $Q$ each (`2 -1`, `3 -1`); `B1` mode emits 0; `filter_lines(trace_k=1)` rejects both `RAW` $Q$, so survivor parity holds. |
| Sanitizers | ASan + UBSan clean on both tasks in `RAW` and `B1` modes. |
