# Phone notifications (`ntfy`)

Compute nodes send push alerts to Drew's phone through [`ntfy.sh`](https://ntfy.sh).\
This page documents the alert policy, formatting rules, grace-period messages, verbatim examples, and fixes from the `2026-12-21` review.

## Terms

These short names appear in the alert rules and examples below.

| Term | Meaning |
| :--- | :--- |
| `ntfy` topic | Private channel name set in `PISOT_NTFY_TOPIC` inside `/etc/pisot/node.env` (`NTFY_TOPIC` accepted for older scripts; nothing sent if unset). |
| Grace period | Idle countdown (`PISOT_IDLE_GRACE_MIN`, default 30 min) before an out-of-work node powers off, giving time to run tests. |
| `stay_up` | File `/var/lib/pisot/data/stay_up` that pauses the idle poweroff countdown until removed. |

## Alert policy

Original policy ([`docs/CONTROL_SUMMARY.md`](CONTROL_SUMMARY.md) §C) covered five core events, later expanded with six operational notices:

| Category | Events covered |
| :--- | :--- |
| Core 5 | 1. Startup benchmark (measured speed); 2. Valid Pisot found (urgent); 3. Job done; 4. Watchdog or budget failure; 5. Shard imbalance (end-of-job `idle` count). |
| Later additions | Out-of-work grace notice, Spot interruption, `FLEET DONE`, powered off, code updated/held/failed, disk nearly full. |

## Formatting rules

Every message is built in one place (`muse-resume/pipeline/pisot_ntfy.py`).\
Run `python3 muse-resume/pipeline/pisot_ntfy.py --examples` to print them all (`cluster/node/test_notices.py` verifies every example below matches verbatim).

| Element | Rule |
| :--- | :--- |
| Title | `<node>` from `PISOT_NODE_NAME` (includes region, e.g. `aws-east2`), falling back to hostname. |
| Body layout | Emoji on line 1 (not an `ntfy` tag, which would clutter the title), uppercase headline on line 2, left-aligned details below. |
| Value-first lines | Proportional phone fonts ignore space padding, so each line starts with the value followed by its meaning (`$14.25 will stop here`); blank lines separate numeric and text rows. |
| Aligned dollars | Zero-padded within a block so `$09.81` aligns directly above `$14.25`. |
| Honest figures | Modelled spend always says `(est.)`; `started` reports measured speed only and omits single-node job ETA/cost guesses. |

## Trigger catalog

Because the S3 queue has no fixed shards, shard imbalance appears only at job end as `idle` (reporting how many cells peers still hold).

| Event | Headline (uppercase) | Priority | Sent by |
| :--- | :--- | :--- | :--- |
| 1. Started with benchmark | `started` | `default` | `run.sh` (once per boot and config) |
| 2. Valid Pisot in result | `valid Pisot found` | `urgent` | `watch_status.py` |
| 2. Valid Pisot on recheck | `Pisot found` | `urgent` | `recertify.py` |
| 2. Valid Pisot in test run | `test run: valid Pisot` | `high` | `watch_status.py` |
| 3. Job done, powering off | `job done` | `default` | `wind_down.py` |
| 3. Job done, staying up | `job done` (`FLEET DONE` first node) | `default` (`high`) | `run.sh` (`PISOT_POWEROFF_WHEN_DONE=0`) |
| 3. Test run done | `test run done` | `default` | `wind_down.py` or `run.sh` (staying up) |
| 3. Whole fleet finished | `FLEET DONE` | `high` | `run.sh` via `wind_down.py` (first node only) |
| 4. Budget 50% and 80% | `50% budget alert`, `80% budget alert` | `default` | `gcp_budget_guard.py` (once per budget value) |
| 4. Budget cap (95%) | `budget cap` | `high` | `gcp_budget_guard.py` |
| 4. Worker crashed | `worker crashed` | `high` | `run.sh` (at most every 30 min) |
| 4. Crash loop | `crash loop` | `high` | `run.sh` via `wind_down.py` |
| 4. Self-test failed | `self-test failed` | `high` | `run.sh` + `wind_down.py` (unless held) |
| 4. Task quarantined | `task quarantined` | `high` | `worker.py` |
| 4. Idle backstop | `idle backstop` | `high` | `gcp_budget_guard.py` |
| 4. Spot interruption | `spot interruption` | `high` | `node_watch.py` |
| 4. Disk nearly full | `disk nearly full` | `high` | `node_watch.py` (once until recovery) |
| 5. Idle, peers working | `idle` | `default` | `wind_down.py` |
| Grace period paused | `staying up` | `low` | `wind_down.py` |
| Powered off | `powered off` | `default` | `run.sh` |
| Code updated | `code updated` | `default` | `update.sh` |
| Update held back | `update held` | `default` | `update.sh` (once per held commit) |
| Update build failed | `update failed` | `high` | `update.sh` |

