# Readiness run: three nodes, one job, real trouble

This drill tests three nodes sharing one job under deliberate preemption, clean stop/resume, and an abrupt crash before moving production to `t=14`.\
Run from WSL after getting Drew's proposal approval ([`AGENTS.md`](../AGENTS.md)); it uses the shared S3 test queue (`test.sh --shared`), never a proof queue.

> **Status (`2026-12-23`):** no readiness run has completed yet, and parts of this page may be stale.\
> Five early attempts (`ready-quick-1`..`-4`, `ready-two-1`) failed before generating a report (lessons below), and [`docs/JOBS.md`](JOBS.md) has evolved since; verify node states before running.

```bash
cd cluster/ops
python3 readiness.py --nodes gcs-cent1,aws-east1,aws-east2 --t 12 --run-id ready-1 --dry-run
python3 readiness.py --nodes gcs-cent1,aws-east1,aws-east2 --t 12 --run-id ready-1
```

## Scenario and node roles

Three machines share one job while `readiness.py` injects faults on a schedule (`--preempt-at`, `--preempt-for`, `--stop-at`, `--crash-at` in minutes).\
Once all cells finish, the crashed node boots to upload logs, `test.sh` copies results to `~/pisot-test-runs/<run-id>/<node>/`, all three power off, and `analysis/readiness_report.py` writes `report.md`.

| Node | Role | Injected events |
| :--- | :--- | :--- |
| 1st | Steady | Runs uninterrupted from start to finish. |
| 2nd | Preempted + stopped | At 10 min: OS poweroff (simulating Spot reclaim with drain), back 5 min later; at 30 min: `test.sh end` clean stop, resumed 2 min later. |
| 3rd | Crashed | At 20 min: immediate poweroff (no drain, no lease release); stays off so peers steal its cells after lease expiry. |

## Settings under test

Nodes run with their production `t=14` defaults so the report measures real behaviour under stress.

| Setting | Default | Basis | Measured by run |
| :--- | :--- | :--- | :--- |
| Workers | 1 per core | 32 beat 24 by 20% and 16 by 37% ([`docs/TIMEOUT_MEASUREMENTS.md`](TIMEOUT_MEASUREMENTS.md), Dec 22) | Busy share per node |
| Window | 5 cells | 3 left 38% idle; 5 and 8 `< 10%` | Busy share per node |
| Split timer | 120 s | 60 s beat once by 3% (unrepeated) | Pieces and timeouts |
| Drain | 30 s (preempt), 180 s (`test.sh end`) | Survivor checks pause too (`PR #147`: 4 stops took 1.6–3.2 s, 0 lost) | Drain time and work lost |
| Lease TTL | 30 min | Unmeasured crash wait | Time until cell takeover |
| Checkpoint sync | Periodic + clean stop | Earlier 2-node run saw 1 node never upload | Uploads and downloads |
| Piece sharing | Off | Cut fixed job 872 → 550 s (`PR #136`); few % on full runs | Not tested (off) |
| Survivor budget | 1M nodes | [`docs/SURVIVOR_BUDGETS.md`](SURVIVOR_BUDGETS.md) | Survivors sent to recheck |

## Pass criteria (`report.md`)

The report passes only when all four checks succeed; it also prints diagnostic busy shares, claims/takeovers, checkpoint transfers, and duplicate-done cells.

| Check | Requirement |
| :--- | :--- |
| Answers | Every cell finishes and matches committed ledger (`analysis/check_test_run.py`); duplicate completions must agree. |
| Verdicts | Zero `ERROR` verdicts; undecided survivors counted for recheck; any `FOUND` flagged immediately. |
| Stops & preemption | Clean drains with 0 abandoned pieces; logs drain time, saved/lost work, and restart latency. |
| Crash recovery | Every crashed-node cell reclaimed within `lease + 10 min`. |

## Workload, limits, and short mechanics check

Pick work at `t <= 13` (so the ledger can verify answers) lasting at least 1 hour.\
Add `t=13` `--cells` on top of `t=12` for three 32-core nodes (`--budget`, default `$4`, caps each node).

Limits: crash syncs disk before poweroff (no torn writes), crashed node stays parked (script restarts it, not watchdog), and crash node must be a cloud VM (not `local-pc`).

### Fast mechanics drill (`t >= 11`)

Shorten lease and timings to test mechanics only (`t=10` finished in 2.5 min before crash, which `report.md` now fails; 2 nodes also work via `--nodes steady,other` with `--crash-at > --stop-at + 2`).

`--lease-ttl` passes `PISOT_TEST_LEASE_TTL` (proof runs always use `1800 s`) and sets report wait limit to `min(3*lease, lease + 10 min)`; this proves sharing/drain/takeover mechanics, not 30-min lease sizing or speed.

```bash
python3 cluster/ops/readiness.py --nodes steady,preempted,crashed --t 11 --run-id ready-quick-N \
    --lease-ttl 60 --preempt-at 2 --preempt-for 1 --crash-at 4 --stop-at 12 --budget 1 --keep 45
```

## Lessons from early attempts (`ready-quick-1..4`, `ready-two-1`)

| Finding | Action |
| :--- | :--- |
| Ledger core-hours ~4× too high | Size work from measured current-code runs (`t=10` listed 17 core-h, ran in 2.5 min on 3×32 cores). |
| AWS Spot state lag | Poweroff takes ~6 min to confirm; immediate restart hits `IncorrectSpotRequestState` (`node_start` now retries up to 5 min). |
| Busy/job-mode nodes | `test.sh start` refuses nodes with `PISOT_JOBS` or an active test run; check state first and never touch another run's node. |
| Failed step still collects | Failures log, collect, power off, and exit non-zero; set `--keep` (default 90 min) longer than run duration. |
| Detach driver from agent | Launch detached (`Start-Process wsl.exe -WindowStyle Hidden` running a `.sh` script) so an agent restart does not kill the driver and strand nodes on. |
