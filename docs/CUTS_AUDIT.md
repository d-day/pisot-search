# Audit of cuts, exclusions and tree cuts

*Audited 2026-12-26 against `origin/main` (`98075e8`).*\
*Audience: any researcher or frontier model handed this repository.*

This page maps every rule the trace −2 Pisot minimality search uses to skip work, trim its search tree, or reject candidate polynomials.\
It separates what is certified from what is unreviewed, lists every proposed cut that can still work, and records every tested dead end.

The search tries to prove no Pisot polynomial of trace −2 has degree below `38` (`D(2) = 38`), starting with units (`|c_0| = 1`, `d ≤ 37`).\
It rules out candidates in three stages: skipping whole blocks before searching, pruning branches inside `enum_q.c`, and testing surviving polynomials in `pisot_solver.py`.

Key terms used below:

- **Pisot polynomial:** a monic integer polynomial with one root outside the unit circle and all other roots strictly inside it.\
  Its **trace** is the sum of its roots (so trace −2 means the second coefficient is `+2`).
- **Unit and non-unit:** a unit has constant term `|c_0| = 1`; a non-unit has `|c_0| ≥ 2`.
- **Cell:** one `(t, case, δ, L)` block of the search grid.\
  Here `t` is the half-degree, `case` (`A` or `B`) and `δ` (`0` or `1`) pick the symmetry class (`A0`, `A1`, `B0`, `B1`), and `L` is the leading coefficient of the auxiliary polynomial `Q`.
- **Survivor:** a complete polynomial `Q` that passes the tree search and stage-2 filters and must be tested for Pisot lifts `P`.
- **Certificate:** an exact rational or integer inequality that proves a cell or branch holds no Pisot polynomial.

Snapshot of where the search stands:

- **Certified today:** rows `t = 2..13` (`308` cells, `510,855` survivors, `0` Pisot units found) are locked in [`docs/certified_rows.json`](certified_rows.json).\
  That closes unit degrees `d ≤ 29` plus `A13 δ=1` (`d = 30`).
- **Four open caveats on `t ≤ 13`:** two `t = 13` cells (`B13.1.7` slice `125` and `B13.1.8` slices `141–143`) need rerunning after the `PR #128` Φ₃ fix (`#349`).\
  Four active mechanisms (`A.6`, `A.9`, `A.10`, `A.13`) have never been reviewed, six older active mechanisms (`A.14`–`A.19`) were missing from the review list until now, and several `enum_q.c` rounding margins are measured in floating point rather than proved.
- **Open search space:** rows `t = 14..17` have `116` open unit cells after active caps (`t = 13` took `1,676` core-hours, growing about `8×` per row).\
  Non-units (`|c_0| ≥ 2`, `branch_b.py`, `#295`) are unsearched.
- **What is progressing:** root-coordinate certificates (`PR #184`, `rust/certsearch/`, `rust/certcheck-fast/`, draft `PR #258`) are the only viable cut actively advancing.\
  Zero cluster jobs are running right now; `claims-stage2-1`, `claims-t14-6`, and the independent review (`#215`) remain open.
- **Ground truth vs stale snapshots:** read [`docs/certified_rows.json`](certified_rows.json), `muse-resume/pipeline/q_search_results.jsonl`, and `muse-resume/pipeline/ledger/`.\
  Do not trust [`certificates/trace2_partial_certificate.json`](../certificates/trace2_partial_certificate.json) (stops at `t = 9–10`) or [`docs/DESIGN_SUMMARY.md`](DESIGN_SUMMARY.md) (stops at partial `t = 12–13`) for live coverage.

---

## 1. Ground truth: what is certified

This section states what the project currently treats as proved or empty, and how strong the evidence is.\
Each claim keeps its level separate: analytic proof draft, computer-assisted, measured, or computed without independent review.

| Claim | Scope | Level |
|---|---|---|
| No negative-trace Pisot | `d ≤ 15` | Computer-assisted |
| `P_1` unique, trace −1 units | `d = 16` | Computer-assisted |
| Degree-9 extension | `d ≤ 17` | Unreviewed |
| `L = 1` uniqueness | `k = 1, 2, 3` | Reviewed once |
| All-Pisot degree and `\|c_0\|` | `d ≤ 37` | Proof draft |
| Trace −2 units `t = 2..11` | `254` cells | Certified, caveats |
| Trace −2 units `t = 12` | `26` cells | Certified, caveats |
| Trace −2 units `t = 13` | `28` cells | Certified, caveats |
| Trace −2 units `t = 14..17` | `116` cells | Open |
| Trace −2 non-units | `d = 16..37` | Unsearched |

Exact files and caveats for each row:

- **No negative-trace Pisot (`d ≤ 15`):** all negative traces, units and non-units, in [`docs/trace-minus-1-proof/pisot-minimum.pdf`](trace-minus-1-proof/pisot-minimum.pdf).\
  Unrefereed paper draft backed by two independent programs and three checks.
- **`P_1` unique at `d = 16` (trace −1 units):** `290` unconditional unit tasks (`L ≥ 1`) in [`certificates/trace1_d16_certificate.json`](../certificates/trace1_d16_certificate.json).\
  `804` of `805` cases are empty and one recovers `P_1`; non-units at `d = 16` are separate.
- **Degree-9 extension (`d ≤ 17`, all negative traces):** `832,197` parity-matched pairs, units and non-units, in [`analysis/degree16-extension/README.md`](../analysis/degree16-extension/README.md).\
  Finds `P_1` and a degree-17 unit `P17`; unreviewed (`C.1`, `#303`) and needs independent derivation plus Sturm-sequence replication.
- **`L = 1` uniqueness (`k = 1, 2, 3`):** all monic unit denominators (`d ≤ 16, 38, 72`) in [`docs/ASTRA-Round-2.md`](ASTRA-Round-2.md) §3 and `cyclo2.py`.\
  Reviewed once by Fable (`A.4`, no gap); `k = 1, 2` were redone independently (`16,085` cases), while `k = 3` was only counted again.
- **All-Pisot degree bound and `|c_0| ≤ 11`:** analytic proof draft in [`docs/ASTRA_RESULTS.md`](ASTRA_RESULTS.md) §3 (unrefereed, Section C of `docs/FABLE_REVIEW.md`).\
  Gives `β < 12` and `|P(0)| ≤ 11` for trace −2 Pisot numbers at `d ≤ 37`.
