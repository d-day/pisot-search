# Rough size of the non-unit search

This folder gives the roughest useful number for how big the trace −2 non-unit search would be.\
It samples a tree that no one has built a real search for yet, and proves nothing.\
Background: the plan in closed PR `#157` (`docs/NONUNIT_EXPANSION.md` on branch `hanna/nonunit-expansion-plan`).

## What is sampled

A non-unit is a Pisot polynomial `P` whose constant term `c0` has `|c0| ≥ 2`.\
The unit search never visits these, because its cells fix `|c0| = 1`.

- **The polynomial searched:** `D = P* − sign(c0)·P`, folded to a half-form `Q(y)` with `y = z + 1/z + 2`.
- **Leading coefficient:** `k = |c0| − 1`, so `k = 1..10` for `|c0| ≤ 11`.
- **Roots:** all real and distinct, in `(Y, 4)`, with at most one root `≤ 0`.
  The one negative root is the pair `x, 1/x` with `x < −1`; `Y = −22` comes from `|x| < 24`.
- **Half-degree `m`:** `7..18`, which covers `16 ≤ deg P ≤ 37` for both signs of `c0`.

The tree is RAW: it keeps only real-rootedness and root location.\
It has no energy prune, no `c1` window and no trace condition, so the true search is smaller.

## How it works

The sampler estimates the tree's size from random root-to-leaf paths, as `enum_q`'s sampler does.

- **Order:** coefficients of `Q` are fixed from the top, as in `enum_q`.
- **Children:** the next coefficient ranges over the integers of one open interval.
- **Interval:** it comes from sign changes at the roots of the previous derivative.
- **Estimate:** a Knuth path picks one child at random per level; the product of the counts estimates the tree.

- **Program:** [nu_sample.c](nu_sample.c), one cell per call, about `8 µs` a path at `m = 18`.
- **Job driver:** [nonunit_job.py](nonunit_job.py), one `(m, k)` cell at a time over `{workers}` processes.
- **Output:** `cells/mMM_kKK.json` per cell and `summary.json`, under `{out}`.

Each cell reports two numbers.

- **`nodes`:** the size of the search tree, which prices the search.
- **`leaves`:** how many `Q` pass every level, which prices the survivors.

`paths_for_10pct` says how many paths the cell would need for a 10% standard error, if the spread stays as measured.

## Weighted sampler

Plain paths almost never reach the deep levels, so from `m = 10` on they read far too low.\
The weighted sampler steers paths toward the children that tend to have descendants, and corrects for that with weights.

Design: `math-fable`, 2026-12-30; Fable wrote the design and its proof, so it has no independent review yet.

- **Target depth:** one run estimates `N_J`, the number of nodes at depth `J`; `nodes` sums every `J`, `leaves` is `J = m`.
- **Population:** `N` paths move down together; at each level every path that still has children is copied evenly.
- **Proposal:** each copy picks its child from a slice table on the child's relative place in its interval.
- **Floor:** the table is mixed with 5% uniform, so every child can be picked.
- **Weight:** each copy carries `u / ((N/S) · P(child))`, with `S` the number of paths that had children.
- **Unbiased:** for any fixed table, as long as the floor is above 0 and the table is made before the run.
- **Tables:** one per `(Y, J)`, from a continuous model of the roots ([nu_table.py](nu_table.py), fixed seed).
- **Reference:** [nu_volume.py](nu_volume.py) gives `V_J`, the continuous volume of depth `J` (needs `mpmath`).

- **Program:** [nu_is.c](nu_is.c), `nu_is m k Y N reps seed J table`.
- **Job driver:** `nonunit_job.py --method is`, every depth `J` of a cell as `--chunks` processes of `--reps` populations.
- **Heavy tails:** a depth whose largest replicate is over half the sum is marked `converged: false`.

| Cell | Reference | Weighted |
|---|---|---|
| `m = 5`, `J = 4` | `567,420` | `567,290 ± 0.4%` |
| `m = 5`, `J = 5` | `242,853` | `242,270 ± 0.8%` |
| `m = 10`, `J = 10` | `1.30e15` (`V`) | `8.2e14 ± 10%` |
| `m = 18`, `J = 13` | `1.36e39` (`V`) | `1.3e38 ± 67%` |

