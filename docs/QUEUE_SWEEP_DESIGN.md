# Queue sweep: a proposed design for step 3

This is a proposal, not a result. Nothing here has been run, and nothing runs until Drew approves it (`PROPOSE-FIRST`).
It follows step 2 of the queue review ([QUEUE_REVIEW_FABLE.md](QUEUE_REVIEW_FABLE.md), PR #513), where ten plain-worker runs showed that a cell's wall time follows its longest chain of dependent pieces.

## What the sweep asks

This section says the one question, so the runs can be judged against it.

- **Question.** How do the slice timer and share-long change the wall time of one search-bound cell and one check-bound cell?
- **Why these two.** Both act on cause 1, the leftover search handed out one timer-long slice at a time.
- **Not asked.** Window, lease times, split depth, claim order, check parallelism and worker count.

## What is varied

This section lists the settings and the values, so the grid is not a surprise.
The values are my picks. None is derived, and the review warns that today's defaults are untested.

| Setting | Values | Why |
|---|---|---|
| `--sub-timeout` | 30, 60, 120 s | 120 s is today's default; under 20 s `enum_q` has no self-stop |
| `PISOT_TEST_SHARE_LONG_SEC` | off, 10, 30 | 10 s gave 1.6 to 1.8 times on `A12.0.5` |

- **Grid.** 3 timers times 3 share-long values is 9 settings. The `120 s, off` setting is the existing baseline, so I would run it again rather than reuse run 1 or 4.
- **Cells.** `A12.0.5` (no survivors, pure search) and `B12.1.4` (check-bound).
- **Code.** One commit for every run, so nothing but the settings differs.

## How it would run

This section says where and how many times, so the cost and the time can be checked.

- **Nodes.** `aws-west2` and `gcs-cent1`, both 32 cores, each running the whole grid alone with `--alone`. Placement stays with `--pick-only`; I would show the pick and the price first (`NODE-PLACEMENT`).
- **Repeats.** The two nodes are the two repeats. They are different CPUs, so a gap between nodes is a hardware gap too, not only noise.
- **Order.** Settings in a shuffled order, the same on both nodes, so a slow hour does not land on one setting.
- **One job at a time.** Two queued jobs split across nodes, so each node gets the next job only after the last one finishes.
- **Job text.** Plain English in `--what`, `--learn` and `--series`, written to the job rules in [JOBS.md](JOBS.md).
- **Budget.** `--budget 1` per job, as in the profile runs.

## What it would cost

This section gives the estimate, so Drew can say go or defer. These are modelled from runs 1 to 5, not measured for this grid.

| Item | Estimate | Basis |
|---|---|---|
| Runs | 36 | 9 settings, 2 cells, 2 nodes |
| Wall time | about 2 h | 9 pairs of about 12 min, per node, in parallel |
| Node cost | about $2.5 to $3.5 | about $0.035 an `A12.0.5` run, about $0.09 a `B12.1.4` run |

- **Power-on.** Both nodes would need to be on, which is a separate cost shown by `--pick-only`.
- **Hard cap.** At most $1 per job, so $36 in the worst case, and a run that goes over twice its expected time is stopped.
- **Abandon rule.** Stop a run at twice its expected time: 8 min for `A12.0.5` and 18 min for `B12.1.4`. Rows from an abandoned run count for nothing.
- **Progress.** `job.py wait` copies each run as it ends, and results are written to the run folder as they come (`BREADCRUMBS`).

## What it would and would not show

This section says how far the answer can be trusted, so the sweep is not read as more than it is.

- **Would show.** Whether a shorter timer, share-long, or both move the wall of each cell shape, and whether they add up.
- **Would show.** How big the gap between two nodes is, from the repeat on a different CPU.
- **Would not show.** A best value. Three values per setting is a rough curve at most.
- **Would not show.** Anything about the piece queue, the plain worker with fan-out, or cells with more than one cell in play.
- **Would not show.** Anything about `t=14`. Cell sizes there are unmeasured.

## Order of work

This section says what comes first, because a sweep on the current code would hit cause 2 and cause 3 again.

1. **Approve this design,** or change the grid.
2. **Run the sweep on the current code** if the aim is only to rank settings that exist today.
3. **Build the fixes first** if the aim is to find the best settings after them: publish children at search stop, divide the check among cores, split leftovers at once in the plain worker. Each is its own proposal and stays off by default (`OFF-BY-DEFAULT`).

My recommendation is step 2 first. It is cheap, and it shows which settings are worth re-testing after the fixes.

## Decisions for Drew

This section lists what only Drew can decide.

- **Go, defer or change** the grid above.
- **Cost of powering on** `aws-west2` and `gcs-cent1`, shown when I run `--pick-only`.
- **Whether to wait for the fixes** before sweeping.