## Out of work: grace period

An idle or finished node waits `PISOT_IDLE_GRACE_MIN` minutes (default `30`) before powering off instead of shutting down in 5 seconds.\
A node without `PISOT_BUDGET_USD` has no budget guard, so `stay_up` keeps it running until manually powered off.

```
aws-east2   [default]
⌛
JOB DONE
t=12..13 finished

30m until power-off
14:35 UTC power-off time

$00.20 for the 30-minute wait at $0.40/h
$09.29 spent so far (est.)
$15.00 total budget

touch /var/lib/pisot/data/stay_up keeps it up
sudo poweroff powers off now
```

| Rule | Behaviour |
| :--- | :--- |
| Cost | `minutes / 60 * PISOT_HOURLY_USD` (`$0.20` for 30 min at `$0.40/h`). |
| Triggers | Exit `0` (done), exit `76` (all cells leased elsewhere), crash loop, or restart after job already done. |
| Pause / resume | `touch $DATA/stay_up` pauses and sends `staying up`; removing it starts a fresh 30-minute countdown. |
| Budget cap | Guard stays active during grace and `stay_up`; if cap is nearer than 30 min, countdown shortens to the cap, and a budget-cap stop powers off immediately with no grace. |
| Manual stop & disable | `systemctl stop pisot-node` ends grace cleanly without poweroff; `PISOT_IDLE_GRACE_MIN=0` restores immediate poweroff; `PISOT_POWEROFF_WHEN_DONE=0` / `WHEN_IDLE=0` disables countdown. |

## Fleet, spot, shutdown, updates, and disk

These operational notices track infrastructure events rather than search results.

| Notice | Mechanism |
| :--- | :--- |
| `FLEET DONE` | First worker creating `<queue>/fleet/finished.json` (conditional S3 PUT) sends `FLEET DONE` with cell count; peers send `job done`. |
| `SPOT INTERRUPTION` | `node_watch.py` polls metadata every 5 s: AWS gives ~2 min notice (persistent Spot restarts automatically when capacity returns); GCP gives ~30 s notice (stays stopped until `cluster/ops/start.sh`). |
| `POWERED OFF` | Sent before grace poweroff and on machine shutdown (Spot, console, `ops/stop.sh`, manual poweroff); after a budget-cap stop, the guard's notice is last. |
| `CODE UPDATED` / `HELD` / `FAILED` | Sent by `update.sh` at boot; holds on in-flight incompatible tasks, dirty tracked files, refused checkout, or stray search (`cluster/node/README.md`, "Stray guard"); rolls back failed builds. |
| `DISK NEARLY FULL` | Fires below `PISOT_DISK_WARN_PCT` (default 10%) free on data disk; resets only above `1.5×` that threshold. |

## Examples

Every notice with sample values for `aws-east2` (header line shows title and `[priority]`; remaining lines are the exact phone body).

