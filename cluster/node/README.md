# Pisot node agent

One small agent runs on every compute node, regardless of cloud provider or whether it is your own PC.\
Behaviour comes from a single config file: `/etc/pisot/node.env` on a system node or `~/.pisot/node.env` on a user-level node (see `node.env.example`).

## Terms

These system and fleet words appear across the agent files and rules below.

| Term | Meaning |
| :--- | :--- |
| `systemd` | Linux service manager that starts, restarts, and stops the node agent. |
| Lease | Temporary lock on a search cell in the S3 queue so two nodes do not duplicate work. |
| Drain | Clean shutdown that checkpoints running pieces and releases leases before exiting. |
| Preemption | Cloud provider reclaiming a Spot or preemptible machine on short notice. |
| `ntfy` | Push-notification service used for phone alerts (listed in [`docs/NOTIFICATIONS.md`](../../docs/NOTIFICATIONS.md)). |

## Files in this folder

This table lists every script, unit file, and test in `cluster/node/`.

| File | Role |
| :--- | :--- |
| `bootstrap.sh` | One-time idempotent setup of a fresh Ubuntu machine (packages, `pisot` user, build, `systemd` unit). |
| `pisot-node.service` | System `systemd` unit; `ExecStartPre` runs `update.sh` and `ExecStart` runs `run.sh`. |
| `pisot-node.user.service` | Same unit for a user service under `~/.pisot`, needing no `sudo`. |
| `update.sh` | Safe self-updater that holds back any update that would discard in-flight work. |
| `run.sh` | Starts the worker, status feed, and cost guard; forwards stop signals; reports exit status. |
| `job_loop.py` | Claims jobs from the shared list when `PISOT_JOBS` is set and launches `run.sh` for each ([`docs/JOBS.md`](../../docs/JOBS.md)). |
| `foreign_watch.py` | Read-only watcher for an external program found by its `systemd` unit name; never signals it ([`docs/TEST_RUNS.md`](../../docs/TEST_RUNS.md)). |
| `aws_lib.py`, `aws_lib.txt` | Installs the pinned AWS library used by the work queue when `PISOT_AWS_LIB=1`. |
| `strays.py` | Detects hand-started searches for the stray guard in `run.sh` and `update.sh`. |
| `wind_down.py` | Runs the idle grace countdown before poweroff and sends the notice with runtime and cost. |
| `node_watch.py` | Sidecar that watches for Spot interruptions and low disk space. |
| `../cost.py` | Started by `run.sh` as `cost.py watch` when `PISOT_COST_LEDGER` is set ([`docs/COST_LEDGER.md`](../../docs/COST_LEDGER.md)). |
| `fleet_done.py` | Elects one node to send the fleet-complete notice. |
| `test_update.py` | Tests for `update.sh` using throw-away git repos. |
| `test_strays.py` | Tests for `strays.py` with a fake process table. |
| `test_run.sh`, `test_run_budget.sh` | Tests for `run.sh` start, stop, and budget handling with stub commands. |
| `test_foreign_watch.py` | Tests for `foreign_watch.py` with a fake `systemctl` and cgroup tree. |
| `test_jobs.py` | Tests for job format, queue listing, and claiming. |
| `test_notices.py` | Tests for phone notices, grace period, and budget warnings. |

## Mode: proof vs speculative

`PISOT_MODE` in `node.env` decides whether a node does proof work or isolated test runs.\
A node with `PISOT_JOBS` set ignores this section because each job declares its own mode ([`docs/JOBS.md`](../../docs/JOBS.md)).

| Mode | Purpose | Data isolation |
| :--- | :--- | :--- |
| `proof` (default) | Production search that claims work from the queue and writes proof results. | Writes to the proof checkpoints and ledger. |
| `speculative` | Test run that never counts toward the proof ([`docs/TEST_RUNS.md`](../../docs/TEST_RUNS.md)). | Uses its own folder and queue; never touches proof data. |

To switch modes, change `PISOT_MODE` (and `PISOT_SPECULATIVE_RUN_ID` for speculative runs) only while drained, then restart.\
Proof checkpoints and ledgers stay untouched on disk so switching back resumes seamlessly; never flip mode on a running node ([`docs/NIMBLE_FLEET_CLEANUP.md`](../../docs/NIMBLE_FLEET_CLEANUP.md)).

## Stopping and starting

A node can stop at any time without losing finished work.\
Before releasing leases, the worker uploads each held cell's checkpoint to `<queue>/ckpt/` (and syncs every `PISOT_CKPT_SYNC_SEC`, default 600 s; `PISOT_CKPT_SYNC=0` disables it).

A node claiming a cell first pulls that remote copy if it is further along than its local copy and archives the local one.\
Released leases let another node pick up work immediately instead of waiting for the 30-minute lease timeout.

### Stop signals

Different signals control how long the node waits for active pieces to checkpoint.

| Signal | Trigger | Drain wait | Behaviour |
| :--- | :--- | :--- | :--- |
| `SIGTERM` | `systemd` stop or cloud preemption | `PISOT_DRAIN_SECONDS` (30 s) | Stops new subtasks, sends `SIGUSR2` every 0.5 s to `enum_q`, checkpoints finished pieces, releases leases, and exits `75`. Unfinished pieces stay queued in the checkpoint. |
| `SIGUSR1` | Planned stop | `PISOT_PATIENT_DRAIN_SECONDS` (180 s) | Same flow with a longer deadline; useful when a piece is checking many `Q` in Python (uninterrupted; 24 s worst case on `aws-east2`, usually instant). |

