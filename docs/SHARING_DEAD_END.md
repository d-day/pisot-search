# Sharing work across nodes: mostly a dead end for wall time

We built several ways for more machines to share one search row, and measured them.
They work, and their answers match the committed ledger.

Most of them do not make a row finish meaningfully sooner on cells whose tail is the survivor check.
Two exceptions so far:
- **Fan-out of the piece queue,** which cut one cell from 701 s to 428 s (see "Fan-out").
- **Splitting a running piece** (`PISOT_TEST_SHARE_LONG_SEC`) on a cell with no survivors, which took 348 s to 193 s (see "Search-bound cell").

The code stays in the repository, off by default, in test runs only.
Nothing here counts toward the proof.

## Why it did not help

A row ends when its slowest cell ends.\
For the check-bound cells measured first, the slow part is not the part sharing can split.

The search itself (`enum_q`) is cheap to split.
The tail is the Python survivor check that runs after it, and that check is mostly the short Astra walk (`analysis/astra/verify.py`), which no piece split reaches.

- **Tail is the walk, not the search.** In the three pieces that ended the `sharelong-*` runs (526, 256 and 209 s), only 61 to 77 s was `enum_q`.
- **`lll_sec` is mislabelled.** It times the whole `certify_Q_simplex` call, which runs the walk first, so "442 s of LLL" was mostly the walk.
- **One chain per cell.** At one node, 810 s of an 834 s run was a chain of dependent leftover pieces through the last child of a partial piece.
- **More nodes sit idle.** Busy time fell from 69% to 20% of the cores as the run went from 1 to 4 nodes (busy time includes waiting for child pieces, so it overstates real use).
- **Fan-out breaks the chain.** With it on, the longest chain fell from 810 s to 106 to 160 s per node (`pq-fan-4`).

## What was tried

This lists the sharing features we built, so nobody rebuilds them.
Each item below except fan-out was built, run on real nodes, and found not to shorten wall time.

