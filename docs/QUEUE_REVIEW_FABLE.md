# Queue and job system: Fable's review (step 1)

This answers step 1 of [QUEUE_SWEEP_FOR_FABLE.md](QUEUE_SWEEP_FOR_FABLE.md), and most of step 2's questions, from runs we already have.\
No new run was made for it, and nothing here counts toward the proof.

Written 2026-12-27 from `origin/main` at `57dc3cf` and the saved run folders in WSL under `~/pisot-test-runs/`.

## The short answer

A cell's wall time is not set by how many cores work on it.\
It is set by its longest chain of pieces that must run one after another, and that chain is made by how the worker hands out leftover work.

- **Cores mostly wait.** On `B12.1.4` the real computing is 3,158 core-seconds, which is 99 s on 32 cores.\
  The plain worker took 559 s and the piece queue with fan-out took 428 s on 50 cores.
- **More cores change nothing.** A replay of the plain run gives 559 s on 32, 64 and 128 cores alike.
- **Three causes are in shared code.** They bind the plain worker and the piece queue equally, so no queue setting can remove them.
- **Two more causes belong to the piece queue.** Its one dispatch thread and its end-of-cell assembly.
- **The settings were tuned where they do not bind.** The 120 s timer and window 5 were judged on full rows with busy cores, and the chain only shows when cores are idle.

## What limits wall time

This section names the five causes, each with the run that shows it.\
A "piece" is one range of the search that one process works on.\
The "survivor check" is the Python step after the search (`filter_lines` in `q_search.py`): prefilter, AM-GM, then the Astra walk and LLL for each survivor.

### Cause 1: leftover search is handed out one long slice at a time

`enum_q` stops itself 10 s before the timer and prints where it stopped (its cursor).\
The rest of its range comes back as a few child pieces, and one of them holds nearly all the remaining work.\
That child runs alone for a full slice, stops, and the pattern repeats.

- **Shown by `A12.0.5`.** It has no survivors at all, so it is pure search: 2,710 core-seconds, 85 s on 32 cores.\
  It took 343 s in `win-5`, and its longest chain was 334 s: three slices of about 110 s and one of 6 s.
- **Again in `win-1b`.** The same cell took 296 s against an ideal of 73 s.
- **This is an `enum_q` tail.** `SHARING_DEAD_END.md` allows sharing proposals exactly when a profile shows one.

### Cause 2: a stopped piece keeps its leftover range until its own check ends

A piece runs its search and then its survivor check in one process (`run_spec_isolated`).\
The cursor is returned only when the check is over, so the leftover range waits for a check it does not depend on.

- **Shown by `win-1b`.** Ten stopped pieces held their children a median 133 s, at most 191 s, after their search had ended.
- **It is the chain.** The 559 s were three pieces in a row: 109 s of search and 123 s of check, then 109 and 154, then 63 and 1.
- **Replay.** Publishing children when the search stops gives 374 s on the same pieces.

### Cause 3: one piece checks all its survivors in one process

The check walks a piece's candidate lines one by one on one core.\
Each line's result depends on that line alone, as `_filter_from` says, so the lines could be checked on any cores in any order.

- **Shown by `B12.1.3`.** Search 311 core-seconds, check 503, ideal 25 s on 32 cores.\
  It took 339 s because one piece ran alone for 337 s: 56 s of search, then 281 s of check.
- **Replay.** Cutting the check into 5 s jobs gives 71 s on 32 cores.
- **The check is finely divisible.** Of 18,455 survivors in `B12.1.4` the slowest took 3.6 s.\
  The 156 that reach LLL take 438 of the 1,067 s; the 1,000 slowest take 68%.

### Cause 4: the piece queue has one dispatch thread

In piece-queue mode one thread collects finished pieces, commits them, fans out and claims new ones.\
Every table call on it waits for the node's share of the free table (20 units a second, divided by the live nodes).

- **Shown by `pq-fan-4`.** Search and check were 3,506 core-seconds.\
  Finished pieces then waited 2,723 core-seconds for the dispatch thread, and commits took 287.
- **Small pieces cost the most.** 840 of the 1,028 pieces computed for under 1 s, and they waited or committed for 2,304 s.
- **Pacing does bind.** Pacing waits were 133, 274 and 181 s of node walls of 429, 308 and 310 s.\
  A record costs about 4.3 write units, so three nodes get about 1.6 pieces a second each.