- **Trace −2 units `t = 2..11` (`d ≤ 25`, plus `A11 δ=1` `d = 26`):** `254` cells and `5,086` survivors in [`docs/certified_rows.json`](certified_rows.json) under `caps_mode=certified`.\
  The `t ≤ 11` caps are backed by `81` exact certificates (`A.10`, unreviewed), and the search used `enum_q.c` double-precision prunes (`A.6`, unreviewed).
- **Trace −2 units `t = 12` (`d = 26–28`):** `26` cells and `51,471` survivors (`22` by recheck) in [`docs/certified_rows.json`](certified_rows.json).\
  Three hard `A12 δ=1 L=2` survivors were settled by `A.9` (`astra_candidates`, unreviewed); `B12 δ=1` Φ₃ slices were rechecked off-dashboard (`0` polynomials found).
- **Trace −2 units `t = 13` (`d = 28–30`):** `28` cells and `454,298` survivors (`1,140` by recheck) in [`docs/certified_rows.json`](certified_rows.json).\
  Open caveats: `B13.1.7` (slice `125`) and `B13.1.8` (slices `141–143`) predate the `PR #128` Φ₃ fix (`#349`), the `A.12` leaf error at `t = 13` is measured (`78%` of margin) rather than proved, and `A.6` and `A.9` are unreviewed.
- **Trace −2 units `t = 14..17` (`d = 30–37`):** `116` open cells (`27`, `30`, `33`, `26` per row) with `0` ledger records.\
  `93` of `263` cells in `t = 12..17` are skipped by `ASTRA_EXCL_L` (`A.1`, reviewed once) and `ROOT_EXCL_L` (`A.13`, unreviewed).
- **Trace −2 non-units (`|c_0| ≥ 2`, `d = 16..37`):** `c_0 ∈ {±2..±11}` in [`muse-resume/pipeline/branch_b.py`](../muse-resume/pipeline/branch_b.py).\
  Unsearched (`#295`); pilot `c_1` windows and the `c_0 ≤ -10` kill are unverified (`muse-resume/handoff_verify2/nonunit/REPORT.md`).

---

## 2. Whole-cell exclusions

A whole-cell exclusion rules out an entire `(t, case, δ, L)` block before `enum_q.c` ever runs.\
[`muse-resume/pipeline/worker.py`](../muse-resume/pipeline/worker.py) applies active exclusions in `l_cap()` and its main task loop.

| Exclusion | Active | Review |
|---|---|---|
| Degree scope `d ≤ 37` | Yes | Scope rule |
| `L = 1` uniqueness | Yes | Reviewed once |
| Old `CLAIMED` caps | Yes (`t ≤ 11`) | Unproven |
| `ASTRA_EXCL_L` caps | Yes | Reviewed once |
| `81` low-`t` certs | No | Unreviewed |
| `ROOT_EXCL_L` caps | Yes | Unreviewed |
| Root-coord certs | No | Same-vendor only |

Details for each exclusion:

- **Degree scope (`d ≤ 37`):** skips `14` grid squares (`t = 17`, `A1`, `L = 2..15`, which have `d = 38`) via `degree_d(...) > d_max` in `worker.py`.\
  This defines the search target rather than proving a theorem.
- **`L = 1` cyclotomic uniqueness (`A.4`):** skips `L = 1` at every `t` via `range(2, 61)` in `worker.py` and `cyclo2.py`.\
  Reviewed once by Fable (no gap); valid only for `worker.py`'s defaults (`k = 2, d ≤ 37` or `k = 1, d ≤ 15`).
- **Old claimed `L` caps (`CLAIMED`, `A.10`):** covers `164` squares (`t = 8..17`) in `worker.py`, sourced from `analysis/subagent1_cap_lp.py`.\
  Only active in practice at `t ≤ 11` because `ASTRA_EXCL_L` is tighter above that; `muse-resume/handoff_verify2/caps/REPORT.md` found all nine caps unproven, and the `81` low-`t` certificates below replace them.
- **ASTRA whole-branch caps (`ASTRA_EXCL_L`, `A.1`):** skips `78` of `263` tasks in `t = 12..17` (`23` thresholds, `48` exact rational certificates in `docs/ASTRA-branches.zip`).\
  Reviewed once by Fable (cross-vendor from ASTRA, no gap); a second reviewer is low priority.
- **`81` low-`t` exact certificates (`A.10`, `PR #117`):** covers all `40` cells in `t = 2..11` in `analysis/astra/caps_low_witnesses.json`, strictly tighter than `CLAIMED` everywhere (`50` extra grid squares).\
  Not wired into `worker.py`; generated by Fable with ASTRA's method, so it needs a non-Fable reviewer.
- **Root-bound caps (`ROOT_EXCL_L`, `A.13`, `PR #146`):** skips `15` more tasks in `t = 14..17` (bringing active skips to `93` of `263`) via `140` exact certificates (`old`, `circ`, `disc`) in `analysis/root_caps/`.\
  Never reviewed (`#348`); Fable wrote both the math and checker, and review is requested from ASTRA in [`docs/ASTRA_REVIEW_ROOT_CAPS.md`](ASTRA_REVIEW_ROOT_CAPS.md).
- **Root-coordinate certificates (`PR #184`):** covers `19` new grid squares (`21` counting `14 A0 L=7` with the baseline and `17 A1 L=11` at `d = 38`) in `analysis/root_coordinate_cuts/certs/summary.json`, closing `t = 14 L = 7, 8`, `t = 15 L = 8, 9`, and `t = 16 L = 10, 11`.\
  Proposed only (pink outline on dashboard, not skipped by `worker.py`); `hard-opus` reviewed `PR #184` ("sound as far as checked", same vendor as author), and independent ASTRA review of `DERIVATION2.md` and `rust/certcheck/` is open (`#215`).

Two structural notes on cap tables:

- **Non-nested families:** `ROOT_EXCL_L` and root-coordinate certificates use different inequalities.\
  `ROOT_EXCL_L` closes `t = 17 A0 L = 11` and `B1 L = 10`, where root-coordinate certificates still leave `3` and `4` branches.
- **Non-production tables:** `WEAKER` and `--caps-mode large` in `worker.py` are not used for proof runs.\
  `PISOT_EXCLUSIONS` filters cells only during test runs.

---

## 3. Active cuts and verifiers

Every mechanism below runs by default in the production search (`enum_q.c` v0.9, `q_search.py`, and `pisot_solver.py`).\
All `15` active items are now listed in [`docs/FABLE_REVIEW.md`](FABLE_REVIEW.md) Section A (`A.2`, `A.3`, `A.5`–`A.9`, `A.11`, `A.12`, and newly catalogued `A.14`–`A.19`).

