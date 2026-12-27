# Flowline testing plan (draft)

This document is a staged test plan for the four **Flowline** pull requests.\
Nothing here has been run on cloud nodes, and every stage needs a `--pick-only` proposal and Drew's approval before starting (`PROPOSE-FIRST`).

This plan will be revised one more time once Sonnet's trimmed `n7-*` Block B results (3 Oracle nodes on `B12.1.4`) finish and the fast integer Astra walk lands.

## Goals and exit criteria

Each stage tests one **Flowline** change against a clear target so weak ideas are dropped early.

| Stage | PRs tested | Target |
|---|---|---|
| 1. Plain worker | Flowline `1/4` + `2/4` | `<=135 s` `A12.0.5`, `-35%` `B12.1.4` |
| 2. Biased splits | Flowline `3/4` | `<40%` `<1 s` pieces, `-35%` WCU |
| 3. Pipelined I/O | Flowline `4/4` | `-40 s` on `aws-west2` |
| 4. Multi-cell | Best settings | Confirm on `t=13` or `t=14` |

- **Proof safety:** All runs are test jobs (`--kind benchmark`), never proof jobs, and every answer must match the committed ledger (`report.md`).
- **One commit per stage:** Pin all runs within a stage to one merged `main` commit so code drift cannot confound comparisons.
- **No repeats of settled arms:** Leave `--sub-timeout` at `120` and leave `PISOT_TEST_PIECE_QUEUE_TABLE2` off (`0`).

## Stage 1: plain proof worker (`Flowline 1/4` and `2/4`)

Tests whether the plain worker (`worker.py`, zero DynamoDB) can match the `124 s` unthrottled piece-queue wall time on a search-bound cell and break the survivor-check tail on a check-bound cell.

| Arm | Key settings | Cells |
|---|---|---|
| `fl1-base` | `SHARE_LONG_SEC=10` | `A12.0.5`, `B12.1.4` |
| `fl1-fan` | `SHARE_LONG_SEC=5`, `FANOUT=4`, `LOW_WATER=16` | `A12.0.5`, `B12.1.4` |
| `fl2-dec` | `fl1-fan` + `DECOUPLE_CHECK=1`, `CHUNK=128` | `B12.1.4`, `B12.1.3` |

- **Node and size:** One 32-vCPU node chosen by `--pick-only` (`--alone`, 2 repeats per arm, 1 discarded warm-up = 11 runs, ~35–45 min wall, estimated ~$0.40–$0.55).
- **What to read:** `wall_sec`, `pieces_shared`, `plain_fanout_splits`, `check_chunks_done`, `early_children_published`, and longest piece time.
- **Decision rule:** If `fl1-fan` reaches `<=135 s` on `A12.0.5` and `fl2-dec` cuts `B12.1.4` by `>=35%` against `fl1-base`, promote both to proof-path review and skip further single-node DynamoDB tuning.
- **Abandon rule:** Stop any `A12.0.5` run past `6 min` or any `B12.1.4` run past `12 min`, or halt the stage if any run disagrees with the ledger.

## Stage 2: biased splitting and geometric `E2` chunks (`Flowline 3/4`)

Tests whether cutting the `80%` `<1 s` pieces reduces piece count and DynamoDB write units enough that one free `25 WCU/s` table stops pacing on a 32-vCPU node.

| Arm | Settings | Mode |
|---|---|---|
| `fl3-plain-def` | `BIAS=50`, `GEO=0` | Plain (`--alone`) |
| `fl3-plain-geo` | `BIAS=25`, `GEO=1` | Plain (`--alone`) |
| `fl3-pq-cap25` | `cap=25`, `BIAS=25`, `GEO=1` | Piece queue |

- **Full settings:** Both plain arms run with Stage 1's `fl1-fan` settings; `fl3-pq-cap25` runs `PISOT_TEST_PIECE_QUEUE=dynamo`, `FANOUT=4`, `SHARE_SEC=10`, `PISOT_TEST_SPLIT_BIAS_PCT=25`, `PISOT_TEST_INIT_E2_GEO=1`.
- **Cells and size:** `A12.0.5` and `B12.1.4`, 2 repeats each on one 32-vCPU node near the table (12 runs, ~35–45 min, estimated ~$0.40–$0.55, table kept at free `25/25`).
- **What to read:** Total pieces, fraction of pieces `<1 s`, `units_written`, `paced_sec`, `wall_sec`, and ledger parity.
- **Decision rule:** Keep `BIAS=25` + `GEO=1` if `<1 s` pieces drop below `40%` and `units_written` drops by `>=35%` without slowing plain-worker wall time by more than `10%`.
- **Abandon rule:** Stop any run past `2x` expected time (`6 min` on `A12.0.5`, `12 min` on `B12.1.4`) or if `throttled > 3`.

