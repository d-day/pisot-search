# Flowline analysis: queue and search bottlenecks

This document records the second-model review of PR `#543`, the overnight `n2*`/`n4*`/`n5*`/`n6*` series, and the `n7-*` table-size runs.\
It saves the pre-test predictions confirmed by `n7-03` through `n7-09`, the three measurement traps found in the data, and the parameter triage.

Nothing here counts toward the proof.\
Every measurement comes from test runs on `A12.0.5` (`647M` search nodes, `0` survivors) and `B12.1.4` (`455M` nodes, check-bound).

## Proof-path approval (2026-12-28)

This section records the repository owner's approval to enable **Flowline** and its associated scheduling and dispatch components on the proof path.Recording it here does not change any code defaults by itself.

- **Approved verbatim (Drew, 2026-12-28):** "I am approving Flowline and all associated technology on the proof-path."
- **Included components:**
  - `PISOT_FLOWLINE_ENABLED` (umbrella flag in `cluster/node/run.sh`).
  - `PISOT_SHARE_LONG_SEC` (`5` default under Flowline).
  - `PISOT_SHARE_FANOUT` (`4` default) and `PISOT_SHARE_LOW_WATER` (`0` default in `cluster/node/run.sh`).
  - `PISOT_DECOUPLE_CHECK` (`1` default) and `PISOT_TEST_CHECK_CHUNK_LINES` / `PISOT_CHECK_CHUNK_LINES`.
  - `PISOT_INIT_E2_GEO` (`1` default) and `PISOT_SPLIT_BIAS_PCT`.
  - Piece-queue Flowline settings under `PISOT_TEST_PIECE_QUEUE=dynamo`: `SHARE_SEC`, `FANOUT`, `SPLIT_DEPTH`, `IO_WORKERS`, and `BURST_SEC`.
- **Not silently covered:** unrelated mathematical or exclusion switches (`ENUM_Q_TP_FAST`, `ENUM_Q_CUBE_PAIR`, `ENUM_Q_VERSION`, `verify_fast.py`, root-coordinate caps) keep their own `PROOF-PATH` gates.
- **Code state:** this PR edits documentation only; switching proof defaults on in `cluster/node/run.sh` and `cluster/jobs.py` belongs in its own code PR.

## Key takeaway

One table at `cap=100` (`PISOT_TEST_PIECE_QUEUE_TABLE_UNITS=100`) cut `A12.0.5` on `aws-east1` from `170–197 s` to `124 s`, near `82%` of the 32-vCPU floor.\
A second table (`PISOT_TEST_PIECE_QUEUE_TABLE2=1`, since removed) gave no gain on one node, while the plain worker reached `95.5%` utilization with `PISOT_TEST_SHARE_LONG_SEC=5`.

The next real wall-time gains come from four targeted code changes (the **Flowline** patch set), not more single-cell table sweeps.

## Pre-test predictions and outcomes

These predictions were written right after `n7-01` (`239 s`) and `n7-02` (`124 s`), before `n7-03` through `n7-09` finished.\
They followed from `n7-02`'s ledger (`dispatch_wait=84.8 s`, `paced_sec=16.5 s`) and `SplitClient.query`'s sequential two-table loop in `cluster/piece_table_split.py`.

| Arm (`cap=100`) | Measured wall | Prediction |
|---|---|---|
| `z`, 1 table | `124 s`, `124 s` | Confirmed |
| `z`, 2 tables | `129 s`, `124 s` | Confirmed |
| `b`, 1 table | `135 s`, `131 s` | Confirmed |
| `b`, 2 tables | `125 s`, `127 s` | Confirmed |

- **Prediction 1 (`z`, 1 table):** Repeat near `124 s`; `n7-03` landed at `124 s` (`15.0 s` paced), matching `n7-02` to the second.
- **Prediction 2 (`z`, 2 tables):** Tie or lose to 1 table because `us-east-2` latency and sequential `SplitClient.query` outweigh `15 s` of pacing; `n7-05`/`n7-06` hit `0.0 s` paced yet ran `129 s` and `124 s`.
- **Prediction 3 (`b`, 1 table):** Still trail `z` because `b=(8,3,32)` writes ~40% more units; `n7-04`/`n7-08` ran `135 s` and `131 s` (`5,665–6,751 WCU`).
- **Prediction 4 (`b`, 2 tables):** Still trail `z` on 1 table even at `0.0 s` paced; `n7-07`/`n7-09` ran `125 s` and `127 s`.
- **Action taken:** Block B of `night7.py` was trimmed from 8 runs to 5 (`n7-10`..`n7-14`), dropping the low-value `tables=2` and extra `fanout=off` arms on the Oracle trio.

## Complete `n7-*` Block A results (`aws-east1`)

All nine Block A runs on `A12.0.5` matched the committed ledger with `0` throttles.\
`z` is `(fanout=4, share_sec=10, workers=32)` and `b` is `(fanout=8, share_sec=3, workers=32)`.

