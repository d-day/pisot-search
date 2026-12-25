# Subtask timeout and worker count: measurements

Production shadow-ledger data supports keeping the **120 s subtask timeout** and **one worker per vCPU**.\
Neither default had been measured when originally chosen; both are now backed by 682 core-hours of `t=13` runs.

## Dataset

Measurements come from `aws-east2` (`c7i.8xlarge`, 32 vCPUs) during `2026-12-20..22`.\
Reproduce with `python3 analysis/subtask_timing.py shadow_ledger.jsonl`.

| Field | Value |
| :--- | :--- |
| Source | `aws-east2` shadow ledger (`c7i.8xlarge`, 32 vCPUs) |
| Sample size | 46,212 subtask attempts, 682 core-hours (nearly all `t=13`) |
| Settings | `--sub-timeout 120`, 32 workers, window `5` |

## Findings by setting

Each default was checked against observed overhead, stop losses, and per-core scaling.

| Setting | Measured result | Conclusion |
| :--- | :--- | :--- |
| 120 s timeout | 0 attempts killed or split; `enum_q` checkpoints at 110 s (90% of core time); dispatch/checkpoint overhead is `0.04%`. Across 18 stops with 30 s drain, mean whole-node loss was 58 s (`1.3%` of core time). | Keep 120 s; signaling `enum_q` to checkpoint on stop removes the `1.3%` loss directly without extra piece overhead. |
| Window `5` | Idle cores dropped from `38%` (10.9 h run before `PR #58` deeper splitting) to `1–5%` on full runs (even with 3 active cells). | Consistent with split depth 6 working well (observational, not controlled). |

### Worker count scaling (attempts `>= 100 s`, M nodes/s)

Per-process speed dips as concurrency rises, but aggregate node throughput still climbs all the way to 32 workers.

| Running workers | `A13 δ1 L6` (each) | `A13 δ1 L6` (total) | `B13 δ0 L5` (each) | `B13 δ0 L5` (total) |
| :--- | :--- | :--- | :--- | :--- |
| `13–16` | `0.200` | `2.95` | `0.242` | `3.59` |
| `21–24` | `0.159` | `3.54` | `0.198` | `4.45` |
| `29–32` | `0.136` | `4.23` | `0.172` | `5.42` |

## Not tested

These gaps were not measured in this dataset.

| Untested variable | Note |
| :--- | :--- |
| Alternative timeouts | No side-by-side run with shorter/longer `--sub-timeout` values. |
| Hardware & scale | No runs above 32 workers or on other instance families. |
| Equal-depth concurrency | Busy-core count fell over time within one run, so cell position may confound scaling. |
| Abrupt crashes | Work lost without a drain was not measured. |
