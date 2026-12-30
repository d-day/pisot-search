# Cluster scripts (local use)

Bash scripts you run from your own machine (WSL or Linux with `aws` / `gcloud` / `oci` signed in) to
manage the compute nodes.\
One **cluster file** per node under `clusters/` says where it lives
and what it runs.

```
cp clusters/aws-east2.env.example clusters/aws-east2.env    # then fill it in
./deploy.sh   aws-east2            # create a new node (shows the plan and Spot price, asks first)
./release.sh aws-east2             # start work on a held node (drains nothing if idle)
./stop.sh     aws-east2            # drain cleanly, then power off (billing stops)
./start.sh    aws-east2            # power on; it updates itself, then resumes from checkpoints
./update.sh   aws-east2            # drain, restart on the newest code (held if it would lose work)
./teardown.sh aws-east2            # save its data locally, then delete everything
./test.sh     local-pc start --t 11 --what ... --learn ... --series ...  # a test run; then `wait`, then `end` (also on a held cloud node)
```

Common options: `--yes` (no prompts), `--dry-run` (print the mutating commands, run nothing),
`--no-wait`.\
`stop`, `start`, `update` also accept several clusters or `all` (needs `--yes`;
output is prefixed `[name]`).\
`deploy` and `teardown` take exactly one cluster, so you choose
where money is spent and what is deleted.

| Script | Does | Notes |
|---|---|---|
| `deploy.sh` | Creates the machine; first boot installs the agent from the repo at `PISOT_REF`. | Refuses if the node exists. |
| `stop.sh [--now] [--skip-grace]` | `SIGUSR1` patient drain (up to 210s), stop service, power off.<br>`--now` = 30s drain like a preemption. | If SSH is unreachable, the cloud stop still shuts down gracefully.<br>Refuses a node in its grace period unless `--skip-grace` (below). |
| `start.sh` | Powers on, waits until the service is active, shows the `[update]` result. | |
| `job.py config set NAME=VALUE` | Changes one of ten node settings from the bucket (five at once, five at the next job), for every node or one (`--node`), with no node touched. `config show` says who has applied it, `config clear` undoes it. | Whole numbers in a fixed range, checked before anything is written; a phone notice goes out. `docs/LIVE_SETTINGS.md`. |
| `set_env.sh KEY=VALUE` | Sets one `node.env` line on a running node, then restarts its service. | Any name of capitals, digits and underscores; a value of letters, digits and `. _ / : , @ % + = -` only.<br>`PISOT_JOBS_STAY_FOR_HELD_MIN` (0 to 120) and `PISOT_ASTRA_WALK` (`python` or `fast`) are also checked.<br>Drains first, like `update.sh`; refuses a node in its grace period unless `--skip-grace`.<br>A stopped node is refused: start it first.<br>Add the line to the cluster file too, or a redeploy drops it. |
| `update.sh [--check\|--force]` | Running node: drain and restart so the safe updater runs.<br>Stopped node: updates at next start. | `--check` only reports.<br>`--force` restarts in-flight tasks. |
| `test.sh <cluster> start\|wait\|end` | Test run on this machine's node or a held cloud node ([docs/TEST_RUNS.md](../../docs/TEST_RUNS.md)). | Leaves `node.env` alone.<br>A cloud node stays on `--keep` minutes after a run.<br>`end` refuses a node in its grace period unless `--skip-grace`. |
| `job.py status\|fleet\|list\|start\|stop\|wait\|results` | Work for the nodes that take jobs, of every kind `test.sh` has and more ([docs/JOBS.md](../../docs/JOBS.md)). | `status` and `fleet` read public HTTPS feeds first; other commands use S3.<br>Starts no machine unless you add `--wake`.<br>`--wake auto` lets the system pick the node; `--pick-only` shows the pick and writes nothing.<br>`where <job>` says which node holds a job's data. |
| `config_store.py verify-privacy\|push\|pull\|diff` | Back up and rebuild non-secret cluster settings and IDs in private S3 `config/<cluster>.json`. | Fail-closed on unknown keys/secrets; requires anonymous HTTP `403` before upload. |
| `disk_sizes.py [--write]` | Reads how much data each frozen disk holds and records it in `docs/fleet.json` ([docs/DASHBOARD.md](../../docs/DASHBOARD.md), "Frozen disks"). | Lists and describes snapshots only, which is free.<br>Run it in WSL; it needs `docs/disk_ids.local.json` and prints no id. |
| `snapshot_volume.py attach\|detach\|status` | Makes, attaches and removes a snapshot volume. | Asks first; costs cents.<br>[Details](../../docs/SNAPSHOT_INSPECT.md). |
| `snapshot_mount_setup.sh <cluster>` | Lets one node mount it read-only. | Off by default.<br>`--remove` undoes it. |
| `teardown.sh [--no-archive]` | Typed confirmation; drains; copies `data/` to `$ARCHIVE_DIR` (default `~/pisot-archives`) with a verified sha256; then deletes. | AWS also cancels the persistent Spot request. |

