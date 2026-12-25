# Root-coordinate certificates for the trace −2 search (`t = 14` to `17`)

This folder holds a new certificate-based cut for the trace −2 search, its exact checker, and node results across `t = 14..17`.\
Status: **computed, unreviewed.**

No human and no independent model has reviewed the derivation or checker.\
No production search code, cap table, or verifier was modified; jobs ran as plain Python outside the fleet queue and do not appear on the live dashboard.

## In plain English

The search works through a huge list of candidate polynomials and must rule each one out.\
A cut rules out whole blocks of candidates at once instead of checking them individually.

### Key notation and terms

| Term | Meaning |
| :--- | :--- |
| `A_1`, `A_2` (with underscore) | First and second coefficients of the polynomial being searched. |
| `A0`, `A1`, `B0`, `B1` (no underscore) | The four search cases (for example, case `A1` has its own `A_1` values). |
| Resultant | A nonzero integer built from two coprime integer polynomials; it cannot be tiny. |
| Certificate | A short list of exact fractions checked line by line by `certify2.py` to rule out a region. |
| Level 1 / Level 2 / Leaf | Cuts on `A_1` (root level), on `(A_1, A_2)` pairs (level 2), or on a known candidate $Q$ (leaf). |

### Overview

| Aspect | Summary |
| :--- | :--- |
| The idea | A real candidate gives two integer polynomials with interleaving roots; over whole regions that forces their resultant too small to be a nonzero integer, proving no candidate exists. |
| Verification | Float search finds candidate multipliers and proves nothing; `certify2.py` rechecks every certificate in exact rationals (~6.8 million checked across 4 nodes, 0 failed). |
| Leaf gain (`t = 9..13`) | 200,956 stored survivors → 2,065 left (97.3× fewer, exact; prior float test left 67,661). |
| Level-2 gain (`t = 14`) | 14×–20× fewer `(A_1, A_2)` pairs at `L = 5, 6`. |
| Root gain (`t = 14`) | Open `A_1` values drop from 301 to 133 (2.26×); 21 more heatmap squares close at `t = 14..17`. |
| Limits | Root-level gain at `t = 14` is below 10×, and 106 of 110 hard survivors remain untouched (see section 5). |
| Review status | Unreviewed; needs an independent model or human, not another instance of the author model. |

![New exclusions on the coverage map, t = 14 to 17](certs/heatmap_new_exclusions.png)

*Gold squares and big ✕: closed here and rechecked exactly.*\
*Hatched: closed by current production caps.*\
*Green with number: reduced, showing remaining branches.*

### Dashboard overlay

The live dashboard outlines quadrants closed here beyond production caps in pink (toggleable in the legend).\
It is visual only: workers ignore it, nothing is skipped, and the certificates remain unreviewed.

`HEAT_ROOT_COORD` in `docs/dashboard.html` lists 19 quadrants (all `A_1` covered and checked, not already excluded by dashboard caps).\
The README count of 21 also includes `t=14 L=7 A0` (1 branch left, closed only with the baseline) and `t=17 A1 L=11` (dashboard already hatches all of `t=17 A1`).

![The dashboard heat map with the quadrants closed by root-coordinate certificates outlined](../../docs/assets/dashboard-root-coordinate-overlay.png)

*Dashboard drawing with no live data (all quadrants pending); pink outlines mark unreviewed root-coordinate closures.*

On the exclusion map ([`docs/EXCLUSION_LIBRARY.md`](../../docs/EXCLUSION_LIBRARY.md)), purple squares mark newly closed blocks and pink stripes mark partially reduced blocks:

![The proposed exclusions, ringed](../../docs/images/exclusions/root-coord.png)

![Blocks cut down but not closed, ringed](../../docs/images/exclusions/rc-partial.png)

### Key links

| Resource | Path |
| :--- | :--- |
| Derivation | [`DERIVATION2.md`](DERIVATION2.md) (every new step marked; §15 lists non-rigorous points). |
| Exact checker | [`certify2.py`](certify2.py) (exact rationals, outward-rounded logs, stdlib only) and [`recheck.py`](recheck.py). |
| Results & tables | [`certs/`](certs/) (claims, tables, logs, [`certs/heatmap_new_exclusions.png`](certs/heatmap_new_exclusions.png)). |
| Node recipes | [`ops/README.md`](ops/README.md) and [`ops/jobs.md`](ops/jobs.md). |

## 1. Result

The goal was a 10×–100× reduction in surviving work at `t = 14`, reported per metric.\
**Largest certified factor: 97.3× on stored leaves** (200,956 → 2,065, exact).