### 3.1 In-tree prunes

In-tree prunes run inside `enum_q.c` while building the coefficients of `Q`, cutting branches before they reach full depth.\
A bad prune here could silently hide a real Pisot polynomial.

Math terms used in this subsection:

- **Discriminant (`disc Q`):** a number measuring how close the roots of `Q` are; small or zero discriminant forbids distinct roots.
- **Energy-LP (Cohn–Kumar):** a linear program that lower-bounds the pairwise root-repulsion energy from partial coefficients.
- **Toeplitz and Verblunsky:** moment matrices and reflection numbers that test whether a positive measure can match the known moments.
- **Fincke–Pohst:** an integer lattice search that checks whether any integer completion lies inside an ellipsoidal energy ball.
- **Garner / CRT:** computing an exact big integer by combining remainders modulo many `62`-bit primes.

| Item | Cut | Review |
|---|---|---|
| `A.14` | Base derivative chain | Not reviewed |
| `A.6` | Energy-LP and Toeplitz | Never reviewed |
| `A.8` | Mass-moment prefix prune | Reviewed once |
| `A.11` | Endpoint-first cut | Reviewed once |
| `A.3` | Endpoint-dual cut | Reviewed once |
| `A.7` | Φ₃ forced `Q(1) = 0` | Gap fixed |
| `A.5` | Integer-lattice tail | Reviewed once |
| `A.12` | Leaf discriminant test | Fixed, reviewed |
| `A.15` | Leaf factored AM-GM | Not reviewed |
| `A.16` | Mod-2 parity `par_B0` | Math proved |
| `A.17` | Shared `A1B0` tree | Not reviewed |

Exact code, switches, arithmetic, and measured effect for each in-tree cut:

- **`A.14` — Base derivative chain and v0.2/v0.3 prunes:** `rec()`, `mode_whole_lb()`, `cur_q0_floor`, and `cur_q4_floor` in `enum_q.c` (`ENUM_Q_MODE=RAW` keeps only `y`/`w`/`u`).\
  Acts on every mode and cell using exact `__int128` for `EW_n` and `AU_n`, plus double-precision root finding with unproved guards (`rr[i]-rr[i-1] < 1e-8`, `rr[n-1] >= 4 - 1e-10`, leaf `|hv[i]+c| <= 1e-13`, `ceil(high*L - 1e-7)`).
- **`A.6` — Energy-LP, Toeplitz/Verblunsky, and v0.5 tail penalty:** `vb_prepare`, `ck_c_interval`, `vb_ck_mode_lb`, `vb_levinson`, `vb_toep_mode_lb`, `tp_node_prepare`, and `tp_pen` (`ENUM_Q_VB=0`, `ENUM_Q_TAIL=0`, `ENUM_Q_TOEP_GATE=0.80`).\
  Acts on every non-`RAW` mode using exact `__int128` moments and `long double`/`double` evaluation.\
  Margins: `1e-6` relative, `1 - alpha^2 < -1e-9L` for infeasibility, bail at `< 1e-3L`.\
  Cut nodes by `~45×` at `t = 10` and `2.1–3.2×` more in v0.5 (growth per `t` fell from `~39×` to `~10×`).\
  Never reviewed (`#347`); `A.5`, `A.8`, and `A.11` depend on it.
- **`A.8` — ASTRA mass-moment prefix prune:** `astra_mode_prune` and `astra_dfs` (auto on at `L ≥ 7`; `ENUM_Q_ASTRA`, `ENUM_Q_ASTRA_BUDGET=32`, `ENUM_Q_ASTRA_MIN_N=2`, `ENUM_Q_ASTRA_RATIO=0.85`).\
  Acts at `L ≥ 7` in all cases using double precision with `1e-5` and `1e-6` slacks.\
  Reviewed once by Fable (no gap in the argument; `24,325` exact replays had `0` wrong prunes; floating-point margins measured, not proved).
- **`A.11` — ASTRA endpoint-first 1D cut and `B1` parity rule:** `ep_cf_` in `tp_node_prepare` and `ep_ready_` in `rec()` (`ENUM_Q_EP_CUT=0` disables).\
  Acts on `B1` for `u ∈ {2, 3, 4}` at any `ENUM_Q_TRACE`, using exact `__int128` `href` and double QR projection (`1e-5` on `S`, `1e-9` in `err`).\
  Reviewed once by Fable (`PR #367`, 2026-12-25, no gap; identical on `27` cells; margins measured, not proved).
- **`A.3` — ASTRA endpoint-dual cut (`M = N`, `11` charges `λ`):** `ed_init`, `ed_prepare`, and `ed_cut` (`ENUM_Q_ENDPOINT_DUAL=0/1/2`, default `2`).\
  Acts on `B1` with `trace_k == 2` at depths `1..t-1` in double precision (`val < -1e-6`, `F` raised by `1 + 1e-6`).\
  Cuts `28.3%` of depth-1 prefixes (`4.3–6.4×` fewer nodes on `B1` with `A.11`); reviewed once by Fable (`312,345` exact checks, rounding `750,000×` below margin, measured not proved).
- **`A.7` — MUSE Φ₃ forced `Q(1) = 0` at depth `1`:** `phi3_forces_q1_zero` and `force_q1_zero` in `rec()`.\
  Acts on `B1` with `trace_k == 2` at depth `1` (`val < -1e-5`, `F` raised by `1 + 1e-6`), fixing `E_t` on `16–22%` of surviving depth-1 slices.\
  `PR #128` fixed a missing factor of `2` (`(μ/2) log L → μ log L`); the fix is unreviewed and `2` `t = 13` cells still need rerunning (`#349`).
- **`A.5` — Integer-lattice tail and quadratic rows (`k = n+1..2t-1`):** `lat_cf_`, `lat_prune`, `lat_dfs`, and `lat_check_leaf` (`ENUM_Q_LAT=0`, `ENUM_Q_LAT_U=3`, `ENUM_Q_LAT_QUAD=1`, `ENUM_Q_LAT_SLACK=15`, `ENUM_Q_LAT_BUDGET=64`).\
  Acts on every non-`RAW` mode for `u ∈ {2, 3}` with double QR and Newton rows (`1e-11`, `1e-5`, `1e-4` guards).\
  At `t = 10`: `38.8%` fewer nodes (`24%` wall) on `A1B0`, `21.9%` (`7.7%` wall) on `B1`.\
  Fable reviewed it (no gap given `A.6`; `31,849` exact replays, `0` wrong; rounding `16%` of allowance, measured not proved).
