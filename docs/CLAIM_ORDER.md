# Claim order: which cells a node takes first

Every node builds the same list of cells for its run and claims from the front, first come first served.\
`PISOT_CLAIM_ORDER` changes the claiming order per node while leaving the cells and mathematical answers unchanged.

> **Status (`2026-12-24`):** built and simulated, never run on a real node. The default (`list`) is unchanged; the other three orders run only when `PISOT_CLAIM_ORDER` names one.

## Terms

These words describe how nodes divide rows of cells in the tables below.

| Term | Meaning |
| :--- | :--- |
| Twin pair | An `A1` cell and its `B0` twin, kept together because `B0` reuses `A1`'s work. |
| Snake draft | Turn order that reverses every round (`1,2,3, 3,2,1, ...`) so the first node does not get the heaviest pick every round. |
| Window | Number of cells a node claims ahead (5 cells in the simulation). |
| Ledger scale | Core-hours recorded in the committed ledger (older code; read comparatively, not as wall forecasts). |

## The four orders

All four orders keep rows in ascending `t` order and keep every `A1`/`B0` twin pair adjacent.\
Implemented in `muse-resume/pipeline/claim_order.py` (called from `worker.py`; ignored when `--interleave-t` is set).

| `PISOT_CLAIM_ORDER` | Ordering rule | Best for | Risk |
| :--- | :--- | :--- | :--- |
| `list` (default) | Lowest `t`, then `L`, then `B1`, `A1`, `B0`, `A0` | Finding survivors early (`B1` holds most survivors) | First node up takes all cheap cells at the front. |
| `longest` | Dearest cells first, strided by node rank (`k`, `k+n`, ...) | Proof and large runs | Wrong ledger cost misplaces a cell; `B1` is no longer first. |
| `balanced` | Snake draft across nodes so initial costs match; holds back cheapest cells (1/node, `<= 10%` of row cost) for the end | Test, readiness, and estimate runs | Same ledger sensitivity as `longest`; held-back cheap cells make early progress look slow. |
| `random` | Per-row deterministic shuffle seeded from run ID, node name, and cell (twin pairs move together); ignores cost | Ledger-independent baseline | Unlucky draw can pile heavy cells onto one node. |

| Implementation detail | Behaviour |
| :--- | :--- |
| Node list | Jobs pass `PISOT_CLAIM_NODES` (`cluster/jobs.py`); unlisted nodes get a deterministic slot from hashing their name. |
| Deterministic seed (`random`) | Hashes run ID (`PISOT_SPECULATIVE_RUN_ID` or `PISOT_JOB_ID`), node name, and cell (not Python's `random` module) so orders repeat identically across machines. |

## Where cell costs come from

Cell weights come from total search core-seconds in the committed ledger (`q_search_results.jsonl` and `ledger/t13/`), covering every `t=12` and `t=13` cell searched today.

| Property | Observation |
| :--- | :--- |
| Absolute size | Outdated: current code took `0.21×`–`0.84×` ledger time on the 8 cells of `resume-stop-1` (`benchmarks/history.jsonl`). |
| Relative ranking | Strong: rank correlation `0.89` on those 8 cells (cells within ~`2×` can swap). |
| Unknown cells | Treated as dearest in their row so they start early; `balanced` never holds them back. |
| Cost of error | Only shifts when a cell starts; total work and results stay identical. |

## Simulation results

`analysis/claim_order_sim.py` simulates 32-core nodes with a 5-cell window using ledger costs (model, not measurement).\
Scenario below for `t=12` (readiness workload): nodes start 5 min apart, node 2 preempts for 5 min, node 3 crashes (30-min lease).

| Order | 3 nodes: finish | 3 nodes: first idle | 4 nodes: finish | Costs off `<= 2×` (median, 3 nodes) |
| :--- | :--- | :--- | :--- | :--- |
| `list` | 4.6 h | 2.8 h | 4.6 h | 5.3 h |
| `longest` | 4.6 h | 2.8 h | 4.6 h | 5.4 h |
| `balanced` | 4.4 h | 2.4 h | 4.4 h | 5.0 h |

| Key takeaway | Evidence from simulation |
| :--- | :--- |
| Single cell dominates `t=12` | `A12.1.6` + `B0` twin take 104 of 199 ledger core-hours, capping finish-time gains. |
| Initial balance improves sharply | Spread of first 5 cells across 3 nodes: `2.6×` mean (`list`), `1.5×` (`longest`), `1.4×` (`balanced`, theoretical floor `0.94×`); at `t=13`, `balanced` reaches `0.13×`. |
| Combined `t=12..13` (simultaneous start) | `balanced` finishes in 20 h (3 nodes) / 17.5 h (4 nodes) vs 30 h / 29 h for `list`; crashes or `2×` cost noise erase most of that gain. |

### `random` vs the other orders (200 seeds, 3 nodes)

Each `random` row summarizes 200 distinct run IDs; finish times are in ledger hours.

| Work | Scenario | `list` | `longest` | `balanced` | `random` (median / worst) | Seeds slower than `list` |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `t=12` | Simultaneous start | 4.5 h | 4.1 h | 4.0 h | 4.2 / 4.7 h | 6% |
| `t=12` | Staggered + preempt + crash | 4.6 h | 4.6 h | 4.4 h | 4.7 / 5.2 h | 65% |
| `t=13` | Simultaneous start | 30.4 h | 20.2 h | 18.6 h | 26.0 / 39.2 h | 10% |
| `t=13` | Staggered + preempt + crash | 29.5 h | 28.9 h | 28.3 h | 31.4 / 42.1 h | 77% |

Four nodes show the same shape (`t=13` simultaneous: `random` 22.2 h median / 36.6 h worst vs `30.8` `list`, `17.8` `longest`, `16.6` `balanced`).\
`random` remains useful as a ledger-free baseline; only real node runs can prove whether ledger ordering helps in practice.

## Which order to use

Keep `list` as the default until real-node runs validate the new orders.

| Run type | Suggested order | Reason |
| :--- | :--- | :--- |
| Proof run | `list` (then `longest` after test) | Preserves survivor-first order; `longest` is untested on nodes. |
| Test run | `balanced` | Comparable starting work exposes slow nodes clearly. |
| Readiness run | `balanced` | Fair initial windows plus cheap cells left after a crash. |
| Estimate run | `balanced` | Every node samples mixed cell sizes immediately. |
| Ledger-independent baseline | `random` | Ignores ledger weights (accept risk of heavy-cell skew). |
