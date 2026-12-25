# Readiness run: several nodes, one job, real trouble

> **Status (2026-12-24): no readiness run has completed yet.**\
> Five attempts (`ready-quick-1` to `-4`, `ready-two-1`) stopped before a report; what they taught is under "What the first attempts found".\
> Since 2026-12-24 the run is a test job on the shared job list, the path a t=14 run takes, and it can use any number of nodes from two up.\
> It has not been run in this form, so its first use is also its first test.\
> A bring-up check (`--bringup`, below) tells first whether the nodes can take part; it has not been run on real nodes either.

Before t=14, one test run shows that the whole system works as a long proof run will use it.\
Several machines share one job, with the settings planned for t=14.\
Machines are taken back, stopped and lost, and the answers must still come out exactly right.

```
cd cluster/ops
python3 readiness.py --nodes <steady>,<preempted>,<crashed>,<steady> --t 12 --run-id ready-1 --dry-run
python3 readiness.py --nodes <steady>,<preempted>,<crashed>,<steady> --t 12 --run-id ready-1
```

* **Where to run it:** from WSL, in a checkout that has the cluster files (`cluster/ops/clusters/<name>.env`, which are not in git) and this version of the code.
* **Approval:** like every test it needs a proposal and Drew's choice first (AGENTS.md).
* **Dry run:** `--dry-run` prints the plan and every command it would run.\
  It reads only the local cluster files: no cloud, no S3, no job list.
* **A new id each time:** `--run-id` is also the job's name, and a job's id and its `--what` text cannot be used twice.\
  The default `--what` names the number of machines, so a second run with as many nodes needs its own `--what`.
* **Launch it detached:** a script started from an agent session dies with the session (see "What the first attempts found").

## How it runs

The run adds one test job to the job list (`docs/JOBS.md`), limited to the named nodes, and plays the events on those nodes.\
A job is the unit of work that nodes take from the shared list; a test job counts toward nothing.

| Step | Command | What the node does |
|---|---|---|
| Add the job | `job.py start <run id> --t ... --node <each node> --what ... --learn ... --series ...` | each named node that is on and idle takes it within about 30 s |
| Power the nodes on | `start.sh <node> --no-wait` | boots, runs its power-on self-test, then its job loop takes the job |
| Preemption | `node_stop_cloud` from `lib.sh` | the operating system shuts down; the worker drains for 30 s |
| Back after preemption | `start.sh <node> --no-wait` | boots, self-test, takes the job up again by itself |
| Clean stop | `stop.sh <node>` | patient drain (up to 180 s), power off, parked |
| Start again | `start.sh <node> --no-wait` | unparked, boots, takes the job up again |
| Crash | `park_node`, then a kernel power-off over SSH | off at once: no drain, no hand-back |
| Job done | read from the job list every minute | the node that finishes the last cell marks the job done |
| Hand in files | `start.sh <node>` for every node that is off (crashed, or idle past its grace), or that the cloud calls running but that does not answer over SSH (it is stopped first) | boots; the job is done, so it takes nothing |
| Collect | `tar` of `$DATA/speculative/<run id>` over SSH | copied to `~/pisot-test-runs/<run id>/<node>/<run id>/`; a folder that cannot be copied is a failed step, so the run fails instead of reporting that node as having done nothing |
| Power off | `stop.sh <node>`, only for a node whose job is this one or none | a node that has moved on to someone else's job is left on |

Then `analysis/readiness_report.py` writes `report.md` next to the node folders.

* **Before anything starts** the run checks that each node has a cluster file, is not this PC, has reported to the job list, and is on no other job, and that no job has the run's id.\
  If one check fails, nothing is added and nothing is started.
* **A failed step** is written down and the run goes on, so the nodes are still collected and powered off; the script then exits non-zero.
* **The end:** the job is marked done in the job list, or a node still on reports `job_done`.\
  The run also stops waiting after `--max-hours` (default 6), after a node passes `--budget`, or when every node that should work has powered itself off.\
  In those cases it stops the job first (`job.py stop`) and waits 3 minutes for the nodes to save their place.

