# Flowline tuning campaign

This document separates the **Flowline** settings that have sensible defaults from the two settings that need measurement.\
It pairs with `PISOT_TEST_FLOWLINE_ENABLED=1` (umbrella flag for test runs only) and focuses cloud time on the real unknowns.

Nothing here counts toward the proof, and no cloud run starts without a `--pick-only` proposal and Drew's approval (`PROPOSE-FIRST`).

## Defaults versus tuning

All seven settings introduced across **Flowline** `#564`–`#567` default to off (`main` behavior).\
When enabled, five have stable starting values and only two depend strongly on cell shape and check cost.

| Setting | Default | Action |
|---|---|---|
| `SHARE_FANOUT` | `0` | Umbrella (`4`) |
| `SHARE_LOW_WATER` | `0` | Umbrella (`workers/2`) |
| `DECOUPLE_CHECK` | `0` | Umbrella (`1`) |
| `INIT_E2_GEO` | `0` | Umbrella (`1`) |
| `IO_WORKERS` | `1` | Umbrella (`8`) |
| `CHECK_CHUNK_LINES` | `256` | **Measure** (`64` vs `256`) |
| `SPLIT_BIAS_PCT` | `50` | **Measure** (`25` vs `50`) |

- **Code default mismatch to align:** `worker.py` in `#565` defaults `PISOT_TEST_CHECK_CHUNK_LINES` to `256`, while the draft plan in `#569` sets `CHUNK=128`. This campaign measures `64` vs `256` directly.
- **Zero-DynamoDB defaults:** `SHARE_FANOUT=4` and `SHARE_LOW_WATER=workers//2` run purely in memory with no write-unit cost, so sweeps across `2`–`8` are not worth cloud time.
- **Binary toggles:** `DECOUPLE_CHECK` and `INIT_E2_GEO` are on/off switches; `INIT_E2_GEO` uses fixed width `max(8, e2max // 32)` with `2x` doubling in `q_search.py`.

## Umbrella flag contract (`PISOT_TEST_FLOWLINE_ENABLED`)

Setting `--set PISOT_TEST_FLOWLINE_ENABLED=1` turns on the five non-sweep defaults in `cluster/node/run.sh` for speculative test runs only.\
Proof jobs ignore it and `cluster/jobs.py` refuses it on proof work.

- **What it sets (when unset):** `PISOT_SHARE_LONG_SEC=5`, `PISOT_SHARE_FANOUT=4`, `PISOT_SHARE_LOW_WATER=clamp(workers//2, 1, 128)`, `PISOT_DECOUPLE_CHECK=1`, `PISOT_INIT_E2_GEO=1`, and `PISOT_TEST_PIECE_QUEUE_IO_WORKERS=8` (only when `PISOT_TEST_PIECE_QUEUE=dynamo`).
- **What it leaves untouched:** `PISOT_TEST_CHECK_CHUNK_LINES` and `PISOT_TEST_SPLIT_BIAS_PCT`, so both stay explicit campaign variables.
- **Overrides win:** Any explicit `PISOT_TEST_*` setting replaces its umbrella default (for example, `PISOT_TEST_FLOWLINE_ENABLED=1` plus `PISOT_TEST_PIECE_QUEUE_IO_WORKERS=4`).
- **Diagnostics:** `run.sh` logs one `flowline enabled: ...` line at startup showing the effective value of every knob.

## Campaign plan

Run these three short phases sequentially so each phase locks in one decision before the next starts.\
Pin every run in a phase to one merged `main` commit and keep `--sub-timeout 120` and `TABLE2=0`.

### Phase A: survivor check chunk size (`PISOT_TEST_CHECK_CHUNK_LINES`)

Tests the trade-off between multiprocessing dispatch overhead (too small) and single-core tail stragglers on slow `B` survivors (too large).

| Arm | Settings | Cells |
|---|---|---|
| `fl-chk-off` | `FLOWLINE_ENABLED=0` | `B12.1.4`, `B12.1.3` |
| `fl-chk-64` | `FLOWLINE_ENABLED=1`, `CHUNK=64` | `B12.1.4`, `B12.1.3` |
| `fl-chk-256` | `FLOWLINE_ENABLED=1`, `CHUNK=256` | `B12.1.4`, `B12.1.3` |