- **`A.12` — Leaf whole-polynomial AM-GM discriminant test:** step `4` of `rec()` and `leaf_ld_certified` (`enum_q.c` v0.9, `PR #173`).\
  Acts at every non-`RAW` leaf; when double precision would reject, exact CRT/Garner integer arithmetic computes a certified upper bound `ld_x ≥ log|disc Q|`.\
  Prevents losing real Pisot units from `t = 14` (`6` were lost before v0.9).\
  Opus reviewed it at `PR #173`; `t = 13` is measured (`78%` of margin), other leaf double steps are unchanged.
- **`A.15` — Leaf factored AM-GM (`h_m`, degree `≤ 3`, `m ∈ {3,4,5,6,7,8,9,10,12,14,18}`):** `lf_reject` (`ENUM_Q_LEAF_FACTORED=0` disables).\
  Acts at every non-`RAW` leaf using exact `__int128` divisibility, `long double` `Q'(y_w)`, and the `A.12` certified discriminant on rejection.\
  Cuts about `90%` of Python/SymPy filter time (`98.5 s → 8.4 s` on trace −1); not reviewed.
- **`A.16` — Mod-2 parity rule for Case B, `δ = 0` (`2 | Q(0)` and `2 | Q(4)`):** `par_B0` in `enum_q.c` and `q_search.py`.\
  Acts on standalone `B0` (`!smode` or `sm_nS == 0`) with exact integer parity, cutting half of `B0` leaves and raising `base_q_floor` to `2`.\
  Proved in `muse-resume/handoff_verify2/caps/REPORT.md` §4; code implementation not reviewed.
- **`A.17` — Shared `A1B0` tree rule:** `MODE_A1B0` in `enum_q.c` and `_enum_q_mode` in `q_search.py`.\
  `A1` runs the tree and prunes only when `min(lb_A1, lb_B0) > F0` and both cases are infeasible (`q_floor = min(A1_floor, 2)`), so `B0` filters `A1`'s `qcache` instead of searching again; not reviewed.

### 3.2 Filters and survivor verifiers

After `enum_q.c` emits complete `Q` polynomials, stage-2 filters discard impossible ones and stage-1 verifiers test whether any survivor lifts to a real Pisot polynomial `P`.\
Errors here can only matter if a real Pisot polynomial is wrongly marked empty.

Math terms used in this subsection:

- **Resultant:** an integer that equals zero exactly when two polynomials share a common root.
- **Bareiss algorithm:** exact integer matrix elimination that computes determinants without floating-point rounding.
- **Schur–Cohn test:** an exact integer recursion that counts how many roots of a polynomial lie outside the unit circle.
- **LLL:** lattice basis reduction used to shrink an integer search box before branch-and-bound enumeration.

| Item | Verifier | Review |
|---|---|---|
| `A.18` | Stage-2 Python filters | Not reviewed |
| `A.2` | ASTRA exact verifier | Reviewed once |
| `A.9` | Leftover direct test | Never reviewed |
| `A.19` | LLL certifier and C loop | Partial (`V1`) |

Exact code, arithmetic, and review status for each verifier:

- **`A.18` — Stage-2 prefilter, factored AM-GM, and `Z[ω]` Φ₃ filter:** `prefilter_rejects`, `whole_lb`, `amgm_filter`, and `phi3_integrality_lb` in `muse-resume/pipeline/q_search.py`.\
  Uses exact Bareiss `disc_Q`, exact `Fraction` inside the `1e-9` margin zone, SymPy `ZZ` factorization, and `mpmath`, including `B1` parity `2/res` and Φ₃ `2/gcd(a,b)`; not reviewed.
- **`A.2` — ASTRA exact residue-simplex verifier:** `analysis/astra/verify.py` and `astra_exact` in `muse-resume/pipeline/pisot_solver.py` (`STAGE1_ASTRA=0`, `PISOT_ASTRA_CAP=2000`).\
  Default first check using exact rational arithmetic (`Fraction`, integer powers, shifted PSD determinant); settles over `99%` of survivors in milliseconds (median `1–12` prefixes).\
  Reviewed once by Fable (no gap; `5,142` planted units had `0` lost), but Fable is not independent because `A.9` builds on it.
- **`A.9` — Direct test of ASTRA's leftover candidates (`PR #103`):** `decide_astra_candidates` and `roots_outside_unit_circle` in `muse-resume/pipeline/pisot_solver.py`.\
  Uses exact integer Schur–Cohn counting on `(2z + 1)P` plus a `60`-digit `mpmath` root check; settled all `110` hard `t = 12–13` survivors (including `23` LLL-undecided at `20M`) in `32` core-minutes.\
  Written by Fable and never reviewed (`#344`), blocking independent certification of `t = 12–13`.
- **`A.19` — LLL interval branch-and-bound certifier and C loop:** `method='lll'` in `muse-resume/pipeline/pisot_solver.py` (`PISOT_INLINE_LLL_NODES=1000000`, `STAGE2_INLINE_LLL=0`) and opt-in `bb_walk.c` (`bb_engine='c'`, test runs only).\
  Uses `60`-digit `mpmath` checks plus a double-precision interval walk (`-1e-6` slack, drift-free since `PR #156`).\
  `bb_walk.c` settled the `110` hard survivors in `892 s` (`7` left to a `20G` pass).\
  Opus 5.5 reviewed `bb_walk.c` and the drift fix in [`docs/reviews/shrinkwrap_V1_verifier_c_loop.md`](reviews/shrinkwrap_V1_verifier_c_loop.md); outer LLL table construction, `ranges` widening, and `rem_max` are not reviewed.

---

## 4. Proposed cuts that can still work

This section tracks every proposed cut that has not been ruled out, so nothing viable is forgotten.\
As of 2026-12-26 (`job.py list --all`), zero cut or search jobs are running on the cluster and all nodes are idle or stopped.

| Cut | Status | Priority |
|---|---|---|
| Root-coord certs and sweeps | Stalled | High |
| Root-coord level `3` | Not started | High |
| Root-coord congruences | Not started | Medium |
| `ENUM_Q_CUBE_PAIR` | On by default (v2) | Medium |
| Soft Φ₃ / Φ₄ / Φ₆ charges | Not started | Medium |
| Joint `Q(0)·Q(4)` cap | Not started | Low |
| `ENUM_Q_AWALK` integer walk | Parked (`#71`) | Decision |
| Pure `A1` margin check (`C4`) | Not started | Low |
| `ENUM_Q_TP_FAST` flag | Parked in C | Decision |
| `enum_q.c` engineering speed | Not started | Medium |
| Basis-change tree | Research | High |
| Verifier routing and gaps | Not started | Low |
| Extended Case-A walk | Closed (`#171`) | Kill/park |
| Factor-100 prompt | Draft | High |
| Non-unit branch (`\|c_0\| ≥ 2`) | Unstarted | Scope |

