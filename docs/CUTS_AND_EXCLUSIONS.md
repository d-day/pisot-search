# Cuts and exclusions that work

This page lists the cuts and exclusions the production search uses, and what each one removes.\
The claims behind them, and whether each has been reviewed, are tracked in [FABLE_REVIEW.md](FABLE_REVIEW.md).\
Every exclusion in date order, with an interactive map, is in [EXCLUSION_LIBRARY.md](EXCLUSION_LIBRARY.md).\
Dead ends are in git tag `archive-2026-12` (`docs/archive/README.md`).

## Whole cells excluded before the search

A cell is one (t, case, δ, L).\
An excluded cell never runs.

| Exclusion | What it removes | Where | Review status |
|---|---|---|---|
| **L = 1 uniqueness** | Every cell with L = 1 | `worker.py` searches L ≥ 2 | Reviewed by Fable (A.4) |
| **Claimed L caps** | Large L at t ≤ 11 | `CLAIMED` in `worker.py` | Original claim unproven; replaced by certificates (A.10) |
| **ASTRA whole-branch caps** | 78 of 263 tasks at t = 12–17 | `ASTRA_EXCL_L` in `worker.py` | Reviewed by Fable (A.1) |
| **Root-bound caps** | 15 more tasks at t = 14–17 (93 of 263 in all) | `ROOT_EXCL_L` in `worker.py`, [analysis/root_caps/](../analysis/root_caps/README.md) | Not reviewed (A.13); [review requested from ASTRA](ASTRA_REVIEW_ROOT_CAPS.md) |

### Root-bound caps (PR [#146](https://github.com/d-day/pisot-search/pull/146))

These caps remove some of the largest remaining pieces of the search before they run.

- **What it excludes:** one or two values of L just below ASTRA's threshold, for every first coefficient and every vanishing pattern of Q(1), Q(2), Q(3), by 140 rational certificates.
- **Tasks:** the list for t = 12–17 goes from 185 cells to 170.
- **Expected saving:** about a third of the t = 14 compute.\
  That is extrapolated from the t = 13 ledger, not measured.

The pictures show rows t = 13 to 17 of the dashboard's heat map with no node working.\
Each cell has four squares: A0 and A1 on top, B0 and B1 below.\
The 15 outlined squares are the ones that change.

**Before** (`main` at `9ea45ad`): the outlined squares are pending, so the search would run them.

![Heat map rows t = 13 to 17 before the root-bound caps](images/root_caps_heatmap_before.png)

**After** (with `ROOT_EXCL_L`): the same squares are excluded and carry the ✕.\
Nothing else on the page changes.

![Heat map rows t = 13 to 17 with the root-bound caps](images/root_caps_heatmap_after.png)

## Cuts inside the search tree

These prune nodes of `enum_q` or settle survivors.\
All are on by default.

| Cut | Where it acts | Review status |
|---|---|---|
| **Energy-LP, Toeplitz and tail-penalty bounds** (v0.4/v0.5) | Every non-RAW mode | Not reviewed (A.6) |
| **ASTRA mass-moment prefix prune** (v0.5) | L ≥ 7 | Reviewed by Fable (A.8) |
| **ASTRA endpoint-first cut and parity rule** (v0.6) | B1 | Not reviewed (A.11) |
| **ASTRA endpoint-dual cut** (v0.6.1) | B1 | Reviewed by Fable (A.3) |
| **MUSE Φ₃ forced Q(1) = 0** (v0.6.3) | B1 | Gap found and fixed (A.7); some slices still to rerun |
| **Integer-lattice tail** (v0.8) | Every mode | Reviewed by Fable (A.5) |
| **ASTRA exact verifier** | Settling survivors | Reviewed by Fable (A.2) |
| **Direct test of the walk's leftovers** | Settling survivors | Not reviewed (A.9) |

The leaf test with a double-precision discriminant (A.12) also prunes, but it has an open gap from t = 14 on.

"Reviewed by Fable" means no gap was found, but every item still wants a second reviewer from another model.
