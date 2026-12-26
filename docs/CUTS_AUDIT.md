# Comprehensive audit of cuts, exclusions, and tree cuts

*Audited 2026-12-26 against `origin/main` (`98075e8`).*
*Audience: any researcher or frontier model handed this repository.*

This document is the single map of what the trace −2 Pisot minimality search (`D(2) = 38`, units `|c_0| = 1`, `d ≤ 37`) trusts today, what is certified, what is still unreviewed, what proposed cuts can still work, and what has already failed.

## Plain-English summary

The search rules out candidate polynomials at three stages: skipping whole `(t, case, δ, L)` cells before searching, pruning branches inside the `enum_q.c` coefficient tree, and settling surviving complete `Q` polynomials in `pisot_solver.py`.

- **What is certified today:** rows `t = 2..13` (308 cells, 510,855 survivors, 0 Pisot units found) are locked in [`docs/certified_rows.json`](certified_rows.json), closing unit degrees `d ≤ 29` plus `A13 δ=1` (`d = 30`).
- **Four open proof-grade caveats on `t ≤ 13`:** two `t = 13` cells (`B13 δ=1 L=7` slice 125; `B13 δ=1 L=8` slices 141–143) need rerunning after the PR #128 Φ₃ fix (`#349`); four production mechanisms (`A.6`, `A.9`, `A.10`, `A.13`) have no independent review; six older production mechanisms (`A.14`–`A.19`) were previously unlisted on the review checklist; and several `enum_q.c` margins are measured in floating point rather than proved.
- **What is open:** rows `t = 14..17` (116 open unit cells after active caps; `t = 13` took 1,676 core-hours, growing ~8× per row), plus non-units (`|c_0| ≥ 2`, `branch_b.py`, `#295`).
- **What is progressing:** root-coordinate certificates (PR #184 + Rust `certsearch`/`certcheck-fast` + PR #258 `claims.py`) are the only viable cut actively advancing, but no cluster job is running right now; `claims-stage2-1`, `claims-t14-6`, and the independent review (`#215`) remain open.
- **Do not re-read stale snapshots as ground truth:** [`certificates/trace2_partial_certificate.json`](../certificates/trace2_partial_certificate.json) stops at `t = 9–10`, and [`docs/DESIGN_SUMMARY.md`](DESIGN_SUMMARY.md) stops at `t = 12–13` partial; read [`docs/certified_rows.json`](certified_rows.json), `muse-resume/pipeline/q_search_results.jsonl`, and `muse-resume/pipeline/ledger/` instead.

---

## 1. Ground truth: what is taken as certified (and its exact scope)

Each claim below keeps its evidentiary level separate: **proven** (analytic proof draft), **computer-assisted** (exact or certified arithmetic), **measured** (empirical bound on samples), or **computed, unreviewed** (machine-checked arithmetic whose derivation lacks independent review).

| Claim | Scope | Ground-truth file | Level & caveats |
|---|---|---|---|
| **No negative-trace Pisot at `d ≤ 15`** | All negative traces, units and non-units | [`docs/trace-minus-1-proof/pisot-minimum.pdf`](trace-minus-1-proof/pisot-minimum.pdf) | Computer-assisted draft (unrefereed); two independent programs, three checks |
| **`P_1` unique at `d = 16` (trace −1, units)** | Units `|c_0| = 1`, unconditional `L ≥ 1`, 290 tasks | [`certificates/trace1_d16_certificate.json`](../certificates/trace1_d16_certificate.json) | Computer-assisted; 804/805 empty, uniquely `P_1`; non-units at `d = 16` excluded separately |
| **Degree-9 extension (`d ≤ 17`, all negative traces)** | Units and non-units, 832,197 pairs | [`analysis/degree16-extension/`](../analysis/degree16-extension/README.md) | **Computed, unreviewed** (`C.1`, `#303`); finds `P_1` and a degree-17 unit `P17`; needs independent derivation and Sturm-sequence replication |
| **`L = 1` uniqueness (`k = 1, 2, 3`)** | All monic unit denominators (`d ≤ 16, 38, 72`) | [`docs/ASTRA-Round-2.md`](ASTRA-Round-2.md) §3, `cyclo2.py` | Computer-assisted; reviewed once by Fable (`A.4`, no gap); `k = 1, 2` redone independently (16,085 cases); `k = 3` only counted again |
| **All-Pisot degree bound & `|c_0| ≤ 11`** | All trace −2 Pisot numbers at `d ≤ 37` | [`docs/ASTRA_RESULTS.md`](ASTRA_RESULTS.md) §3 | Analytic proof draft (unrefereed, Section C); gives `β < 12`, `|P(0)| ≤ 11` |
| **Trace −2 units `t = 2..11` (`d ≤ 25`, `A11 δ1` `d = 26`)** | 254 cells, 5,086 survivors, `caps_mode=certified` | [`docs/certified_rows.json`](certified_rows.json) | Certified empty; `t ≤ 11` caps backed by 81 exact certs (`A.10`, unreviewed); uses `enum_q` double prunes (`A.6` unreviewed) |
| **Trace −2 units `t = 12` (`d = 26–28`)** | 26 cells, 51,471 survivors (22 by recheck) | [`docs/certified_rows.json`](certified_rows.json) | Certified empty; 3 hard `A12 δ1 L2` survivors settled by `A.9` (`astra_candidates`, unreviewed); `B12 δ1` Φ₃ slices rechecked off-dashboard (0 Q) |
| **Trace −2 units `t = 13` (`d = 28–30`)** | 28 cells, 454,298 survivors (1,140 by recheck) | [`docs/certified_rows.json`](certified_rows.json) | Certified empty **with open caveats**: `B13.1.7` (slice 125) and `B13.1.8` (slices 141–143) predate PR #128 Φ₃ fix (`#349`); `A.12` leaf error at `t = 13` is measured (78% of margin), not proved; `A.6`, `A.9` unreviewed |
| **Trace −2 units `t = 14..17` (`d = 30–37`)** | 116 open cells (27, 30, 33, 26) after active caps | [`docs/certified_rows.json`](certified_rows.json) | **Open (0 ledger records)**; 93 of 263 cells in `t = 12..17` excluded by `ASTRA_EXCL_L` (`A.1`, reviewed once) + `ROOT_EXCL_L` (`A.13`, unreviewed) |
| **Trace −2 non-units (`|c_0| ≥ 2`, `d = 16..37`)** | `c_0 ∈ {±2..±11}` | [`muse-resume/pipeline/branch_b.py`](../muse-resume/pipeline/branch_b.py) | **Unsearched** (`#295`); pilot `c_1` windows and `c_0 ≤ -10` kill are unverified (`handoff_verify2/nonunit/REPORT.md`) |

---

## 2. Whole-cell exclusions (before `enum_q` runs)

A cell is one `(t, case, δ, L)` quadrant.
[`muse-resume/pipeline/worker.py`](../muse-resume/pipeline/worker.py) applies exclusions in `l_cap()` and its main loop.

| # | Exclusion | Active in `worker.py`? | Scope / blocks removed | Where it lives | Review & independence status |
|---|---|---|---|---|---|
| 1 | **Degree scope (`d ≤ 37`)** | Yes | 14 squares (`t = 17, A1, L = 2..15`, `d = 38`) | `degree_d(...) > d_max` in `worker.py` | Definition of search scope; not a theorem |
| 2 | **`L = 1` cyclotomic uniqueness** | Yes | `L = 1` at every `t` (column left of map) | `range(2, 61)` in `worker.py`; `cyclo2.py` | **Reviewed once** (`A.4`, ASTRA → Fable, no gap); valid only for `worker.py` defaults (`k = 2, d ≤ 37`, or `k = 1, d ≤ 15`) |
| 3 | **Old claimed `L` caps (`CLAIMED`)** | Yes (`t ≤ 11` only in practice) | 164 grid squares (`t = 8..17`); only active cap at `t ≤ 11` | `CLAIMED` in `worker.py`; `analysis/subagent1_cap_lp.py` | **Unproven as stated** (`A.10`, `handoff_verify2/caps/REPORT.md`); covered completely by #5 below |
| 4 | **ASTRA whole-branch caps** | Yes | **78 of 263** tasks in `t = 12..17` (23 thresholds, 48 exact rational certs) | `ASTRA_EXCL_L` in `worker.py`; `docs/ASTRA-branches.zip` | **Reviewed once** (`A.1`, ASTRA → Fable, no gap; cross-vendor); second reviewer low priority |
| 5 | **81 low-`t` exact certificates** | **No** (`worker.py` unchanged) | `t = 2..11`, all 40 cells; strictly tighter than `CLAIMED` everywhere (50 extra grid squares) | `analysis/astra/caps_low_witnesses.json` (PR #117) | **Certified, not independently reviewed** (`A.10`, Fable using ASTRA's method); needs non-Fable reviewer |
| 6 | **Root-bound caps (`ROOT_EXCL_L`)** | Yes (since PR #146) | **15 more tasks** in `t = 14..17` (total 93/263); 140 exact certs (`old`/`circ`/`disc`) | `ROOT_EXCL_L` in `worker.py`; `analysis/root_caps/` | **Computed, NOT reviewed** (`A.13`, `#348`); Fable wrote both math and checker; review requested from ASTRA ([`ASTRA_REVIEW_ROOT_CAPS.md`](ASTRA_REVIEW_ROOT_CAPS.md)) |
| 7 | **Root-coordinate certificates** | **No** (proposed only; pink outline on dashboard) | **19 new grid squares** (21 incl. `14 A0 L7` with baseline + `17 A1 L11` `d = 38`); closes `t = 14 L = 7, 8`, `t = 15 L = 8, 9`, `t = 16 L = 10, 11` | `analysis/root_coordinate_cuts/certs/summary.json` (PR #184) | **Computed, unreviewed independently** (`#215`); `hard-opus` reviewed PR #184 (same vendor as author: "sound as far as checked"); needs ASTRA review of `DERIVATION2.md` & `certcheck` |

- **Non-nested families:** root-coordinate certificates (#7) and root-bound caps (#6) are distinct inequalities; #6 closes `t = 17 A0 L = 11` and `B1 L = 10`, where #7 leaves 3 and 4 branches.
- **Unwired proof-cap tables:** `WEAKER` and `--caps-mode large` exist in `worker.py` for non-production runs only; `PISOT_EXCLUSIONS` is used for test-run cell filtering.

---

## 3. Active in-tree cuts and survivor verifiers (on by default)

Every mechanism below runs by default in production (`enum_q.c` v0.9, `q_search.py`, `pisot_solver.py`).
All 15 items are now tracked in [`docs/FABLE_REVIEW.md`](FABLE_REVIEW.md) Section A (`A.2`, `A.3`, `A.5`–`A.9`, `A.11`, `A.12`, and newly catalogued `A.14`–`A.19`).

### 3.1 Inside `enum_q.c` (search-tree prunes)

| ID | Cut / Mechanism | Code & env switch | Scope | Arithmetic | Measured effect | Review status |
|---|---|---|---|---|---|---|
| **A.14** | **Base derivative chain & v0.2/v0.3 exact prunes** (`y`/`w`/`u` bounds, Schur–Hermite & Schur `[0,4]` disc caps, `F0`-coupled `Q0`/`Q4` floors, v0.6.2 lifted intervals) | `rec()`, `mode_whole_lb()`, `cur_q0_floor`, `cur_q4_floor` (`ENUM_Q_MODE=RAW` keeps only `y`/`w`/`u`) | Every mode & cell | Exact `__int128` for `EW_n`, `AU_n`; **double** root finding (`rr[i]-rr[i-1] < 1e-8`, `rr[n-1] >= 4-1e-10`, leaf `|hv[i]+c| <= 1e-13`, `ceil(high*L-1e-7)`) | Foundation of v0.1–v0.3 search | **Not reviewed** (newly listed as `A.14`; float root-separation & sign-alternation guards unproved) |
| **A.6** | **Energy-LP (Cohn–Kumar bank `M = N..3N+2`), Toeplitz/Verblunsky feasibility & bound, v0.5 affine tail penalty** | `vb_prepare`, `ck_c_interval`, `vb_ck_mode_lb`, `vb_levinson`, `vb_toep_mode_lb`, `tp_node_prepare`, `tp_pen` (`ENUM_Q_VB=0`, `ENUM_Q_TAIL=0`, `ENUM_Q_TOEP_GATE=0.80`) | Every non-RAW mode & cell | Exact `__int128` moments & rows; `long double` / `double` evaluation (`1e-6` rel margin, `1-alpha^2 < -1e-9L` infeas, bail `< 1e-3L`) | v0.4: **~45×** fewer nodes (`t = 10`); v0.5: **2.1–3.2×** fewer nodes; growth/t `~39× → ~10×` | **NEVER REVIEWED** (`#347`); written by Fable; `A.5`, `A.8`, `A.11` depend on it |
| **A.8** | **ASTRA mass-moment prefix prune** (Fourier minorant + chord + Levinson DFS) | `astra_mode_prune`, `astra_dfs` (auto on at `L ≥ 7`; `ENUM_Q_ASTRA`, `_BUDGET=32`, `_MIN_N=2`, `_RATIO=0.85`) | `L ≥ 7`, all cases & `t` | Double precision with fixed slacks (`1e-5`, `1e-6`) | Cuts high-`L` branches; dead below `L = 7` | **Reviewed once** (ASTRA → Fable, no gap in argument; 24,325 exact replays 0 wrong; margins **measured, not proved**) |
| **A.11** | **ASTRA endpoint-first 1D integer cut & B1 parity rule** | `ep_cf_` in `tp_node_prepare`, `ep_ready_` block in `rec()` (`ENUM_Q_EP_CUT=0`) | `B1` only, `u ∈ {2, 3, 4}`, any `ENUM_Q_TRACE` | Exact `__int128` `href`; double QR projection & interval (`1e-5` on `S`, `1e-9` in `err`) | Cuts `B1` near leaves (combined with A.3: 4.3–6.4× fewer nodes) | **Reviewed once** (2026-12-25, ASTRA → Fable, PR #367, no gap; 27 cells parity; margins **measured, not proved**) |
| **A.3** | **ASTRA endpoint-dual cut** (`M = N`, 11 charges `λ`) | `ed_init`, `ed_prepare`, `ed_cut` (`ENUM_Q_ENDPOINT_DUAL=0/1/2`, default `2`) | `B1` only, `trace_k == 2`, depth `1..t-1` | Double (`val < -1e-6`, `F` raised `1+1e-6`) | 28.3% of depth-1 prefixes; **4.3–6.4×** fewer nodes on `B1` | **Reviewed once** (ASTRA → Fable, no gap; 312,345 exact checks, rounding `750,000×` below margin; **measured, not proved**) |
| **A.7** | **MUSE Φ₃ forced `Q(1) = 0`** at depth 1 | `phi3_forces_q1_zero`, `force_q1_zero` in `rec()` | `B1` only, `trace_k == 2`, depth 1 | Double (`val < -1e-5`, `F` raised `1+1e-6`) | Forces `E_t` uniquely on 16–22% of surviving `B1` depth-1 slices | **Gap found & fixed** (PR #128 fixed `(μ/2) log L → μ log L`); fix unreviewed; **2 `t = 13` cells still need rerun** (`#349`) |
| **A.5** | **Integer-lattice tail + quadratic rows `k = n+1..2t-1`** (Fincke–Pohst sphere decoding) | `lat_cf_`, `lat_prune`, `lat_dfs`, `lat_check_leaf` (`ENUM_Q_LAT=0`, `_U=3`, `_QUAD=1`, `_SLACK=15`, `_BUDGET=64`) | Every non-RAW mode, `u ∈ {2, 3}` | Double QR & Newton rows with running magnitude error (`1e-11`, `1e-5`, `1e-4`) | **−38.8% nodes / −24% wall** (`A1B0`), **−21.9% / −7.7%** (`B1`) at `t = 10` | **Reviewed once** (PR #20 → Fable, no gap given `A.6`; 31,849 exact replays 0 wrong; rounding up to 16% of allowance at `t = 17`, **measured**) |
| **A.12** | **Leaf whole-polynomial AM-GM discriminant test** | Step 4 of `rec()`, `leaf_ld_certified` (`enum_q` v0.9, PR #173) | Every non-RAW mode, leaf `n = t` | Double filter; rejections re-decided by **exact CRT/Garner integer upper bound** (`ld_x ≥ log|disc Q|`) | Prevents losing real Pisots from `t = 14` (6 units were lost before v0.9); negligible wall cost | **Gap found, fixed & reviewed by Opus** (PR #173); open: `t = 13` is measured (78% of margin), not proved; `smode` & other leaf double steps unchanged |
| **A.15** | **Leaf factored AM-GM** (`h_m`, deg ≤ 3, `m ∈ {3,4,5,6,7,8,9,10,12,14,18}`) | `lf_reject` (`ENUM_Q_LEAF_FACTORED=0`) | Every non-RAW mode, leaf `n = t` | Exact `__int128` divisibility; `long double` `Q'(y_w)`; uses A.12 certified discriminant on rejection | Cuts ~90% of Python/SymPy filter time (`98.5s → 8.4s` on trace −1) | **Not reviewed** (newly listed as `A.15`; discriminant input fixed in PR #173) |
| **A.16** | **Mod-2 parity rule for Case B, δ = 0** (`2 | Q(0)`, `2 | Q(4)`) | `par_B0` in `enum_q.c` (and `q_search.py`) | Standalone `B0` only (`!smode` or `sm_nS == 0`) | Exact integer parity | Cuts half of `B0` leaves and tightens `base_q_floor = 2` | **Proved in `handoff_verify2/caps/REPORT.md` §4**; newly listed as `A.16` in `FABLE_REVIEW.md` |
| **A.17** | **Shared `A1B0` tree rule** | `MODE_A1B0` in `enum_q.c`, `_enum_q_mode` in `q_search.py` | `A1` searches; `B0` filters `A1`'s `qcache` | Prunes only when `min(lb_A1, lb_B0) > F0` and both A1/B0 infeasible; `q_floor = min(A1_floor, 2)` | Avoids building separate `B0` tree | **Not reviewed** (newly listed as `A.17`) |

### 3.2 Stage-2 filters & Stage-1 survivor verifiers (`q_search.py`, `pisot_solver.py`)

| ID | Verifier / Filter | Code & env switch | Arithmetic | Role & effect | Review status |
|---|---|---|---|---|---|
| **A.18** | **Stage-2 whole-poly prefilter & exact factored AM-GM + `Z[ω]` Φ₃ filter** | `prefilter_rejects`, `whole_lb`, `amgm_filter`, `phi3_integrality_lb` in `q_search.py` | Exact Bareiss `disc_Q` + exact `Fraction` in `1e-9` margin zone + SymPy ZZ factorization + `mpmath` | Filters emitted `Q` into AM-GM survivors; includes B1 parity `2/res` and Φ₃ `2/gcd(a,b)` | **Not reviewed** (newly listed as `A.18`) |
| **A.2** | **ASTRA exact residue-simplex verifier** | `analysis/astra/verify.py`, `astra_exact` in `pisot_solver.py` (`STAGE1_ASTRA=0`, `PISOT_ASTRA_CAP=2000`) | Exact integer / rational arithmetic (`Fraction`, integer powers, shifted PSD determinant) | Default first check; settles >99% of survivors in milliseconds (median 1–12 prefixes) | **Reviewed once** (ASTRA → Fable, no gap; 5,142 planted units 0 lost); Fable not independent because `A.9` builds on it |
| **A.9** | **Direct test of ASTRA's leftover candidates** | `decide_astra_candidates`, `roots_outside_unit_circle` in `pisot_solver.py` (PR #103) | Exact integer Schur–Cohn count on `(2z+1)P` + 60-digit `mpmath` root check | Settled all 110 hard `t = 12–13` survivors (incl. 23 LLL-undecided at 20M) in 32 core-min | **NEVER REVIEWED** (`#344`); written by Fable; blocks independent certification of `t = 12–13` |
| **A.19** | **LLL + interval branch-and-bound certifier & opt-in C loop** | `pisot_solver.py` method `lll` (`PISOT_INLINE_LLL_NODES=1000000`, `STAGE2_INLINE_LLL=0`), `bb_walk.c` (`bb_engine='c'`, test runs only) | 60-digit `mpmath` setup & leaf check; double interval walk (`-1e-6` slack, drift-free per-depth sums since PR #156) | Fallback when ASTRA walk hits cap; `bb_walk.c` settled the 110 hard survivors in 892 s (7 left to 20G pass) | **`bb_walk.c` + drift fix reviewed by Opus 5.5** ([`V1_verifier_c_loop.md`](reviews/V1_verifier_c_loop.md)); outer LLL table construction & `ranges`/`rem_max` unreviewed (newly listed as `A.19`) |

---

## 4. Proposed, parked, and in-progress cuts that can still work

As of 2026-12-26 (`job.py list --all`), **zero cut or search jobs are running on the cluster** — all nodes are idle or stopped.
Below is every viable proposed cut across the repository, its exact status, and what is required to finish or decide it.

| # | Proposed cut | Status | Where it lives | Expected / measured gain | Exact blockers & next steps |
|---|---|---|---|---|---|
| 1 | **Root-coordinate certificates + Rust sweeps + `claims.py`** | **Progressing (stalled on claims & review)** | `analysis/root_coordinate_cuts/` (PR #184), `rust/certsearch/` (PRs #189, #212, #247), **open Draft PR #258** (`claims.py`), `docs/T14_T15_MULTINODE_PLAN.md`, issues `#215`, `#216`, `#345` | **19–21 new closed squares** (`t = 14..17`), **97.3×** exact leaf cut, **14–20×** level-2 pairs, Rust **~150×** root search / **~47×** fast check. Stage 0/1a/1b/2/2b ran (~12.2M certs checked in `claims-t14-2`). | 1. Resolve `claims-t14-6` (stopped/exit 3–4) and run `claims-stage2-1` (stopped; ~36 GB stage 2/2b in S3, ~27 stage-2b cells unsearched). 2. Review & merge PR #258. 3. Independent non-Anthropic review (`#215`). 4. Add more trace-2 units to `units1.json` (`#216`, currently only 1). 5. Wire closed caps into `worker.py` after approval. |
| 2 | **Root-coordinate Level 3** (third power sum `Σ y_i^3` from `A_1, A_2, A_3`) | **Not started** | `analysis/root_coordinate_cuts/README.md` §5.1, issues `#185`, `#346` | Level 2 cut 93–95% of `(A_1, A_2)` pairs at `t = 14 L = 5–6`; depth works in this family | Derive piecewise concave/convex relaxation of `y^3` on sub-boxes; prototype in `certify2.py` / `certsearch` on `t = 14 L = 6` level-2 survivors |
| 3 | **Root-coordinate full congruence lattice** (`Δ^k U(0) ≡ 0 mod k!`, companion-side & cross-poly mod `p`) | **Not started** | `analysis/root_coordinate_cuts/DERIVATION2.md` §14, README §5.3, `#185` | Reaches 152 of 610 surviving patterns untouched by the 3 pair relations (`m3a/m3b/m4`); cannot touch 39 all-even patterns | Cheap offline check on the 610 surviving patterns (no cluster run needed) before implementing |
| 4 | **Cube-pair cut (`ENUM_Q_CUBE_PAIR`)** | **Parked (built into `enum_q.c`, off by default, test-only)** | `cp_prepare`/`cp_cut` in `enum_q.c`, `analysis/cube-pair/`, PRs #43 & #107, `#345` | **−37.2% nodes / −37.1% CPU** on 8 heavy `t = 13 B1` windows (`−54%` to `−61%` at `L = 7`), identical outputs | 1. Whole-cell test run on `B13.1.5` or `B13.1.6` (needs Drew proposal). 2. Certify rounding margin (`-1e-5`) or make exact. 3. Check residual value if root-coord closes `L = 7` at `t = 14` |
| 5 | **Soft Φ₃ / Φ₄ / Φ₆ charge at depth** & **multi-site forced `Q(y_0) = 0` (`y = 2, 3`)** | **Not started (dropped after PR #20 §1+§2)** | `docs/INTEGER_LATTICE_TAIL.md` §3, `docs/OPTIMIZATION_REVIEW_2.md`, `docs/DESIGN_SUMMARY.md` §4.2, `#346` | Est. **0.5–0.7 log D** per candidate at depth `n` (1 extra CK variant, all cases including `A0/A1/B0`) | Prototype behind env flag in `enum_q.c`; evaluate via `evaluate.py` proposal |
| 6 | **Joint `Q(0)·Q(4)` cap** (`e_k` of `y_j(4-y_j)`) | **Not started** | `docs/OPTIMIZATION_REVIEW_2.md` item 4, `docs/DESIGN_SUMMARY.md` §4.1, `#346` | Tightens `ext` in `vb_ck_logD` (only where `ck0 + ext < ckv`, mainly `A1`), `vb_toep_logD`, and `calc_whole_lb` | **Code note:** in `enum_q.c`, `B0` has `ext = 0` in `vb_ck_logD`, and `ck1` already couples endpoints in `A1`/`B1`/`A0`. Run cheap offline test on saved prefixes first to verify whether `ck0 + ext` ever beats `ck1` |
| 7 | **ASTRA adaptive energy screen & capped walk (`ENUM_Q_AWALK`)** | **Parked (PR #71 closed 2026-12-24)** | Branches `feat/astra-walk-optin`, `docs/astra-batch1-scaling-t14-t16`, release `archive-astra-bundles-2026-12-21`, issues `#297`, `#345` | **−44–70% nodes** (`A0/B0`), **−30–39%** (`A1B0`) at `t = 10–13 L = 2`; **but** header refuses `L^(2t-1) > 2^72` (unsupported at `t = 14 L ≥ 7`, `t = 15–16 L ≥ 6`, `t = 17 L ≥ 5`) | Decide: extend arithmetic past `2^72` + review premises + measure on `t = 14 L = 5–6`, OR confirm kill (`#345`) |
| 8 | **Tighter in-tree bound for `A δ=1` at `L = 4–6` (`C4`)** | **Not started** | `analysis/survivor_stats/FABLE_ANALYSIS.md` §8 (C4), `#346` | Unknown (only 0.01–1.4% of `A13 δ1 L4–6` emitted Q pass leaf AM-GM, though most are `A1B0` shared-tree lines kept alive by `B0`) | Dump rejected leaves with `LB/F0` margin on pure `A1` vs `A1B0` (minutes of offline analysis) |
| 9 | **`ENUM_Q_TP_FAST` (double tail-penalty path)** | **Merged off by default; proposed to kill** | `enum_q.c` (PR #42), `#345` | **+10.6% nodes/s**, **−8.7% to −9.9% wall** at `t = 11–13`, bit-identical survivors | Drew decision (`#345`): review double-precision error padding and enable, or remove dead flag |
| 10 | **Pure `enum_q.c` engineering speedups** (incremental `CN` in `tp_build`, gate `hz_extend` to `n+1 ≤ t-2 && 2(n+1)-1 > t`, secant root start) | **Not started** | `docs/OPTIMIZATION_REVIEW_2.md` items 2–3, `docs/DESIGN_SUMMARY.md` §4.3 | Est. **5–25% wall-clock speedup**, **zero new math risk** (byte-identical tree & output) | Implement with byte-identical node/survivor gate; no mathematical review needed |
| 11 | **Basis-change tree: branch on `(Q(0), Q(1), Q(2))` + lattice enum** | **Not started (hard research)** | `docs/FABLE_OPTIMIZATION_RESULTS.md` §5, `docs/CLAUDE_PRUNING_PROPOSALS.md` §6.3, `#346` | Attacks the fundamental projection bottleneck of prefix enumeration `(E_1..E_n)` | Curved-body lattice-reduction design; bundle into Factor-100 prompt (`#185`) |
| 12 | **Verifier routing & support-aware gap positivity** | **Not started (low priority)** | `analysis/survivor_stats/FABLE_ANALYSIS.md` §2.2, §4.2 | Verifier speed only (skip LLL in Case A; LLL-first in Case B for `L·F0 ≥ 3, |Q(0)| ≥ 2`; gap polys `g(y) = (y-a)(y-b)`) | Revisit when `t = 14` search starts hitting Case A walk caps |
| 13 | **Extended Case-A walk** | **Closed / proposed to kill** | PR #171 (closed, branch `analysis/case-a-extended-walk`), `#345` | Reduced 91 hard Case A survivors from 1,808 candidates to 0 (verifier only); soundness is a conjecture | Superseded by `A.9` (`astra_candidates`); keep parked unless `A.9` fails review |
| 14 | **Factor-100 frontier-model prompt** | **Draft not yet sent** | Issues `#183`, `#185`, branch `astra/prompt-kit-185` | Aimed at cutting the ~8×/row exponential growth for `t = 14..17` | Attach this audit; resolve checklist in `#185`; send to frontier model |
| 15 | **Non-unit branch (`|c_0| ≥ 2`)** | **Scope decision pending** | `branch_b.py`, `docs/CLAUDE_PRUNING_PROPOSALS.md` §1–2, branch `hanna/nonunit-expansion-plan`, `#295` | Required for global `D(2) = 38` (not unit-only); `|c_0| ≤ 11` finite | Needs new one-root-below-0 enumerator, certified `c_1` windows, and Drew decision (`#295`); `d = 16, 17` non-units covered if `C.1` (`#303`) passes review |

---

## 5. Graveyard: tested dead ends and disproved ideas

Do not spend compute or researcher time retrying any item below without a genuinely new mathematical mechanism.

### 5.1 Tree & enumerator dead ends

| Idea | Where tested / recorded | Result | Why it failed |
|---|---|---|---|
| **Fixed-factor `S`-mode branching (`Q = h_S Q_rem`)** | `docs/FABLE_OPTIMIZATION_RESULTS.md` §5 (`ENUM_Q_F`/`_S`, `factor_branch2.py`) | `B9 δ1 L4`: `8.43M → 11.14M` nodes (**worse**) | `|Q_rem(1)|` stays undetermined until the leaf in prefix coordinates; 4,148/5,086 survivors are irreducible |
| **Lagrange dual-basis clipping inside `(E_1..E_t)`** | `archive-2026-12:docs/archive/DUAL_BASIS_NOTES.md` §2 | `B9 δ1 L4`: `1.04×` nodes, `0.85×` wall (**slower**) | Exact CK bounds on `Q(0..3)` still cannot shrink the fat projection of the thin `Q(1)` slab onto early prefixes |
| **Bottom-up `Q(1+v)` enumeration (Bernstein–Cauchy)** | `archive-2026-12:docs/archive/DUAL_BASIS_NOTES.md` §3 | Depth-2 box `~2.2M` vs `534` in v0.4.1 (**worse**) | Bernstein ellipse wraps around `y = 4` where `|Q(4)|` is large; loses `c_2, c_3, ...` until the end |
| **Naive `|Q(1)| = 1` as a proof gate** | `docs/ASTRA_RESULTS.md` §5, `archive-2026-12:docs/archive/README.md` | **FALSE** (disproved by `A11 δ1 L2`, which has `Q(1) = 0`) | Counterexample-hunting heuristic only; never an exact filter |
| **ASTRA mass-moment DFS below `L = 7`** | `docs/DESIGN_SUMMARY.md` §3, `docs/INTEGER_LATTICE_TAIL.md` | `B10 δ1 L4`: `−0.6%` nodes, `+4%` wall (**slower**) | Mass moments depend on unknown coefficients of `P`; interval width `2L·F0` stays too wide below `L = 7` |
| **Separate `A1` and `B0` trees (`C6`)** | `analysis/survivor_stats/C6_STEP3.md`, `FABLE_ANALYSIS.md` §8.2 | `t = 11 L = 6`: `+8.5%` nodes, `−14%` time (`A1` alone is 48% of shared tree) | Premise that pure `A1` tree is tiny failed; Drew stopped `C6` as a dead end (2026-12-23) |
| **Prefix version of ASTRA verifier's first levels (`C1`) & top-`L` walk cap (`C2`)** | `analysis/survivor_stats/FABLE_ANALYSIS.md` §8.1 (`wkp-b13d0-L7L8`) | 1,571 survivors still mixed after 6 coefficients; 55% die at levels 2–13 | Level-1 range width is 2–4.3 at `L = 7`; shrinking below 1 needs near-exact leaf resultants & discriminant |
| **Tighter bound in `s` cutting top `q_1` columns (`C3`)** | `analysis/survivor_stats/FABLE_ANALYSIS.md` §8 | Doubtful / dead | Top columns are populated by valid AM-GM survivors; exact prefix integrality needs `4s/L < 1` (empty of survivors) |
| **Box-constrained real tail QP** | `docs/INTEGER_LATTICE_TAIL.md`, `docs/DESIGN_SUMMARY.md` §3 | Median gain `0.000` | Unconstrained real minimizer already lies inside Maclaurin box; only **integrality** bites |
| **`A0` endpoint-dual (`z = +1`)** | `docs/DESIGN_SUMMARY.md` §3 | `ed_prunes = 0` | `c_1 < 0` pushes roots away from `+1` |
| **Narrow-range tail width gating (`ENUM_Q_TP_MIN_W > 1`)** | `docs/DESIGN_SUMMARY.md` §3, `docs/INTEGER_LATTICE_TAIL.md` | Net loss on `B1`, neutral/worse on `A1B0` | Tail + EP cuts save Newton root-finding even on 1–3 candidates |
| **Extra tail bank members / dense CK bank / `M ≠ 2N` tail** | `docs/INTEGER_LATTICE_TAIL.md` (t13 knob sweep) | Neutral or much slower | Overhead outweighs marginal node reduction |
| **`vb_levinson` to `double`** | `docs/DESIGN_SUMMARY.md` §3 | Negligible (`1.1%` of CPU in `gprof`) | Runs once per accepted node, not per candidate |
| **`-ffast-math` compiler flag** | `docs/DESIGN_SUMMARY.md` §3, `docs/OPTIMIZATION_REVIEW_2.md` §6 | **Unsafe (rejected)** | Breaks `1e-6`/`1e-9` prune margins and `isfinite` guards |
| **Congruence filters on `Q` alone** | `docs/CLAUDE_PRUNING_PROPOSALS.md` §5.1 | **Mathematically impossible** (except existing `2 | Q(0)` in `B0`) | Every palindromic/anti-palindromic integer `D` with `D(0) = 0` equals `P* - sP` for some integer `P` |
| **In-tree moment-grid checking** | `docs/CLAUDE_PRUNING_PROPOSALS.md` §5.2 | **No pruning** (`~10^5` grid points at `j = 10`, growing until `j ≈ 50`) | Moment body volume `(2W√π)^j / √(j!)` vastly exceeds lattice cell `L^-j` |
| **Shifted Newton/Maclaurin, interlacing, root separation** | `docs/INTEGER_LATTICE_TAIL.md` | Zero new pruning | Already implied by the exact derivative-chain `E`-interval |
| **Symmetry folding across `A0/A1/B0/B1` or interlacing partner `S = P* + sP`** | `docs/CLAUDE_PRUNING_PROPOSALS.md` §5.3–5.4 | **Dead** | `z → -z` flips trace sign; `S` loses fixed mass budget `W` for units |
| **Global analytic degree bounds (Blaschke + power sums)** | `docs/CLAUDE_PRUNING_PROPOSALS.md` §5.5 | Reaches only `d ≥ 11` at `β = 3, L = 2` | Far below `d = 38` |
| **Unit-side leaf lemmas (PR #14 §4: component integrality, `A0` parity, `β`-window, Case B `z=1`)** | `docs/CLAUDE_PRUNING_PROPOSALS.md` §4 | 0–7 of 5,086 survivors, **0 tree nodes saved** | Act only at the leaf; 4,148/5,086 survivors are irreducible |
| **Non-unit sign choice `D = P* - sign(c_0)P` as a speedup & `|c_0| = 2` as a cheap sieve** | `docs/CLAUDE_PRUNING_PROPOSALS.md` §1–2 (corrected) | Candidate ratio `0.5–2.3×` (no reliable saving); `~10^24` raw Salem candidates at `t = 17` | Smaller `L` widens off-circle root range proportionally; still useful for mass identity `W + 2a = -(m+1)/(m-1)` and monic `|c_0| = 2` |
| **SPOTLIGHT mode (PR #140, #161)** | Closed PRs #140, #161, `#345` | Proves nothing (heuristic counterexample ordering only) | Cannot certify emptiness; proposed to kill (`#345`) |
| **Trace −3 piggyback (`#296`, closed PR #60)** | Branch `hanna/trace3-piggyback-doc`, `#296`, `#345` | Not proof-grade as-is (`B1` cuts & caps are `k = 2`-specific); reaches only `d ≤ 37` vs `D(3) = 72` | Outside `D(2) = 38` goal; proposed to kill (`#345`) |

### 5.2 Root-coordinate family dead ends & barriers

| Idea | Where tested | Result | Why it failed |
|---|---|---|---|
| **Trace-independent lower bounds on resultant square `n`** | `analysis/root_coordinate_cuts/README.md` §2(a) | **Killed** (`|n| = 1` on 97 of 937 real Pisot units across all 4 cases, incl. `P_2` itself) | Any bound `|n| > 1` must use trace −2 specifically |
| **PSD Toeplitz / localizing matrices in root coordinates** | `analysis/root_coordinate_cuts/README.md` §2(c) | **Killed** | Unknowns are real roots in `(0, 4)` with positive residues, so moment matrices are automatically PSD |
| **Large prime auxiliary polynomials (`q_N`, prime `N > 30`)** | `analysis/root_coordinate_cuts/README.md` §2, `docs/T14_T15_MULTINODE_PLAN.md` | **Dead** (0 violations on 327 survivors; margins grow: `5.0`, `10.8`, `47.9` for `N = 43, 67, 163`) | Larger degrees only loosen the log resultant slack |
| **Three mod 3 / mod 4 pair relations (`m3a`, `m3b`, `m4`)** | `analysis/root_coordinate_cuts/DERIVATION2.md` §14 | **0 of 25** excluded at `t = 14 L = 6` (`T14CUTS_M3=1`, off by default) | Sound, but too weak alone; full congruence lattice untested |
| **More search / larger node caps on root-level `t = 14 L ≤ 6`** | `analysis/root_coordinate_cuts/certs/witness_points_t14_L6.jsonl`, `docs/T14_T15_MULTINODE_PLAN.md` | **Mathematical barrier** (27 explicit feasible point configurations satisfy every constraint) | Non-negative combinations of the same constraints cannot be negative at a feasible point |
| **Root-coordinate leaf test on the 110 hard survivors** | `analysis/root_coordinate_cuts/README.md` §1, §2(f) | `110 → 106` (float output only, not re-checked) | Hard survivors are near-units in this family and pass almost every constraint |

---

## 6. Independent review priority backlog & verification gates

### 6.1 Bucket 1: production claims needing review or rerun (highest priority)

1. **`A.6` (`#347`):** energy-LP, Toeplitz, and tail-penalty bounds (`enum_q` v0.4/v0.5, PR #1). Used on every node. Written by Fable; needs non-Fable reviewer.
2. **`A.13` (`#348`):** `ROOT_EXCL_L` 15 whole-cell caps (`analysis/root_caps/`, PR #146). Live in `worker.py`. Written by Fable; review requested from ASTRA.
3. **`A.7` (`#349`):** rerun `B13 δ=1 L=7` (slice 125) and `B13 δ=1 L=8` (slices 141–143) after PR #128 Φ₃ fix, plus independent review of the PR #128 fix.
4. **`A.9` (`#344`):** `decide_astra_candidates` (`pisot_solver.py`, PR #103). Settled `t = 12–13` hard survivors. Written by Fable; needs non-Fable reviewer.
5. **`A.10` (`#344`):** 81 low-`t` certificates (`analysis/astra/caps_low_witnesses.json`, PR #117) replacing unproven `CLAIMED` at `t ≤ 11`. Made by Fable; needs non-Fable reviewer.
6. **`A.14`–`A.19`:** newly catalogued active production mechanisms (base `enum_q` float guards, `lf_reject`, `par_B0`, `MODE_A1B0`, `q_search.py` filters, outer LLL table/box setup in `pisot_solver.py`).
7. **Floating-point margins measured, not proved:** `A.3`, `A.5`, `A.8`, `A.11`, `A.12` (at `t = 13`).
8. **Second-vendor confirmation:** `A.2` (Fable built `A.9` on it), and proposed `PR #184` / `certcheck` (`#215`, Fable/Opus same vendor).

### 6.2 Runnable local verification gates (no cluster proposal needed)

```bash
# Build enum_q and run self-tests (WSL)
bash cluster/build_linux.sh

# Full unit test suite & repo integrity checks (secrets, ledger, survivors, fleet, docs)
make test
make check

# Trace -1 parity gate (420/420 exact parity; recovers P_1) & solver self-test
python3 muse-resume/pipeline/bench_trace1.py
python3 muse-resume/pipeline/pisot_solver.py --self-test

# Exact certificate & cut verification scripts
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

### 6.3 Cluster evaluation rule (proposal required)

Any test or benchmark over the Pisot search grid runs through `cluster/ops/evaluate.py` (reference cells in `analysis/reference_cells.json`), `cluster/ops/job.py`, or `cluster/ops/test.sh` so it appears on the live dashboard, and requires a proposal to Drew first ([`docs/TEST_RUNS.md`](TEST_RUNS.md)).
Record finished benchmarks in [`analysis/bench_history.py`](../analysis/bench_history.py) (`benchmarks/history.jsonl`).