Exact locations, measured or expected gains, and next steps for each proposal:

- **Root-coordinate certificates, Rust sweeps, and `claims.py`:** lives in `analysis/root_coordinate_cuts/` (`PR #184`), `rust/certsearch/` (`PR #189`, `PR #212`, `PR #247`), draft `PR #258`, [`docs/T14_T15_MULTINODE_PLAN.md`](T14_T15_MULTINODE_PLAN.md), and issues `#215`, `#216`, `#345`.\
  Proposes `19–21` new closed squares (`t = 14..17`), a `97.3×` exact leaf cut, `14–20×` level-2 reduction, `~150×` Rust root search, and `~47×` fast checking.\
  `claims-t14-2` checked `~12.2M` certificates.\
  Next steps:
  - Fix `claims-t14-6` (stopped, exit `3–4`).
  - Run `claims-stage2-1` (stopped; `~36 GB` in S3, `~27` stage-2b cells unsearched).
  - Review and merge `PR #258`.
  - Get independent non-Anthropic review (`#215`).
  - Add more trace −2 units to `units1.json` (`#216`, currently only `1`).
  - Request approval to wire the caps into `worker.py`.
- **Root-coordinate level `3` (third power sum `Σ y_i^3`):** lives in `analysis/root_coordinate_cuts/README.md` §5.1 and issues `#185`, `#346`.\
  Level `2` cut `93–95%` of `(A_1, A_2)` pairs at `t = 14 L = 5–6`; next step is deriving a piecewise concave/convex relaxation of `y^3` on sub-boxes and prototyping on `t = 14 L = 6` level-2 survivors.
- **Root-coordinate full congruence lattice (`Δ^k U(0) ≡ 0 mod k!`):** lives in `analysis/root_coordinate_cuts/DERIVATION2.md` §14, `README.md` §5.3, and `#185`.\
  Reaches `152` of `610` surviving patterns untouched by `m3a`/`m3b`/`m4` (cannot touch `39` all-even patterns); run a cheap offline check on the `610` patterns before implementing.
- **Cube-pair cut (`ENUM_Q_CUBE_PAIR`):** built into `enum_q.c` (`cp_prepare`, `cp_cut`), on by default since `ENUM_Q_VERSION = 2`, from `analysis/cube-pair/`, `PR #43`, `PR #107`, and `#345`.\
  Measured `−37.2%` nodes and `−37.1%` CPU on `8` heavy `t = 13 B1` windows (`−54%` to `−61%` at `L = 7`) with identical outputs.\
  Next steps: propose a whole-cell test run on `B13.1.5` or `B13.1.6`, certify or make exact its `-1e-5` margin, and check residual value if root-coordinate cuts close `t = 14 L = 7`.
- **Soft Φ₃ / Φ₄ / Φ₆ charge at depth and multi-site forced `Q(y_0) = 0` (`y = 2, 3`):** lives in [`docs/INTEGER_LATTICE_TAIL.md`](INTEGER_LATTICE_TAIL.md) §3, [`docs/OPTIMIZATION_REVIEW_2.md`](OPTIMIZATION_REVIEW_2.md), [`docs/DESIGN_SUMMARY.md`](DESIGN_SUMMARY.md) §4.2, and `#346`.\
  Dropped after `PR #20` §1–§2; estimated `0.5–0.7` in `log D` per candidate across all cases (`A0`, `A1`, `B0`, `B1`), ready to prototype behind an env flag.
- **Joint `Q(0)·Q(4)` cap (`e_k` of `y_j(4 - y_j)`):** lives in [`docs/OPTIMIZATION_REVIEW_2.md`](OPTIMIZATION_REVIEW_2.md) item `4`, [`docs/DESIGN_SUMMARY.md`](DESIGN_SUMMARY.md) §4.1, and `#346`.\
  In `enum_q.c`, `B0` already has `ext = 0` in `vb_ck_logD` and `ck1` couples endpoints in `A1`, `B1`, and `A0`, so run a cheap offline check on saved prefixes to see if `ck0 + ext` ever beats `ck1`.
- **ASTRA adaptive energy screen and capped walk (`ENUM_Q_AWALK`):** closed `PR #71`, closed `PR #67`, branches `feat/astra-walk-optin` and `docs/astra-batch1-scaling-t14-t16`, release `archive-astra-bundles-2026-12-21`, and issues `#297`, `#345`.\
  Measured `−44%` to `−70%` nodes on `A0`/`B0` and `−30%` to `−39%` on `A1B0` at `t = 10–13 L = 2`, but the header refuses `L^(2t-1) > 2^72` (unsupported at `t = 14 L ≥ 7`, `t = 15–16 L ≥ 6`, `t = 17 L ≥ 5`).\
  Decision needed (`#345`): extend arithmetic past `2^72` and review premises, or confirm kill.
- **Tighter in-tree bound for `A δ=1` at `L = 4–6` (`C4`):** lives in `analysis/survivor_stats/FABLE_ANALYSIS.md` §8 and `#346`.\
  Only `0.01%` to `1.4%` of `A13 δ=1 L=4–6` emitted `Q` pass leaf AM-GM, though many are kept alive by `B0` in `MODE_A1B0`; dump rejected leaves with `LB/F0` margins offline first.
- **`ENUM_Q_TP_FAST` (double-precision tail-penalty path):** merged off by default in `enum_q.c` (`PR #42`, `#345`).\
  Measured `+10.6%` nodes/s and `−8.7%` to `−9.9%` wall time at `t = 11–13` with bit-identical survivors; needs a decision in `#345` to either review error padding and enable or delete the dead flag.
- **Pure `enum_q.c` engineering speedups:** incremental `CN` in `tp_build`, gating `hz_extend` to `n + 1 ≤ t - 2 && 2*(n + 1) - 1 > t`, and secant root starts ([`docs/OPTIMIZATION_REVIEW_2.md`](OPTIMIZATION_REVIEW_2.md) items `2–3`, [`docs/DESIGN_SUMMARY.md`](DESIGN_SUMMARY.md) §4.3).\
  Estimated `5–25%` wall-clock gain with zero mathematical risk; verify with a byte-identical node and survivor gate.
