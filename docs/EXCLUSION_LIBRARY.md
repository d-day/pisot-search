# Exclusion library

This page lists every time the project produced an exclusion.\
It also lists the work aimed at more, and the cuts inside the search tree.\
All three are shown on the dashboard's coverage map.

An exclusion is a proof, or a claim, that a block of the search holds no Pisot polynomial of trace −2.\
The search then need not look there.

The interactive version is [exclusion_library.html](exclusion_library.html), the "exclusion explorer".\
The dashboard links to it twice: `Exclusions ↗` in the header next to `Bench & ETA`, and `Exclusion explorer ↗` above the heat map.\
Open it from a checkout in any browser.

## The map, from blank to today

The map is the dashboard's heat map with the search results taken away.\
One cell is a half-degree `t` and a leading coefficient `L`.\
Its four squares are the cases `A0` and `A1` on top, `B0` and `B1` below.

The explorer has three kinds of mark on one map.

| Mark | Kind | Meaning |
|---|---|---|
| solid colour | exclusion | A block that no search need visit; the colour is how well supported it is |
| stripes or dots | work in progress | Work aimed at a block that has not closed it |
| dashed outline | tree cut | Where one prune inside the search works; one cut at a time |

A ✕ marks a cell whose four squares are all excluded, drawn in a frame of its weakest colour.

Start (nothing excluded):

![The map before any entry](images/exclusion_library_blank.png)

Today (all twelve map entries):

![The map with every exclusion and every piece of work in progress](images/exclusion_library_full.png)

## What the colours mean

Each colour is a status the repository already gives the entry in [FABLE_REVIEW.md](FABLE_REVIEW.md).\
This page does not make a new judgement.\
When two exclusions cover a square, it shows the stronger one.

| Colour | Status | Meaning |
|---|---|---|
| blue | `Certified, reviewed once` | Exact certificates, and one reviewer found no gap |
| amber | `Certified, not reviewed` | Exact certificates, read only by their author |
| purple | `Proposed` | Certificates exist, but no worker skips these blocks |
| orange | `Claimed, unproven` | A cap that nothing in the repository proves |
| grey | `Outside the search` | Not a theorem: the search is defined to stop here |

## Every exclusion, oldest first

Each row is one time an exclusion was produced.\
"New squares" counts the squares of the map (`t` = 8–17, `L` = 2–15) that no earlier row covered.\
"Workers skip it" is whether `worker.py` leaves those blocks unsearched today.