- **Placement and size:** One 32-vCPU node chosen by `--pick-only` (`--alone`, 2 repeats per arm, 1 warm-up = 13 runs, ~30–40 min, est. ~$0.35–$0.50).
- **Decision rule:** Keep the faster chunk size if it cuts `B12.1.4` wall time by `>=35%` over `fl-chk-off`; prefer `256` on a tie (`<5%` gap) for lower IPC overhead.
- **Interaction note:** If `verify_fast.py` is enabled on the proof path before Phase A runs, run one extra pair with the fast walk active because faster per-line checks push the optimum higher.
- **Abandon rule:** Stop any run past `12 min` or halt immediately on any ledger mismatch.

### Phase B: split bias (`PISOT_TEST_SPLIT_BIAS_PCT`)

Tests whether cutting skewed intervals at `25%` instead of `50%` cuts the ~`80%` sub-second piece tail without hurting balanced cells.

| Arm | Settings | Mode |
|---|---|---|
| `fl-bias-50` | `FLOWLINE_ENABLED=1`, `BIAS=50` | Plain |
| `fl-bias-25` | `FLOWLINE_ENABLED=1`, `BIAS=25` | Plain |
| `fl-pq-25` | `cap=25`, `BIAS=25` | Piece queue |

- **Cells and size:** `A12.0.5` and `B12.1.4` with Phase A's chunk winner, 2 repeats each on one 32-vCPU node near the table (12 runs, ~35–45 min, est. ~$0.40–$0.55, free `25/25` table).
- **What to read:** Wall time, total pieces, share of pieces `<1 s`, `units_written`, and `paced_sec`.
- **Decision rule:** Adopt `BIAS=25` if `<1 s` pieces drop below `40%` and `units_written` drops by `>=35%` without slowing plain-worker wall time by more than `10%`.
- **Abandon rule:** Stop any `A12.0.5` run past `6 min`, any `B12.1.4` run past `12 min`, or if `throttled > 3`.

### Phase C: umbrella check and remote I/O (`PISOT_TEST_PIECE_QUEUE_IO_WORKERS`)

Confirms the combined umbrella default end-to-end on search-bound `A12.0.5` and verifies concurrent I/O removes cross-country RTT wait on `aws-west2`.

| Arm | Settings | Node |
|---|---|---|
| `fl-a-off` | `FLOWLINE_ENABLED=0` | East / Oracle |
| `fl-a-on` | `FLOWLINE_ENABLED=1` | East / Oracle |
| `fl-w2-io1` | `cap=100`, `IO_WORKERS=1` | `aws-west2` |
| `fl-w2-io8` | `cap=100`, `IO_WORKERS=8` | `aws-west2` |

- **Optional spot check:** Add `IO_WORKERS=4` only if `io8` cuts `dispatch_commit + dispatch_claim` by `<60%` or triggers retries.
- **Size and cost:** `A12.0.5` only, 2 repeats per arm (8 runs, ~20–25 min, est. ~$0.25–$0.40 plus ~$0.04 for temporary `100/100` capacity).
- **Decision rule:** Promote `FLOWLINE_ENABLED=1` to proof-path review if `fl-a-on` reaches `<=135 s` on `A12.0.5` and `fl-w2-io8` cuts `aws-west2` wall time by `>=40 s` with `0` claim/commit errors.
- **Abandon rule:** Halt on any ledger mismatch, `pieces_refused > 0`, `throttled > 3`, or run past `10 min`.

## Revision hook and commands

Revise Phase A priority once Sonnet's trimmed `n7-10`..`n7-14` Block B results finish.\
If `B12.1.4` stays flat at `cap=100`, run Phase A immediately before Phase C.

```bash
# Phase A preview (--pick-only writes and starts nothing)
python3 cluster/ops/job.py start fl-chk-256 --t 12 --cells B12.1.4,B12.1.3 --alone \
  --kind benchmark --by Drew --budget 1 --copy-results --pick-only \
  --set PISOT_TEST_FLOWLINE_ENABLED=1 --set PISOT_TEST_CHECK_CHUNK_LINES=256 \
  --what "Measure chunk size 256 with Flowline umbrella defaults" \
  --learn "Whether 256 beats 64 and baseline on check-bound B cells" \
  --series "Flowline tuning campaign Phase A"
```
