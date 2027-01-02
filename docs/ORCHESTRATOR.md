# Orchestrator

*Future home: `pisot-fleet`*

The orchestrator is an always-on host (intended: Always Free Oracle A1 VM, [ORACLE.md](ORACLE.md)) that watches compute nodes.
It replaces the removed laptop watchdog (`cluster/all_shards_watchdog.sh`, tag `archive-2026-12`).

- **Restarts preempted nodes:** restarts Spot/preemptible nodes stopped by the cloud.
- **Leaves parked nodes off:** intentionally stopped nodes stay off until `start.sh`.
- **Publishes status:** writes `status_orchestrator.json` for the dashboard bar.
- **Read/start only:** never deploys. Its only optional stop (`ORCH_STOP_OFF_GUESTS=1`) ends billing on an Oracle guest already powered off; for a preemptible machine that means deleting it and keeping its disk.

## Parked nodes

A node is parked when `s3://<status bucket>/parked/<cluster>.json` exists.
Without `PISOT_STATUS_S3_URI`, `stop.sh` warns that a watchdog may restart the node.

| Who | Action |
|---|---|
| `cluster/ops/stop.sh` | Writes "stopped by stop.sh" |
| `cluster/ops/test.sh … end` | Writes "stopped by test.sh end" |
| Node (`run.sh`) | Writes "powered itself off: …" |
| `cluster/ops/start.sh` | Removes marker |
| `cluster/ops/teardown.sh` | Removes marker |

Preemption leaves no marker, so the node restarts.

## When it starts a node

All four checks must pass; anything unreadable blocks start for that round and raises an alert.

1. **Not parked:** no marker.
2. **Feed readable:** node status file parses.
3. **Work left:** not "finished" and under 95% of `PISOT_BUDGET_USD`.
4. **Not a test:** test nodes power off when done.