| # | Date | Exclusion | Status | Workers skip it | New squares | Where it lives |
|---|---|---|---|---|---|---|
| 1 | 2026-12-19 | Degrees above 37 are not searched | `Outside the search` | yes | 14 | `degree_d > d_max` in `worker.py` |
| 2 | 2026-12-19 | `L = 1` needs no search | `Certified, reviewed once` | yes | 0 (column outside the map) | `range(2, 61)` in `worker.py` |
| 3 | 2026-12-19 | Claimed `L` caps by degree | `Claimed, unproven` | yes | 164 | `CLAIMED` in `worker.py` |
| 4 | 2026-12-20 | ASTRA's whole-branch caps, `t` = 12–17 (PR #7) | `Certified, reviewed once` | yes | 78 | `ASTRA_EXCL_L` in `worker.py` |
| 5 | 2026-12-22 | 81 certificates for `t` = 2–11 (PR #117) | `Certified, not reviewed` | no | 50 | `analysis/astra/caps_low_witnesses.json` |
| 6 | 2026-12-22 | Root-bound caps, `t` = 14–17 (PR #146) | `Certified, not reviewed` | yes | 15 | `ROOT_EXCL_L` in `worker.py` |
| 7 | 2026-12-23 | Root-coordinate certificates, `t` = 14–17 (PR #184) | `Proposed` | no | 19 | `analysis/root_coordinate_cuts/certs/summary.json` |

The page gives each row's author, its commits, its check command and its review history.\
Each row has a picture below, with the squares it added ringed.

### 1. Degrees above 37 are not searched

![Degrees above 37](images/exclusions/range-d37.png)

### 3. Claimed `L` caps by degree

![Claimed caps](images/exclusions/claimed-caps.png)

### 4. ASTRA's whole-branch caps

![ASTRA's caps](images/exclusions/astra-pr7.png)

### 5. 81 certificates for `t` = 2–11

![Certificates for the low rows](images/exclusions/low-t-certs.png)

### 6. Root-bound caps

![Root-bound caps](images/exclusions/root-caps.png)

### 7. Root-coordinate certificates

![Root-coordinate certificates](images/exclusions/root-coord.png)

Row 2 has no picture: its column, `L = 1`, is left of the map.

## What stands today

This is the final map counted by status, 560 squares in 140 cells.\
A square counts under the strongest exclusion that covers it.

| Status | Squares | Whole cells (✕) |
|---|---|---|
| `Certified, reviewed once` | 137 | 30 |
| `Certified, not reviewed` | 170 | 40 |
| `Proposed` | 20 | 5 |
| `Claimed, unproven` | 0 | 0 |
| `Outside the search` | 13 | 5 |
| All | 340 | 80 |

Two things stand out.

- **No square rests on the unproven caps alone.**\
  Rows 4 and 5 back every square that row 3 covers, but workers still read row 3 for `t` ≤ 11.
- **Row 5 proves more than the search skips.**\
  At `t` = 8–11 the certificates start at a lower `L` than the old caps, so the blocks between were searched without need.

## Work in progress

Work aimed at excluding more blocks.\
None of it has produced an exclusion: a block counts only once a claim built from the certificates has been accepted by a checker.

| # | Date | Work | Status | Squares |
|---|---|---|---|---|
| 1 | 2026-12-23 | Root-coordinate certificates: blocks cut down but not closed | `Partly closed` | 39 |
| 2 | 2026-12-23 | Rust certificate search closes more than the Python search | `Ran and checked, no claim yet` | 1 |
| 3 | 2026-12-24 | Sweep stage 1a: nearly closed squares and level 2 at `t` = 14 | `Ran and checked, no claim yet` | 22 |
| 4 | 2026-12-24 | Sweep stage 1b: `t` = 15, `L` = 2–6, whole window | `Ran and checked, no claim yet` | 20 |
| 5 | 2026-12-24 | Sweep stage 2: larger polynomial sets on the `t` = 15 survivors | `Prepared, not run` | 20 |

The sweep stages live on branches that are never merged (`runs/sweep-stage1a`, `runs/sweep-stage1b`, `runs/sweep-stage2`).\
`analysis/exclusion_library/sweep_snapshot.json` records the squares their shard files name, with each branch tip and file hash.\
The figures below come from [T14_T15_MULTINODE_PLAN.md](https://github.com/d-day/pisot-search/blob/docs/t14-t15-multinode-plan/docs/T14_T15_MULTINODE_PLAN.md), which is also unmerged.

- **Stage 1a:** 68 cells, 84,991 first coefficients excluded, 4,733 survivors in 57 cells, 6,504,888 certificates checked, none failed.
- **Stage 1b:** 20 whole windows split over four nodes, 2,092,309 certificates checked, none failed, 1,526 root survivor entries left.
- **Stage 2:** the shard files exist; the plan still calls the stage a proposal.
- **Open before anything counts:** the claims built with `collect.py`, and a review of PR #247 by someone other than its author.

### 1. Root-coordinate certificates, blocks cut down but not closed

![Partly closed blocks](images/exclusions/rc-partial.png)

### 2. Rust certificate search

![Rust search, one extra first coefficient](images/exclusions/rust-extra.png)

### 3. Sweep stage 1a

![Sweep stage 1a](images/exclusions/sweep-1a.png)

### 4. Sweep stage 1b

![Sweep stage 1b](images/exclusions/sweep-1b.png)

### 5. Sweep stage 2

![Sweep stage 2](images/exclusions/sweep-2.png)

Stage 2's squares are the same as stage 1b's, so the picture shows stage 1b's marks there.

## Cuts inside the search tree

These prune nodes of the enumeration, or settle survivors, so they remove no whole block and have no square of their own.\
The explorer outlines the squares a cut acts on, one cut at a time.\
"Acts on" is what the repository's documents say, not something measured here.

| # | Date | Cut | Review | On | Acts on |
|---|---|---|---|---|---|
| 1 | 2026-12-19 | Energy-LP, Toeplitz and tail-penalty bounds | `Not reviewed` | yes | every square |
| 2 | 2026-12-19 | Leaf test with a discriminant | `Gap found` | yes | every square |
| 3 | 2026-12-19 | ASTRA mass-moment prefix prune | `Reviewed, no gap found` | yes | `L` ≥ 7 |
| 4 | 2026-12-20 | ASTRA endpoint-first cut and parity rule | `Not reviewed` | yes | case `B1` |
| 5 | 2026-12-20 | ASTRA endpoint-dual cut | `Reviewed, no gap found` | yes | case `B1` |
| 6 | 2026-12-20 | MUSE Φ₃ forced `Q(1) = 0` | `Gap found` | yes | case `B1` |
| 7 | 2026-12-20 | Integer-lattice tail | `Reviewed, no gap found` | yes | every square |
| 8 | 2026-12-19 | ASTRA exact verifier (settles survivors) | `Reviewed, no gap found` | yes | every square |
| 9 | 2026-12-22 | Direct test of the polynomials ASTRA's walk leaves (settles survivors) | `Not reviewed` | yes | every square |
| 10 | 2026-12-22 | Cube-pair cut | `Off` | no | case `B1`, `t` = 13–17, `L` = 4–7 |
| 11 | 2026-12-21 | Double-precision tail-penalty path | `Off` | no | not recorded |
| 12 | 2026-12-21 | ASTRA integer walk (opt-in) | `Off` | no | not recorded |
| 13 | 2026-12-20 | Class-level pruning proposals | `Off` | no | nothing was built |
| 14 | 2026-12-23 | Exact leaf test from the root-coordinate certificates | `Off` | no | survivors of `t` = 9–13 |

Two gaps are still open.\
Row 2 (item A.12): `t` = 13 is measured, not proved, and no `t` ≥ 14 result exists to rerun.\
Row 6 (item A.7): 98 slices were forced without proof; 25 were rerun and 73 are open.

Three pictures cover the distinct footprints.\
Rows 1, 2, 7, 8 and 9 act on every square, so they need none.

### Case `B1` (rows 4, 5 and 6)

![Case B1 cuts](images/exclusions/cut-b1.png)

### `L` ≥ 7 (row 3)

![L at least 7](images/exclusions/cut-l7.png)

### Cube-pair cut (row 10)

![Cube-pair cut](images/exclusions/cut-cube-pair.png)

### Exact leaf test (row 14)

![Exact leaf test, t 9 to 13](images/exclusions/cut-leaf-t9-13.png)

## Keeping it current

The data is read from the repository, not typed in.\
`worker.py`, `caps_check_run.txt`, `summary.json` and `sweep_snapshot.json` supply every threshold and cell.\
The dates, authors and review states live in `analysis/exclusion_library/entries.py`.

To add an entry:

1. Add it to `EVENTS`, `PROGRESS` or `CUTS` in `entries.py`, and a source for its cells in `build()`.
2. Run `python3 analysis/exclusion_library/build_library.py`.
3. Run `python3 analysis/test_exclusion_library.py`.

The test fails if the page, the JSON or the dashboard's cap table drift apart.\
To refresh the sweep squares after a branch moves, run `python3 analysis/exclusion_library/snapshot_sweeps.py`.

To redo a picture, open the page with `#shot=1&ev=ID` (or `#shot=1&step=12&cut=ID`) and capture it.\
`shot=1` keeps only the map and a caption.

## Not in the library

These are not on the map, on purpose.

- **Results kept on nodes:** the sweep's certificates are not in the repository, so only the branch shard files and the plan's figures are used.
- **Review status of the sweep code:** PR #247 is unmerged and not yet reviewed by someone other than its author.
- **Older ASTRA notes:** `docs/ASTRA*.md` are pinned historical files, so their pictures live here and not in them.
