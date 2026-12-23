# Jobs

A node is on or off. While it is on, it takes the most important job from a shared list, does
it, and takes the next one. Whether work counts toward the proof is a property of the job, not
of the node.

This is off by default. A node takes jobs only when `PISOT_JOBS` is set in its `node.env`;
without it, the node works from `PISOT_MODE` and `PISOT_T_MIN`/`PISOT_T_MAX` as before.

## Use it

```
python3 cluster/ops/job.py list
python3 cluster/ops/job.py start bench-1 --t 9 --kind benchmark --by Drew --alone
python3 cluster/ops/job.py start redo-1 --cells B13.1.7 B13.1.8 --kind verification --by Drew
python3 cluster/ops/job.py start t14 --t 14 --proof --queue s3://<bucket>/queue/t14
python3 cluster/ops/job.py start bench-1 --priority 5    # interrupts anything lower
python3 cluster/ops/job.py stop bench-1                  # its place is saved
python3 cluster/ops/job.py start bench-1                 # goes on from there
```

* **A job is a test unless you say `--proof`.** A proof job also has to name its queue.
* **Starting a job starts no machine,** unless you add `--wake N` (see "Wake nodes"). Otherwise use
  `cluster/ops/start.sh`. The command says when no node that could take the job has reported lately.
* **A new test job needs `--what`, `--learn` and `--series`,** in plain English for the dashboard
  (`docs/TEST_RUNS.md`). The examples here leave them out.
* **`--alone`** gives the whole job to one node, for benchmarks. Otherwise nodes share the cells.
* **`--cells B13.1.7 B13.1.8`** searches only those cells. A cell is written
  CASE T.DELTA.L: `B13.1.7` is case B, t=13, δ=1, L=7. Without `--t` the cells say which lines.
  A cell the search would skip anyway (one past the L cap) is still skipped. Put the options
  after the id.
* **Cells in a proof job** limit what a node claims, and nothing else. Every other cell stays
  in the proof queue as it was, for other nodes and other jobs; the job is done when its own
  cells are. A cell the queue already marks done is not searched again: naming it does not
  reopen it.
* **`--node aws-east1`** limits a job to that node. Repeat it for more nodes.
* **`--searcher`, `--verifier` and `--enum-q`** swap code or searcher switches, in test jobs only
  (`docs/TEST_RUNS.md`).
* **Trying a cut** on the reference cells has its own command: `docs/EVALUATE.md`.
* **`--survivors <file>`** makes a checker run: known survivors go to the verifier, no search.
* **Settings are fixed once a job exists.** To search something else, use a new id. Priority,
  nodes, the note and the description can change.

## Wake nodes

```
python3 cluster/ops/job.py start bench-1 --t 9 ... --wake 2       # queue it, then start up to 2 nodes
python3 cluster/ops/job.py wake bench-1 --dry-run                 # what would start, for a queued job
python3 cluster/ops/evaluate.py run cut-7 ... --wake 1
```

Without `--wake` nothing starts a machine. With it, this command runs once on your machine, shows each
node with its price and what it decided, and asks before starting anything (`--yes` skips the question).
Nothing runs in the background. Nodes power themselves off after the grace period, so nothing here stops one.

A node is started only if all of these hold. Anything unreadable means no.

* **Opted in:** its cluster file has `WAKE=auto`. This PC's own node is never started.
* **Not parked by a person:** a marker the node wrote itself for "out of work", "idle" or "job done" is fine.
  A person's marker, a budget cap, a crash loop and a failed self-test keep it off. `start.sh` clears a marker.
* **Powers off when idle:** its last report to the job list says so. A held node, or one that has never reported,
  is skipped: start it once with `start.sh` so it reports.
* **Budget:** its feed can be read and is under 95% of its budget, and the budget is set and at most $30.

Limits: at most 2 nodes per command, 1 for an `--alone` job. Nodes already on or starting count toward the number.
The cheapest node goes first. The command refuses if the fleet's modelled spend plus the starting nodes' remaining
budgets would pass $200, and warns past $160 ($200 is Amazon's total, the smaller of the two clouds). That spend is the nodes' own total since deploy, not the working total.

* **A node stays on** if its `node.env` was changed after its last report (for example it was held), or it has a
  `stay_up` file. It then runs until its budget cap.
* **A job queued while a node powers off** finds it counted as up. Run `job.py wake <id>` again.
* **Every wake pays for a self-test.** That cost has not been measured.
* **Parked markers do not stop AWS.** Only a watchdog reads them. Whether AWS restarts a persistent Spot request
  after a stop from inside the node or from the API is documented as "no"; check it once before relying on it.

## What a node does

1. **Start:** it updates its code and runs the self-test, as every proof node does.
2. **Choose:** highest priority first, then oldest. It looks at the list every 30 s.
3. **Switch:** if its job is stopped, or a job of higher priority appears, running searches save
   their place and the node moves on. Equal priority waits its turn.
4. **Between jobs:** it looks for new code, at most every 10 minutes, by the rules of `update.sh`.
5. **No job left:** the usual grace period and notice, then it powers off. A new job in that time
   is taken at once.

| A job ends because | The node |
|---|---|
| every cell is done | marks the job done |
| other nodes hold the remaining cells | does other jobs; comes back when a cell is finished or freed |
| it crashed 3 times in a row | leaves it alone; `list` shows `GIVEN UP`; `start <id> --retry` clears that |
| its settings are refused | leaves it alone |
| the node's budget cap is reached | powers off |

If S3 cannot be read, a running job goes on. `PISOT_HOLD=1` still means no work at all.

## What keeps tests out of the proof

* **Places:** a test job's cells are in `<bucket>/queue/test-runs/<id>`, its files in
  `$DATA/speculative/<id>/`. Only a proof job can name a proof queue.
* **Proof jobs are plain:** certified caps, today's searcher and verifier, no `ENUM_Q_*` switches.
* **Checked twice:** by the command that writes the job and by the node that reads it
  (`check` in `cluster/jobs.py`). `worker.py` still makes its own checks after that.

## Set up a node

1. **Address:** put the list next to the queues, and the same line on your own machine:

   ```
   PISOT_JOBS=s3://<bucket>/queue/jobs                          # node.env
   echo 's3://<bucket>/queue/jobs' > ~/.config/pisot/jobs_uri   # your machine
   ```

2. **Permission:** the node needs get, put, delete and list on `queue/jobs/*`, on
   `queue/test-runs/*` and on each proof queue it may be given. A role that covers `queue/*`
   has this. An access key limited to one proof queue does not.
3. **Restart** the node's service.

`PISOT_MODE`, `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_CAPS_MODE` and the `PISOT_TEST_*` lines are then
ignored. The budget, price, notices, feed and relay lines still count. To go back, remove
`PISOT_JOBS` and restart.

## How it is built

* **`cluster/jobs.py`:** the job format, the safety checks and the list in S3.
* **`cluster/node/job_loop.py`:** the node's loop. `run.sh` hands over to it, and it starts
  `run.sh` again once per job, so jobs share all of today's code for the feed, budget, notices
  and draining.
* **`cluster/ops/job.py`:** the commands.
* **Tests:** `python3 -m unittest cluster.node.test_jobs -v`.

## Limits

* **Budget:** it belongs to the node, not the job. There is no spending limit per job.
* **Dashboard:** it shows a job as the test or proof work it is, but has no view of the list.
* **`--alone` jobs** keep their progress on one node's disk. `release` lets another node start
  such a job from zero.
* **Finished jobs** stay in the list, hidden unless you pass `--all`.
