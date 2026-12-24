# Claim order: which cells a node takes first

> **Status (2026-12-24): built and simulated, never run on a node.**\
> The default is unchanged; the three new orders run only when `PISOT_CLAIM_ORDER` names one.

Every node builds the same list of its run's cells and claims from the front, first come, first served.\
So the first node up takes the front of the list, whatever the cells cost.

`PISOT_CLAIM_ORDER` changes the order one node claims in; the cells, and the answers, stay the same.

## The orders

Each order is a rule for the list a node claims from.\
All four keep the rows in order (every cell of a lower t first) and an A1 cell followed by its B0 twin, which reuses A1's work.

| `PISOT_CLAIM_ORDER` | Rule | Best for | Risk |
|---|---|---|---|
| `list` (default) | lowest t, then L, then B1, A1, B0, A0 | finding survivors early: B1 cells hold most of them | the first node up takes the cheap cells |
| `longest` | the dearest cells first, dealt by rank: node k of n starts with the k-th, (k+n)-th, ... dearest | proof and other large runs | a wrong ledger cost puts a cell in the wrong place; B1 is no longer first |
| `balanced` | dealt to the run's nodes in a snake draft, so each node's first cells cost about the same; a few of the cheapest (one per node, at most a tenth of the row's cost) kept for the end of the row | test, readiness and estimate runs | as `longest`, and the cheap cells held back make a row's progress look slow at first |
| `random` | each row's cells shuffled with a seed from the run id, the node name and the cell, so a run can be repeated and each node has its own order; cost is ignored | a baseline that does not depend on the ledger | a bad draw can still give one node the heavy cells; the table below shows how often |

* **The run's nodes:** a job passes its node list as `PISOT_CLAIM_NODES` (`cluster/jobs.py`); a node not on it gets a place from a hash of its name.
* **Where it applies:** `muse-resume/pipeline/claim_order.py`, called from `worker.py`; with `--interleave-t` the setting is ignored.
* **The seed of `random`** is a hash of the run id, the node name and the cell (`PISOT_SPECULATIVE_RUN_ID` or `PISOT_JOB_ID`), not Python's random module, so the same run gives the same orders on every machine.\
  A twin pair (A1 and its B0) is shuffled as one unit.
* **A snake draft** is a draft in which the order of turns reverses every round, so the first pick does not also get the best of every later round.

## Where the costs come from

The cost of a cell is the committed ledger's seconds of search on all cores (`q_search_results.jsonl` and `ledger/t13/`).\
It covers every t=12 and t=13 cell a run searches today.

* **As a size, it is wrong:** current code took 0.21 to 0.84 times the ledger's time on the 8 cells of `resume-stop-1` (`benchmarks/history.jsonl`).
* **As a ranking, it is close:** on those 8 cells the rank correlation is 0.89; two cells within about 2 times of each other in the ledger can swap.
* **Unknown cells:** a cell with no ledger entry counts as the dearest of its row, so it starts early; `balanced` never holds one back.
* **When it is wrong:** a misplaced cell only changes when it starts; the work and the answers are the same.

## What the simulation shows

`analysis/claim_order_sim.py` plays nodes of 32 cores with a window of 5 cells each, using the ledger's costs; it is a model, not a measurement.\
Times are hours on the ledger's scale, which runs long; read them against each other, not as forecasts.

t=12, the readiness run's work: nodes starting 5 minutes apart, the second preempted for 5 minutes and the third crashed (30-minute lease):

| Order | 3 nodes: finish | 3 nodes: first node idle | 4 nodes: finish | Costs off by up to about 2 times: median finish, 3 nodes |
|---|---|---|---|---|
| `list` | 4.6 h | 2.8 h | 4.6 h | 5.3 h |
| `longest` | 4.6 h | 2.8 h | 4.6 h | 5.4 h |
| `balanced` | 4.4 h | 2.4 h | 4.4 h | 5.0 h |

* **One cell sets the finish:** A12.1.6 with its B0 twin is 104 of the row's 199 ledger core-hours, so no order finishes t=12 much sooner.
* **Where orders differ is the start:** with three nodes in any start order, each node's first 5 cells differ by 2.6 times their mean under `list`, 1.5 under `longest` and 1.4 under `balanced` (about 0.94 is the least possible).\
  At t=13, where no cell dominates, `balanced` brings this to 0.13.
* **t=12 and 13 together,** all nodes starting at once: `balanced` finishes in 20 h on 3 nodes and 17.5 h on 4, against 30 and 29 h for `list`.\
  A crash, or costs off by up to about 2 times, takes most of that gain away.

### `random` against the others

`random` varies with its seed, so each row of this table is 200 seeds (200 different run ids): the median finish and the worst.\
The other three are a single run each, because they do not use a seed.\
Three nodes; finish times in hours on the ledger's scale.

| Work | Scenario | `list` | `longest` | `balanced` | `random`: median / worst | Seeds where `random` is slower than `list` |
|---|---|---|---|---|---|---|
| t=12 | all nodes start together | 4.5 | 4.1 | 4.0 | 4.2 / 4.7 | 6% |
| t=12 | 5 min apart, preempt, crash | 4.6 | 4.6 | 4.4 | 4.7 / 5.2 | 65% |
| t=13 | all nodes start together | 30.4 | 20.2 | 18.6 | 26.0 / 39.2 | 10% |
| t=13 | 5 min apart, preempt, crash | 29.5 | 28.9 | 28.3 | 31.4 / 42.1 | 77% |

* **On average `random` is in between:** better than `list` when nodes start together, but behind `longest` and `balanced`.
* **Its worst draws are bad:** at t=13 a bad shuffle took 39 to 42 hours against 18 to 30 for the others, because one node can end up with the heavy cells.
* **Why it still exists:** it does not depend on the ledger being right, so it is the baseline against which the ledger-based orders are judged.\
  The model cannot show whether the ledger helps on real nodes; that needs a real run of each order.
* **Four nodes** show the same pattern: at t=13 starting together, `random` has a median of 22.2 h and a worst of 36.6 h, against 30.8 for `list`, 17.8 for `longest` and 16.6 for `balanced`.

## Which to use

The default stays `list` everywhere until a run on real nodes has shown a new order works.

| Run | Suggested order | Why |
|---|---|---|
| Proof run | `list` for now, `longest` after a test | survivor search order is kept; `longest` is unproven on nodes |
| Test run | `balanced` | nodes start on comparable work, so a slow node shows as slow |
| Readiness run | `balanced` | fair first windows, and cheap cells left for after the crash |
| Estimate run | `balanced` | every node measures a mix of cell sizes from the start |
| A run that must not depend on the ledger | `random` | no cost estimate is used; accept that a bad draw can leave one node with the heavy cells |
