# Evaluating a cut

A candidate cut is tried on a fixed set of cells whose answers are already in the ledger.\
Only
the candidate runs.\
The ledger is the baseline.

## Use it

These commands run a trial of a new idea for skipping work.

```
python3 cluster/ops/evaluate.py run cut-7 --searcher <commit> [--profile default|b1|b1-heavy] \
    [--cells B11.1.5,B12.1.4] [--budget 2] [--enum-q ENUM_Q_NAME=value] \
    --what "..." --learn "..." --series "..."
# start nodes with cluster/ops/start.sh, or let the job wait for them
python3 cluster/ops/evaluate.py wait cut-7 --ledger s3://<bucket>/cost
python3 cluster/ops/evaluate.py report cut-7 --ledger s3://<bucket>/cost
```

* **`run`** adds a test job (`docs/JOBS.md`) for the reference cells (or `--profile b1`, `--profile b1-heavy`, or explicit `--cells`).\
  It starts no machine.\
  Use `--budget` to cap per-node spend, `--alone` for same-machine timing, or `--verifier` to swap `pisot_solver.py` too.
* **`wait`** waits for the job (`job.py wait`) and then prints `report`.
* **`report`** reads the finished cells from the job's queue in S3 (using the job's own `cells` list when set).\
  It does not copy anything from a node.
* **`--searcher`** is required, so every node runs the same code.\
  **`--what`, `--learn`, `--series`** are required, as for any test job (`docs/TEST_RUNS.md`).

## What the report says

The report answers whether the idea kept the same results and saved time.

1. **Cells finished:** of the reference set.\
   Unfinished cells are named.\
   A cell the search skips on
   purpose (past a cap) stays unfinished.
2. **Answers:** compared with the ledger by the rules of `analysis/check_test_run.py`.\
   A survivor that
   is EMPTY in one and FOUND in the other, or live in one and missing from the other, is a difference.\
   The command then exits with 1.\
   It exits with 3 when a result has a cube-pair cut fault (not a clean run, whatever its answers),
   with 2 when answers match but cells are unfinished, and with 4 when every cell finished but
   some had no ledger row, so their answers were not compared.\
   It exits with 0 only when every cell finished, matched a ledger row and had no fault.
3. **Search size:** the candidate's nodes searched against the ledger's, summed over the cells where
   neither side took its result from a cache.\
   The report says how many cells that is and names the rest.\
   Smaller is better.
4. **Cost:** modelled dollars the cost ledger holds for this job (`docs/COST_LEDGER.md`), by activity.\
   Only time labelled with this job counts: draining, the grace period and building a swapped searcher
   are not in it.\
   Without `--ledger` it says so.

## The reference set

`analysis/reference_cells.json` holds six cells of t=11, L=5 to 8, about 17,000 ledger seconds in all.\
`evaluate.py pick` rebuilds it from the ledger, and a test checks the committed file is what `pick` gives.

* **Why so few:** a case-B cell with δ=0 takes its search from the cache of the case-A cell with δ=1
  of the same t and L. Alone, it would search everything itself.\
  So such a cell is in the set only
  together with its twin, and only when the twin is short enough.\
  That leaves one pair, A11.1.5 with
  B11.0.5, the one cell with survivors to compare.\
  The other four are case-A cells with δ=0.
* **Fixed range:** t=11 to 13 and L=5 to 8, whatever the ledger grows to hold, so evaluations from
  different dates compare.
* **Time not measured:** "ledger seconds" are the `elapsed` of the ledger rows.\
  How long the set takes
  on a node has not been measured.\
  Measure it with one run before relying on it.

## Limits

A good trial result has limits on what it shows.

* **Not a proof.**\
  Matching answers show a cut lost nothing known on these cells.\
  They do not show the
  cut is sound.\
  That stays with a mathematical review.
* **Small cells only.**\
  The big δ=1 cells that took most of t=13's time are not in the set, so the search
  size says little about how the cut behaves there.\
  Use `job.py --cells` for those.
* **Search size is not time.**\
  Wall time needs the baseline on the same machine; run the baseline as its
  own job when that matters.
* **A read failure looks like an unfinished cell,** and a cell done twice shows its last answer only.
* **Needs the ledger on.**\
  Cost is only there if the nodes ran with `PISOT_COST_LEDGER` set.
