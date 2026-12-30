# Pisot node agent

The same small agent runs on every compute node, whatever the cloud (or your own PC).\
Behaviour comes from one config file, `/etc/pisot/node.env`
(`~/.pisot/node.env` for a user-level node); see `node.env.example`.

| File | Role |
|---|---|
| `bootstrap.sh` | One-time idempotent setup of a fresh Ubuntu machine (packages, `pisot` user, build, systemd unit). |
| `pisot-node.service` | System unit.<br>`ExecStartPre` runs `update.sh`; `ExecStart` runs `run.sh`. |
| `pisot-node.user.service` | Same, as a user service under `~/.pisot` (no sudo). |
| `cloud_init_once.sh` | Makes later boots skip cloud-init, on AWS only (see "Faster boots").<br>Called last by `bootstrap.sh`. |
| `update.sh` | Safe self-update.<br>Holds back an update that would discard in-flight work. |
| `run.sh` | Starts the worker, status feed and cost guard; forwards stop signals; reports how it ended. |
| `cloud_stop.py` | Just before a poweroff, asks the cloud to end billing where the cloud needs that (Oracle); a no-op elsewhere (see "Cloud stop"). |
| `job_loop.py` | Takes jobs from the shared list when `PISOT_JOBS` is set, and starts `run.sh` for each (`docs/JOBS.md`). |
| `foreign_watch.py` | Watch-only run for a program the harness did not start, found by its systemd unit name: reads, never signals (`docs/TEST_RUNS.md`). |
| `aws_lib.py`, `aws_lib.txt` | With `PISOT_AWS_LIB=1`: installs the pinned AWS library that the work queue then uses (see "AWS library"). |
| `strays.py` | Finds searches started by hand, for the stray guard in `run.sh` and `update.sh` (see "Stray guard"). |
| `wind_down.py` | Grace period before an out-of-work node powers off; sends the notice with the time and cost. |
| `node_watch.py` | Sidecar: spot interruption and disk-space notices. |
| `../cost.py` | With `PISOT_COST_LEDGER` set, `run.sh` starts `cost.py watch`: the cost ledger (`docs/COST_LEDGER.md`). |
| `fleet_done.py` | Picks the one node that announces the whole fleet's job is finished. |
| `test_update.py` | Tests for `update.sh` using throw-away git repos. |
| `test_strays.py` | Tests for `strays.py`, with a fake process table. |
| `test_run.sh`, `test_run_budget.sh` | Tests for how `run.sh` starts and ends, with stub commands. |
| `test_foreign_watch.py` | Tests for the watch-only run, with a fake systemctl and cgroup tree. |
| `test_jobs.py` | Tests for jobs: the format, the list and nodes taking them. |
| `test_notices.py` | Tests for the phone notices, the grace period and the budget warnings. |
| `test_cloud_stop.py` | Tests for `cloud_stop.py`, with a fake Oracle and real signatures checked by `openssl`. |
| `test_cloud_init_once.py` | Tests for `cloud_init_once.sh` and its call from `bootstrap.sh`. |

Phone notices are listed in `docs/NOTIFICATIONS.md`.

## Faster boots

cloud-init is the cloud's first-boot helper.\
It sets up SSH keys, the host name and the network file, and runs our setup script.

After a node's first boot it has nothing left to do, but it still costs about 2.5 s on every start.\
That figure is inferred from `systemd-analyze blame` on a live AWS node.

The numbers there were `cloud-init-local` 2.05 s, `cloud-init` 0.35 s, `cloud-final` 0.26 s and `cloud-config` 0.25 s.\
It is not measured with this change.

At the end of a successful first-boot setup, `bootstrap.sh` runs `cloud_init_once.sh`.\
It writes `/etc/cloud/cloud-init.disabled`, the standard Ubuntu marker that makes later boots skip cloud-init.

- **AWS only.** The script checks that the firmware says `Amazon EC2`.\
  AWS Ubuntu keeps `authorized_keys` and the netplan network file on disk after the first boot.
