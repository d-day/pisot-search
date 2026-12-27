# Queue and job system: review, profile, then sweep everything

For Fable. Written 2026-12-27 at Drew's request.
This is a request and a plan, not a result.\
Nothing here has run yet, and nothing here counts toward the proof.

## What Drew wants

Three steps, in this order.

1. **Review.** Read all recent development of the queue and job system.
   Say what is sound, what is duplicated, and what should die.
2. **Profile, while Drew is awake.** A limited profiling pass, minutes to
   a few hours, that he can watch and stop.
   Its job is to find where the time actually goes now, after fan-out.
3. **Sweep, while Drew sleeps.** One series of tests that sweeps every
   setting that could help.
   Every feature we have installed gets a verdict: verified working, or not.\
   All cluster nodes are dedicated to this series.
   Configure them however you judge best, inside the limits below.

The decision this feeds: how to run t=14.
Which queue, which settings, which Oracle shape (3 small nodes or 1 big),
and an honest ETA built from measurements, not from the dashboard formula.

## Where things stand (measured, 2026-12-26/27)

The piece queue scaled badly until fan-out (PR #499) landed.
Same cell `B12.1.4`, identical survivors (18,455) in every run:

- `pq-scale-1`, piece queue, no fan-out, 10 vCPUs: 861 s wall, 5,960 search-sec.
- `pq-count-1`, counters on (PR #497), 10 vCPUs: 834 s, 5,948.
- `pq-fan-1`, fan-out 4, 10 vCPUs: 731 s, 6,226.
- `pq-scale-4`, no fan-out, 4 nodes, 56 vCPUs: 701 s, 7,816.
- `pq-share-1`, split after 2 s, no fan-out, 56 vCPUs: 776 s, 11,652.
- `pq-fan-4`, fan-out 4, 3 nodes, 50 vCPUs: 428 s, 8,075.

Fan-out helps even on one node, so the serial leftover chain was real.
At 50 vCPUs utilization is still only about 38%, and search-seconds
inflate about 36% over the single-node baseline.

Something else is now the bottleneck.\
`docs/SHARING_DEAD_END.md` says the tail is the Python survivor check
(mostly the Astra walk), not `enum_q`.
That doc was merged the same night and already says one wrong thing:
"the fan-out fix is unmeasured."
Please correct it as part of this work, whichever way the sweep lands.

Every number above is a single run.
No repeats, no variance estimate, and no whole-cell baseline on the
same code as the piece-queue runs.

## Step 1: review

Read at least:

- `docs/SHARING_DEAD_END.md`, `docs/PIECE_QUEUE.md`, `docs/JOBS.md`,
  `docs/CLAIM_ORDER.md`, `docs/WORK_LIST_JOBS.md`,
  `docs/SHARED_WORK_LIST.md`, `docs/TEST_RUNS.md`
- `cluster/jobs.py` (the `SETTINGS` allowlist), `cluster/s3_queue.py`,
  `cluster/piece_queue_dynamo.py`, `cluster/piece_store.py`,
  `cluster/work_list.py`, `muse-resume/pipeline/piece_worker.py`,
  `muse-resume/pipeline/claim_order.py`
- `benchmarks/history.jsonl` and the counters from PR #497

Questions to answer in writing:

- We have three sharing systems: the S3 cell queue (the only one that
  counts toward the proof), the DynamoDB piece queue, and the work list.
  Is that the right end state, or should one die?
- The piece queue has two open math-fable conditions (B0 cache rule,
  assembly coverage; see `SHARING_DEAD_END.md`).
  What exactly must close before a piece-queue row could count?
- `PISOT_CLAIM_ORDER` is an environment variable, not a job setting.
  Can a job even carry it today?
  If not, that wiring is part of this work, as its own small PR.
- Which settings interact, so the sweep must vary them together,
  and which are independent?

## Step 2: profile while Drew is awake

Limited: minutes to a few hours, on the dashboard, stoppable.
Proposal first, per `docs/TEST_RUNS.md`: where it runs, expected wall
time and its basis, cost, what it can and cannot show, recommendation.
Drew gives the go for this step while he is awake.

What the profile must settle:

- Where the 428 s of `pq-fan-4` goes: `enum_q`, survivor walk, LLL,
  dispatch, DynamoDB pacing (`paced_sec`, throttled units), assembly.
- Whether the tail is still the walk, now that fan-out feeds idle cores.
- Per-node and per-core use over time, not just totals.
  Busy cores stayed near 9 to 13 before fan-out, whatever the node count.
- The counters from PR #497 on a fan-out run.
  If pacing is near zero, DynamoDB features buy nothing and the sweep
  should not spend runs on spill or lease settings.

Use the shadow ledger and `analysis/shadow_aggregate.py`.
Do not invent a new measurement layer if the ledger already has it.

## Step 3: the overnight sweep

One series, all nodes dedicated, configured as you judge best.
Drew approves the series, its cost cap, and its stop rules before he
sleeps; after that it runs without him.

Every run goes through the harness (`cluster/ops/job.py`), shows on the
dashboard, and carries `--what`, `--learn`, and `--series`.
Record every run in `benchmarks/history.jsonl`.

Sweep everything that could help.
At minimum, each of these gets a verdict:

| Setting | Values | State today |
|---|---|---|
| Claim order | four orders | simulated only |
| Fan-out | 0, 2, 4, 8, 16 | 4 measured once |
| Core parallelization | workers, window | window 5 today |
| Share-long | off, 30 s, default | no gain measured |
| Piece queue | on, off | no same-code baseline |
| Share-sec | 2, 10, 30 | 2 bad pre-fan-out |
| Proactive split | on (default), off | never isolated |
| Split depth | default and one shallower | never swept |
| Piece mirror | on/off | mutually exclusive with piece queue |
| Subtask timer | 120 s and one alternative | 120 s measured good; confirm |
| Lease times | defaults, unless counters say otherwise | only matters on crash |
| Work list | split, concurrency | never ran real |
| Survivor check | BB python/c, threads | C 5.4x, hard only |

Design rules for the series:

- **Parity gate on every run.** Same cell, same survivors, same
  candidates, node count accounted for.
  A fast run with different answers is a failure, not a result.
- **One whole-cell baseline on current code**, so "faster" has a meaning.
- **Repeats where it matters.** At least the winning configuration and
  the baseline run twice, so variance is a number, not a hope.
- **More than one cell shape.** `B12.1.4` is the comparison cell, but
  include a heavy cell (the `A12.1.6` kind, about 45% of its row) and
  ideally a t=13 or t=14-shaped cell, so the verdict transfers to t=14.
- **Interactions you found in step 1** get joint arms, not one-at-a-time.
- **Abandon rule per run.** A run that cannot beat the baseline by a
  margin worth having stops early and says so.
  Do not burn the night finishing arms that have already lost.
- **Partial results while running**, per `docs/TEST_RUNS.md`.

## Limits

These bound the series however you configure the nodes.

- Test mode only. Nothing in this series counts toward the proof,
  and no proof job settings change.
- Getting the correct answer outranks spending order.
  Do not prefer a node because its credit expires sooner,
  and do not shrink the series to fit a cap.
  Budget caps are per service, not per node and not fleet-wide,
  but Drew will raise them if the series needs it.
  State the series cost in the proposal Drew approves,
  and say plainly if a cap has to move.
  All seven nodes up is about $2.31/hour at current rates;
  an 8-hour night with everything up is roughly $18 to $22 modelled,
  and modelled cost has run about 1.5x under billed on AWS.
  Say which is which.
- Oracle is 3 small nodes (24 vCPU total) or 1 big node (24 vCPU),
  never both, and switching means deleting one group.
  No shape switch mid-series, full stop.
  Pick the shape before the series starts and hold it,
  so arms stay comparable.
  The 96-core pay-as-you-go upgrade is blocked on payment setup;
  do not plan on it.
- `oci-free-micro` is the orchestrator host, never compute.
- Never `git reset --hard` on a running shard.
- New behaviour stays off by default until Drew turns it on.

## Deliverable

One write-up, in this PR or its successor, that Drew can act on:

- A verdict per feature: keep, kill, or keep-off-by-default,
  each with the run that decided it.
- The recommended t=14 configuration: queue, settings, Oracle shape.
- An ETA method from measured nodes-per-second and cell costs,
  with the uncertainty stated, replacing the dashboard's hardcoded ranges.
- Corrections to `docs/SHARING_DEAD_END.md` and any other stale doc
  the sweep proves wrong.
- What remains unreviewed before any of this could count toward the proof.
