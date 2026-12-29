# Orchestrator

The orchestrator is a small always-on machine that keeps an eye on the nodes.\
The intended host is the Always Free Oracle A1 VM ([ORACLE.md](ORACLE.md)).\
It replaces the laptop watchdog (`cluster/all_shards_watchdog.sh`, disabled since 2026-12-20 and later removed; see tag `archive-2026-12`), which restarted every stopped node, including ones stopped on purpose.

* **Restarts preempted nodes:** a Spot or preemptible node that the cloud stopped is started again.
* **Leaves parked nodes off:** a node stopped on purpose is "parked" and stays off until `start.sh`.
* **Publishes its status:** `status_orchestrator.json`, shown as the bar above the provider columns on the dashboard.
* **Never more:** it reads state and starts nodes, and deploys and deletes nothing; deploys and teardowns stay on the laptop.\
  Its one stop is optional and off by default: an Oracle guest that powered itself off but is still `RUNNING` (billed) to Oracle, below.

## Parked nodes

A node is parked when a marker exists beside its status file: `s3://<status bucket>/parked/<cluster>.json`.\
Each marker records who parked the node and why.

| Who | When | Marker |
|---|---|---|
| `cluster/ops/stop.sh` | Every stop, also of a node already stopped | Writes "stopped by stop.sh" |
| `cluster/ops/test.sh … end` | Powers the node off after a test | Writes "stopped by test.sh end" |
| The node itself (`run.sh`) | Powers off when finished, idle, at its budget cap, or in a crash loop | Writes "powered itself off: …" |
| `cluster/ops/start.sh` | Starts the node | Removes it |
| `cluster/ops/teardown.sh` | Deletes the node | Removes it |

A preemption leaves no marker, so that node is started again.\
Markers need `PISOT_STATUS_S3_URI` in the cluster file; without one, `stop.sh` warns that a watchdog may restart the node.

## When it starts a node

It starts a stopped node only when all of these hold:

1. **Not parked:** no marker.
2. **Feed readable:** the node's status file can be read.
3. **Work left:** the feed says neither "finished" (no active tasks, some done) nor 95% of `PISOT_BUDGET_USD` spent.
4. **Not a test:** the feed is not a test run, because a test node powers itself off when the test is over.

Anything it cannot read counts as "do not start" for that round and raises an alert.\
A wrong start costs money; a skipped one waits two minutes.

* **Watch only:** `NAME:watch` in `ORCH_CLUSTERS` reports a node and never starts it.\
  Use it for AWS, whose persistent Spot requests restart nodes themselves.
* **Alerts (ntfy):** budget cap, three failed starts in a row, an unreadable marker or feed.\
  Each is sent once until it clears.
* **Bark deletes:** with `PISOT_BARK_KEY` set, the watchdog also deletes nodes' below-high Bark notices, but only after verifying what each claimed: the node is down, the node checked in healthy, or the TTL passed.\
  Nodes register notices under `queue/bark/` in the status bucket; the registry is checked every `ORCH_BARK_POLL_SEC` seconds (default 5, `0` means once per round) and the status file carries `bark_deletes` counters.\
  A notice that lingers is an unverified claim, on purpose ([NOTIFICATIONS.md](NOTIFICATIONS.md), "Who deletes a Bark notice").
* **Oracle guest off but still billed (off by default):** `ORCH_STOP_OFF_GUESTS=1` in the orchestrator's settings.\
  Oracle keeps billing an instance whose guest ran `sudo poweroff` until it gets an API `STOP` ([ORACLE.md](ORACLE.md)).\
  With the setting on, each round the watchdog asks, for every Oracle node it reads as stopped, whether Oracle itself still says `RUNNING` and the guest is proven off: the node's own parked marker, and no feed update since.\
  Only then it sends `STOP`. The guest is already off, so nothing is lost. Billing ends within about four minutes of the power-off (120 s of proof, then the next round).\
  The status file gets `stop_off_guests` (`stopped`, `failed` counts), the row says what it did, a failed `STOP` is an alert, and a phone notice goes out when `PISOT_NTFY_TOPIC` is set.\
  Nothing else is stopped: not AWS, not Google, not a working Oracle node.
