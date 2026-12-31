# Root-coordinate certificates for the trace −2 search (t = 14 to 17)

**Status: computed, unreviewed.** No human and no independent model has checked the derivation
or the checker. No production search code, cap table or verifier was changed; the repository was
only read. The jobs ran as plain Python on the four nodes, outside the queue, so none of them is
visible on the dashboard.

## In plain English

**Notation.** `A_1`, `A_2` (with an underscore) are the first and second coefficients of the polynomial being searched. `A0`, `A1`, `B0`, `B1` (no underscore) are the four *cases*. They look alike, so the underscore is the difference: case `A1` has its own `A_1` values.

The search for a Pisot number of trace −2 works through a huge list of candidate polynomials
and has to rule each one out. Ruling out whole *blocks* of candidates at once, without looking
at them one by one, is what a "cut" does. This folder is a **new kind of cut**, plus the tools to
run it and to prove it was run correctly.

- **The idea.** A real candidate gives two related integer polynomials whose roots interleave
  in a fixed pattern. For two integer polynomials with no common factor, a certain number built
  from them (their resultant) is a non-zero whole number, so it cannot be tiny. For whole regions
  of the candidate list the interleaving pattern forces it to be tiny, so the region holds no
  candidate. Each region is ruled out by a short **certificate**: a list of exact fractions that
  a small program can check line by line.
- **The checking.** Searching for certificates uses ordinary floating-point numbers and proves
  nothing. A separate checker (`certify2.py`) redoes every certificate in exact fractions, and a
  block counts as ruled out only if that checker passed. About 6.8 million certificates were
  checked this way across the four machines; none failed.
- **What it bought.**
  - *Leaf test (t = 9 to 13):* of 200,956 stored survivors, 2,065 are left (97x fewer, all
    exact). The earlier floating-point test left 67,661.
  - *Level 2 at t = 14:* looking at the second coefficient as well, 14 to 20 times fewer
    pairs are left at L = 5 and 6.
  - *Root level at t = 14:* the first-coefficient values still open drop from 301 to 133 (2.3x).
  - *The map:* 21 more squares of the dashboard map are closed at t = 14 to 17 (the big ✕
    in the picture below).
- **What it did not buy.** The root-level gain at t = 14 is under 10x, and the 110 hardest
  survivors are almost untouched (106 remain). The README says exactly why (section 5).
- **Status.** Nothing here is reviewed, and nothing in the production search, caps or verifier
  was changed. A reviewer should be an independent model or person, not another instance of the one
  that wrote it.

![New exclusions on the coverage map, t = 14 to 17](certs/heatmap_new_exclusions.png)

*Gold squares and big ✕: closed here and re-checked exactly. Hatched: closed by the production
caps today. Green with a number: reduced, with that many branches left.*

**On the dashboard.**

- The coverage heat map outlines the quadrants that these certificates close beyond the production caps (a pink outline, with a tick box in the legend to hide it).
- The outline is a drawing only: no worker reads it, and nothing outlined is skipped.
- Since 2026-12-31 the closed `t = 14, 15` cells are production caps (`COORD_EXCL_L`, units only) through **cellblock**, the closed-cells proof import.
  They are no longer outlined.
