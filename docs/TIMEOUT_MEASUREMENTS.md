# Subtask timeout and worker count: measurements

**Keep the 120 s subtask timeout and one worker per vCPU.**\
Neither had been measured when it was chosen.\
Data from a production node now supports both.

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

- **Other timeout values** were not run side by side.\
  The conclusion comes from what the 120 s runs spent.
- **More than 32 workers**, and other machine types.
- **Worker counts at equal depth:** the comparison uses one run whose busy-core count fell over time, so position within a cell may affect it.
- **Work lost without a drain**, such as a crash.
