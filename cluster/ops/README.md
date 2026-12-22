# Cluster scripts (local use)

Bash scripts you run from your own machine (WSL or Linux with `aws` / `gcloud` signed in) to
manage the compute nodes. One **cluster file** per node under `clusters/` says where it lives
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
`--no-wait`. `stop`, `start`, `update` also accept several clusters or `all` (needs `--yes`;
output is prefixed `[name]`). `deploy` and `teardown` take exactly one cluster, so you choose
where money is spent and what is deleted.

| Script | Does | Notes |
|---|---|---|
| `deploy.sh` | Creates the machine; first boot installs the agent from the repo at `PISOT_REF`. | Refuses if the node exists. |
| `stop.sh [--now]` | `SIGUSR1` patient drain (up to 210s), stop service, power off. `--now` = 30s drain like a preemption. | If SSH is unreachable, the cloud stop still shuts down gracefully. |
| `start.sh` | Powers on, waits until the service is active, shows the `[update]` result. | |
| `update.sh [--check\|--force]` | Running node: drain and restart so the safe updater runs. Stopped node: updates at next start. | `--check` only reports. `--force` restarts in-flight tasks. |
| `test.sh <cluster> start\|wait\|end` | Test run on this machine's node or a held cloud node ([docs/TEST_RUNS.md](../../docs/TEST_RUNS.md)). | Leaves `node.env` alone. A cloud node stays on `--keep` minutes after a run. |
| `teardown.sh [--no-archive]` | Typed confirmation; drains; copies `data/` to `$ARCHIVE_DIR` (default `~/pisot-archives`) with a verified sha256; then deletes. | AWS also cancels the persistent Spot request. |

## Providers

* `PROVIDER=aws`: persistent Spot instance, stop on interruption, found by tag `pisot-cluster=<name>`
  (or set `AWS_NODE_ID` to manage an existing machine). SSH as `ubuntu` with `AWS_SSH_KEY`.
* `PROVIDER=gcp`: Spot instance, stop on preemption. SSH via `gcloud compute ssh`.
* `PROVIDER=local`: this machine. A user-level systemd service under `~/.pisot`; no sudo, no
  cost, never powers the machine off, and does not start by itself when WSL or the PC boots (`LOCAL_AUTOSTART=1` in the cluster file turns that on). Needs `systemd=true` in WSL. "Stop" is the service, so
  shutting WSL down also stops it (cleanly, within the drain time). It runs at the lowest CPU and disk priority and uses a quarter of the cores unless
  `PISOT_WORKERS` says otherwise. With `PISOT_STATUS_S3_URI` set to `status_local_pc.json` in the
  status bucket, the dashboard shows it as `LOCAL`. A node deployed without that line needs it
  added to `~/.pisot/node.env` as well.

Every `PISOT_*` line in a cluster file is written to the node's `node.env`
(values must be plain: no spaces or quotes). See `../node/node.env.example` for what each means.

## Safety

* `clusters/*.env` is gitignored: it holds account ids, bucket names and key paths. Never commit
  it; only `*.env.example` files (placeholders) are tracked.
* Nothing here runs by itself. `deploy` and `teardown` always ask unless you pass `--yes`.

## Tests

`bash test_ops.sh` runs everything against stub `aws`/`gcloud`/`ssh`/`systemctl` programs: no
account, no machine, no cost.