| Metric at `t = 14` | Before (baseline) | After | Factor | Status |
| :--- | :--- | :--- | :--- | :--- |
| Root: open `A_1` over 27 baseline-open cells (`L = 2..8`) | 301 | 133 | 2.26× | Exact |
| Root: open branches `(mask, A_1)`, same cells | 1,146 | 367 | 3.12× | Exact |
| Root: weighted by `t = 13` hours (cells with ledger entry) | 1,294.5 h | 247.4 h (`A_1`); 112.3 h (branches) | 5.2×; 11.5× | Counts exact; within-cell even weighting is a model (§3) |
| Level 2: `(A_1, A_2)` pairs at `L = 8` (where baseline has L2 certs) | 393 | 0 | Closed | Exact (`L = 8` closes at root level in all 4 cases) |
| Level 2: pairs at `L = 6` (all 19 surviving branches) | 3,027 admissible | 153 | 19.8× | Exact (baseline has no L2 here) |
| Level 2: pairs at `L = 5` (70 of 74 surviving branches) | 9,352 admissible | 657 | 14.2× | Exact |
| Level 2: pairs at `L = 4` (11 of 113 branches, stopped sample) | 1,165 admissible | 119 | 9.8× | Exact |
| Leaf: stored survivors of `t = 9..13` | 200,956 (67,661 after baseline float) | 2,065 | 97.3× (32.8× vs float) | Exact |
| Leaf: 110 hard survivors | 110 | 106 | 1.04× | **Float search output** (`certs/gcs-cent1/hard.log`); no exact recheck recorded |

| Metric group | Summary |
| :--- | :--- |
| Level 2 | 19.8× at `L = 6` and 14.2× at `L = 5` (exact); no `(mask, A_1)` branch closes completely; `L = 8` closes at root level. |
| Root | 2.26× (`A_1`) and 3.12× (branches) unweighted; 11.5× weighted relies on even-spread assumption, so **10× is not claimed at root level**. |
| Hard survivors | 110 → 106; practically untouched (see §5 for why). |

### Newly closed squares (`t = 14..17`)

Interactive heatmap: [`certs/heatmap_new_exclusions.html`](certs/heatmap_new_exclusions.html).\
"Closed" means every admissible `A_1` across all 8 masks has an exact-checked covering tree (full `A_1` range, independent of baseline except `t=14 L=7 A0`).

![t = 14, L = 6 to 11](certs/map_t14.png)

![t = 15, L = 6 to 11](certs/map_t15.png)

![t = 16, L = 6 to 11](certs/map_t16.png)

![t = 17, L = 6 to 11](certs/map_t17.png)

*Columns `L = 6..11`: gold = newly closed and rechecked; teal outline on hatching = closed by both; green + number = reduced (branches left); hatched grey = production caps only.*

21 squares are newly closed and 6 cells gain a ✕, with two qualifications:

| Qualification | Detail |
| :--- | :--- |
| `t = 14`, `L = 7`, `A0` | Full-range run leaves 1 branch (`A_1 = 46`); baseline's certificate excludes it, so closed only together with baseline. |
| `t = 17` | `A1` is degree 38 (outside search range, hatched by dashboard); here `A1 L=11` closes; `L=10` ✕ rests on new `A0`/`B0` plus production cap on `B1` (4 branches left here; `A1` has 1 left). |

## 2. Audit

### Baseline

`python certify.py certs/root_t14.jsonl certs/level2_t14_L8.jsonl` from the earlier `t14-cuts` project (not in this repo) passes (488 certs, 0 failed) and reproduces 200,956 → 67,661.

Because the prompt's two unit files (278 and 786 units) were absent, [`data/units1.json`](data/units1.json) was built with 937 real Pisot units across all 4 cases, masks, and traces −3..3.\
It includes $z^8 - z^7 - z^6 + z^2 - 1$ and the extremal degree-16 and degree-38 units (only the degree-38 `A1 L=1` unit has trace −2).

### The six hypotheses

| # | Hypothesis | Verdict | Evidence |
| :--- | :--- | :--- | :--- |
| (a) | Lower bounds for `n` | **Killed** (without trace-specific math) | `|n| = 1` on 97 of 937 real units across all 4 cases (`A0`/`A1` up to `L=3`, `B1` up to `L=2`, `B0` up to `L=5`, e.g. degree-38 unit, $z^5-z^4-3z^3-z^2+2z+1$, $z^6-3z^5-2z^4-z^3-3z^2+1$, $z^6-3z^5+z^4-z^3-z-1$, $z^4-3z^3+z^2-2z-1$). Certificates use `n >= 1` only; trace −2 bounds cannot be tested with only 1 unit. |
| (b) | Integrality at other cyclotomic points | **Works** | Main gain: parity link between $Q$ and companion (Theorem 3), companion integrality at `0..4`, and resultants with `q_5`, `q_7` (plus `q_8, q_9, q_11, q_12, q_14, q_18` in retries). Large prime `N` and mod-3/4 residues gave no gain where tried. |
| (c) | PSD Toeplitz / localising matrices | **Killed** in root coordinates | Unknowns are real roots in `(0, 4)` with positive residues (Theorem 1), so every moment matrix is PSD by construction (see first line of [`certs/witness_points_t14_L6.jsonl`](certs/witness_points_t14_L6.jsonl)). |
| (d) | Certified LP kernels | **Not pursued** | New certificates use no kernel (finite rational multipliers checked directly); `t=14` full-range run removed dependency on baseline's sampled `K_M` kernel. |
| (e) | Depth: level 2 at `L = 6, 7` | **Works** on pairs; closes no branch | `L=7` closes at root level; `L=5, 6` cut 93–95% of `(A_1, A_2)` pairs without closing any `(mask, A_1)` branch. No level 3. |
| (f) | Exact leaf test | **Works** on stored leaves; **killed** on hard leaves | 198,891 / 200,956 stored leaves closed exactly; only 4 / 110 hard survivors closed (float output, not rechecked). |

