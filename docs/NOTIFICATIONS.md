# Phone notifications (ntfy)

Nodes send push notices through [ntfy.sh](https://ntfy.sh). This page lists every notice, what changed in the review of 2026-12-21, and ideas for more.

## The policy

Notices go out only for these five kinds of event (docs/CONTROL_SUMMARY.md §C):

1. **Startup benchmark:** the node started, with its measured speed.
2. **Valid Pisot found:** urgent.
3. **Job done.**
4. **Watchdog or budget failure.**
5. **Shard imbalance.**

The operator later added: the out-of-work notice, spot interruption, fleet finished, powered off, code updated and disk nearly full.

## Format

- **Title:** `<node>: <short text>`. `<node>` is `PISOT_NODE_NAME`, the cluster name, which includes the region (for example `aws-east2`). Without it the hostname is used.
- **Body:** short lines, because phone notifications wrap past about 28 characters.
- **Topic:** `PISOT_NTFY_TOPIC` in `/etc/pisot/node.env`. `NTFY_TOPIC` is accepted for older scripts.
- **No default topic.** With neither variable set, nothing is sent. All node senders use `muse-resume/pipeline/pisot_ntfy.py`.

## What a node sends now

| Event | Title (after `<node>: `) | Priority | Sent by |
|---|---|---|---|
| 1. Started, with benchmark | `started` | default | `run.sh`, once per boot and configuration |
| 2. Valid Pisot in a result | `!!! VALID PISOT FOUND (n) !!!` | urgent | `watch_status.py` |
| 2. Valid Pisot on recheck | `PISOT FOUND (recheck)` | urgent | `recertify.py` |
| 3. Job done, powering off | `job done, off in 30m` | default | `wind_down.py` |
| 3. Job done, staying up | `job done` | default | `run.sh` (`PISOT_POWEROFF_WHEN_DONE=0`) |
| 3. Whole fleet finished | `FLEET DONE, off in 30m` | high | `run.sh` via `wind_down.py`, first node only |
| 4. Budget 50% and 80% | `budget 50%`, `budget 80%` | default | `gcp_budget_guard.py`, once per budget value |
| 4. Budget cap (95%) | `budget cap, off now` | high | `gcp_budget_guard.py` |
| 4. Worker crashed | `worker crashed` | high | `run.sh`, at most every 30 min |
| 4. Crash loop | `crash loop, off in 30m` | default | `run.sh` via `wind_down.py` |
| 4. Task quarantined | `task quarantined` | high | `worker.py` |
| 4. Idle backstop | `idle backstop, off now` | high | `gcp_budget_guard.py` |
| 4. Spot interruption | `spot interruption` | high | `node_watch.py` |
| 4. Disk nearly full | `disk nearly full` | high | `node_watch.py`, once until it recovers |
| 5. Idle, others still working | `idle, off in 30m` | default | `wind_down.py` |
| Grace period paused | `staying up` | low | `wind_down.py` |
| Powered off | `powered off` | low | `run.sh` |
| Code updated | `code updated` | low | `update.sh` |
| Update held back | `update held` | default | `update.sh`, once per held commit |
| Update build failed | `update failed` | high | `update.sh` |

**Shard imbalance:** the S3 queue has no fixed shards, so no node falls behind on its own share. The imbalance left is at the end of a job: one node is out of work while others still hold cells. The `idle` notice reports that, with the count of cells held.

## Out of work: the grace period

A node with no work left no longer powers off 5 seconds later. It stays up for `PISOT_IDLE_GRACE_MIN` minutes (default 30), so it can be used for tests, and sends one notice:

```
aws-east2: job done, off in 30m
t=12..13 finished
Off at 14:35 UTC
30m buffer ~ $0.20
(at $0.40/h)
Spent ~ $9.29 of $15.00
Keep it up:
touch /var/lib/pisot/data/stay_up
Off now: sudo poweroff
```

- **Cost:** the buffer costs `minutes / 60 × PISOT_HOURLY_USD`. At $0.40/h, 30 minutes is $0.20.
- **When it applies:** job finished (exit 0), idle while others hold the remaining cells (exit 76), a crash loop, or a node restarted after its job was already done.
- **Keeping the node:** `touch $DATA/stay_up` pauses the countdown and sends a low-priority `staying up` notice. Removing the file starts a new 30-minute countdown with a new notice.
- **The budget cap still applies.** The budget guard keeps running during the grace period and while `stay_up` exists. If the cap is nearer than 30 minutes, the countdown ends at the cap and the notice says so.
- **No grace at the cap.** A budget-cap stop still powers off at once.
- **Stopping the service** (`systemctl stop pisot-node`) during the grace period ends it without powering off, like any other stop.
- **Turning it off:** `PISOT_IDLE_GRACE_MIN=0` restores the immediate poweroff. `PISOT_POWEROFF_WHEN_DONE=0` or `PISOT_POWEROFF_WHEN_IDLE=0` keeps the node up with no countdown at all.

A node without `PISOT_BUDGET_USD` has no budget guard. With `stay_up` it stays up until someone powers it off.

## Fleet, spot, shutdown, updates and disk

- **Fleet finished:** a worker exits 0 only when every cell in the queue is done, so several nodes can get there. The first to create `<queue>/fleet/finished.json` (a conditional put, like a task claim) sends `FLEET DONE` with the cell count. The others send `job done`.
- **Spot interruption:** `node_watch.py` polls the metadata service every 5 s.
  - AWS warns about 2 minutes ahead. The deploy scripts use persistent requests, so AWS restarts a stopped node when capacity returns, and it sends a new `started`.
  - GCP warns about 30 s ahead. The node stays stopped until `cluster/ops/start.sh` starts it.
- **Powered off:** sent just before `run.sh` powers off after a grace period. It is also sent when the machine itself shuts down: a spot interruption, a stop from the console or `ops/stop.sh`, or a manual poweroff. After a budget-cap stop the guard's notice is the last one.
- **Code updated:** `update.sh` runs before each start. It reports an applied update, an update held back (once per commit), and a failed build that was rolled back.
- **Disk nearly full:** below `PISOT_DISK_WARN_PCT` (default 10%) free on the data disk. It is sent again only after the disk recovers above 1.5 times that.

## Review: where notices were dropped

Notices were cut to the five events on 2026-12-19 (commit 520e41f), when the legacy launchers ran each node. The node agent replaced them on 2026-12-20 (8b7719b) and kept only "job done" plus the guard's notices. That is why notices stopped.

| Where | Notice | Before this review | Now |
|---|---|---|---|
| `cluster/aws_run.sh` (legacy) | Started, with `startup_bench.py` | Lost when the node agent replaced the launcher | `run.sh` sends `started` with the benchmark |
| `cluster/aws_run.sh` (legacy) | Done (exit status) | Replaced by `run.sh` "job done" | Kept, joined with the grace notice |
| `watch_status.py --ntfy-alerts-only` | Valid Pisot | Working, but the title did not name the node | Title names the node |
| `recertify.py` | Valid Pisot on recheck | **Silent on nodes:** it read `NTFY_TOPIC`, which nodes never set | Reads `PISOT_NTFY_TOPIC` |
| `worker.py` | Task quarantined | Ignored the node's topic and posted to a hard-coded one | Uses the node's topic |
| `gcp_budget_guard.py` | 50% and 80% warnings | Promised in its docstring, never written | Sent once per budget value, remembered across restarts |
| `gcp_budget_guard.py` | Budget cap | Working | Shorter title |
| `gcp_budget_guard.py` | Idle poweroff after 10 min | Working, but nearly unreachable | Backstop after the grace period plus 10 min |
| `run.sh` exit 76 | Idle poweroff | **No notice**, poweroff after 5 s | `idle, off in 30m` |
| `run.sh` crash | Worker crashed | **No notice**. After 10 crashes in 15 min systemd gave up, leaving the node billing with no guard | Notice; the 9th crash in 15 min ends in the grace period |
| `cluster/check_shard_balance.py` | Shard imbalance | Ran only from the laptop watchdog, now disabled | Replaced by the `idle` notice |
| `cluster/all_shards_watchdog.sh`, `cluster/gcp_spot_watchdog.sh` | Restart failed, budget cap | Laptop scheduled task disabled | `spot interruption` and `powered off` notices; AWS restarts persistent Spot nodes itself |
| `cluster/gcp_run_t10_11.sh`, `cluster/hunt_counterexample.py`, `muse-resume/pipeline/watchdog.sh` | Legacy runs | Not used by nodes | Unchanged |

The legacy scripts still default to a topic named in this public repository. Anyone can read or post to a topic they know, so consider a new, hard-to-guess topic, set only in `node.env`.

## Proposed further notices (not built)

- **Status feed stale:** the dashboard file has not changed for 15 minutes while the node is up. This catches a hung worker that has not crashed.
- **Daily summary:** once a day, spend per node and cells done, at low priority.