## The grace period guard

A node that ran out of work stays up for `PISOT_IDLE_GRACE_SEC` seconds (default 45) so a job started again right after a failed run lands on it ([cluster/node/README.md](../node/README.md), "Running out of work").\
`stop.sh`, `teardown.sh` and `test.sh <cluster> end` check for that wait over SSH and refuse to power the node off or delete it.

- **How it tells:** `grace_guard` in `lib.sh` looks for the node's `wind_down.py` process, which runs only during the wait.\
  It does not see the gap between the end of the work and the start of that wait (the report, the fleet check, a results copy).
- **Override:** `--skip-grace`. Use it for a budget cap or an abandon rule, and say so in the report.
- **Unreachable node:** not refused. A stop must still work when SSH is down.
- **Dry run:** never refused.

## Providers

The scripts work with several kinds of machine, chosen in the cluster file.

* `PROVIDER=aws`: persistent Spot instance, stop on interruption, found by tag `pisot-cluster=<name>`
  (or set `AWS_NODE_ID` to manage an existing machine).\
  SSH as `ubuntu` with `AWS_SSH_KEY`.
* `PROVIDER=gcp`: Spot instance, stop on preemption.\
  SSH via `gcloud compute ssh`.
* `PROVIDER=oci`: Oracle Cloud.\
  Setup, sizes and prices are in [docs/ORACLE.md](../../docs/ORACLE.md).
  * **Shape:** any; Flex shapes also take `OCI_OCPUS` and `OCI_MEMORY_GB`.
  * **Market:** on demand by default.\
    `OCI_PREEMPTIBLE=1` halves the price, but a reclaimed node is
    deleted, so it needs `PISOT_S3_QUEUE`.
  * **Finding it:** by display name (default `pisot-<cluster>`), or set `OCI_NODE_ID`.\
    SSH as
    `ubuntu` with `OCI_SSH_KEY`.
  * **Arm shapes (A1, A2, A4):** test runs only until the parity test passes.
* `PROVIDER=local`: this machine, as a user-level systemd service under `~/.pisot`.
  * **Safe by default:** no sudo, no cost, and it never powers the machine off.
  * **No autostart:** it does not start when WSL or the PC boots; `LOCAL_AUTOSTART=1` in the
    cluster file turns that on.\
    Needs `systemd=true` in WSL.
  * **Stopping:** "stop" stops the service, so shutting WSL down also stops it (cleanly, within the drain time).
  * **Load:** lowest CPU and disk priority, a quarter of the cores unless `PISOT_WORKERS` says otherwise.
  * **Dashboard:** with `PISOT_STATUS_S3_URI` set to `status_local_pc.json` in the status bucket, it
    shows as `LOCAL`.\
    A node deployed without that line needs it added to `~/.pisot/node.env` too.

Every `PISOT_*` line in a cluster file is written to the node's `node.env`
(values must be plain: no spaces or quotes).\
See `../node/node.env.example` for what each means.

## Confirming a start without SSH (`START_WAIT=node`, the default)

`start.sh` used to confirm a start over SSH: wait for SSH, ask systemd, read the `[update]` line.\
Each SSH call from WSL costs about 2.5 s, even when it works.

`start.sh` now waits for the node's own signal instead. It is the default since 2026-12-25; `START_WAIT=ssh` goes back to the SSH checks.\
Measured on `aws-west2`: `start.sh` took 21 s this way, against about 30 s over SSH.

* **The signal:** `run.sh` writes `s3://<status bucket>/queue/up/<node>.json` once per boot.
  It holds `boot_id`, `up_ts` and `commit`.
  It is a background write with a 10 s limit, like the parked marker. `PISOT_UP_MARKER=0` in `node.env` turns it off.
* **Fresh only:** the signal counts when `up_ts` is not older than this start command (minus `START_NODE_SKEW`, default 5 s).
  A marker left by an earlier boot is ignored.
* **Polling:** one `aws s3 cp` per `START_POLL` seconds, for at most `START_NODE_WAIT` seconds (default 90).
  It replaces `wait_state`, `wait_ssh`, `wait_service` and `show_update_line`.
* **Fallback:** with no `PISOT_STATUS_S3_URI`, no fresh signal in time, or a node that was already starting, `start.sh` warns and uses SSH as before.
* **What it proves:** `run.sh` started on a boot after your command, at the commit shown.
  It does not read the `[update]` line, and it does not prove the worker is healthy.
