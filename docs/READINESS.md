# Readiness run: three nodes, one job, real trouble

> **Status (2026-12-23): no readiness run has completed yet, and this page may be out of date.**\
> Five attempts (`ready-quick-1` to `-4`, `ready-two-1`) failed before a report; the reasons are
> under "What the first attempts found" below.\
> The jobs system has also changed since this was
> written, so check the current node states and `docs/JOBS.md` before relying on the steps.

Before the search moves on to t=14, one test run shows that the whole system works the
way a long proof run will use it.\
Three machines share one job, with the settings
they would use for t=14.\
Machines get taken back, stopped and lost during the run,
and the answers must still come out exactly right.

```
cd cluster/ops
python3 readiness.py --nodes gcs-cent1,aws-east1,aws-east2 --t 12 --run-id ready-1 --dry-run
python3 readiness.py --nodes gcs-cent1,aws-east1,aws-east2 --t 12 --run-id ready-1
```

Run it from WSL, and keep the window open.\
Like every test it needs a proposal and Drew's
choice first (AGENTS.md); the run itself shows on the dashboard as a test box.

## What happens

Three machines share one job while some are deliberately broken.

| Node | Role | What happens to it |
|---|---|---|
| first | steady | works from start to end |
| second | preempted, then stopped | at 10 min it is powered off the way a cloud provider takes back a spot machine (the operating system shuts down, the worker drains); 5 min later it comes back.<br>At 30 min it gets a clean stop (`test.sh end`) and 2 min later a resume |
| third | crashed | at 20 min the machine powers off at once: no drain, no hand-back of its cells.<br>It stays off, so the others must take its cells over once their leases lapse |

The times are options (`--preempt-at`, `--preempt-for`, `--stop-at`, `--crash-at`, in
minutes).\
When every cell is done, the crashed node is powered on to hand in its files,
`test.sh` copies every node's folder to `~/pisot-test-runs/<run id>/<node>/`, all three
are powered off, and `analysis/readiness_report.py` writes `report.md` there.

Everything goes through `test.sh` and the ops library.\
The run uses the shared S3 test
queue (`test.sh --shared`), never a proof queue.

## Settings under test

The nodes run with their own defaults, as a t=14 run would.\
These are the defaults the
run puts under load, with where each comes from:

| Setting | Default | Basis | What this run shows |
|---|---|---|---|
| Workers | one per core | 32 beat 24 by 20% and 16 by 37% (`docs/TIMEOUT_MEASUREMENTS.md`, December 22) | busy share per node |
| Window | 5 cells | 3 left 38% of cores idle, 5 and 8 under 10% | busy share per node |
| Split timer | 120 s | 60 s was 3% faster once, not repeated | pieces and timeouts |
| Drain | 30 s (preemption), 180 s (`test.sh end`) | survivor checks now pause too (#147): 4 stops took 1.6-3.2 s, nothing lost | drain time and work lost per stop |
| Lease | 30 min | never measured: how long a crashed node's cells wait | how long until each cell is taken over |
| Checkpoint upload | while working, and on every clean stop | a two-node test saw one node never upload | uploads and downloads per node |
| Sharing long pieces | off | cut a fixed job from 872 to 550 s (#136); a few % on full-length runs | not tested here (off) |
| Survivor check budget | 1M nodes | `docs/SURVIVOR_BUDGETS.md` | survivors left for the recheck |

## The report

The run passes only if nothing was lost or changed.

`report.md` passes only if all of these hold:

* **Answers:** every cell is done, and its answers match the committed ledger
  (`analysis/check_test_run.py`).\
  A cell done twice must give the same answer twice.
* **Verdicts:** no survivor ends in ERROR.\
  Survivors without a final answer are counted;
  they go to the recheck, as in proof runs.\
  A FOUND is flagged at once.
* **Stops and preemption:** each drained cleanly, with no piece abandoned at the deadline.\
  The report shows the drain time, the work saved and lost, and how soon the node worked again.
* **Crash:** every cell the crashed node held was claimed again by another node, within the
  lease and 10 minutes to spare.

It also shows, without passing or failing on it: each node's busy share, claims and
takeovers, checkpoint uploads and downloads, and cells finished by more than one node.

## Choosing the work

The answers can only be checked where the ledger has them, so the work is t=13 or lower.\
It should run long enough for every planned event, the lease after the crash included:
at least an hour.\
The whole of t=12 on three 32-core machines is shorter than that; add
t=13 cells (`--cells`) to make it longer.\
Each node's `--budget` (default $4) caps its spend.

## Limits

These are the failures the run does not imitate.

* The crash is an immediate power-off after a disk sync.\
  A crash that loses recent writes
  is not simulated.
* The crashed node is parked, so the orchestrator's watchdog does not bring it back.\
  In
  real use the watchdog restarts a preempted node; this run brings it back itself.
* The crash node must be a cloud machine, not this PC.

## Short mechanics check

To see that the steps work without measuring anything, shorten the lease and the plan.\
Use
**t=11 or larger**: t=10 finished in 2.5 minutes on three nodes, before the crash, so the crashed
node held nothing and the takeover was never tested (the report now fails such a run).

```
python3 cluster/ops/readiness.py --nodes steady,preempted,crashed --t 11 --run-id ready-quick-N \
    --lease-ttl 60 --preempt-at 2 --preempt-for 1 --crash-at 4 --stop-at 12 --budget 1 --keep 45
```

Two nodes are enough for the mechanics: `--nodes steady,other` makes the second node take every
event in turn (reclaimed, back, clean stop, resume) and crash last, so `--crash-at` must be later
than `--stop-at` + 2.\
Three nodes add overlapping events and two survivors competing for the
crashed node's cells.

`--lease-ttl` is passed to the nodes as `PISOT_TEST_LEASE_TTL` (test runs only; proof runs always
use 1800 s) and to the report, whose allowed wait becomes the lease plus twice the lease, at most
10 minutes.\
This shows that cells are shared, a reclaimed node drains and resumes, and a crashed
node's cells are claimed again.\
It does **not** show that 30 minutes is a good lease, how much a
real node loses, or speed.\
Only the full plan above does.

## What the first attempts found

* **Size the work from a measurement, not the ledger.**\
  Ledger core-hours ran about four times
  too high on current code (t=10: 17 core-hours listed, 2.5 minutes on three 32-core nodes).
* **AWS spot timing.**\
  A cloud power-off takes about 6 minutes to confirm, so planned event
  times slip.\
  Starting a spot node right after it was stopped fails with
  `IncorrectSpotRequestState`; `node_start` now retries every 5 seconds (`SPOT_RETRY_SEC`) for up to 5 minutes.
* **Nodes that block a test.**\
  `test.sh start` refuses a node with `PISOT_JOBS` set (left by a
  job run) and a node that is on another test run.\
  Check each node first; never end or edit
  another run's node.
* **A failed step does not stop the run.**\
  The failure is logged, the nodes are still collected
  and powered off, and the script exits non-zero.\
  `--keep` (default 90 minutes) must outlast the
  run, or a node powers itself off before it is collected.
* **Launch it detached.**\
  A script started as a child of an agent session dies when the session
  restarts, leaving nodes on.\
  Start it from a separate process, for example PowerShell
  `Start-Process wsl.exe -WindowStyle Hidden` running a `.sh` file that calls `readiness.py`.