- **Basis-change tree (`(Q(0), Q(1), Q(2))` plus lattice enumeration):** lives in [`docs/FABLE_OPTIMIZATION_RESULTS.md`](FABLE_OPTIMIZATION_RESULTS.md) §5, [`docs/CLAUDE_PRUNING_PROPOSALS.md`](CLAUDE_PRUNING_PROPOSALS.md) §6.3, and `#346`.\
  Hard research direction attacking the projection bottleneck of prefix enumeration `(E_1..E_n)`; bundle into the Factor-100 prompt (`#185`).
- **Verifier routing and support-aware gap positivity:** lives in `analysis/survivor_stats/FABLE_ANALYSIS.md` §2.2 and §4.2.\
  Low-priority verifier speedup (skip LLL in Case A; LLL-first in Case B when `L·F0 ≥ 3` and `|Q(0)| ≥ 2`; gap polynomials `g(y) = (y - a)(y - b)`); revisit if `t = 14` hits Case A walk caps.
- **Extended Case-A walk:** closed `PR #171`, branch `analysis/case-a-extended-walk`, and `#345`.\
  Cut `91` hard Case A survivors from `1,808` candidates to `0`, but soundness is a conjecture and `A.9` supersedes it; keep parked unless `A.9` fails review.
- **Factor-100 frontier-model prompt:** issues `#183`, `#185`, and branch `astra/prompt-kit-185`.\
  Aims to break the `~8×` per-row growth for `t = 14..17`; attach this audit, finish the `#185` checklist, and send.
- **Non-unit branch (`|c_0| ≥ 2`):** `muse-resume/pipeline/branch_b.py`, [`docs/CLAUDE_PRUNING_PROPOSALS.md`](CLAUDE_PRUNING_PROPOSALS.md) §1–§2, branch `hanna/nonunit-expansion-plan`, and `#295`.\
  Required for unconditional `D(2) = 38` (beyond units), with finite `|c_0| ≤ 11`; needs a new one-root-below-0 enumerator, certified `c_1` windows, and a scope decision (`#295`), while `d = 16, 17` non-units are covered if `C.1` (`#303`) passes review.

---

## 5. Dead ends and disproved ideas

This section lists every tested idea that failed, slowed down the search, or hit a mathematical barrier.\
Do not spend compute or researcher time retrying any item here without a genuinely new mathematical mechanism.

### 5.1 Tree and enumerator dead ends

| Idea | Outcome | Record |
|---|---|---|
| Fixed-factor `S`-mode branching | Worse nodes | `FABLE_OPTIMIZATION_RESULTS.md` |
| Lagrange dual-basis clipping | Slower | `archive-2026-12` |
| Bottom-up `Q(1+v)` box | Much larger | `archive-2026-12` |
| Naive `\|Q(1)\| = 1` proof gate | Disproved | `ASTRA_RESULTS.md` |
| Mass-moment DFS at `L < 7` | Slower | `DESIGN_SUMMARY.md` |
| Separate `A1` and `B0` trees (`C6`) | Worse nodes | `C6_STEP3.md` |
| Prefix ASTRA walk (`C1`, `C2`) | Too wide | `FABLE_ANALYSIS.md` |
| Tighter `s` top-`q_1` cut (`C3`) | Dead | `FABLE_ANALYSIS.md` |
| Box-constrained real tail QP | `0.000` gain | `INTEGER_LATTICE_TAIL.md` |
| `A0` endpoint-dual (`z = +1`) | `0` prunes | `DESIGN_SUMMARY.md` |
| Narrow tail width gate | Net loss | `DESIGN_SUMMARY.md` |
| Extra tail / dense CK bank | Slower | `INTEGER_LATTICE_TAIL.md` |
| `vb_levinson` to `double` | Negligible | `DESIGN_SUMMARY.md` |
| `-ffast-math` compiler flag | Unsafe | `OPTIMIZATION_REVIEW_2.md` |
| Congruence filters on `Q` alone | Impossible | `CLAUDE_PRUNING_PROPOSALS.md` |
| In-tree moment-grid checking | No pruning | `CLAUDE_PRUNING_PROPOSALS.md` |
| Shifted Newton / interlacing | Redundant | `INTEGER_LATTICE_TAIL.md` |
| Case symmetry / partner `S` | Dead | `CLAUDE_PRUNING_PROPOSALS.md` |
| Global Blaschke degree bound | `d ≥ 11` only | `CLAUDE_PRUNING_PROPOSALS.md` |
| Unit-side leaf lemmas (`PR #14`) | `0` nodes saved | `CLAUDE_PRUNING_PROPOSALS.md` |
| Non-unit sign choice / `\|c_0\| = 2` | No saving | `CLAUDE_PRUNING_PROPOSALS.md` |
| `SPOTLIGHT` ordering mode | Heuristic | `PR #140`, `PR #161` |
| Trace −3 piggyback (`#296`) | Out of scope | `PR #60`, `#345` |
| θ lower bound (`θ ≥ 2`) | `L = 2` only | `OUTSIDE_PRUNING_NOTE.md` |
| Meet-in-the-middle on `P` | No reversal bound | `OUTSIDE_PRUNING_NOTE.md` |
| Irreducibility filter | Cannot change results | `OUTSIDE_PRUNING_NOTE.md` |

Measured results and exact reasons for failure:

- **Fixed-factor `S`-mode branching (`Q = h_S Q_rem`):** `B9 δ=1 L=4` went from `8.43M` to `11.14M` nodes (`docs/FABLE_OPTIMIZATION_RESULTS.md` §5, `ENUM_Q_F`/`ENUM_Q_S`, `factor_branch2.py`).\
  `|Q_rem(1)|` stays unknown until the leaf in prefix coordinates, and `4,148` of `5,086` survivors are irreducible.
- **Lagrange dual-basis clipping inside `(E_1..E_t)`:** `B9 δ=1 L=4` gave `1.04×` nodes and `0.85×` wall speed (`archive-2026-12:docs/archive/DUAL_BASIS_NOTES.md` §2).\
  Exact Cohn–Kumar bounds on `Q(0..3)` still cannot shrink the wide projection of the thin `Q(1)` slab onto early prefixes.
- **Bottom-up `Q(1+v)` enumeration (Bernstein–Cauchy):** depth-2 box was `~2.2M` versus `534` in v0.4.1 (`archive-2026-12:docs/archive/DUAL_BASIS_NOTES.md` §3).\
  The Bernstein ellipse wraps around `y = 4` where `|Q(4)|` is large and hides `c_2, c_3, ...` until the end.