* **A job with no node awake (off by default):** `ORCH_ALERT_UNSTAFFED_MIN=10` in the orchestrator's settings, with `ORCH_JOBS_URI` (rollout steps: [JOBS.md](JOBS.md#switching-on-the-held-cells-settings)).\
  It alerts, once per job, when a job is `on`, a node was seen running it, and no node has been awake to take it for that many minutes.\
  It never wakes a node, because that costs money; the alert names `job.py wake <id> --wake auto`.
  * **Why:** a crashed node's cells stay locked up to 30 minutes, and the other nodes may be off by then (`docs/TEST_RUNS.md`, "the lease trap").
  * **Asleep:** a node the cloud calls stopped counts at once; any other node counts as awake for 15 minutes after its last report.
  * **Memory:** it only knows jobs it saw running since it started, so a job queued and never started does not alert.

## Status file

After each round it writes a small file saying what it saw.

`watchdog.py` writes this after every round.\
It goes to `ORCH_STATUS_S3_URI` and to `~/.cache/pisot/status_orchestrator.json`:

```json
{"updated_ts": 1800000000, "host": "orch-a1", "shape": "VM.Standard.A1.Flex 2c/12GB",
 "check_interval_sec": 120,
 "watchdog": {"state": "running", "last_check_ts": 1800000000, "started_ts": 1799990000},
 "nodes": [{"name": "oci-prod", "mode": "restart", "provider": "oci", "state": "running",
            "spend_usd": 1.25, "hold": null}],
 "spend_usd": 1.25, "budget_usd": 80, "alerts": []}
```

The dashboard bar turns amber when the file is more than 5 rounds old, and red when there are alerts.\
Without the file it says "not set up".

## Rich fleet feed (`status_fleet.json`, off by default)

When `ORCH_PUBLISH_FLEET=1` is set, `watchdog.py` also publishes `status_fleet.json` beside `status_orchestrator.json` on every round (`120 s`) and republish tick (`30 s`).\
It is public via the bucket's existing `status_*.json` policy, carries no secrets or URIs, and leaves `status_orchestrator.json` unchanged.

* **Top-level fields:** `v` (`1`), `generated_at`, `updated_ts`, `last_check_ts`, `age_sec`, `stale_after_sec` (`300`), `check_interval_sec`, `publish_every_sec`, `host`, `owner`, `lease_expires_ts`, `cpu_pct`, `includes_local`, `jobs_source`, `notes`, `nodes[]`.
* **Per-node fields:** `name`, `cluster`, `provider`, `mode`, `state`, `availability`, `hold`, `hold_by`, `vcpus`, `cpu_pct`, `hourly_usd`, `budget_usd`, `spend_usd`, `remaining_usd`, `wake`, `jobs_enabled`, `queue_enabled`, `disk_free_gb`, `disk_total_gb`, `disk_source`, `last_report_ts`, `report_age_sec`, `feed_updated_ts`, `job`, `idle_poweroff`, `note`.
* **Leak guard:** before upload, the serialized JSON is scanned for `s3://`, `gs://`, `ntfy.sh/`, `ocid1.`, `arn:aws`, `i-<17hex>`, `AKIA`/`ASIA`, and `-----BEGIN`. Any match blocks the upload and raises an alert.
* **IAM permission:** add `arn:aws:s3:::BUCKET/status_fleet.json` to `s3:PutObject` before enabling on a live host.

## Job summary feed (`status_jobs.json`, off by default)

When `ORCH_PUBLISH_JOBS=1` and `ORCH_JOBS_URI` are set, `watchdog.py` reads the job store once per round (`120 s`), shares `store.nodes()` with `status_fleet.json`, and publishes a strict-allowlist `status_jobs.json`.

* **Memory safety:** defaults `PISOT_JOBS_READERS=1` on the orchestrator so the 1 GB swapless micro VM never spawns 8 concurrent `aws` CLIs.
* **Bounded size:** includes all `on` and `stopped` jobs plus the newest `ORCH_JOBS_DONE_LIMIT` (`20`) `done` jobs; `counts` holds the full totals (`on`, `stopped`, `done`, `refused`).
* **Excluded:** `queue`, `program`, `code`, `workdir`, `pip`, `items`, `certs`, `recheck`, `watch`, `settings`, `enum_q`, `note`, cell lists, claims, S3 URIs, and raw error text.
* **IAM permissions:** add `s3:GetObject` on `queue/jobs/spec/*` and `queue/jobs/nodes/*`, `s3:ListBucket` prefixes for both, and `s3:PutObject` on `status_jobs.json`.

