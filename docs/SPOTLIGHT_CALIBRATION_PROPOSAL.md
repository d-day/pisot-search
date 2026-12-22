# SPOTLIGHT calibration: test-run proposal

**Status: proposal, waiting for Drew's choice. Nothing has been run.** Drew picks one option. That choice approves that option's whole series of runs and nothing else (`AGENTS.md`):

- Option 1: three runs on the PC.
- Option 2: seven runs on the Google node, within $1.50.
- Other cells, margins, node limits or a higher cost need a new proposal.
- After any stop condition below, the next run starts only on Drew's word.

## Summary

SPOTLIGHT keeps only candidates with a large margin. Nobody has measured how many search steps (nodes) that saves on real cells.

The plan gives all rungs together 3.15 × 10⁹ nodes at t=17. This test measures the saving on cells that the saved results already cover. It also runs the worker's node-limit stop on a real machine for the first time.

The first finding changes the earlier sketch. The saved results cannot be the baseline, so every option starts with one normal, unnarrowed run of the same cells. The narrowed runs are then compared with that run.

- **Option 1, the PC.** Eight cells of t=12 and t=13, one margin (0.34), and the stop test. About 1 to 2 hours (a guess). Cost $0.
- **Option 2, the Google node.** Twelve cells, all five rung margins, and the stop test. About 1 to 2 hours (a guess). Cost about $0.5 to $1, capped at $1.50.
- **Recommendation: Option 2.** It measures every rung margin, two cells with L=4, and two values of t, for under $1 (a guess). Option 1 answers only the question of rung r2.

What the test can show:

- how the node saving depends on the margin, on L (2, 3, 4) and on t (12 against 13);
- whether the narrowed run keeps exactly the candidates that have that much room;
- whether the node limit really stops a run, and how far past the limit it goes.

What it cannot show:

- the saving at t=17, which stays a projection from t=12 and t=13;
- anything about cells with L of 5 or more;
- whether the margin loses a Pisot polynomial, because none is known in these cells.

The pass and fail numbers are fixed below, before any run. The node states must be read again when this proposal is sent to Drew.

## The test

### The cells

Cells are named case, t, δ, L (`B13.1.3` is case B, t=13, δ=1, L=3). The numbers are from the saved results (`muse-resume/pipeline/q_search_results.jsonl`).

- **Seconds** are summed over all pieces of work, on the cloud nodes that produced the rows.
- **With room** counts the saved candidates (after all filters) whose margin F0 − LB is at least 0.34.

| Cell | Option | Nodes | Seconds | Search output | After filters | With room |
|---|---|---:|---:|---:|---:|---:|
| A12.0.3 | 1, 2 | 33,325,500 | 155 | 0 | 0 | 0 |
| A12.1.2 | 1, 2 | 4,303,967 | 38 | 15 | 4 | 0 |
| A12.1.3 | 1, 2 | 160,797,977 | 1,954 | 1,986 | 45 | 0 |
| A13.0.3 | 1, 2 | 214,759,295 | 1,153 | 1 | 1 | 0 |
| A13.1.2 | 1, 2 | 18,141,903 | 163 | 119 | 21 | 0 |
| A13.1.3 | 1, 2 | 957,957,175 | 6,301 | 9,852 | 425 | 0 |
| B12.1.2 | 1, 2 | 2,080,491 | 37 | 58 | 16 | 1 |
| B13.1.2 | 1, 2 | 8,713,467 | 173 | 295 | 76 | 2 |
| B12.1.3 | 2 | 71,013,089 | 1,220 | 3,075 | 2,342 | 9 |
| B13.1.3 | 2 | 418,250,165 | 17,739 | 18,280 | 12,101 | 98 |
| A12.0.4 | 2 | 280,494,263 | 2,690 | 1 | 1 | 0 |
| B12.1.4 | 2 | 555,605,444 | 10,237 | 19,588 | 18,455 | 0 |
| **Option 1 (8 cells)** | | **1,400,079,775** | **9,974** | 12,326 | 588 | 3 |
| **Option 2 (12 cells)** | | **2,725,442,736** | **41,860** | 53,270 | 33,487 | 110 |

Why these cells:

