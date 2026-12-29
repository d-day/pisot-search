# Phone notifications (ntfy and Bark)

Nodes send push notices through [ntfy.sh](https://ntfy.sh), through [Bark](https://bark.day.app) on the iPhone, or through both at once.\
This page lists every notice, shows an example of each, gives the truth table of how each is supposed to work, records what changed in the review of 2026-12-21, and lists ideas for more.

## The policy

Notices go out only for these five kinds of event (docs/CONTROL_SUMMARY.md §C):

1. **Startup benchmark:** the node started, with its measured speed.
2. **Valid Pisot found:** urgent.
3. **Job done.**
4. **Watchdog or budget failure.**
5. **Shard imbalance.**

The operator later added: the out-of-work notice, spot interruption, fleet finished, powered off, code updated and disk nearly full.

## Format

Every phone message is laid out the same way.

- **Title:** `<node>`.\
  It is `PISOT_NODE_NAME`, the cluster name, which includes the region (for example `aws-east2`).\
  Without it the hostname is used.
- **Body:** the emoji on its own line, then the headline in capitals on its own line, then the details.\
  The emoji is not sent as an ntfy tag, because ntfy would put it in the title.
- **Details, left-aligned:** phones show notices in a proportional font, so nothing is lined up with spaces.\
  Each line starts with the value (an amount, a count, a time, a version) and its meaning follows: `$14.25 will stop here`.
- **Blank lines:** one separates rows that start with a number from rows that don't.
- **Dollar amounts line up anyway:** within one block they are zero-padded to the same width, so `$09.81` sits above `$14.25`.
- **Only figures that can be trusted:** spend is estimated from the hourly price, so it says "(est.)".\
  The `started` notice keeps the measured speed and drops the benchmark's time and cost projection, which assumed one node does the whole job alone.
- **One place for the wording:** every notice is built in `muse-resume/pipeline/pisot_ntfy.py`.\
  `python3 muse-resume/pipeline/pisot_ntfy.py --examples` prints them all, and the tests check that this page shows the same examples.
- **Topic:** `PISOT_NTFY_TOPIC` in `/etc/pisot/node.env`.\
  `NTFY_TOPIC` is accepted for older scripts.
- **Bark key:** `PISOT_BARK_KEY` in the same file.\
  See "Bark" below.
- **No defaults.**\
  Each channel sends only when its secret is set.\
  With neither set, nothing is sent.

## Bark

Bark is the simple channel and ntfy is the detailed channel.\
Bark is glanceable: headline, icon, and the first detail line only.\
ntfy is the record: the emoji, the headline, and every detail line.\
They run beside each other, not instead of each other: set one secret for one channel, both secrets for both.\
Either works alone, and every notice in the catalog goes to every configured channel.

### Setup

Four steps, once.\
After that every sender finds the key where it already finds the topic.

1. **Install Bark** from the App Store and allow notifications.\
   Allow critical alerts too, or the urgent notices arrive as ordinary ones.
2. **Copy the device key** the app shows.\
   The key is a secret: anyone who knows it can push to the phone.\
   It never goes in git; `make check` scans for literal keys.
3. **Set `PISOT_BARK_KEY`** wherever `PISOT_NTFY_TOPIC` is set today:
   - Nodes: `/etc/pisot/node.env` (see `cluster/node/node.env.example`).
   - Ops scripts and `job.py`: the cluster file `cluster/ops/clusters/<name>.env`, or the environment.\
     `job.py` reads the first cluster file that sets one, like the topic.
   - Orchestrator: `~/.config/pisot/orchestrator.env` (see `cluster/orchestrator/orchestrator.env.example`).\
     The orchestrator needs the key even if its own alerts are unwanted: it is what deletes node notices after verifying them (below).\
     Its AWS identity also needs `s3:GetObject`, `s3:DeleteObject` and `s3:ListBucket` on `queue/bark/*` in the status bucket (`docs/ORCHESTRATOR.md`, "Restricted permissions").
4. **Restart** the node service or the orchestrator so the new variable is read.\
   A node picks it up on its next start or update.\
   Until a node restarts, its old sidecars keep their old behaviour, including a periodic status snapshot if one was running: restart the service, do not just update the code under it.

That is all.\
No Bark server runs on any node: each sender posts one HTTPS request to `https://api.day.app/push`.\
`PISOT_BARK_SERVER` points at a self-hosted server instead, for anyone who wants one.

### How a Bark notice looks

The simple version of the same notice.\
The icon replaces the emoji line, and the body is one line.

- **Title:** `<node>`, the same as ntfy.
- **Subtitle:** the headline in capitals.
- **Body:** the first detail line only, capped at 80 characters.\
  The rest of the details are on ntfy, the detailed channel.
- **Icon:** one per notice kind, from `docs/icons/`, served by GitHub Pages.\
  Colour is the category: green done, amber money, red warning, blue information, grey off, gold for a Pisot found.
- **Group:** state and lifecycle notices group by node, faults and findings group by event.\\
  Below high priority the group is `node:<node>`: starting, started, job started, budget, job done and powered off from one node are one stack, its whole story.\\
  High and urgent the group is `event:<event>`: the same fault from many nodes is one stack, and a fault never hides inside a lifecycle stack.\\
  Job notices are titled `jobs`, so they stack as `node:jobs`.
- **Tap:** opens the dashboard.
- **Level:** urgent becomes `critical` (rings through silent mode), high becomes `timeSensitive` (shows in Focus), default becomes `active`, and low or min becomes `passive` (no screen wake).
- **Auto-delete:** every Bark notice below high priority is deleted after 10 seconds, once what it claimed is verified.\\
  Errors and critical notices (high and urgent) stay until dismissed.\\
  `PISOT_BARK_TTL_SEC` changes the delay; `0` keeps everything.\\
  ntfy notices are never deleted: ntfy is the record.

### Who deletes a Bark notice

A node cannot delete its own notice.\
The old detached helper died with the `pisot-node.service` cgroup, and a poweroff 5 seconds after the notice beat the 10 second delay anyway.\
So the orchestrator deletes, after verification:

- **Register:** a node sender (`PISOT_BARK_SENDER=node`, set by `run.sh` and `update.sh`, inherited by every sidecar) writes one small record per below-high notice to `queue/bark/<node>/<id>.json` in the status bucket, synchronously, before it can power off.\
  The record holds the Bark id, the node, the event, the time sent, the TTL and what must be verified.\
  `queue/` is the prefix node identities may already write, the same reason the boot up marker lives there.
- **Verify, then delete:** the orchestrator checks the registry every `ORCH_BARK_POLL_SEC` seconds (default 5, and once per round) and deletes a notice only when its claim holds:
  - `powered off` (and any "powering off now"): the provider says the node is stopped, terminated or gone, or its status feed has been silent for 180 seconds since the notice.
  - `started`: the node's status feed is fresh and newer than the notice, a healthy check-in.
  - Everything else below high: the 10 second TTL has passed.
- **Lingering means unverified:** a notice still on the phone is a claim nobody confirmed.\
  A lingering `powered off` may still be up and billing.\
  A lingering `started` never checked in healthy.\
  That dead-man's switch is the point: do not "fix" it by deleting on a timer.
- **Laptop senders keep the local helper:** ops scripts, `job.py` and the orchestrator's own notices are sent from machines that stay up, so their below-high notices delete themselves from a detached child after the TTL, as before.
- **Failures are logged, never swallowed:** registration and delete failures go to `bark.log` in the node's data folder, to `~/.cache/pisot/notify.log` for ops scripts, and to the orchestrator's journal.\
  The orchestrator's status file carries `bark_deletes` counters (seen, deleted, waiting, failed) while a Bark key is set.
- **Activation:** this needs `PISOT_BARK_KEY` on the orchestrator, the `queue/bark/*` permissions above, and a restart of the orchestrator and of each node service.\
  Without the orchestrator key or permissions, node notices linger instead of deleting, which is visible on the phone and in the journal.

### What stays ntfy-only

Two things are not phone notices, so they do not move.\
Everything else works with Bark alone.

- **The boot "up" push** (`PISOT_UP_PUSH`, topic `<topic>-up`) is a machine-to-machine signal for `start.sh`, not a phone notice.\
  It stays on ntfy.
- **Telegram** in `watch_status.py` sends the same valid-Pisot alert as the other channels, and nothing else.

Everything else, including spot interruption, disk nearly full, budget warnings and the valid-Pisot alert, works with Bark alone.

### No periodic status snapshot

`watch_status.py` never sends a periodic status snapshot, on Bark, ntfy or Telegram.\
Its only phone notice is a newly found valid Pisot.\
`run.sh` passes `--ntfy-alerts-only` unconditionally, and `watch_status.py` ignores `--notify-sec` and `--ntfy-alerts-only` either way, so no launcher flag brings snapshots back.\
A snapshot still arriving means an old `watch_status.py` sidecar is still running under updated code: restart the node service.

## What a node sends now

This lists each message and what triggers it.

| Event | Headline (shown in capitals) | Priority | Sent by |
|---|---|---|---|
| 1.<br>Started (optional benchmark) | `started` | default | `run.sh`, once per boot and configuration (`PISOT_STARTUP_BENCH=1` adds the speed test for search workers) |
| 2.<br>Valid Pisot in a result | `valid Pisot found` | urgent | `watch_status.py` |
| 2.<br>Valid Pisot on recheck | `Pisot found` | urgent | `recertify.py` |
| 2.<br>Valid Pisot in a test run | `test run: valid Pisot` | high | `watch_status.py` |
| 3.<br>Job done, powering off | `job done` | default | `wind_down.py` |
| 3.<br>Job done, staying up | `job done` (`FLEET DONE` for the first node) | default (high) | `run.sh` (`PISOT_POWEROFF_WHEN_DONE=0`) |
| 3.<br>Test run done | `test run done` | default | `wind_down.py`, or `run.sh` when staying up |
| 3.<br>Whole fleet finished | `FLEET DONE` | high | `run.sh` via `wind_down.py`, first node only |
| 4.<br>Budget 50% and 80% | `50% budget alert`, `80% budget alert` | default | `gcp_budget_guard.py`, once per budget value |
| 4.<br>Budget cap (95%) | `budget cap` | high | `gcp_budget_guard.py` |
| 4.<br>Worker crashed | `worker crashed` | high | `run.sh`, at most every 30 min |
| 4.<br>Crash loop | `crash loop` | high | `run.sh` via `wind_down.py` |
| 4.<br>Self-test failed | `self-test failed` | high | `run.sh`, with `wind_down.py` unless the node is on hold |
| 4.<br>Task quarantined | `task quarantined` | high | `worker.py` |
| 4.<br>Idle backstop | `idle backstop` | high | `gcp_budget_guard.py` |
| 4.<br>Spot interruption | `spot interruption` | high | `node_watch.py` |
| 4.<br>Disk nearly full | `disk nearly full` | high | `node_watch.py`, once until it recovers |
| 5.<br>Idle, others still working | `idle` | default | `wind_down.py` |
| Grace period paused | `staying up` | low | `wind_down.py` |
| Powered off | `powered off` | default | `run.sh` |
| Code updated | `code updated` | default | `update.sh` |
| Update held back | `update held` | default | `update.sh`, once per held commit |
| Update build failed | `update failed` | high | `update.sh` |
| Node started from outside | `node starting` | default | `cluster/ops/lib.sh` (`start.sh`, `test.sh`, `teardown.sh`, the orchestrator) |
| Node stopped from outside | `node stopping` | default | `cluster/ops/lib.sh` (`stop.sh`, `test.sh`) |
| Node created | `node created` | default | `deploy.sh` |
| Node deleted | `node deleted` | high | `cluster/ops/lib.sh` (`teardown.sh`) |
| Node service restarted | `node service restarting` | default | `update.sh`, `release.sh`, `set_env.sh`, `test.sh` |
| Job started or restarted | `job started` | default | `job.py start` |
| Job stopped | `job stopped` | default | `job.py stop` |
| Job released | `job released` | default | `job.py release` |

**Shard imbalance:** the S3 queue has no fixed shards, so no node falls behind on its own share.\
The imbalance left is at the end of a job: one node is out of work while others still hold cells.\
The `idle` notice reports that, with the count of cells held.

## Out of work: the grace period

A node with no work left no longer powers off 5 seconds later.\
It stays up for `PISOT_IDLE_GRACE_SEC` seconds (default 45), so a job started again right after a failed run lands on it, and sends one notice:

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

- **Cost:** the buffer costs `seconds / 3600 × PISOT_HOURLY_USD`.\
  At $0.40/h, 45 seconds is $0.005.
- **When it applies:** job finished (exit 0), idle while others hold the remaining cells (exit 76), a crash loop, or a node restarted after its job was already done.
- **Keeping the node:** `touch $DATA/stay_up` pauses the countdown and sends a low-priority `staying up` notice. Removing the file starts a new countdown of the full `PISOT_IDLE_GRACE_SEC` with a new notice.
- **The budget cap still applies.**\
  The budget guard keeps running during the grace period and while `stay_up` exists.\
  If the cap is nearer than the grace period, the countdown ends at the cap and the notice says so.
- **No grace at the cap.**\
  A budget-cap stop still powers off at once.
- **Stopping the service** (`systemctl stop pisot-node`) during the grace period ends it without powering off, like any other stop.
- **Turning it off:** `PISOT_IDLE_GRACE_SEC=0` restores the immediate poweroff.\
  `PISOT_POWEROFF_WHEN_DONE=0` or `PISOT_POWEROFF_WHEN_IDLE=0` keeps the node up with no countdown at all.

A node without `PISOT_BUDGET_USD` has no budget guard.\
With `stay_up` it stays up until someone powers it off.

## Changes made from outside the node

Everything above is sent by the node itself.\
A node that is off, or being deleted, cannot send anything.\
So the tools that change a node send a notice of their own, right after the change succeeded.

- **Where:** `notify` in `cluster/ops/lib.sh` wraps the three cloud actions (`node_start`, `node_stop_cloud`, `node_terminate`), so every script and the orchestrator is covered at once.\
  `deploy.sh`, `update.sh`, `release.sh`, `set_env.sh` and `test.sh` add their own for creating a machine and restarting a service.\
  `job.py` sends one when it starts, stops or releases a job.
- **Who:** the notice says which script asked (`start.sh`, `stop.sh`, ...) or `orchestrator` when the watchdog restarted a stopped node (`OPS_ACTION_BY`).
- **Title:** the node name.\
  `job.py` has no node, so its title is `jobs`.
- **Topic:** `PISOT_NTFY_TOPIC` in the cluster file (`cluster/ops/clusters/<name>.env`).\
  `job.py` takes it from its environment, else from the first cluster file that sets one.\
  With no topic nothing is sent.
- **Not sent:** on `--dry-run`, on `job.py start --pick-only` (a preview writes nothing), when the action fails, and when the script has nothing to do (a node that is already running is not "started" again).
- **Off switch:** `OPS_NOTIFY=0`, for the ops scripts, the orchestrator and `job.py` alike.
- **A failed send never fails the action.**

## Fleet, spot, shutdown, updates and disk

These messages are about the machines themselves, not the mathematics.

- **Fleet finished:** a worker exits 0 only when every cell in the queue is done, so several nodes can get there.\
  The first to create `<queue>/fleet/finished.json` (a conditional put, like a task claim) sends `FLEET DONE` with the cell count.\
  The others send `job done`.
- **Spot interruption:** `node_watch.py` polls the metadata service every 5 s.
  - AWS warns about 2 minutes ahead.\
    The deploy scripts use persistent requests, so AWS restarts a stopped node when capacity returns, and it sends a new `started`.
  - GCP warns about 30 s ahead.\
    The node stays stopped until `cluster/ops/start.sh` starts it.
- **Powered off:** sent just before `run.sh` powers off after a grace period.\
  It is also sent when the machine itself shuts down: a spot interruption, a stop from the console or `ops/stop.sh`, or a manual poweroff.\
  After a budget-cap stop the guard's notice is the last one.
- **Code updated:** `update.sh` runs before each start.\
  It reports an applied update, an update held back (once per commit), and a failed build that was rolled back.
- **Update held back:** because in-flight tasks would restart, tracked files were edited, a checkout was refused, or a search the service did not start is running (`cluster/node/README.md`, "Stray guard").
- **Disk nearly full:** below `PISOT_DISK_WARN_PCT` (default 10%) free on the data disk.\
  It is sent again only after the disk recovers above 1.5 times that.

## Truth table

How every notice is supposed to work, for a node named `aws-east2`.\
This table is generated from the catalog in `muse-resume/pipeline/pisot_ntfy.py` (`--truth-table`), and the tests check this page holds it verbatim, so it cannot drift from the code.\
State and lifecycle rows group as `node:aws-east2`; fault and finding rows group as `event:<event>`.

| Notice | Trigger | Priority/level | Group | Icon | Bark body | Delete | Verifier | Lingering |
|---|---|---|---|---|---|---|---|---|
| 1. started | booted, once per configuration | default/active | node:aws-east2 | rocket | a09135f code version | orchestrator-verified | orchestrator: fresh status feed | no healthy check-in |
| 2. valid Pisot in a result | watch_status saw a new valid Pisot | urgent/critical | event:valid-pisot-found | rotating_light | 1 valid Pisot result on this node | kept | none | kept on purpose: dismiss by hand |
| 2. valid Pisot on recheck | recertify.py verified a Pisot | urgent/critical | event:pisot-found | rotating_light | B13 d1 L4 task | kept | none | kept on purpose: dismiss by hand |
| 2. valid Pisot in a test run | valid Pisot in test run | high/timeSensitive | event:test-run-valid-pisot | warning | 1 valid Pisot result in test run smoke-1 | kept | none | kept on purpose: dismiss by hand |
| 3. job done, powering off | out of work, grace countdown started | default/active | node:aws-east2 | hourglass | t=12..13 finished | orchestrator 10 s / verified | orchestrator: clock/provider/feed | orchestrator or registry unreachable |
| 3. whole fleet finished | first node claims fleet finished | high/timeSensitive | event:fleet-done | tada | 263 cells finished (t=12..13) | kept | none | kept on purpose: dismiss by hand |
| 3. job done, power-off turned off | job finished, node stays up | default/active | node:aws-east2 | white_check_mark | t=12..13 finished | orchestrator after 10 s | orchestrator: the clock | orchestrator or registry unreachable |
| 3. test run done, power-off turned off | test run finished, node stays up | default/active | node:aws-east2 | white_check_mark | smoke-1: t=9..9 finished | orchestrator after 10 s | orchestrator: the clock | orchestrator or registry unreachable |
| 4. budget 50% / 80% | spend crossed 50%/80%, once each | default/active | node:aws-east2 | heavy_dollar_sign | $09.81 spent so far (est.) | orchestrator after 10 s | orchestrator: the clock | orchestrator or registry unreachable |
| 4. budget cap | spend reached 95%, powering off | high/timeSensitive | event:budget-cap | money_with_wings | powering off now | kept | none | kept on purpose: dismiss by hand |
| 4. worker crashed | worker crashed, max every 30 min | high/timeSensitive | event:worker-crashed | warning | 9 exit status | kept | none | kept on purpose: dismiss by hand |
| 4. crash loop | 9 crashes in 15 min | high/timeSensitive | event:crash-loop | warning | 9 crashes in the last 15 min | kept | none | kept on purpose: dismiss by hand |
| 4. self-test failed | power-on self-test failed | high/timeSensitive | event:self-test-failed | warning | the search exited with status 1 | kept | none | kept on purpose: dismiss by hand |
| 4. self-test failed on a held node | power-on self-test failed, node held up | high/timeSensitive | event:self-test-failed | warning | fast self-test at power-on | kept | none | kept on purpose: dismiss by hand |
| 4. task quarantined | task errored thrice, set aside | high/timeSensitive | event:task-quarantined | warning | A13 d1 L8 task | kept | none | kept on purpose: dismiss by hand |
| 4. idle backstop | no worker past grace + 10 min | high/timeSensitive | event:idle-backstop | warning | 40 min with no worker | kept | none | kept on purpose: dismiss by hand |
| 4. spot interruption (AWS) | AWS metadata warned of a spot stop | high/timeSensitive | event:spot-interruption | warning | 14:35 UTC AWS stops it | kept | none | kept on purpose: dismiss by hand |
| 4. spot interruption (GCP) | GCP metadata warned of preemption | high/timeSensitive | event:spot-interruption | warning | now GCP preempts it | kept | none | kept on purpose: dismiss by hand |
| 4. disk nearly full | free disk under warn percentage | high/timeSensitive | event:disk-nearly-full | floppy_disk | 5.0 GB free (5%) | kept | none | kept on purpose: dismiss by hand |
| 5. idle, others still working | others hold remaining cells | default/active | node:aws-east2 | zzz | 3 cells still held by other nodes | orchestrator after 10 s | orchestrator: the clock | orchestrator or registry unreachable |
| grace: cut short by the cap | countdown shortened by cap | default/active | node:aws-east2 | hourglass | t=12..13 finished | orchestrator after 10 s | orchestrator: the clock | orchestrator or registry unreachable |
| grace: staying up | stay_up file paused the countdown | low/passive | node:aws-east2 | pause_button | stay_up file found | orchestrator after 10 s | orchestrator: the clock | orchestrator or registry unreachable |
| powered off | grace period over, powering off now | default/active | node:aws-east2 | zzz | grace period over | orchestrator-verified | orchestrator: provider/feed silence | not confirmed down, maybe billing |
| powered off (machine shut down) | the machine itself is shutting down | default/active | node:aws-east2 | zzz | machine shut down | orchestrator-verified | orchestrator: provider/feed silence | not confirmed down, maybe billing |
| code updated | update.sh applied new code at start | default/active | node:aws-east2 | arrows_counterclockwise | a09135f new version | orchestrator after 10 s | orchestrator: the clock | orchestrator or registry unreachable |
| update held | update held, once per commit | default/active | node:aws-east2 | pause_button | a09135f not applied | orchestrator after 10 s | orchestrator: the clock | orchestrator or registry unreachable |
| update failed | update.sh build failed and rolled back | high/timeSensitive | event:update-failed | x | a09135f failed to build | kept | none | kept on purpose: dismiss by hand |
| node started from outside | powered on from outside | default/active | node:aws-east2 | arrow_forward | the machine is being powered on | sender after 10 s | sender: the clock | sender/delete child died |
| node stopped from outside | ops script powered a node off | default/active | node:aws-east2 | stop_button | the machine is being powered off | sender after 10 s | sender: the clock | sender/delete child died |
| node created | deploy.sh launched a machine | default/active | node:aws-east2 | package | a new machine was launched | sender after 10 s | sender: the clock | sender/delete child died |
| node deleted | machine and disk deleted | high/timeSensitive | event:node-deleted | wastebasket | the machine and its disk are gone | kept | none | kept on purpose: dismiss by hand |
| node service restarted | node service restarted from outside | default/active | node:aws-east2 | repeat | the machine stays on | sender after 10 s | sender: the clock | sender/delete child died |
| job started | job.py started or restarted a job | default/active | node:jobs | clipboard | bench-1 job | sender after 10 s | sender: the clock | sender/delete child died |
| job stopped | job.py stopped a job | default/active | node:jobs | stop_button | bench-1 job | sender after 10 s | sender: the clock | sender/delete child died |
| job released | job.py released a job | default/active | node:jobs | clipboard | bench-1 job | sender after 10 s | sender: the clock | sender/delete child died |
| orchestrator alert | orchestrator fault or warning | high/timeSensitive | event:orchestrator-alert | warning | the alert detail | kept | none | kept on purpose: dismiss by hand |
| status snapshot | never sent: periodic snapshots are off | - | - | - | - | never sent | none | old sidecar running, restart service |
| boot up signal | booted, for start.sh, ntfy only | min/passive | - | - | up node, boot id, time, commit | never sent to Bark | none | not a phone notice |

## Examples

Every notice, with sample values for a node named `aws-east2`.\
The first line is the title, with the priority (not shown on the phone) in brackets.\
The rest is the body.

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
set aside; other tasks continue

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

--- node started from outside
aws-east2   [default]
▶️
NODE STARTING
the machine is being powered on
start.sh asked for it

--- node stopped from outside
aws-east2   [default]
⏹️
NODE STOPPING
the machine is being powered off
stop.sh asked for it

--- node created
aws-east2   [default]
📦
NODE CREATED
a new machine was launched
deploy.sh asked for it

--- node deleted
aws-east2   [high]
🗑️
NODE DELETED
the machine and its disk are gone
teardown.sh asked for it

--- node service restarted
aws-east2   [default]
🔁
NODE SERVICE RESTARTING
the machine stays on
release.sh asked for it
the hold was lifted

--- job started
aws-east2   [default]
📋
JOB STARTED
bench-1 job
test job, t=9
job.py asked for it

--- job stopped
aws-east2   [default]
⏹️
JOB STOPPED
bench-1 job
job.py asked for it

--- job released
aws-east2   [default]
📋
JOB RELEASED
bench-1 job
job.py asked for it
```

## Review: where notices were dropped

Notices were cut to the five events on 2026-12-19 (commit 520e41f), when the legacy launchers ran each node.\
The node agent replaced them on 2026-12-20 (8b7719b) and kept only "job done" plus the guard's notices.\
That is why notices stopped.

| Where | Notice | Before this review | Now |
|---|---|---|---|
| `watch_status.py --ntfy-alerts-only` | Valid Pisot | Working, but the title did not name the node | Title names the node |
| `recertify.py` | Valid Pisot on recheck | **Silent on nodes:** it read `NTFY_TOPIC`, which nodes never set | Reads `PISOT_NTFY_TOPIC` |
| `worker.py` | Task quarantined | Ignored the node's topic and posted to a hard-coded one | Uses the node's topic |
| `gcp_budget_guard.py` | 50% and 80% warnings | Promised in its docstring, never written | Sent once per budget value, remembered across restarts |
| `gcp_budget_guard.py` | Budget cap | Working | Shorter title |
| `gcp_budget_guard.py` | Idle poweroff after 10 min | Working, but nearly unreachable | Backstop after the grace period plus 10 min |
| `run.sh` exit 76 | Idle poweroff | **No notice**, poweroff after 5 s | `idle` |
| `run.sh` crash | Worker crashed | **No notice**.<br>After 10 crashes in 15 min systemd gave up, leaving the node billing with no guard | Notice; the 9th crash in 15 min ends in the grace period |

The scripts removed in the dead-code cleanup defaulted to a topic named in this public repository.\
Anyone can read or post to a topic they know, so consider a new, hard-to-guess topic, set only in `node.env`.

## Proposed further notices (not built)

These are ideas for more messages.

- **Status feed stale:** the dashboard file has not changed for 15 minutes while the node is up.\
  This catches a hung worker that has not crashed.
- **Daily summary:** once a day, spend per node and cells done, at low priority.