- **Also without pacing.** In `win-5-pq` (one node) the thread spent 346 s committing and 147 s claiming out of 635 s.

### Cause 5: the piece queue assembles the cell at the end, on one thread

When every piece is finished, one node reads all records, checks coverage and writes the row.

- **Shown by `pq-fan-4`.** The last piece ended at 375 s and the run at 428 s.\
  Assembly took 48.8 s, of which 38.1 s was reading 1,280 records at a third of the read budget.
- **It grows with the piece count.** Fan-out and early splits make more records, so they lengthen this step.

## What the replay is, and how far to trust it

The replay re-runs a saved plain-worker ledger with the same pieces and the same seconds, changing only when work becomes available.\
It is a model, not a measurement.

- **It reproduces the runs.** As-run replays give 559.4 s against 559.2 s measured (`win-1b`), and 596.4 against 598.2 (`win-5`).
- **It cannot change the pieces.** A shorter timer or an earlier split makes different pieces, so the replay cannot size cause 1.
- **Slower when full.** One process searches about 1.5 times slower with 32 running than with 16 (`TIMEOUT_MEASUREMENTS.md`).\
  So read "99 s ideal" as roughly 100 to 150 s.

| `B12.1.4`, 32 cores | Wall | Kind |
|---|---|---|
| As the worker runs now | 559 s | measured |
| Children published at search stop | 374 s | replay |
| And the check cut into jobs | about 300 s | replay |
| Leftover search also split at once | 100 to 150 s | inferred |

## What each setting really does

This section reads each setting from the code, because several names promise more than the code does.\
"Tested" means a finished run on real nodes compared it with another value.

| Setting | Default | Tested |
|---|---|---|
| `--sub-timeout` | 120 s | 30 s, once |
| `PISOT_TEST_WINDOW` | 5 | 5 against 1, once |
| `PISOT_TEST_SHARE_LONG_SEC` | off | 10 s, once |
| `PISOT_TEST_PIECE_QUEUE_SHARE_SEC` | 10 s | 2 against 10, once |
| `PISOT_TEST_PIECE_QUEUE_FANOUT` | off | 4, one cell |
| `PISOT_TEST_PIECE_QUEUE_PROACTIVE_SPLIT` | on | no |
| `PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH` | 99 | no |
| `PISOT_SPLIT_DEPTH` | 6 | no |
| `PISOT_CLAIM_ORDER` | `list` | simulated |
| Lease times | 300 s, 1,800 s | no |
| `--workers` | one per core | 16, 24, 32 in one run |

- **`--sub-timeout`.** It limits only the search part of a piece: `enum_q` stops at the timer minus 10 s, and the check after it has no limit.\
  Under 20 s there is no self-stop, so the search is killed and its work is lost.\
  It sets the slice length in cause 1, so it matters most when cores are idle.
- **`PISOT_TEST_WINDOW`.** How many cells one node holds at once in the S3 cell queue.\
  The piece queue never reads it, so "window 5 plus piece queue" (`win-5-pq`) tested nothing about the window.
- **`PISOT_TEST_SHARE_LONG_SEC`.** With idle cores and nothing to pick, the longest-running `enum_q` older than this is asked to stop at its cursor.\
  It cannot touch a piece that is in its check, and the leftover still waits for that check (cause 2).\
  `sharelong-*` ran it on `B12.1.3` and `A12.1.3`, where the tail is the check, so "no gain" says nothing about search-bound cells.
- **Share-long, profile result.** On a search-bound cell it took 348 s down to 193 s (step 2 below).
- **`PISOT_TEST_PIECE_QUEUE_SHARE_SEC`.** The same stop signal, also answering other nodes' idle cores, at most 8 pieces at a time.
- **`PISOT_TEST_PIECE_QUEUE_FANOUT`.** After a stopped piece commits, its last child is halved up to this many times.\
  Each halving is a claim and a commit on the dispatch thread, so it adds to cause 4.
- **`PISOT_TEST_PIECE_QUEUE_PROACTIVE_SPLIT`.** At most 8 halvings when a cell is seeded, and only if it has fewer open pieces than twice the cores.\
  `B12.1.4` starts with 212 pieces, so on every run so far it did nothing.
- **Split depth.** How many leading coefficients a split may fix.\
  The piece queue sets 99, which becomes 11 at `t=12`; the plain worker uses 6.\
  So every piece-queue run so far also changed the split depth, and no comparison with a plain run is like for like.
