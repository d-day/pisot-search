# Pisot node agent

Future home: pisot-fleet

One small agent runs on every compute node (cloud or local PC).
Behaviour comes from `/etc/pisot/node.env` (`~/.pisot/node.env` for user-level nodes); see `node.env.example`.
Phone notices are listed in `docs/NOTIFICATIONS.md`.

## Files

These files make up the node agent and its tests.

- **`bootstrap.sh`:** idempotent Ubuntu setup (packages, `pisot` user, build, systemd unit).
- **`pisot-node.service`:** system unit (`ExecStartPre`: `update.sh`; `ExecStart`: `run.sh`).
- **`pisot-node.user.service`:** user-level unit under `~/.pisot` (no sudo).
- **`cloud_init_once.sh`:** skips cloud-init on later AWS boots (called last by `bootstrap.sh`).
- **`update.sh`:** safe self-update; holds back if it would discard in-flight work.
- **`run.sh`:** runs worker, status feed, and cost guard; forwards stops; reports exit.
- **`cloud_stop.py`:** asks Oracle to stop billing right before poweroff; no-op elsewhere.
- **`job_loop.py`:** pulls jobs when `PISOT_JOBS` is set, calling `run.sh` per job (`docs/JOBS.md`).
- **`foreign_watch.py`:** read-only watch for an external systemd unit (`docs/TEST_RUNS.md`).
- **`aws_lib.py`, `aws_lib.txt`:** installs pinned AWS library when `PISOT_AWS_LIB=1`.
- **`strays.py`:** finds hand-started searches for the stray guard in `run.sh` and `update.sh`.
- **`wind_down.py`:** idle grace countdown and power-off notice.
- **`node_watch.py`:** sidecar for spot interruption and disk-space notices.
- **`../cost.py`:** `cost.py watch` cost ledger when `PISOT_COST_LEDGER` is set (`docs/COST_LEDGER.md`).
- **`fleet_done.py`:** picks one node to announce fleet completion.
- **`test_update.py`:** `update.sh` tests with throw-away git repos.
- **`test_strays.py`:** `strays.py` tests with a fake process table.
- **`test_run.sh`, `test_run_budget.sh`:** `run.sh` start/exit tests with stubs.
- **`test_foreign_watch.py`:** `foreign_watch.py` tests with fake systemctl/cgroup.
- **`test_jobs.py`:** job format, list, and loop tests.
- **`test_notices.py`:** phone notice, grace, and budget warning tests.
- **`test_cloud_stop.py`:** `cloud_stop.py` tests with fake Oracle and `openssl`.
- **`test_cloud_init_once.py`:** `cloud_init_once.sh` and `bootstrap.sh` call tests.

## Faster boots

`cloud-init` is the cloud's first-boot helper.
After first boot on AWS, it costs ~2.5 s per start (inferred from `systemd-analyze blame`: `cloud-init-local` 2.05 s, `cloud-init` 0.35 s, `cloud-final` 0.26 s, `cloud-config` 0.25 s; not measured with this change).
At the end of setup, `bootstrap.sh` runs `cloud_init_once.sh` to write `/etc/cloud/cloud-init.disabled`.

- **AWS only:** checks firmware says `Amazon EC2` (keeps `authorized_keys` and netplan on disk). Google and Oracle are untouched.
- **Default on:** `PISOT_CLOUD_INIT_ONCE=0` disables it.
- **Undo / status:** `sudo bash /opt/pisot/src/cluster/node/cloud_init_once.sh --undo` (or `sudo rm /etc/cloud/cloud-init.disabled`), and `--status`.
- **Existing AWS nodes:** `update.sh` runs as `pisot` (only allowed to power off via `/etc/sudoers.d/pisot-node`). Run `sudo bash /opt/pisot/src/cluster/node/cloud_init_once.sh` as admin once.

## Mode: proof vs speculative

Nodes with `PISOT_JOBS` set ignore this section; each job declares its mode (`docs/JOBS.md`).
Without it, `PISOT_MODE` in `node.env` selects `proof` (default, production search) or `speculative` (test run in its own folder/queue; counts toward nothing; `docs/TEST_RUNS.md`).

- **Switching:** change `PISOT_MODE` (and `PISOT_SPECULATIVE_RUN_ID`) only while drained, then start again. Never switch on a running node (`docs/NIMBLE_FLEET_CLEANUP.md`).

## Stopping and starting

Nodes stop cleanly at any time without losing finished work.

- **`SIGTERM` (systemd/preemption):** stops new subtasks, sends `SIGUSR2` every 0.5 s to `enum_q`, waits up to `PISOT_DRAIN_SECONDS` (30 s), releases leases, exits **75**. Unfinished work stays queued in checkpoints.
- **`SIGUSR1` (planned stop):** same, waiting up to `PISOT_PATIENT_DRAIN_SECONDS` (180 s). Python Q-checking is not interrupted (worst case 24 s on `aws-east2`).
- **Metrics:** drain time, pieces saved/finished/abandoned, and core time lost/idle go to `worker.log`, the shadow ledger's `run_end` event, and `last_drain.json` (shown on the dashboard).
- **Exit codes:** `0` done; `75` drained with work left; `76` idle (all remaining cells leased elsewhere); `77` job node saw a hand-started copy of its test run (see "Stray guard"); other = crash (systemd restarts).
- **Checkpoint sync:** before releasing leases and every `PISOT_CKPT_SYNC_SEC` (default 600 s), uploads each held cell's checkpoint to `<queue>/ckpt/`. `PISOT_CKPT_SYNC=0` disables it.

