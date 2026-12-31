# Cluster scripts (local use)

*Future home: `pisot-fleet`*

Bash scripts run from your machine (WSL or Linux with `aws`, `gcloud`, or `oci` signed in) to manage compute nodes.
One cluster file per node under `clusters/` holds its location and settings.

```
cp clusters/aws-east2.env.example clusters/aws-east2.env    # fill in values
./deploy.sh   aws-east2            # create node (shows plan and Spot price, asks first)
./release.sh  aws-east2            # start work on a held node
./stop.sh     aws-east2            # drain cleanly, power off (billing stops)
./start.sh    aws-east2            # power on, self-update, resume from checkpoints
./update.sh   aws-east2            # drain, restart on newest code (holds if work would be lost)
./teardown.sh aws-east2            # archive data locally, then delete everything
./test.sh     local-pc start --t 11 --what ... --learn ... --series ...  # then `wait`, `end`
```

Common flags: `--yes` (no prompts), `--dry-run` (print commands, run nothing), `--no-wait`.
`stop`, `start`, and `update` accept multiple clusters or `all` (requires `--yes`; output prefixed `[name]`).
`deploy` and `teardown` take exactly one cluster.

## Scripts

These scripts deploy, configure, run, inspect, and remove nodes.

| Script | Purpose | Key flags |
|---|---|---|
| `deploy.sh` | Create node at `PISOT_REF` | `--yes`, `--dry-run` |
| `node.sh` | Describe, acquire, release any node | `describe all` |
| `stop.sh` | Drain and power off | `--now`, `--skip-grace` |
| `start.sh` | Power on and wait | `--expect-commit` |
| `set_env.sh` | Set one `node.env` line | `--skip-grace`, `--dry-run` |
| `update.sh` | Drain and self-update | `--check`, `--force` |
| `test.sh` | Run test on held/PC node | `start`, `wait`, `end` |
| `job.py` | Manage shared job list | `status`, `fleet`, `start` |
| `config_store.py` | S3 cluster config backup | `push`, `pull`, `diff` |
| `disk_sizes.py` | Update `docs/fleet.json` disks | `--write` |
| `snapshot_volume.py` | Attach/detach snapshot volume | `attach`, `detach` |
| `snapshot_mount_setup.sh` | Allow read-only snapshot mount | `--remove` |
| `teardown.sh` | Archive `data/` and delete | `--no-archive` |

- **Details:** `stop.sh` sends `SIGUSR1` (210 s; `--now` 30 s) or falls back to cloud stop; `job.py config set|show|clear` edits live settings (`docs/LIVE_SETTINGS.md`); `set_env.sh` validates `PISOT_JOBS_STAY_FOR_HELD_MIN` (0–120) and `PISOT_ASTRA_WALK` (`python`/`fast`), refuses stopped nodes, and requires mirroring to the cluster file; `test.sh` leaves `node.env` untouched ([docs/TEST_RUNS.md](../../docs/TEST_RUNS.md)); `job.py` reads public feeds first and supports `--wake auto`, `--pick-only`, and `where <job>` ([docs/JOBS.md](../../docs/JOBS.md)); `config_store.py verify-privacy` requires anonymous HTTP `403` before upload; `disk_sizes.py` runs in WSL with `docs/disk_ids.local.json` ([docs/DASHBOARD.md](../../docs/DASHBOARD.md), "Frozen disks"); `snapshot_volume.py` asks first ([docs/SNAPSHOT_INSPECT.md](../../docs/SNAPSHOT_INSPECT.md)); `teardown.sh` archives to `$ARCHIVE_DIR` (`~/pisot-archives`) with verified sha256 and cancels AWS persistent Spot requests.

## The grace period guard

Out-of-work nodes stay up `PISOT_IDLE_GRACE_SEC` (default 45 s) so a retry lands on them ([cluster/node/README.md](../node/README.md), "Running out of work").
`stop.sh`, `teardown.sh`, and `test.sh <cluster> end` check over SSH and refuse during that wait.

- **Detection:** `grace_guard` in `lib.sh` checks for `wind_down.py`. It does not cover the gap before `wind_down.py` starts (report, fleet check, results copy).
- **Override:** `--skip-grace`, for a budget cap or abandon rule (note it in the report).
- **Unreachable or dry run:** never refused.

## Providers

The cluster file selects the provider.
Every `PISOT_*` line (plain values: no spaces or quotes) is written to `node.env` (see `../node/node.env.example`).

