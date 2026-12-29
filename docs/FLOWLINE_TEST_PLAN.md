# Flowline testing plan

This document is the revised staged test plan for the merged **Flowline** patch set (`#564`–`#567` and umbrella flag `#571`).\
It incorporates Sonnet's `n7-*` Block B results (`n7-10`–`n7-14` on three Oracle nodes, cell `B12.1.4`).

Nothing here counts toward the proof, and every stage needs a `--pick-only` proposal and Drew's approval before starting (`PROPOSE-FIRST`).

## What `n7-*` Block B changed

Block B (`n7-10`–`n7-14`, `B12.1.4` on `oci-e3-ad2`, `oci-s3-ad1`, and `oci-e5-ad1`) overturned our guess that Oracle `B12.1.4` was unpaced at `cap=25`.\
Three nodes sharing one `20 WCU/s` budget stayed heavily pacing-bound (`865–901 s` summed pacing, ~`295 s/node`).

| Runs | Setup | Wall (paced) |
|---|---|---|
| `n7-10` | No fan-out, `cap=25` | `671 s` (`865 s`) |
| `n7-11`, `n7-12` | Fan-out `4`, `cap=25` | `506`, `505 s` (`901`, `873 s`) |
| `n7-13`, `n7-14` | Fan-out `4`, `cap=100` | `408`, `455 s` (`43`, `67 s`) |

- **Fan-out helped even while paced:** Adding fan-out `4` cut `B12.1.4` by `165 s` (`671 → 505 s`, `-25%`) at `cap=25`.
- **Capacity cut another `50–97 s`:** Raising `cap=25→100` collapsed summed pacing to `43–67 s` (`~14–22 s/node`), yet `408–455 s` remained.
- **Version split on `n7-13` vs `n7-14`:** `n7-13` (`408 s`) ran `ed765fa` while `n7-14` (`455 s`) ran `84ffd3e` (Flowline merged off-by-default). In `n7-13`, one non-assembling node reported `"no result"`; the other two matched the ledger.
- **`aws-west2` note:** At `cap=25`, two tables helped `z` (`255 → 202, 202 s`) but hurt `a` (`241 → 264 s`), with only `2–10 s` pacing.
- **Priority shift:** Plain-worker tests with `PISOT_TEST_FLOWLINE_ENABLED=1` (`DECOUPLE_CHECK=1`, zero DynamoDB pacing) now come first against the `408–455 s` 3-node Oracle baseline.

## Goals and exit criteria

Each stage tests one clear question so weak settings are dropped early.

| Stage | Scope | Target |
|---|---|---|
| 1. Plain worker | `FLOWLINE_ENABLED=1` + chunk | `<=135 s` `A12.0.5`, `-35%` `B12.1.4` |
| 2. Biased splits | `SPLIT_BIAS_PCT` | `<40%` `<1 s` pieces, `-35%` WCU |
| 3. Pipelined I/O | `IO_WORKERS=8` | `-40 s` on `aws-west2` |
| 4. Multi-cell | Best settings | Confirm on `t=13` or `t=14` |

- **Proof safety:** All runs are test jobs (`--kind benchmark`), never proof jobs, and every answer must match the committed ledger (`report.md`).
- **One commit per stage:** Pin every run within a stage to one `main` commit (now past `#571`) so code drift cannot confound repeats like `n7-13` vs `n7-14`.
- **No repeats of settled arms:** Leave `--sub-timeout` at `120`. (The two-table setting `TABLE2` was removed after it measured slower.)

## Stage 1: plain proof worker (`FLOWLINE_ENABLED=1`, `CHECK_CHUNK_LINES`)

Tests whether the plain worker (`worker.py`, zero DynamoDB pacing) beats the `124 s` `cap=100` `A12.0.5` run and cuts the `408–455 s` `B12.1.4` tail via decoupled parallel survivor checking (`#565`).

| Arm | Key settings | Cells |
|---|---|---|
| `fl1-off` | `FLOWLINE_ENABLED=0`, `SHARE_LONG_SEC=10` | `A12.0.5`, `B12.1.4` |
| `fl1-64` | `FLOWLINE_ENABLED=1`, `CHUNK=64` | `B12.1.4`, `B12.1.3` |
| `fl1-256` | `FLOWLINE_ENABLED=1`, `CHUNK=256` | `A12.0.5`, `B12.1.4`, `B12.1.3` |