## Running out of work

An idle node stays up `PISOT_IDLE_GRACE_SEC` seconds (default 45) before powering off, so quick retries land on it.
`PISOT_IDLE_GRACE_MIN` is ignored (`run.sh` logs it if present).
Applies on exit 0, exit 76, crash loops, and restarts after a finished job.

**Commitment:** never powers off sooner than `PISOT_IDLE_GRACE_SEC` except for:

- **Budget cap:** cost guard powers off immediately.
- **`PISOT_IDLE_GRACE_SEC=0`:** operator requested immediate poweroff.
- **Spot reclaim:** cloud takes the machine.

`cluster/node/test_grace_commitment.py` fails if any other `poweroff` is added.

- **Notice & cost:** sends one ntfy notice with poweroff time and wait cost (`seconds / 3600 × PISOT_HOURLY_USD`).
- **Keep up / power off:** `touch /var/lib/pisot/data/stay_up` pauses countdown (removing restarts it). `sudo poweroff` ends immediately.
- **Live config:** `job.py config set PISOT_IDLE_GRACE_SEC=180` updates the next countdown (45–480 s, `docs/LIVE_SETTINGS.md`). Knobs `PISOT_WORKERS`, `PISOT_WINDOW`, `PISOT_SHARE_LONG_SEC`, `PISOT_PIECE_QUEUE_SHARE_SEC`, and `PISOT_AWS_LIB` apply to the next job.
- **State file:** `wind_down.py` writes `$DATA/grace_until` (`cluster/grace_state.py`: epoch seconds or `stay`), reported as `grace_until`, shown as `RUNNING_GRACE` / `GRACE 0:32 left` / `grace 0:32`. Removed at every start.

See `docs/NOTIFICATIONS.md`.

## Cloud stop

On Oracle, guest `poweroff` leaves the instance `RUNNING` and billed until an API stop arrives (`docs/ORACLE.md`).
The orchestrator sends that stop within ~4 minutes (`ORCH_STOP_OFF_GUESTS`, `docs/ORCHESTRATOR.md`), and `cloud_stop.py` sends `SOFTSTOP` itself right before poweroff as a second layer.

- **Setting:** `PISOT_CLOUD_STOP` (default on; `0` disables). Uses metadata service + `HANDLERS` table; no-op on AWS/GCP.
- **Oracle:** uses instance principal + `openssl` to call `SOFTSTOP`. Refused until an IAM policy grants it; never raises; 25 s timeout; `sudo poweroff` runs regardless (`test_grace_commitment.py` checks call placement).
- **Logs:** `cloud_stop:` line in `run.sh` / budget guard logs and `$DATA/cloud_stop.log`.

## Updating

`update.sh` runs before every start, fetches `PISOT_REF`, and applies a detached `git checkout` (never `reset --hard`).
Results and checkpoints stay outside tracked files.

- **Holds:** held when tasks are in flight *and* `ENUM_Q_VERSION` changes (override: drain or `--force`), or when a stray search is running (see "Stray guard").
- **Build:** rebuilds `enum_q` only if `enum_q.c` changed, with rollback on failure. A failed fetch never blocks startup.
- **Tests:** `python3 -m unittest cluster/node/test_update.py -v` (Linux/WSL).

## AWS library

When `PISOT_AWS_LIB=1` (default), S3 queue calls run in-process instead of spawning `aws` (~0.5 s overhead each).
Set `PISOT_AWS_LIB=0` in `node.env` and restart to disable.

- **Install:** `run.sh` runs `aws_lib.py` at start, installing pinned hashes from `aws_lib.txt` (~40 MB) into `aws_lib/` beside `$DATA` (once per list version, no root, leaves system Python/`aws` alone).
- **Fallback:** failures log to `$DATA/aws_lib.log` and fall back to `aws` (retries after ≥10 min).
- **Test:** `test.sh <node> start ... --set PISOT_TEST_AWS_LIB=1` (compare with `=0`).
- **Logs:** `aws library:` in `run.sh`, and `[s3-queue]` call counts/mean time in `worker.log`.
- **Difference:** if finished cells cannot be read at startup, the worker errors and restarts (the `aws` CLI path treats it as empty).
- **Tests:** `cluster/test_aws_lib.py`, section 9 of `test_run.sh`.

## Stray guard

A stray is a search started by hand outside the node service.
The guard (default on; `PISOT_STRAY_GUARD=0` disables) only reads the process list and never signals anything.

- **Duplicate check:** before a test run, checks for `worker.py`, `check_run.py`, `certcheck_run.py`, or `recheck_run.py` with the same `--test-run` id. Job nodes exit **77** (retried after 20 s, `RETRY_WAIT_SEC`, under the 45 s grace). Non-job nodes wait (30 s poll, 5 min log, `SIGTERM` exits 75).
- **Update hold:** `update.sh` holds while any external search (`worker.py`, `enum_q`, checker runs) runs, sending one `update held` notice per commit. `update.sh --check` reports it; `--force` overrides.
- **Fail open & logs:** check errors let the node proceed. Logs JSON lines to `$DATA/stray_guard.log` (script, test-run id, pid, uid — never full cmdline) and `stray guard:` in `run.sh`.
- **Limits:** ignores non-Pisot programs; bare proof `worker.py` holds updates but is not run-matched; idle job nodes still power off after grace even with a stray running.
- **Tests:** `python3 -m unittest cluster.node.test_strays -v`, plus stray cases in `test_update.py`, `test_jobs.py`, `test_run.sh`.