### Exit codes and drain metrics

Drain metrics (elapsed time, pieces saved/finished/abandoned, and core time lost/idle) go to `worker.log`, the shadow ledger's `run_end` event, `last_drain.json`, and the dashboard node card.

| Exit code | Meaning | `systemd` action |
| :--- | :--- | :--- |
| `0` | Whole job finished | Enters idle grace period |
| `75` | Stopped on request with work remaining | Clean stop |
| `76` | Idle because every remaining cell is leased elsewhere | Never marks job done; enters grace period |
| `77` | Job node found a hand-started copy of its test run | Starts nothing; job loop retries after 1 minute |
| Other | Crash | `systemd` restarts the service |

## Running out of work

An out-of-work node stays online for `PISOT_IDLE_GRACE_MIN` minutes (default 30) before powering off, leaving time to run tests.\
This covers exit `0`, exit `76`, a crash loop, and a restart after a job is already done (see [`docs/NOTIFICATIONS.md`](../../docs/NOTIFICATIONS.md)).

| Action | How | Notes |
| :--- | :--- | :--- |
| Read the notice | Phone `ntfy` message | Shows poweroff time and wait cost (`minutes / 60 * PISOT_HOURLY_USD`). |
| Keep node up | `touch /var/lib/pisot/data/stay_up` | Removing the file starts a fresh countdown. |
| Power off now | `sudo poweroff` | Skips the remaining grace period. |
| Budget cap stop | Automatic at 95% cap | Powers off immediately with no grace period. |

## Updating

`update.sh` runs before every start to bring code up to date safely.\
It fetches `PISOT_REF` and checks it out detached (never `git reset --hard`), keeping results and checkpoints outside tracked files.

| Situation | Action | Notes |
| :--- | :--- | :--- |
| Normal update (no `ENUM_Q_VERSION` change) | Applies immediately | Rebuilds `enum_q` only if `enum_q.c` changed; rolls back on build failure. |
| In-flight tasks + `ENUM_Q_VERSION` changed | Update held | Starts on old code so checkpoints stay resumable; rerun after draining or use `--force`. |
| Hand-started search running (stray) | Update held | Sends one "update held" notice per commit; `--force` overrides. |
| Fetch failure | Starts on existing code | A network error never blocks startup. |

Tests: `python3 -m unittest cluster/node/test_update.py -v` (Linux or WSL).

## AWS library

With `PISOT_AWS_LIB=1`, a node calls S3 from inside Python instead of spawning the `aws` CLI (which added ~0.5 s per call before network time).\
It is off by default; enable it in `node.env` and restart the node.

| Aspect | Behaviour |
| :--- | :--- |
| Install mechanism | `run.sh` calls `aws_lib.py` at startup so both new and existing nodes install without root or redeploy. |
| What is installed | Pinned packages and hashes in `aws_lib.txt` (~40 MB) into `aws_lib/` beside the data folder, once per list version. |
| Left untouched | System Python packages and the `aws` CLI (still used for parked markers and program uploads). |
| Install failure | Logs reason in `aws_lib.log`, falls back to the `aws` CLI, and retries at a later start after at least 10 minutes. |
| Test run check | Run `test.sh <node> start ... --set PISOT_TEST_AWS_LIB=1` and compare with `=0`. |
| Diagnostics | `run.sh` logs `aws library:`; `worker.log` logs `[s3-queue]` showing call path, count, and mean time. |
| S3 outage difference | If finished cells cannot be listed at startup, the library path exits and restarts; the `aws` CLI path treats the list as empty and continues. |

Tests: `cluster/test_aws_lib.py` and section 9 of `cluster/node/test_run.sh`.

## Stray guard

A stray is a search started by hand on a node outside its `systemd` service.\
The guard prevents a second worker from duplicating a test run and prevents updates from changing code under a live hand-started run.

It is on by default (`PISOT_STRAY_GUARD=0` in `node.env` disables it).\
It only inspects the process list and never signals or kills any process.

| Case | Behaviour |
| :--- | :--- |
| Test-run check | Before starting a test run, `run.sh` checks for another `worker.py`, `check_run.py`, `certcheck_run.py`, or `recheck_run.py` with the same `--test-run` id. |
| Job node (`PISOT_JOBS` set) | `run.sh` exits `77` and starts nothing; `job_loop.py` does not count it as a crash and retries after 1 minute. |
| Non-job node | `run.sh` waits for the stray to finish (polling every 30 s, logging every 5 min); a stop signal exits `75`. |
| Update check | `update.sh` holds while any `worker.py`, `enum_q`, or checker runs outside its tree; `update.sh --check` reports it and `--force` overrides. |
| Guard error | Fails open so a broken check never leaves a node idle. |
| Diagnostics | Writes JSON lines to `stray_guard.log` and `stray guard:` lines to `run.sh` logs (script, test-run id, PID, UID; never full command lines). |
| Out of scope | Non-Pisot programs are ignored; a bare proof `worker.py` holds updates but is not matched by the test-run check. |
| Known limit | A job node with no job still powers off after its idle grace period even if a stray is running. |

Tests: `python3 -m unittest cluster.node.test_strays -v` plus stray cases in `test_update.py`, `test_jobs.py`, and `test_run.sh`.