## Active/standby multi-orchestrator (off by default)

To run a standby orchestrator (for example, on your laptop) or copy this project without an Oracle VM, turn on `ORCH_LEASE_ENABLED=1` (or set `ORCH_MODE=standby` manually).

* **Per-host feed:** each orchestrator writes only its own public `status_orch_<host_slug>.json` so heartbeats never collide.
* **Atomic lease:** private `leases/orchestrator.json` (`owner`, `session`, `acquired_ts`, `renewed_ts`, `expires_ts`, `ttl_sec=420`) uses conditional S3 `PutObject` (`IfNoneMatch`/`IfMatch`). Only the active lease holder publishes shared `status_*.json`, sends alerts, and starts nodes.
* **Graceful release:** on shutdown, conditional `PutObject` sets `expires_ts: 0` (no `s3:DeleteObject` needed).
* **AWS CLI v1 guard:** `lease.py` probes conditional-write support at startup and stays `standby` if neither `boto3` (`cluster/node/aws_lib.py`) nor AWS CLI `>= 2.17.30` is present.
* **Sleep/wake fencing:** checks both `time.monotonic()` and `time.time()` deltas against the last confirmed renewal before acting or uploading shared feeds.

## CPU line on the bar

The bar shows a small line of the orchestrator machine's own CPU, after the "N/M up" count.\
On desktop the "N parked" words stay beside it; on a phone they are hidden so the bar fits on one line, and the count is in the line's tooltip.