- **Cell sharing between nodes** (claim windows, work taking). `share-t12-1` was the baseline.
- **Splitting a running piece** (`PISOT_TEST_SHARE_LONG_SEC`, PR #466).
- **The shared piece queue** (`PISOT_TEST_PIECE_QUEUE=dynamo`, [PIECE_QUEUE.md](PIECE_QUEUE.md)), with counters (PR #497).
- **Fan-out of the last child** (`PISOT_TEST_PIECE_QUEUE_FANOUT`, PR #499). This one helped on `B12.1.4`; see "Fan-out" below.
- **Splitting a piece sooner** (`PISOT_TEST_PIECE_QUEUE_SHARE_SEC=2`).
- **Work lists for survivor checks** (`--survivors`, `--recheck`, `--certs`; PRs #479, #485, #496, draft #506).

## What was measured

This section gives the wall times of the real runs, so the claim above can be checked.
All runs below got answers matching the committed ledger, and each cost cents.
Raw results are in WSL under `~/pisot-test-runs/<job>/<node>`.

### Piece queue on `B12.1.4`, 1 to 4 nodes

This is the clean scaling series: same cell, same setting, more nodes.

| Job | Nodes | Wall |
|---|---|---|
| `pq-scale-1` | 1 (10 cores) | 14m21s |
| `pq-scale-2` | 2 (16 cores) | 12m26s |
| `pq-scale-3b` | 3 (24 cores) | 12m43s |
| `pq-scale-4` | 4 (56 cores) | 11m40s |

- **Result.** Wall fell 1.23x with 5.6 times the cores.
- **Cores.** Busy cores stayed near 9 to 13 from minute 3, whatever the node count.
- **Tail.** Each run ended 17 to 106 s after its last piece attempt, which looks like serial assembly (inferred).

### Fan-out

Fan-out halves the last child of a stopped piece at once, so other cores can start on the halves.
It is the one sharing change that shortened a run, on the one cell tried, `B12.1.4`.

| Job | Setup | Wall |
|---|---|---|
| `pq-count-1` | 1 node (10 cores), fan-out off | 834 s |
| `pq-fan-1` | the same node, fan-out 4 | 731 s |
| `pq-scale-4` | 4 nodes (56 cores), fan-out off | 701 s |
| `pq-fan-4` | 3 nodes (50 cores), fan-out 4 | 428 s |

- **Result.** With fan-out the 3 nodes finished 1.6 times sooner than the 4 nodes without it, on fewer cores.
- **Chain.** The longest chain of dependent pieces fell from 810 s (`pq-count-1`) to 416 s (`pq-fan-1`) and to 106 to 160 s per node (`pq-fan-4`).
- **One node.** `pq-fan-1` gained only 12%, because that 10-core node was already about 87% busy and so bound by its cores.
- **Answers.** All three runs matched the committed ledger, and `pq-fan-4` added up to 455,449,040 search nodes.
- **Nodes.** The `pq-fan-4` job text says four machines, but only three run folders exist, and the reason is not recorded.

### Search-bound cell

`A12.0.5` has no survivors, so its whole tail is `enum_q`.
These are the `qs-*` profile runs on two 32-core nodes, one run each ([QUEUE_REVIEW_FABLE.md](QUEUE_REVIEW_FABLE.md)).

| Job | Setting | Wall |
|---|---|---|
| `qs-1-*` | today | 348 s, 308 s |
| `qs-2-*` | `SHARE_LONG_SEC=10` | 193 s, 195 s |
| `qs-3-*` | `--sub-timeout 30` | 276 s, 256 s |
| `qs-6-w` | piece queue, fan-out 4 | 210 s |

- **Result.** Splitting a running piece gave about 1.6 to 1.8 times here, against no gain on `B12.1.3` and `A12.1.3`.
- **Second node.** `qs-7-wg` used two nodes, with the second joining 2 minutes late, and still took 210 s.
- **Check-bound cell.** On `B12.1.4`, share-long plus a 30 s timer gave about 1.2 times (560 s to 463 s), because the checks hide the gain.
- **Limits.** One value per setting, once per node, and runs 1 to 3, 4 and 5, and 6 and 7 used different code.

### Other runs

These runs vary one thing at a time: late join, counters, earlier splitting, claim window.

| Job | Setup | Wall |
|---|---|---|
| `pq-steal-1` | 2 nodes, late join | 11m39s |
| `pq-count-1` | 1 node, with counters | 13m54s |
| `pq-share-1` | 4 nodes, split after 2 s | 776 s |
| `sharelong-*` | 4 runs, on or off | 8:42 to 8:49 |
| `win-5` | claim window 5, 2 nodes | 9:59 |
| `win-1b` | claim window 1, 2 nodes | 9:52 |
| `win-5-pq` | window 5, queue, 1 node | 10:34 |

- **`pq-share-1`.** Busy core-seconds rose 49% (11,652 against 7,816) for the same search nodes, and one 244 s piece still ended the run.
  Busy time includes waiting for child pieces, so this overstates the extra work (checked for `win-5-pq`, not for this run).
- **`sharelong-*`.** Sharing fired but never touched the three pieces that end the run, which were check-bound.
  This says nothing about cells whose tail is search; see "Search-bound cell".
- **`win-*`.** `B12.1.4` alone takes about 9.3 to 10 min on one 32-core node, which is the floor for that slice.
- **`win-5-pq`.** Wall rose from 9:59 to 10:34, and busy core-seconds rose 57% (10,823 against 6,904).
  Of those, 2,539 s were `collect_wait_sec` and `commit_sec`; real compute rose about 3%.
  The code did not have fan-out, and its longest chain was 549 s of a 575 s cell.
- **`pq-steal-1`.** Both nodes claimed pieces, and search nodes added up to 455,450,356 against 455,446,357 in the Dec 22 whole-cell run.

### Where the time is

These measurements say where the survivor-check time goes.

- **Easy survivors.** The walk is 99.3% of checker time: 280 core-s of walk against 6 of LLL on 2,472 survivors, about 50,000 core-s for all 504,607 (scaled, so rough).
- **Inside the walk.** `det` is 34% and `Fraction` arithmetic called from `check` is 45% (`profile-walk-2`, PR #488, profiler inflates times about 1.4x).
- **Hard survivors.** The C loop (`PISOT_TEST_BB=c`) used 5.4x less core time on the 1,167 hard survivors, with identical answers, but it does nothing for easy ones.
- **Biggest cell.** `A12.1.6` is about 45% of the `t=12` row, so a row ends when one node finishes it.

## What this does not show

This lists the gaps in the evidence, so the dead end is not stated more strongly than the runs support.

- **Single runs.** Every row above is one run, with no repeats.
- **Mixed code.** `win-5-pq` ran newer code than `win-5`, and it predates fan-out (PR #499).
- **Fan-out is two runs on one cell.** `pq-fan-1` and `pq-fan-4` used `B12.1.4` only.
  It is not measured on the biggest cells, such as `A12.1.6` (about 45% of the `t=12` row), whose tail is the survivor check, and fan-out does not reach that.
- **No whole-cell baseline.** `B12.1.4` was never run whole on the same code as the piece-queue runs, so "no speed-up" compares against the 9.3 to 10 min single-node figure and the Dec 22 run.
- **Work lists never ran.** The survivors, recheck and certs work lists were tested only in unit tests, so there is no measured gain or loss.
- **Stealing is inferred.** The ledger has no piece ids, so "node B ran children of node A" is inferred from idle-core counts and seeding.

## What is still unreviewed

No independent mathematician has cleared the piece queue for the proof.
A `math-fable` review of the piece queue found two conditions that are not closed, so no piece-queue row may count toward the proof.

- **B0 from A1's Q lines.** It cannot lose a candidate if A1 ran in mode `A1B0` and was assembled completely.
  The code checks only the blob's hash, line count and `Q_count`, not A1's mode, research switches or commit.
- **Assembly coverage.** `piece_store.walk()` proves only that the recorded tree is closed.
  Assembly never recomputes roots or children, `cluster/audit_cell.py` is circular in queue mode, and a piece row has `elapsed` 0 and no marker.
- **Proposed fixes.** Recompute children at assembly, make B0 read A1's mode, version and research list, and mark piece rows in the ledger.
- **Edge case.** One at `t=2` was read, not run.

## What to do instead

This points at the levers the measurements leave.
- **Speed up the Astra walk.** It is the largest measured cost and the tail of every `t=12` B cell.
  Any change there is on the `VERIFIERS` list, so it needs `math-fable` or ASTRA review.
- **Start with a profile.** Per-function walk time on a fixed sample, then output identical on every row.
- **Split the biggest cell, not the claims.** Claim windows and node count do not move a row bound by one cell.
- **Try fan-out on a bigger cell.** It is the one sharing change that worked, and it needs a proposal like any other run.

## Rule for agents

This stops the same proposal being made again.

Do not propose more nodes, a smaller claim window, an earlier split or a new sharing layer to shorten a row.
Propose one only if a profile shows a cell tail that is `enum_q`, not the survivor check.
`A12.0.5` is such a cell: splitting a running piece helped there, and more nodes did not.

This rule does not cover fan-out (`PISOT_TEST_PIECE_QUEUE_FANOUT`) or share-long on search-bound cells, which helped; testing them on other cells is an ordinary proposal.

Any run of this code still needs a proposal first ([TEST_RUNS.md](TEST_RUNS.md)).

## Reproduce

This is how to repeat the measurements.
- **Piece queue.** `cluster/ops/job.py start <id> --t 12 --cells B12.1.4 --set PISOT_TEST_PIECE_QUEUE=dynamo`, one node at a time.
- **Compare.** Wall is the first `run_start` to the last `run_end` in each node's `shadow_ledger.jsonl`.
- **Fan-out.** Add `--set PISOT_TEST_PIECE_QUEUE_FANOUT=4` to the piece-queue command; the `pq-fan-4` job used three nodes.
- **Walk profile.** `PISOT_TEST_PROFILE=1` on the easy sample `analysis/survivor_budgets/easy_sample_2026-12-26.jsonl`.
