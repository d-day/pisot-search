# Multi-node plan for the `t=14` and `t=15` exclusions

This plan coordinates multi-node Rust certificate runs to push `t=14` and `t=15` root-coordinate exclusions as far as the current inequality reaches.\
Status (`2026-12-24..25`): **stages 0, 1, and 2 have run, and the claims check has passed on `t=15` stage 1b; every result is computed and unreviewed.**

Claims checks have not yet run on `t=14`, stage 1a, or stage 2.\
The plan cannot break the mathematical barrier at `t=14, L <= 6` (where feasible points satisfy every constraint of this family); stage time/cost estimates below were made before the runs.

## Terms

These short names appear across the stage results and risks below.

| Term | Meaning |
| :--- | :--- |
| Checked certificate | Individual certificate accepted by `certcheck` or `certify2.py`; does not close a branch until claims are built and covered. |
| Claims check (`PR #258`) | Step that compiles result files into claim records and verifies every `(A_1, class)` pattern is covered. |
| Thin exclusion | Root job that excluded an `A_1` value with at most one certificate (flagged for reviewer inspection). |
| Polynomial set | List of auxiliary polynomials (`q_14`, `q_30`, etc.) combined in stage-2 retry sweeps. |

## Where Rust speed helps (and where it cannot)

Use this table to focus node spend only where faster search or checking can change an outcome.

| Work | Bottleneck removed | Recorded speedup | Worth running? |
| :--- | :--- | :--- | :--- |
| Nearly closed squares (`t=14, 15`) | Rust solver quality | Closes cases where Python stalled | Yes (few branches each) |
| `t=15, L=2..6` root level | Rust search | ~150× at root level | Yes (never run before) |
| Finishing `t=14` level 2 | Rust search | ~12× at level 2 | Modestly (level 2 holds most work) |
| Polynomial-set sweep on survivors | Rust search | ~150× root (unmeasured on large sets) | Yes (splits cleanly across nodes) |
| Rechecking saved certificates | Rust checker | 47× fast, 11× exact | Yes (Python stays checker of record) |
| `t=14, L <= 6` feasible-point squares | None | None | No (mathematical barrier) |

Note: the 3-job repo benchmark records ~9× (not 50–100×), while root-level parity records ~150×.

## Results so far

Every completed step below is computed and unreviewed; only `t=15` stage 1b has a passed claims check.

| Step | Node(s) | Observed result |
| :--- | :--- | :--- |
| Stage 0: `t=15` recheck | `aws-west2` | 436,457 certs (0 failed), 117 claims (0 uncovered) — Python & Rust (fast + exact). |
| Stage 0: `t=16` recheck | `aws-west2` | 1,185,013 certs (0 failed), 183 claims (0 uncovered) — Python & Rust. |
| Stage 0: `t=17` recheck | `aws-east2` | 1,257,282 certs (0 failed), 153 claims (0 uncovered) — Python & Rust. |
| Stage 1: gate | `gcs-cent1`, `aws-west2` | Passed on both (33 steps, 0 failed). |
| Stage 1: pilots | `aws-west2` | Pilot 1 (no claims) and Pilot 2 (Rust check) passed with 28,996 certs. |
| Stage 1a: `t=14` L2 + nearly closed | `aws-west2` | 68 cells, 84,991 excluded, 4,733 survivors in 57 cells, 0 errors (cells `006`, `008` undecided); check: 6,504,888 certs (0 failed, 0 fast/exact diffs) in 9m 20s (~`$0.09`). |
| Stage 1b: `t=15` root windows | `aws-east1`, `aws-east2`, `aws-west2`, `gcs-cent1` | 20 cells across 4 jobs (~1.9 GB total, vs 180 GB estimate), 9–11 min/job, 2,092,309 certs (0 failed), 1,526 root survivor entries. |
| Stage 2: initial sweep (`certsearch-stage2-1..3`) | `aws-east1`, `aws-east2`, `gcs-cent1` | All 3 hit 150-min cap (`INCOMPLETE`): 35 of 96 cells done, 0 failures, check skipped; ~11.6% yield (62 of 536 survivors, unchecked). |
| Stage 2b: remaining 61 cells (`certsearch-stage2b-1..3`) | `aws-east1`, `aws-east2`, `gcs-cent1` | `-2` passed with exact recheck; `-1` hit 120-min cap (11 cells left); `-3` stopped at 7/23 when `gcs-cent1` powered off ~22:27 UTC (cause unknown). Spend `~$7` across 3 nodes. |
| Claims check (`claims-stage1b-1`) | `aws-east1` | Passed (< `$0.50`): 255 claims from 7,896 result files (0 uncovered), 2,092,309 certs (0 failed), Rust engine on `t=15` stage 1b (`PR #258`, `runs/claims-1` at `e924d41`, 1 fresh review). |

### Key operational findings and open items

| Item | Detail |
| :--- | :--- |
| Python checker too slow for 1a | Single-core `recheck.py` took 75 min for 10/68 folders; sweep suite (`PR #247`, fresh-reviewed twice, fixes in `cee733f`) defaults to fail-closed Rust check. |
| Reviewer flags (`claims-stage1b-1`) | 4,004 thin exclusions (`<= 1` cert) and 5,554 claimed `(A_1, class)` pairs covered purely as empty patterns with no cert file — checker accepted both, reviewer should inspect. |
| Oddity at `t=14 A0 L7 A_1=46` | Closed with 1 leaf/class in `0.0 s` (previously needed baseline cert); not yet claim-checked. |
| Still unchecked | `t=14` (`--t 14` omitted), stage 1a / level 2, stage 2/2b (confirm whether outputs reached S3; ~27 cells from `2b-1`/`2b-3` unsearched — hold until stage-2 claims run), plus ASTRA review of `PR #184`. |
| Machine lessons | `test.sh ... end` powers off; `job.py wake` requires `WAKE=auto`; other sessions stopped `aws-east1`/`gcs-cent1` mid-job (restarting resumed); `aws-east2` needed `m4` (cluster file still shows `PISOT_HOLD=1` while running `0`); `job.py --recheck` replaces `test.sh` on `PISOT_JOBS` nodes. All 4 cloud nodes are stopped. |