* **Where it comes from:** `watchdog.py` reads `/proc/stat` once a second, whether or not the relay is on.
* **In the status file:** `cpu_pct` (latest), `cpu_hist` (the last 120 readings, newest last), `cpu_hist_ms` (when the last one was taken) and `cpu_step_sec`.
* **In the pulse:** `cpu_pct` only, each second, so the line moves live when the relay is on ([see below](#one-second-pulse-optional-off-by-default)).
* **Without the relay:** the line shows the last two minutes, and moves every `ORCH_PUBLISH_SEC` (30 s by default, [see below](#status-file-refresh)).
* **Where there is no `/proc/stat`** (not Linux), or the watchdog is older than this change, the file has no CPU fields and the bar has no line.
* **Scale:** 0 to at least 20%, so a quiet machine is a low line; the tooltip gives the number and the scale.

## CPU minute log

Oracle may stop a free machine whose CPU stays low for 7 days ([ORACLE.md](ORACLE.md#always-free)).\
This log records the micro's CPU as one average per minute, so we can check that rule against real numbers instead of a guess.\
It is off by default.

* **Turn on:** set `ORCH_CPU_MINUTES=1` in `~/.config/pisot/orchestrator.env`, then restart the service.
* **What is recorded:** the mean busy share of each whole minute, from the same `/proc/stat` readings as the CPU line, so it matches Oracle's one-minute mean.\
  A minute with fewer than 45 readings (start-up, a stall) is skipped.
* **Where:** `~/.cache/pisot/cpu_minutes.jsonl`, or `ORCH_CPU_MINUTES_FILE`.\
  One line per minute, `{"ts":…,"pct":…,"n":…}`: the minute's start (Unix seconds), the mean, and the readings behind it.
* **Size:** about 1,440 lines (roughly 50 KB) a day.\
  It keeps the rule's 7 days plus 1, and drops older lines when it is about a day over.
* **After a restart:** the file is read back, so the window carries on; a minute already in it is not written twice.
* **In the status file:** `cpu_minutes` holds what Oracle's rule would see over the last 7 days.
  * `minutes`, `minutes_expected`, `coverage`: how much of the window is recorded.
  * `median`, `pct`: the median and the 95th percentile of the minutes.
  * `minutes_over`, `share_over`, `need_share`: minutes at or over 20%, and the share the rule needs.
  * `verdict`: `above` if the 95th percentile reaches 20% (not idle by the rule), `below` if not.
  * `daily`: each UTC day (at most 7, newest last, days under 60 recorded minutes left out), as `day`, `minutes`, `pct` (its 95th percentile), `share_over` and `ratio`.
  * `ratio`: a day's `share_over` divided by the share the rule needs. `1` just passes; below `1` that day alone would count as idle.
  * `last24`: the rule applied to the last 24 hours alone (`minutes`, `pct`, `share_over`, `need_share`).
  * `risk`: how near the rule is, from `last24`; left out while under 90% of that day is recorded (see below).
  * `written`, `errors`, `loaded`: counters showing the log ran; `errors` counts failed file writes, and the minutes still reach the status file.
* **On the dashboard:** `daily` is drawn as up to 7 tiny bars under the CPU line, inside the line's own box so the bar does not grow.\
  Each bar is one day's 95th percentile (full height is 40%), newest on the right. There is no text; the tooltip lists the values.
* **Bar colour:** a smooth blend of the day's `ratio`: red at `1` or less, amber at `3` (the `watch` line), green at `8` or more.\
  The stops are `ORCH_BAR_STOPS` in `docs/dashboard.html`. A day with no `ratio` (an older watchdog) is plain green.
* **Risk levels** come from the last 24 hours, never from a window that is under 90% recorded:
  * `ok`: the day has at least 3 times the share of busy minutes the rule needs.
  * `watch`: it passes, but with under 3 times that share.
  * `low`: the last 24 hours alone would count as idle.
  * `idle`: the whole 7-day window already does (this also needs 90% of the window recorded).
* **Warning (`ORCH_CPU_WARN=1`, off by default):** with the log on, each round that finds `watch`, `low` or `idle` keeps an alert on the bar, and sends one `ntfy` message per level until the level changes or the day is `ok` again.\
  It sends nothing while `risk` is missing, and a failure in the check is logged and never stops a round.
* **The rule's numbers** come from `oracle.free_allowance.idle_rule` in `docs/fleet.json`, as in the [keep-alive](#keep-alive-for-the-free-micro).
* **Reading it by hand:** `tail -n 60 ~/.cache/pisot/cpu_minutes.jsonl` on the micro shows the last hour.
* **Not covered:** Oracle's rule also looks at network and memory, and this log records CPU only.\
  Oracle's own metric (`keepalive.py measure`) stays the authority once its policy is approved.

## Status file refresh

The watchdog checks the nodes every `ORCH_CHECK_SEC` (120 s), but uploads the status file more often.\
Between checks it uploads the same node rows again every `ORCH_PUBLISH_SEC` (30 s by default), with a fresh time and CPU line.

* **What moves:** `updated_ts`, the CPU fields, and the dashboard's heartbeat age and orchestrator dot.
* **What does not:** `last_check_ts` and the node rows change only when a check runs, so the file never claims a check that did not happen.
* **A hung check loop still shows:** the bar goes amber with "no check for …" once the last check is older than 5 rounds.
* **Settings:** `ORCH_PUBLISH_SEC=45` changes the step (at least 10); `0`, or a value not below `ORCH_CHECK_SEC`, uploads once per round as before.
* **Cost:** three extra uploads per round, about 2,160 S3 `PUT`s a day, about $0.011 a day.
* **Load:** each upload runs the `aws` command, so the micro's CPU line shows a short bump every 30 s.
* **Diagnostics:** the file gains `publish_every_sec` and `republished` (uploads since the last start), and a failed upload is logged and retried at the next step.

## One-second pulse (optional, off by default)

Without a relay, the bar's dot and the header heartbeat move each time the status file goes up: every 30 s by default ([see below](#status-file-refresh)).\
With a relay, the dot and the heartbeat beat every second, like the nodes' dots.

* **Turn on:** set `ORCH_PULSE_URL` (the relay's base URL) and `ORCH_PULSE_TOKEN` (its node token) in `~/.config/pisot/orchestrator.env`, then restart the service.
* **Keep the token private:** the file is `chmod 600` and outside every checkout; never put the token in git or on a command line.
* **What is sent:** a pulse of about 250 bytes each second: the time, and the watchdog's state and last check.
* **How the page uses it:** the file keeps the node list; the pulse moves only the time and the watchdog fields.
* **Cost:** one more feed on the relay: about 4,300 billable requests a day (86,400 messages at 20 to 1), against the free plan's 100,000 ([cluster/relay/README.md](../cluster/relay/README.md)).
* **A hung loop still shows:** the pulse proves the process is up, not that it still checks. The bar goes amber with "no check for …" once the last check is older than 5 rounds.
* **Diagnostics:** the status file gains `pulse_url` and `pulse` (`feed`, `sent`, `failures`) while it is on, and the log has one line every 5 minutes.
* **Without a token or URL:** nothing changes; a relay that is down only costs the pulse.

## Set it up

These steps install it.

1. **Machine:** create an Ubuntu 24.04 `VM.Standard.A1.Flex` instance (2 OCPU, 12 GB, Always Free) in the Oracle console.\
   Then upgrade the account to pay-as-you-go, so Oracle does not reclaim an idle Always Free machine ([ORACLE.md](ORACLE.md#always-free)).
2. **Software:** on it, clone this repo and run `bash cluster/orchestrator/setup.sh`.\
   It installs the aws, gcloud and oci CLIs and the `pisot-orchestrator` service.
3. **Settings:** fill in `~/.config/pisot/orchestrator.env` (template: `cluster/orchestrator/orchestrator.env.example`).
4. **Cluster files:** copy the files of the clusters it watches into `cluster/ops/clusters/` on it.\
   SSH keys are not needed there.
5. **Sign in:** use the restricted accounts below.\
   Try one round with `python3 cluster/orchestrator/watchdog.py --once --dry-run`, then run `sudo systemctl start pisot-orchestrator`.

The credentials checklist PR walks through each step.

## Restricted permissions

Give the orchestrator only what it uses.\
Each cloud gets its own identity, and none of the laptop's keys.

* **AWS (IAM user with access keys):** reads the status bucket and the markers, writes its own status file, and describes instances.\
  `StartInstances` is needed only for AWS nodes not marked `:watch`.\
  `DescribeVolumes` lets the restart guard see an attached snapshot-inspection volume ([SNAPSHOT_INSPECT.md](SNAPSHOT_INSPECT.md)); without it the guard is blind, and the watchdog says so.

  ```json
  {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Action": ["ec2:DescribeInstances", "ec2:DescribeVolumes"], "Resource": "*"},
    {"Effect": "Allow", "Action": "ec2:StartInstances", "Resource": "arn:aws:ec2:*:*:instance/*",
     "Condition": {"StringLike": {"aws:ResourceTag/pisot-cluster": "*"}}},
    {"Effect": "Allow", "Action": "s3:GetObject",
     "Resource": ["arn:aws:s3:::BUCKET/status_*.json", "arn:aws:s3:::BUCKET/parked/*",
                  "arn:aws:s3:::BUCKET/queue/bark/*"]},
    {"Effect": "Allow", "Action": "s3:DeleteObject",
     "Resource": "arn:aws:s3:::BUCKET/queue/bark/*"},
    {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET",
     "Condition": {"StringLike": {"s3:prefix": ["parked/*", "status_*", "queue/bark/*"]}}},
    {"Effect": "Allow", "Action": "s3:PutObject", "Resource": "arn:aws:s3:::BUCKET/status_orchestrator.json"}]}
  ```

  `ListBucket` makes a missing marker read as "not found" instead of "forbidden".\
  The watchdog treats "forbidden" as unreadable and does not start the node.\
  The `queue/bark/*` lines are for the Bark delete reaper: without them, registered notices cannot be read or cleared and linger on the phone, and the journal says why.
* **GCP (service account with a key file):** a custom role with `compute.instances.get`, `compute.instances.start` and `compute.zoneOperations.get`.\
  Sign in with `gcloud auth activate-service-account --key-file`.
* **Oracle (no key file):** add the orchestrator instance to a dynamic group (`instance.id = '<its OCID>'`).\
  Then add a policy:

  ```
  Allow dynamic-group pisot-orchestrator to read instances in compartment <compartment>
  Allow dynamic-group pisot-orchestrator to use instances in compartment <compartment> where request.permission = 'INSTANCE_POWER_ACTIONS'
  ```

  Oracle cannot allow start without stop.\
  The watchdog sends `STOP` only for the Oracle guest above, and `test_watchdog.py` checks that it is the one call.
* **Nodes:** each node's own S3 key needs `s3:PutObject` on `parked/*` as well as on its status file, so it can park itself.\
  Without it, the watchdog still reads "finished" or "budget" from the feed.

## Keep-alive check for the free micro

Oracle may stop a free machine that stays idle for 7 days ([ORACLE.md](ORACLE.md#always-free)).\
`cluster/orchestrator/keepalive.py` checks that the micro is not idle.\
It only measures: the micro takes no jobs, so it queues nothing.

```
python3 cluster/orchestrator/keepalive.py measure         # read-only: the numbers
```

* **The rule:** it comes from `oracle.free_allowance.idle_rule` in `docs/fleet.json` (20%, 95th percentile, 7 days), which `docs/ORACLE.md` repeats.\
  A test fails if the two disagree.
* **The load it asks for:** the 95th percentile reaches 20% only if more than 5% of the minutes are at or over 20%.\
  It asks for twice that over the last 24 hours, read from Oracle's CPU metric for the machine.
* **No jobs on the micro:** `docs/fleet.json` marks it `takes_jobs: false`.\
  `job.py start` refuses `--node oci-free-micro`, `job.py wake` never starts it, and the keep-alive check queues nothing.\
  If the load falls short, the fix is something the orchestrator itself does, not a job.
* **Not measured yet:** an earlier note said the orchestrator alone gave 60% of the minutes at or over 20%, but no data backed it.\
  Turn on the [CPU minute log](#cpu-minute-log) first, and decide from a week of it.
* **Too little data:** a machine younger than the window has too few minutes to judge, so it decides nothing and exits 5.\
  That is normal on the first day.

## Daily billed cost sync (optional)

`setup.sh` also installs `pisot-billed-sync.service` and `pisot-billed-sync.timer` to run [billed_sync.sh](../cluster/ops/billed_sync.sh) once a day at 12:00 UTC ([BILLED_COST.md](BILLED_COST.md)).\
The timer runs as a separate oneshot job with `Nice=10` so it never blocks `watchdog.py`.\
It stays disabled until `~/.config/pisot/billed.env` exists without `CHANGE-ME`.

Before enabling it on the orchestrator, grant these extra read/publish permissions:

* **AWS:** add `ce:GetCostAndUsage` (resource `*`) and `s3:PutObject` on `arn:aws:s3:::BUCKET/status_billed.json`.\
  `s3:GetObject` on `status_*.json` is already covered.
* **Oracle:** add `Allow dynamic-group pisot-orchestrator to read usage-reports in tenancy`, and set `OCI_AUTH=instance_principal` in `billed.env`.\
  (`usage-data` is rejected by Oracle IAM with `"No permissions found"`.)\
  `cost.py sync` forwards `OCI_AUTH` (or `--oci-auth`) to `oci --auth`.
* **Google:** ensure the orchestrator's GCP identity has `roles/bigquery.jobUser` on the project and `roles/bigquery.dataViewer` (or dataset `READER`) on the billing export dataset.\
  If the orchestrator authenticates via Workload Identity Federation (`gcp-wif.env`), add a drop-in `/etc/systemd/system/pisot-billed-sync.service.d/gcp-keyless.conf` with `EnvironmentFile=/home/ubuntu/.config/pisot/gcp-wif.env` (matching `pisot-orchestrator.service`).
* **Cutover:** disable the laptop's scheduled task (`Pisot billed sync`) once the timer publishes cleanly so Cost Explorer is only called once a day.\
  Disabling it without the next item leaves `status_cost.json` with no publisher (it went stale for two days on 2026-12-26).
* **The cost summary (`status_cost.json`):** the dashboard's per-node money figures come from it, not from `status_billed.json`.\
  `billed_sync.sh` publishes it only when `billed.env` has both `COST_PUBLISH_URI` (`s3://<status bucket>/status_cost.json`) and `COST_LEDGER_URI` (`s3://<status bucket>/cost`).\
  Without them the script says `cost summary NOT published` in the journal and the run stays green.\
  The AWS identity then also needs `s3:ListBucket` (prefix `cost/*`) and `s3:GetObject` on `cost/*`, and `s3:PutObject` on `status_cost.json`.\
  The dashboard flags a summary older than 36 h on each row (`⚠ 42h old`).

## Fable observatory (optional, off)

`setup.sh` also installs `pisot-fable.service` and `pisot-fable.timer`, left disabled.\
They write plain-English cell notes for the dashboard inside a weekly API budget ([FABLE_OBSERVATORY.md](FABLE_OBSERVATORY.md)).

## Tests

Its rules can be tested without any cloud account.

`python3 -m unittest cluster.orchestrator.test_watchdog -v` runs every rule against stub aws, gcloud and oci programs.\
`python3 -m unittest cluster.orchestrator.test_keepalive -v` checks the keep-alive's arithmetic and what it queues, with `oci` and `job.py` replaced.\
`bash cluster/ops/test_ops.sh` covers parking in `stop.sh`, `start.sh` and `teardown.sh`.