- **Google and Oracle machines are left alone.**\
  We have not checked what they still use cloud-init for on later boots (SSH keys, network, extra NICs).
- **On by default.** `PISOT_CLOUD_INIT_ONCE=0` in `node.env` (or the environment) keeps cloud-init on.
- **Undo on a node:** `sudo bash /opt/pisot/src/cluster/node/cloud_init_once.sh --undo`, or `sudo rm /etc/cloud/cloud-init.disabled`.
- **Look:** `bash /opt/pisot/src/cluster/node/cloud_init_once.sh --status`.

Nodes that already exist are not changed by an update.\
`update.sh` runs as the `pisot` user, which may only power the machine off (`/etc/sudoers.d/pisot-node`), and we do not widen that.\
To switch an existing AWS node over, run this once while logged in as its admin user:

```
sudo bash /opt/pisot/src/cluster/node/cloud_init_once.sh
```

## Mode: proof vs speculative

A node with `PISOT_JOBS` set ignores this section: each job says what it is (`docs/JOBS.md`).

`PISOT_MODE` in `node.env` selects what the node is for.\
`proof` (default)
is the production search: it claims work from the queue and writes the
results the proof counts.

`speculative` is a test run and counts toward nothing.\
It works in its own
folder and its own queue, and never touches the proof ledger.\
See
`docs/TEST_RUNS.md`.

To hand a node to speculative performance testing and back, change
`PISOT_MODE` (and set `PISOT_SPECULATIVE_RUN_ID` for the speculative run)
while the node is drained, then start it again.\
The cost is one drain +
start; the node's proof checkpoints and ledger stay on disk untouched, so
switching back resumes proof work where it left off.\
Never change the mode
on a running node.\
See `docs/NIMBLE_FLEET_CLEANUP.md`.

## Stopping and starting

A node can be stopped at any time without losing finished work.

* `SIGTERM` (what systemd and a cloud preemption send): the worker stops handing out new
  subtasks, asks each running `enum_q` to save its place and stop (`SIGUSR2`, repeated every
  0.5 s), waits up to `PISOT_DRAIN_SECONDS` (30) for the results to be checkpointed, releases its
  queue leases, and exits **75**.\
  Anything still running at the deadline is abandoned; it stays
  queued in its checkpoint and restarts from the last checkpoint.
* `SIGUSR1` (planned stop): same, but waits up to `PISOT_PATIENT_DRAIN_SECONDS` (180).\
  The
  drain normally takes seconds either way.\
  It takes longer when a piece has already finished
  searching and is checking many Q's in Python: that step is not interrupted (24 s at worst on
  aws-east2, nearly always instant).
* Drain metrics: time, pieces saved, finished and abandoned, and core time lost and idle.\
  They
  go to `worker.log`, the shadow ledger's `run_end` event, and `last_drain.json` in the data
  folder.\
  The dashboard shows them on the node's card.
* Exit codes: `0` whole job done, `75` stopped on request with work remaining, `76` idle
  because every remaining cell is leased by another node (never marks the job done), `77` a job
  node found a copy of its test run started by hand and started nothing (see "Stray guard"),
  other = crash (systemd restarts it).
* Before releasing leases the worker uploads each held cell's checkpoint to
  `<queue>/ckpt/` (it also does so every `PISOT_CKPT_SYNC_SEC`, default 600 s).\
  A node that
  claims a cell first pulls that copy if it is further along than its own, archiving its own
  copy, so a stopped or preempted node strands at most one sync interval of work.\
  `PISOT_CKPT_SYNC=0` turns this off.
* Released leases mean another node can pick the tasks up at once instead of after the
  30-minute lease timeout.

## Running out of work

A node with nothing left to do stays up for `PISOT_IDLE_GRACE_SEC` seconds (default 45) before
it powers off, so a job started again right after a failed run lands on it.

* **Old setting:** `PISOT_IDLE_GRACE_MIN` (minutes) is no longer read.\
  Live `node.env` files still carry it, and `run.sh` logs that it is ignored.
