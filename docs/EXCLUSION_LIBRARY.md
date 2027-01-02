# Exclusion library

This page lists every time the project produced an exclusion.\
It also lists the work aimed at more, and the cuts inside the search tree.\
All three are shown on the dashboard's coverage map, and every entry has its own small map of the grid in the explorer.

An exclusion is a proof, or a claim, that a block of the search holds no Pisot polynomial of trace −2.\
The search then need not look there.

The interactive version is [exclusion_library.html](exclusion_library.html), the "exclusion explorer".\
The dashboard links to it via `Exclusion explorer ↗` at the top right of the heat map.\
For the full audit including proposed cuts, dead ends and certified coverage, see [CUTS_AUDIT.md](CUTS_AUDIT.md).

## The map, from blank to today

The map is the dashboard's heat map with the search results taken away.\
One cell is a half-degree `t` and a leading coefficient `L`.\
Its four squares are the cases `A0` and `A1` on top, `B0` and `B1` below.

The explorer has three kinds of mark on one map, and one optional layer.

| Mark | Kind | Meaning |
|---|---|---|
| solid colour | exclusion | A block that no search need visit; the colour is how well supported it is |
| stripes or dots | work in progress | Work aimed at a block that has not closed it |
| count or lit squares | tree cut | A separate view: how many cuts act on each square, or where one cut acts; the exclusions give way to it |

A ✕ marks a cell whose four squares are all excluded, drawn in a frame of its weakest colour.

The optional layer is the certified rows: green squares for the rows `t` = 2–13 that the search finished and certified.\
It is a search result, not an exclusion, so it is off until you tick `show certified rows`.\
A second setting puts it `under the exclusions` (the default) or `over the exclusions`.

Start (nothing excluded):

![The map before any entry](images/exclusion_library_blank.png)

Today (every map entry):

![The map with every exclusion and every piece of work in progress](images/exclusion_library_full.png)

### Certified rows, optional

The rows come from [certified_rows.json](certified_rows.json), written by `cluster/certify_rows.py`.\
Under the exclusions, green shows only the squares that no exclusion covers, which are the squares the search actually ran.\
Over the exclusions, green paints the whole row.

Two squares are dotted: `B1` at `L` = 7 and 8 in row `t` = 13.\
The file says they were searched before the `PR #128` fix and not yet run again.

Under the exclusions (123 squares are green):

![Certified rows under the exclusions](images/exclusion_library_cert_under.png)

Over the exclusions (336 squares are green):

![Certified rows over the exclusions](images/exclusion_library_cert_over.png)

To open the page this way, use `#cert=under` or `#cert=over`.\
The layer is hidden while a tree cut is shown, because that view hides every other layer too.

## What the colours mean