- **`PISOT_CLAIM_ORDER`.** A job cannot carry it: it is not in `SETTINGS` and `job_env` sets only `PISOT_CLAIM_NODES`.\
  A node-wide value in `node.env` would reach every job on that node.\
  It only matters with several cells and several nodes.
- **Lease times.** They matter only after a crash, and no readiness run has finished (`READINESS.md`).

## Which settings go together

A sweep that varies one setting at a time would misread these, because they act on the same cause.

- **Cause 1 group.** Timer, share-long, share-sec, fan-out and split depth all decide how fast leftover search becomes many pieces.\
  They are substitutes, so they need joint arms.
- **Masked by causes 2 and 3.** On cells with many survivors, nothing in that group can show its effect until children are published early and the check is divided.
- **Piece size against the table.** Finer pieces need more table writes, and each node's share shrinks as nodes join.
- **Workers against the processor.** The second half of the hyperthreads adds less; see `TIMEOUT_MEASUREMENTS.md`.
- **Window, claim order, node count.** These only show on runs with many cells.
- **Independent.** `PISOT_TEST_BB` and the walk caps act inside the check, and lease times only after a crash.

## The three sharing systems

We have the S3 cell queue, the DynamoDB piece queue and the work list.\
This is a view from the documents and from `piece_worker.py`; I did not read `s3_queue.py`, `piece_store.py` or `work_list.py` line by line.

- **S3 cell queue: keep.** It is the only path that counts toward the proof.\
  Its limit is that one cell belongs to one node, and one cell was 45% of the `t=12` row.
- **Piece queue: keep off, do not tune yet.** Its purpose, several nodes on one cell, is the right one for a row bound by one cell.\
  But causes 1 to 3 bind it too, and causes 4 and 5 are its own.
- **Work list: keep, for program jobs.** It shares items of work that is not a search.
- **Duplication.** There are three sets of lease rules (S3 claims, piece leases, item leases).\
  The piece queue already borrows the work list's clock check, so one DynamoDB lease layer for pieces and items looks reachable (inferred, not designed).
- **What should die.** `PISOT_TEST_PIECE_MIRROR` duplicates what the piece queue records and changes no scheduling.\
  Nothing else should be removed before causes 1 to 3 are fixed and the rest is measured again.

## What must close before a piece-queue row could count

`SHARING_DEAD_END.md` lists two open conditions from the earlier `math-fable` review.\
I agree with both, and reading the code adds two.

- **B0 from A1's lines.** B0 must check A1's mode, `ENUM_Q_VERSION`, research switches and commit, not only the hash and line count.
- **Coverage.** Assembly must recompute the roots from `load_or_init_split`, and every split or stopped piece's children from its range and cursor.\
  Today `piece_store.walk()` proves only that the recorded tree is closed.
- **The cursor.** That the children of a stopped piece cover exactly the unsearched rest depends on `enum_q` walking each level in increasing order.\
  That argument is in a docstring (`_continue_specs`) and needs an independent review.
- **Split depth.** A row made at depth 11 must be shown equal to one made at depth 6, by a side-by-side run of whole cells.
- **Author.** Parts of this review judge what a row may count, so someone other than me should check these four items.

## What I would build, in order

These follow from the causes, and each is off by default behind a test setting.\
Each needs output identical to today's on whole cells before any other use.

1. **Publish children when the search stops.** Split `run_spec_isolated` into a search step that returns the cursor and a check step.\
   It removes cause 2 for both queues.
2. **Divide the check among cores.** Give the lines of one piece to several processes, as B0 already does with `_filter_chunk`.\
   It removes cause 3, and it multiplies with the faster Astra walk now being built.
3. **Split the leftover at once when cores are idle.** In the plain worker too, not only as fan-out in the piece queue.\
   It removes cause 1.
4. **Batch the piece queue's table calls** and take them off the one thread, then measure pacing again.
5. **Give jobs a claim-order field,** as its own small PR.

The faster walk shrinks the check but leaves the chains: a walk 3 times faster turns the 337 s piece of `B12.1.3` into about 110 s, and dividing the check turns it into about 20 s.

## Step 2: what the profile runs showed