- **Default aligned:** `#565` defaults `PISOT_TEST_CHECK_CHUNK_LINES` to `256` (replacing the earlier `128` draft value).
- **Node and size:** One 32-vCPU node chosen by `--pick-only` (`--alone`, 2 repeats per arm, 1 warm-up = 15 runs, ~40–50 min, est. ~$0.45–$0.60).
- **Decision rule:** Keep `FLOWLINE_ENABLED=1` and the faster chunk size (`256` on a `<5%` tie) if `A12.0.5` hits `<=135 s` and `B12.1.4` drops `>=35%` vs `fl1-off`.
- **Abandon rule:** Stop any `A12.0.5` run past `6 min`, any `B12.1.4` run past `12 min`, or halt on any ledger mismatch.

## Stage 2: split bias (`PISOT_TEST_SPLIT_BIAS_PCT`)

Tests whether cutting skewed ranges at `25%` instead of `50%` cuts the ~`80%` sub-second piece tail and relieves `cap=25` pacing on both 1-node and 3-node piece queues.

| Arm | Settings | Mode |
|---|---|---|
| `fl2-plain-50` | `FLOWLINE_ENABLED=1`, `BIAS=50` | Plain (`--alone`) |
| `fl2-plain-25` | `FLOWLINE_ENABLED=1`, `BIAS=25` | Plain (`--alone`) |
| `fl2-pq-25` | `cap=25`, `BIAS=25` | Piece queue |

- **Full settings:** Use Stage 1's chunk winner in all arms; `fl2-pq-25` adds `PISOT_TEST_PIECE_QUEUE=dynamo`, `FANOUT=4`, `SHARE_SEC=10`.
- **Cells and size:** `A12.0.5` and `B12.1.4`, 2 repeats each on one 32-vCPU node near the table (12 runs, ~35–45 min, est. ~$0.40–$0.55, free `25` table).
- **Decision rule:** Adopt `BIAS=25` if `<1 s` pieces drop below `40%` and `units_written` drops `>=35%` without slowing plain wall time by `>10%`.
- **Abandon rule:** Stop any run past `2x` expected time (`6 min` on `A12.0.5`, `12 min` on `B12.1.4`) or if `throttled > 3`.

## Stage 3: pipelined remote dispatch (`IO_WORKERS=8`)

Tests whether concurrent I/O workers eliminate the serial RTT wait on `aws-west2` and improve multi-node `cap=100` scaling against `n7-13`/`n7-14`.

| Arm | Key settings | Nodes |
|---|---|---|
| `fl3-w2-io1` | `cap=100`, `IO_WORKERS=1` | `aws-west2` |
| `fl3-w2-io8` | `cap=100`, `IO_WORKERS=8` | `aws-west2` |
| `fl3-multi-io8` | `cap=100`, `IO_WORKERS=8` | 3 Oracle / mixed |

- **Cells and size:** `A12.0.5` on `aws-west2` (2 repeats each = 4 runs, ~12 min); `B12.1.4` on 3 nodes (2 runs, ~15 min). Est. ~$0.35–$0.60 plus ~$0.04 for temporary `100` capacity.
- **What to read:** `dispatch_commit_sec`, `dispatch_claim_sec`, `compute_sec`, `commits_pipelined`, `paced_sec`, and `wall_sec`.
- **Decision rule:** Adopt `IO_WORKERS=8` if `aws-west2` wall time drops `>=40 s` and `dispatch_commit + dispatch_claim` drops `>=60%` with `0` claim/commit errors.
- **Abandon rule:** Halt on any ledger mismatch, `pieces_refused > 0`, `throttled > 3`, or run past `10 min`.

## Stage 4: before proof-path rollout

Run one final check on a real `t=13` or `t=14` cell (and re-measure `B12.1.4` if `verify_fast.py` is enabled on the proof path first) before changing any proof default.

```bash
# Stage 1 preview (--pick-only writes and starts nothing)
python3 cluster/ops/job.py start fl1-256 --t 12 --cells B12.1.4,B12.1.3 --alone \
  --kind benchmark --by Drew --budget 1 --copy-results --pick-only \
  --set PISOT_TEST_FLOWLINE_ENABLED=1 --set PISOT_TEST_CHECK_CHUNK_LINES=256 \
  --what "Measure Flowline defaults with chunk size 256 on check-bound B cells" \
  --learn "Whether decoupled parallel checking beats n7-13/14 (408-455 s) without DynamoDB" \
  --series "Flowline Stage 1"
```
