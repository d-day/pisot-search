# Flowline tuning campaign

This document separates the **Flowline** settings that have sensible defaults (`PISOT_TEST_FLOWLINE_ENABLED=1`, merged in `#571`) from the two settings that need measurement.\
It incorporates Sonnet's `n7-*` Block B results (`n7-10`–`n7-14` on three Oracle nodes, `B12.1.4`).

Nothing here counts toward the proof, and no cloud run starts without a `--pick-only` proposal and Drew's approval (`PROPOSE-FIRST`).

> **Approval (2026-12-28):** Drew approved **Flowline** and all associated technology on the proof path. See [`docs/FLOWLINE_ANALYSIS.md`](FLOWLINE_ANALYSIS.md#proof-path-approval-2026-12-28) for exact scope. **Flowline and DynamoDB (`PISOT_TEST_PIECE_QUEUE=dynamo`) are separate approvals**; both remain gated to `--test-run` until formal `PROOF-PATH` sign-off after the 4-cell `t=13` scale test.

## What Flowline helps (and what it does not)

- **Multi-node speedup:** on 3 AWS nodes (`fw9-aws3`, `A12.1.4`/`B12.0.4`/`B12.1.4`, cap `100`), Flowline cut wall time from `366.8 s` to `203.2 s` (`1.81x`, `-44.6%`), WCU `-30.5%`, and RCU `-64.8%`.
- **Single-node baseline:** Flowline is designed for multi-node sharing; single-node `fw2-t12-win-gcs` looked slow only because `DECOUPLE_CHECK=1` starved `pending_checks` (`#585`), not from node bloat (`<= +0.0001%`).

## Defaults versus tuning

All Flowline settings default to off (`main` behavior). When `PISOT_TEST_FLOWLINE_ENABLED=1` is set on a test job, `cluster/node/run.sh` applies these actual defaults (overridden by any explicit `PISOT_TEST_*` setting):

| Setting | Default | Umbrella (`FLOWLINE_ENABLED=1`) |
|---|---|---|
| `PISOT_SHARE_LOW_WATER` | `0` | `0` |
| `PISOT_TEST_PIECE_QUEUE_SHARE_SEC` | `10` | `5` |
| `PISOT_TEST_PIECE_QUEUE_FANOUT` | `0` | `4` |
| `PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH` | `99` | `4` |
| `PISOT_TEST_PIECE_QUEUE_IO_WORKERS` | `1` | `4` (at cap `>=100`, else `1`) |
| `PISOT_TEST_PIECE_QUEUE_BURST_SEC` | `2` | `60` (at cap `>=100`) |

- **No-ops in DynamoDB mode:** `DECOUPLE_CHECK`, `CHECK_CHUNK_LINES`, `SHARE_LONG_SEC`, `SHARE_FANOUT`, `SHARE_LOW_WATER`, and `PISOT_TEST_WINDOW` do nothing under `PISOT_TEST_PIECE_QUEUE=dynamo`.
- **Overridden in DynamoDB mode:** `PISOT_TEST_SPLIT_DEPTH` is replaced by `PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH`.

## Measured results (`A12.1.4`, `B12.0.4`, `B12.1.4`)

| Run | Wall time | Notes |
|---|---|---|
| `fw4-mc-ctrl` (OFF, 3 clouds) | `445.5 s` | `16,801` WCU, `9,343` RCU |
| `fw9-aws3-ctrl` (OFF, 3 AWS) | `366.8 s` | `17,266` WCU, `15,279` RCU |
| `fw9-aws3-on` (ON, 3 AWS) | **`203.2 s`** | `1.81x`, `11,997` WCU, `5,378` RCU |
| `pq-crashover-1` (2 OCI, cap `25`) | `20m 42s` | `PASS`, `20,685` surv, `14` stolen, `1` healed, `$0.089` |

## `n7-*` Block B anchor (`B12.1.4`, 3 Oracle nodes)

Sonnet's Block B showed 3-node piece queues at `cap=25` were heavily pacing-bound (`865–901 s` summed, ~`295 s/node`).\
Raising `cap=100` cut wall time to `408 s` (`n7-13`, `ed765fa`, `43 s` paced) and `455 s` (`n7-14`, `84ffd3e`, `67 s` paced), compared with `505–506 s` at `cap=25` with fan-out `4` and `671 s` without fan-out.

- **What this prioritizes:** Phase A (`CHECK_CHUNK_LINES` on the plain worker, zero pacing) runs **first** against that `408–455 s` baseline.
- **Pin commit per phase:** `n7-13` and `n7-14` spanned `ed765fa` vs `84ffd3e` (`47 s` apart vs `±20 s` noise); keep every run in a phase on one `main` commit.

## Campaign plan

Run these three short phases sequentially so each phase locks in one decision before the next starts.\
Keep `--sub-timeout 120`. (The two-table setting `TABLE2` was removed.)

### Phase A (run first): survivor check chunk size (`PISOT_TEST_CHECK_CHUNK_LINES`)

Tests multiprocessing dispatch overhead (too small) versus single-core tail stragglers on slow `B` survivors (too large).

| Arm | Settings | Cells |
|---|---|---|
| `fl-chk-off` | `FLOWLINE_ENABLED=0` | `B12.1.4`, `B12.1.3` |
| `fl-chk-64` | `FLOWLINE_ENABLED=1`, `CHUNK=64` | `B12.1.4`, `B12.1.3` |
| `fl-chk-256` | `FLOWLINE_ENABLED=1`, `CHUNK=256` | `B12.1.4`, `B12.1.3` |

- **Placement and size:** One 32-vCPU node chosen by `--pick-only` (`--alone`, 2 repeats per arm, 1 warm-up = 13 runs, ~30–40 min, est. ~$0.35–$0.50).
- **Decision rule:** Keep the faster chunk size if it cuts `B12.1.4` wall time by `>=35%` over `fl-chk-off`; prefer `256` on a tie (`<5%` gap).
- **Interaction note:** If `verify_fast.py` is enabled on the proof path first, add one extra pair with the fast walk active.
- **Abandon rule:** Stop any run past `12 min` or halt immediately on any ledger mismatch.

### Phase B: split bias (`PISOT_TEST_SPLIT_BIAS_PCT`)

Tests whether cutting skewed intervals at `25%` instead of `50%` cuts the ~`80%` sub-second piece tail and reduces `cap=25` pacing.

| Arm | Settings | Mode |
|---|---|---|
| `fl-bias-50` | `FLOWLINE_ENABLED=1`, `BIAS=50` | Plain |
| `fl-bias-25` | `FLOWLINE_ENABLED=1`, `BIAS=25` | Plain |
| `fl-pq-25` | `cap=25`, `BIAS=25` | Piece queue |

- **Cells and size:** `A12.0.5` and `B12.1.4` with Phase A's chunk winner, 2 repeats each on one 32-vCPU node near the table (12 runs, ~35–45 min, est. ~$0.40–$0.55, free `25` table).
- **Decision rule:** Adopt `BIAS=25` if `<1 s` pieces drop below `40%` and `units_written` drops `>=35%` without slowing plain-worker wall time by `>10%`.
- **Abandon rule:** Stop any `A12.0.5` run past `6 min`, any `B12.1.4` run past `12 min`, or if `throttled > 3`.

### Phase C: umbrella check and remote I/O (`PISOT_TEST_PIECE_QUEUE_IO_WORKERS`)

Confirms `FLOWLINE_ENABLED=1` end-to-end on `A12.0.5` and verifies concurrent I/O removes cross-country RTT wait on `aws-west2`.

| Arm | Settings | Node |
|---|---|---|
| `fl-a-off` | `FLOWLINE_ENABLED=0` | East / Oracle |
| `fl-a-on` | `FLOWLINE_ENABLED=1` | East / Oracle |
| `fl-w2-io1` | `cap=100`, `IO_WORKERS=1` | `aws-west2` |
| `fl-w2-io8` | `cap=100`, `IO_WORKERS=8` | `aws-west2` |

- **Optional spot check:** Add `IO_WORKERS=4` only if `io8` cuts `dispatch_commit + dispatch_claim` by `<60%` or triggers retries.
- **Size and cost:** `A12.0.5` only, 2 repeats per arm (8 runs, ~20–25 min, est. ~$0.25–$0.40 plus ~$0.04 for temporary `100` capacity).
- **Decision rule:** Promote `FLOWLINE_ENABLED=1` to proof-path review if `fl-a-on` reaches `<=135 s` on `A12.0.5` and `fl-w2-io8` cuts `aws-west2` wall time by `>=40 s` with `0` claim/commit errors.
- **Abandon rule:** Halt on any ledger mismatch, `pieces_refused > 0`, `throttled > 3`, or run past `10 min`.

```bash
# Phase A preview (--pick-only writes and starts nothing)
python3 cluster/ops/job.py start fl-chk-256 --t 12 --cells B12.1.4,B12.1.3 --alone \
  --kind benchmark --by Drew --budget 1 --copy-results --pick-only \
  --set PISOT_TEST_FLOWLINE_ENABLED=1 --set PISOT_TEST_CHECK_CHUNK_LINES=256 \
  --what "Measure chunk size 256 with Flowline umbrella defaults" \
  --learn "Whether 256 beats 64 and baseline against n7-13/14 (408-455 s)" \
  --series "Flowline tuning campaign Phase A"
```