### Other experiments

| Experiment | Outcome |
| :--- | :--- |
| Large auxiliary polynomials (`N <= 200`) | Float screen on 327 surviving `(cell, class, A_1)` at `L=4..6` found 0 violated primes `N > 30` (margins grow: `5.0`, `10.8`, `47.9` for `N=43, 67, 163`); small composites (`34, 42, 66, 70, 75`) violated on `<= 47` of 327. Cert runs: `q_11` closed 2/27 at `L=6`; `q_14/18/17/19` stopped after 5/25 jobs (0 closed) and `q_30/42` after 4/169 (0 closed) — both inconclusive. |
| Mod-3 and mod-4 residues (§14) | 3 pair relations passed real-unit gate (0 excluded) but closed **0 of 25** at `t=14 L=6` and changed nothing at level 2. Survey of 610 patterns: 187 `(E,O,E,O)` stay feasible; 152 `(E,O,O,E)` gain nothing from pair relations; 39 `(E,E,E,E)` cannot be helped by `Q` congruences alone. Full congruence lattice and companion-side links remain unimplemented. |
| `ASTRA-A2` notes | Set aside as instructed; not evaluated. |

## 3. Before and after

Counts track first coefficients `A_1` (union over masks) and root branches `(mask, A_1)`.\
Weights use `t = 13` ledger hours spread evenly over baseline branches inside each cell (a crude estimate, not a certified compute ratio).

### `t = 14`, root level, relative to baseline (301 surviving `A_1`)

Unweighted: `A_1` `301 → 133` (2.26×), branches `1,146 → 367` (3.12×).\
Weighted by `t = 13` hours (1,294.5 h): `247.4 h` left by `A_1` (5.2×), `112.3 h` left by branches (11.5×).

| `L` | Case | `A_1` before | `A_1` after | Branches before | Branches after | `A_1` left | `t=13` hours | Hours left (`A_1`) | Hours left (branches) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 8 | `A0` | 7 | 0 | 7 | 0 | — | 53.1 | 0.0 | 0.0 |
| 8 | `B0` | 9 | 0 | 17 | 0 | — | 0.0 | 0.0 | 0.0 |
| 8 | `B1` | 5 | 0 | 5 | 0 | — | 72.9 | 0.0 | 0.0 |
| 7 | `A0` | 11 | 0 | 18 | 0 | — | 59.2 | 0.0 | 0.0 |
| 7 | `A1` | 12 | 0 | 23 | 0 | — | 410.2 | 0.0 | 0.0 |
| 7 | `B0` | 12 | 0 | 23 | 0 | — | 0.0 | 0.0 | 0.0 |
| 7 | `B1` | 14 | 0 | 20 | 0 | — | 87.5 | 0.0 | 0.0 |
| 6 | `A0` | 12 | 5 | 29 | 5 | `39..43` | 37.2 | 15.5 | 6.4 |
| 6 | `A1` | 15 | 5 | 72 | 8 | `35..39` | 206.0 | 68.7 | 22.9 |
| 6 | `B0` | 13 | 4 | 42 | 4 | `34..37` | 100.5 | 30.9 | 9.6 |
| 6 | `B1` | 16 | 2 | 55 | 2 | `31..32` | 62.2 | 7.8 | 2.3 |
| 5 | `A0` | 13 | 7 | 36 | 12 | `30..36` | 15.2 | 8.2 | 5.1 |
| 5 | `A1` | 16 | 10 | 88 | 36 | `26..35` | 85.5 | 53.4 | 35.0 |
| 5 | `B0` | 12 | 7 | 46 | 13 | `25..31` | 36.2 | 21.1 | 10.2 |
| 5 | `B1` | 15 | 7 | 86 | 13 | `22..28` | 35.5 | 16.6 | 5.4 |
| 4 | `A0` | 11 | 8 | 39 | 13 | `22..29` | No entry | — | — |
| 4 | `A1` | 15 | 12 | 83 | 50 | `18..29` | 19.8 | 15.8 | 11.9 |
| 4 | `B0` | 10 | 7 | 48 | 13 | `18..24` | 13.5 | 9.5 | 3.7 |
| 4 | `B1` | 14 | 9 | 89 | 31 | `15..23` | No entry | — | — |
| 3 | `A0` | 9 | 7 | 31 | 13 | `15..21` | No entry | — | — |
| 3 | `A1` | 12 | 11 | 64 | 48 | `12..22` | No entry | — | — |
| 3 | `B0` | 8 | 6 | 39 | 13 | `12..17` | No entry | — | — |
| 3 | `B1` | 12 | 8 | 74 | 32 | `10..17` | No entry | — | — |
| 2 | `A0` | 5 | 4 | 14 | 6 | `10..13` | No entry | — | — |
| 2 | `A1` | 8 | 6 | 33 | 26 | `8..13` | No entry | — | — |
| 2 | `B0` | 6 | 2 | 18 | 4 | `8..9` | No entry | — | — |
| 2 | `B1` | 9 | 6 | 47 | 25 | `6..11` | No entry | — | — |
| **All** | — | **301** | **133** | **1,146** | **367** | — | **1,294.5** | **247.4** | **112.3** |

