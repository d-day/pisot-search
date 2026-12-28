# Flowline tuning campaign

This document separates the **Flowline** settings that have sensible defaults (`PISOT_TEST_FLOWLINE_ENABLED=1`, merged in `#571`) from the two settings that need measurement.\
It incorporates Sonnet's `n7-*` Block B results (`n7-10`–`n7-14` on three Oracle nodes, `B12.1.4`).

Nothing here counts toward the proof, and no cloud run starts without a `--pick-only` proposal and Drew's approval (`PROPOSE-FIRST`).

> **Approval (2026-12-28):** Drew approved **Flowline** and all associated technology on the proof path.> See [`docs/FLOWLINE_ANALYSIS.md`](FLOWLINE_ANALYSIS.md#proof-path-approval-2026-12-28) for exact scope and remaining separate `PROOF-PATH` gates.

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

- **Chunk-size aligned:** Both `#565` and the revised `#569` use `256` as the default (testing `64` vs `256` directly).
- **Zero-DynamoDB defaults:** `SHARE_FANOUT=4` and `SHARE_LOW_WATER=workers//2` run purely in memory with no write-unit cost.
- **Binary toggles:** `DECOUPLE_CHECK` and `INIT_E2_GEO` are on/off switches (`INIT_E2_GEO` starts at `max(8, e2max // 32)` with `2x` doubling).

## Umbrella flag contract (`PISOT_TEST_FLOWLINE_ENABLED`)

Setting `--set PISOT_TEST_FLOWLINE_ENABLED=1` turns on the five non-sweep defaults in `cluster/node/run.sh` for speculative test runs only.\
Proof jobs ignore it and `cluster/jobs.py` refuses it on proof work.

- **What it sets (when unset):** `PISOT_SHARE_LONG_SEC=5`, `PISOT_SHARE_FANOUT=4`, `PISOT_SHARE_LOW_WATER=clamp(workers//2, 1, 128)`, `PISOT_DECOUPLE_CHECK=1`, `PISOT_INIT_E2_GEO=1`, and `PISOT_TEST_PIECE_QUEUE_IO_WORKERS=8` (only when `PISOT_TEST_PIECE_QUEUE=dynamo`).
- **What it leaves untouched:** `PISOT_TEST_CHECK_CHUNK_LINES` and `PISOT_TEST_SPLIT_BIAS_PCT`, so both stay explicit campaign variables.
- **Overrides win:** Any explicit `PISOT_TEST_*` setting replaces its umbrella default.

## `n7-*` Block B anchor (`B12.1.4`, 3 Oracle nodes)

Sonnet's Block B showed 3-node piece queues at `cap=25` were heavily pacing-bound (`865–901 s` summed, ~`295 s/node`).\
Raising `cap=100` cut wall time to `408 s` (`n7-13`, `ed765fa`, `43 s` paced) and `455 s` (`n7-14`, `84ffd3e`, `67 s` paced), compared with `505–506 s` at `cap=25` with fan-out `4` and `671 s` without fan-out.

- **What this prioritizes:** Phase A (`CHECK_CHUNK_LINES` on the plain worker, zero pacing) runs **first** against that `408–455 s` baseline.
- **Pin commit per phase:** `n7-13` and `n7-14` spanned `ed765fa` vs `84ffd3e` (`47 s` apart vs `±20 s` noise); keep every run in a phase on one `main` commit.

## Campaign plan

Run these three short phases sequentially so each phase locks in one decision before the next starts.\
Keep `--sub-timeout 120` and `TABLE2=0`.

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

- **Cells and size:** `A12.0.5` and `B12.1.4` with Phase A's chunk winner, 2 repeats each on one 32-vCPU node near the table (12 runs, ~35–45 min, est. ~$0.40–$0.55, free `25/25` table).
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
- **Size and cost:** `A12.0.5` only, 2 repeats per arm (8 runs, ~20–25 min, est. ~$0.25–$0.40 plus ~$0.04 for temporary `100/100` capacity).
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
