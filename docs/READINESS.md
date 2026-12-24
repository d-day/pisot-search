# Readiness run: three nodes, one job, real trouble

> **Status (2026-12-24): no readiness run has completed yet.**\
> Five attempts (`ready-quick-1` to `-4`, `ready-two-1`) stopped before a report; what they taught is under "What the first attempts found".\
> This page was checked against the code on 2026-12-24.\
> A run cannot start on a node that takes jobs (see "Which nodes can take part"), so check each node first.

Before t=14, one test run shows that the whole system works as a long proof run will use it.\
Three machines share one job, with the settings planned for t=14.\
Machines are taken back, stopped and lost, and the answers must still come out exactly right.

```
cd cluster/ops
python3 readiness.py --nodes <steady>,<preempted>,<crashed> --t 12 --run-id ready-1 --dry-run
python3 readiness.py --nodes <steady>,<preempted>,<crashed> --t 12 --run-id ready-1
```

* **Where to run it:** from WSL, in a checkout that has the cluster files (`cluster/ops/clusters/<name>.env`, which are not in git) and this version of the code.
* **Approval:** like every test it needs a proposal and Drew's choice first (AGENTS.md).
* **Dry run:** `--dry-run` changes nothing and starts nothing, but `test.sh start --dry-run` still asks each cloud for the node's state, so it needs the cloud command-line tools signed in.
* **Launch it detached:** a script started from an agent session dies with the session, leaving nodes on (see "What the first attempts found").

## Which nodes can take part

The run uses `test.sh`, so each node must be one that `test.sh` accepts.\
Most of these are checked by `test.sh start` itself; the run then ends the nodes it already started and stops.

| Each node must | Why | What happens otherwise |
|---|---|---|
| not take jobs: no `PISOT_JOBS` in the node's `node.env` | a node on the job list ignores test settings (`docs/JOBS.md`) | `test.sh start` refuses it, after powering it on if it was off |
| not be on another test run | one node works on one run at a time | `test.sh start` refuses it; never end another run's node without asking |
| if off: have `PISOT_HOLD=1`, or no `PISOT_HOLD`, in its cluster file.<br>If on: be held (`PISOT_HOLD=1` in its `node.env`), or still be on after an earlier test | a node doing proof work is not borrowed for a test | `test.sh start` refuses it |
| have `PISOT_S3_QUEUE` or `PISOT_TEST_QUEUE` in its `node.env` | `--shared` puts the run's cells under that queue's `test-runs/<run id>` | the node runs every cell alone, and nothing is shared (nothing refuses this) |
| have spent less than its $30 cap minus `--budget` | `test.sh` sets the cap for the run to spend so far plus `--budget`, not the smaller of that and $30 | nothing refuses this |
| be a cloud machine, for the crashed role | this PC cannot be powered off and on by the script | `readiness.py` refuses it |

The preempted node is also powered off by `test.sh end` and started again two minutes later.\
A stopped node is started only if its cluster file allows it, so that node in particular needs `PISOT_HOLD=1` or no `PISOT_HOLD` in its cluster file.

The cloud nodes with cluster files on 2026-12-24 were these.\
None is Arm.\
Whether each one takes jobs changes from day to day, so check it before proposing a run.

| Cluster | Provider | Machine | vCPUs |
|---|---|---|---|
| `aws-east1` | AWS, Spot | `c7i.8xlarge` | 32 |
| `aws-east2` | AWS, Spot | `c7i.8xlarge` | 32 |
| `aws-west2` | AWS, Spot | `c7i.8xlarge` | 32 |
| `gcs-cent1` | Google Cloud | `c4-highcpu-32` | 32 |
| `oci-big-1` | Oracle Cloud | `VM.Standard.E5.Flex`, 12 OCPUs | 24 |

## What happens

Three machines share one job while some are deliberately broken.

| Node | Role | What happens to it |
|---|---|---|
| first | steady | works from start to end |
| second | preempted, then stopped | at 10 min it is powered off the way a cloud provider takes back a spot machine (the operating system shuts down, the worker drains); 5 min later it comes back.<br>At 30 min it gets a clean stop (`test.sh end`) and 2 min later a resume |
| third | crashed | at 20 min the machine powers off at once: no drain, no hand-back of its cells.<br>It stays off, so the others must take its cells over once their leases lapse |

* **Times:** they are options (`--preempt-at`, `--preempt-for`, `--stop-at`, `--crash-at`, in minutes).\
  An AWS power-off takes about 6 minutes to confirm, so later events slip by that much.
* **The end:** the run is over when every cell is done.\
  The nodes that are still on count the cells in their own results, and a node whose worker finished says so (`job_done`), which also covers cells the crashed node finished before it went off.
* **After that:** the crashed node is powered on to hand in its files, `test.sh wait` copies every node's folder to `~/pisot-test-runs/<run id>/<node>/`, `test.sh end` powers all of them off, and `analysis/readiness_report.py` writes `report.md` there.
* **A time limit:** `--max-hours` (default 6) ends the waiting even if cells are left; the nodes are still collected and powered off.