| Runs | Setup | Wall (s) |
|---|---|---|
| `n7-01` | `b`, `cap=25`, 1 table | `239` |
| `n7-02`, `n7-03` | `z`, `cap=100`, 1 table | `124`, `124` |
| `n7-04`, `n7-08` | `b`, `cap=100`, 1 table | `135`, `131` |
| `n7-05`, `n7-06` | `z`, `cap=100`, 2 tables | `129`, `124` |
| `n7-07`, `n7-09` | `b`, `cap=100`, 2 tables | `125`, `127` |

- **Pacing (`paced_sec`):** `201.0 s` (`n7-01`), `16.5` / `15.0 s` (`n7-02`/`03`), `31.8` / `24.1 s` (`n7-04`/`08`), and `0.0 s` on all two-table runs (`n7-05`/`06`/`07`/`09`).
- **Dispatch shift (`n7-01` vs `n7-02`):** `collect_wait_sec` fell from `1,447` to `103` core-s, `dispatch_commit` from `98.0 s` to `19.5 s`, and `dispatch_claim` from `40.3 s` to `8.7 s`.
- **Tiny-piece load:** In `n7-02`, `762` of `952` piece attempts (`80.0%`) ran under `1 s` of `enum_sec`, yet each paid full DynamoDB claim, commit and seal writes.

## Exact 2^3 effects from PR `#543` (`n2e-*` and `n2w-*`)

Each block ran all eight corners of `fanout` `{2, 8}` × `share_sec` `{3, 30}` × `workers` `{16, 32}` serially at `cap=25` on one table (`benchmarks/overnight-2026-12-27.tsv`).\
Positive numbers mean slower wall time.

| Main effect | `aws-east1` | `aws-west2` |
|---|---:|---:|
| `fanout` `2` → `8` | `+24.8 s` | `+29.8 s` |
| `share_sec` `3` → `30` | `-19.8 s` | `-38.2 s` |
| `workers` `16` → `32` | `-0.2 s` | `+26.8 s` |

- **Write-unit cost:** `fanout` `2` → `8` added `+580` / `+380 WCU`; `share_sec` `3` → `30` saved `-743` / `-785 WCU`; `workers` `16` → `32` added `+1,136` / `+1,034 WCU` (`aws-east1` / `aws-west2`).
- **Two-way interactions (`aws-east1`):** `fanout × share_sec` `-12.2 s`, `fanout × workers` `+17.2 s`, `share_sec × workers` `-24.2 s` (half-effects).
- **Two-way interactions (`aws-west2`):** `fanout × share_sec` `-9.8 s`, `fanout × workers` `+22.2 s`, `share_sec × workers` `-5.8 s`.

## Three measurement traps uncovered

Reading the raw shadow ledgers alongside the code showed three traps that distort naive reads of PR `#543`.

### Trap 1: `n2e-*` and `n2w-*` measured two different ceilings

Both 32-vCPU blocks ran inside a starved queue regime, so their corner rankings cannot be frozen for an unthrottled queue.

- **Near the table (`aws-east1`):** The single-threaded dispatcher was **pacing-bound** (`paced_sec` `58.6–209.7 s` at `20 WCU/s`). Lifting the cap in `n7-02` beat every `n2e-*` run by at least `46 s` (`124 s` vs `170 s`).
- **Far from the table (`aws-west2`):** `paced_sec` was only `3.8–10.7 s`, yet `workers=32` was `26.8 s` slower than `workers=16` because serial cross-country round trips saturated the single dispatch thread (`dispatch_commit` `91–141 s` + `dispatch_claim` `46–67 s`, `dispatch_wait` `3.3–16.9 s`).
- **Why `n6-*` was flat:** Two tables in `us-east-1` and `us-east-2` do not cut cross-country RTT from `us-west-2`.

### Trap 2: `search_sec` in `benchmarks/history.jsonl` inflates piece-queue compute up to 2x

Earlier analysis noted piece-queue `search_sec` ranged from `4,064` to `5,952 s` on `A12.0.5` for `2,545` core-s of `enum_q` work.\
Code inspection explains the entire gap.

- **Where the extra seconds come from:** `muse-resume/pipeline/piece_worker.py` logs `attempt_wall_sec = time.time() - sub_ts` *after* `collect_wait_sec`, `commit_sec` (including `paced_sec`), and `_fan_out()`, and `analysis/bench_history.py` sums `attempt_wall_sec` into `search_sec`.
- **Verification:** In `n7-01`, `enum_sec` was `2,749 s` while `collect_wait_sec` (`1,447 s`), `commit_sec` (`98 s`), and fan-out raised `attempt_wall_sec` to `5,169 s`. In `n7-02` (`cap=100`), `enum_sec` was `3,271 s` vs `3,494 s` summed (`6.8%` overhead).

### Trap 3: the plain worker (`n4-*`, `n5-*`) already beats DynamoDB on efficiency

The Oracle plain-worker series in PR `#543` showed two large zero-DynamoDB wins on the proof-worker code path.