- **Finished.** Each has a row in the saved results, so it is known to be small enough to finish.
- **Big enough.** A13.1.3, B13.1.3, B12.1.4 and A12.0.4 each have at least 2.8 × 10⁸ nodes. The small cells add other search modes (A0, A1, B1) and the L=2 cells that rung r1 uses.
- **Small enough.** The largest is A13.1.3 with about 10⁹ nodes. The cells with L of 5 or more are left out because every rung leaves them dark (L up to 4 at most), so a run of them would measure nothing about the rungs.
- **Left out.** The B0 cells are not used. At t=12 they add no nodes of their own, but at t=13 they do (B13.0.3 has 3.3 × 10⁸ nodes and B13.0.4 has 3.95 × 10⁹), so the band totals in the criteria below are about 20% too high. A12.0.2 shows 2.9 × 10⁸ nodes against 4.5 × 10⁶ for A13.0.2, which looks like the older code, so neither is used.

Known Pisot polynomials:

- **None lies in these cells.** The three known ones are at t=6 (P_1), t=7 (the degree-17 unit, trace −1) and t=17 (P_2). Of the 33,487 saved candidates in Option 2's cells, 33,000 were ruled out and 487 are undecided. None was found to be Pisot.
- **So the run cannot show whether the margin loses a Pisot polynomial.** It can only show that the narrowed run keeps every candidate that has the room, as the unit tests in `analysis/test_spotlight.py` already show for t=8 and t=9 cells and for the three known polynomials. I did not run those tests.
- **Few candidates have the room.** At margin 0.34 the saved results hold 3 such candidates in Option 1's cells and 110 in Option 2's. At margin 0.17 they hold 25 and 2,611.

### The baseline

The saved results are not a valid baseline. The reasons:

