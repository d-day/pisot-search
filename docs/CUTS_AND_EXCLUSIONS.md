# Cuts and exclusions that work

This page lists every cell exclusion and tree-pruning cut active in the production search, along with its review status.\
Claims awaiting review live in [`docs/FABLE_REVIEW.md`](FABLE_REVIEW.md), the full chronological map lives in [`docs/EXCLUSION_LIBRARY.md`](EXCLUSION_LIBRARY.md), and abandoned ideas live in git tag `archive-2026-12` (`docs/archive/README.md`).

## Terms

These short names distinguish whole-cell skips from in-tree pruning below.

| Term | Meaning |
| :--- | :--- |
| Cell | One `(t, case, δ, L)` search unit. |
| Whole-cell exclusion | Mathematical bound that skips an entire cell before `enum_q` ever starts. |
| Tree cut | Inequality evaluated inside `enum_q` to prune dead subtrees or settle survivors early. |
| Reviewed by Fable | One review found no gap; every item still needs a second independent reviewer from another model. |

## Whole cells excluded before the search

An excluded cell never enters `enum_q`.\
Each row below removes whole squares from the dashboard grid.

| Exclusion | What it removes | Code location | Review status |
| :--- | :--- | :--- | :--- |
| `L = 1` uniqueness | Every cell with `L = 1` | `worker.py` searches `L >= 2` | Reviewed by Fable (`A.4`) |
| Claimed `L` caps | Large `L` at `t <= 11` | `CLAIMED` in `worker.py` | Original claim unproven; replaced by certificates (`A.10`) |
| ASTRA whole-branch caps | 78 of 263 tasks at `t = 12..17` | `ASTRA_EXCL_L` in `worker.py` | Reviewed by Fable (`A.1`) |
| Root-bound caps (`PR #146`) | 15 more tasks at `t = 14..17` (93 of 263 total) | `ROOT_EXCL_L` in `worker.py`, [`analysis/root_caps/README.md`](../analysis/root_caps/README.md) | Not reviewed (`A.13`); [review requested from ASTRA](ASTRA_REVIEW_ROOT_CAPS.md) |

### Whole-cell exclusions on the map

Colors follow [`docs/EXCLUSION_LIBRARY.md`](EXCLUSION_LIBRARY.md): blue = certified and reviewed once, amber = certified and unreviewed, orange = claimed and unproven.\
Ringed squares mark what each entry added.

Claimed `L` caps (`CLAIMED`), the only cap at `t <= 11`:

![Claimed L caps](images/exclusions/claimed-caps.png)

ASTRA whole-branch caps (`ASTRA_EXCL_L`):

![ASTRA's caps](images/exclusions/astra-pr7.png)

81 certificates for `t = 2..11`, proving more than the search skips:

![Certificates for t 2 to 11](images/exclusions/low-t-certs.png)

### Root-bound caps ([`PR #146`](https://github.com/d-day/pisot-search/pull/146))

These 140 rational certificates close one or two values of `L` just below ASTRA's threshold across every first coefficient and every vanishing pattern of `Q(1), Q(2), Q(3)`.

| Impact metric | Detail |
| :--- | :--- |
| Task count (`t = 12..17`) | Shrinks from 185 cells to 170. |
| Projected compute saving | ~1/3 of `t = 14` compute (extrapolated from `t = 13` ledger, not measured). |
| Visual change | 15 outlined quadrants in rows `t = 13..17` flip from pending (`main` at `9ea45ad`) to ✕ excluded (`ROOT_EXCL_L`); nothing else changes. |

Before (`main` at `9ea45ad`):

![Heat map rows t = 13 to 17 before the root-bound caps](images/root_caps_heatmap_before.png)

After (with `ROOT_EXCL_L`):

![Heat map rows t = 13 to 17 with the root-bound caps](images/root_caps_heatmap_after.png)

On the full exclusion map (15 newly added squares ringed):

![The exclusion map with the root-bound caps ringed](images/exclusions/root-caps.png)

## Cuts inside the search tree

All eight cuts below run by default inside `enum_q` or survivor verification.\
The double-precision discriminant leaf test (`A.12`) also prunes, but carries an open gap from `t = 14` onward.

| Cut | Version | Scope | Review status |
| :--- | :--- | :--- | :--- |
| Energy-LP, Toeplitz and tail-penalty bounds | `v0.4` / `v0.5` | Every non-RAW mode | Not reviewed (`A.6`) |
| ASTRA mass-moment prefix prune | `v0.5` | `L >= 7` | Reviewed by Fable (`A.8`) |
| ASTRA endpoint-first cut and parity rule | `v0.6` | `B1` | Not reviewed (`A.11`) |
| ASTRA endpoint-dual cut | `v0.6.1` | `B1` | Reviewed by Fable (`A.3`) |
| MUSE Φ₃ forced Q(1) = 0 | `v0.6.3` | `B1` | Gap found and fixed (`A.7`); 4 slices still need rerun |
| Integer-lattice tail | `v0.8` | Every mode | Reviewed by Fable (`A.5`) |
| ASTRA exact verifier | — | Settling survivors | Reviewed by Fable (`A.2`) |
| Direct test of the walk's leftovers | — | Settling survivors | Not reviewed (`A.9`) |

### Where the cuts act

Because tree cuts do not remove whole cells, the maps below highlight the squares where each subset operates ([`docs/EXCLUSION_LIBRARY.md`](EXCLUSION_LIBRARY.md)).\
Energy bounds, integer-lattice tail, and leaf tests act on every square and have no separate map.

Case `B1` only (endpoint-first, endpoint-dual, and Φ₃ forced Q(1) = 0):

![Cuts on case B1](images/exclusions/cut-b1.png)

`L >= 7` (mass-moment prefix prune):

![Cuts at L 7 and above](images/exclusions/cut-l7.png)
