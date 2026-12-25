# Cluster scripts (local use)

These Bash scripts run on your own machine (WSL or Linux with `aws`, `gcloud`, or `oci` signed in) to manage compute nodes.\
Each node has one cluster file under `clusters/` specifying its cloud, size, and settings.

## Terms

These short names appear in the commands and provider rules below.

| Term | Meaning |
| :--- | :--- |
| Cluster file | Local `clusters/<name>.env` file (gitignored) holding one node's cloud and `PISOT_*` settings. |
| Held node | Running node paused from proof work so it can take test runs. |
| Drain | Clean stop that checkpoints active work before shutting down. |
| Spot / Preemptible | Discounted spare cloud capacity that the provider can reclaim on short notice. |

## Quick commands

Copy an example file, fill in your local values, and run one of the operations below.

```bash
cp clusters/aws-east2.env.example clusters/aws-east2.env    # then fill it in
./deploy.sh   aws-east2            # create a new node (shows plan and Spot price, asks first)
./release.sh  aws-east2            # start work on a held node (drains nothing if idle)
./stop.sh     aws-east2            # drain cleanly, then power off (billing stops)
./start.sh    aws-east2            # power on; updates itself, then resumes from checkpoints
./update.sh   aws-east2            # drain, restart on newest code (held if it would lose work)
./teardown.sh aws-east2            # archive data locally, then delete everything
./test.sh     local-pc start --t 11 --what ... --learn ... --series ...  # test run; then wait, then end
```

## Common flags and targeting

Several flags work across multiple scripts.\
`deploy.sh` and `teardown.sh` accept only one cluster at a time so spending and deletion stay explicit.

| Option / target | Scope | Effect |
| :--- | :--- | :--- |
| `--yes` | All scripts | Skip confirmation prompts. |
| `--dry-run` | All scripts | Print mutating commands without running them. |
| `--no-wait` | Start / stop scripts | Return without waiting for completion. |
| Multiple clusters or `all` | `stop.sh`, `start.sh`, `update.sh` | Run across several clusters (`all` requires `--yes`; output prefixed `[name]`). |

## Script reference

This table summarizes every management script in `cluster/ops/`.

| Script | Action | Notes |
| :--- | :--- | :--- |
| `deploy.sh` | Creates the machine; first boot installs the agent at `PISOT_REF`. | Refuses if the node already exists. |
| `stop.sh [--now]` | Sends `SIGUSR1` patient drain (up to 210 s), stops service, powers off (`--now` uses 30 s drain). | If SSH fails, cloud stop still shuts down cleanly. |
| `start.sh` | Powers on, waits for active service, prints `[update]` result. | Resumes from checkpoints automatically. |
| `update.sh [--check\|--force]` | Drains and restarts a running node so `update.sh` runs; stopped nodes update on next start. | `--check` only reports; `--force` restarts in-flight tasks. |
| `test.sh <cluster> start\|wait\|end` | Runs a test run on `local-pc` or a held cloud node ([`docs/TEST_RUNS.md`](../../docs/TEST_RUNS.md)). | Leaves `node.env` intact; cloud node stays on `--keep` minutes after finishing. |
| `job.py list\|start\|stop\|wait\|results` | Manages shared S3 jobs ([`docs/JOBS.md`](../../docs/JOBS.md)). | Writes to S3 only; starts no machine unless `--wake` is passed. |
| `teardown.sh [--no-archive]` | Prompts for typed confirmation, drains, archives `data/` to `$ARCHIVE_DIR` (default `~/pisot-archives`) with SHA-256 verification, then deletes. | On AWS, also cancels the persistent Spot request. |

## Providers

Each cluster file picks a cloud or local backend via `PROVIDER`.\
Every `PISOT_*` line in a cluster file is copied to the node's `node.env` (values must be plain, with no spaces or quotes; see `../node/node.env.example`).

| Provider | Machine type | Finding and access | Key rules |
| :--- | :--- | :--- | :--- |
| `PROVIDER=aws` | Persistent Spot instance (stop on interruption) | Tag `pisot-cluster=<name>` or `AWS_NODE_ID`; SSH as `ubuntu` with `AWS_SSH_KEY`. | Cancels Spot request on teardown. |
| `PROVIDER=gcp` | Spot instance (stop on preemption) | Managed by name; SSH via `gcloud compute ssh`. | Standard GCP zone and machine type settings. |
| `PROVIDER=oci` | On-demand by default; Flex shapes take `OCI_OCPUS` and `OCI_MEMORY_GB` | Display name `pisot-<cluster>` or `OCI_NODE_ID`; SSH as `ubuntu` with `OCI_SSH_KEY`. | `OCI_PREEMPTIBLE=1` halves price but deletes on reclaim (needs `PISOT_S3_QUEUE`). Arm shapes (`A1`, `A2`, `A4`) are test-runs-only until parity passes. See [`docs/ORACLE.md`](../../docs/ORACLE.md). |
| `PROVIDER=local` | User-level `systemd` service under `~/.pisot` | Local machine; needs `systemd=true` in WSL. | No `sudo`, no cost, never powers off machine; no autostart unless `LOCAL_AUTOSTART=1`; lowest CPU/IO priority; uses 1/4 cores unless `PISOT_WORKERS` is set; shows as `LOCAL` when `PISOT_STATUS_S3_URI` points to `status_local_pc.json` (also add to `~/.pisot/node.env` if deployed without it). |

## Safety

These guardrails keep private credentials out of git and prevent accidental spending.

| Guardrail | Rule |
| :--- | :--- |
| Private config | `clusters/*.env` is gitignored because it holds account IDs, bucket names, and key paths; commit only `*.env.example` templates. |
| Explicit confirmation | Nothing runs unattended; `deploy.sh` and `teardown.sh` always prompt unless `--yes` is passed. |

## Tests

You can test the full script suite locally with zero cloud access or cost.\
Run `bash test_ops.sh` to exercise all scripts against stub `aws`, `gcloud`, `oci`, `ssh`, and `systemctl` binaries.