- **Cell:** `m` and target depth `J`; **Reference:** exact count, or `V_J` where marked; **Weighted:** laptop runs.
- **Settings:** `N = 2,000`, 50 replicates at `m = 5` (`Y = −6`); `N = 20,000`, 8 replicates at `m = 10, 18` (`Y = −22`).
- **Speed:** `15 s` for `m = 10`, `28 s` for `m = 18`, `J = 13`, on one laptop core.
- **Plain paths, same cells:** no path reached `m = 10` leaves in `3e6` tries.
- **Not reached:** 10% at `m = 18`; the error there is heavy-tailed, so read deep `m` as a check of `V_J`, not a measurement.

## Checks

The tests run in under `8 s` with `python3 -m unittest analysis/test_nonunit_sample.py`.

| Check | Cells | Result |
|---|---|---|
| vs `enum_q` RAW | 7 | equal |
| vs brute force | 4 | equal |
| sampler vs exact | 1 | within 4 SE |
| weighted vs exact | 1 | within 4 SE |
| zero floor | 1 | reads low |

- **vs `enum_q` RAW:** with `Y = 0` the exact count equals `enum_q`'s leaf count.
- **vs brute force:** with `Y` from `−2` to `−5` the exact count equals a brute force with exact Sturm sequences.
- **Sampler vs exact:** the test uses `m = 4`, `Y = −5`; by hand, `m = 5`, `Y = −6` gave `8.87e5 ± 0.61e5` nodes against `9.11e5` exact.
- **Weighted vs exact:** every depth of `m = 4`, `Y = −5`, with no table, a model table and a random table.
- **Zero floor:** with no floor and a table that misses most children the estimate reads low, so the test can fail.

## Dashboard

The job writes `stages.json`, so its box shows cells done, the cell now and the ETA.\
Non-unit cells have no square on the unit grid, so the grid draws none.

## Run it

```
python3 cluster/ops/job.py start nonunit-size-1 --pick-only --pin <branch> --workdir analysis/nonunit \
    --program "nonunit_job.py {out} --workers {workers}" --cell-feed yes \
    --what "..." --learn "..." --series "nonunit-size"
```

For the weighted sampler, add `--method is` to the program, and `--particles`, `--reps`, `--chunks` to size it.

## First run: `nonunit-size-1`, 2026-12-30

This section records what the first run measured, with plain paths.\
**Correction:** plain paths read far too low past `m = 9`; the volume `V_J` puts `m = 18`, `k = 1` at `10^39.4` nodes, not `10^28`.\
It ran on `oci-s3-ad1` from code `f14d3e2`: 120 cells, `1,000,000` paths each, `124 s` wall, `718` core-seconds.

| Cell | Nodes | Leaves |
|---|---|---|
| `m = 7`, `k = 1` | `10^11.7` | `10^10.6` |
| `m = 9`, `k = 1` | `10^15.5` | 1 path |
| `m = 18`, `k = 1` | `10^28` to `10^32` | none seen |
| `m = 18`, `k = 10` | `10^36` to `10^40` | none seen |

- **Size, as measured:** `10^28` (`|c0| = 2`) to `10^37` (`|c0| = 11`) nodes per cell, median of 6 seed chunks.
- **Size, from `V_J`:** `10^39.4` (`k = 1`) to about `10^53` (`k = 10`) at `m = 18`; leaves `10^25.8` at `k = 1`.
- **Compared with units:** the raw unit tree at `t = 14` was `10^18.7`; production at `t = 17` is `10^16.8`.
- **Sample size:** from `m = 10` on, almost no path reaches a leaf and the standard error is 60–100%.
  Plain uniform paths would need more than `10^8` per cell and would still be dominated by rare paths.
- **Leaves:** measurable only up to `m = 8`; past that the leaf count is unknown.
- **Total:** the sum over all cells reads `10^42.8`, but one cell (`m = 18`, `k = 8`) sets it, so treat it as noise.
- **Data:** `job.py results nonunit-size-1`.

## What it cannot show

The numbers are a ceiling on a search that does not exist yet.\
Energy cuts shrank the unit tree about `10^6` times at `t = 14` (`LOOKING_GLASS_P0.md`), but no such cut has a non-unit version.

- **Not proved:** `|x| < 24`, `x < −1` in every sign and parity case, and `|c0| ≤ 11`.
- **Not modelled:** windows on `c1`, and reconstructing `P` from `D`.