```
--- 1. started
aws-east2   [default]
🚀
STARTED
a09135f code version
proof mode
t=12..13 search range

32 workers

c7i.8xlarge machine

$0.40/h configured price

$09.80 spent so far (est.)
$15.00 total budget

6.51M nodes/s speed test (32 cores, 2.8 s)

--- 2. valid Pisot in a result
aws-east2   [urgent]
🚨
VALID PISOT FOUND
1 valid Pisot result on this node

q_search_results.jsonl has the details

--- 2. valid Pisot on recheck
aws-east2   [urgent]
🚨
PISOT FOUND
B13 d1 L4 task

17 Q value

[1, 2, -1, 0, 3, 1] polynomial

2.618033988 beta

found by the recheck (recertify.py)

--- 2. valid Pisot in a test run
aws-east2   [high]
⚠️
TEST RUN: VALID PISOT
1 valid Pisot result in test run smoke-1

a test run counts toward nothing
speculative/smoke-1/results.jsonl has the details

--- 3. job done, powering off
aws-east2   [default]
⌛
JOB DONE
t=12..13 finished

30m until power-off
14:35 UTC power-off time

$00.20 for the 30-minute wait at $0.40/h
$09.29 spent so far (est.)
$15.00 total budget

touch /var/lib/pisot/data/stay_up keeps it up
sudo poweroff powers off now

--- 3. whole fleet finished
aws-east2   [high]
🎉
FLEET DONE
263 cells finished (t=12..13)
30m until power-off
14:35 UTC power-off time

$00.20 for the 30-minute wait at $0.40/h
$09.29 spent so far (est.)
$15.00 total budget

touch /var/lib/pisot/data/stay_up keeps it up
sudo poweroff powers off now

--- 3. job done, power-off turned off
aws-east2   [default]
✅
JOB DONE
t=12..13 finished
staying up: power-off is turned off

--- 3. test run done, power-off turned off
aws-east2   [default]
✅
TEST RUN DONE
smoke-1: t=9..9 finished
staying up: power-off is turned off

--- 4. budget 50% / 80%
aws-east2   [default]
💲
50% BUDGET ALERT
$09.81 spent so far (est.)
$14.25 will stop here
$15.00 total budget

~8.2h until it stops, at $0.54/h (cautious)

--- 4. budget cap
aws-east2   [high]
💸
BUDGET CAP
powering off now

$14.26 spent so far (est.)
$14.25 stop point
$15.00 total budget

progress is saved
no 30-minute wait at the cap

--- 4. worker crashed
aws-east2   [high]
⚠️
WORKER CRASHED
9 exit status
2 crashes in the last 15 min
30 s until systemd restarts it

/var/lib/pisot/data/worker.log has the details

--- 4. crash loop
aws-east2   [high]
⚠️
CRASH LOOP
9 crashes in the last 15 min
30m until power-off
14:35 UTC power-off time

$00.20 for the 30-minute wait at $0.40/h
$09.29 spent so far (est.)
$15.00 total budget

touch /var/lib/pisot/data/stay_up keeps it up
sudo poweroff powers off now

--- 4. self-test failed
aws-east2   [high]
⚠️
SELF-TEST FAILED
the search exited with status 1

30m until power-off
14:35 UTC power-off time

$00.20 for the 30-minute wait at $0.40/h
$09.29 spent so far (est.)
$15.00 total budget

touch /var/lib/pisot/data/stay_up keeps it up
sudo poweroff powers off now

--- 4. self-test failed on a held node
aws-east2   [high]
⚠️
SELF-TEST FAILED
fast self-test at power-on
the search exited with status 1
staying up: the node is on hold

--- 4. task quarantined
aws-east2   [high]
⚠️
TASK QUARANTINED
A13 d1 L8 task

3 errors in a row; other tasks continue

TimeoutExpired: enum_q timed out after 120 s

--- 4. idle backstop
aws-east2   [high]
⚠️
IDLE BACKSTOP
40 min with no worker

the normal power-off did not happen
powering off now

--- 4. spot interruption (AWS)
aws-east2   [high]
⚠️
SPOT INTERRUPTION
14:35 UTC AWS stops it

progress is saved
AWS restarts it when capacity returns

--- 4. spot interruption (GCP)
aws-east2   [high]
⚠️
SPOT INTERRUPTION
now GCP preempts it
progress is saved
cluster/ops/start.sh restarts it

--- 4. disk nearly full
aws-east2   [high]
💾
DISK NEARLY FULL
5.0 GB free (5%)

/var/lib/pisot/data folder
the worker may fail soon

--- 5. idle, others still working
aws-east2   [default]
💤
IDLE
3 cells still held by other nodes
30m until power-off
14:35 UTC power-off time

$00.20 for the 30-minute wait at $0.40/h
$09.29 spent so far (est.)
$15.00 total budget

touch /var/lib/pisot/data/stay_up keeps it up
sudo poweroff powers off now

--- grace: cut short by the cap
aws-east2   [default]
⌛
JOB DONE
t=12..13 finished

12m until power-off
14:17 UTC power-off time

cut short by the budget cap

$00.08 for the 12-minute wait at $0.40/h
$13.95 spent so far (est.)
$15.00 total budget

touch /var/lib/pisot/data/stay_up keeps it up
sudo poweroff powers off now

--- grace: staying up
aws-east2   [low]
⏸️
STAYING UP
stay_up file found

$14.25 the budget guard still stops it here

rm /var/lib/pisot/data/stay_up starts a 30-minute countdown

--- powered off
aws-east2   [default]
💤
POWERED OFF
grace period over

$09.49 spent so far (est.)
$15.00 total budget

compute billing stops

--- powered off (machine shut down)
aws-east2   [default]
💤
POWERED OFF
machine shut down

$09.49 spent so far (est.)
$15.00 total budget

compute billing stops

--- code updated
aws-east2   [default]
🔄
CODE UPDATED
a09135f new version
14c0979 old version
Merge pull request #85 from d-day/feat/dashboard-speed

--- update held
aws-east2   [default]
⏸️
UPDATE HELD
a09135f not applied
14c0979 still running

3 tasks in flight, and the checkpoint format changes

drain the node, then restart it

--- update failed
aws-east2   [high]
❌
UPDATE FAILED
a09135f failed to build
14c0979 still running (rolled back)
/tmp/pisot-build.log has the details
```