- **Naive `|Q(1)| = 1` as a proof gate:** disproved by `A11 δ=1 L=2`, which has `Q(1) = 0` (`docs/ASTRA_RESULTS.md` §5, `archive-2026-12:docs/archive/README.md`).\
  Counterexample-hunting heuristic only, never an exact filter.
- **ASTRA mass-moment DFS below `L = 7`:** `B10 δ=1 L=4` gave `−0.6%` nodes and `+4%` wall time (`docs/DESIGN_SUMMARY.md` §3, `docs/INTEGER_LATTICE_TAIL.md`).\
  Mass moments depend on unknown coefficients of `P`, leaving interval width `2L·F0` too wide below `L = 7`.
- **Separate `A1` and `B0` trees (`C6`):** `t = 11 L = 6` gave `+8.5%` nodes and `−14%` time because `A1` alone is `48%` of the shared tree (`analysis/survivor_stats/C6_STEP3.md`, `FABLE_ANALYSIS.md` §8.2).\
  Drew stopped `C6` as a dead end on 2026-12-23.
- **Prefix ASTRA verifier (`C1`) and top-`L` walk cap (`C2`):** `1,571` survivors stayed mixed after `6` coefficients and `55%` died at levels `2–13` (`analysis/survivor_stats/FABLE_ANALYSIS.md` §8.1, `wkp-b13d0-L7L8`).\
  Level-1 range width is `2–4.3` at `L = 7`; shrinking below `1` needs near-exact leaf resultants and discriminants.
- **Tighter bound in `s` cutting top `q_1` columns (`C3`):** top columns hold valid AM-GM survivors (`analysis/survivor_stats/FABLE_ANALYSIS.md` §8).\
  Exact prefix integrality needs `4s/L < 1`, where no survivors live.
- **Box-constrained real tail QP:** median gain `0.000` (`docs/INTEGER_LATTICE_TAIL.md`, `docs/DESIGN_SUMMARY.md` §3).\
  The unconstrained real minimizer already sits inside the Maclaurin box; only integrality bites.
- **`A0` endpoint-dual (`z = +1`):** `ed_prunes = 0` (`docs/DESIGN_SUMMARY.md` §3).\
  Negative `c_1` pushes roots away from `+1`.
- **Narrow-range tail width gating (`ENUM_Q_TP_MIN_W > 1`):** net loss on `B1` and neutral or worse on `A1B0` (`docs/DESIGN_SUMMARY.md` §3, `docs/INTEGER_LATTICE_TAIL.md`).\
  Tail and endpoint-first cuts save Newton root-finding even on `1–3` candidates.
- **Extra tail bank members, dense CK bank, and `M ≠ 2N` tail:** neutral or much slower in the `t = 13` knob sweep (`docs/INTEGER_LATTICE_TAIL.md`).\
  Extra per-node work outweighs the tiny node drop.
- **`vb_levinson` in `double`:** `vb_levinson` is only `1.1%` of CPU in `gprof` (`docs/DESIGN_SUMMARY.md` §3).\
  It runs once per accepted node, not per candidate.
- **`-ffast-math` compiler flag:** rejected as unsafe (`docs/DESIGN_SUMMARY.md` §3, `docs/OPTIMIZATION_REVIEW_2.md` §6).\
  Breaks `1e-6`/`1e-9` prune margins and `isfinite` guards.
- **Congruence filters on `Q` alone:** mathematically impossible except existing `2 | Q(0)` in `B0` (`docs/CLAUDE_PRUNING_PROPOSALS.md` §5.1).\
  Every palindromic or anti-palindromic integer `D` with `D(0) = 0` equals `P* - sP` for some integer `P`.
- **In-tree moment-grid checking:** about `10^5` grid points at `j = 10`, growing until `j ≈ 50` (`docs/CLAUDE_PRUNING_PROPOSALS.md` §5.2).\
  Moment body volume `(2W√π)^j / √(j!)` vastly exceeds lattice cell volume `L^(-j)`.
- **Shifted Newton/Maclaurin, interlacing, and root separation:** zero new pruning (`docs/INTEGER_LATTICE_TAIL.md`).\
  Already implied by the exact derivative-chain `E`-interval.
- **Symmetry folding across `A0`/`A1`/`B0`/`B1` or partner `S = P* + sP`:** dead (`docs/CLAUDE_PRUNING_PROPOSALS.md` §5.3–§5.4).\
  `z → -z` flips trace sign, and `S` loses the fixed mass budget `W` for units.
- **Global analytic degree bounds (Blaschke plus power sums):** reaches only `d ≥ 11` at `β = 3, L = 2` (`docs/CLAUDE_PRUNING_PROPOSALS.md` §5.5).\
  Far below `d = 38`.
- **Unit-side leaf lemmas (`PR #14` §4):** hits `0–7` of `5,086` survivors and saves `0` tree nodes (`docs/CLAUDE_PRUNING_PROPOSALS.md` §4).\
  Acts only at the leaf, where `4,148` of `5,086` survivors are irreducible.
- **Non-unit sign choice `D = P* - sign(c_0)P` and `|c_0| = 2` sieve:** candidate ratio `0.5–2.3×` with `~10^24` raw Salem candidates at `t = 17` (`docs/CLAUDE_PRUNING_PROPOSALS.md` §1–§2).\
  Smaller `L` widens the off-circle root range proportionally; still useful for the mass identity `W + 2a = -(m + 1)/(m - 1)` and monic `|c_0| = 2`.
- **`SPOTLIGHT` mode (`PR #140`, `PR #161`):** heuristic ordering only (`#345`).\
  Cannot certify emptiness; proposed to kill.
- **Trace −3 piggyback (closed `PR #60`, `#296`):** branch `hanna/trace3-piggyback-doc`, proposed to kill in `#345`.\
  Not proof-grade as-is (`B1` cuts and caps are `k = 2`-specific) and reaches only `d ≤ 37` against `D(3) = 72`.
- **Outside note, 2026-12-31 (three rows above):** triaged in [`reviews/OUTSIDE_PRUNING_NOTE.md`](reviews/OUTSIDE_PRUNING_NOTE.md).\
  A θ bound is implied above `L = 2`; the reversal of `P` has no power-sum bound; every Pisot polynomial is already irreducible.

### 5.2 Root-coordinate barriers