### `t = 14`, level 2: `(A_1, A_2)` pairs on surviving branches

| `L` | Case | Surviving `(mask, A_1)` | Finished L2 runs | Closed completely | Admissible `A_2` | `A_2` left | Factor |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 6 | `A0` | 5 | 5 | 0 | 789 | 60 | 13.2× |
| 6 | `A1` | 8 | 8 | 0 | 1,274 | 68 | 18.7× |
| 6 | `B0` | 4 | 4 | 0 | 640 | 21 | 30.5× |
| 6 | `B1` | 2 | 2 | 0 | 324 | 4 | 81.0× |
| 5 | `A0` | 12 | 12 | 0 | 1,588 | 135 | 11.8× |
| 5 | `A1` | 36 | 35 | 0 | 4,664 | 339 | 13.8× |
| 5 | `B0` | 13 | 13 | 0 | 1,744 | 88 | 19.8× |
| 5 | `B1` | 13 | 10 | 0 | 1,356 | 95 | 14.3× |
| 4 | `A0` | 14 | 10 | 0 | 1,056 | 112 | 9.4× |
| 4 | `A1` | 54 | 1 | 0 | 109 | 7 | 15.6× |
| 4 | `B0` | 13 | 0 | 0 | 0 | 0 | — |
| 4 | `B1` | 32 | 0 | 0 | 0 | 0 | — |
| **6** | **All** | **19** | **19** | **0** | **3,027** | **153** | **19.8×** |
| **5** | **All** | **74** | **70** | **0** | **9,352** | **657** | **14.2×** |
| **4** | **All** | **113** | **11** | **0** | **1,165** | **119** | **9.8×** |

### `t = 14`, root level, full range of `A_1` (no baseline used)

| `L` | Case | `A_1` before | `A_1` after | Branches before | Branches after | `A_1` left | Recheck |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 9 | `A0` | 184 | 0 | 1,472 | 0 | — | Passed |
| 9 | `A1` | 193 | 0 | 1,544 | 0 | — | Passed |
| 9 | `B0` | 193 | 0 | 1,544 | 0 | — | Passed |
| 9 | `B1` | 202 | 0 | 1,616 | 0 | — | Passed |
| 8 | `A0` | 167 | 0 | 1,336 | 0 | — | Passed |
| 8 | `A1` | 175 | 0 | 1,400 | 0 | — | Passed |
| 8 | `B0` | 175 | 0 | 1,400 | 0 | — | Passed |
| 8 | `B1` | 183 | 0 | 1,464 | 0 | — | Passed |
| 7 | `A0` | 150 | 1 | 1,200 | 1 | `46` | Passed |
| 7 | `A1` | 157 | 0 | 1,256 | 0 | — | Passed |
| 7 | `B0` | 157 | 0 | 1,256 | 0 | — | Passed |
| 7 | `B1` | 164 | 0 | 1,312 | 0 | — | Passed |
| 6 | `A0` | 131 | 5 | 1,048 | 5 | `39..43` | Passed |
| 6 | `A1` | 137 | 5 | 1,096 | 8 | `35..39` | Passed |
| 6 | `B0` | 137 | 4 | 1,096 | 4 | `34..37` | Passed |
| 6 | `B1` | 143 | 2 | 1,144 | 2 | `31..32` | Passed |
| 5 | `A0` | 112 | 7 | 896 | 12 | `30..36` | Passed |
| 5 | `A1` | 117 | 10 | 936 | 36 | `26..35` | Passed |
| 5 | `B0` | 117 | 7 | 936 | 13 | `25..31` | Passed |
| 5 | `B1` | 122 | 7 | 976 | 13 | `22..28` | Passed |
| 4 | `A0` | 91 | 9 | 728 | 14 | `21..29` | Passed |
| 4 | `A1` | 95 | 14 | 760 | 54 | `17..29, 33` | Passed |
| 4 | `B0` | 95 | 7 | 760 | 13 | `18..24` | Passed |
| 4 | `B1` | 99 | 10 | 792 | 32 | `13, 15..23` | Passed |
| 3 | `A0` | 70 | 7 | 560 | 13 | `15..21` | Passed |
| 3 | `A1` | 73 | 11 | 584 | 48 | `12..22` | Passed |
| 3 | `B0` | 73 | 6 | 584 | 13 | `12..17` | Passed |
| 3 | `B1` | 76 | 8 | 608 | 32 | `10..17` | Passed |
| 2 | `A0` | 47 | 4 | 376 | 7 | `10..13` | Passed |
| 2 | `A1` | 49 | 6 | 392 | 26 | `8..13` | Passed |
| 2 | `B0` | 49 | 2 | 392 | 4 | `8..9` | Passed |
| 2 | `B1` | 51 | 6 | 408 | 25 | `6..11` | Passed |