## Roles

Each node has a role, from `--roles` or from its place in `--nodes`.\
Nodes with the same role meet their events at the same moment.

| Role | What happens to it |
|---|---|
| `steady` | works from start to end |
| `preempt` | at 10 min it is powered off the way a cloud provider takes back a spot machine; 5 min later it comes back.<br>At 30 min it gets a clean stop and 2 min later a start again |
| `crash` | at 20 min it powers off at once and stays off, so the others must take its cells over once their leases lapse |
| `both` | the `preempt` events, then the crash; `--crash-at` must be later than `--stop-at` + 2 |

* **Default roles:** two nodes are `steady,both`; three or more are `steady,preempt,crash`, and `steady` for the rest.
* **At least one steady node,** one node that is preempted and one that crashes; a node can be both.
* **Examples:** `--roles steady,steady,preempt,crash` gives two survivors that compete for the crashed node's cells; `--roles steady,steady,preempt,crash,crash` adds two crashes at once.
* **Times:** `--preempt-at`, `--preempt-for`, `--stop-at`, `--crash-at`, in minutes from the start.\
  An AWS power-off takes about 6 minutes to confirm, and a start in the schedule does not wait for the boot.
* **A lease** is a node's claim on a cell, renewed while it works; a cell whose lease is not renewed for 30 minutes may be taken by another node.

## Which nodes can take part

The run uses the job list, so every node must be one that takes jobs.\
The first three rows are checked before anything starts.\
The others are checked by the bring-up check below, which needs its own approval because it powers nodes on.

| Each node must | Why | Checked |
|---|---|---|
| have a cluster file here, and not be this PC | the script reads the cluster file; this PC has no shared queue | yes |
| have reported to the job list | it shows the node takes jobs: `PISOT_JOBS` in its `node.env` and `PISOT_HOLD=0` (`docs/JOBS.md`, "Set up a node") | yes |
| be on no other job | the run never stops someone else's work | yes, from the node's last report in the past 15 minutes |
| not be held | a held node (`PISOT_HOLD=1`) takes no job at all | by the bring-up check |
| have spent less than its own cap minus `--budget` | the node's own cap (`PISOT_BUDGET_USD`) is what stops it if the script dies | no; the bring-up check checks the cap is at most $30 |
| be allowed `queue/jobs/*` and `queue/test-runs/*` in S3 | the job list and the test queue live there | partly, by the bring-up check: reading the job list and writing its report |
| keep its idle grace (`PISOT_IDLE_GRACE_MIN`, default 30) at 40 minutes or more | a node out of work powers off after it, and must still be on when the crashed node's leases lapse (see "Limits") | by the bring-up check |

The cloud nodes with cluster files on 2026-12-24 were these.\
None is Arm.\
Which of them take jobs, are held, or have a cost ledger changes from day to day, so check each before proposing a run.

| Cluster | Provider | Machine | vCPUs |
|---|---|---|---|
| `aws-east1` | AWS, Spot | `c7i.8xlarge` | 32 |
| `aws-east2` | AWS, Spot | `c7i.8xlarge` | 32 |
| `aws-west2` | AWS, Spot | `c7i.8xlarge` | 32 |
| `gcs-cent1` | Google Cloud | `c4-highcpu-32` | 32 |
| `oci-big-1` | Oracle Cloud | `VM.Standard.E5.Flex`, 12 OCPUs | 24 |

## Bring-up check

The bring-up check finds out whether nodes can take part, before a readiness run spends hours on them.\
It powers each node on, lets it test itself, reads its settings, and powers it off again; it makes no job.

```
cd cluster/ops
python3 readiness.py --bringup --nodes aws-east1,aws-west2,aws-east2,gcs-cent1 --dry-run
python3 readiness.py --bringup --nodes aws-east1,aws-west2,aws-east2,gcs-cent1
```