- **The searcher changed under a constant version.** `ENUM_Q_VERSION` has been 1 since it was introduced on 2026-12-20, but `enum_q.c` changed at least eight more times after that morning. The commit messages report −15% and −39% nodes for some of those changes.
- **The rows carry no searcher id.** The t=12 and t=13 rows were merged on 2026-12-20 (commits `89cf683` and `a37c3b9`), before several of those changes.
- **A later change moves the B cells.** The Φ₃ fix of 2026-12-22 makes the search exclude less in case B, δ=1, so the B13.1.x counts are expected to rise (`docs/reviews/A7_rerun_cells.md`).
- **The docs say so.** `docs/SMOKE_TESTS.md` calls the saved node counts obsolete for sizing tests (current code: about 30 to 50 times fewer nodes at t=11). The saved rows also disagree with each other: A0 L2 shows 2.7 × 10⁸ nodes at t=11 and 4.5 × 10⁶ at t=13.
- **The benchmark history on `main` has one current-code match.** It is `resume-stop-1` (2026-12-22, the Google node's machine type, 32 workers, piece timer 120 s, t=12). It covers 5 of Option 2's 12 cells, with 0.62 to 0.82 times the saved nodes: A12.0.3, A12.0.4, A12.1.3, B12.1.3 and B12.1.4. The B cells' search output was already larger than saved (B12.1.4: 19,588 saved, 42,693 then). The branch this proposal sits on does not hold that file yet.

So each option has Run 1: the same cells, unnarrowed, with the code and settings of the narrowed runs.

- It also checks the cells against the saved results: for the A cells the search output should equal the saved one.
- In Option 2, five cells can be checked against `resume-stop-1` as well (correctness check 5).

### Margins, limit and settings

Margins come from `analysis/spotlight.py`. The rungs sit just under the three known margins: 0.171 (P_1), 0.344 (P_2) and 0.409 (the degree-17 unit).

| Run | Margin | L up to | What it checks |
|---|---|---|---|
| m40 | 0.40 | 2 | rung r1; cells with L of 3 or 4 are dark |
| m34 | 0.34 | 3 | rung r2, the earlier sketch |
| m25 | 0.25 | 3 | rung r3 |
| m17 | 0.17 | 4 | rung r4 |
| m10 | 0.10 | 4 | rung r5, the widest and the most expensive |

- **Option 1** runs m34 only. Option 2 runs all five.
- **All runs use `--sub-timeout 20`,** the setting of the real rungs, and no `--shared`. The baseline uses it too, so only the narrowing differs.
- **Node limit for the measuring runs:** `ENUM_Q_SPOT_NODES=4000000000` in Option 1 and `8000000000` in Option 2. That is 2.9 times the saved node total of each option. A narrowed run uses no more nodes than the baseline, so the limit should not bind; it also makes the worker count nodes, which gives a second figure to compare.
- **If the baseline itself uses more than half of that limit,** stop and report. The limit would bind and spoil the comparison.
- **Pinned code.** SPOTLIGHT was on the branch `feat/spotlight-mode` and not on `main` when this was written (the local copy of origin), so every run uses `--set PISOT_REF=feat/spotlight-mode` (commit `2235c40` when this was written). Without it a node on `main` would ignore the switches and run unnarrowed, with no error.

### The stop test

The last run uses one cell, A13.1.3, margin 0.34, L up to 3. Its limit, `STOP_LIMIT`, is worked out like this:

- **Normal case.** 0.4 × the nodes that cell used in m34, rounded down to a whole number. The worker refuses anything else, for example `3.8e8`. Use `STOP_LIMIT=$(python3 -c "print(int(0.4*N))")`, with N the cell's `split.nodes_total` from m34's `results.jsonl`.
- **If that is below 50 million.** The stop run drops the margin and L settings, sets only `ENUM_Q_SPOT_NODES`, and uses 0.4 × the cell's baseline nodes.
- **Why the second case exists.** With the margin left on, such a run would use only about the m34 nodes, never reach the limit and end normally, which would measure nothing. A13.1.3 has no saved candidate with room 0.34, so this case is likely.
- **The `--what` for the second case:** "One cell is searched again with the normal search program and a deliberately low limit on search steps. The run should stop by itself soon after the limit is used up, and start no new pieces of work."

What to look for, because only stand-ins have tested this path. On the PC the run folder holds `ckpt/` and the worker log. On the Google node `wait` copies the run folder without `ckpt/`, and `worker.log` is not in it, so the sources differ:

- **On the PC.** `worker.log` shows `SPOTLIGHT node budget reached: X of Y nodes; taking no new work`. `ckpt/spot_nodes.json` shows `"stopped": true` and nodes at or above the limit. `python3 analysis/spotlight.py report <run folder>` says the run stopped at its node budget.
- **On the Google node.** Read `shadow_ledger.jsonl` in the copied folder: its `run_end` record should say `reason: node_budget` and give `nodes_used` and `node_budget`, and the per-piece nodes add up to the cells' `nodes_total`. `report.md` should show the run as ended before it was complete. Do not use `spotlight.py report` on the copy: it needs `results.jsonl` and may fail or report no stop.
- **The overshoot.** The final count minus the limit should not exceed workers × the largest piece in the run (4 workers on the PC, 32 on the Google node; the docs expect under 10⁸ in all).
- **No new work.** No piece starts after the stop. The run ends as "node budget" on the dashboard, not as finished.
- **The expected error.** `test.sh wait` ends with "stopped before the run was complete" or the cloud wording "the run ended before it was complete". That is correct here.
- **Bad signs.** The run hangs after the stop, the node does not power off, the counted nodes are below the sum of the cells' own nodes, or the run is marked finished.

### Can the tooling pick the cells?

Yes. `test.sh` takes `--cells` (`PISOT_TEST_CELLS`), and the dashboard then shows only those cells. Nothing is missing for this test.

Not available: a trace −1 run, which would put the degree-17 unit in a real test run. Neither `test.sh` nor `run.sh` passes the trace. The unit tests cover that unit at the searcher level.

## Commands

All commands run in WSL from `cluster/ops/` of a checkout of `feat/spotlight-mode` at `2235c40`. Only that branch's `test.sh` accepts `--set ENUM_Q_*`. The `test.sh` on `main` refuses it before anything starts, and no existing WSL checkout is on the branch. So the orchestrator first:

- makes a fresh checkout of the branch and leaves the other checkouts alone;
- copies the cluster file of the chosen node into its `cluster/ops/clusters/` (mode 600, never committed or printed);
- checks that `grep -c ENUM_Q_ cluster/ops/test.sh` is not 0.

The `--what`, `--learn` and `--series` texts below were checked with `cluster/run_about.py`. They pass for the ids shown.

### Option 1: the PC

The node must be stopped before each `start`, so each run ends with `end`. Keep `wait` open: WSL stops the node when nothing in it is open.

```bash
CELLS=A12.0.3,A12.1.2,A12.1.3,A13.0.3,A13.1.2,A13.1.3,B12.1.2,B13.1.2
COMMON="--kind benchmark --by Drew --workers 4 --sub-timeout 20 --set PISOT_REF=feat/spotlight-mode"
SERIES1="Run 1 of 3 in a calibration of the narrowed search that will later look only at the most promising part of t=17."

# Run 1: normal search, nothing narrowed
./test.sh local-pc start --cells $CELLS $COMMON --run-id spot-cal-base \
  --what "Eight cells of the t=12 and t=13 rows are searched again on this PC with the normal search program and nothing narrowed. They were done before with older code, so their old step counts cannot be trusted as a baseline." \
  --learn "How many search steps the normal search needs on these cells with today's code. The narrowed runs that follow are compared with this number, so it shows what narrowing saves." \
  --series "$SERIES1"
./test.sh local-pc wait && ./test.sh local-pc end

# Run 2: margin 0.34
./test.sh local-pc start --cells $CELLS $COMMON --run-id spot-cal-m34 \
  --set ENUM_Q_SPOT_MARGIN=0.34 --set ENUM_Q_SPOT_LMAX=3 --set ENUM_Q_SPOT_NODES=4000000000 \
  --what "The same eight cells are searched again, keeping only polynomials that leave at least 0.34 of room under the mass limit. That is just under the room the known degree-38 polynomial has. Nothing else differs from run 1." \
  --learn "How many search steps the narrowing saves compared with run 1, and whether it keeps exactly the polynomials that have that much room. This decides if the planned t=17 runs are realistic in size." \
  --series "Run 2 of 3 in a calibration of the narrowed search."
./test.sh local-pc wait && ./test.sh local-pc end

# Run 3: the stop test (STOP_LIMIT as described above)
./test.sh local-pc start --cells A13.1.3 $COMMON --run-id spot-cal-stop \
  --set ENUM_Q_SPOT_MARGIN=0.34 --set ENUM_Q_SPOT_LMAX=3 --set ENUM_Q_SPOT_NODES=$STOP_LIMIT \
  --what "One cell is searched again with the same narrowing and a deliberately low limit on search steps. The run should stop by itself soon after the limit is used up, and start no new pieces of work." \
  --learn "Whether the step limit really stops a run on a real machine, and how far past the limit it goes. Also whether the dashboard says the run ended because of the limit. So far only stand-ins have tested this." \
  --series "Run 3 of 3 in a calibration of the narrowed search."
./test.sh local-pc wait ; ./test.sh local-pc end
```

The results stay in `~/.pisot/data/speculative/<run id>/`.

### Option 2: the Google node

The node is held, so it powers on for Run 1 and stays on `--keep 10` minutes between runs. The last command powers it off. `wait` copies each run to `~/pisot-test-runs/<run id>/`.

```bash
CELLS=A12.0.3,A12.0.4,A12.1.2,A12.1.3,A13.0.3,A13.1.2,A13.1.3,B12.1.2,B12.1.3,B12.1.4,B13.1.2,B13.1.3
COMMON="--kind benchmark --by Drew --sub-timeout 20 --keep 10 --budget 1 --set PISOT_REF=feat/spotlight-mode"
LEARN="How many search steps the narrowing saves at this margin compared with run 1. Together with the other margins this shows how the saving changes as the margin falls."

# Run 1: normal search, nothing narrowed
./test.sh gcs-cent1 start --cells $CELLS $COMMON --run-id spot-cal-base \
  --what "Twelve cells of the t=12 and t=13 rows are searched again on a rented cloud machine with the normal search program and nothing narrowed. They were done before with older code, so their old step counts cannot be trusted as a baseline." \
  --learn "How many search steps the normal search needs on these cells with today's code. The narrowed runs that follow are compared with this number, so it shows what narrowing saves." \
  --series "Run 1 of 7 in a calibration of the narrowed search that will later look only at the most promising part of t=17."
./test.sh gcs-cent1 wait

# Runs 2 to 6: one margin each
k=2
for spec in "m40 0.40 2" "m34 0.34 3" "m25 0.25 3" "m17 0.17 4" "m10 0.10 4"; do
  set -- $spec
  ./test.sh gcs-cent1 start --cells $CELLS $COMMON --run-id spot-cal-$1 \
    --set ENUM_Q_SPOT_MARGIN=$2 --set ENUM_Q_SPOT_LMAX=$3 --set ENUM_Q_SPOT_NODES=8000000000 \
    --what "The same twelve cells are searched again, keeping only polynomials that leave at least $2 of room under the mass limit. It leaves out cells with a leading coefficient above $3. Nothing else differs from run 1." \
    --learn "$LEARN" --series "Run $k of 7 in a calibration of the narrowed search." || break
  ./test.sh gcs-cent1 wait || break
  k=$((k + 1))
done

# Run 7: the stop test (STOP_LIMIT as described above), then power off
./test.sh gcs-cent1 start --cells A13.1.3 $COMMON --run-id spot-cal-stop \
  --set ENUM_Q_SPOT_MARGIN=0.34 --set ENUM_Q_SPOT_LMAX=3 --set ENUM_Q_SPOT_NODES=$STOP_LIMIT \
  --what "One cell is searched again with the same narrowing and a deliberately low limit on search steps. The run should stop by itself soon after the limit is used up, and start no new pieces of work." \
  --learn "Whether the step limit really stops a run on a real machine, and how far past the limit it goes. Also whether the dashboard says the run ended because of the limit. So far only stand-ins have tested this." \
  --series "Run 7 of 7 in a calibration of the narrowed search."
./test.sh gcs-cent1 wait ; ./test.sh gcs-cent1 end
```

The orchestrator runs the loop one margin at a time and checks the stop conditions below between runs. The loop is the exact list of commands, not a license to run it unattended.

## Part 1: available nodes

**Live states must be read again when this is sent.** They change, and the table shows the states read when this was written. Each read is read-only:

- **The PC:** its service state in WSL (`systemctl --user is-active pisot-node`).
- **Cloud nodes:** the provider's own instance state, the call `node_state` in `cluster/ops/lib.sh` makes.
- **What a running node does:** the dashboard feed.

| Node | Hardware | Cost per hour | State when written | Use |
|---|---|---:|---|---|
| PC (`local-pc`) | i5-1135G7, 4 cores, 8 threads | $0 | idle | Option 1 |
| Google (`gcs-cent1`) | c4-highcpu-32, 32 vCPUs, Xeon 8581C | about $0.45 | stopped, held for tests | Option 2 |
| AWS east1 | c7i.8xlarge, 32 vCPUs | about $0.65 | stopped, held for tests | not offered |
| AWS east2, west2 | c7i.8xlarge, 32 vCPUs | about $0.65 | stopped | not usable for tests without a hold change, which is Drew's call |

- **Prices.** The $0.45 matches the cluster file. The AWS $0.65 is the figure given for this proposal. The example file lists $0.40 at the Spot price, so read the live price.
- **Why not AWS east1.** Same size as the Google node and dearer ($0.65 against $0.45 by the cluster files), so it would add nothing. The repo has no like-for-like speed comparison of the two.
- **AWS west2.** Its cluster file says it is held, which the table does not. Read it again before the proposal is sent.
- **The PC** runs the node at the lowest priority, which leaves the PC usable.

## Part 2: time estimates

Basis: the saved results record 9,974 seconds for Option 1's cells and 41,860 seconds for Option 2's. These are core-seconds on the cloud nodes that produced the rows, so they estimate the work, not the wall time.

| Run | PC (Option 1) | Google node (Option 2) |
|---|---|---|
| Run 1, baseline | 9,974 s ÷ 4 workers = 42 min; guess 20 to 60 min | 41,860 s ÷ 32 workers = 22 min; guess 25 to 35 min |
| Each narrowed run | at most the baseline; guess 5 to 40 min | at most the baseline; guess 3 to 20 min |
| Stop run | guess 3 to 10 min | guess 2 to 5 min |
| Starting and ending | about 10 s a run (a guess, no recorded source) | power-on guess 1 to 3 min |
| **Total** | **guess 1 to 2 hours; about 3 hours in the bad case where narrowing saves nothing** | **guess 1 to 2 hours; about 3.5 hours in that bad case** |

What the guesses rest on:

- **Speed measured on cloud nodes:** 0.14 to 0.24 × 10⁶ nodes per second per process at t=13 on a 32-vCPU node (`docs/TIMEOUT_MEASUREMENTS.md`), and about 150,000 per second per core in `docs/SMOKE_TESTS.md`.
- **No speed has been measured on the PC.** Its 4 cores may be faster or slower than those cloud cores; the PC figures are guesses.
- **The filter work.** In the one current measurement (`resume-stop-1`) the filters and the final check took 16% of the core-seconds, and the search the rest. Cells with many candidates, such as B13.1.3 with 12,101, may spend more on filters. Those seconds shrink when the margin removes candidates.
- **A Spot machine.** The Google node can be taken back by the provider mid-run. The run then ends early and `end` still powers it off; the run would have to be resumed or repeated, within the cap.
- **The start of the Google node** has not been timed. On AWS the start to a running service took about 33 s (`docs/CONTROL_SUMMARY.md`).

If a run grows past twice its upper guess, the orchestrator reports it (see the stop conditions).

## Part 3: cost and what each option shows

| | Option 1, PC | Option 2, Google node |
|---|---|---|
| Cost | $0 and the PC busy for hours at low priority | about $0.5 to $1.0 (guess: 1 to 2 hours at $0.45, plus 10 minutes of idle) |
| Cap | none needed | $1.50 in all; each run has `--budget 1` |
| Cells | 8, t=12 and t=13, L=2 and 3 | 12, adds B-case L=3 cells and two L=4 cells |
| Margins | 0.34 | 0.40, 0.34, 0.25, 0.17, 0.10 |

Option 1 shows:

- the node saving at margin 0.34 for L up to 3, on 8 cells and two values of t;
- the stop path on a real machine;
- the PC's own speed, which no document has yet.

Option 1 cannot show:

- how the saving changes with the margin, or whether rungs r4 and r5 (L up to 4) fit, since no L=4 cell is in it;
- whether the narrowed run keeps the candidates that have the room, beyond 3 of them (at 0.34 the A cells have none).

Option 2 shows, in addition:

- the saving at each of the five rung margins, and at L=4 for two cells;
- 110 candidates with room 0.34 or more, 553 with 0.25, 2,611 with 0.17, to check that the narrowed run keeps exactly those. The B cells are expected to hold more than the saved results, because of the Φ₃ fix.
- the time saved, not only the nodes, on cells whose seconds are mostly the final check.

Neither option shows what happens at t=17, in cells with L of 5 or more, or in the rungs' real piece sizes there. Neither can find a Pisot polynomial, and a result of "none found" rules nothing out.

## Part 4: recommendation

**Option 2**, because the decision afterwards is whether the five rung sizes fit the budget. That needs the saving at each of the five margins, and rungs r4 and r5 also need an L=4 cell. Option 1 has neither.

The cost is small: the guess is under $1, and 32 cores do the larger job in about the hours that 4 cores need for the smaller one. If Drew prefers $0, there are two ways:

- Option 1 answers the narrower question of rung r2 and tests the stop path. Option 2 can follow later with a new proposal.
- Option 2's cells and runs on the PC cost nothing. A guess is 4 to 10 hours, since no PC speed is recorded.

## Pass and fail criteria (fixed before the run)

Notation: ρ is the nodes of a narrowed run divided by the nodes of the baseline, over the same cells with L up to the rung's L. Per cell and in total.

### Correctness checks (all must hold)

1. **Same code.** All runs report the same commit, and `run.json` of a narrowed run lists the ENUM_Q settings. That list shows what was set, not what acted: the proof that the switch was on is the commit plus `spot_rejected` in the narrowed cells' stats.
2. **Never more nodes.** In every cell, the narrowed run's nodes are at most the baseline's, plus 1% for piece boundaries.
3. **A subset.** Every candidate of a narrowed run is in the baseline's, and every baseline candidate with F0 − LB of at least the margin plus 10⁻⁶ is in the narrowed run.
4. **Dark cells.** In m40, the cells with L of 3 or 4 report no nodes and finish.
5. **Baseline against the saved results.** In the A cells, the search output equals the saved one. In the B cells it may be larger, not smaller. In Option 2, the nodes and search output of A12.0.3, A12.0.4, A12.1.3, B12.1.3 and B12.1.4 equal those of `resume-stop-1`. That also shows whether the piece timer (`--sub-timeout 20` here, 120 s there) changes node totals.
6. **The counter.** On the PC, the worker's node count (`ckpt/spot_nodes.json`) is within 1% of the sum of the cells' own nodes in each finished narrowed run. On the Google node, the per-piece nodes in `shadow_ledger.jsonl` add up to the cells' `nodes_total` instead.
7. **The stop test** has none of the bad signs listed above, and the overshoot is within workers × the largest piece.

A failure of 1, 2 or 3 means the narrowing is wrong or not on, and the node figures mean nothing. A failure of 4 to 7 is reported and weighed by the reader.

### Do the rung sizes fit?

The plan's budget: all of t=17 is 3.5 × 10¹⁵ nodes, one millionth is 3.5 × 10⁹, and less 10% for pieces still running is 3.15 × 10⁹ (`analysis/spotlight.py`). The five rungs share that.

The unnarrowed size of a rung's cells at t=17 is not known. The projection used here is the t=13 total of the saved results times 10⁴ (four steps of t at ten times each, the rule SPOTLIGHT already uses):

| Cells of the rung | Nodes at t=13 (saved) | Projected at t=17 | Kept share ρ needed to fit alone in 3.15 × 10⁹ |
|---|---:|---:|---|
| L up to 2 (r1) | 4.04 × 10⁷ | 4.0 × 10¹¹ | 3.15 × 10⁹ ÷ 4.04 × 10¹¹ = 7.8 × 10⁻³, one in 128 |
| L up to 3 (r2, r3) | 1.96 × 10⁹ | 2.0 × 10¹³ | 3.15 × 10⁹ ÷ 1.96 × 10¹³ = 1.6 × 10⁻⁴, one in 6,200 |
| L up to 4 (r4, r5) | 2.06 × 10¹⁰ | 2.1 × 10¹⁴ | 3.15 × 10⁹ ÷ 2.06 × 10¹⁴ = 1.5 × 10⁻⁵, one in 65,000 |

The saved t=13 row is 6.3 × 10¹¹ nodes in all. L up to 3 is 0.31% of it and L up to 4 is 3.3%.

Two replacements make it use the new measurements:

- **Scale to today's code.** Multiply the saved t=13 totals by (baseline nodes of the t=13 cells) ÷ (saved nodes of the same cells).
- **Replace the ten per step** by g, the growth from t=12 to t=13 measured in the baseline on cells of the same kind, so the factor is g⁴ instead of 10⁴.

The projected nodes of rung i is P_i = ρ_i × (its row above). Use the larger of two values of ρ_i at t=17: the t=13 value, and the t=13 value times (ρ at t=13 ÷ ρ at t=12)⁴.

For r4 and r5, ρ is taken over all twelve cells. The two L=4 cells exist at t=12 only, so their own ρ is reported separately.

The verdict uses the sum of P_1 to P_5, because the rungs run one after the other and each searches again what the narrower one covered:

| Sum of the five P_i | Verdict |
|---|---|
| at most 3.15 × 10⁸ (a tenth of the budget) | **The rung sizes stand.** |
| between 3.15 × 10⁸ and 3.15 × 10¹⁰ | **Unclear.** The projection over four steps of t is too uncertain. Ask for a calibration at t=14 or t=15. |
| over 3.15 × 10¹⁰ (ten times the budget) | **The rung sizes need changing.** List the rungs from r1 on whose running sum stays under 3.15 × 10⁹; the others need a smaller L, a higher margin, or a bigger budget, which is Drew's decision. |

The factor of ten each way is there because the projection is not a measurement. The saved rows show 4 to 6 times growth per step of t for these cells. With g⁴ the projection comes out 6 to 30 times below the 10⁴ table, about one verdict band lower.

Two special cases:

- **r1 alone over the budget.** If P_1 is over 3.15 × 10⁹ the first rung does not fit even alone, whatever the other rungs do.
- **Saving of less than 2.** If ρ at margin 0.34 is above 0.5, the narrowing barely helps and the verdict is "needs changing" without the arithmetic. The orchestrator stops after that run (see below).

## Brief for the orchestrator

**Role.** The orchestrator is Sonnet 5.5 at medium effort. It runs the approved option with the commands above, one run at a time, and reports raw numbers only.

Fable 5.2 (high) or Opus 5.5 (high) interprets the numbers, using the criteria above.

Before the first run:

1. Drew's message must name Option 1 or Option 2. Do nothing before that.
2. Read the node states again and compare them with the table in Part 1. If any differs (the PC busy, the Google node running, a held node not held), stop and report.
3. Use only the approved option's node, cells, margins, node limits and cost cap. Do not add cells or runs.

After each run, report:

- **Run facts:** the run id, commit, the ENUM_Q settings from `run.json`, wall time, workers, the cost so far.
- **Per cell:** nodes (`split.nodes_total`), seconds (`elapsed`), search output (`Q_count`), candidates after filters, the `stats` including `spot_rejected`, timeouts and pieces.
- **Per run:** the total nodes, and on the PC the counter in `ckpt/spot_nodes.json` and the output of `python3 analysis/spotlight.py report <run folder>`. On the Google node, the sum of the per-piece nodes in `shadow_ledger.jsonl`.
- **Candidates:** for each narrowed run, the list of candidates with F0 and LB, and any difference from the baseline's list. A script that only reads the two results files is allowed; it runs no searcher.
- **Stop run:** the log lines and counter file (PC) or the `run_end` record of the shadow ledger (Google node), the largest piece, and what the dashboard showed.

Stop and report (do not start the next run) when:

- **State differs.** A node is busy, shows a different state than expected, or the commit differs from the previous run's.
- **Switch not on.** A narrowed run has no ENUM_Q settings in `run.json`, or its cells have no `spot_rejected` in the stats.
- **More nodes.** A narrowed cell used more nodes than its baseline (more than 1% over).
- **Limit would bind.** The baseline used more than 2 × 10⁹ nodes (Option 1) or 4 × 10⁹ (Option 2).
- **Little saving.** The first margin at 0.34 saves less than a factor of 2 in total nodes. Run the stop run if the node is still up, then report.
- **Unexpected stop.** A run ends as "node budget" anywhere but the stop run, or the node is interrupted. Resume with the same run id only if told to.
- **Time.** A run passes twice its upper guess: 2 hours for the PC baseline, 70 minutes for the Google baseline, 80 minutes for a PC narrowed run, 40 minutes for a Google one.
- **Money.** The Google spend reaches $1.00. At $1.50, drain and power off.
- **Anything FOUND.** A Pisot polynomial or any `FOUND` answer, an `ERROR` or a quarantined piece, or an error in `worker.log`. Report it at once.

Not allowed:

- running any search or check outside `test.sh` (`AGENTS.md`);
- editing the saved results, deleting `ckpt/`, or `git reset --hard` on a node;
- adding runs to `benchmarks/history.jsonl` (a separate small pull request, after the numbers are read);
- starting a second run before the first is ended, or any other node.

After the last run: `end` the node (the Google node powers off), and report the total cost and wall time.

## Not established

- **The speed of the PC** for this search. No document records it. The "about 10 s a run" for starting and ending a run on the PC has no recorded source either.
- **Whether the proposal sits on current code.** The branch lags `main` by about 20 commits. Node counts at t=12 and t=13 are unaffected, since the searcher differs from `main` only by the SPOTLIGHT lines.
- **The Google node's boot time** for a test run.
- **The searcher that produced the saved rows.** The rows carry no id, so "older code" is inferred from the dates, not read from a record.
- **The ten-per-step growth** to t=17 and the shares of L at t=17. Both are projections, as `docs/SPOTLIGHT.md` says.
- **Whether `--sub-timeout 20` changes node totals.** It should not, because pieces resume without loss (`enum_q` v0.7). Option 2's Run 1 can be compared with `resume-stop-1` on five cells (check 5). The baseline uses the same value as the narrowed runs, so the ratio is fair either way.
- **After the run,** the node's code stays on the SPOTLIGHT commit until its next update, which goes back to its own `PISOT_REF`.