## Fleet nodes and budgets

Budgets: `$30`/node, `$200` AWS total, `$300` Google total (`job.py wake` stops at `$200` modelled + remaining).

| Node | Provider | Size | Hourly rate | Role in plan |
| :--- | :--- | :--- | :--- | :--- |
| `aws-east1` | AWS | 32 vCPU | `$0.65` | Recheck, then sweep job |
| `aws-east2` | AWS | 32 vCPU | `$0.40` | Sweep job |
| `aws-west2` | AWS | 32 vCPU | `$0.40` | Sweep job |
| `gcs-cent1` | Google | 32 vCPU | `$0.45` | Pilot and completion job |
| `oracle-big` | Oracle | Unchecked | Unchecked | Sweep job once shape/price verified |
| `oracle-small` | Oracle | Unchecked | Unchecked | Unused |
| `local-pc` | Laptop | 1/4 cores | `$0` | Unused (kept light) |

Notes: AWS/GCP specs come from cluster files (all 4 switched to `PISOT_HOLD=0` + `PISOT_JOBS`, then stopped after stage 1b); always check live settings before starting.

## Stage definitions (pre-run estimates: ~$9–$18 total)

Each stage requires separate approval and stops if its gate fails (`t=14` recheck already passed `2026-12-24` on both checkers).

| Stage | Scope | Nodes | Pre-run estimate | Key details |
| :--- | :--- | :--- | :--- | :--- |
| 0. Recheck | Verify saved `t=15` certs in place on `aws-west2` | 1 | ~15 min, `< $1` | Copy locally into `$DATA/recheck_inputs/` (no laptop transfer); compare `inputs.txt` SHA-256 vs WSL archive; run `--recheck` (`certify2.py` of record) + `--certs` second opinion. |
| 1. Pilot & completion | Gate (`CERTSEARCH_SEED` on/off) → 1 pilot cell + `certify2.py` check → `t=15 L=7` (10 branches), `t=14 L=7 A0 A_1=46`, `t=14 L=6` (19 branches), `t=15 L=2..6` root, `t=14` L2 (`L=4`: 11/113 done; `L=2,3`: 0) | 1 | 3–6 node-h, `$3–$5` | Scale-up gate requires passing gate both ways, failing wrong-trace controls, matching all Python exclusions, and `0` failed/`0` uncovered in `certify2.py`. |
| 2. Polynomial-set sweep | Retry all `t=14, 15` survivors across larger auxiliary sets (may run in parallel with stage 1 as provisional, risking `$5–$12`) | 3–4 | 6–15 node-h, `$5–$12` | High priority: `q_14, q_18, q_17, q_19` (stopped 5/25), `q_30, q_42` (stopped 4/169); medium: small composites (`34, 42, 66, 70, 75`) and L2; done: `q_11` (2/27 at `t=14 L=6`). Omitted: higher node caps, primes `> 30`, mod-3/4 pair rules (0/25), PSD/Toeplitz. |

## Sharding, data locality, and prerequisites

Keep raw certificates in the cloud (never upload from or pull whole `out/` folders to the laptop); return only `report.md`, `recheck_result.json`, `stages.json`, and `run.json`.

| Mechanism | Rule |
| :--- | :--- |
| Parallel split | 1 pinned `--node` program job per shard `(t, case, L, mask, A_1)` to avoid serial tails; each job updates its own dashboard box; a node merges from S3 and runs `collect.py` + recheck. |
| Pinned reproducibility | Pin `runs/<id>` commit, binary SHA-256, `certify2.py` SHA-256, `numpy`/`scipy` versions, all `CERTSEARCH_*` flags, polynomial sets, node cap, and windows-file hash. |
| Archive sizes (5.8 GB raw / 2.3 GB packed) | `gcs-cent1` `t=14` (1,018 MB), `aws-west2` `t=15..16` (385 MB), `aws-east1` `t=16..17` (249 MB), `aws-east2` `t=17` (174 MB); S3 transfers cost ~`$0.02/GB` AWS inter-region, ~`$0.09/GB` AWS→GCP (unverified). |
| Prerequisites before sweep | 1. Sweep suite in `rust/certsearch/suite.py`; 2. Independent review & merge; 3. Updated node code + `PISOT_JOBS`; 4. Unmerged `runs/<id>` branch. |

## Risks, approvals, and unchecked items

Defer option: hold stage 2 until ASTRA reviews `PR #184` (stages 0 and 1 do not depend on it).

| Category | Items |
| :--- | :--- |
| Risks | Fast unverified exclusions (must check claims via `certify2.py`, not `certcheck --files`); thin exact-judge gate (1 trace-2 unit in `units1.json`); untested changes 15–18 and leaf mode; known checker zero-bound diff (`certify2.py` stays of record); same-model authorship (needs ASTRA review of Theorems 1–2 and §10); weaker `t=15` closure (`L=8` vs `7`). |
| Approvals required | Sweep suite PR & review; staging cert folders; starting any node; each stage + budget; adopting any result as a cap. |
| Not checked at plan time | Live AWS state beyond "stopped"; Oracle cluster files and live GCP settings; Rust source & math; all cost/time estimates; `test.sh` on `PISOT_JOBS` nodes; whether cert folders remain on stopped disks; cross-node S3 copy permissions. |