Each colour is a status the repository already records for the entry.\
It comes from [FABLE_REVIEW.md](FABLE_REVIEW.md) where that has an item, and from the entry's own README otherwise (the root-coordinate certificates and the sweeps).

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
| 2 | 2026-12-19 | one-and-done: `L = 1` needs no search | `Certified, reviewed once` | yes | 0 (column outside the map) | `range(2, 61)` in `worker.py` |
| 3 | 2026-12-19 | no-fly-zone: Claimed `L` caps by degree | `Claimed, unproven` | yes | 164 | `CLAIMED` in `worker.py` |
| 4 | 2026-12-20 | no-fly-zone: ASTRA's whole-branch caps, `t` = 12–17 (PR #7) | `Certified, reviewed once` | yes | 78 | `ASTRA_EXCL_L` in `worker.py` |
| 5 | 2026-12-22 | 81 certificates for `t` = 2–11 (PR #117) | `Certified, not reviewed` | no | 50 | `analysis/astra/caps_low_witnesses.json` |
| 6 | 2026-12-22 | no-fly-zone: Root-bound caps, `t` = 14–17 (PR #146) | `Certified, reviewed once` | yes | 15 | `ROOT_EXCL_L` in `worker.py` |
| 7 | 2026-12-23 | Root-coordinate certificates, `t` = 14–17 (PR #184) | `Proposed` | no | 20 | `analysis/root_coordinate_cuts/certs/summary.json` |
| 8 | 2026-12-31 | cellblock: root-coordinate closures, `t` = 14–15 | `Certified, reviewed once` | yes | 0 | `COORD_EXCL_L` in `worker.py` |

The page gives each row's author, its commits, its check command and its review history.\
Each row has a small map on its card, with the squares it added ringed, and a picture below.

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

Row 2 has no picture here: its column, `L = 1`, is left of the map.\
Its card in the explorer draws that column beside the map, so it has a picture of the grid too.

## What stands today

This is the final map counted by status, 560 squares in 140 cells.\
A square counts under the strongest exclusion that covers it.

| Status | Squares | Whole cells (✕) |
|---|---|---|
| `Certified, reviewed once` | 166 | 36 |
| `Certified, not reviewed` | 155 | 38 |
| `Proposed` | 6 | 1 |
| `Claimed, unproven` | 0 | 0 |
| `Outside the search` | 14 | 6 |
| All | 341 | 81 |

Four things stand out.

- **No square rests on the unproven caps alone.**\
  Rows 4 and 5 back every square that row 3 covers, but workers still read row 3 for `t` ≤ 11.
- **One square is outside the search and proposed at once.**\
  The root-coordinate run covers `17|A1|11`, which is degree 38, above the search's limit of 37.\
  The map counts it as `Outside the search`, so the proposed row stays at the 20 squares the dashboard outlines.
- **Row 6 gained a reviewer.**\
  ASTRA replayed all 140 certificates and found no gap (item `A.13`, 2026-12-26), so its 15 squares moved from amber to blue.
- **Row 5 proves more than the search skips.**\
  At `t` = 8–11 the certificates start at a lower `L` than the old caps, so the blocks between were searched without need.

## Work in progress

Work aimed at excluding more blocks.\
None of it has produced an exclusion: a block counts only once a claim built from the certificates has been accepted by a checker.

| # | Date | Work | Status | Squares |
|---|---|---|---|---|
| 1 | 2026-12-23 | Root-coordinate certificates: blocks cut down but not closed | `Partly closed` | 39 |
| 2 | 2026-12-24 | Sweep stage 1a: nearly closed squares and level 2 at `t` = 14 | `Ran and checked, no claim yet` | 22 |
| 3 | 2026-12-24 | Sweep stage 1b: `t` = 15, `L` = 2–6, whole window | `Ran and checked, no claim yet` | 20 |
| 4 | 2026-12-24 | Sweep stage 2 / 2b: larger polynomial sets on the `t` = 15 survivors | `Ran and checked, no claim yet` | 20 |

The Rust certificate search (`PR #189`, the default engine since `PR #212`; sweep suite merged in `PR #247`) is not a row here: it closes the same branches as the Python search in fewer levels and excludes nothing new.

The sweep stages live on branches that are never merged (`runs/sweep-stage1a`, `runs/sweep-stage1b`, `runs/sweep-stage2`, `runs/sweep-stage2b`).\
`analysis/exclusion_library/sweep_snapshot.json` records the squares their shard files name, with each branch tip and file hash.\
The figures below come from [T14_T15_MULTINODE_PLAN.md](T14_T15_MULTINODE_PLAN.md) and [ASTRA_REVIEW_ROOT_COORDINATE_CUTS.md](ASTRA_REVIEW_ROOT_COORDINATE_CUTS.md), both merged on `main`.

- **Stage 1a:** `68` cells, `84,991` excluded, `4,733` survivors in `57` cells, `6,504,888` certificates checked, none failed.\
  Two jobs decided nothing (cells `006` and `008`).
- **Stage 1b:** `20` whole windows split over four nodes, `2,092,309` certificates checked, none failed, `1,526` root survivor entries left.\
  `claims-stage1b-1` passed (`255` claims, `0` uncovered).
- **Stage 2 / 2b:** stage `2` finished `35` of `96` cells (`~11.6%` yield: `62` of `536` retried survivors closed); stage `2b` passed `2b-2` while `2b-1` and `2b-3` stopped (`~27` cells unsearched).\
  About `36 GB` sit in S3, and `claims-stage2-1` was stopped.
- **Claims checks:** `claims-t14-2` passed (`974` claims, `12,170,024` certs, `0` failed) with `--first-wins`.\
  Stricter `claims-t14-5`, `claims-t14-6` and `claims-t14-7` ended `INCOMPLETE` (exit `3`/`4`).\
  `claims-t14-8` (2026-12-28, after `PR #625` taught the checker the mirror images) passed: `1,296` claims at `t` = 14 and 15, `12,170,024` certs, `0` failed, `0` uncovered.\
  It says which claims the checker accepted, not that a new window is closed.
- **Open blockers:** `PR #258` (`claims.py`) merged on 2026-12-26.\
  ASTRA has since reviewed the mathematics and Gemini Neon the Rust checkers (`PR #872`), as the [Step 0 page](reviews/STEP0_root_coordinate_signoff.md) records.
- **One cell the plan flags:** `t = 14`, `A0`, `L = 7`, `A_1 = 46` was excluded with one leaf per class in `0.0` seconds.\
  `claims-t14-2` covers it, and a reviewer should still inspect it.

### 1. Root-coordinate certificates, blocks cut down but not closed

![Partly closed blocks](images/exclusions/rc-partial.png)

### 2. Sweep stage 1a

![Sweep stage 1a](images/exclusions/sweep-1a.png)

### 3. Sweep stage 1b

![Sweep stage 1b](images/exclusions/sweep-1b.png)

### 4. Sweep stage 2

![Sweep stage 2](images/exclusions/sweep-2.png)

Stage 2's squares are the same as stage 1b's, so the picture shows stage 1b's marks there.

## Cuts inside the search tree

These prune nodes of the enumeration, or settle survivors, so they remove no whole block and have no square of their own.

Every cut has a small map on its card in the explorer: lit where it acts, lit all over when it acts on every square, dark when the repository records no footprint.\
The cuts that act on part of the map can also be shown on the big map: the explorer counts how many act on each square, or lights one cut's squares.\
"Acts on" is what the repository's documents say, not something measured here.

| # | Date | Cut | Review | On | Acts on |
|---|---|---|---|---|---|
| 1 | 2026-12-19 | elbowroom: Energy-LP, Toeplitz and tail-penalty bounds | `Reviewed by the author's own model` | yes | every square |
| 2 | 2026-12-19 | last-look: Leaf test with a discriminant | `Gap found` | yes | every square |
| 3 | 2026-12-19 | weigh-in: ASTRA mass-moment prefix prune | `Reviewed, no gap found` | yes | `L` ≥ 7 |
| 4 | 2026-12-20 | bookends: ASTRA endpoint-first cut and parity rule | `Reviewed, no gap found` | yes | case `B1` |
| 5 | 2026-12-20 | bookends: ASTRA endpoint-dual cut | `Reviewed, no gap found` | yes | case `B1` |
| 6 | 2026-12-20 | bookends: MUSE Φ₃ forced `Q(1) = 0` | `Gap found` | yes | case `B1` |
| 7 | 2026-12-20 | elbowroom: Integer-lattice tail | `Reviewed, no gap found` | yes | every square |
| 8 | 2026-12-19 | backbone: Older exact prunes inside the enumeration | `Reviewed, no gap found` | yes | every square |
| 9 | 2026-12-20 | last-look: Leaf factored AM-GM test | `Not reviewed` | yes | every square |
| 10 | 2026-12-20 | bookends: Mod-2 parity rule for case `B`, delta `0` | `Not reviewed` | yes | case `B0` |
| 11 | 2026-12-19 | twin-pair: Shared `A1B0` tree rule | `Not reviewed` | yes | cases `A1`, `B0` |
| 12 | 2026-12-22 | Cube-pair cut | `Reviewed, no gap found` | yes | case `B1`, `t` = 13–17, `L` = 4–7 |
| 13 | 2026-12-21 | elbowroom: Double-precision tail-penalty path | `Reviewed, no gap found` | yes | every square |
| 14 | 2026-12-19 | deadlift: ASTRA exact verifier (settles survivors) | `Reviewed, no gap found` | yes | every square |
| 15 | 2026-12-22 | bordercontrol: Direct test of the polynomials ASTRA's walk leaves (settles survivors) | `Reviewed by the author's own model` | yes | every square |
| 16 | 2026-12-19 | bouncer: Stage-2 whole-polynomial and factored AM-GM filters (settle survivors) | [Version 9 review](reviews/bouncer_A18_v9.md) | yes | every square |
| 17 | 2026-12-19 | shrinkwrap: LLL certifier for survivors (settles survivors) | `Not reviewed` | yes | every square |
| 18 | 2026-12-21 | ASTRA integer walk (opt-in) | `Off` | no | not recorded |
| 19 | 2026-12-20 | Class-level pruning proposals | `Off` | no | nothing was built |
| 20 | 2026-12-23 | Extended Case-A walk (`PR #171`, closed) | `Off` | no | case `A`, `t` not recorded |
| 21 | 2026-12-28 | Mirror images in the root-coordinate checker (`PR #625`) | `Reviewed, no gap found` | no | `t` = 14 and 15 |
| 22 | 2026-12-27 | deadlift: Fast Astra walk (`verify_fast.py`) | `Off` | no | every square, if selected |
| 23 | 2026-12-23 | Exact leaf test from the root-coordinate certificates | `Off` | no | survivors of `t` = 9–13 |

Every active production cut is tracked in [FABLE_REVIEW.md](FABLE_REVIEW.md) (items `A.2`–`A.19`, and the cube-pair and tail-penalty rows of section B).\
Rows 12 and 13 became defaults at `ENUM_Q_VERSION = 2` (`PR #643`, 2026-12-28), after Claude Opus 5.5 reviewed them.\
Rows 1 and 15 were reviewed by Fable, the model that wrote them, so the explorer marks them `Reviewed by the author's own model`.

Two gaps found by reviews are still open.\
Row 2 (item A.12): `t` = 13 is measured, not proved, and no `t` ≥ 14 result exists to rerun.\
Row 6 (item A.7): 98 slices were forced without proof; 25 were rerun and 73 are open.

### How many cuts act on each square

This counts the cuts that are on in the proof search and act on part of the map: rows 3, 4, 5, 6, 10, 11 and 12.\
Case `B1` at `L` = 7 and `t` = 13–17 has five, the most; case `A0` below `L` = 7 has none.

![How many cuts act on each square](images/exclusions/cut-count.png)

### Case `B1` (rows 4, 5 and 6)

![Case B1 cuts](images/exclusions/cut-b1.png)

### `L` ≥ 7 (row 3)

![L at least 7](images/exclusions/cut-l7.png)

### Cube-pair cut (row 12)

![Cube-pair cut](images/exclusions/cut-cube-pair.png)

### Exact leaf test (row 23)

![Exact leaf test, t 9 to 13](images/exclusions/cut-leaf-t9-13.png)

### Extended Case-A walk (row 20)

![Extended Case-A walk](images/exclusions/cut-case-a-walk.png)

### Mirror images in the checker (row 21)

![Mirror images in the root-coordinate checker](images/exclusions/cut-mirror-pairs.png)

The cuts that act on every square, and the two with no recorded footprint (rows 18 and 19), have no picture here.\
Their cards in the explorer carry a small map: lit all over for the first, dark for the second.

## Keeping it current

The data is read from the repository, not typed in.\
`worker.py`, `caps_check_run.txt`, `summary.json` and `sweep_snapshot.json` supply every threshold and cell.\
The dates, authors and review states live in `analysis/exclusion_library/entries.py`.

To add an entry:

1. Add it to `EVENTS`, `PROGRESS` or `CUTS` in `entries.py`, and a source for its cells in `build()`.
   Give it `review_items`: the items of [FABLE_REVIEW.md](FABLE_REVIEW.md) it stands for, such as `A.6` or `B.` and a row's name.
2. Run `python3 analysis/exclusion_library/build_library.py`.
3. Run `python3 analysis/test_exclusion_library.py`.

The same build also writes the visual introduction, `docs/intro.html` ([DASHBOARD.md](DASHBOARD.md), "Intro page").\
The test fails if the page, the JSON or the dashboard's cap table drift apart.\
It also fails when an item of section A or a row of section B of `FABLE_REVIEW.md` is in no entry and not in `LEFT_OUT`, and when a card has no map of the grid (it opens the page in a browser).\
To refresh the sweep squares after a branch moves or is re-cut, run `python3 analysis/exclusion_library/snapshot_sweeps.py`; it reads the shard files each branch has.

To redo a picture, open the page with `#shot=1&ev=ID` (or `#shot=1&step=11&cut=ID`, where `cut` is a cut's id, `count` or `all`) and capture it.\
`shot=1` keeps only the map and a caption.

## Not in the library

These are not on the map, on purpose.\
The explorer lists them in its last section, `Left out on purpose` (`LEFT_OUT` in `entries.py`), so that nothing looks forgotten.

- **Results kept on nodes:** the sweep's certificates are not in the repository, so only the branch shard files and the plan's figures are used.
- **Review status of the sweep code:** `PR #247` and `PR #258` (`claims.py`) are merged; the reviews of the derivation and the checkers are on the [Step 0 page](reviews/STEP0_root_coordinate_signoff.md).
- **Older ASTRA notes:** `docs/ASTRA*.md` are pinned historical files, so their pictures live here and not in them.
- **The non-unit branch** (|c0| ≥ 2): `branch_b.py` and `subagent3_nonunit.py`.\
  Its c0 bounds are marked "NOT VERIFIED (no certificate)" in `muse-resume/handoff_verify2/nonunit/REPORT.md`, section A.
- **The negative-trace result for degree up to 15:** [README.md](../README.md) states that no negative-trace Pisot number has degree ≤ 15.\
  It overlaps the optional `t` = 2–7 rows, but it is a result about degrees, not a block of this search.
- **Cap tables nothing uses for proof:** `WEAKER` and the `large` mode in `worker.py`, and the `PISOT_EXCLUSIONS` override used for only-cells test runs.
- **Trace −3 piggyback** (closed [PR #60](https://github.com/d-day/pisot-search/pull/60), issue [#296](https://github.com/d-day/pisot-search/issues/296)): a proposal about a different trace.
- **The Rust certificate search:** an engine, not an exclusion; see the note under work in progress.
- **Dead ends:** [CUTS_AUDIT.md](CUTS_AUDIT.md) section 5 lists ideas that failed; they cut nothing and have no footprint.
- **Proposals nobody has built:** [CUTS_AUDIT.md](CUTS_AUDIT.md) section 4 (a level-3 cut, the congruence lattice, soft cyclotomic charges and others) has no code, so nothing to draw.
