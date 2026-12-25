# Exclusion library

This page catalogues every whole-cell exclusion, active work-in-progress sweep, and in-tree cut across the trace −2 search grid.\
An exclusion is a proof or claim that a search block contains no trace −2 Pisot polynomial so workers need not search it.

The interactive explorer is [`docs/exclusion_library.html`](exclusion_library.html) (linked from the dashboard header as `Exclusions ↗` and above the heat map as `Exclusion explorer ↗`, or openable locally in any browser).

## Terms

These map words appear across the tables and legends below.

| Term | Meaning |
| :--- | :--- |
| Cell / square | One `(t, L)` cell contains 4 squares: `A0` and `A1` on top, `B0` and `B1` below (`t=8..17`, `L=2..15` = 140 cells / 560 squares). |
| Whole-cell ✕ | Drawn over a cell whose four squares are all excluded, framed in the cell's weakest status colour. |
| Work in progress | Certificates or sweeps aimed at a block that do not count as exclusions until checked claims exist. |
| Tree cut | Prune or survivor filter operating inside `enum_q` / verification without closing a whole square. |

## The map, from blank to today

The explorer strips live search progress from the dashboard heat map and layers three mark types over the grid.

| Mark | Kind | Meaning |
| :--- | :--- | :--- |
| Solid colour | Exclusion | Block skipped (or proposed to skip); colour indicates review strength. |
| Stripes or dots | Work in progress | Ongoing work that has not yet closed the block with checked claims. |
| Count or lit squares | Tree cut | Separate view showing how many cuts act on each square or highlighting one cut. |

Start (nothing excluded):

![The map before any entry](images/exclusion_library_blank.png)

Today (all 11 map entries):

![The map with every exclusion and every piece of work in progress](images/exclusion_library_full.png)

## What the colours mean

