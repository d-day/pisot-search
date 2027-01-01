# Cuts and exclusions that work

This page lists the cuts and exclusions the production search uses, and what each one removes.\
For the full audit — including proposed cuts, dead ends, certified coverage and code switches — see [CUTS_AUDIT.md](CUTS_AUDIT.md).

The claims behind them, and their review status, are tracked in [FABLE_REVIEW.md](FABLE_REVIEW.md).\
Every exclusion in date order, with an interactive map, is in [EXCLUSION_LIBRARY.md](EXCLUSION_LIBRARY.md).\
Codenames for features are listed in [CODENAMES.md](CODENAMES.md).\
Dead ends are summarized in [CUTS_AUDIT.md](CUTS_AUDIT.md) §5 and kept in full in git tag `archive-2026-12` (`docs/archive/README.md`).

## Whole cells excluded before the search

A cell is one (t, case, δ, L).\
An excluded cell never runs.

| Exclusion | What it removes | Where | Review status |
|---|---|---|---|
| **one-and-done:** L = 1 uniqueness | Every cell with L = 1 | `worker.py` searches L ≥ 2 | Reviewed by Fable (A.4) |
| **no-fly-zone:** Claimed L caps | Large L at t ≤ 11 | `CLAIMED` in `worker.py` | Original claim unproven; replaced by certificates (A.10) |
| **no-fly-zone:** ASTRA caps | 78 of 263 tasks at t = 12–17 | `ASTRA_EXCL_L` in `worker.py` | Reviewed by Fable (A.1) |
| **no-fly-zone:** Root-bound caps | 15 more tasks at t = 14–17 (93 of 263 in all) | `ROOT_EXCL_L` in `worker.py`, [analysis/root_caps/](../analysis/root_caps/README.md) | Not reviewed (A.13); [review requested from ASTRA](ASTRA_REVIEW_ROOT_CAPS.md) |
| **Root-coordinate closures** | 14 more tasks, units only | `COORD_EXCL_L` in `worker.py`, [evidence](reviews/STEP0_root_coordinate_signoff.md) | [cellblock](reviews/CELLBLOCK.md) import reviewed: ASTRA, Neon |

### Each whole-cell exclusion on the map

These pictures are from the [exclusion library](EXCLUSION_LIBRARY.md).\
Blue is certified and reviewed once, amber certified and not reviewed, orange claimed and unproven.\
The ringed squares are the ones each entry added.

The claimed `L` caps (`CLAIMED`), the only cap at `t` ≤ 11:

![Claimed L caps](images/exclusions/claimed-caps.png)

ASTRA's whole-branch caps (`ASTRA_EXCL_L`):

![ASTRA's caps](images/exclusions/astra-pr7.png)

The 81 certificates for `t` = 2–11, which prove more than the search skips:

![Certificates for t 2 to 11](images/exclusions/low-t-certs.png)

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

On the whole map, with the 15 new squares ringed:

![The exclusion map with the root-bound caps ringed](images/exclusions/root-caps.png)

## Cuts inside the search tree

These prune nodes of `enum_q` or settle survivors.\
All are on by default.

| Cut | Where it acts | Review status |
|---|---|---|
| **backbone:** Derivative chain (Rolle), v0.2/v0.3 prunes | Every mode | Not reviewed (`A.14`) |
| **elbowroom:** Energy-LP, Toeplitz, tail penalty (v0.4/v0.5) | Every non-`RAW` mode | Not reviewed (`A.6`) |
| **weigh-in:** ASTRA mass-moment prefix prune (v0.5) | `L ≥ 7` | Reviewed by Fable (`A.8`) |
| **bookends:** ASTRA endpoint-first cut and parity (v0.6) | `B1` | Reviewed by Fable (`A.11`) |
| **bookends:** ASTRA endpoint-dual cut (v0.6.1) | `B1` | Reviewed by Fable (`A.3`) |
| **bookends:** MUSE Φ₃ forced `Q(1) = 0` (v0.6.3) | `B1` | Gap fixed (`A.7`); `2` cells to rerun (`#349`) |
| **elbowroom:** Integer-lattice tail (v0.8) | Every non-`RAW` mode | Reviewed by Fable (`A.5`, needs `A.6`) |
| **last-look:** Leaf discriminant test (v0.9, `PR #173`) | Every non-`RAW` leaf | Fixed, reviewed (`A.12`); `t = 13` measured |
| **last-look:** Leaf factored AM-GM test (v0.4) | Every non-`RAW` leaf | Not reviewed (`A.15`; disc fixed in `A.12`) |
| **bookends:** Mod-2 parity rule (`par_B0`) | `B0` | Math proved; code unreviewed (`A.16`) |
| **twin-pair:** Shared `A1B0` tree rule | `A1` and `B0` | Not reviewed (`A.17`) |
| **cube-pair:** Cube-pair cut, ASTRA (`ENUM_Q_VERSION = 2`) | `B1`, `t` = 13–17, `L` = 4–7 | Replay reviewed by Claude Opus 5.5; approved 2026-12-28 |
| **elbowroom:** Double-precision tail penalty (`ENUM_Q_VERSION = 2`) | Every non-`RAW` mode | Reviewed by Claude Opus 5.5; approved 2026-12-28 |
| **bouncer:** Stage-2 Python AM-GM & Φ₃ filters (`q_search.py`) | Settling candidates | Not reviewed (`A.18`) |
| **deadlift:** ASTRA exact verifier | Settling survivors | Reviewed by Fable (`A.2`; second wanted) |
| **bordercontrol:** Schur–Cohn test of walk leftovers | Settling survivors | Not reviewed (`A.9`) |
| **shrinkwrap:** LLL survivor certifier & opt-in C loop | Settling survivors | C loop reviewed (`V1`); outer unreviewed (`A.19`) |

### Where the cuts act

A cut removes no whole block, so it has no square of its own.\
The pictures light the squares it works on, from the [exclusion library](EXCLUSION_LIBRARY.md).

Case B1 only (endpoint-first, endpoint-dual and Φ₃ forced Q(1) = 0):

![Cuts on case B1](images/exclusions/cut-b1.png)

L = 7 and above (the mass-moment prefix prune):

![Cuts at L 7 and above](images/exclusions/cut-l7.png)

The energy bounds, the lattice tail and the leaf test act on every square, so they have no picture.

"Reviewed by Fable" means no gap was found, but every item still wants a second reviewer from another model.