- **`PROVIDER=aws`:** persistent Spot instance, stop on interruption, found by tag `pisot-cluster=<name>` (or `AWS_NODE_ID`). SSH as `ubuntu` with `AWS_SSH_KEY`.
- **`PROVIDER=gcp`:** Spot instance, stop on preemption. SSH via `gcloud compute ssh`.
- **`PROVIDER=oci`:** Oracle Cloud ([docs/ORACLE.md](../../docs/ORACLE.md)). Flex shapes take `OCI_OCPUS` and `OCI_MEMORY_GB`. On demand by default; `OCI_PREEMPTIBLE=1` halves the price and needs `PISOT_S3_QUEUE`; a stop then deletes the machine and keeps its disk, and `start.sh` makes a new machine from it (`oci_disks.sh` lists and deletes kept disks). Found by display name (default `pisot-<cluster>`) or `OCI_NODE_ID`. SSH as `ubuntu` with `OCI_SSH_KEY`. Arm shapes (A1, A2, A4) are test-only until parity passes.
- **`PROVIDER=local`:** user-level systemd unit under `~/.pisot`. No sudo, no cost, never powers off. No autostart unless `LOCAL_AUTOSTART=1` (needs `systemd=true` in WSL). Stopping WSL drains cleanly. Lowest CPU/disk priority; quarter of cores unless `PISOT_WORKERS` is set. Set `PISOT_STATUS_S3_URI` to `status_local_pc.json` to show as `LOCAL`.

## Confirming a start without SSH (`START_WAIT=node`, the default)

Since 2026-12-25, `start.sh` waits for the node's own S3 signal instead of SSH (about 21 s vs 30 s on `aws-west2`; each WSL SSH call costs ~2.5 s).
Set `START_WAIT=ssh` for the old SSH checks.

- **Signal:** `run.sh` writes `s3://<status bucket>/queue/up/<node>.json` (`boot_id`, `up_ts`, `commit`) once per boot in the background (10 s limit). `PISOT_UP_MARKER=0` disables it.
- **Freshness:** counts when `up_ts` is no older than start minus `START_NODE_SKEW` (default 5 s).
- **Polling:** one `aws s3 cp` per `START_POLL` s, up to `START_NODE_WAIT` (default 90 s). Replaces `wait_state`, `wait_ssh`, `wait_service`, and `show_update_line`.
- **Fallback:** no `PISOT_STATUS_S3_URI`, timeout (including older nodes held back from updating), or an already-starting node falls back to SSH with a warning.
- **Proves:** `run.sh` started after your command at the reported commit. Does not prove worker health or show `[update]`.
- **Trace:** `PISOT_START_TRACE` logs `wait_node_signal`.

```
./start.sh aws-east2                  # node signal (default)
START_WAIT=ssh ./start.sh aws-east2   # SSH checks
```

### Hearing the node as a push (`START_PUSH=1`)

Off by default. Adds an ntfy push to avoid the ~2–4 s S3 poll lag from WSL (estimated from call cost, not yet measured on a real node).

- **Node:** with `PISOT_UP_PUSH=1` and `PISOT_NTFY_TOPIC`, `run.sh` posts `up node=<name> boot=<id> ts=<epoch> commit=<hash>` to `https://ntfy.sh/<PISOT_NTFY_TOPIC>-up` once per boot (background, best effort).
- **Laptop:** `start.sh` opens `curl -sN .../<topic>-up/json?since=<start - skew>` before cloud start; first matching message wins. S3 poll joins after `START_PUSH_HEAD` (default 20 s) or stream end.
- **Why not `started`:** sent after self-test; lacks boot id and timestamp.
- **Tradeoff:** if the node lacks `PISOT_UP_PUSH`, noticing "up" takes up to `START_PUSH_HEAD` s longer.
- **Off/override:** missing topic, missing `curl` (`START_PUSH_CURL`), or `START_WAIT!=node` uses plain S3 poll. `START_PUSH_SERVER` overrides the server.
- **Cleanup:** `curl` is time-limited and killed on exit.
- **Trace:** `PISOT_START_TRACE` logs `wait_node_push` (`push,ok`, `s3_first,ok`, or `timeout`); topic is never logged.

```
START_WAIT=node START_PUSH=1 ./start.sh aws-east2
```

## One SSH connection per node (`SSH_REUSE`)

On by default to avoid paying ~2.5 s per WSL SSH call (`SSH_REUSE=0` disables it).
Applies to `node_ssh` and `node_scp_from` on AWS and Oracle only; GCP (`gcloud compute ssh`) and local are unchanged.

- **Settings:** OpenSSH `ControlMaster=auto`, `ControlPersist=60` (`SSH_CONTROL_PERSIST`).
- **Sockets:** `~/.cache/pisot/ssh/<cluster>-%C` (mode `700`), or `/tmp/pisot-ssh-<uid>` if `$HOME` would push the path past ~103 chars.
- **Stale sockets:** `node_start`, `node_stop_cloud`, and `node_terminate` run `ssh -O exit` first. Preemption/watchdog stops wait for `ServerAliveInterval` (15 s) or `ControlPersist` (60 s); if hung, run `SSH_REUSE=0` or remove `~/.cache/pisot/ssh/<cluster>-*`.
- **Saving:** ~0.1 s for follow-up calls (inferred, not measured).

## Safety

These rules prevent secret leaks and accidental spend.

- **`clusters/*.env` is gitignored:** holds account IDs, bucket names, and key paths. Never commit it; track only `*.env.example`.
- **Manual trigger:** nothing runs by itself. `deploy` and `teardown` ask unless `--yes`.

## Tests

Run `bash test_ops.sh` to test against stub `aws`, `gcloud`, `oci`, `ssh`, and `systemctl` with no cloud account or cost.