I ran the profile on two nodes (`aws-west2`, `gcs-cent1`, 32 cores each), one run per setting per node.\
All answers match the committed ledger.\
These are test runs and count for nothing toward the proof. They are recorded in `benchmarks/history.jsonl` (#531).

| Run | Setting | Wall |
|---|---|---|
| 1 `A12.0.5` | today | 348 s, 308 s |
| 2 `A12.0.5` | `SHARE_LONG_SEC=10` | 193 s, 195 s |
| 3 `A12.0.5` | `--sub-timeout 30` | 276 s, 256 s |
| 4 `B12.1.4` | today | 560 s, 536 s |
| 5 `B12.1.4` | both changes | 463 s, 430 s |
| 6 `A12.0.5` | piece queue, fan-out 4, one node | 210 s |
| 7 `A12.0.5` | the same on two nodes | 210 s |

- **Chain equals wall.** In all ten plain runs the longest chain of dependent pieces matched the wall time to within 2 s.\
  Run 4 reproduced `win-1b` (559.7 s chain against 559.2 s).
- **Share-long helps search-bound cells.** On `A12.0.5` it gave about 1.6 to 1.8 times.\
  On `B12.1.4` it gave about 1.2 times, because the checks hide the gain.
- **Why not more.** In run 2 the tail is 18 pieces of about 10.6 s each, walking `E_2` from 589 to 656 at `E_1=87`.\
  They are range siblings, not one subtree resumed again and again. That is cause 1 with a shorter slice.
- **A second node gave nothing on run 7.** `gcs-cent1` joined about 2 minutes late and did 135 M of 647 M nodes.\
  `aws-west2` ran 209.7 s in both runs 6 and 7, which is a real coincidence (ledger times 07:12:44 to 07:16:14 and 07:20:05 to 07:23:35).
- **Fan-out at one node** beat today's setting (210 s against 308 to 348 s) but not share-long (193 s). The runs used different code, so this is a hint, not a verdict.

**Predictions that missed.**
- **Run 2:** predicted 100 to 170 s, got 193 to 195 s.
- **Run 3:** predicted 120 to 200 s, got 256 to 276 s.
- **Run 5:** predicted "300 s or more", got 430 to 463 s, which held.
- **Cause of the misses:** the leftover walks as a serial chain of slices.

**Not shown.**
- **Plain worker with fan-out.** Inferred to fix the chain, never run.
- **Other values.** One value per setting, so no curve and no best value.
- **Code.** Runs 1 to 3 used `13d4228`, runs 4 and 5 `1b1249a`, runs 6 and 7 `9b5f579`; compare within a group.

## Step 3, as I now see it

I advise against sweeping every setting tonight.
- **Why.** Most arms would measure the same chains, on cells where the setting cannot show.
- **Instead.** A smaller series on the cause 1 group, with several values each, repeats and two cell shapes, would give real verdicts.
- **Design.** A proposed design is in `QUEUE_SWEEP_DESIGN.md` (#535).
- **Approval.** It needs Drew's agreement first.

## Not done

This lists what the review did not do, so it is not read as more than it is.

- **Models.** The replays and the 100 to 150 s figure are models. The five causes come from saved ledgers; the profile runs in step 2 are new.
- **Single runs.** Each run above happened once, on mixed commits; the profile runs once per node.
- **`pq-fan-4` chain.** Fan-out halvings are not in the ledger, so its dependent chain was not rebuilt; only totals and timelines were read.
- **Code not read in full.** `s3_queue.py`, `piece_store.py`, `work_list.py`, `claim_order.py`.
- **`t=14`.** No cell sizes, configuration, Oracle shape or ETA method yet; those wait for measurements.
- **Stale docs.** Corrected in their own pull requests: `TIMEOUT_MEASUREMENTS.md` in #533 and `SHARING_DEAD_END.md` in #534.

## Reproduce

This is how to get the numbers above again.

- **Inputs.** `~/pisot-test-runs/<job>/<node>/shadow_ledger.jsonl` for `win-1b`, `win-5`, `win-5-pq`, `pq-fan-4`, `pq-count-1`, `pq-fan-1`.
- **Phase totals.** Sum `phases.enum_sec`, `phases.filter_sec`, `collect_wait_sec` and `commit_sec` over `subtask_attempt` events.
- **Chains.** `split_at_cursor` events give each stopped piece's children; a piece starts at its event time minus `attempt_wall_sec`.
- **Replay.** `analysis/piece_chain.py replay <node folder> CASE,T,DELTA,L [cores]` (#523); `phases <run folder>` gives the phase totals.
- **Per-survivor seconds.** `lll_sec` of each survivor in the `B12.1.4` row of `win-1b`'s `results.jsonl`.