- **`n4-*` (`oci-e3-ad2`, 10 vCPUs):** Turning on `PISOT_TEST_SHARE_LONG_SEC=5` cut wall time from `629–665 s` (mean `641 s`) to `493–499 s` (`-23%`). With `enum_sec=4,706` core-s (`471 s` floor), `493 s` is `95.5%` utilization, and `--sub-timeout` (`30`, `60`, `120 s`) had no effect (`499`, `493`, `493 s`).
- **`n5-*` (`oci-e5-ad1`, 8 vCPUs):** `workers=16` beat `workers=8` (`514 s` vs `544 s` with `share=10`; `580 s` vs `648 s` without). It won not by faster compute (`enum_sec` rose to `7,844 s` from time-slicing), but because `workers - len(in_flight)` triggered splits *before* the 8 vCPUs went idle (`172` partial splits vs `77`).

## Parameter triage

This table summarizes which parameters are settled, which to skip, and which need tests after the **Flowline** code changes.

| Parameter | Decision | Scope |
|---|---|---|
| `--sub-timeout` | Freeze `120` | Both queues |
| `PISOT_TEST_PIECE_QUEUE_TABLE2` | Removed | Piece queue |
| `PISOT_TEST_PIECE_QUEUE_PROACTIVE_SPLIT` | Skip | Piece queue |
| `PISOT_TEST_PIECE_QUEUE_LEASE_SEC` | Skip | Crash only |
| `PISOT_TEST_PIECE_QUEUE_SPILL_BYTES` | Defer | `B` cells |
| `PISOT_TEST_WINDOW` | Defer | Multi-cell S3 |
| `PISOT_TEST_SHARE_LONG_SEC` | Keep | Plain worker |
| `PISOT_SPLIT_DEPTH` | Test parity | `6` vs `99` |
| `PISOT_CLAIM_ORDER` | Test later | Full row |

- **`--sub-timeout`:** Inert once `SHARE_LONG_SEC` or `SHARE_SEC` is on (`n4-*`, `pt-*`).
- **`TABLE2` and `PROACTIVE_SPLIT`:** `TABLE2` was slower than 1 table at `cap=100` (`n7-05..09`) and has since been removed; `PROACTIVE_SPLIT` caps at 8 splits and never fires on `t>=12` cells with 200+ roots.
- **`SHARE_LONG_SEC`, `SPLIT_DEPTH`, `CLAIM_ORDER`:** `SHARE_LONG_SEC` delivered `-23%` to `-44%` with zero DynamoDB; `SPLIT_DEPTH` (`6` plain vs `99` piece queue) is unmeasured; `CLAIM_ORDER` needs a job setting first.

## The four Flowline code changes

Each change lives in its own off-by-default PR behind `PISOT_TEST_*` settings so proof work stays untouched until reviewed and approved.

- **Flowline 1/4 (`flowline/1-plain-fanout`):** In-memory leftover fan-out (`PISOT_TEST_SHARE_FANOUT`) and look-ahead low-water split trigger (`PISOT_TEST_SHARE_LOW_WATER`) in `worker.py` and `q_search.py`.
- **Flowline 2/4 (`flowline/2-decouple-check`):** Decouple `enum_q` from `filter_lines` and run candidate checks in parallel chunks (`PISOT_TEST_DECOUPLE_CHECK`, `PISOT_TEST_CHECK_CHUNK_LINES`), removing Causes 2 and 3 of `docs/QUEUE_REVIEW_FABLE.md`.
- **Flowline 3/4 (`flowline/3-biased-split`):** Biased `_split_spec` cut point (`PISOT_TEST_SPLIT_BIAS_PCT`) and geometric initial `E2` chunking (`PISOT_TEST_INIT_E2_GEO`) to cut the `80%` `<1 s` pieces.
- **Flowline 4/4 (`flowline/4-pipelined-dispatch`):** Concurrent I/O workers (`PISOT_TEST_PIECE_QUEUE_IO_WORKERS`) for piece commits, claims, child publishing, and parallel two-table queries, plus clean `compute_sec` logging.

## Notes and reproduction

This section records hygiene findings and where the raw inputs live so another reviewer can verify every figure.

- **Doc mismatch (`CODE-OVER-DOCS`):** `docs/JOBS.md` states that a node checks the job list every `30 s`, whereas `cluster/node/job_loop.py` sets `DEFAULT_POLL_SEC = 5.0`.
- **PR `#543` hygiene:** Branch `analysis/bench-fanout-series` is 63 commits behind `main`; Oracle rows in `history.jsonl` leave `machine: null`; `overnight-2026-12-27.tsv` omits `code`, `enum_sec`, and `collect_wait_sec`.
- **Reproduce:** Read `benchmarks/overnight-2026-12-27.tsv` on PR `#543`, `~/night7.log`, and `~/pisot-test-runs/<run>/<node>/shadow_ledger.jsonl` (`subtask_attempt` phases `enum_sec`, `collect_wait_sec`, `commit_sec` and `run_end.piece_queue` `dispatch_*` counters).