Everything goes through `test.sh` and the ops library.\
The run uses the shared S3 test queue (`test.sh --shared`), never a proof queue.

## Settings under test

The nodes run with their own settings, as a t=14 run would.\
These are the settings the run puts under load, where each comes from, and why it was chosen.

| Setting | Value | Set by | Basis | What this run shows |
|---|---|---|---|---|
| Workers | one per core | `run.sh` default (`PISOT_WORKERS`) | 32 running gave about 20% more total speed than 24 and 43-51% more than 16 (`docs/TIMEOUT_MEASUREMENTS.md`) | busy share per node |
| Window (cells open at once) | 5 | `PISOT_WINDOW=5` in each cloud cluster file; without it `run.sh` uses workers + 2 | with window 5, runs after deeper splitting (#58) were 1-5% idle; before it, one run was 38% idle at its end | busy share per node |
| Split timer | 120 s | `run.sh` default (`PISOT_SUB_TIMEOUT`) | no attempt was killed or split in 46,212, and hand-out costs 0.04% of core time (`docs/TIMEOUT_MEASUREMENTS.md`); no other value was run side by side | pieces and timeouts |
| Drain | 30 s on a preemption, 180 s on `test.sh end` | `run.sh` defaults (`PISOT_DRAIN_SECONDS`, `PISOT_PATIENT_DRAIN_SECONDS`) | survivor checks now pause on a stop too (#147), so a stop loses at most the check in hand | drain time and work lost per stop |
| Lease | 30 min | worker default; `PISOT_TEST_LEASE_TTL` in test runs only | never measured: how long a crashed node's cells wait | how long until each cell is taken over |
| Wait for held cells | twice the lease | worker default (`PISOT_HELD_WAIT_SEC`) | a node with no free cell keeps trying to claim for this long before it goes idle, so it is still there when a lease lapses | whether the others take the crashed node's cells |
| Checkpoint upload | every 10 min while working, and before leases are handed back on a clean stop | worker defaults (`PISOT_CKPT_SYNC`, `PISOT_CKPT_SYNC_SEC`) | lets the next node go on from the furthest copy | uploads and downloads per node |
| Sharing long pieces | off | worker default (`PISOT_SHARE_LONG_SEC` unset) | cut a fixed job from 872 to 550 s (#136); a few % expected on full-length runs | not tested here (off) |
| Survivor check budget | 1M nodes | `q_search.py` default (`PISOT_INLINE_LLL_NODES`) | `docs/SURVIVOR_BUDGETS.md` | survivors left for the recheck |

## The report

The run passes only if nothing was lost or changed.

`report.md` passes only if all of these hold:

* **Answers:** every cell is done, and its answers match the committed ledger, `muse-resume/pipeline/q_search_results.jsonl` (`analysis/check_test_run.py`).\
  A survivor the ledger left undecided counts as a later recheck in `certificates/recert_results.jsonl` settled it.\
  A cell done twice must give the same answer twice.
* **Only cells the ledger has are compared:** a cell with no ledger row is counted as done but not checked.\
  The report says how many were compared, so choose work the ledger covers (see "Choosing the work").
* **Verdicts:** no survivor ends in ERROR.\
  Survivors without a final answer are counted; they go to the recheck (`recertify.py`), as in proof runs.\
  A FOUND is flagged at once.
* **Stops and preemption:** each drained cleanly, with no piece abandoned at the deadline.\
  The report shows the drain time, the work saved and lost, and how soon the node worked again.
* **Crash:** the crashed node held at least one cell, and every cell it held was claimed again by another node within the lease plus twice the lease, at most 10 minutes more.

It also shows, without passing or failing on it: each node's busy share, claims and takeovers, checkpoint uploads and downloads, and cells finished by more than one node.

## What the dashboard shows

The run is an ordinary search test run, so the dashboard draws it by the rules in `docs/TEST_RUNS.md`, "The shared visuals".\
Nothing in the readiness run changes the page.

* **Rows:** a `TEST` row for each t of the run, with its own cells lit and a row percentage that counts the running cells too.
* **Node marks:** each row has a mark for every node on the page, and the three nodes on this run have theirs lit while they work for it.
* **Box:** a Testing Checkpoints box with the `‹ about` text that `readiness.py` passes, and event counts that include steals, since the queue is shared.
* **Nodes that are off:** the crashed node, and the preempted one while it is off, stop lighting their marks.

## Choosing the work

The answers can only be checked where the ledger has them, and the run should last long enough for every planned event, the lease after the crash included: at least an hour.\
These are the cells the committed ledger has within today's caps:

| t | Cells in the ledger, within today's caps | Ledger time for them |
|---|---|---|
| 11 | all 34 | 63 h |
| 12 | all 26 | 199 h |
| 13 | 10: `A13.0.2`-`4`, `A13.1.2`-`3`, `B13.0.2`-`3`, `B13.1.2`-`4` | 25 h |

* **Size the work from a measurement.**\
  The one recent measurement of t=12: 8 cells (L=3-4) took 1,297 s on a 32-core node (`benchmarks/history.jsonl`, run `resume-stop-1`), 11.5 core-hours against the ledger's 11.2 h.\
  At t=10 the ledger was about four times too high, so there is no single factor.
* **Whole t=12 is probably longer than the 6-hour limit allows for safely (inferred, not measured).**\
  One cell, `A12.1.6`, has 344,000 ledger seconds, about 96 core-hours.\
  A cell runs on one node at a time, so on a 32-core node it alone could take about 3 hours.
* **`--cells` replaces `--t`, it does not add to it.**\
  With `--cells`, only the named cells are searched, even with `--t` given.\
  To run most of t=12 and some t=13, name every cell.
* **Budget:** each node's `--budget` (default $4) caps what it may spend on this run.

## Cost

Each node's budget guard stops it at its spend so far plus `--budget`.

* **Cap:** 3 nodes × $4 = **$12** of modelled spend, at most.
* **Above the model:** the model counts only the time the node's watcher runs.\
  On 2026-12-22 the AWS bill was about 51% above the model, mostly from time the model did not see (`docs/COST_ACCOUNTING.md`).\
  Disk and public address add about $0.016 an hour per AWS node, also while it is off.
* **Expected:** a run of 1-2 hours on three nodes at $0.40-0.65 an hour each costs about $1-4.
* **Where it shows:** a node with `PISOT_COST_LEDGER` records the run's time as `test:<run id>` (`docs/COST_LEDGER.md`).

## Limits

These are the failures the run does not imitate.

* **The crash** is an immediate power-off after a disk sync.\
  A crash that loses recent writes is not simulated.
* **The watchdog:** the crashed node is parked, so the orchestrator's watchdog does not bring it back.\
  In real use the watchdog restarts a preempted node; this run brings it back itself.
* **This PC** cannot be the crashed node.\
  It should not take part at all: its cluster file has no shared queue, so it would run the cells alone.
* **Jobs:** the run tests the test-run path (`test.sh`), not the job list (`docs/JOBS.md`).\
  A t=14 run on job nodes would take its cells, stops and resumes through `job.py`, which this run does not exercise.

## Short mechanics check

To see that the steps work without measuring anything, shorten the lease and the plan.\
Use **t=11 or larger**: t=10 finished in 2.5 minutes on three nodes, before the crash, so the crashed node held nothing and the takeover was never tested (the report now fails such a run).

```
python3 cluster/ops/readiness.py --nodes <steady>,<preempted>,<crashed> --t 11 --run-id ready-quick-N \
    --lease-ttl 60 --preempt-at 2 --preempt-for 1 --crash-at 4 --stop-at 12 --budget 1 --keep 45
```

* **Two nodes** are enough for the mechanics: `--nodes <steady>,<other>` makes the second node take every event in turn (reclaimed, back, clean stop, resume) and crash last, so `--crash-at` must be later than `--stop-at` + 2.\
  Three nodes add overlapping events and two survivors competing for the crashed node's cells.
* **`--lease-ttl`** is passed to the nodes as `PISOT_TEST_LEASE_TTL` (test runs only; proof runs always use 1800 s) and to the report.\
  The report's allowed wait becomes the lease plus twice the lease, at most 10 minutes more.
* **What it shows:** cells are shared, a reclaimed node drains and resumes, and a crashed node's cells are claimed again.\
  It does **not** show that 30 minutes is a good lease, how much a real node loses, or speed.\
  Only the full plan above does.

## What the first attempts found

The five attempts of 2026-12-22 and 23 stopped before a report.\
The repository does not record which attempt failed for which reason; these are the lessons written down at the time, and where each stands now.

| Finding | Where it stands on 2026-12-24 | Evidence |
|---|---|---|
| The ledger's core-hours were about four times too high at t=10 | not a fixed factor: on 8 t=12 cells the ledger was close (see "Choosing the work") | `benchmarks/history.jsonl` |
| Starting an AWS spot node right after a stop fails with `IncorrectSpotRequestState` | fixed: `node_start` tries again every 30 s, up to 10 times | `cluster/ops/lib.sh`, `node_start` |
| An AWS power-off takes about 6 minutes to confirm | unchanged; planned times slip by that much | `wait_state stopped 600` in `readiness.py` |
| `test.sh start` refuses a node with `PISOT_JOBS` set, or one on another test run | unchanged, and more nodes take jobs now.<br>A refused start now ends the nodes already started | `cluster/ops/test.sh`, `c_start`; `readiness.py`, `start_all` |
| A failed step used to stop the run and leave nodes on | fixed: the failure is logged, the nodes are still collected and powered off, and the script exits non-zero | `readiness.py`, `step` |
| A node powered itself off before it was collected | fixed: `--keep` (default 90 minutes) keeps each node on after its work; it must outlast the run | `readiness.py`, `--keep` |
| A script started from an agent session dies when the session restarts, leaving nodes on | unchanged: launch it detached, for example with PowerShell `Start-Process wsl.exe -WindowStyle Hidden` running a `.sh` file that calls `readiness.py` | none in code; a way to launch it |
| The run waited for every cell in the running nodes' results, so cells the crashed node finished before it went off kept it waiting until `--max-hours` | fixed on 2026-12-24: a node's `job_done` also ends the wait | `readiness.py`, `progress` |
