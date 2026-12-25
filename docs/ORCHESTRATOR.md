# Orchestrator

The orchestrator is a small always-on VM (intended for Always Free Oracle `A1`, [`docs/ORACLE.md`](ORACLE.md)) that watches cloud nodes, restarts preempted ones, and publishes `status_orchestrator.json` for the dashboard bar.\
It replaces the removed laptop watchdog (`cluster/all_shards_watchdog.sh`, tag `archive-2026-12`), which restarted nodes even when stopped on purpose.

## Responsibilities

The orchestrator strictly reads state and starts preempted nodes; it never stops, deploys, or deletes machines.

| Action | Behaviour |
| :--- | :--- |
| Restart preempted nodes | Restarts Spot/preemptible nodes stopped by the cloud with work remaining. |
| Respect parked nodes | Leaves intentionally stopped ("parked") nodes off until `start.sh` clears their marker. |
| Publish status | Writes `status_orchestrator.json` after every round for the dashboard header bar. |
| Watch-only mode | `NAME:watch` in `ORCH_CLUSTERS` reports state without ever starting (used for AWS persistent Spot). |

## Parked nodes

A parked node has a JSON marker at `s3://<status bucket>/parked/<cluster>.json` recording who stopped it and why.\
Preemptions leave no marker so the node restarts; markers require `PISOT_STATUS_S3_URI` in the cluster file (`stop.sh` warns if absent).

| Actor | Trigger | Marker action |
| :--- | :--- | :--- |
| `cluster/ops/stop.sh` | Any stop (even if already stopped) | Writes `stopped by stop.sh`. |
| `cluster/ops/test.sh ... end` | Poweroff after test | Writes `stopped by test.sh end`. |
| Node agent (`run.sh`) | Done, idle, budget cap, or crash loop poweroff | Writes `powered itself off: ...`. |
| `cluster/ops/start.sh` | Starting node | Deletes marker. |
| `cluster/ops/teardown.sh` | Deleting node | Deletes marker. |

## Restart rules and alerts

A stopped node restarts only when all four conditions pass; anything unreadable fails safe ("do not start") and sends an `ntfy` alert (budget cap, 3 failed starts, or unreadable marker/feed, each sent once until cleared).

| # | Condition | Requirement |
| :--- | :--- | :--- |
| 1 | Not parked | No marker object exists. |
| 2 | Readable feed | Node's `status_*.json` loads cleanly. |
| 3 | Work remaining | Feed is neither finished (0 active, some done) nor `>= 95%` of `PISOT_BUDGET_USD`. |
| 4 | Not a test run | Test nodes power themselves off on completion. |

## Status file format

`watchdog.py` writes `status_orchestrator.json` to `ORCH_STATUS_S3_URI` and `~/.cache/pisot/status_orchestrator.json` after each round.\
The dashboard turns amber past 5 stale rounds, red on alerts, and `not set up` if missing.

```json
{"updated_ts": 1800000000, "host": "orch-a1", "shape": "VM.Standard.A1.Flex 2c/12GB",
 "check_interval_sec": 120,
 "watchdog": {"state": "running", "last_check_ts": 1800000000, "started_ts": 1799990000},
 "nodes": [{"name": "oci-prod", "mode": "restart", "provider": "oci", "state": "running",
            "spend_usd": 1.25, "hold": null}],
 "spend_usd": 1.25, "budget_usd": 80, "alerts": []}
```

## Setup

Follow these five steps on the orchestrator VM (full checklist in the credentials PR).

1. **Create VM:** launch Ubuntu 24.04 `VM.Standard.A1.Flex` (2 OCPU, 12 GB, Always Free) and upgrade Oracle to pay-as-you-go to prevent idle reclamation ([`docs/ORACLE.md`](ORACLE.md#workloads-shapes-and-unverified-prices)).
2. **Install software:** clone repo and run `bash cluster/orchestrator/setup.sh` (installs `aws`, `gcloud`, `oci` CLIs and `pisot-orchestrator` service).
3. **Configure env:** create `~/.config/pisot/orchestrator.env` from `cluster/orchestrator/orchestrator.env.example`.
4. **Copy cluster files:** place watched `cluster/ops/clusters/*.env` files on the VM (no SSH keys needed).
5. **Test and enable:** sign in with the restricted identities below, verify `python3 cluster/orchestrator/watchdog.py --once --dry-run`, then `sudo systemctl start pisot-orchestrator`.

## Restricted permissions

Give the orchestrator dedicated least-privilege identities on each cloud, never laptop keys.\
Each compute node's own S3 key also needs `s3:PutObject` on `parked/*` alongside its status file (without it, the watchdog still detects finished/budget states from the feed).

### AWS (IAM user with access keys)

`StartInstances` is only needed for AWS nodes not marked `:watch`; `ListBucket` ensures missing markers return "not found" rather than "forbidden" (treated as unreadable).

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": "ec2:DescribeInstances", "Resource": "*"},
  {"Effect": "Allow", "Action": "ec2:StartInstances", "Resource": "arn:aws:ec2:*:*:instance/*",
   "Condition": {"StringLike": {"aws:ResourceTag/pisot-cluster": "*"}}},
  {"Effect": "Allow", "Action": "s3:GetObject",
   "Resource": ["arn:aws:s3:::BUCKET/status_*.json", "arn:aws:s3:::BUCKET/parked/*"]},
  {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::BUCKET",
   "Condition": {"StringLike": {"s3:prefix": ["parked/*", "status_*"]}}},
  {"Effect": "Allow", "Action": "s3:PutObject", "Resource": "arn:aws:s3:::BUCKET/status_orchestrator.json"}]}
```

### GCP and Oracle

| Cloud | Identity | Required permissions |
| :--- | :--- | :--- |
| GCP | Service account key (`gcloud auth activate-service-account --key-file`) | Custom role: `compute.instances.get`, `compute.instances.start`, `compute.zoneOperations.get`. |
| Oracle | Instance dynamic group (`instance.id = '<OCID>'`, no key file) | Policy below (Oracle bundles start/stop under `INSTANCE_POWER_ACTIONS`; `test_watchdog.py` verifies watchdog never calls stop). |

```text
Allow dynamic-group pisot-orchestrator to read instances in compartment <compartment>
Allow dynamic-group pisot-orchestrator to use instances in compartment <compartment> where request.permission = 'INSTANCE_POWER_ACTIONS'
```

## Tests

Test every watchdog and parking rule offline with stubs:
- `python3 -m unittest cluster.orchestrator.test_watchdog -v`
- `bash cluster/ops/test_ops.sh`