### `t = 15`, root level, full range of `A_1` (no baseline used)

| `L` | Case | `A_1` before | `A_1` after | Branches before | Branches after | `A_1` left | Recheck |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 9 | `A0` | 202 | 0 | 1,616 | 0 | — | Passed |
| 9 | `A1` | 211 | 0 | 1,688 | 0 | — | Passed |
| 9 | `B0` | 211 | 0 | 1,688 | 0 | — | Passed |
| 9 | `B1` | 220 | 0 | 1,760 | 0 | — | Passed |
| 8 | `A0` | 183 | 0 | 1,464 | 0 | — | Passed |
| 8 | `A1` | 191 | 0 | 1,528 | 0 | — | Passed |
| 8 | `B0` | 191 | 0 | 1,528 | 0 | — | Passed |
| 8 | `B1` | 199 | 0 | 1,592 | 0 | — | Passed |
| 7 | `A0` | 164 | 7 | 1,312 | 7 | `49..55` | Passed |
| 7 | `A1` | 171 | 1 | 1,368 | 1 | `46` | Passed |
| 7 | `B0` | 171 | 2 | 1,368 | 2 | `44..45` | Passed |
| 7 | `B1` | 178 | 0 | 1,424 | 0 | — | Passed |

### `t = 15`, level 2: `(A_1, A_2)` pairs on surviving branches

| `L` | Case | Surviving `(mask, A_1)` | Finished L2 runs | Closed completely | Admissible `A_2` | `A_2` left | Factor |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 7 | `A0` | 7 | 6 | 0 | 1,182 | 79 | 15.0× |
| 7 | `A1` | 1 | 1 | 0 | 200 | 55 | 3.6× |
| 7 | `B0` | 2 | 2 | 0 | 402 | 6 | 67.0× |
| **7** | **All** | **10** | **9** | **0** | **1,784** | **140** | **12.7×** |

### `t = 16`, root level, full range of `A_1` (no baseline used)

| `L` | Case | `A_1` before | `A_1` after | Branches before | Branches after | `A_1` left | Recheck |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 11 | `A0` | 258 | 0 | 2,064 | 0 | — | Passed |
| 11 | `A1` | 269 | 0 | 2,152 | 0 | — | Passed |
| 11 | `B0` | 269 | 0 | 2,152 | 0 | — | Passed |
| 11 | `B1` | 280 | 0 | 2,240 | 0 | — | Passed |
| 10 | `A0` | 239 | 0 | 1,912 | 0 | — | Passed |
| 10 | `A1` | 249 | 0 | 1,992 | 0 | — | Passed |
| 10 | `B0` | 249 | 0 | 1,992 | 0 | — | Passed |
| 10 | `B1` | 259 | 0 | 2,072 | 0 | — | Passed |
| 9 | `A0` | 220 | 0 | 1,760 | 0 | — | Passed |
| 9 | `A1` | 229 | 2 | 1,832 | 2 | `59, 62` | Passed |
| 9 | `B0` | 229 | 0 | 1,832 | 0 | — | Passed |
| 9 | `B1` | 238 | 1 | 1,904 | 1 | `50` | Passed |
| 8 | `A0` | 199 | 7 | 1,592 | 7 | `57..58, 61..63, 66, 69` | Passed |
| 8 | `A1` | 207 | 3 | 1,656 | 4 | `49..50, 61` | Passed |
| 8 | `B0` | 207 | 2 | 1,656 | 2 | `49..50` | Passed |
| 8 | `B1` | 215 | 0 | 1,720 | 0 | — | Passed |
| 7 | `A0` | 178 | 12 | 1,424 | 16 | `46..57` | Passed |
| 7 | `A1` | 185 | 16 | 1,480 | 30 | `39..41, 43..54, 57` | Passed |
| 7 | `B0` | 185 | 15 | 1,480 | 22 | `39..53` | Passed |
| 7 | `B1` | 192 | 18 | 1,536 | 28 | `32..33, 36..50, 57` | Passed |

