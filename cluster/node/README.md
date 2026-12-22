# Pisot node agent

The same small agent runs on every compute node, whatever the cloud (or your own PC).
Behaviour comes from one config file, `/etc/pisot/node.env`
(`~/.pisot/node.env` for a user-level node); see `node.env.example`.

| File | Role |
|---|---|
| `bootstrap.sh` | One-time idempotent setup of a fresh Ubuntu machine (packages, `pisot` user, build, systemd unit). |
| `pisot-node.service` | System unit. `ExecStartPre` runs `update.sh`; `ExecStart` runs `run.sh`. |
| `pisot-node.user.service` | Same, as a user service under `~/.pisot` (no sudo). |
| `update.sh` | Safe self-update. Holds back an update that would discard in-flight work. |
| `run.sh` | Starts the worker, status feed and cost guard; forwards stop signals; reports how it ended. |
| `test_update.py` | Tests for `update.sh` using throw-away git repos. |

## Mode: proof vs speculative

`PISOT_MODE` in `node.env` selects what the node is for. `proof` (default)
is the production search: it claims work from the queue and writes the
results the proof counts. `speculative` counts toward nothing: the worker
runs isolated under `$DATA/speculative/<PISOT_SPECULATIVE_RUN_ID>/` with its
own checkpoints and results file, claims no queue work, and never touches
the proof ledger.

To hand a node to speculative performance testing and back, change
`PISOT_MODE` (and set `PISOT_SPECULATIVE_RUN_ID` for the speculative run)
while the node is drained, then start it again. The cost is one drain +
start; the node's proof checkpoints and ledger stay on disk untouched, so
switching back resumes proof work where it left off. Never change the mode
on a running node. See `docs/NIMBLE_FLEET_CLEANUP.md`.

## Stopping and starting

* `SIGTERM` (what systemd and a cloud preemption send): the worker stops handing out new
  subtasks, waits up to `PISOT_DRAIN_SECONDS` (30) for running ones to checkpoint, releases its
  queue leases, and exits **75**. Anything still running at the deadline is abandoned; it stays
  queued in its checkpoint and restarts from the last checkpoint.
* `SIGUSR1` (planned stop): same, but waits up to `PISOT_PATIENT_DRAIN_SECONDS` (180) so
  running subtasks finish.
* Exit codes: `0` whole job done, `75` stopped on request with work remaining, `76` idle
  because every remaining cell is leased by another node (never marks the job done), other = crash
  (systemd restarts it).
* Before releasing leases the worker uploads each held cell's checkpoint to
  `<queue>/ckpt/` (it also does so every `PISOT_CKPT_SYNC_SEC`, default 600 s). A node that
  claims a cell first pulls that copy if it is further along than its own, archiving its own
  copy, so a stopped or preempted node strands at most one sync interval of work.
  `PISOT_CKPT_SYNC=0` turns this off.
* Released leases mean another node can pick the tasks up at once instead of after the
  30-minute lease timeout.

## Updating

`update.sh` runs before every start. It fetches `PISOT_REF`, and applies it with a detached
`git checkout` (never `reset --hard`). Results and checkpoints live outside the tracked files.

An update is **held** (and the node starts on the old code) when tasks are in flight *and* the
new code changes `ENUM_Q_VERSION`, because those checkpoints could not be resumed. Run it again
after the node has drained, or use `--force`. Other updates, including ones with tasks in
flight, apply immediately. `enum_q` is rebuilt only if `enum_q.c` changed, with rollback if the
build fails. A failed fetch never stops the node from starting.

Tests: `python3 -m unittest cluster/node/test_update.py -v` (Linux/WSL).