## Stage 3: pipelined remote dispatch (`Flowline 4/4`)

Tests whether concurrent I/O workers eliminate the `137–208 s` serial RTT bottleneck measured on `aws-west2` in `n2w-*` and `n6-*`, and improve multi-node scaling.

| Arm | Key settings | Nodes |
|---|---|---|
| `fl4-w2-io1` | `cap=100`, `IO_WORKERS=1` | `aws-west2` |
| `fl4-w2-io8` | `cap=100`, `IO_WORKERS=8` | `aws-west2` |
| `fl4-multi-io8` | `cap=100`, `IO_WORKERS=8` | 2–3 nodes |

- **Full settings:** All three arms use `PISOT_TEST_PIECE_QUEUE=dynamo`, `FANOUT=4`, `SHARE_SEC=10`, `TABLE_UNITS=100` (plus the Stage 2 winner if kept); `fl4-multi-io8` runs `aws-west2` plus `aws-east1` or Oracle.
- **Cells and size:** `A12.0.5` for the 1-node `aws-west2` pair (2 repeats each = 4 runs, ~12 min); `B12.1.4` or a larger `t=13` cell for the 2–3 node run (2 runs, ~15 min). Estimated total ~$0.35–$0.60 plus ~$0.04 for temporary `100/100` capacity on 1 table.
- **What to read:** `dispatch_commit_sec`, `dispatch_claim_sec`, `dispatch_wait_sec`, `collect_wait_sec`, `commits_pipelined`, `compute_sec`, `paced_sec`, and `wall_sec`.
- **Decision rule:** Adopt `IO_WORKERS=8` for piece-queue runs if `aws-west2` wall time drops by `>=40 s` and `dispatch_commit + dispatch_claim` drops by `>=60%` with `0` claim/commit errors.
- **Abandon rule:** Halt on any ledger mismatch, `pieces_refused > 0`, `throttled > 3`, or run exceeding `10 min`.

## Stage 4: revision hooks before running

Revise this plan once more before submitting the first `--pick-only` proposal, incorporating two inputs currently in flight.

- **Sonnet's trimmed `n7-*` Block B (`n7-10`..`n7-14`):** Check whether lifting `cap` from `25` to `100` on the 3 Oracle nodes moves `B12.1.4` wall time at all. If `B12.1.4` stays flat around `400–500 s` at `cap=100`, that confirms Causes 2 and 3 dominate and prioritizes Stage 1 (`Flowline 2/4`) ahead of Stage 3 (`Flowline 4/4`).
- **Fast integer Astra walk (`verify_fast.py`):** If approved for the proof path before Stage 1 runs, re-measure `B12.1.4` with the fast walk enabled so Stage 1 and Stage 3 reflect the new search-to-check ratio.
- **Real `t=14` cell shape:** Once `e1prof-b14-1` finishes on `aws-east2`, pick one representative `t=13`/`t=14` cell (or 4-cell mixed slice) for a final confirmation run before any proof-path rollout.

## Command templates (not executed)

Every run starts with `--pick-only` to confirm placement and cost before queueing:

```bash
# Stage 1 example (plain worker, Flowline 1/4 + 2/4)
python3 cluster/ops/job.py start fl1-test-1 --t 12 --cells B12.1.4 --alone --kind benchmark --by Drew \
  --budget 1 --copy-results --pick-only \
  --set PISOT_TEST_SHARE_LONG_SEC=5 --set PISOT_TEST_SHARE_FANOUT=4 \
  --set PISOT_TEST_SHARE_LOW_WATER=16 --set PISOT_TEST_DECOUPLE_CHECK=1 \
  --set PISOT_TEST_CHECK_CHUNK_LINES=128 \
  --what "..." --learn "..." --series "..."
```