- The table in `docs/dashboard.html` (`HEAT_ROOT_COORD`) has 6 quadrants, at `t = 16, 17`: a quadrant counts when every first coefficient is covered and checked, and the page's caps do not already exclude it.
- Before cellblock it had 20; the 14 at `t = 14, 15` moved into the caps.
- Those 20 included t = 14, L = 7, A0: the first run left A_1 = 46 there, which the claims check `claims-t14-8` covers for all eight masks (replayed by test run `replay-stored-t14-1`, PR #902).
- The README's count of 21 also holds t = 17, A1, L = 11 (the page already hatches the whole of t = 17, A1).

![The dashboard heat map with the quadrants closed by root-coordinate certificates outlined](../../docs/assets/dashboard-root-coordinate-overlay.png)

*The page's own drawing from before the import, with no live data (every quadrant pending).
Pink outline: closed by the certificates, unreviewed.*

On the exclusion map ([EXCLUSION_LIBRARY.md](../../docs/EXCLUSION_LIBRARY.md)), purple squares are the blocks this run closes beyond today's caps, and pink stripes are the blocks it cut down without closing:

![The proposed exclusions, ringed](../../docs/images/exclusions/root-coord.png)

![Blocks cut down but not closed, ringed](../../docs/images/exclusions/rc-partial.png)

- Derivation: [DERIVATION2.md](DERIVATION2.md). Every new step is marked; section 15 lists what is not rigorous.
- Checker: [certify2.py](certify2.py) (exact rationals, outward-rounded logarithms, standard library only) and [recheck.py](recheck.py), which runs it over a folder.
- Results: [certs/](certs/) (claims, tables, logs, picture: [certs/heatmap_new_exclusions.png](certs/heatmap_new_exclusions.png)). The certificate files are large; section 4 says where they are.
- How to run it again on the nodes: [ops/README.md](ops/README.md), [ops/jobs.md](ops/jobs.md).

## 1. Result

The task asked for a factor of 10 to 100 on surviving work at t = 14, reported per metric.

| metric at t = 14 | before (baseline) | after | factor | status |
|---|---|---|---|---|
| root: first coefficients A_1 left, summed over the 27 cells the baseline left open (L = 2..8) | 301 | 133 | 2.26 | exact |
| root: branches (mask, A_1) left, same cells | 1,146 | 367 | 3.12 | exact |
| root, weighted by the t = 13 hours of each cell (cells with a ledger entry) | 1,294.5 h | 247.4 h by A_1; 112.3 h by branches | 5.2; 11.5 | the counts are exact; the weighting inside a cell is a model (section 3) |
| level 2: (A_1, A_2) pairs at L = 8, where the baseline has level-2 certificates | 393 | 0 | closed | exact: L = 8 closes at the root level, in all four cases |
| level 2: pairs at L = 6, on all 19 surviving branches | 3,027 admissible; the baseline has no level 2 here | 153 | 19.8 | exact |
| level 2: pairs at L = 5, on 70 of the 74 surviving branches | 9,352 admissible | 657 | 14.2 | exact |
| level 2: pairs at L = 4, on 11 of the 113 surviving branches (a sample; the run was stopped) | 1,165 admissible | 119 | 9.8 | exact |
| leaf: stored survivors of t = 9..13 | 200,956 (67,661 after the baseline's floating-point test) | 2,065 | 97.3 (32.8 against the floating-point count) | exact |
| leaf: the 110 hard survivors | 110 | 106 | 1.04 | **float search output** (`certs/gcs-cent1/hard.log`); no exact re-check. `out/hard` holds leaf-test outputs, not certificates (see "Re-check from the archive") |

**Largest certified factor: 97.3x, on the leaf metric** (200,956 stored survivors → 2,065, every exclusion re-checked in exact arithmetic).

The other metrics, separately:

- **Level 2:** 19.8x at L = 6 and 14.2x at L = 5 on (A_1, A_2) pairs, exact. No (mask, A_1) branch is closed completely by level 2, and the baseline has no level-2 certificates at these L to compare with. Where it has them (L = 8, 393 pairs), nothing is left.
- **Root:** 2.26x in A_1 and 3.12x in branches, exact. Weighted by the t = 13 hours these become 5.2x and 11.5x. The second weighted number is above 10 only under the even-spread model, so **I do not claim 10x at the root level**.
- **Hard survivors:** 110 → 106. Nothing here touches them.

Section 5 gives the barrier at the root level and what I would try next.

Beyond t = 14 the same code closes whole squares of the dashboard heat map that the production
caps leave open (picture: [certs/heatmap_new_exclusions.html](certs/heatmap_new_exclusions.html)):

![t = 14, L = 6 to 11](certs/map_t14.png)

![t = 15, L = 6 to 11](certs/map_t15.png)

![t = 16, L = 6 to 11](certs/map_t16.png)

![t = 17, L = 6 to 11](certs/map_t17.png)

One picture per t, columns L = 6 to 11, every square labelled with its case. Gold: newly closed here and re-checked exactly. Teal outline on hatching: closed by the production caps and closed again here. Green with a number: reduced, with that many branches left. Hatched grey: production caps only. The ✕ is drawn faintly so the labels stay readable.

21 squares are newly closed and 6 cells gain a ✕. Two of them need a qualification:

- **t = 14, L = 7, A0.** The full-range run leaves one first coefficient, A_1 = 46 (one branch). In that run only the baseline's own certificate excluded it. The later claims check `claims-t14-8` covers A_1 = 46 for all eight masks, so the square no longer depends on the baseline.
- **t = 17.** A1 is degree 38, outside the range the production tables and the search cover; the dashboard hatches it and draws its ✕ without it, and the picture does the same. At L = 11 the A1 square is closed here. At L = 10 the ✕ rests on A0 and B0 (new here) and on the production cap for B1, where this search leaves 4 branches; A1 has 1 branch left.

"Closed" means: for all eight masks and every admissible first coefficient A_1, the exact checker
verified a covering tree of certificates. These runs use the full range of A_1 and do not rely on
the baseline's certificates, with the one exception named above.

## 2. Audit

### Baseline

`python certify.py certs/root_t14.jsonl certs/level2_t14_L8.jsonl` of the first cut project (`t14-cuts`, not in this repo) passes: 488
certificates, 0 failed. The float leaf count 200,956 → 67,661 reproduces. I changed nothing in
that folder.

The two unit files the task names (278 and 786 units) are not in the folder I was given. I built
[data/units1.json](data/units1.json): 937 real Pisot units of all four cases, all masks and
traces −3 to 3, including the tight unit z^8 − z^7 − z^6 + z^2 − 1 and the extremal units of
degree 16 and 38. Only one of them has trace −2: the degree-38 unit (A1, L = 1).

### The six hypotheses

| | hypothesis | verdict | evidence |
|---|---|---|---|
| (a) | lower bounds for n | **killed** for any argument that does not use the trace | \|n\| = 1 at 97 of the 937 real units, in all four cases: A0 and A1 up to L = 3, B1 up to L = 2, B0 up to L = 5. Examples: the degree-38 extremal unit itself (A1, L = 1, trace −2); z^5 − z^4 − 3z^3 − z^2 + 2z + 1 (A0, L = 3); z^6 − 3z^5 − 2z^4 − z^3 − 3z^2 + 1 (A1, L = 3); z^6 − 3z^5 + z^4 − z^3 − z − 1 (B0, L = 4); z^4 − 3z^3 + z^2 − 2z − 1 (B0, L = 5). The certificates use n ≥ 1 only. A bound that used trace −2 specifically cannot be tested this way, because only one real unit of trace −2 is known; I have no derivation for one. |
| (b) | integrality at other cyclotomic points | **works** | This is the main gain. Three kinds: the parity link between Q and the companion polynomial (Theorem 3), integrality of the companion at the sites 0..4, and resultants with q_5 and q_7. q_8, q_9, q_11, q_12, q_14, q_18 won a few more cells in the retry passes. Large prime N: no gain (below). Residues modulo 3 and 4 (ASTRA's stage 3): sound, no gain where tried (below). |
| (c) | PSD Toeplitz / localising matrices | **killed** as a source of new cuts in these coordinates | The unknowns are the roots themselves, real and inside (0, 4), with positive residues (Theorem 1). Every moment matrix of such a point configuration is positive semidefinite by construction, so the conditions exclude no point of the program. Any stored survivor point shows it, for example the first line of [certs/witness_points_t14_L6.jsonl](certs/witness_points_t14_L6.jsonl). |
| (d) | certified LP kernels | **not pursued** | The new certificates have no kernel: each is a finite list of rational multipliers checked directly. The baseline's own kernel step (the majorant property of K_M, checked there by sampling) is as it was. To be independent of it, the t = 14 run was repeated over the A_1 the baseline had already excluded; table "full range" in section 3. |
| (e) | depth: level 2 at L = 6, 7 | **works** at level 2, but closes no branch | L = 7 closes at the root (in A0 together with one certificate of the baseline), so it needs no level 2. At L = 6 and 5 level 2 removes 93 to 95% of the (A_1, A_2) pairs on the branches the root level leaves (section 3), and no (mask, A_1) branch is closed completely. No level 3. |
| (f) | exact leaf test | **works** on the stored survivors, **killed** for the hard survivors | 198,891 of the 200,956 stored survivors are excluded by exact certificates. Of the 110 hard survivors 4 are excluded and 106 remain (float search output; no exact re-check of that folder is recorded in this repo). |

### Other things tried

- **Large auxiliary polynomials** (q_19, q_43, q_67, q_163 and all N ≤ 200). A float screen on
  the 327 surviving (cell, class, A_1) at L = 4, 5, 6 found no prime N > 30 that is violated at
  the best feasible point; the margins grow with the degree (5.0, 10.8, 47.9 for N = 43, 67,
  163). Composite N of small degree are violated on some of them (34, 42, 66, 70, 75, on at
  most 47 of the 327). Certificate runs: with q_11 added, 2 of the 27 survivors at L = 6 were
  excluded. With the sets that add q_14, q_18, q_17 or q_19, the run was stopped after 5 of 25
  jobs with no exclusion. With q_30 and q_42 it was stopped after 4 of 169 jobs with no
  exclusion. The last two are inconclusive, not negative results.
- **Residues modulo 3 and 4 at the integer sites** (ASTRA's stage 3, DERIVATION2 section 14).
  Implemented as three pair relations, tested on the real units (0 failures, 0 units excluded),
  then tried on the 25 surviving (cell, class, A_1) at t = 14, L = 6: **0 of 25 excluded**, and
  the same two A_2 survive in a level-2 comparison. A survey of the 610 surviving patterns
  shows where it stops. In 187 the four interval counts have parities (even, odd, even, odd):
  the residue states were applied there and a feasible point remains. In 152 they are (even,
  odd, odd, even), where in most parity classes none of the three pair relations gains
  anything. In 39 all four counts are even, where no congruence between the values of Q can
  help (the constant polynomial has the right signs). The full lattice of congruences, the
  companion-side relations and the links between auxiliary polynomials modulo a prime are not
  implemented.
- **ASTRA's notes `ASTRA-A2`** (a file name, not the coefficient A_2): set aside as instructed, not evaluated.

## 3. Before and after

Counts are of first coefficients A_1 (union over masks) and of root branches (mask, A_1), the
unit the worker queues. Weights are the hours each (case, L) cost at t = 13. The ledger has no
finer split, so inside a cell the weight is spread evenly over the baseline's surviving
branches. That model is crude: the branches that survive are the ones where the real work
concentrates, so a weighted factor is an estimate of node time saved, not a certified number.

### t = 14, root level, relative to the baseline (its 301 surviving A_1)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | t=13 hours | hours left, by A_1 | hours left, by branches |
|---|---|---|---|---|---|---|---|---|---|
| 8 | A0 | 7 | 0 | 7 | 0 | - | 53.1 | 0.0 | 0.0 |
| 8 | B0 | 9 | 0 | 17 | 0 | - | 0.0 | 0.0 | 0.0 |
| 8 | B1 | 5 | 0 | 5 | 0 | - | 72.9 | 0.0 | 0.0 |
| 7 | A0 | 11 | 0 | 18 | 0 | - | 59.2 | 0.0 | 0.0 |
| 7 | A1 | 12 | 0 | 23 | 0 | - | 410.2 | 0.0 | 0.0 |
| 7 | B0 | 12 | 0 | 23 | 0 | - | 0.0 | 0.0 | 0.0 |
| 7 | B1 | 14 | 0 | 20 | 0 | - | 87.5 | 0.0 | 0.0 |
| 6 | A0 | 12 | 5 | 29 | 5 | 39..43 | 37.2 | 15.5 | 6.4 |
| 6 | A1 | 15 | 5 | 72 | 8 | 35..39 | 206.0 | 68.7 | 22.9 |
| 6 | B0 | 13 | 4 | 42 | 4 | 34..37 | 100.5 | 30.9 | 9.6 |
| 6 | B1 | 16 | 2 | 55 | 2 | 31..32 | 62.2 | 7.8 | 2.3 |
| 5 | A0 | 13 | 7 | 36 | 12 | 30..36 | 15.2 | 8.2 | 5.1 |
| 5 | A1 | 16 | 10 | 88 | 36 | 26..35 | 85.5 | 53.4 | 35.0 |
| 5 | B0 | 12 | 7 | 46 | 13 | 25..31 | 36.2 | 21.1 | 10.2 |
| 5 | B1 | 15 | 7 | 86 | 13 | 22..28 | 35.5 | 16.6 | 5.4 |
| 4 | A0 | 11 | 8 | 39 | 13 | 22..29 | no ledger entry |  |  |
| 4 | A1 | 15 | 12 | 83 | 50 | 18..29 | 19.8 | 15.8 | 11.9 |
| 4 | B0 | 10 | 7 | 48 | 13 | 18..24 | 13.5 | 9.5 | 3.7 |
| 4 | B1 | 14 | 9 | 89 | 31 | 15..23 | no ledger entry |  |  |
| 3 | A0 | 9 | 7 | 31 | 13 | 15..21 | no ledger entry |  |  |
| 3 | A1 | 12 | 11 | 64 | 48 | 12..22 | no ledger entry |  |  |
| 3 | B0 | 8 | 6 | 39 | 13 | 12..17 | no ledger entry |  |  |
| 3 | B1 | 12 | 8 | 74 | 32 | 10..17 | no ledger entry |  |  |
| 2 | A0 | 5 | 4 | 14 | 6 | 10..13 | no ledger entry |  |  |
| 2 | A1 | 8 | 6 | 33 | 26 | 8..13 | no ledger entry |  |  |
| 2 | B0 | 6 | 2 | 18 | 4 | 8..9 | no ledger entry |  |  |
| 2 | B1 | 9 | 6 | 47 | 25 | 6..11 | no ledger entry |  |  |
| all | | 301 | 133 | 1146 | 367 | | 1294.5 | 247.4 | 112.3 |

Unweighted: A_1 (sum over cells) 301 -> 133, factor 2.26; branches 1146 -> 367, factor 3.12.
Weighted by t = 13 hours (cells with a ledger entry, 1294 h): 247.4 h left by A_1 (factor 5.2), 112.3 h left by branches (factor 11.5).

### t = 14, level 2: (A_1, A_2) pairs on the branches that survive the root level

| L | case | surviving (mask, A_1) | with a finished level-2 run | closed completely | admissible A_2 (finished runs) | A_2 left | factor on finished runs |
|---|---|---|---|---|---|---|---|
| 6 | A0 | 5 | 5 | 0 | 789 | 60 | 13.2 |
| 6 | A1 | 8 | 8 | 0 | 1274 | 68 | 18.7 |
| 6 | B0 | 4 | 4 | 0 | 640 | 21 | 30.5 |
| 6 | B1 | 2 | 2 | 0 | 324 | 4 | 81.0 |
| 5 | A0 | 12 | 12 | 0 | 1588 | 135 | 11.8 |
| 5 | A1 | 36 | 35 | 0 | 4664 | 339 | 13.8 |
| 5 | B0 | 13 | 13 | 0 | 1744 | 88 | 19.8 |
| 5 | B1 | 13 | 10 | 0 | 1356 | 95 | 14.3 |
| 4 | A0 | 14 | 10 | 0 | 1056 | 112 | 9.4 |
| 4 | A1 | 54 | 1 | 0 | 109 | 7 | 15.6 |
| 4 | B0 | 13 | 0 | 0 | 0 | 0 | - |
| 4 | B1 | 32 | 0 | 0 | 0 | 0 | - |
| 6 | all | 19 | 19 | 0 | 3027 | 153 | 19.8 |
| 5 | all | 74 | 70 | 0 | 9352 | 657 | 14.2 |
| 4 | all | 113 | 11 | 0 | 1165 | 119 | 9.8 |

### t = 14, root level, full range of A_1 (no baseline used)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | re-check |
|---|---|---|---|---|---|---|---|
| 9 | A0 | 184 | 0 | 1472 | 0 | - | passed |
| 9 | A1 | 193 | 0 | 1544 | 0 | - | passed |
| 9 | B0 | 193 | 0 | 1544 | 0 | - | passed |
| 9 | B1 | 202 | 0 | 1616 | 0 | - | passed |
| 8 | A0 | 167 | 0 | 1336 | 0 | - | passed |
| 8 | A1 | 175 | 0 | 1400 | 0 | - | passed |
| 8 | B0 | 175 | 0 | 1400 | 0 | - | passed |
| 8 | B1 | 183 | 0 | 1464 | 0 | - | passed |
| 7 | A0 | 150 | 1 | 1200 | 1 | 46 | passed |
| 7 | A1 | 157 | 0 | 1256 | 0 | - | passed |
| 7 | B0 | 157 | 0 | 1256 | 0 | - | passed |
| 7 | B1 | 164 | 0 | 1312 | 0 | - | passed |
| 6 | A0 | 131 | 5 | 1048 | 5 | 39..43 | passed |
| 6 | A1 | 137 | 5 | 1096 | 8 | 35..39 | passed |
| 6 | B0 | 137 | 4 | 1096 | 4 | 34..37 | passed |
| 6 | B1 | 143 | 2 | 1144 | 2 | 31..32 | passed |
| 5 | A0 | 112 | 7 | 896 | 12 | 30..36 | passed |
| 5 | A1 | 117 | 10 | 936 | 36 | 26..35 | passed |
| 5 | B0 | 117 | 7 | 936 | 13 | 25..31 | passed |
| 5 | B1 | 122 | 7 | 976 | 13 | 22..28 | passed |
| 4 | A0 | 91 | 9 | 728 | 14 | 21..29 | passed |
| 4 | A1 | 95 | 14 | 760 | 54 | 17..29, 33 | passed |
| 4 | B0 | 95 | 7 | 760 | 13 | 18..24 | passed |
| 4 | B1 | 99 | 10 | 792 | 32 | 13, 15..23 | passed |
| 3 | A0 | 70 | 7 | 560 | 13 | 15..21 | passed |
| 3 | A1 | 73 | 11 | 584 | 48 | 12..22 | passed |
| 3 | B0 | 73 | 6 | 584 | 13 | 12..17 | passed |
| 3 | B1 | 76 | 8 | 608 | 32 | 10..17 | passed |
| 2 | A0 | 47 | 4 | 376 | 7 | 10..13 | passed |
| 2 | A1 | 49 | 6 | 392 | 26 | 8..13 | passed |
| 2 | B0 | 49 | 2 | 392 | 4 | 8..9 | passed |
| 2 | B1 | 51 | 6 | 408 | 25 | 6..11 | passed |

### t = 15, root level, full range of A_1 (no baseline used)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | re-check |
|---|---|---|---|---|---|---|---|
| 9 | A0 | 202 | 0 | 1616 | 0 | - | passed |
| 9 | A1 | 211 | 0 | 1688 | 0 | - | passed |
| 9 | B0 | 211 | 0 | 1688 | 0 | - | passed |
| 9 | B1 | 220 | 0 | 1760 | 0 | - | passed |
| 8 | A0 | 183 | 0 | 1464 | 0 | - | passed |
| 8 | A1 | 191 | 0 | 1528 | 0 | - | passed |
| 8 | B0 | 191 | 0 | 1528 | 0 | - | passed |
| 8 | B1 | 199 | 0 | 1592 | 0 | - | passed |
| 7 | A0 | 164 | 7 | 1312 | 7 | 49..55 | passed |
| 7 | A1 | 171 | 1 | 1368 | 1 | 46 | passed |
| 7 | B0 | 171 | 2 | 1368 | 2 | 44..45 | passed |
| 7 | B1 | 178 | 0 | 1424 | 0 | - | passed |

### t = 15, level 2: (A_1, A_2) pairs on the branches that survive the root level

| L | case | surviving (mask, A_1) | with a finished level-2 run | closed completely | admissible A_2 (finished runs) | A_2 left | factor on finished runs |
|---|---|---|---|---|---|---|---|
| 7 | A0 | 7 | 6 | 0 | 1182 | 79 | 15.0 |
| 7 | A1 | 1 | 1 | 0 | 200 | 55 | 3.6 |
| 7 | B0 | 2 | 2 | 0 | 402 | 6 | 67.0 |
| 7 | all | 10 | 9 | 0 | 1784 | 140 | 12.7 |

### t = 16, root level, full range of A_1 (no baseline used)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | re-check |
|---|---|---|---|---|---|---|---|
| 11 | A0 | 258 | 0 | 2064 | 0 | - | passed |
| 11 | A1 | 269 | 0 | 2152 | 0 | - | passed |
| 11 | B0 | 269 | 0 | 2152 | 0 | - | passed |
| 11 | B1 | 280 | 0 | 2240 | 0 | - | passed |
| 10 | A0 | 239 | 0 | 1912 | 0 | - | passed |
| 10 | A1 | 249 | 0 | 1992 | 0 | - | passed |
| 10 | B0 | 249 | 0 | 1992 | 0 | - | passed |
| 10 | B1 | 259 | 0 | 2072 | 0 | - | passed |
| 9 | A0 | 220 | 0 | 1760 | 0 | - | passed |
| 9 | A1 | 229 | 2 | 1832 | 2 | 59, 62 | passed |
| 9 | B0 | 229 | 0 | 1832 | 0 | - | passed |
| 9 | B1 | 238 | 1 | 1904 | 1 | 50 | passed |
| 8 | A0 | 199 | 7 | 1592 | 7 | 57..58, 61..63, 66, 69 | passed |
| 8 | A1 | 207 | 3 | 1656 | 4 | 49..50, 61 | passed |
| 8 | B0 | 207 | 2 | 1656 | 2 | 49..50 | passed |
| 8 | B1 | 215 | 0 | 1720 | 0 | - | passed |
| 7 | A0 | 178 | 12 | 1424 | 16 | 46..57 | passed |
| 7 | A1 | 185 | 16 | 1480 | 30 | 39..41, 43..54, 57 | passed |
| 7 | B0 | 185 | 15 | 1480 | 22 | 39..53 | passed |
| 7 | B1 | 192 | 18 | 1536 | 28 | 32..33, 36..50, 57 | passed |

### t = 17, root level, full range of A_1 (no baseline used)

| L | case | A_1 before | A_1 after | branches before | branches after | A_1 left | re-check |
|---|---|---|---|---|---|---|---|
| 11 | A0 | 280 | 3 | 2240 | 3 | 94..96 | passed |
| 11 | A1 | 291 | 0 | 2328 | 0 | - | passed |
| 11 | B0 | 291 | 0 | 2328 | 0 | - | passed |
| 11 | B1 | 302 | 0 | 2416 | 0 | - | passed |
| 10 | A0 | 259 | 0 | 2072 | 0 | - | passed |
| 10 | A1 | 269 | 1 | 2152 | 1 | 308 | passed |
| 10 | B0 | 269 | 0 | 2152 | 0 | - | passed |
| 10 | B1 | 279 | 4 | 2232 | 4 | 61..63, 306 | passed |
| 9 | A0 | 238 | 4 | 1904 | 4 | 68..70, 275 | passed |
| 9 | A1 | 247 | 5 | 1976 | 10 | 59..63 | passed |
| 9 | B0 | 247 | 3 | 1976 | 6 | 59..61 | passed |
| 9 | B1 | 256 | 2 | 2048 | 2 | 50..51 | passed |
| 8 | A0 | 215 | 13 | 1720 | 13 | 57..58, 60..70 | passed |
| 8 | A1 | 223 | 11 | 1784 | 11 | 49..50, 52, 56..62, 67 | passed |
| 8 | B0 | 223 | 13 | 1784 | 21 | 49..50, 52..61, 63 | passed |
| 8 | B1 | 231 | 19 | 1848 | 27 | 41..58, 230 | passed |
| 7 | A0 | 192 | 192 | 1536 | 392 | 46..237 (not finished, counted as alive: masks [0, 1]) | passed |
| 7 | A1 | 199 | 199 | 1592 | 1401 | 39..237 (not finished, counted as alive: masks [0, 2, 3, 4, 5, 6, 7]) | passed |


### Leaf

| | stored survivors (t = 9..13) | left | factor |
|---|---|---|---|
| baseline, resultant identity, floating point | 200,956 | 67,661 | 3.0 |
| here, exact certificates | 200,956 | 2,065 | 97.3 |
| hard survivors (float search output, not re-checked exactly) | 110 | 106 | 1.04 |

Relative to the baseline's float count the factor is 32.8. The leaf certificates need the
complete Q, so they are a test after the search has produced a survivor, not a pruning rule
inside it.

## 4. Checking it yourself

```bash
# one cell by hand: the files of one (t, case, L, mask) and its claims
python certify2.py out/root_t16/root_t16_B0_L10_m0_*.jsonl out/root_t16/claims_t16.jsonl
# a whole folder, in parallel; exit status 0 only if every certificate and every claim passes
python recheck.py out/root_t16 16
```

Every number marked "exact" above comes from these runs of the checker, each in `~/t14run/t14cuts2` on the node named:

| what | node | command | certificates checked, 0 failed | claims checked, 0 uncovered | wall time | result |
|---|---|---|---|---|---|---|
| t = 14, root level (full A_1 range) and level 2 | gcs-cent1 | `python3 recheck.py out/root 30` | 3,573,077 | 530 (328 root, 202 level 2) | 3,232 s on 30 processes | passed |
| leaf test, t = 9..13 | gcs-cent1 | `python3 recheck.py out/leaf 6` | 354,641 | 198,891 leaf claims | 2,687 s on 6 processes | passed |
| t = 15, L = 9, 8, 7, with level 2 at L = 7 | aws-west2 | `python3 recheck.py out/root_t15 30` | 436,457 | 117 | 745 s on 30 processes | passed |
| t = 16, L = 11, 10 | aws-east1 | `python3 recheck.py out/root_t16 16` | 205,249 | 64 | 1,148 s on 16 processes | passed |
| t = 16, L = 9, 8, 7 | aws-west2 | `python3 recheck.py out/root_t16 16` | 979,764 | 119 | 1,088 s on 16 processes | passed |
| t = 17, L = 11, 10, 9 (and the finished part of L = 7) | aws-east2 | `python3 recheck.py out/root_t17 30` | 582,965 | 110 | 724 s on 30 processes | passed |
| t = 17, L = 8 | aws-east1 | `python3 recheck.py out/root_t17 30` | 674,317 | 43 | 1,869 s on 30 processes | passed |

The t = 14 run printed: "level 2: 100 (cell, mask, A_1) with checked claims; 0 closed completely; (A_1, A_2) pairs 13544 admissible, 929 left open".

A sample small enough to check on a laptop is [certs/sample_t14_L8.tgz](certs/sample_t14_L8.tgz): all 148 certificate files and the 32 claims of the cell t = 14, L = 8 (2.7 MB packed, 8 MB unpacked).
`mkdir s && tar xzf certs/sample_t14_L8.tgz -C s && python recheck.py s 3` passes on the laptop in 131 s (10,272 certificates, 32 claims); its output is in [certs/sample_t14_L8.recheck.log](certs/sample_t14_L8.recheck.log).

**Which checker, and which squares are closed (added after the hard-opus review).**
- `recheck.py` now prints the sha256 of the `certify2.py` it runs as its first line. The `certify2.py` committed before the input hardening (Unix line endings, as a Linux node checks it out) has sha256 `74d4a1cb757cde11e7d938670eeb4e203b42043654377f269a8524d55c457d14`. The same text with Windows line endings has sha256 `d3a50173df9b0bb3ebcde9df332ef801a54feeded8c5ad5c56ffde6373cabc53`; that is what a Windows checkout, my scratch folder and `certs/window_report_from_logs.txt` show. I checked on 2026-12-23 that converting one to the other gives the same hash, so the two are the same code. A recheck run on a node prints the `74d4a1cb` one. The node logs in this folder were written **before** that line existed, so they do not say which version ran; the checker was last changed on 2026-12-23 (LEAF_GROUPS fix) before the runs in the table above, but that is my record, not something the logs prove. The t = 14 folder was re-run from the archive with the hashed checker on 2026-12-24: see "Re-check from the archive" below. **Update, checker input hardening:** the repaired `certify2.py` has sha256 `1c59a375ddf078e19d2edacc8df2de748fe7fabdba1956835b31e7d62f45045c` (Unix line endings; `e0d9219032d62dc70e8253ba16f2d120cd6d19298042b89f8fa2df673a63d1c4` with Windows line endings; it also fails a run that read no record, refuses unknown record fields, and reads gzip files as whole members only). Every run recorded in this README used the old file, `74d4a1cb…`, and none was repeated with the repaired one.
- `recheck.py` also decides which squares are closed. After the groups it compares the `excluded:` intervals the checker printed, for all 8 masks of each (t, case, L), with the whole admissible A_1 window `a1_range(t, case, L)` and prints CLOSED or OPEN with the A_1 values left. This replaces counting in the float-era table scripts (`gen/collect.py`, `gen/summarise.py`), which only chose the pictures. `python recheck.py --windows certs/*/recheck_t*.log` runs it on the committed logs without any checking: [certs/window_report_from_logs.txt](certs/window_report_from_logs.txt) lists 36 closed windows and t = 14 A0 L = 7 with one A_1 value left (46); the reviewer's hand count from the same logs also gave 36, and put 20 of them below the production caps (that split is theirs, I did not recompute it). An open window does not fail the run (a partial run is legitimate); `RECHECK_REQUIRE_CLOSED=1` makes it fail.
- Only the parsing and the arithmetic of this report were tested (the committed logs, and one small mask end to end in 2 s). It is computed, unreviewed.

**Re-check from the archive (2026-12-24, computed, unreviewed).** The archive `t14cuts2_gcs_t14_root_l2_leaf.tar.zst` (sha256 checked on the WSL copy and on the node) was unpacked on gcs-cent1 and `out/root` was checked again as dashboard test runs, all on 30 workers of a 32-core node, all passed with the same counts:

| test run | checker | certificates (0 failed) | claims (0 uncovered) | wall time |
|---|---|---|---|---|
| `recheck-t14-root-1` | Python `certify2.py` (`--recheck`) | 3,573,077 | 530 | 2,721 s in the last session (the run report says 50 min 30 s with hashing the inputs); 22,868 s of checker work |
| `recheck-t14-root-rust-fast` | Rust `certcheck`, fast mode (`--certs`) | 3,573,077 | 530 | 58 s (3,572,259 accepted by the fast path, 818 left to the exact function) |
| `recheck-t14-root-rust-exact` | Rust `certcheck`, exact mode (`--certs`) | 3,573,077 | 530 | 250 s |

- **Hashes of the Python run:** `certify2.py` `74d4a1cb…d14` (the Unix-line-ending hash above), `recheck.py` `38441073…6194`, inputs `f5e0858c77fe45feba428a1c032a6562684982e1a26e8396724be34610d26b78` (`inputs.txt` lists every file). The counts match the earlier run in the table above.
- **The Python run was interrupted once** (Spot preemption about 3 minutes in) and resumed from its saved groups under the same run id; the groups finished before the preemption were reused.
- **The timings are not a clean benchmark.** The Rust runs came after the Python run, so the 3.2 GB of files were already in the node's page cache; the Python time includes hashing the inputs (about 5 minutes); the Rust fast mode uses a floating-point path and only sends 818 certificates to exact arithmetic; the two checkers were written separately and nothing here compares them certificate by certificate. Roughly: Rust fast is about 47 times faster than the Python run's last session, Rust exact about 11 times.
- **Not understood:** the Rust runs print "Least negative proved bound: 0e0", which is not the value the Python checker prints. I did not look into it.
- **`out/hard` could not be re-checked.** Its 16 files are leaf-test outputs for t = 12 and 13 (the `.jsonl` files are empty or have 4 to 8 lines; the survivor lists are in the `.res.json` files), not saved certificates, and their records do not name a cell, so `recheck_run.py` refused them ("cannot tell which cell ... belongs to; not guessing"). The 110 → 106 row therefore still has no exact re-check.

What the checker verifies: each certificate's bound in exact rational arithmetic (section 9 of
the derivation), and for each claim that every initial pattern of every parity class is covered
by certificates and complete splits (section 10). It fails loudly on anything it cannot parse or
cover. A bound of exactly 0 is accepted only together with a positive multiplier on a strict
inequality of the cell, which is why "least negative proved bound" can print 0.0.

Where the certificate files are (about 5.8 GB of JSON lines, 2.3 GB packed):

| archive (WSL, `~/pisot-archives/t14cuts2-2026-12-23/`) | contents | sha256 |
|---|---|---|
| `t14cuts2_gcs_t14_root_l2_leaf.tar.zst` (1,018 MB) | gcs-cent1: `out/root` (t = 14 root, retries, level 2), `out/leaf`, `out/hard`, logs | `518731c9e5464939ac4df130b107b750d6f64dec30e325aa4f54e12ad59acc17` |
| `t14cuts2_west2_t15_L9_8_7_t16_L9_8_7.tar.zst` (385 MB) | aws-west2: `out/root_t15` (with level 2 at L = 7), `out/root_t16` (L = 9, 8, 7), logs | `5bef7ac517c5798099d31b24e0e82b9b9f9dcfb6730766cce589c212418b8a9e` |
| `t14cuts2_east1_t16_L11_10_t17_L8.tar.zst` (249 MB) | aws-east1: `out/root_t16` (L = 11, 10), `out/root_t17` (L = 8), logs | `f6ed13ef9269d7a9b6b734baaade748f68cdd76d13cea1a0c5036842dbcbc701` |
| `t14cuts2_east2_t17_L11_10_9_7.tar.zst` (174 MB) | aws-east2: `out/root_t17` (L = 11, 10, 9 and the finished part of L = 7), logs | `db8861977324f6d511d04420e57b304d53544a34bd4ffe281e5711ee74ee6a5d` |

Each archive holds the result folders and the logs of one node (`tar --zstd -xf`); `SHA256SUMS` is next to them. The same folders are still on the node disks under `~/t14run/t14cuts2/out/`. The copies were compared by sha256 with the files on the nodes before the nodes were released.

Real-unit tests (DERIVATION2 section 12): 0 failures in every structural and constraint check
on 937 units; 0 units excluded by the root search (710 units, eleven sets of polynomials, also
with the residue splits), by level 2 (480 units) and by the leaf search (937 units).

## 5. The barrier, and what to try next

**Root level, t = 14.** The squares that stay open have explicit point configurations that
satisfy every constraint of the family. [certs/witness_points_t14_L6.jsonl](certs/witness_points_t14_L6.jsonl)
lists one for each of the 27 (cell, class, A_1) that survived the q_5, q_7 search at L = 6 (2 of
them fell to q_11 later): 14 roots of Q, the roots of the companion, and the margin by which the
tightest constraint holds (up to 0.05 in logarithm). The first line is A0, L = 6, mask 0, A_1 =
39. A certificate of this family is a non-negative combination of the constraints, so it cannot
be negative at such a point: no choice of multipliers, and no further split of the kinds used
here, excludes it. The points are floating point; they are evidence, not proof, that the family
stops there. More auxiliary polynomials move the line a little (q_11: 2 of 27) and large ones
not at all.

**The line moves with t.** The smallest L closed here in all four cases is 7 at t = 14, 8 at
t = 15 (L = 7 is left with 10 branches) and 10 at t = 16 (L = 9 is left with 3 branches, L = 8
with 13). At t = 17, L = 10 is left with 5 branches and L = 11 with 3. The squares with the
t = 13 hours in them (L = 4, 5, 6) stay open at t = 14.

**The two families are not nested.** The production root caps exclude t = 17, A0, L = 11 and
B1, L = 10. This search leaves 3 and 4 branches there (A_1 = 94..96; A_1 = 61..63 and 306). So
the certificates here are not uniformly stronger: they are a second, different inequality.
Four isolated survivors at the top of the A_1 window at t = 17 (B1 L = 10 A_1 = 306, A1 L = 10
A_1 = 308, A0 L = 9 A_1 = 275, B1 L = 8 A_1 = 230) were not investigated and are counted as
alive.

**What I would try next, in this order.**

1. *Level 3.* Level 2 removed 93 to 95% of the pairs at L = 6 and 5, so depth works in this
   family, unlike the baseline's (wall 3). The third power sum of the roots is fixed by A_1, A_2,
   A_3; it needs one more relaxation of the kind in section 13 (y^3 is not concave on the whole
   interval, so the boxes must be split more finely).
2. *A faster search.* One branch at level 2 takes minutes in Python. A port of the checker and
   then the search to Rust is specified in [ops/PORT_BRIEF.md](ops/PORT_BRIEF.md). A driver that
   splits by A_1 from the start would also have saved hours here (ops/README, "long tails").
3. *The full lattice of congruences* between the values of Q at 0..4. Cheap, and it reaches the
   152 patterns the pair relations cannot touch. It cannot touch the patterns with all four
   counts even.
4. *The hard survivors* need something else: 106 of 110 pass every constraint here with their
   complete Q. They are near-units in the sense of this family.

## 6. What a reviewer should know

- **A coverage error in my own checker, found and fixed on 2026-12-23.** The first version gave
  a child pattern in the state "q divides Q" the parity class of its parent. That is wrong for
  q_8, q_12, q_16, q_24 (DERIVATION2 section 10). No test had caught it; I found it while
  writing the unit test for the larger polynomials. The main runs, level 2 and the leaf test
  declare only q_5 and q_7 and were not affected. Eight retry results that had used q_8 and
  q_12 were deleted and redone, and every number here comes from the corrected checker.
- **A leaf re-check that failed loudly, and why.** When I added ten root-only polynomials to the
  checker's table, leaf mode began to ask for a declared state of those as well, and the stored
  leaf certificates, which predate them, failed: 205 groups before I stopped the run
  ([certs/gcs-cent1/recheck_leaf_v1_failed.log](certs/gcs-cent1/recheck_leaf_v1_failed.log)).
  Leaf mode now uses the original thirteen polynomials (`LEAF_GROUPS` in `certify2.py`) and
  root mode the full table. The run reported in section 4 is the one after that change; it
  passed on all 531 groups. The tightest leaf certificate has bound −1.26·10⁻⁶, checked in
  exact arithmetic.
- **Two reporting errors in my own scripts, fixed the same day.** The table script skipped a
  mask whose jobs had not all finished, so a square could read "0 left" too early; it now counts
  such a mask as fully alive and says so. A crash inside the search used to lose a whole job; it
  is now recorded and the job is redone. A third, found on the last day: the level-2 table
  counted a parity class as alive when one of two retry files for it had failed and the other
  had succeeded. It could only over-count survivors. The corrected table has the same 202
  level-2 claims as the file the checker verified.
- **Checker and search share code** for the constraints. The real-unit tests are the independent
  evidence. An independent re-implementation of sections 8 to 10 from the derivation alone would
  be the proper review, and is the first step of the Rust brief.
- **Reviewer.** I wrote both the derivation and the checker, so another instance of the same
  model is not an independent reviewer. I suggest `hard-opus` or ASTRA.
- **A second implementation exists.** Another session wrote a checker in Rust from the
  derivation alone. It is not part of this pull request; its README reports how it
  compares with `certify2.py`. It shares no code with mine but comes from the same model, so it
  is code-independent and not model-independent. Its last runs were still going when this file
  was written, and none of the numbers here come from it.
- The polynomials other than q_5 and q_7 went through fewer real-unit tests (section 12 lists
  which).

## 7. Files, nodes, cost

| path | what |
|---|---|
| `certify2.py`, `recheck.py` | the exact checker and its parallel driver |
| `DERIVATION2.md` | the inequality, coverage, level 2, residues, what is not rigorous |
| `gen/` | float search (`rootgen.py`), drivers, retry passes, tables, unit tests, picture |
| `ops/` | node scripts, job recipes, lessons, the Rust brief |
| `data/` | the 937 real units, the t = 13 ledger weights |
| `certs/` | `summary.json`, `tables.md`, the heat map, claims, tables and logs per node, witness points, and `sample_t14_L8.tgz` (one whole cell with its certificates) |

| node | what ran on it | state now | the node's own budget estimate, last read |
|---|---|---|---|
| gcs-cent1 | t = 14: root search (the baseline's windows and the full range), retries, level 2, leaf test, hard survivors, real-unit tests, the float screens | stopped and parked | $6.56 of $30 at the first stop |
| aws-west2 | t = 15, L = 9, 8, 7 with level 2 at L = 7; t = 16, L = 9, 8, 7 | stopped and parked | $4.81 of $30 |
| aws-east1 | t = 16, L = 11, 10; t = 17, L = 8; real-unit tests for the larger polynomials and the residue splits | stopped and parked | $14.12 of $30 |
| aws-east2 | t = 17, L = 11, 10, 9 and part of L = 7 | stopped and parked | $14.37 of $30 |

The estimate is the node's own guard figure for its current budget period (it counts 1.35 times
the hourly rate) and includes whatever else the node did in that period. The sum is about $40.

Each node was stopped with the project's `stop.sh <cluster> --yes`, which parks it;
`start.sh <cluster>` brings it back with its disk.

One mistake of mine at the end: I stopped gcs-cent1 at about 11:34 UTC on 2026-12-23 while the
other session's Rust checker was 23 minutes into a run on it. I started the node again four
minutes later (it has a new address), started that run again from the beginning with that
session's own script, unchanged, and left its interrupted logs in `~/t14port/logs_interrupted_1134/`
on the node. That run ended at 12:02 UTC with exit status 0 on all six
folders. At 12:14 UTC the node was idle, so I removed the stay-up marker and stopped it again;
its own estimate then read $6.34.

What I changed on the nodes and left in place:

- `PISOT_BUDGET_USD=30` on aws-east1 (it was 15) and on aws-east2; the old files are next to
  `/etc/pisot/node.env` as `node.env.bak-cap30`.
- `PISOT_HOLD=1` on aws-east2 (old file `node.env.bak-hold1`). All four nodes are on hold now.
  aws-east1 normally runs with `PISOT_HOLD=0`: put that back before it should take queue work.
- The stay-up markers are removed on all four.
- Everything of mine on a node is under `~/t14run/`. Nothing under `/opt/pisot` was touched, and
  no file of the repository was changed.