* **When it applies:** exit 0, exit 76, a crash loop, and a restart after the job was already done.

**The commitment:** a node never powers itself off sooner than `PISOT_IDLE_GRACE_SEC` after it runs out of work, test or not.\
Only three things end it early:

* **Budget cap:** the cost guard powers off at once.
* **`PISOT_IDLE_GRACE_SEC=0`:** the operator chose an immediate poweroff.
* **A Spot reclaim:** the cloud takes the machine, and nothing can prevent it.

`cluster/node/test_grace_commitment.py` fails if any other `poweroff` is added.

* **The notice:** one ntfy message gives the poweroff time and the cost of the wait
  (seconds / 3600 × `PISOT_HOURLY_USD`).
* **Keep it up:** `touch /var/lib/pisot/data/stay_up`.\
  Removing the file starts a new countdown.
* **Power off now:** `sudo poweroff`.
* **Budget:** the cost guard keeps running, so the 95% cap still applies.\
  A budget-cap stop powers off at once, with no grace period.
* **From the bucket:** `job.py config set PISOT_IDLE_GRACE_SEC=180` changes it for the next countdown with no node touched (45 to 480 s, `docs/LIVE_SETTINGS.md`). The performance knobs (`PISOT_WORKERS` for one node, `PISOT_WINDOW`, `PISOT_SHARE_LONG_SEC`, `PISOT_PIECE_QUEUE_SHARE_SEC`, `PISOT_AWS_LIB`) work the same way but reach the next job, not one running.
* **Shown as `grace`:** while it waits, `wind_down.py` writes `$DATA/grace_until` (`cluster/grace_state.py`: the poweroff time in epoch seconds, or `stay` while `stay_up` pauses it).\
  The status feed and the job report carry it as `grace_until`, and the orchestrator turns it into the `RUNNING_GRACE` label.\
  `job.py status` prints `GRACE 0:32 left` and the dashboard Nodes list `grace 0:32`.\
  `run.sh` removes the file at every start, and a deadline in the past is never read as a grace period.

See `docs/NOTIFICATIONS.md`.

## Cloud stop

On Oracle, a machine whose guest ran `poweroff` stays `RUNNING` and billed until the API gets a stop (`docs/ORACLE.md`).\
The orchestrator sends that stop within about four minutes (`ORCH_STOP_OFF_GUESTS`, `docs/ORCHESTRATOR.md`).\
The node now asks for it itself, just before each poweroff, as a second layer.

* **One setting, no cloud in its name:** `PISOT_CLOUD_STOP`, on by default, `0` turns it off.\
  `cloud_stop.py` finds the cloud from the metadata service and looks it up in its `HANDLERS` table.
* **Other clouds:** AWS and Google have no entry, so it does nothing there and contacts only the machine's own metadata service.
* **Oracle:** with the machine's own identity (an instance principal), it logs in to Oracle's auth service and sends `SOFTSTOP` for this instance.\
  It needs `openssl`, which nodes already have, and nothing else.
* **Policy:** Oracle refuses the call until a policy lets the node stop itself.\
  Until then it prints `refused`, and the poweroff and the orchestrator's stop work as before.
* **Never in the way:** it never raises, stops after 25 s, and `sudo poweroff` follows whatever it printed.\
  It is called only on the line before each poweroff (`test_grace_commitment.py` checks this).
* **Where to look:** `run.sh` logs one `cloud_stop:` line and appends it to `cloud_stop.log` in the data folder.\
  The budget guard's poweroffs print the same line in its own log.

## Updating

A node brings its code up to date each time it starts.

`update.sh` runs before every start.\
It fetches `PISOT_REF`, and applies it with a detached
`git checkout` (never `reset --hard`).\
Results and checkpoints live outside the tracked files.