* **Approval:** it powers nodes on and costs money, so it needs Drew's approval like a run.
* **Dry run:** `--dry-run` prints every command, reads only the local cluster files, and writes nothing.
* **Its own file:** the code is `bringup.py`, beside `readiness.py`, because it shares the node helpers but none of the run's options.\
  `python3 bringup.py --nodes ...` does the same.

### What it does

The nodes are taken one at a time, each through these steps.\
A cut-off is the longest a step may take; it is a limit, not a guess at how long the step takes.

| Step | What happens | Cut-off |
|---|---|---|
| 1. Preflight | the refusals of a run: a cluster file here, not this PC, the job list readable, on no other job, and off, since a node that is on may be someone else's | one refusal and nothing starts |
| 2. Power on | `start.sh`, which also runs the node's safe updater | `start.sh`'s own: running 300 s, ssh 600 s, service 900 s |
| 3. Self-test | waits for the power-on self-test's result in the node's log, and for its report to the job list; a failed self-test fails the check | 900 s (`--post-wait`) |
| 4. Settings | reads `node.env`, the spend so far and the job list over ssh, with the node's own access; changes nothing | one read |
| 5. Power off | `stop.sh` with its patient drain, then checks the node is off, also after a failed step; a node that took up another job is left on | `stop.sh`'s own: drain 210 s, off 300 s |

A node's spend is checked during step 3.\
Past `--budget` (default $1 per node) the node is stopped at once; the default is the worst case below, rounded up.

### The settings it checks

Each setting comes out ok, wrong, or could not read.\
For a wrong one the report prints the change needed; the check makes none, so each change needs Drew's approval.

| Setting | A readiness run needs | Change if wrong |
|---|---|---|
| `PISOT_JOBS` | set, so the node takes jobs | add it to `/etc/pisot/node.env` and restart the service |
| `PISOT_HOLD` | 0 | `release.sh <node>` |
| `PISOT_IDLE_GRACE_MIN` | 40 or more (see "Limits") | set it to 40 and restart the service |
| `PISOT_BUDGET_USD` | a cap of at most $30, the project's rule | set it to 30 and restart the service |
| `PISOT_COST_LEDGER` | set, only for a speed-and-cost estimate (`--estimate`) | add it and restart the service |
| Queue access | the node reads the job list and writes its report there | the S3 access in `docs/JOBS.md`, "Set up a node" |

* **Change both places:** a cluster file reaches a node's `node.env` only when the node is deployed, so a change goes into `clusters/<node>.env` too.
* **Not checked:** writing claims to `queue/test-runs/`; that would need a job.

### Reading its report

The report is `report.md`, with `plan.json` beside it, in `~/pisot-test-runs/<run id>/`.\
It opens with "Ready for a readiness run: yes" or "no", and the reasons.

* **Per node:** the states it reached, the seconds of each step, the self-test result and its seconds, and the settings table.
* **Spend:** the node's modelled spend at the first and last reading, and the check's cost by time on at the hourly rate.
* **Exit status:** 0 only when every node is ready.

### Time and cost

How long a bring-up takes is not known yet: boot and power-off were never timed.\
The pieces that were recorded are below, from files on this PC; the first bring-up's `plan.json` will give the rest.

| What | Where | Recorded | Samples | Source |
|---|---|---|---|---|
| Self-test (fast), search part | Google, 32 vCPUs | 18 to 21 s | 4 | self-test folders in the gcs-cent1 archive, 2026-12-22 |
| Self-test (fast), search part | Oracle, 24 vCPUs | 36 s | 1 | self-test folder in an Oracle archive, 2026-12-24 |
| Self-test (fast) | AWS | not measured | 0 | a passed self-test's folder is deleted at the next one |
| Self-test (long) | any | not measured | 0 | none run |
| Drain: pieces finished or paused, leases handed back | AWS, Google, Oracle | 0.02 to 17.6 s | 8 | `last_drain.json` in archives and test-run folders |
| Clean stop to work again | Google | 140 to 152 s | 4 | `resume-stop-1`; whether the machine was powered off is not recorded |
| Power-off, until AWS reports it | AWS Spot | about 7 min, inferred | 1 | `ready-quick-1`: 438 s from the power-off to the next event, including a start attempt |
| Boot until the service works | any | not measured | 0 | the cost ledger's `boot` minutes are in S3, not read |