- **Watch only:** `NAME:watch` in `ORCH_CLUSTERS` reports without starting (use for AWS persistent Spot).
- **Alerts (ntfy):** budget cap, 3 failed starts in a row, unreadable marker/feed (sent once until cleared).
- **Bark deletes:** with `PISOT_BARK_KEY`, checks `queue/bark/` every `ORCH_BARK_POLL_SEC` (default 5 s; `0` = once per round) and deletes below-high notices only after verifying their claim (down, healthy check-in, or TTL). Updates `bark_deletes` counters ([NOTIFICATIONS.md](NOTIFICATIONS.md), "Who deletes a Bark notice").
- **Oracle off-guest stop (`ORCH_STOP_OFF_GUESTS=1`, default off):** if Oracle reports `RUNNING` for a parked node with no feed update since (120 s proof), sends `STOP` (~4 min total). Adds `stop_off_guests` (`stopped`, `failed`); failed `STOP` alerts; notifies if `PISOT_NTFY_TOPIC` is set. Oracle only.
- **Unstaffed job alert (`ORCH_ALERT_UNSTAFFED_MIN=10`, default off):** requires `ORCH_JOBS_URI` ([JOBS.md](JOBS.md#switching-on-the-held-cells-settings)). Alerts on an attempt that was seen running or has a recorded refusal and has no eligible node awake. For a refusal it points to `job.py show`. Otherwise it points to a read-only wake preview. For owner and affinity checks, grant read access to job `claims/` and read/list access to job `where/`.

## Status file

`watchdog.py` writes `ORCH_STATUS_S3_URI` and `~/.cache/pisot/status_orchestrator.json` after each round:

```json
{"updated_ts": 1800000000, "host": "orch-a1", "shape": "VM.Standard.A1.Flex 2c/12GB",
 "check_interval_sec": 120,
 "watchdog": {"state": "running", "last_check_ts": 1800000000, "started_ts": 1799990000},
 "nodes": [{"name": "oci-prod", "mode": "restart", "provider": "oci", "state": "running",
            "spend_usd": 1.25, "hold": null}],
 "spend_usd": 1.25, "budget_usd": 80, "alerts": []}
```

Bar turns amber after 5 missed rounds, red on alerts, or "not set up" if missing.

## Rich fleet feed (`status_fleet.json`, off by default)

With `ORCH_PUBLISH_FLEET=1`, publishes `status_fleet.json` beside `status_orchestrator.json` every round (`120 s`) and republish tick (`30 s`).
Public via `status_*.json`; contains no secrets or URIs.

- **Top-level:** `v` (`1`), `generated_at`, `updated_ts`, `last_check_ts`, `age_sec`, `stale_after_sec` (`300`), `check_interval_sec`, `publish_every_sec`, `host`, `owner`, `lease_expires_ts`, `cpu_pct`, `includes_local`, `jobs_source`, `notes`, `nodes[]`.
- **Per-node:** `name`, `cluster`, `provider`, `mode`, `state`, `availability`, `hold`, `hold_by`, `vcpus`, `cpu_pct`, `hourly_usd`, `budget_usd`, `spend_usd`, `remaining_usd`, `wake`, `takes_jobs`, `spot`, `jobs_enabled`, `queue_enabled`, `disk_free_gb`, `disk_total_gb`, `disk_source`, `last_report_ts`, `report_age_sec`, `feed_updated_ts`, `job`, `idle_poweroff`, `note`.
- **Leak guard:** blocks upload and alerts if JSON matches `s3://`, `gs://`, `ntfy.sh/`, `ocid1.`, `arn:aws`, `i-<17hex>`, `AKIA`/`ASIA`, or `-----BEGIN`.
- **IAM:** add `arn:aws:s3:::BUCKET/status_fleet.json` to `s3:PutObject`.
- **Flex nodes:** for a cluster file with `NODE_SHAPE=flex`, each round also reads `status_flex_<cluster>.json` (next to the node's own feed; needs `s3:GetObject`) and adds `node_shape`, `shape`, `memory_gb`, `market`, `flex_state` (`off`, `searching`, `no_capacity`, `running`, `reclaimed`), `flex_ts` and `flex_attempts` (last 5). The cloud decides `running`/`reclaimed`; the file is only a hint. A missing or unreadable file leaves the fields out. Fixed nodes add no field and no read. The dashboard reads this file, adds nodes it does not know, and draws a card per flex node.

## Job summary feed (`status_jobs.json`, off by default)

With `ORCH_PUBLISH_JOBS=1` and `ORCH_JOBS_URI`, reads the job store once per round (`120 s`), shares `store.nodes()` with `status_fleet.json`, and publishes a strict-allowlist `status_jobs.json`.

- **Memory safety:** defaults `PISOT_JOBS_READERS=1` for 1 GB swapless micro VMs.
- **Bounds:** all `on` and `stopped` jobs plus newest `ORCH_JOBS_DONE_LIMIT` (`20`) `done` jobs; `counts` holds full totals (`on`, `stopped`, `done`, `refused`).
- **Excluded:** `queue`, `program`, `code`, `workdir`, `pip`, `items`, `certs`, `recheck`, `watch`, `settings`, `enum_q`, `note`, cell lists, claims, S3 URIs, raw error text.
- **IAM:** `s3:GetObject` on `queue/jobs/spec/*` and `queue/jobs/nodes/*`, `s3:ListBucket` for both prefixes, `s3:PutObject` on `status_jobs.json`.

## Active/standby multi-orchestrator (off by default)

Enable with `ORCH_LEASE_ENABLED=1` (or manual `ORCH_MODE=standby`).

- **Per-host feed:** writes only `status_orch_<host_slug>.json`.
- **Atomic lease:** `leases/orchestrator.json` (`owner`, `session`, `acquired_ts`, `renewed_ts`, `expires_ts`, `ttl_sec=420`) via conditional `PutObject` (`IfNoneMatch`/`IfMatch`). Only the lease holder publishes shared `status_*.json`, alerts, and starts nodes.
- **Release:** shutdown sets `expires_ts: 0` via `PutObject` (no `s3:DeleteObject` needed).
- **CLI v1 guard:** stays `standby` without `boto3` (`cluster/node/aws_lib.py`) or AWS CLI `>= 2.17.30`.
- **Sleep/wake fencing:** checks `time.monotonic()` and `time.time()` deltas before acting or uploading.

## CPU line on the bar

`watchdog.py` reads `/proc/stat` once per second (no Linux `/proc/stat` = no line).
Scale is 0 to at least 20%.

- **Status file:** `cpu_pct`, `cpu_hist` (last 120), `cpu_hist_ms`, `cpu_step_sec`.
- **Pulse:** sends `cpu_pct` only each second when the relay is on ([see below](#one-second-pulse-optional-off-by-default)).
- **Without relay:** updates every `ORCH_PUBLISH_SEC` (default 30 s).

## CPU minute log

With `ORCH_CPU_MINUTES=1` (default off), records 1-minute CPU means to check Oracle's 7-day idle rule ([ORACLE.md](ORACLE.md#always-free)).
Records CPU only; `keepalive.py measure` remains authoritative.

- **File:** `~/.cache/pisot/cpu_minutes.jsonl` (or `ORCH_CPU_MINUTES_FILE`); `{"ts":…,"pct":…,"n":…}`; skips minutes with <45 readings; ~50 KB/day; keeps 7+1 days; reloads on restart.
- **Rule source:** `cluster/orchestrator/idle_rule.json`.
- **Status file (`cpu_minutes`):** `minutes`, `minutes_expected`, `coverage`, `median`, `pct` (95th), `minutes_over`, `share_over`, `need_share`, `verdict` (`above`/`below` at 20%), `daily` (≤7 UTC days, ≥60 min: `day`, `minutes`, `pct`, `share_over`, `ratio`), `last24`, `risk` (requires ≥90% coverage), `written`, `errors`, `loaded`.
- **Dashboard bars:** up to 7 daily 95th-percentile bars (full = 40%); color blends `ratio` from red (`≤1`) to amber (`3`) to green (`≥8`), stops in `ORCH_BAR_STOPS` (`docs/dashboard.html`).
- **Risk levels (from `last24`):** `ok` (≥3× needed share), `watch` (<3×), `low` (24 h alone idle), `idle` (7-day window idle at ≥90% coverage).
- **Warning (`ORCH_CPU_WARN=1`, default off):** alerts and sends one `ntfy` per level change for `watch`/`low`/`idle`.
- **Inspect:** `tail -n 60 ~/.cache/pisot/cpu_minutes.jsonl`.

## Status file refresh

Checks nodes every `ORCH_CHECK_SEC` (120 s); republishes the same rows with fresh `updated_ts` and CPU every `ORCH_PUBLISH_SEC` (default 30 s, min 10; `0` = once per round).

- **Safety:** `last_check_ts` updates only on real checks, so a hung loop still turns amber after 5 rounds.
- **Cost & load:** ~2,160 extra S3 `PUT`s/day (~$0.011/day); brief CPU bump from `aws` CLI.
- **Diagnostics:** adds `publish_every_sec` and `republished`.

## One-second pulse (optional, off by default)

Set `ORCH_PULSE_URL` and `ORCH_PULSE_TOKEN` in `~/.config/pisot/orchestrator.env` (`chmod 600`, never in git/CLI) and restart.

- **Payload:** ~250 bytes/s (time, watchdog state, last check); node list stays in S3 file.
- **Cost:** ~4,300 billable relay requests/day (86,400 messages at 20:1) vs 100,000 free ([cluster/relay/README.md](../cluster/relay/README.md)).
- **Diagnostics:** adds `pulse_url` and `pulse` (`feed`, `sent`, `failures`); logs every 5 min. Hung loop still turns amber after 5 rounds.

## Set it up

Install the orchestrator on an Always Free Oracle A1 VM.

1. **Machine:** Ubuntu 24.04 `VM.Standard.A1.Flex` (2 OCPU, 12 GB); upgrade to pay-as-you-go to prevent idle reclamation ([ORACLE.md](ORACLE.md#always-free)).
2. **Software:** clone repo and run `bash cluster/orchestrator/setup.sh` (installs CLIs and `pisot-orchestrator`).
3. **Config:** fill `~/.config/pisot/orchestrator.env` (from `cluster/orchestrator/orchestrator.env.example`).
4. **Clusters:** copy watched cluster files to `cluster/ops/clusters/` (no SSH keys needed).
5. **Test & start:** use restricted IAM below; run `python3 cluster/orchestrator/watchdog.py --once --dry-run`, then `sudo systemctl start pisot-orchestrator`.

## Restricted permissions

Grant each cloud only what the orchestrator uses.

- **AWS (IAM user):** `ec2:StartInstances` needed only without `:watch`; `ec2:DescribeVolumes` lets the restart guard spot snapshot volumes ([SNAPSHOT_INSPECT.md](SNAPSHOT_INSPECT.md)). `ListBucket` ensures missing markers return "not found" instead of "forbidden". `queue/bark/*` enables Bark deletion.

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

- **GCP (service account):** `compute.instances.get`, `compute.instances.start`, `compute.zoneOperations.get` via `gcloud auth activate-service-account --key-file`.
- **Oracle (dynamic group):** `instance.id = '<its OCID>'` with:

  ```
  Allow dynamic-group pisot-orchestrator to read instances in compartment <compartment>
  Allow dynamic-group pisot-orchestrator to use instances in compartment <compartment> where request.permission = 'INSTANCE_POWER_ACTIONS'
  ```

  For preemptible nodes, which can only be deleted, it also has (since 2026-12-31):

  ```
  Allow dynamic-group pisot-orchestrator to manage instances in compartment <compartment> where all {request.permission = 'INSTANCE_DELETE', target.resource.tag.pisot-ops.node-delete = 'allowed'}
  Allow dynamic-group pisot-orchestrator to use vnics in compartment <compartment> where any {request.permission = 'VNIC_DELETE', request.permission = 'VNIC_DETACH'}
  Allow dynamic-group pisot-orchestrator to use subnets in compartment <compartment> where request.permission = 'SUBNET_DETACH'
  Allow dynamic-group pisot-orchestrator to use instances in compartment <compartment> where all {request.permission = 'INSTANCE_DETACH_VOLUME', target.resource.tag.pisot-ops.node-delete = 'allowed'}
  Allow dynamic-group pisot-orchestrator to manage volume-attachments in compartment <compartment> where request.permission = 'VOLUME_ATTACHMENT_DELETE'
  Allow dynamic-group pisot-orchestrator to use volumes in compartment <compartment> where request.permission = 'VOLUME_WRITE'
  ```

  Only machines tagged `pisot-ops.node-delete = allowed` can be deleted. `deploy.sh` sets the tag on preemptible machines when the cluster file has `OCI_DELETE_TAG=pisot-ops.node-delete`.

  - **Proven once, on 2026-12-31 (UTC):** a 2-OCPU E3 node powered itself off about 07:36, the orchestrator sent the delete at 07:40, and Oracle said `TERMINATED` by 07:41.
  - **If the delete is refused:** without the last three lines Oracle answers `400 InvalidParameter`, which does not mention permissions.

  Oracle cannot allow start without stop; `test_watchdog.py` checks only the off-guest `STOP` call exists.
- **Nodes:** each node's S3 key needs `s3:PutObject` on `parked/*`.

## Keep-alive check for the free micro

`cluster/orchestrator/keepalive.py measure` is read-only and checks Oracle's idle rule (`cluster/orchestrator/idle_rule.json`: 20%, 95th percentile, 7 days; [ORACLE.md](ORACLE.md#always-free)).

- **Threshold:** needs >5% of minutes ≥20% (checks for 2× over last 24 h via Oracle CPU metric).
- **No jobs:** `ORCHESTRATOR_HOST` in `cluster/node_facts.py` names this machine, so the rule holds on any computer. Another node is kept out with `PISOT_TAKES_JOBS=no` in its cluster file. `job.py` refuses `--node oci-free-micro` and never wakes it.
- **Status:** not measured yet; exit 5 means too little data (normal on day 1).

## Daily billed cost sync (optional)

`setup.sh` installs `pisot-billed-sync.service` and `pisot-billed-sync.timer` (12:00 UTC, `Nice=10`) to run [billed_sync.sh](../cluster/ops/billed_sync.sh) ([BILLED_COST.md](BILLED_COST.md)).
Disabled until `~/.config/pisot/billed.env` exists without `CHANGE-ME`.

- **AWS:** `ce:GetCostAndUsage` (`*`), `s3:PutObject` on `status_billed.json`.
- **Oracle:** `Allow dynamic-group pisot-orchestrator to read usage-reports in tenancy` (`usage-data` fails); set `OCI_AUTH=instance_principal` in `billed.env`. `cost.py sync` forwards `OCI_AUTH` / `--oci-auth`.
- **Google:** `roles/bigquery.jobUser` and `roles/bigquery.dataViewer` (or dataset `READER`). For WIF (`gcp-wif.env`), add `/etc/systemd/system/pisot-billed-sync.service.d/gcp-keyless.conf` with `EnvironmentFile=/home/ubuntu/.config/pisot/gcp-wif.env`.
- **Cost summary (`status_cost.json`):** requires both `COST_PUBLISH_URI` (`s3://<status bucket>/status_cost.json`) and `COST_LEDGER_URI` (`s3://<status bucket>/cost`), plus `s3:ListBucket` (`cost/*`), `s3:GetObject` (`cost/*`), and `s3:PutObject` (`status_cost.json`). Disable laptop task `Pisot billed sync` only after this works (it went stale 2 days on 2026-12-26). Dashboard flags summaries >36 h old.

## Tests

Run these without cloud accounts.

- `python3 -m unittest cluster.orchestrator.test_watchdog -v` (stub `aws`/`gcloud`/`oci`).
- `python3 -m unittest cluster.orchestrator.test_keepalive -v` (stub `oci`/`job.py`).
- `bash cluster/ops/test_ops.sh` (parking in `stop.sh`, `start.sh`, `teardown.sh`).