| Idea | Outcome | Record |
|---|---|---|
| Trace-free resultant bound | Killed | `root_coordinate_cuts/README.md` |
| PSD Toeplitz in root coords | Killed | `root_coordinate_cuts/README.md` |
| Prime `q_N` (`N > 30`) | Dead | `T14_T15_MULTINODE_PLAN.md` |
| Pair congruences `m3a`/`m3b`/`m4` | `0 / 25` cut | `DERIVATION2.md` §14 |
| More search at `t = 14 L ≤ 6` | Barrier | `witness_points_t14_L6.jsonl` |
| Leaf test on `110` hard | `110 → 106` | `root_coordinate_cuts/README.md` |

Exact evidence for each root-coordinate barrier:

- **Trace-independent lower bounds on resultant square `n`:** `|n| = 1` on `97` of `937` real Pisot units across all four cases, including `P_2` itself (`analysis/root_coordinate_cuts/README.md` §2a).\
  Any bound `|n| > 1` must use trace −2 specifically.
- **PSD Toeplitz and localizing matrices in root coordinates:** unknowns are real roots in `(0, 4)` with positive residues (`analysis/root_coordinate_cuts/README.md` §2c).\
  Their moment matrices are automatically PSD, so PSD cuts add nothing.
- **Large prime auxiliary polynomials (`q_N`, prime `N > 30`):** `0` violations on `327` survivors, with margins growing (`5.0`, `10.8`, `47.9` for `N = 43, 67, 163`) in `analysis/root_coordinate_cuts/README.md` §2 and [`docs/T14_T15_MULTINODE_PLAN.md`](T14_T15_MULTINODE_PLAN.md).\
  Larger degrees only loosen the log resultant slack.
- **Three mod `3` / mod `4` pair relations (`m3a`, `m3b`, `m4`):** `0` of `25` excluded at `t = 14 L = 6` (`T14CUTS_M3=1`, off by default, `analysis/root_coordinate_cuts/DERIVATION2.md` §14).\
  Sound, but too weak alone; the full congruence lattice is still untested.
- **More search or larger node caps at root-level `t = 14 L ≤ 6`:** `27` explicit feasible point configurations satisfy every current constraint (`analysis/root_coordinate_cuts/certs/witness_points_t14_L6.jsonl`, [`docs/T14_T15_MULTINODE_PLAN.md`](T14_T15_MULTINODE_PLAN.md)).\
  Non-negative combinations of the same constraints cannot be negative at a feasible point.
- **Root-coordinate leaf test on the `110` hard survivors:** reduced `110 → 106` in float output only, not re-checked (`analysis/root_coordinate_cuts/README.md` §1, §2f).\
  Hard survivors are near-units in this family and pass almost every constraint.

---

## 6. Review backlog and verification gates

This section orders the unreviewed production claims by risk and gives the exact local checks anyone can run without a cluster proposal.

### 6.1 Production review priority

1. **`A.6` (`#347`):** energy-LP, Toeplitz, and tail-penalty bounds (`enum_q.c` v0.4/v0.5, `PR #1`).\
   Runs on every node, written by Fable, needs a non-Fable reviewer.
2. **`A.13` (`#348`):** `ROOT_EXCL_L` `15` whole-cell caps (`analysis/root_caps/`, `PR #146`).\
   Live in `worker.py`, written by Fable, review requested from ASTRA.
3. **`A.7` (`#349`):** rerun `B13.1.7` (slice `125`) and `B13.1.8` (slices `141–143`) after `PR #128`, plus independent review of the `PR #128` fix.
4. **`A.9` (`#344`):** `decide_astra_candidates` (`muse-resume/pipeline/pisot_solver.py`, `PR #103`).\
   Settled `t = 12–13` hard survivors, written by Fable, needs a non-Fable reviewer.
5. **`A.10` (`#344`):** `81` low-`t` certificates (`analysis/astra/caps_low_witnesses.json`, `PR #117`) replacing unproven `CLAIMED` at `t ≤ 11`.\
   Made by Fable, needs a non-Fable reviewer.
6. **`A.14`–`A.19`:** newly catalogued active production mechanisms (base `enum_q.c` float guards, `lf_reject`, `par_B0`, `MODE_A1B0`, `q_search.py` filters, outer LLL table and box setup in `pisot_solver.py`).
7. **Measured floating-point margins:** `A.3`, `A.5`, `A.8`, `A.11`, and `A.12` (at `t = 13`) still rest on empirical rounding measurements rather than proofs.
8. **Second-vendor confirmation:** `A.2` (Fable built `A.9` on it) and proposed `PR #184` / `rust/certcheck/` (`#215`, Fable and Opus are the same vendor).

### 6.2 Local checks

All commands below run locally without a cluster proposal.

```bash
# Build enum_q and run self-tests (WSL)
bash cluster/build_linux.sh

# Full unit test suite and repository checks (secrets, ledger, survivors, fleet, docs)
make test
make check

# Trace -1 parity gate (420/420 exact parity; recovers P_1) and solver self-test
python3 muse-resume/pipeline/bench_trace1.py
python3 muse-resume/pipeline/pisot_solver.py --self-test

# Exact certificate and cut verification scripts
python3 analysis/astra/caps_check.py witnesses          # A.1 (48 ASTRA caps)
python3 analysis/astra/caps_check.py low                # A.10 (81 low-t certs)
python3 analysis/astra/l1_check.py formulas             # A.4 (L = 1 sieve)
python3 analysis/astra/verify.py certificates/trace2_partial_certificate.json  # A.2
python3 analysis/astra/ed_check.py engine               # A.3 (endpoint-dual)
python3 analysis/astra/lat_check.py prunes              # A.5 (lattice tail)
python3 analysis/test_v04_bounds.py                     # A.6 (energy-LP / tail penalty)
python3 analysis/enum_cuts/phi3_check.py                # A.7 (Phi3 weight)
python3 analysis/enum_cuts/astra_moment_check.py planted # A.8 (mass-moment prune)
python3 analysis/test_recertify.py                      # A.9 + A.19 (verifier)
python3 analysis/astra/leaf_check.py                    # A.12 (leaf discriminant)
python3 analysis/root_caps/check_caps.py witnesses      # A.13 (140 root-bound certs)
python3 analysis/exclusion_library/build_library.py --check
python3 cluster/certify_rows.py --check
```

### 6.3 Cluster evaluation rule

Any test or benchmark over the Pisot search grid must run on the dashboard via `cluster/ops/evaluate.py` (`analysis/reference_cells.json`), `cluster/ops/job.py`, or `cluster/ops/test.sh`.\
Send Drew a proposal first following [`docs/TEST_RUNS.md`](TEST_RUNS.md), and record finished benchmarks in [`analysis/bench_history.py`](../analysis/bench_history.py) (`benchmarks/history.jsonl`).
