# Exclusion library

This page lists every time the project produced an exclusion, and shows them on the dashboard's coverage map.\
An exclusion is a proof, or a claim, that a block of the search holds no Pisot polynomial of trace −2.\
The search then need not look there.\
The interactive version is [exclusion_library.html](exclusion_library.html).\
Open it from a checkout in any browser.

## The map, from blank to today

The map is the dashboard's heat map with the search results taken away.\
One cell is a half-degree `t` and a leading coefficient `L`.\
Its four squares are the cases `A0` and `A1` on top, `B0` and `B1` below.

Colour says how well supported the exclusion is.\
A ✕ marks a cell whose four squares are all excluded, drawn in a frame of its weakest colour.

Start (nothing excluded):

![The map before any exclusion](images/exclusion_library_blank.png)

Today (all seven events):

![The map with every exclusion](images/exclusion_library_full.png)

One event on the map (the root-bound caps): its new squares are ringed and the rest fade.

![The 15 squares the root-bound caps added](images/exclusion_library_root_caps.png)

## What the colours mean

Each colour is a status the repository already gives the exclusion in [FABLE_REVIEW.md](FABLE_REVIEW.md).\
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

The page gives each row's author, its commits, its check command and its review history.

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

## Keeping it current

The data is read from the repository, not typed in.\
`worker.py`, `caps_check_run.txt` and `summary.json` supply every threshold and cell.\
The dates, authors and review states live in `EVENTS` in `analysis/exclusion_library/build_library.py`.

To add an exclusion:

1. Add an entry to `EVENTS`, and a source for its cells in `build()`.
2. Run `python3 analysis/exclusion_library/build_library.py`.
3. Run `python3 analysis/test_exclusion_library.py`.

The test fails if the page, the JSON or the dashboard's cap table drift apart.

## Not in the library yet

These are not exclusions yet, so the map leaves them out.

- **Rust certificate search:** it closes some blocks the Python search leaves open (`rust/certsearch/README.md`, open point 1).\
  None of them is in a table.
- **Sweep runs** (`runs/sweep-*` branches, unmerged): stage 1b's 20 whole-window cells at `t` = 15 passed their checks, but no claim from them is merged.
- **Cuts inside the search tree** (`CUTS_AND_EXCLUSIONS.md`): they prune nodes, not blocks, so they have no square.