An update is **held** (and the node starts on the old code) when tasks are in flight *and* the
new code changes `ENUM_Q_VERSION`, because those checkpoints could not be resumed.\
Run it again
after the node has drained, or use `--force`.\
Other updates, including ones with tasks in
flight, apply immediately.\
`enum_q` is rebuilt only if `enum_q.c` changed, with rollback if the
build fails.\
A failed fetch never stops the node from starting.

An update is also held while a search is running that the service did not start (see "Stray guard").

Tests: `python3 -m unittest cluster/node/test_update.py -v` (Linux/WSL).

## AWS library

With this setting on, a node talks to S3 from inside the running program.\
Without it, every work-queue call starts the `aws` command, which took about half a second before any network time where it was measured.

It is on by default.\
Turn it off with `PISOT_AWS_LIB=0` in `node.env`, then restart the node.

* **Same on every node:** `run.sh` calls `aws_lib.py` at each start.\
  New nodes and nodes that are already deployed both get the library that way, without root and without a redeploy.
* **What it installs:** the versions and file hashes in `aws_lib.txt`, about 40 MB, in `aws_lib/` beside the data folder.\
  The install happens once per version of that list.
* **What it leaves alone:** the system's Python packages and the `aws` command.\
  Some steps still use that command, such as the parked marker and program uploads.
* **If the install fails:** the node logs the reason in `aws_lib.log` in the data folder and uses the `aws` command as before.\
  It tries again at a later start, at the earliest 10 minutes on.
* **Try it in a test run first:** `test.sh <node> start ... --set PISOT_TEST_AWS_LIB=1`.\
  The same run with `=0` gives the numbers to compare with.
* **Diagnostics:** `run.sh` logs an `aws library:` line at each start.\
  With the setting written down as 0 or 1, `worker.log` gets an `[s3-queue]` line that says which way calls go, and one at the end with the number of calls and their mean time.
* **One difference when S3 is down:** if the list of finished cells cannot be read when a worker starts, the worker stops with an error and is started again.\
  The `aws` command path treats that as an empty list and goes on.

Tests: `cluster/test_aws_lib.py`, and section 9 of `test_run.sh`.

## Stray guard

A stray is a search somebody started by hand on a node, outside its service.\
Nothing in the harness knows it exists.\
So a second worker could start on its test run, or an update could change the code under it.

The guard prevents both.\
It is on by default, and `PISOT_STRAY_GUARD=0` in `node.env` turns it off.\
It only reads the process list: it never signals or stops anything.

* **A test run does not start a second worker.**\
  Before `run.sh` starts a test run's worker, it looks for another `worker.py`, `check_run.py`, `certcheck_run.py` or `recheck_run.py` with the same `--test-run` id.
* **On a job node,** `run.sh` then exits **77** and starts nothing.\
  The job loop does not count it as a crash, and offers the job again after 20 s (`RETRY_WAIT_SEC`; it must stay under the 45 s grace period, or the node powers off first).
* **On a node without jobs,** `run.sh` waits for the other copy to end, checking every 30 s.\
  It logs the wait every 5 minutes, and a stop request ends it (exit 75).
* **An update waits.**\
  `update.sh` holds while any search (`worker.py`, `enum_q` and the checker runs) is running outside its own process tree, and sends one "update held" notice per commit.\
  `update.sh --check` reports the hold, and `--force` overrides it.
* **A check that fails lets the node go on.**\
  The guard must never be the reason a node sits idle.
* **Diagnostics:** `stray_guard.log` in the data folder gets one JSON line each time a stray is found, and `run.sh` logs a `stray guard:` line each time it checks.\
  The lines name the script, the test-run id, the process id and the user id, and never the whole command line.
* **What it does not cover:** a program that is not a Pisot search is invisible to it.\
  A stray that is not a test run (a bare proof `worker.py`) holds updates, but is not matched by the run check.
* **Known limit:** a job node with no job still powers off after its grace period, with the stray still running.\
  The guard does not change when a node powers off.

Tests: `python3 -m unittest cluster.node.test_strays -v`, and the stray cases in `test_update.py`, `test_jobs.py` and `test_run.sh`.