### `t = 17`, root level, full range of `A_1` (no baseline used)

| `L` | Case | `A_1` before | `A_1` after | Branches before | Branches after | `A_1` left | Recheck |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 11 | `A0` | 280 | 3 | 2,240 | 3 | `94..96` | Passed |
| 11 | `A1` | 291 | 0 | 2,328 | 0 | — | Passed |
| 11 | `B0` | 291 | 0 | 2,328 | 0 | — | Passed |
| 11 | `B1` | 302 | 0 | 2,416 | 0 | — | Passed |
| 10 | `A0` | 259 | 0 | 2,072 | 0 | — | Passed |
| 10 | `A1` | 269 | 1 | 2,152 | 1 | `308` | Passed |
| 10 | `B0` | 269 | 0 | 2,152 | 0 | — | Passed |
| 10 | `B1` | 279 | 4 | 2,232 | 4 | `61..63, 306` | Passed |
| 9 | `A0` | 238 | 4 | 1,904 | 4 | `68..70, 275` | Passed |
| 9 | `A1` | 247 | 5 | 1,976 | 10 | `59..63` | Passed |
| 9 | `B0` | 247 | 3 | 1,976 | 6 | `59..61` | Passed |
| 9 | `B1` | 256 | 2 | 2,048 | 2 | `50..51` | Passed |
| 8 | `A0` | 215 | 13 | 1,720 | 13 | `57..58, 60..70` | Passed |
| 8 | `A1` | 223 | 11 | 1,784 | 11 | `49..50, 52, 56..62, 67` | Passed |
| 8 | `B0` | 223 | 13 | 1,784 | 21 | `49..50, 52..61, 63` | Passed |
| 8 | `B1` | 231 | 19 | 1,848 | 27 | `41..58, 230` | Passed |
| 7 | `A0` | 192 | 192 | 1,536 | 392 | `46..237` (unfinished, counted alive: masks `[0, 1]`) | Passed |
| 7 | `A1` | 199 | 199 | 1,592 | 1,401 | `39..237` (unfinished, counted alive: masks `[0, 2, 3, 4, 5, 6, 7]`) | Passed |

### Leaf results

Leaf certificates need the complete polynomial $Q$, so they run as a post-search filter rather than an in-search pruning rule.\
Relative to the baseline's float count, the exact reduction factor is 32.8×.

| Run | Input survivors | Left | Factor |
| :--- | :--- | :--- | :--- |
| Baseline (resultant identity, float) | 200,956 (`t = 9..13`) | 67,661 | 3.0× |
| Root-coordinate exact certificates | 200,956 (`t = 9..13`) | 2,065 | 97.3× |
| Hard survivors (float output, not rechecked) | 110 | 106 | 1.04× |

## 4. Checking it yourself

Run `certify2.py` on one cell or `recheck.py` on a full directory; exit `0` occurs only when every certificate and claim passes.\
A bound of `0.0` is accepted only alongside a positive multiplier on a strict inequality.

```bash
# one cell by hand: files of one (t, case, L, mask) and its claims
python certify2.py out/root_t16/root_t16_B0_L10_m0_*.jsonl out/root_t16/claims_t16.jsonl
# whole folder in parallel
python recheck.py out/root_t16 16
```

### Verified node runs (`~/t14run/t14cuts2`)

On `t = 14`, `recheck.py` printed: `level 2: 100 (cell, mask, A_1) with checked claims; 0 closed completely; (A_1, A_2) pairs 13544 admissible, 929 left open`.

| Scope | Node | Command | Certs (0 failed) | Claims (0 uncovered) | Wall time | Result |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `t = 14` root (full `A_1`) + level 2 | `gcs-cent1` | `python3 recheck.py out/root 30` | 3,573,077 | 530 (328 root, 202 L2) | 3,232 s (30 procs) | Passed |
| Leaf test (`t = 9..13`) | `gcs-cent1` | `python3 recheck.py out/leaf 6` | 354,641 | 198,891 leaf | 2,687 s (6 procs) | Passed |
| `t = 15` (`L=9,8,7` + L2 at `L=7`) | `aws-west2` | `python3 recheck.py out/root_t15 30` | 436,457 | 117 | 745 s (30 procs) | Passed |
| `t = 16` (`L=11,10`) | `aws-east1` | `python3 recheck.py out/root_t16 16` | 205,249 | 64 | 1,148 s (16 procs) | Passed |
| `t = 16` (`L=9,8,7`) | `aws-west2` | `python3 recheck.py out/root_t16 16` | 979,764 | 119 | 1,088 s (16 procs) | Passed |
| `t = 17` (`L=11,10,9`, part of `7`) | `aws-east2` | `python3 recheck.py out/root_t17 30` | 582,965 | 110 | 724 s (30 procs) | Passed |
| `t = 17` (`L=8`) | `aws-east1` | `python3 recheck.py out/root_t17 30` | 674,317 | 43 | 1,869 s (30 procs) | Passed |