Statuses come directly from [`docs/FABLE_REVIEW.md`](FABLE_REVIEW.md) (or the entry's own README for root-coordinate certificates and sweeps).\
When multiple exclusions cover one square, the stronger status wins.

| Colour | Status | Meaning |
| :--- | :--- | :--- |
| Blue | `Certified, reviewed once` | Exact certificates checked by one reviewer with no gap found. |
| Amber | `Certified, not reviewed` | Exact certificates checked only by their author. |
| Purple | `Proposed` | Certificates exist, but workers do not skip these blocks. |
| Orange | `Claimed, unproven` | Cap used without a repository proof. |
| Grey | `Outside the search` | Beyond the search's defined degree limit (`d > 37`). |

## Every exclusion, oldest first

`New squares` counts squares on the `t=8..17, L=2..15` map not covered by any earlier row.\
The interactive page also lists each row's author, commits, check command, and review history; pictures below ring each row's newly added squares (row 2 has no picture because `L = 1` lies left of the map).

| # | Date | Exclusion | Status | Workers skip | New squares | Where it lives |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `2026-12-19` | Degrees above 37 are not searched | `Outside the search` | Yes | 14 | `degree_d > d_max` in `worker.py` |
| 2 | `2026-12-19` | `L = 1` needs no search | `Certified, reviewed once` | Yes | 0 (`L=1` off map) | `range(2, 61)` in `worker.py` |
| 3 | `2026-12-19` | Claimed `L` caps by degree | `Claimed, unproven` | Yes | 164 | `CLAIMED` in `worker.py` |
| 4 | `2026-12-20` | ASTRA whole-branch caps, `t=12..17` (`PR #7`) | `Certified, reviewed once` | Yes | 78 | `ASTRA_EXCL_L` in `worker.py` |
| 5 | `2026-12-22` | 81 certificates for `t=2..11` (`PR #117`) | `Certified, not reviewed` | No | 50 | `analysis/astra/caps_low_witnesses.json` |
| 6 | `2026-12-22` | Root-bound caps, `t=14..17` (`PR #146`) | `Certified, not reviewed` | Yes | 15 | `ROOT_EXCL_L` in `worker.py` |
| 7 | `2026-12-23` | Root-coordinate certificates, `t=14..17` (`PR #184`) | `Proposed` | No | 19 | `analysis/root_coordinate_cuts/certs/summary.json` |

### 1. Degrees above 37 are not searched

![Degrees above 37](images/exclusions/range-d37.png)

### 3. Claimed `L` caps by degree

![Claimed caps](images/exclusions/claimed-caps.png)

### 4. ASTRA's whole-branch caps

![ASTRA's caps](images/exclusions/astra-pr7.png)

### 5. 81 certificates for `t = 2..11`

![Certificates for the low rows](images/exclusions/low-t-certs.png)

### 6. Root-bound caps

![Root-bound caps](images/exclusions/root-caps.png)

### 7. Root-coordinate certificates

![Root-coordinate certificates](images/exclusions/root-coord.png)

## What stands today

Counts across all 560 squares (140 cells), assigning each square to its strongest covering status.

| Status | Squares | Whole cells (✕) |
| :--- | :--- | :--- |
| `Certified, reviewed once` | 137 | 30 |
| `Certified, not reviewed` | 170 | 40 |
| `Proposed` | 19 | 4 |
| `Claimed, unproven` | 0 | 0 |
| `Outside the search` | 14 | 6 |
| **All** | **340** | **80** |

| Notable observation | Detail |
| :--- | :--- |
| Zero squares rely on unproven caps alone | Rows 4 and 5 back every square of row 3, though `worker.py` still reads `CLAIMED` for `t <= 11`. |
| Overlap at `17\|A1\|11` | Degree 38 lies outside the search (`d <= 37`), so it counts under `Outside the search`, keeping `Proposed` at 19 squares (matching the dashboard overlay). |
| Row 5 exceeds old caps | At `t=8..11`, the 81 certificates begin at lower `L` than `CLAIMED`, meaning intermediate blocks were searched unnecessarily. |

## Work in progress

None of these four items counts as an exclusion yet: each requires claims built from certificates and accepted by an exact checker.\
The Rust certificate search (`PR #189`, default since `PR #212`) is omitted because it speeds up existing closures rather than adding new ones.

| # | Date | Work | Status | Squares |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `2026-12-23` | Root-coordinate certificates: blocks cut down but not closed | `Partly closed` | 39 |
| 2 | `2026-12-24` | Sweep stage 1a: nearly closed squares and level 2 at `t=14` | `Ran and checked, no claim yet` | 22 |
| 3 | `2026-12-24` | Sweep stage 1b: `t=15`, `L=2..6`, whole window | `Ran and checked, no claim yet` | 20 |
| 4 | `2026-12-24` | Sweep stage 2: larger polynomial sets on `t=15` survivors | `Prepared, not run` | 20 |

Sweep stages live on unmerged run branches (`runs/sweep-stage1a`, `runs/sweep-stage1b`, `runs/sweep-stage2`), snapshotted in `analysis/exclusion_library/sweep_snapshot.json`; counts come from unmerged [`T14_T15_MULTINODE_PLAN.md`](https://github.com/d-day/pisot-search/blob/docs/t14-t15-multinode-plan/docs/T14_T15_MULTINODE_PLAN.md).

| Sweep item | Status & figures |
| :--- | :--- |
| Stage 1a | 68 cells, 84,991 excluded (no unit given in plan), 4,733 survivors in 57 cells, 6,504,888 certs checked (0 failed); 2 jobs undecided (cells `006`, `008`). |
| Stage 1b | 20 whole windows across 4 nodes, 2,092,309 certs checked (0 failed), 1,526 root survivor entries left. |
| Stage 2 | Shard files re-cut into 3 shards on `2026-12-24`; still a proposal. |
| Blockers before counting | Claims (`collect.py` / open `PR #258` `claims.py`), independent review of `PR #247`, and unchecked claim for flagged cell `t=14 A0 L=7 A_1=46` (1 leaf/class in `0.0 s`). |

### 1. Root-coordinate certificates, partly closed

![Partly closed blocks](images/exclusions/rc-partial.png)

### 2. Sweep stage 1a

![Sweep stage 1a](images/exclusions/sweep-1a.png)

### 3. Sweep stage 1b

![Sweep stage 1b](images/exclusions/sweep-1b.png)

### 4. Sweep stage 2

Stage 2 targets the same squares as stage 1b, so the map shows stage 1b's marks.

![Sweep stage 2](images/exclusions/sweep-2.png)

## Cuts inside the search tree

These 19 cuts prune search nodes or settle survivors without removing whole squares (`Acts on` reflects repo docs, not fresh measurements).

`Not on the review list` marks a gap in [`docs/FABLE_REVIEW.md`](FABLE_REVIEW.md), not a defect.\
Open review gaps remain on row 2 (`A.12`: `t=13` measured not proved, no `t >= 14` results to rerun) and row 6 (`A.7`: 98 forced, 25 rerun, 73 open).

| # | Date | Cut | Review | On | Acts on |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `2026-12-19` | Energy-LP, Toeplitz and tail-penalty bounds | `Not reviewed` | Yes | Every square |
| 2 | `2026-12-19` | Leaf test with a discriminant | `Gap found` | Yes | Every square |
| 3 | `2026-12-19` | ASTRA mass-moment prefix prune | `Reviewed, no gap found` | Yes | `L >= 7` |
| 4 | `2026-12-20` | ASTRA endpoint-first cut and parity rule | `Not reviewed` | Yes | Case `B1` |
| 5 | `2026-12-20` | ASTRA endpoint-dual cut | `Reviewed, no gap found` | Yes | Case `B1` |
| 6 | `2026-12-20` | MUSE Φ₃ forced `Q(1) = 0` | `Gap found` | Yes | Case `B1` |
| 7 | `2026-12-20` | Integer-lattice tail | `Reviewed, no gap found` | Yes | Every square |
| 8 | `2026-12-19` | Older exact prunes inside enumeration | `Not on the review list` | Yes | Every square |
| 9 | `2026-12-20` | Leaf factored AM-GM test | `Not on the review list` | Yes | Every square |
| 10 | `2026-12-20` | Mod-2 parity rule for case `B`, delta `0` | `Not on the review list` | Yes | Case `B0` |
| 11 | `2026-12-19` | ASTRA exact verifier (settles survivors) | `Reviewed, no gap found` | Yes | Every square |
| 12 | `2026-12-22` | Direct test of polynomials left by ASTRA's walk | `Not reviewed` | Yes | Every square |
| 13 | `2026-12-19` | Stage-2 whole-polynomial and factored AM-GM filters | `Not on the review list` | Yes | Every square |
| 14 | `2026-12-19` | LLL certifier for survivors | `Not on the review list` | Yes | Every square |
| 15 | `2026-12-22` | Cube-pair cut | `Off` | No | Case `B1`, `t=13..17`, `L=4..7` |
| 16 | `2026-12-21` | Double-precision tail-penalty path | `Off` | No | Not recorded |
| 17 | `2026-12-21` | ASTRA integer walk (opt-in) | `Off` | No | Not recorded |
| 18 | `2026-12-20` | Class-level pruning proposals | `Off` | No | Nothing built |
| 19 | `2026-12-23` | Exact leaf test from root-coordinate certificates | `Off` | No | Survivors of `t=9..13` |

### Cut count per square (partial-map active cuts: rows 3, 4, 5, 6, 10)

Case `B1` at `L >= 7` carries four active cuts (highest); `A0` and `A1` below `L = 7` carry none.

![How many cuts act on each square](images/exclusions/cut-count.png)

### Case `B1` (rows 4, 5, 6)

![Case B1 cuts](images/exclusions/cut-b1.png)

### `L >= 7` (row 3)

![L at least 7](images/exclusions/cut-l7.png)

### Cube-pair cut (row 15)

![Cube-pair cut](images/exclusions/cut-cube-pair.png)

### Exact leaf test (row 19)

![Exact leaf test, t 9 to 13](images/exclusions/cut-leaf-t9-13.png)

## Keeping it current

Thresholds and cells are generated from `worker.py`, `caps_check_run.txt`, `summary.json`, and `sweep_snapshot.json`, while metadata lives in `analysis/exclusion_library/entries.py`.

1. **Edit metadata:** add the entry to `EVENTS`, `PROGRESS`, or `CUTS` in `analysis/exclusion_library/entries.py` and wire its cell source in `build()`.
2. **Rebuild assets:** run `python3 analysis/exclusion_library/build_library.py` (refresh sweep snapshots with `python3 analysis/exclusion_library/snapshot_sweeps.py`).
3. **Verify parity:** run `python3 analysis/test_exclusion_library.py` (fails if HTML, JSON, or dashboard caps drift).
4. **Capture screenshots:** open `docs/exclusion_library.html#shot=1&ev=ID` (or `#shot=1&step=11&cut=ID`, where `cut` is an ID, `count`, or `all`) for clean map-only shots.

## Not in the library

These items are intentionally excluded from the map.

| Omitted item | Reason |
| :--- | :--- |
| On-node sweep certificates | Not committed in git; only branch shard files and plan numbers are tracked. |
| Sweep code review status | `PR #247` is unmerged and unreviewed by an independent reviewer. |
| Older `docs/ASTRA*.md` notes | Pinned historical files; their maps live here instead. |
| Certified searched rows (`docs/certified_rows.json`, `t <= 13`) | Search results already shown on the dashboard, not pre-search exclusions. |
| Non-unit branch (`\|c0\| >= 2`) | `branch_b.py` / `subagent3_nonunit.py` bounds are marked `NOT VERIFIED (no certificate)` in `muse-resume/handoff_verify2/nonunit/REPORT.md` §A. |
| Negative-trace `d <= 15` proof | Degree result ([`README.md`](../README.md)), not a block of this grid. |
| Unused cap tables | `WEAKER`, `large` mode in `worker.py`, and `PISOT_EXCLUSIONS` test overrides. |
| Trace −3 piggyback ([`PR #60`](https://github.com/d-day/pisot-search/pull/60)) | Open proposal for a different trace. |
| Rust certificate search | Engine optimization, not a new exclusion. |