The worst case is every cut-off reached, which gives an upper bound on time and cost.

* **Per node:** 1,800 s in `start.sh`, 900 s for the self-test and 510 s in `stop.sh`, about 54 minutes.
* **Dearest node:** at $0.65 an hour that is $0.58 modelled, and $0.88 at the 1.51 AWS bill factor.
* **Four nodes:** `aws-east1`, `aws-west2`, `aws-east2` and `gcs-cent1` together come to $1.69 modelled, about $2.35 with that factor on the AWS nodes.\
  One node is on at a time, so this takes up to about 3.6 hours.

## Settings under test

The nodes run with their own settings, as a t=14 run would.\
These are the settings the run puts under load, where each comes from, and why it was chosen.

| Setting | Value | Set by | Basis | What this run shows |
|---|---|---|---|---|
| Workers | one per core | `run.sh` default (`PISOT_WORKERS`) | 32 running gave about 20% more total speed than 24 and 43-51% more than 16 (`docs/TIMEOUT_MEASUREMENTS.md`) | busy share per node |
| Window (cells open at once) | 5 per node | `PISOT_WINDOW=5` in each cloud cluster file; without it `run.sh` uses workers + 2 | with window 5, runs after deeper splitting (#58) were 1-5% idle; before it, one run was 38% idle at its end | busy share per node |
| Split timer | 120 s | job default (`sub_timeout`) | no attempt was killed or split in 46,212, and hand-out costs 0.04% of core time (`docs/TIMEOUT_MEASUREMENTS.md`); no other value was run side by side | pieces and timeouts |
| Drain | 30 s on a preemption, 180 s on `stop.sh` | `run.sh` defaults (`PISOT_DRAIN_SECONDS`, `PISOT_PATIENT_DRAIN_SECONDS`) | survivor checks now pause on a stop too (#147), so a stop loses at most the check in hand | drain time and work lost per stop |
| Lease | 30 min, renewed every 5 min | the test queue's default; a test job has no setting for it | never measured: how long a crashed node's cells wait | how long until each cell is taken over |
| Wait for held cells | 60 s, then the job loop looks again at least every 60 s | `jobs.py` sets `PISOT_HELD_WAIT_SEC=60` for jobs; `job_loop.py` checks the queue for a lapsed lease | a node with no free cell leaves the job and comes back when a cell is freed, so it can do other jobs meanwhile | whether the others take the crashed node's cells |
| Checkpoint upload | every 10 min while working, and before leases are handed back on a clean stop | worker defaults (`PISOT_CKPT_SYNC`, `PISOT_CKPT_SYNC_SEC`) | lets the next node go on from the furthest copy | uploads and downloads per node |
| Self-test at power-on | once per boot and code version | `run.sh` (`PISOT_POST`, default `fast`) | a node on the job list tests itself before it takes work | how long each return takes |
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
* **Stops and preemptions:** each drained cleanly, with no piece abandoned at the deadline.\
  The report shows the drain time, the work saved and lost, and how soon the node worked again.
* **Crashes:** each crashed node held at least one cell, and every cell it held was claimed again by another node within the lease plus 10 minutes.
* **Steps:** no step of the plan failed (`plan.json`, `failed_steps`).

It also shows, without passing or failing on it: each node's role, busy share, claims and takeovers, checkpoint uploads and downloads, and cells finished by more than one node.

## What the dashboard shows

The job is an ordinary search test run, so the dashboard draws it by the rules in `docs/TEST_RUNS.md`, "The shared visuals".\
Nothing in the readiness run changes the page.

* **Rows:** a `TEST` row for each t of the run, with its own cells lit and a row percentage that counts the running cells too.
* **Node marks:** each row has a mark for every node on the page, and the nodes on this job have theirs lit while they work for it.
* **Box:** a Testing Checkpoints box with the `‹ about` text of the job, and event counts that include steals, since the queue is shared.
* **Nodes that are off,** and nodes waiting for held cells, stop lighting their marks.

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
* **Cells and nodes:** each node opens up to 5 cells at once, so with N nodes up to 5N cells are claimed in the first minutes.\
  With more nodes than the cells can feed, the extra nodes wait idle and cost money without adding events.
* **`--cells` replaces `--t`, it does not add to it.**\
  With `--cells`, only the named cells are searched, even with `--t` given.
* **Budget:** `--budget` (default $4) is what each node may spend on this run.

## Cost

The run stops the job when any node has spent more than `--budget` since its first reading, which the script takes once a minute from the node's own cost state.

* **Not the node's guard:** jobs have no spending limit of their own (`docs/JOBS.md`), so `--budget` lasts only while the script runs.\
  If the script dies, the job runs to its end, the nodes wait out their idle grace and power off, and only each node's own cap (`PISOT_BUDGET_USD`, at most $30 by the project's rule) is left.
* **Not counted:** time before the first reading of a node (boot and self-test), and disks while a node is off.
* **Above the model:** the model counts only the time the node's watcher runs.\
  On 2026-12-22 the AWS bill was 1.51 times the model, mostly from time the model did not see (`docs/COST_ACCOUNTING.md`).\
  Disk and public address add about $0.016 an hour per AWS node, also while it is off.

Worst case while the script runs, with `--budget 4`:

| Nodes | Modelled cap | Times 1.51 | Expected for a 2-hour run (inferred) |
|---|---|---|---|
| 3 | $12 | $18 | $3 |
| 4 | $16 | $24 | $4 |
| 6 | $24 | $36 | $4-5 |
| 8 | $32 | $48 | not possible: the fleet has 7 cloud nodes at most, with the Oracle machine split in three |

The expected column assumes AWS and Google nodes at $0.40-0.65 an hour and Oracle nodes of 4 OCPUs at about $0.15 an hour (`oci_rates` in `lib.sh`, not checked against Oracle's price list).

* **Where it shows:** a node with `PISOT_COST_LEDGER` records the run's time as `test:<run id>` (`docs/COST_LEDGER.md`).

## Limits

These are the failures the run does not imitate, and the ones it can meet by accident.

* **The crash** is an immediate power-off after a disk sync.\
  A crash that loses recent writes is not simulated.
* **The watchdog:** crashed and stopped nodes are parked, so the orchestrator's watchdog does not bring them back.\
  In real use the watchdog restarts a preempted node; this run brings it back itself.
* **Idle nodes power off:** a node with no free cell leaves the job and powers off after its idle grace (30 minutes by default).
* **How much grace:** a crashed node's lease lapses 30 minutes after its last heartbeat.\
  An idle node looks again about once a minute (`job_loop.py`), so a node that runs out of work at the crash needs about 32 minutes of grace.
* **Why 40:** the 40 asked for above leaves 8 minutes to spare.\
  A node out of work earlier needs the crash time plus 32 minutes, for example 52 with the crash at 20.
* **More nodes than the work can feed** run out of work at the start, so they need that longer grace.\
  Otherwise the report fails with cells never claimed again.
* **The lease is always 30 minutes:** a test job has no lease setting, so the run cannot try a shorter or longer one.
* **One provider's events are not another's:** a preemption here is a stop through the cloud's interface.\
  A real Spot reclaim gives 2 minutes' notice on AWS and 30 seconds on Google, which this does not imitate.

## Short mechanics check

To see that the steps work without measuring anything, use a smaller plan on t=11.\
It cannot be short any more: the lease is fixed at 30 minutes on the job path, so the takeover after a crash comes 25-30 minutes later in any case.

```
python3 cluster/ops/readiness.py --nodes <steady>,<other> --t 11 --run-id ready-quick-N \
    --preempt-at 2 --preempt-for 1 --stop-at 12 --crash-at 16 --budget 2
```

* **Two nodes** are enough for the mechanics: the second is `both`, so it takes every event in turn and crashes last.
* **t=11 or larger:** t=10 finished in 2.5 minutes on three nodes, before the crash, so the crashed node held nothing (the report fails such a run).
* **A shorter lease** needs a `lease_ttl` setting for test jobs in `cluster/jobs.py`, passed to the worker and to the job loop's check of the queue.\
  It does not exist; adding it is a separate change.
* **What it shows:** cells are shared, a reclaimed node drains and comes back, and a crashed node's cells are claimed again.\
  It does **not** show how much a real node loses, or speed.

## Measuring speed and cost on the same run

The same job can feed the cost and time estimates only where the readiness events leave the numbers alone.\
This says which numbers stay clean; the tools to fit an estimate from them do not exist yet.

| Where | Clean for timing and cost? | Why |
|---|---|---|
| A cell a `steady` node claimed fresh and finished itself | yes | no event touched it; it started from no other node's checkpoint |
| A cell taken over from a crashed or preempted node | no | it started from a checkpoint up to 10 minutes old, and the work since then was done twice |
| The preempted and crashed nodes | no | their times include drains, boots, self-tests and lost work |
| Idle time while cells are held | no, as speed; yes, as the cost of a crash | it is what a crash costs a real run |
| The provider's bill | only for a whole day with nothing else on that provider | bills are daily per account; a stopped node's disk is billed too |

* **What the run records already:** each node's attempts, claims, finishes, drains and checkpoints (`shadow_ledger.jsonl`), each cell's search nodes and seconds (`analysis/bench_history.py`), each node's modelled spend (`cost_state.json`), and where `PISOT_COST_LEDGER` is on, a per-minute record by activity: `test:<run id>`, `boot`, `selftest`, `drain`, `idle`.
* **What `plan.json` adds:** each node's role and machine type, the events with their times, and each node's spend at the first and last reading.
* **What is missing:** a script that sorts cells into clean and disturbed and fits speed per machine type, a waste factor and the cost of a return; a cost ledger on every node; and bills finer than a day.

## What the first attempts found

The five attempts of 2026-12-22 and 23 stopped before a report.\
The repository does not record which attempt failed for which reason; these are the lessons written down at the time, and where each stands now.

| Finding | Where it stands on 2026-12-24 | Evidence |
|---|---|---|
| The ledger's core-hours were about four times too high at t=10 | not a fixed factor: on 8 t=12 cells the ledger was close (see "Choosing the work") | `benchmarks/history.jsonl` |
| Starting an AWS spot node right after a stop fails with `IncorrectSpotRequestState` | fixed: `node_start` tries again every 30 s, up to 10 times | `cluster/ops/lib.sh`, `node_start` |
| An AWS power-off takes about 6 minutes to confirm | unchanged; planned times slip by that much | `wait_state stopped 600` in `readiness.py` |
| `test.sh start` refuses a node with `PISOT_JOBS` set, or one on another test run | no longer applies: the run is a job now.<br>A node on another job is refused before anything starts | `readiness.py`, `preflight` |
| A failed step used to stop the run and leave nodes on | fixed: the failure is logged, the nodes are still collected and powered off, and the script exits non-zero | `readiness.py`, `step` |
| A node powered itself off before it was collected | fixed differently: `--keep` belonged to `test.sh` and is gone; at the end the run powers on every node that is off, crashed or idle, to collect its folder | `readiness.py`, `finish` |
| A script started from an agent session dies when the session restarts, leaving nodes on | unchanged: launch it detached, for example with PowerShell `Start-Process wsl.exe -WindowStyle Hidden` running a `.sh` file that calls `readiness.py` | none in code; a way to launch it |
| The run waited for every cell in the running nodes' results, so cells the crashed node finished before it went off kept it waiting until `--max-hours` | fixed: the job list's `done`, or a node's `job_done`, ends the wait | `readiness.py`, `progress` and `job_state` |