Laptop sample: [`certs/sample_t14_L8.tgz`](certs/sample_t14_L8.tgz) (all 148 files + 32 claims of `t=14 L=8`; 2.7 MB packed, 8 MB unpacked) passes `mkdir s && tar xzf certs/sample_t14_L8.tgz -C s && python recheck.py s 3` in 131 s (10,272 certs, 32 claims; log: [`certs/sample_t14_L8.recheck.log`](certs/sample_t14_L8.recheck.log)).

### Checker hash and window closure (added after `hard-opus` review)

| Addition | Detail |
| :--- | :--- |
| Checker SHA-256 | `recheck.py` now prints `certify2.py`'s SHA-256 on line 1 (`d3a50173df9b0bb3ebcde9df332ef801a54feeded8c5ad5c56ffde6373cabc53`). Node logs above predate this line (`LEAF_GROUPS` fix was `2026-12-23` before runs, not proven by logs); re-running `t = 14` from archive with the hashed checker is proposed, not done. |
| Window closure | `recheck.py` compares checked `excluded:` intervals across all 8 masks against `a1_range(t, case, L)` and prints `CLOSED` or `OPEN` (`RECHECK_REQUIRE_CLOSED=1` fails on open). `python recheck.py --windows certs/*/recheck_t*.log` → [`certs/window_report_from_logs.txt`](certs/window_report_from_logs.txt) (36 closed + `t=14 A0 L=7` leaving `46`; matches reviewer's count of 36, 20 below production caps). Parsing/arithmetic tested on logs + 1 small mask (2 s); computed, unreviewed. |

### Certificate archives (`~/pisot-archives/t14cuts2-2026-12-23/` in WSL)

~5.8 GB JSONL (~2.3 GB packed, `tar --zstd -xf`, `SHA256SUMS` beside them, verified against node copies in `~/t14run/t14cuts2/out/`).

| Archive | Contents | SHA-256 |
| :--- | :--- | :--- |
| `t14cuts2_gcs_t14_root_l2_leaf.tar.zst` (1,018 MB) | `gcs-cent1`: `out/root` (`t=14` root, retries, L2), `out/leaf`, `out/hard`, logs | `518731c9e5464939ac4df130b107b750d6f64dec30e325aa4f54e12ad59acc17` |
| `t14cuts2_west2_t15_L9_8_7_t16_L9_8_7.tar.zst` (385 MB) | `aws-west2`: `out/root_t15` (with L2 at `L=7`), `out/root_t16` (`L=9,8,7`), logs | `5bef7ac517c5798099d31b24e0e82b9b9f9dcfb6730766cce589c212418b8a9e` |
| `t14cuts2_east1_t16_L11_10_t17_L8.tar.zst` (249 MB) | `aws-east1`: `out/root_t16` (`L=11,10`), `out/root_t17` (`L=8`), logs | `f6ed13ef9269d7a9b6b734baaade748f68cdd76d13cea1a0c5036842dbcbc701` |
| `t14cuts2_east2_t17_L11_10_9_7.tar.zst` (174 MB) | `aws-east2`: `out/root_t17` (`L=11,10,9`, partial `7`), logs | `db8861977324f6d511d04420e57b304d53544a34bd4ffe281e5711ee74ee6a5d` |

Real-unit tests (`DERIVATION2.md` §12): 0 structural/constraint failures across 937 units; 0 excluded by root search (710 units, 11 polynomial sets + residue splits), level 2 (480 units), and leaf search (937 units).

## 5. The barrier, and what to try next

Open squares have explicit feasible point configurations satisfying every constraint of this family.

[`certs/witness_points_t14_L6.jsonl`](certs/witness_points_t14_L6.jsonl) lists one for each of the 27 `(cell, class, A_1)` surviving `q_5, q_7` at `L=6` (2 fell to `q_11`, margins up to `0.05` in log; line 1: `A0 L=6 mask 0 A_1=39`), giving float evidence that this family stops there.

| Structural finding | Detail |
| :--- | :--- |
| Boundary shifts with `t` | Smallest `L` closed across all 4 cases: `7` at `t=14`, `8` at `t=15` (`L=7` has 10 branches), `10` at `t=16` (`L=9` has 3, `L=8` has 13); at `t=17`, `L=10` has 5 and `L=11` has 3. Heavy `t=14` squares (`L=4,5,6`) stay open. |
| Not nested with production caps | Production caps close `t=17 A0 L=11` and `B1 L=10`, whereas this search leaves 3 (`94..96`) and 4 (`61..63, 306`) branches; four isolated high-`A_1` survivors at `t=17` (`B1 L=10 A_1=306`, `A1 L=10 A_1=308`, `A0 L=9 A_1=275`, `B1 L=8 A_1=230`) were not investigated and remain alive. |

### Next ideas in priority order

1. **Level 3:** `A_1, A_2, A_3` fix the third power sum; needs finer box splits because $y^3$ is not concave everywhere.
2. **Faster search:** Rust port of checker then search ([`ops/PORT_BRIEF.md`](ops/PORT_BRIEF.md)) and per-`A_1` splitting from the start to avoid long tails.
3. **Full congruence lattice:** reaches the 152 `(E,O,O,E)` patterns that pair relations miss (still cannot touch all-even patterns).
4. **Hard survivors:** 106 of 110 satisfy all constraints here with full $Q$ and require a new family of inequalities.

## 6. What a reviewer should know

These incidents and design boundaries matter when auditing the code and numbers.

| Item | Detail |
| :--- | :--- |
| Fixed parity-class bug (`2026-12-23`) | First checker copied parent's parity class to `q divides Q` children (wrong for `q_8, q_12, q_16, q_24`, §10). Caught while writing larger-poly unit test; main `q_5, q_7`/L2/leaf runs were unaffected; 8 retry results deleted and redone. |
| Loud leaf recheck failure | Adding 10 root-only polynomials made older leaf certs fail on 205 groups ([`certs/gcs-cent1/recheck_leaf_v1_failed.log`](certs/gcs-cent1/recheck_leaf_v1_failed.log)); split into `LEAF_GROUPS` (13 polys) vs full root table, after which all 531 groups passed (tightest bound `−1.26e-6`). |
| Fixed reporting bugs | Table script now marks incomplete masks alive; solver crashes record undecided intervals for redo; L2 table now counts a class closed if any retry file succeeded (202 verified claims match). |
| Shared constraint code | Checker and search share code; independent re-implementation from §8–10 is the right review (same-model Rust checker exists separately and is code-independent, not model-independent; none of the numbers here come from it). |
| Reviewer choice & coverage | Same model wrote derivation and checker, so use `hard-opus` or ASTRA; polynomials beyond `q_5, q_7` had fewer real-unit tests (§12). |

## 7. Files, nodes, cost

### Folder map

| Path | Contents |
| :--- | :--- |
| `certify2.py`, `recheck.py` | Exact checker and parallel folder runner. |
| `DERIVATION2.md` | Mathematical derivation, coverage, level 2, residues, non-rigorous points. |
| `gen/` | Float search (`rootgen.py`), drivers, retries, tables, unit tests, heatmap generator. |
| `ops/` | Node scripts, job recipes, lessons learned, Rust port brief. |
| `data/` | 937 real Pisot units (`units1.json`) and `t=13` ledger weights. |
| `certs/` | `summary.json`, `tables.md`, heatmap, claims, logs, witness points, `sample_t14_L8.tgz`. |

### Nodes and budget guard estimates (~$40 total)

Each estimate is the node's own guard figure (1.35× hourly rate) for its budget period.\
All four nodes were parked with `stop.sh <cluster> --yes` (`start.sh` restores them with disks).

| Node | Workload | State | Guard estimate |
| :--- | :--- | :--- | :--- |
| `gcs-cent1` | `t=14` root (baseline + full), retries, L2, leaf, hard, unit tests, float screens | Stopped, parked | `$6.56` of `$30` (first stop; `$6.34` after restart) |
| `aws-west2` | `t=15` (`L=9,8,7`, L2 at `7`); `t=16` (`L=9,8,7`) | Stopped, parked | `$4.81` of `$30` |
| `aws-east1` | `t=16` (`L=11,10`); `t=17` (`L=8`); larger-poly & residue unit tests | Stopped, parked | `$14.12` of `$30` |
| `aws-east2` | `t=17` (`L=11,10,9`, partial `7`) | Stopped, parked | `$14.37` of `$30` |

Incident note (`2026-12-23`): `gcs-cent1` was stopped at 11:34 UTC while another session's Rust `certcheck` was 23 min in; restarted 4 min later, re-ran that session's script unchanged (interrupted logs saved in `~/t14port/logs_interrupted_1134/`), finished at 12:02 UTC with exit `0` on all 6 folders, and stopped at 12:14 UTC.

### Node config left in place

| Node / scope | Change left on disk |
| :--- | :--- |
| `aws-east1`, `aws-east2` | `PISOT_BUDGET_USD=30` (was `15`; backups in `/etc/pisot/node.env.bak-cap30`). |
| `aws-east2` (all 4 nodes on hold) | `PISOT_HOLD=1` (backup `node.env.bak-hold1`); restore `PISOT_HOLD=0` on `aws-east1` before returning it to queue work. |
| All 4 nodes | `stay_up` markers removed; all files live under `~/t14run/`; `/opt/pisot` and repo untouched. |
