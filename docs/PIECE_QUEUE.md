# The piece queue

Every node in a shared test run works on single pieces of a cell, not whole cells.
Fast nodes can no longer hoard the grid while others sit idle.
It is off by default, it runs in test runs only, and nothing here counts toward the proof.

## What it does

Each cell is cut into pieces (ranges of the first search levels).
Pieces and leases live in the DynamoDB table `pisot-pieces`: one lease per piece, a few minutes long.
A node that finishes early splits its long pieces so that idle cores, here or on another node, get work.

When every piece of a cell is finished, one node checks that the pieces cover the cell exactly once.
It then adds up the pieces' Q lines and survivors, writes the cell's result row, and marks the cell done.
Only that last step makes the cell final.

## Turning it on

It needs a shared test run and a job that carries the setting:

```
cluster/ops/job.py start <id> --t 12 --set PISOT_TEST_PIECE_QUEUE=dynamo ...
```

Every node of the run must use the same setting.
The worker refuses a node that differs from the run (the first node writes the setting into `run_settings.json`).
A run cannot also use `PISOT_TEST_PIECE_MIRROR`, which writes the same records.

Any test run needs a proposal first (`docs/TEST_RUNS.md`).
Real runs have been done: the queue alone gave no useful wall-time gain, but with fan-out on one cell finished 1.6 times sooner (see [SHARING_DEAD_END.md](SHARING_DEAD_END.md)).

A piece that stops early commits the rest of its range as children.
The last child, the rest of the outermost level, is one piece that carries most of the work, so it can run alone for a long time (in the one-node run `pq-count-1` the longest chain of such pieces took 810 s of an 834 s run).
With `PISOT_TEST_PIECE_QUEUE_FANOUT=n` (off by default) the node halves that child at once, then its halves, at most `n` times in all, so other cores can start on them.
The halvings are ordinary `split` records, the same kind a timed-out piece commits.

## What keeps it safe

- **Write once.** A piece's result and a cell's summary are written once and never replaced.
- **Counts are checked twice.** A piece is refused at commit if its Q or survivor lines do not number what it reported; the cell is refused at assembly if the pieces' files do not add up.
- **Coverage is proved.** `piece_store.walk()` must find every piece reached exactly once, with no orphans, before a cell is assembled.
- **Finish is repeatable.** The results row is written once per file, then the S3 marker, then `done/cell.json`; a crash between steps repeats the step, and a restarted node finishes any cell its results file calls done but the table still shows open.
- **A cell's B0 qcache is tied to A1.** B0 is filtered from A1's saved Q lines only if the blob's hash and line count are the ones A1's summary recorded.

## The table budget

The table is free only up to 25 read and 25 write units per second for the whole fleet.
Every call a node makes is paced to its share of 80% of that, divided by the live nodes (`BudgetedClient`).
A pacing wait shows as `paced_sec` in the summary line.

- **Pieces are cheap.** A piece whose packed data is up to `PISOT_TEST_PIECE_QUEUE_SPILL_BYTES` (3,000) stays in its record; bigger files go to S3 behind a pointer.
- **Scans are cached.** A node reads a cell's pieces and leases about every 8 seconds, using the cheaper eventually consistent read, and learns its own changes at once.
- **Idle demand is shared.** Each busy node answers its share of the idle cores, at most 8 splits at a time.
- **Renewals and heartbeats never wait.** A second thread renews leases and sends the heartbeat, and its calls skip the pacing wait, so a long assembly cannot make a node look dead.

## What it needs

An S3 location for big pieces (the run's shared S3 queue) and the in-process AWS library.
Without them the worker refuses to start, because pieces written whole into the table would not fit the free table.

## What to look at in a run

The worker prints `piece queue summary: {...}` at the end, and the shadow ledger carries the same counters in `run_end`.

- `pieces_claimed`, `pieces_stolen`, `pieces_healed`: work taken, taken over from a dead owner, finished for a dead owner.
- `pieces_refused`: pieces that failed a count or size check (should be 0).
- `throttled`, `paced_sec`, `units_read`, `units_written`: how close the run came to the table's limit.
- `quarantined`, `blocked_cells`: pieces given up after 3 errors, cells that could not be assembled (both end the run with exit code 1).
- `claims_cut_short`, `seals_failed`: bad moments the node rode out; a table or S3 outage of 15 minutes ends the run with exit code 1.
- `dispatch_<name>_sec` and `dispatch_<name>_n`: seconds and calls of the single dispatch thread, for `claim`, `commit`, `assemble`, `refresh`, `seed`, `nap` and `wait`.
  The names do not overlap, except that `assembly_try`, `assembly_data` and `assembly_finish` are parts of `assemble`.
  `wait` is the thread idle while every core is busy, so a large `wait` is healthy; `claim` includes any pacing wait.
- `fanout_splits`, `fanout_partials`: halvings made and partial pieces that got them; present only with `PISOT_TEST_PIECE_QUEUE_FANOUT` on.

The shadow ledger also carries notes with the same detail per piece and cell:

- `subtask_attempt`, one per finished piece: `attempt_wall_sec`, `phases` (`enum_sec`, `qparts_sec`, `filter_sec`, with `lll_sec` and `amgm_sec` inside the filter), `collect_wait_sec` (the result waiting for the dispatch thread), `commit_sec`, and `children` (up to 12 piece ids; the first is the resume child, the last is the rest of the outermost level).
- `cell_assembled`, one per cell: `try_sec`, `data_sec`, `finish_sec`, `leaves`, `splits`.
- `pieces_fanned`, one per partial piece that was fanned out: `splits` made and the running `total`.

To find what bounds a run:

- **Follow the chain.** Follow `children` from each piece to the next and add `attempt_wall_sec` along the longest path.
- **Compare with wall time.** A chain close to the run's wall time means the run is chain-bound, as `pq-count-1` was (810 s of 834 s).
- **Mind the gaps.** A split piece writes no `subtask_attempt`, so a fanned-out chain has gaps; measure it per node, as `pq-fan-4` was.

Exit codes: `0` done, `75` drained, `1` the run cannot finish by itself (see the `ERROR:` line).

## Not done yet

- **Speed-up only with fan-out, on one cell.** `B12.1.4` went from 701 s to 428 s; other cells are untested. Results and limits are in [SHARING_DEAD_END.md](SHARING_DEAD_END.md).
- **Result rows do not record `elapsed` or `stats`.** They are zero for cells finished by pieces, so these rows cannot be used for timing.
- **No whole-cell comparison.** That a cell finished by pieces equals the same cell searched whole is checked by `cluster/audit_cell.py` on the piece records, not yet by a side-by-side run.
- **`math-fable` has not reviewed** the B0 cache rule or the assembly checks.
