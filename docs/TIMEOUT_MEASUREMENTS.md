# Subtask timeout and worker count: measurements

**120 s and one worker per vCPU are untested defaults, not verdicts.**\
Neither had been measured when it was chosen.\
One production node's data shows both cost little there; it does not show either is best.

## Data

- **Source:** the shadow ledger of `aws-east2` (c7i.8xlarge, 32 vCPUs), 2026-12-20 to 2026-12-22.
- **Size:** 46,212 subtask attempts, 682 core-hours, nearly all t=13.
- **Settings:** `--sub-timeout 120`, 32 workers, window 5.
- **Reproduce:** `python3 analysis/subtask_timing.py shadow_ledger.jsonl`

## The 120 s timeout

- **No timeout waste:** no attempt was killed or split.\
  `enum_q` saves its cursor at 110 s and the rest is re-queued.\
  Those attempts hold 90% of core time.
- **Low overhead:** hand-out, result and checkpoint take 0.04% of core time, so a longer timeout has almost nothing to gain.
- **Stops are the real cost:** a 30 s drain is shorter than a 110 s subtask, so work was thrown away.\
  Over 18 stops the mean loss was 58 s of the whole node, about 1.3% of core time in total.

A shorter timeout could recover at most about that 1.3%, less the cost of more pieces.\
Asking `enum_q` to save its place on a stop removes the same loss directly.

## What the queue profile added

These numbers are from `qs-1` to `qs-7` (2026-12-27), on `t=12` cells with idle cores at the end ([QUEUE_REVIEW_FABLE.md](QUEUE_REVIEW_FABLE.md)).

| Cell | Timer | Wall |
|---|---|---|
| `A12.0.5` | 120 s | 348 s, 308 s |
| `A12.0.5` | 30 s | 276 s, 256 s |
| `B12.1.4` | 120 s | 560 s, 536 s |
| `B12.1.4` | 30 s and share-long | 463 s, 430 s |

- **The timer sets a chain.** When cores are idle, the leftover search is handed out one timer-long slice at a time, so a shorter timer shortened the wall.
- **Sizes differ.** The 1.3% above is lost work on stops; this is wall time at the end of a cell. They are different costs.
- **Limits.** One value tried (30 s), once per node, on two cells; the `B12.1.4` row also changed share-long, so it is not a timer-only test. No curve and no best value.

## Workers

Total speed still rises up to 32 running, though each process slows down.\
Values are M nodes/s, for attempts of at least 100 s.

| Running | A13 δ1 L6, each | A13 δ1 L6, total | B13 δ0 L5, each | B13 δ0 L5, total |
|---|---|---|---|---|
| 13–16 | 0.200 | 2.95 | 0.242 | 3.59 |
| 21–24 | 0.159 | 3.54 | 0.198 | 4.45 |
| 29–32 | 0.136 | 4.23 | 0.172 | 5.42 |

## Window

- **Before deeper splitting (PR #58):** a 10.9 h run with window 5 left 38% of its cores idle as it ran down to one or two cells.
- **After:** full-length runs were 1–5% idle, even with three cells active.

This fits split depth 6 working as intended, but it is not a controlled test.

## Not tested

- **Other timeout values** were not run side by side, except 30 s above, on `t=12` cells.\
  The 120 s data comes from what one production node spent.
- **More than 32 workers**, and other machine types.
- **Worker counts at equal depth:** the comparison uses one run whose busy-core count fell over time, so position within a cell may affect it.
- **Work lost without a drain**, such as a crash.