## Review history (`2026-12-21`)

Notices dropped when the node agent (`8b7719b`, `2026-12-20`) replaced legacy launchers (`520e41f`, `2026-12-19`).\
Because removed legacy scripts once named a public topic in git, use a fresh, hard-to-guess topic set only in `node.env`.

| Source | Notice | Before review | After review |
| :--- | :--- | :--- | :--- |
| `watch_status.py --ntfy-alerts-only` | Valid Pisot | Missing node name in title | Title names node |
| `recertify.py` | Valid Pisot on recheck | Silent on nodes (read `NTFY_TOPIC`) | Reads `PISOT_NTFY_TOPIC` |
| `worker.py` | Task quarantined | Posted to hard-coded topic | Uses node's topic |
| `gcp_budget_guard.py` | 50% / 80% alerts | Docstring only, unimplemented | Sent once per cap, persisted across restarts |
| `gcp_budget_guard.py` | Budget cap | Working | Shorter title |
| `gcp_budget_guard.py` | Idle backstop | Nearly unreachable (10 min) | Fires after grace + 10 min |
| `run.sh` exit `76` | Idle poweroff | Silent 5 s poweroff | Sends `idle` + grace |
| `run.sh` crash | Worker crashed | Silent; `systemd` gave up after 10 crashes leaving billing node | Alerts + 9th crash enters grace |

## Proposed further notices (not built)

| Idea | Purpose |
| :--- | :--- |
| Status feed stale | Alert if feed stops updating for 15 min while node is up (catches hung workers). |
| Daily summary | Low-priority daily digest of spend per node and cells completed. |