* **Trace:** with `PISOT_START_TRACE`, the wait is recorded as `wait_node_signal`.

```
./start.sh aws-east2                  # the node's signal (default)
START_WAIT=ssh ./start.sh aws-east2   # the SSH checks
```

A node writes the marker only once it runs this code. A node whose update is held back runs older code: the wait then times out after `START_NODE_WAIT` (90 s) and falls back to SSH.

### Hearing the node as a push (`START_PUSH=1`)

With `START_WAIT=node`, the S3 poll notices "up" 2-4 s late, because each `aws` call from WSL costs about 2 s.\
`START_PUSH=1` adds a push, so the laptop hears the node the moment it says so. It is off by default.
The 2-4 s saving is an estimate from that call cost; it has not been measured on a real node.

* **Node side:** with `PISOT_UP_PUSH=1` and `PISOT_NTFY_TOPIC` in `node.env`, `run.sh` posts one message per boot.
  It goes to the topic `<PISOT_NTFY_TOPIC>-up` on `https://ntfy.sh`, so the phone's own topic never buzzes.
  The text is `up node=<name> boot=<id> ts=<epoch> commit=<hash>`, sent right after the up marker is queued, in the background, best effort.
* **Why not the `started` notice:** it is sent after the self-test and carries no boot id or time, so it arrives later than the up marker.
* **Laptop side:** `start.sh` opens `curl -sN .../<topic>-up/json?since=<start time - skew>` before the cloud start.
  The topic comes from the cluster file's `PISOT_NTFY_TOPIC`. The first message for this node with `ts` not older than the start command wins.
* **Fallback:** the S3 poll joins after `START_PUSH_HEAD` seconds (default 20), or at once if the stream ends.
  Whichever answers first wins; with neither, SSH is used as before.
* **Cost of the head start:** if the node never sends the push (`PISOT_UP_PUSH` unset) and boots in under `START_PUSH_HEAD` s, "up" is noticed up to that much later than plain `START_WAIT=node`.
* **Without it:** no topic in the cluster file, no `curl` (`START_PUSH_CURL`), or `START_WAIT` not `node` all mean the plain S3 poll. `START_PUSH_SERVER` changes the server.
* **Cleanup:** the `curl` stream has a time limit and is killed when `start.sh` ends, however it ends.
* **Trace:** `PISOT_START_TRACE` records `wait_node_push` (`push,ok`, `s3_first,ok` or `timeout`). The topic is never logged.

```
START_WAIT=node START_PUSH=1 ./start.sh aws-east2
```

A node needs a code update and `PISOT_UP_PUSH=1` before it sends the push.

## One SSH connection per node (`SSH_REUSE`)

The scripts make many SSH calls to a node (`wait_ssh`, `wait_service`, `show_update_line`, drains).\
Each new connection costs about 2.5 s from WSL, so the scripts now share one connection per node.

It is on by default. `SSH_REUSE=0` goes back to a new connection every call.

* **What:** OpenSSH `ControlMaster=auto`, `ControlPersist=60` (`SSH_CONTROL_PERSIST` changes the seconds).
  It applies to `node_ssh` and `node_scp_from` on AWS and Oracle nodes only.
  GCP (`gcloud compute ssh`) and the local node are unchanged.
* **Where:** sockets are `~/.cache/pisot/ssh/<cluster>-%C`, folder mode `700`.
  `%C` is a hash of the node's address, so a new address never meets an old connection.
  If `$HOME` is so long that the path would pass about 103 characters, the folder is `/tmp/pisot-ssh-<uid>` instead.
* **Stale connections:** `node_start`, `node_stop_cloud` and `node_terminate` first close the node's connection (`ssh -O exit`).
  A node that is stopped by something else (a preemption, the watchdog) leaves its connection until `ServerAliveInterval` (15 s) notices or `ControlPersist` (60 s) ends it.
  If a call hangs after such a stop, run `SSH_REUSE=0` once or delete `~/.cache/pisot/ssh/<cluster>-*`.
* **Saving:** the 2nd and later calls should cost about 0.1 s instead of 2.5 s.
  That figure is inferred from the measured cost of one connection, not measured with reuse on.

## Safety

These points keep private details out of git and stop surprise costs.

* `clusters/*.env` is gitignored: it holds account ids, bucket names and key paths.\
  Never commit
  it; only `*.env.example` files (placeholders) are tracked.
* Nothing here runs by itself.\
  `deploy` and `teardown` always ask unless you pass `--yes`.

## Tests

The scripts can be tested without any cloud account or cost.

`bash test_ops.sh` runs everything against stub `aws`/`gcloud`/`oci`/`ssh`/`systemctl` programs: no
account, no machine, no cost.
