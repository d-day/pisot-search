# Mathematics awaiting review

*Started 2026-12-21.\
Reviewer: **Fable**, for every item.\
Keep this file current: add new mathematical claims, and record each review's outcome.*

This is a list of the mathematical claims in this repository that have not been independently reviewed.\
Each entry gives the claim, where it is used, what to read and how to run its checker.

For the complete audit of active cuts, proposed cuts, dead ends and certified coverage, see [CUTS_AUDIT.md](CUTS_AUDIT.md).

The mathematics is number theory: integer polynomials, their roots, energy bounds and exact rational arithmetic.\
There is no cryptography.\
See [AGENTS.md](../AGENTS.md) for vocabulary that sounds like security jargon but is not.

## How to review

These rules keep each review independent.

- **Work from the claim and the files.**\
  Do not rely on earlier conclusions, test results or summaries, including the ones in this file.\
  Each review should stand on its own.
- **Check the premises, not only the arithmetic.**\
  Most items already have a machine checker for their inequalities.\
  The open question is usually whether the stated setup (pole representation, factor cases, rounding direction) is correct.
- **Record the outcome here:** reviewed, with gaps found, or not yet.\
  Link the review.
- **A gap in section A is urgent.**\
  Those claims already decide what the production search skips.

## A. Already used by the production search

Review these first.\
If one is wrong, the search may have skipped a real Pisot polynomial.

### 1. no-fly-zone: ASTRA whole-branch L caps — PR [#7](https://github.com/d-day/pisot-search/pull/7)

- **Claim:** for t = 12–17, some (t, case, δ, L) cells contain no Pisot unit, proved by rational energy inequalities.
- **Used:** the worker skips **78 of 263** tasks (`ASTRA_EXCL_L` in `muse-resume/pipeline/worker.py`, commit `f04d000`).
- **Read:** [docs/ASTRA-branches.md](ASTRA-branches.md).
- **Check:** `python check_branches.py` inside `docs/ASTRA-branches.zip` (48 witnesses), and `python3 analysis/astra/caps_check.py witnesses`, `kernel`, `premises` (the certificates recomputed by separate code, the kernel facts, and the premises tested on real Pisot polynomials).
- **Gap:** the arithmetic is machine-checked.\
  ASTRA's own note says the pole representation and factor cases still need review before relying on the caps.
- **Status:** reviewed 2026-12-22 by Fable, no gap found: [reviews/no-fly-zone_A1_astra_L_caps.md](reviews/no-fly-zone_A1_astra_L_caps.md).\
  The pole representation and the factor cases are correct.\
  A second reviewer from another model is still wanted.

![Where ASTRA's whole-branch caps sit on the exclusion map (ringed: the squares they added)](images/exclusions/astra-pr7.png)

### 2. deadlift: ASTRA exact residue-simplex verifier — PR [#3](https://github.com/d-day/pisot-search/pull/3)

This is the main check that rules out candidates the search could not discard quickly.

- **Claim:** `verify.py` proves a survivor's residue simplex is empty using exact necessary conditions.
- **Used:** default first step when certifying a survivor EMPTY (`astra_exact` in `muse-resume/pipeline/pisot_solver.py`, commit `d6d1918`).\
  It closed t=11 in PR #69.
- **Read:** [docs/ASTRA_RESULTS.md](ASTRA_RESULTS.md) §4 and [analysis/astra/verify.py](../analysis/astra/verify.py).
- **Check:** `python3 analysis/astra/verify.py certificates/trace2_partial_certificate.json`, and `python3 analysis/astra/planted_check.py` (runs the walk on real Pisot polynomials and checks none is lost).
- **Status:** reviewed 2026-12-22 by Fable, no gap found: [reviews/deadlift_A2_astra_exact_verifier.md](reviews/deadlift_A2_astra_exact_verifier.md).\
  Two assertion-dependent checks were hardened.\
  Fable is not independent here (item 9 is built on this file), so a second reviewer from another model is still wanted.

### 3. bookends: ASTRA endpoint-dual cut for B1 — PR [#6](https://github.com/d-day/pisot-search/pull/6)

- **Claim:** in Case B with δ = 1, charging the endpoint at −1 against the energy budget excludes whole branches from their first coefficient.
- **Used:** `enum_q` v0.6.1 (commit `1129285`), on by default in B1 (`ed_init`, `ed_cut`; `ENUM_Q_ENDPOINT_DUAL=0` disables).
- **Read:** [docs/ASTRA-early.md](ASTRA-early.md).
- **Check:** `python certify.py` inside `docs/ASTRA-early.zip`, and `python3 analysis/astra/ed_check.py engine`, `premises` (the C code compared with exact arithmetic call by call, and the inequality tested on real Pisot polynomials).
- **Gap:** the C version uses floating point with a margin (`val < -1e-6`).\
  Check that the margin covers the rounding error.
- **Status:** reviewed 2026-12-22 by Fable, no gap found: [reviews/bookends_A3_endpoint_dual.md](reviews/bookends_A3_endpoint_dual.md).\
  The margin covers the rounding error about 750,000 times over (measured on 312,345 values, not proved).\
  A second reviewer from another model is still wanted.

![Where the endpoint-dual cut acts: case B1, every t and L (lit)](images/exclusions/cut-b1.png)

### 4. one-and-done: L = 1 uniqueness — PR [#5](https://github.com/d-day/pisot-search/pull/5), §3

- **Claim:** every monic (L = 1) unit denominator is covered by the exact cyclotomic sieve, so L = 1 needs no search.
- **Used:** the worker searches only L ≥ 2 (`worker.py`, `range(2, 61)`).
- **Read:** [docs/ASTRA-Round-2.md](ASTRA-Round-2.md) §3.
- **Check:** `cyclo2.py` inside `docs/ASTRA-Round-2.zip`, and `python3 analysis/astra/l1_check.py formulas`, `sieve`, `premises` (the formulas against exact values, the enumeration redone separately, and the lemma tested on real Pisot polynomials).
- **Status:** reviewed 2026-12-22 by Fable, no gap found: [reviews/one-and-done_A4_L1_uniqueness.md](reviews/one-and-done_A4_L1_uniqueness.md).\
  For trace −2 up to degree 37 the sieve alone is enough.\
  The worker skips L = 1 for any trace and degree it is given, which is only justified for its defaults.\
  A second reviewer from another model is still wanted.

### 5. elbowroom: Integer-lattice tail — PR [#20](https://github.com/d-day/pisot-search/pull/20)

- **Claim:** exact quadratic tail rows and a Fincke–Pohst lattice search prune nodes without losing any valid Q.
- **Used:** `enum_q` v0.8 (commit `d83ae6f`), on by default (`lat_on`, `ENUM_Q_LAT=0` disables); `ENUM_Q_LAT_U=4` became the default at `ENUM_Q_VERSION = 4` in [PR #730](https://github.com/d-day/pisot-search/pull/730) (explicit `ENUM_Q_LAT_U=3` rolls back).
- **Read:** [docs/INTEGER_LATTICE_TAIL.md](INTEGER_LATTICE_TAIL.md) and `lat_prune` in `enum_q.c`.
- **Check:** `python3 analysis/astra/lat_check.py prunes`, `broken`, `planted` (supports `--lat-u` and `--workers`; fails on `MISSING_WITH_LAT_ONLY`).
- **Status:** `u ≤ 3` reviewed 2026-12-22 by Fable, no gap found: [reviews/elbowroom_A5_integer_lattice_tail.md](reviews/elbowroom_A5_integer_lattice_tail.md).
  Extended to `u = 4` on 2026-12-28/29 by ASTRA (`gpt-6.3-astra`, high effort):
  [PR #695](https://github.com/d-day/pisot-search/pull/695) (`5085e5e2`) fixed the seed moment cancellation, fail-open bounds/conversions, and `lat_check.py` patterns (round-3 **Approve**);
  [PR #697](https://github.com/d-day/pisot-search/pull/697), [#699](https://github.com/d-day/pisot-search/pull/699), [#700](https://github.com/d-day/pisot-search/pull/700), and [#722](https://github.com/d-day/pisot-search/pull/722) added `LATR` partial-loss reporting, `--lat-u`, `--workers`, and `ENUM_Q_LAT=0` missing-candidate checks.
  Cloud replay (`lat-check-u4-1`, `miss-1`, `broken-1`, `planted-1`) recorded `2,491` four-column exact replays, `0` unsound rejections, `0/4` broken controls missed, and `3,745/3,745` pinned and window recoveries across `t = 6..17`.
  Activation review: **Approve with conditions** (met in [PR #730](https://github.com/d-day/pisot-search/pull/730), merged `51270749`).
  Worst-case floating-point safety under `ENUM_Q_TP_FAST=1`, `trace = -2` planted polynomials, and `t = 14..17` production candidates remain unproved.

### 6. elbowroom: Energy-LP, Toeplitz and tail-penalty bounds (v0.4/v0.5) — PR [#1](https://github.com/d-day/pisot-search/pull/1)

- **Claim:** unit-circle moment, Toeplitz/Verblunsky and energy-LP bounds, plus the certified affine tail penalty, are valid lower bounds.
- **Used:** on by default in every non-RAW mode.
- **Read:** [docs/FABLE_OPTIMIZATION_RESULTS.md](FABLE_OPTIMIZATION_RESULTS.md).
- **Check:** `python3 analysis/test_v04_bounds.py`.
- **Note:** originally written by Fable.\
  A second reviewer from another model would add independence.
- **Status:** reviewed 2026-12-26 by Fable (same model as the author, not independent), no gap found in the mathematics: [reviews/A6_A9_same_model_review.md](reviews/A6_A9_same_model_review.md).\
  The Toeplitz infeasibility test (`om < -1e-9L`) has no proved rounding bound; its measured margin is about 17 times at t = 14 and 10 times at t = 15.\
  The `vb_whole_lb` premise belongs to item 14 and was not checked.\
  Reviewed 2026-12-31 by ASTRA (`gpt-6.3-astra`, high effort; not the author): the bounds and the `vb_whole_lb` premise hold in real arithmetic; the C decisions are not certified (Toeplitz tolerance, joint `lat_prune` projection, energy and tail rounding, binary64 slow penalty, early signed products): [reviews/elbowroom_A6_astra_review.md](reviews/elbowroom_A6_astra_review.md).\
  **Fix-first repair (`PR #958`, research switches, off by default):** ASTRA approved `#903` and `#906` with conditions ([reviews/A6_903_906_astra_recheck.md](reviews/A6_903_906_astra_recheck.md)), then the `#958` checks for research in three rounds ([first](reviews/A6_fix_first_astra_review.md), [re-check](reviews/A6_fix_first_astra_recheck.md), [price](reviews/A6_fix_first_astra_price_review.md)).\
  Proof use at t = 14 is rejected: independent root tests can still discard branches and default parity is unverified. The repair cost 17.7 times the core time on the matched price run.

### 7. bookends: MUSE Φ₃ forced Q(1) = 0 — commit `fdc0649` (no PR)

- **Claim:** in B1, if a charged Cohn–Kumar test shows |Q(1)| ≥ 1 is impossible at depth 1, then Q(1) = 0 throughout that subtree, which fixes E_t.
- **Used:** `enum_q` v0.6.3, on by default in B1 (`phi3_forces_q1_zero`).
- **Read:** the code and comments around `phi3_forces_q1_zero` in `enum_q.c`; summary in [docs/DESIGN_SUMMARY.md](DESIGN_SUMMARY.md).
- **Read:** the argument is now written up in [reviews/bookends_A7_phi3_forced_q1.md](reviews/bookends_A7_phi3_forced_q1.md).
- **Check:** `python3 analysis/enum_cuts/phi3_check.py`.
- **Gap found:** one term of the test is (μ/2) log L where the argument gives μ log L, so the test fires on slices where nothing is proved.\
  Fixed in PR [#128](https://github.com/d-day/pisot-search/pull/128), merged 2026-12-22.
- **Open:** 98 slices in the uncapped cells for t = 12 to 17 were forced without proof. 25 were rerun and gave no Q, including all those in cells already in the ledger. 73 are open; the review lists them.\
  Four of the 73 are in two cells the proof queue marks done (B13 δ=1 L=7 and L=8); those cells have to be run again, see [reviews/bookends_A7_rerun_cells.md](reviews/bookends_A7_rerun_cells.md).\
  The rest are in cells not finished yet.
- **Status:** reviewed 2026-12-22 (Fable), gap found.\
  A second reviewer for the corrected inequality would help.

![Where the Φ₃ cut acts: case B1 (lit)](images/exclusions/cut-b1.png)

### 8. weigh-in: ASTRA mass-moment prefix prune — commit `55702cd` (no PR)

- **Claim:** a Fourier-minorant bound on mass moments excludes prefixes.
- **Used:** `enum_q` v0.5, on automatically at L ≥ 7 (`astra_dfs`, `astra_mode_prune`; `ENUM_Q_ASTRA` controls it).
- **Read:** the code around `astra_dfs` in `enum_q.c`.
- **Read:** the argument is now written up in [reviews/weigh-in_A8_astra_mass_moment.md](reviews/weigh-in_A8_astra_mass_moment.md).
- **Check:** `python3 analysis/enum_cuts/astra_moment_check.py planted` and `... replay`.
- **Gap:** none found in the argument.\
  The walk runs in double precision with fixed tolerances; those margins are measured, not proved.
- **Status:** reviewed 2026-12-22 (Fable), no gap found in the argument.

![Where the mass-moment prune acts: L = 7 and above (lit)](images/exclusions/cut-l7.png)

### 9. bordercontrol: Schur–Cohn test of the polynomials ASTRA's walk leaves — PR [#103](https://github.com/d-day/pisot-search/pull/103)

- **Claim:** when the walk of item 2 runs to full depth, the polynomials it leaves are the only ones in the simplex that can be Pisot, and each is decided by a Schur–Cohn count of its roots outside the unit circle.\
  The count is exact integer arithmetic; when it ties (a root on the unit circle), the candidate is decided by a 60-digit numerical root test instead.
- **Used:** method `astra_candidates` in `muse-resume/pipeline/pisot_solver.py`, on by default since PR #103.\
  It settles the survivors that block certifying t=12 and t=13.
- **Read:** [docs/SURVIVOR_BUDGETS.md](SURVIVOR_BUDGETS.md) §5 and `decide_astra_candidates` in `pisot_solver.py`.
- **Check:** `python3 analysis/test_recertify.py`; cross-check data in `analysis/survivor_budgets/`.
- **Note:** written by Fable.\
  Needs a reviewer from another model.
- **Status:** reviewed 2026-12-26 by Fable (same model as the author, not independent), no gap found, conditional on item 2: [reviews/A6_A9_same_model_review.md](reviews/A6_A9_same_model_review.md).\
  The completeness flag, coefficient order and Schur–Cohn count are correct and exact.\
  A tie in the count is decided by the numerical root test, which the earlier wording did not say; no tie occurred in 626 candidates rerun.\
  A reviewer from another model is still wanted.

### 10. no-fly-zone: Older claimed L caps, the only caps for t ≤ 11 — `CLAIMED` in `worker.py` (initial commit, no PR)

- **Claim:** above a degree-dependent cap on L (6 to 14 in case A, 9 to 15 in case B) there is no Pisot unit of trace −2.
- **Used:** `--caps-mode certified`, the production setting.\
  For t = 12–17 item 1 is tighter, so this table only decides what is skipped at t ≤ 11, which is reported as closed.
- **Read:** `muse-resume/handoff_verify2/caps/REPORT.md`, which found all nine caps "unproven as stated"; the source is `analysis/subagent1_cap_lp.py`.
- **Found 2026-12-22 during the review of item 1.**\
  This table was missing from this list.
- **Replacement:** 81 certificates of the kind in item 1, for every cell with t = 2–11 (`analysis/astra/caps_low_witnesses.json`).\
  Each proves a threshold at or below the older cap + 1, so everything the search skipped at t ≤ 11 is excluded.\
  `worker.py` is unchanged.
- **Check:** `python3 analysis/astra/caps_check.py low`.
- **Note:** the 81 certificates were produced by Fable with ASTRA's optimiser.\
  Needs a reviewer from another model.
- **Status:** the original claim is unproven.\
  The replacement was reviewed by ASTRA on 2026-12-31 with its own exact checker: all 81 certificates pass and cover all 546 skips at t ≤ 11 ([reviews/no-fly-zone_A10_astra_review.md](reviews/no-fly-zone_A10_astra_review.md)). Earlier review: [reviews/no-fly-zone_A1_astra_L_caps.md](reviews/no-fly-zone_A1_astra_L_caps.md).

![The older claimed caps on the exclusion map](images/exclusions/claimed-caps.png)

![The 81 certificates that replace them](images/exclusions/low-t-certs.png)

### 11. bookends: ASTRA endpoint-first integer cut and endpoint parity rule for B1 — commit `e54d1da` (no PR)

- **Claim:** in Case B with δ = 1, with two to four coefficients unknown, every integer value of Q(0) in a certified interval is tried with its endpoint mass charged against F, and the node is rejected if none fits.\
  The mass at −1 is at least 2/|Q(0)| when Q(0) is even and 1/|Q(0)| otherwise.
- **Used:** `enum_q` v0.6 (commit `e54d1da`), on by default in B1 (`ep_on`; `ENUM_Q_EP_CUT=0` disables).
- **Read:** [docs/ASTRA-tree.md](ASTRA-tree.md) for the cut and [docs/ASTRA-Round-2.md](ASTRA-Round-2.md) §4 for the parity rule; in `enum_q.c`, the `ep_cf_` block of `tp_node_prepare` and the block marked "endpoint-first 1D integer" in `rec`.
- **Evidence so far:** ASTRA's `cut.cjs` experiment (same completions with and without the cut on its seeds).\
  No review of the C version, which is floating point with fixed margins.
- **Found 2026-12-22 during the review of item 5.**\
  This list had the endpoint-first work under section C as "an experiment with no production change".\
  Two production survivors at t = 11 are no longer printed because of this cut; both had already been certified empty.
- **Status:** reviewed 2026-12-25 by Fable, no gap found in the argument or the C code: [reviews/bookends_A11_endpoint_first.md](reviews/bookends_A11_endpoint_first.md).\
  The floating-point margins are measured, not proved, and the cut still depends on items 1, 3 and 6.\
  The "certified interval" above is floating point with margins; the code applies the cut at every trace, not only trace −2.\
  The two t = 11 survivors were not reproduced.\
  A second reviewer is still wanted.

![Where the endpoint-first cut acts: case B1 (lit)](images/exclusions/cut-b1.png)

### 12. last-look: Leaf test with a double-precision discriminant — commit `c0ec25f` (enum_q v0.3, no PR)

- **Claim:** at a complete Q, the whole-polynomial AM–GM bound `lb`, with the "exact" discriminant of Q, may reject Q when `lb > F0 (1 + 1e-7)`.
- **Used:** every non-RAW mode, at every leaf (step 4 of `rec` in `enum_q.c`).\
  The same discriminant feeds the leaf factored test (`lf_reject`).
- **Gap found 2026-12-22, during the review of item 5.**\
  The discriminant is computed in double precision from the values of Q at the roots of Q′, and its error grows quickly with t.\
  From t = 14 the error in `lb` can exceed the margin.\
  Six real Pisot unit polynomials (L = 1, trace +1, t = 15 to 17), which meet the bound with equality, are rejected.
- **Reach:** measured on 2,566 real polynomials and 1,193 production survivors.\
  At t ≤ 12 the error is at most 13% of the margin.\
  At t = 13 it reaches 78% of the margin (24% on the production survivors): nothing can be lost at that size, but this is measured, not proved.\
  At t = 14 it exceeds the margin on 1 of 212 real polynomials.\
  No trace −2 polynomial is known to be lost, and the six lost ones are outside the production search.\
  But the search is not proved complete at t = 14 to 17 until this is fixed.
- **Check:** `python3 analysis/astra/leaf_check.py` (the leaf numbers against 80-digit arithmetic on real Pisot polynomials and on the production survivors).
- **Fix:** PR [#173](https://github.com/d-day/pisot-search/pull/173).\
  When the double test would reject a leaf, the decision is made again with a certified upper bound on log|disc Q| computed from integers (primes below 2⁶², Garner mixed radix); no bound means no rejection from the leaf value.\
  Designed by Fable, so not independent: a second reviewer from Opus or ASTRA is wanted.\
  Design, tests and results: [reviews/last-look_A12_leaf_exact_discriminant.md](reviews/last-look_A12_leaf_exact_discriminant.md).
- **Second review:** Claude Opus, at the merge of PR #173: no soundness defect found; the author's long checks were not rerun ([comment](https://github.com/d-day/pisot-search/pull/173#issuecomment-7979169032)).
- **Reruns:** no t ≥ 14 search results were found (checked 2026-12-23), so there is nothing to run again.\
  Checked: the committed results and ledger, the run folders and node disk archives on Drew's PC, and the object names in S3 (contents not opened).\
  The only t ≥ 14 records found are verifier test runs on the known polynomial of cell A17 δ=1 L=1.
- **Still open:** t = 13 is measured, not proved.\
  The design lists what it does not cover (other double-precision steps at the leaf, `smode`).
- **Status:** fix made and reviewed by a second model; the gaps above are open.\
  Gap found in [reviews/elbowroom_A5_integer_lattice_tail.md](reviews/elbowroom_A5_integer_lattice_tail.md).

### 13. no-fly-zone: Root-bound caps just below ASTRA's — PR [#146](https://github.com/d-day/pisot-search/pull/146)

- **Claim:** fifteen more (t, case, L) cells at t = 14–17 contain no Pisot unit of trace −2.\
  Each is excluded for every first coefficient and every vanishing pattern of Q(1), Q(2), Q(3), by 140 rational certificates.
- **Used:** the worker skips 15 more tasks (`ROOT_EXCL_L` in `muse-resume/pipeline/worker.py`).\
  With item 1 that is 93 of 263.
- **Read:** [analysis/root_caps/DERIVATION.md](../analysis/root_caps/DERIVATION.md) for the inequality, [analysis/root_caps/README.md](../analysis/root_caps/README.md) for the cells and the evidence.
- **Check:** `python3 analysis/root_caps/check_caps.py witnesses`, `kernel`, `premises` (the certificates in exact arithmetic with full coverage of each cell, the kernel constants, and each step of the bound on real Pisot polynomials).
- **New in the argument:** an exact identity for the resultant of H₀ and P* (a known factor times a perfect square), and an energy inequality with the conjugate pairs taken out. 94 of the 140 certificates use one or both.\
  Item 1 uses neither.\
  The rest of the argument is item 1's, with five sites and eight vanishing patterns.
- **Evidence so far:** every certificate is negative in exact arithmetic, and every step of the bound has the right sign on the real Pisot polynomials tried.\
  That is a test, not a proof of the two new steps.
- **Written by Fable.**\
  A review by Fable would not be independent.\
  The reviewer should be another model or a person.
- **Used since:** PR #146, merged 2026-12-22 with Drew's approval.\
  The caps are on by default.
- **Status:** reviewed by ASTRA ([reviews/no-fly-zone_A13_root_caps.md](reviews/no-fly-zone_A13_root_caps.md), 2026-12-26). No gap found in the 15 caps.\
  All 140 certificates replayed independently; all 27,384 coefficient combinations covered exactly once.\
  The review recommends doc corrections and a checker hardening (`python -O` can skip its assertions); none is applied yet.

![Where the root-bound caps sit on the exclusion map (ringed: the 15 squares they added)](images/exclusions/root-caps.png)

### 14. backbone: Base derivative chain (Rolle) and v0.2/v0.3 exact prunes — commits `72b0c07`, `6cda40a`, `c0ec25f`

- **Claim:** the derivative-chain enumeration, exact `__int128` `y`/`w`/`u` bounds, Schur–Hermite and Schur `[0, 4]` discriminant caps, `F0`-coupled `Q(0)`/`Q(4)` integer floors, and v0.6.2 lifted pre-loop bounds never drop a valid `Q`.\
  The exact `__int128` part is the `w` and `u` integers and the `Q(0)`/`Q(4)` floors; the `y` bound and the root, interval and sign tests are in double precision.
- **Used:** every mode in `muse-resume/pipeline/enum_q.c` (`rec()`, `mode_whole_lb()`, `cur_q0_floor`, `cur_q4_floor`).
- **Open:** root finding and sign checks in `rec()` use double precision with fixed guards (`rr[i]-rr[i-1] < 1e-8`, `rr[n-1] >= 4 - 1e-10`, leaf `|hv[i]+c| <= 1e-13`, `ceil(high*L - 1e-7)`), which are not proved.
- **Author:** MUSE base chain; v0.1 to v0.3 prunes from the original session `05b6c72d` (model not named); v0.6.2 lifted bounds MUSE design with Gemini C integration. Not Fable.
- **Status:** reviewed 2026-12-26 by Fable (not the author), no gap found in the mathematics: [reviews/backbone_A14_derivative_chain_prunes_review.md](reviews/backbone_A14_derivative_chain_prunes_review.md).\
  The chain, the exact `w` and `u` integers, the Newton-type guards, both Schur caps, the `F0` floors and the lifted bounds are proved by hand.\
  **Open:** the double-precision sign, interval and root guards are measured, not proved.\
  Their error reaches `2.3e-5` at t = 14 and `3.0e-4` at t = 15, against a `1e-7` allowance, and grows 6 to 10 times per t.\
  No real polynomial was lost in 1,424 tested (t = 11 to 17, trace ≥ 0, `L ≤ 4`).\
  Second review 2026-12-31 by ASTRA: the exact inequalities hold, but the scalar error exceeds `1e-7` on a trace −2 input ([reviews/A14_astra_second_review.md](reviews/A14_astra_second_review.md)).\
  **Exact-guard repair (`ENUM_Q_A14_EXACT`, `PR #956`, research only):** ASTRA rejected proof use ([reviews/A14_exact_astra_review.md](reviews/A14_exact_astra_review.md)); the recheck found both certificate defects closed, with other floating-point decisions still blocking proof use at t = 14 ([reviews/A14_exact_astra_recheck.md](reviews/A14_exact_astra_recheck.md)). The repair cost 72% more core time on the matched price run.

### 15. last-look: Leaf factored AM–GM test — `PR` [#1](https://github.com/d-day/pisot-search/pull/1), commit `743bec8`

- **Claim:** splitting cyclotomic factors `h_m` of degree `≤ 3` (`m ∈ {3,4,5,6,7,8,9,10,12,14,18}`) at the leaf gives a valid lower bound below or equal to the exact factored AM–GM bound.
- **Used:** `lf_reject` in `muse-resume/pipeline/enum_q.c`, on by default (`ENUM_Q_LEAF_FACTORED=0` disables).
- **Note:** its discriminant input was fixed to use the certified bound of `A.12` in `PR #173`.\
  Divisibility is exact `__int128`, while `Q'(y_w)` is evaluated in `long double`.
- **Check:** `python3 analysis/test_v04_bounds.py` (test `5`).
- **Status:** reviewed 2026-12-31 by ASTRA, approve with conditions: [reviews/A15_17_astra_review.md](reviews/A15_17_astra_review.md).\
  The bound is proven; the `long double` evaluation of `Q'(y_w)` is not certified and is repeated, not re-decided, when the discriminant retry runs.
- **Repair, default ON at `ENUM_Q_VERSION = 8` (`PR #1002`):** with `ENUM_Q_LASTLOOK_EXACT` (old name `ENUM_Q_LF_EXACT`) the rejection only proposes and integer arithmetic confirms it; unconfirmed leaves are kept ([reviews/last-look_A15_lf_exact_design.md](reviews/last-look_A15_lf_exact_design.md)).\
  Written by Fable. ASTRA approved the ordinary exit with conditions ([reviews/last-look_A15_951_astra_review.md](reviews/last-look_A15_951_astra_review.md)), approved both fixed-factor exits for research ([reviews/last-look_A15_lf_exact_astra_recheck.md](reviews/last-look_A15_lf_exact_astra_recheck.md)), and signed off the promotion on `PR #1002`.\
  Drew gave the `PROOF-PATH` go on 2027-01-01. Proof workers refuse any other value; rows before version 8 gain no credit from it.

### 16. bookends: Mod-2 parity rule for Case `B`, `δ = 0` — commits `e480efc`, `743bec8`

- **Claim:** in Case `B` with even degree (`δ = 0`), `2 | Q(0)` and `2 | Q(4)`, so standalone `B0` may enforce `Q(0), Q(4) ≥ 2` and skip odd `E_t` and `EW_t`.
- **Used:** `par_B0` in `muse-resume/pipeline/enum_q.c` and the mod-2 filter in `muse-resume/pipeline/q_search.py`.
- **Read:** `muse-resume/handoff_verify2/caps/REPORT.md` §4 (proves `2 | Q(0)` and `2 | Q(4)`).
- **Status:** proved in `muse-resume/handoff_verify2/caps/REPORT.md` §4; code reviewed 2026-12-31 by ASTRA, approved: exact parity for both traces ([reviews/A15_17_astra_review.md](reviews/A15_17_astra_review.md)).

### 17. twin-pair: Shared `A1B0` tree rule — `MODE_A1B0` in `enum_q.c` and `q_search.py`

- **Claim:** running `A1` in `MODE_A1B0` (pruning only when both `A1` and `B0` bounds fail, and taking `q_floor = min(A1_floor, 2)`) produces a superset of every valid `Q` for both `A1` and `B0`.\
  `B0` may then filter `A1`'s `qcache` instead of searching its own tree.
- **Used:** `MODE_A1B0` in `muse-resume/pipeline/enum_q.c` and `_enum_q_mode` / `qcache` in `muse-resume/pipeline/q_search.py`.
- **Status:** reviewed 2026-12-31 by ASTRA: the tree rule is proven, but unconditional cache reuse is **rejected** ([reviews/A15_17_astra_review.md](reviews/A15_17_astra_review.md)).\
  A restored split with a missing raw part can publish an incomplete `qcache` that B0 accepts (`cluster/ckpt_sync.py:199-203`, `q_search.py:1936-1949`), and a one-shot run can cache partial output on exit 0 with a resume cursor (`q_search.py:935-959`).
- **Seen in the ledger (2026-12-27):** a Fable read of an old backup disk (`gcp-t12-final`, now deleted; its data is saved on Drew's laptop) compared its rows with the committed ledger.
  - `A13.1.4` and `B13.0.4` give the same survivor sets as the ledger.
  - The old `B13.0.4` row held every survivor twice, a race where the cache filter and standalone `B0` pieces both wrote them.
  - The distinct sets are equal.
- **Doubled lists on `main`:** `B12.0.5` (8,161 entries, 4,082 distinct) and `B13.0.3` (578 entries, 451 distinct) carry the same doubling.
  - Their distinct sets look intact, but no second reader has rechecked this.
- **Undecided rows on `main`:** two rows have no recorded provenance.
  - `B11.0.2` replays an empty cache (`Q_count` 0), while its twin `A11.1.2` has 4 lines.
  - `A12.1.7` is a 0.025 s cache replay, not a search, and the run that wrote that cache is not recorded.
  - Rerunning them through the harness would settle it. It could only confirm or remove exclusions already counted, never add one.

### 18. bouncer: Stage-2 Python AM–GM prefilter and factored filter — commit `e480efc`, PR [#696](https://github.com/d-day/pisot-search/pull/696)

- **Claim:** `prefilter_rejects` (exact Bareiss discriminant plus exact `Fraction` in the `1e-9` margin zone) and `amgm_filter` (exact SymPy `ZZ` factorization, `Z[ω]` Φ₃ integrality `2/gcd(a,b)`, and `B1` parity `2/res`) reject only `Q` that cannot come from a Pisot unit.
- **Used:** every emitted `Q` in `muse-resume/pipeline/q_search.py`.
- **Status:** reviewed 2026-12-28 by ASTRA (`gpt-6.3-astra`, high effort; not the author).
  Round-1 confirmed all mathematical formulas across both traces and all four cases, and caught a rounding bug in `amgm_filter` on a constructed degree-`90` equality plus a missing sign in `phi3_integrality_lb`'s docstring.
  [PR #696](https://github.com/d-day/pisot-search/pull/696) (`bd683d27`) replaced rounded `mp.mpf`/float arithmetic with exact pure-integer `_int_nth_root_floor` and `Fraction` comparisons and fixed the docstring sign; round-2 **Approve** (high confidence).
  Historical impact on pre-`#696` exclusions remains undecided; prefilter float margin remains conditional on ordinary math-library accuracy.
- **Version 9 ([#1011](https://github.com/d-day/pisot-search/issues/1011)):** the exact comparison now confirms every proposed floating-point rejection.\
  [Independent review and rollout checks](reviews/bouncer_A18_v9.md) cover this change.\
  Earlier rows receive no credit for it.

### 19. shrinkwrap: LLL survivor certifier and C branch-and-bound loop — commit `e480efc`, `PR`s [#148](https://github.com/d-day/pisot-search/pull/148), [#150](https://github.com/d-day/pisot-search/pull/150), [#156](https://github.com/d-day/pisot-search/pull/156), [#682](https://github.com/d-day/pisot-search/pull/682)

- **Claim:** the LLL-reduced interval branch-and-bound search in `pisot_solver.py` (and its opt-in C loop `bb_walk.c`) returns `EMPTY` only when no Pisot polynomial lies in the survivor's residue simplex.
- **Used:** fallback survivor certifier in `muse-resume/pipeline/pisot_solver.py` (`method='lll'`); `bb_engine='c'` is opt-in for test runs only.
- **Read:** [reviews/shrinkwrap_V1_verifier_c_loop.md](reviews/shrinkwrap_V1_verifier_c_loop.md) (Opus 5.5 review of `PR #148`, `PR #150`, and the running-sum drift fix in `PR #156`).
- **Status:** C loop reviewed by Opus 5.5 ([reviews/shrinkwrap_V1_verifier_c_loop.md](reviews/shrinkwrap_V1_verifier_c_loop.md)).
  Outer LLL setup reviewed 2026-12-28 by ASTRA (`gpt-6.3-astra`, high effort; not the author): round-1 confirmed the integer basis change and C handoff, and requested certified box enclosures, a per-row pruning error budget, and undecided handling for uncertain leaves.
  [PR #682](https://github.com/d-day/pisot-search/pull/682) (`96672e08`) implemented `sympy.Poly.intervals` + `mpmath.iv` Neumann inverse certification, exact raw-tuple floor/ceil, per-row `E_j < 1e-6` error budget, exact boundary-zero check, `mp.mp.NoConvergence` / certified-interior uncertainty tracking, `dim == 0` guard, and `!isfinite` check in `bb_walk.c`; round-3 **Approve** (high confidence).

## B. Proposed, not used yet

Review before any of these is switched on for proof nodes.\
One part is switched on: the closed `t = 14, 15` cells of the root-coordinate certificates ([cellblock](reviews/CELLBLOCK.md), the closed-cells proof import).

| Item | What to review | Read |
|---|---|---|
| **cellblock-warden:** Root-coordinate certs (`#184`, `#258`, `#215`) | Independent review of `DERIVATION2.md` and `certcheck` | `analysis/root_coordinate_cuts/DERIVATION2.md` |
| **ASTRA integer walk** (`#71`, `#67`, `#297`) | Premises, `+1` margin, and `L^(2t-1) > 2^72` | `feat/astra-walk-optin`: `docs/ASTRA_WALK.md` |
| **Cube-pair cut** (`#43`, `#107`; now on, v2) | Whole-cell parity at `t = 13` and `-1e-5` margin | `analysis/cube-pair/README.md` |
| **`ENUM_Q_TP_FAST`** (`#42`, `#345`) | Double-precision tail-penalty rounding validity | `enum_q.c` (`tp_pen`) |
| **Extended Case-A walk** (`#171`, `#345`) | Conjectured walk past `d/2`; superseded by `A.9` | `analysis/survivor_stats/FABLE_ANALYSIS.md` |
| **Trace −3 piggyback** (`#60`, `#296`, `#345`) | Trace −3 subset claim; `k = 2`-specific `B1` cuts | `hanna/trace3-piggyback-doc` |
| **sidequest:** Non-unit branch (`#295`) | Unverified `c_1` windows and `c_0 ≤ -10` kill | `muse-resume/handoff_verify2/nonunit/REPORT.md` |
| **Claude pruning proposals** (`#14`) | Draft proofs, non-unit sign/mass identity, dead ends | [docs/CLAUDE_PRUNING_PROPOSALS.md](CLAUDE_PRUNING_PROPOSALS.md) |
| **Mirror images in `LinForm::upper`** (`PR #625`, merged 2026-12-28) | The identity `c7(4 - y) = -c14(y)` and the other pairs; that eliminating one polynomial of a pair gives another valid upper bound | `analysis/root_coordinate_cuts/DERIVATION2.md` §9; `rust/certcheck/src/table.rs` |

Details for Section B items:

- **Root-coordinate certificates and Rust tools:** [`PR #184`](https://github.com/d-day/pisot-search/pull/184), [`PR #189`](https://github.com/d-day/pisot-search/pull/189), [`PR #212`](https://github.com/d-day/pisot-search/pull/212), [`PR #247`](https://github.com/d-day/pisot-search/pull/247), draft [`PR #258`](https://github.com/d-day/pisot-search/pull/258), and issue [`#215`](https://github.com/d-day/pisot-search/issues/215).\
  `hard-opus` reviewed `PR #184` ("sound as far as checked", same vendor); needs independent non-Anthropic review of `DERIVATION2.md` (Theorems `1–4`, §10 coverage, §15 gaps), `certify2.py`, and `rust/certcheck/` (`docs/T14_T15_MULTINODE_PLAN.md`).
- **ASTRA integer walk and adaptive energy screen:** closed [`PR #71`](https://github.com/d-day/pisot-search/pull/71), closed [`PR #67`](https://github.com/d-day/pisot-search/pull/67) (release `archive-astra-bundles-2026-12-21`), and issue [`#297`](https://github.com/d-day/pisot-search/issues/297).\
  Check `Foundations.md`, `Methods.md`, `kernel.md` in `ASTRA-batch1.zip`, `independent.py`, the `+1` budget margin, and extending arithmetic past `L^(2t-1) ≤ 2^72` for `t ≥ 14`.
- **Cube-pair cut:** [`PR #43`](https://github.com/d-day/pisot-search/pull/43) and [`PR #107`](https://github.com/d-day/pisot-search/pull/107) (`ENUM_Q_CUBE_PAIR`, on by default since `ENUM_Q_VERSION = 2`); read `analysis/cube-pair/astra/ASTRA-central.md`.\
  `enum_q`'s own decisions replayed exactly on four `t = 13` windows, 0 wrong prunes: [reviews/T1_tp_fast_and_cube_pair_replay.md](reviews/T1_tp_fast_and_cube_pair_replay.md).
- **`ENUM_Q_TP_FAST`:** [`PR #42`](https://github.com/d-day/pisot-search/pull/42) (`ENUM_Q_TP_FAST=1`, off by default; proposed to kill in `#345`).\
  Reviewed 2026-12-27 by Claude Opus 5.5 (not the author): rounding sound as far as checked, 0 of 222,530 exact checks exceeded: [reviews/T1_tp_fast_and_cube_pair_replay.md](reviews/T1_tp_fast_and_cube_pair_replay.md).\
  Since this branch it counts as a research switch, so proof work refuses it.
- **Extended Case-A walk:** closed [`PR #171`](https://github.com/d-day/pisot-search/pull/171), branch `analysis/case-a-extended-walk` (verifier only; proposed to kill in `#345`).
- **Trace −3 piggyback:** closed [`PR #60`](https://github.com/d-day/pisot-search/pull/60), issue [`#296`](https://github.com/d-day/pisot-search/issues/296) (proposed to kill in `#345`).
- **Non-unit branch (`|c_0| ≥ 2`):** issue [`#295`](https://github.com/d-day/pisot-search/issues/295); also read `docs/CLAUDE_PRUNING_PROPOSALS.md` §1–§2.
- **Claude pruning proposals:** [`PR #14`](https://github.com/d-day/pisot-search/pull/14).
- **Mirror images in the checker's linear bound:** [`PR #625`](https://github.com/d-day/pisot-search/pull/625), merged 2026-12-28 (changes what the exact checker accepts; completeness only, since the old bound is among the candidates).\
  Derived by `math-fable`, then reviewed by `gpt-6.3-astra` at high effort: approve with conditions, which were met before the merge ([reviews/B_mirror_pairs_astra.md](reviews/B_mirror_pairs_astra.md)).\
  Still wanted: a second reviewer, as for the other items.\
  Review: the pair list and the root order (`Table::refl` and its build-time assertion), the elimination identity, and the self-mirrored half-root bound.

## C. Results not used by the search

These results are interesting but the search does not depend on them.

Lower priority.\
These are unrefereed results, not inputs to the search.

- **Prime-product results and the all-Pisot degree lower bound:** PR [#3](https://github.com/d-day/pisot-search/pull/3), [docs/ASTRA_RESULTS.md](ASTRA_RESULTS.md) §1–3.
- **Centered-conjugate expansion and Blaschke bound:** PR [#5](https://github.com/d-day/pisot-search/pull/5), [docs/ASTRA-Round-2.md](ASTRA-Round-2.md) §1.
- **Endpoint-first search tree:** commit `b8ad01c`, [docs/ASTRA-tree.md](ASTRA-tree.md).\
  The write-up calls it an experiment, but commit `e54d1da` put the cut into `enum_q`.\
  It is now item 11 in section A.

### C.1 plus-one: Degree-16 extension of the D(1) = 16 proof: the degree-9 conditions

- **Purpose:** today P₁ is proved unique at degree 16 only among units (constant term ±1); non-units at degree 16 are not covered. The proof of D(1) = 16 in [trace-minus-1-proof/pisot-minimum.pdf](trace-minus-1-proof/pisot-minimum.pdf) pads P to degree 17, which works only for degree d ≤ 15. Padding to degree 19 instead would cover every negative trace at d ≤ 17, units and non-units together. The paper's octics a, b become nonics (degree 9). The conditions below are the degree-9 versions of the paper's Lemma 1 and Proposition 1. They need checking before any enumeration built on them counts.
- **Setup:** P is the minimal polynomial of a Pisot number θ, with degree d ≤ 17 and trace −k, k ≥ 1, so P = x^d + k x^(d−1) + ⋯. Let F = x^(19−d) P, F\* = x^19 F(1/x) = x^d P(1/x), A = F − F\* and B = F + F\*. Then A(1) = 0 and B(−1) = 0, and with t = 2 + x + 1/x, A = (x − 1) x⁹ a(t) and B = (x + 1) x⁹ b(t) for monic a, b ∈ ℤ[t] of degree 9.
- **Claims to check:**
  1. **Root sums:** S_a = 17 − k and S_b = 19 − k. This uses d ≤ 17, so that F\* does not reach x¹⁸ and A, B both begin x¹⁹ + k x¹⁸.
  2. **Parity and coprimality:** a ≡ b (mod 2) coefficientwise, and gcd(a, b) = 1. The paper's proofs carry over unchanged.
  3. **Winding and order:** F has 18 zeros inside the unit disc (19 − d at 0, d − 1 conjugates) and F\* has one (1/θ), so F/F\* winds 17 times. With G(ϑ) = e^(−19iϑ/2) F(e^(iϑ)), Re G = cos(ϑ/2) b(2 + 2cos ϑ) and Im G = sin(ϑ/2) a(2 + 2cos ϑ). The argument runs from π to π + 17π/2, and the levels L_j = π + jπ/2 for j = 1, …, 16 give 0 < a₁ < b₁ < a₂ < ⋯ < a₈ < b₈ < 4, all simple.
  4. **Ninth roots:** B(1) = 2b(4) = 2P(1), so b(4) = P(1) < 0 and b₉ > 4. A(−1) = 2F(−1) = 2a(0), so a(0) = F(−1) < 0. Unlike the octic case, where a(0) > 0, this sign now says a₉ > 0. Parity then places a₉ > b₈. There is no bound on a₉, which may lie on either side of 4.
  5. **Range:** a(0) is a nonzero integer, so AM–GM gives S_a ≥ 9. Hence 9 ≤ S_a ≤ 16, that is 1 ≤ k ≤ 8.
- **Consequence:** a lies in 𝒜_(S_a), the monic integer nonics with root sum S_a, nine distinct positive real roots and at least eight below 4. b lies in ℬ_(S_a+2), defined the same way but with exactly eight roots below 4 and b(4) < 0. A pair determines P, since F = (A + B)/2. So if the lists are complete and the paper's three exclusion tests leave only the pairs of P₁ and the degree-17 trace −1 unit P17, then P₁ (degree 16) and P17 (degree 17) are the only Pisot numbers of negative trace with degree ≤ 17 (none of degree ≤ 15, none of trace ≤ −2).
- **Evidence so far (2026-12-22, Claude, laptop benchmark):**
  - **Lists:** a degree-generic copy of `enum.c` and `filt.py` reproduces the paper's degree-8 output byte for byte, its lists (10, 227, 2792, 25338) and its pair counts (722, 82,315). At degree 9, 𝒜_S is empty for S ≤ 14, |𝒜₁₅| = 36, |𝒜₁₆| = 850, |ℬ₁₇| = 12,147 and |ℬ₁₈| = 124,365. That leaves 832,197 parity-matched pairs (6,167 at S_a = 15 and 826,030 at S_a = 16). The enumeration took about 3.8 core-hours.
  - **Witness:** P₁ gives a = t⁹ − 16t⁸ + 104t⁷ − 356t⁶ + 696t⁵ − 789t⁴ + 503t³ − 166t² + 24t − 1 and b = t⁹ − 18t⁸ + 134t⁷ − 534t⁶ + 1232t⁵ − 1663t⁴ + 1267t³ − 500t² + 88t − 5. These match claims 1 and 4 (S_a = 16, S_b = 18, a(0) = F(−1) = −1, b(4) = P(1) = −37), satisfy a ≡ b (mod 2), and both appear in the enumerated lists.
- **Run done (2026-12-22):** the pair tests (exact gcd, certified root order, certified unit-circle count of P) ran on the 832,197 pairs: 785,232 have a common factor and 46,963 have a bad root order (the 779,073 and 46,955 quoted earlier are `S_a = 16` only; `S_a = 15` adds 6,159 and 8), 2 survive, 0 undecided, 0 errors. The survivors are P₁ and a degree-17 trace −1 Pisot unit (found by this run). Code, lists and results: `analysis/degree16-extension/` (arrives in [PR #122](https://github.com/d-day/pisot-search/pull/122)). Conditions and code are still unreviewed.
- **Wanted: independent replication:** a reviewer from a model other than Claude rederives the degree-9 conditions from the paper without reading the derivation above. The reviewer then writes an independent pair test, not a copy of `pairsN.py` (for example exact Sturm sequences instead of FLINT), and runs it on the committed lists in `analysis/degree16-extension/lists/`. The paper had two independent programs and three tests. This run has one program and two tests.
- **Note:** derived by Claude. A reviewer from another model is wanted.
- **Status:** reviewed by Fable, the same family as the author, so the other-model review is still wanted ([reviews/plus-one_C1_degree9_conditions_review.md](reviews/plus-one_C1_degree9_conditions_review.md), 2026-12-26). No gap in the five conditions.\
  The Consequence and Run done wording are corrected above.\
  Pair exclusion re-checked exactly on all 6,167 pairs at `S_a = 15` and 40,000 of 826,030 at `S_a = 16`; `a` lists re-enumerated for `S_a ≤ 15` only.

## Review log

This records each review and what it found.

| Date | Item | Reviewer | Outcome | Link |
|---|---|---|---|---|
| 2026-12-22 | A.2 ASTRA exact verifier | Fable | No gap found.<br>Two assertion-dependent checks hardened.<br>Second reviewer still wanted | [reviews/deadlift_A2_astra_exact_verifier.md](reviews/deadlift_A2_astra_exact_verifier.md) |
| 2026-12-22 | A.1 ASTRA whole-branch L caps | Fable | No gap found.<br>Found that the older caps used at t ≤ 11 are unproven (new item 10) and replaced them with 81 certificates.<br>Second reviewer still wanted | [reviews/no-fly-zone_A1_astra_L_caps.md](reviews/no-fly-zone_A1_astra_L_caps.md) |
| 2026-12-22 | A.4 L = 1 uniqueness | Fable | No gap found.<br>Enumeration redone separately, same result on all 16,085 cases.<br>Second reviewer still wanted | [reviews/one-and-done_A4_L1_uniqueness.md](reviews/one-and-done_A4_L1_uniqueness.md) |
| 2026-12-22 | A.3 ASTRA endpoint-dual cut for B1 | Fable | No gap found.<br>The C code never cut where exact arithmetic did not, in 28,395 calls; its rounding error is far below its margin.<br>Second reviewer still wanted | [reviews/bookends_A3_endpoint_dual.md](reviews/bookends_A3_endpoint_dual.md) |
| 2026-12-22 | A.7 MUSE Φ₃ forced Q(1) = 0 | Fable | **Gap found:** wrong constant in the test, fixed in PR #128. 25 of 98 affected slices rerun, no Q lost; 73 open | [reviews/bookends_A7_phi3_forced_q1.md](reviews/bookends_A7_phi3_forced_q1.md) |
| 2026-12-22 | A.8 ASTRA mass-moment prune | Fable | No gap found in the argument.<br>Floating-point margins measured, not proved | [reviews/weigh-in_A8_astra_mass_moment.md](reviews/weigh-in_A8_astra_mass_moment.md) |
| 2026-12-22 | A.5 Integer-lattice tail | Fable | No gap found in the lattice step, given item 6: 31,849 rejected nodes decided again exactly, none wrong.<br>**Gap found in the older leaf test (new item 12): real polynomials are lost from t = 15.**<br>Also found a production cut missing from the list (new item 11).<br>Second reviewer still wanted | [reviews/elbowroom_A5_integer_lattice_tail.md](reviews/elbowroom_A5_integer_lattice_tail.md) |
| 2026-12-22 | `A.19` (`V1`) Verifier C loop (`bb_walk.c`) and FOUND-on-budget | Claude Opus 5.5 | Safe for test runs; found linear running-sum drift in Python and C loops (fixed in `PR #156`).<br>Outer LLL setup not checked | [reviews/shrinkwrap_V1_verifier_c_loop.md](reviews/shrinkwrap_V1_verifier_c_loop.md) |
| 2026-12-23 | `A.12` Leaf test discriminant | Fable (design), Claude Sonnet 5.5 (code), Claude Opus (review) | Fix merged in `PR #173` and reviewed by Opus (long checks not rerun).<br>`0` `t ≥ 14` search results exist to rerun; `t = 13` measured, not proved | [reviews/last-look_A12_leaf_exact_discriminant.md](reviews/last-look_A12_leaf_exact_discriminant.md) |
| 2026-12-23 | `B.` Root-coordinate cuts (`PR #184`) | `hard-opus` (same vendor) | Sound as far as checked; `3` should-fix items addressed (`recheck.py` checker hash, window check, `out/hard` relabelled).<br>Independent non-Anthropic review (ASTRA) still needed (`#215`) | [`PR #184` comment](https://github.com/d-day/pisot-search/pull/184#issuecomment-8003477684) |
| 2026-12-25 | `A.11` ASTRA endpoint-first integer cut | Fable | No gap found in the argument or the C code.<br>Floating-point margins measured, not proved; on/off outputs identical on `27` cells.<br>Second reviewer still wanted | [reviews/bookends_A11_endpoint_first.md](reviews/bookends_A11_endpoint_first.md) |
| 2026-12-26 | `A.13` root-coordinate caps | ASTRA | No gap found; 140 certificates and 27,384 combinations replayed independently.<br>Doc corrections and checker hardening recommended | [reviews/no-fly-zone_A13_root_caps.md](reviews/no-fly-zone_A13_root_caps.md) |
| 2026-12-26 | `C.1` degree-9 conditions | Fable | No gap in the five conditions; Consequence and counts reworded.<br>Same family as author; other-model review still wanted | [reviews/plus-one_C1_degree9_conditions_review.md](reviews/plus-one_C1_degree9_conditions_review.md) |
| 2026-12-26 | `A.14` Base derivative chain and v0.2/v0.3 prunes | Fable (not the author) | No gap found in the mathematics.<br>Double-precision root and sign guards measured, not proved: error `3.0e-4` at `t = 15`, growing 6 to 10 times per `t`; 0 of 1,424 real polynomials lost.<br>Second reviewer still wanted | [reviews/backbone_A14_derivative_chain_prunes_review.md](reviews/backbone_A14_derivative_chain_prunes_review.md) |
| 2026-12-26 | `A.6` Energy-LP, Toeplitz, tail penalty | Fable (same model as author) | No gap found in the mathematics.<br>Toeplitz infeasibility test: margin measured only, about 10 times at `t = 15`.<br>`vb_whole_lb` premise not checked.<br>Second reviewer still wanted | [reviews/A6_A9_same_model_review.md](reviews/A6_A9_same_model_review.md) |
| 2026-12-26 | `A.9` Direct test of ASTRA's leftover polynomials | Fable (same model as author) | No gap found, given item 2.<br>Ties in the count fall to the numerical root test; 0 ties in `626` candidates rerun.<br>Second reviewer still wanted | [reviews/A6_A9_same_model_review.md](reviews/A6_A9_same_model_review.md) |
| 2026-12-27 | `A.17` rows in the ledger, from an old backup disk | Fable (not the author) | No conflict with the ledger.<br>`A13.1.4`, `B13.0.4` same survivors; 3 t = 12 cells covered by `ASTRA_EXCL_L`.<br>`B11.0.2` and `A12.1.7` undecided; `B12.0.5`, `B13.0.3` carry doubled lists | Notes not committed; see [PR #540](https://github.com/d-day/pisot-search/pull/540) |
| 2026-12-27 | `B.` `ENUM_Q_TP_FAST` | Claude Opus 5.5 (not the author) | Rounding sound as far as checked: 0 of 222,530 penalties above the exact bound.<br>Either `gam` or the pads alone suffices.<br>Approved on proof path at `ENUM_Q_VERSION = 2` (2026-12-28) after `enumq-phase2-bench` (`-3.4%` to `-7.5%` PGO) and `t13-flow-6n-1`/`6n-2` | [reviews/T1_tp_fast_and_cube_pair_replay.md](reviews/T1_tp_fast_and_cube_pair_replay.md) |
| 2026-12-27 | `B.` Cube-pair cut | Claude Opus 5.5 (not the author) | `enum_q`'s own decisions replayed exactly: 374,730 calls on four `t = 13` windows + 1,440,000 calls on twelve `t = 14` slices (`t14-cp-replay-1`, 1,003,124 prunes, tightest `-6.22e-5`, broken control 29,668), 0 wrong prunes.<br>`t13-flow-6n-2` (`B13.1.4..7`: `-56%` to `-78%` nodes) and `t13-cp-ablate-1` (`B13.1.4`: `-51.6%` nodes, `-48.8%` `enum_sec`).<br>Approved on proof path at `ENUM_Q_VERSION = 2` (2026-12-28) | [reviews/T1_tp_fast_and_cube_pair_replay.md](reviews/T1_tp_fast_and_cube_pair_replay.md) |
| 2026-12-28 | `B.` Root-coordinate certificates | `gpt-6.3-astra` | Theorems 1 and 2 pass.<br>§5 bounds pass.<br>§10 passes with conditions.<br>1,296/1,296 agree.<br>No approval. | [Independent check](reviews/B_root_coordinates_astra.md) |
| 2026-12-29 | `B.` Root-coordinate Theorem 4 and mirror identities | ASTRA (`gpt-6.3-astra`, high effort) | Theorem 4 passes in all four cases.<br>Mirror mathematics passes with one documentation correction in §9: replace `b_{2-j}` with `b_{d-1-j}` (fixed in `PR #801`). Both Rust copies already use the correct index.<br>593 units, 946 constructed pairs and all 23 table polynomials checked exactly. | [reviews/B_theorem4_mirror_astra.md](reviews/B_theorem4_mirror_astra.md) |
| 2026-12-29 | `B.` Root-coordinate checker code | ASTRA (`gpt-6.3-astra`, high effort) | **Fail** all three checkers on synthetic inputs.<br>`certify2.py`: record-type confusion. `certcheck`: range-length overflow and a concatenated gzip read as its first member only. `certcheck-fast`: two more overflows (default mode accepted 4 invalid witnesses; mode `both` caught them).<br>No demonstrated loss among the 1,296 saved claims (`both` was used).<br>Step 0 stays open until the checkers are repaired or an input contract is enforced and verified. | [reviews/B_checkers_code_astra.md](reviews/B_checkers_code_astra.md) |
| 2026-12-28 | `B.` Mirror images in the checker's linear bound (`PR #625`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Approve with conditions, met before the merge: mirror arithmetic, pair list, pair accounting and fast-path soundness confirmed.<br>A test stopped at an earlier node than the historical failure (fixed by a direct regression); doc fixes.<br>Second reviewer still wanted | [reviews/B_mirror_pairs_astra.md](reviews/B_mirror_pairs_astra.md) |
| 2026-12-28 | `A.17` / `B.` `ENUM_Q_A1B0_ALIVE` (`PR #660`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Round-1 caught stale `lat_ready_` under `ENUM_Q_TP_MIN_W >= 2` and Python/C switch mismatch; both fixed in `d6cfd3fc`.<br>Round-2: **Approve with conditions** (shared `tp_min_w >= 2` fix disclosed on `#660`).<br>`gcs-cent1` `A13.1.3` (`288150b1`): `3,003.5 s -> 2,029.8 s` core-s (`-32.4%`, `1.48×`), `Q` `9,852 -> 1,221` (`8.07×`), exact `425/425` ledger match (`w2-gcs-3` also `Q=1,221`, `425/425`).<br>Approved on proof path at `ENUM_Q_VERSION = 3` (2026-12-28) | [PR #660](https://github.com/d-day/pisot-search/pull/660) |
| 2026-12-28 | `A.19` Outer LLL certifier setup (`PR #682`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Round-1 caught uncertified vertex box, fixed `-1e-6` prune cutoff, and silent uncertain leaf rejection; round-2 caught `mp.NoConvergence` and unverified `polyroots` rejection.<br>Round-3: **Approve** (high confidence) on `cfb05771` (`96672e08` on `main`).<br>`test_lll_safeguards.py` `8/8`, `test_recertify.py` ok, `d16A` `FOUND` (`unc: 0`) | [PR #682](https://github.com/d-day/pisot-search/pull/682) |
| 2026-12-28 | `A.18` Stage-2 Python AM–GM & Φ₃ filters (`PR #696`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Round-1 verified formulas and caught degree-`90` rounding bug in `amgm_filter` plus missing sign in `phi3_integrality_lb` docstring.<br>Round-2: **Approve** (high confidence) on `65dd29a0` (`bd683d27` on `main`) with exact `_int_nth_root_floor` + `Fraction` comparisons.<br>`2,044/2,044` root checks, `16/16` rational comparisons | [PR #696](https://github.com/d-day/pisot-search/pull/696) |
| 2027-01-01 | `A.18` Bouncer exact confirmation | Independent ASTRA, high effort | Approved after the assembly guard was added. | [Review](reviews/bouncer_A18_v9.md) |
| 2026-12-29 | `A.5` Integer-lattice tail `ENUM_Q_LAT_U=4` (`PR #695`, `#730`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | `#695` round-3 **Approve** (`5085e5e2`): exact `vb_c_[n]` seed, fail-open bounds/conversions, `lat_check.py` fixes.<br>Same-CPU `A13.1.3` (`oci-e5-ad1`): `-14.78%` nodes, `-6.94%` core-s (`1.075×`), identical `Q=1,221`, `surv=425`.<br>Replay (`lat-check-u4-1`, `miss-1`, `broken-1`, `planted-1`): `2,491` `u=4` replays, `0` unsound, `0/4` broken missed, `3,745/3,745` pinned/window (`t = 6..17`).<br>Activated at `ENUM_Q_VERSION = 4` (`51270749`) | [PR #695](https://github.com/d-day/pisot-search/pull/695), [PR #730](https://github.com/d-day/pisot-search/pull/730) |
| 2026-12-29 | `A.5` `ENUM_Q_LAT_U=5` ablation (not enabled) | Same-CPU `aws-east2` benchmark | `A13.1.3`: `-0.72%` nodes, `+8.00%` slower core-s (`2,018.18 -> 2,179.71 s`).<br>`A13.0.5`: `-0.73%` nodes, `+12.67%` slower core-s (`21,178.11 -> 23,860.32 s`).<br>Identical ledger answers in both; kept `ENUM_Q_LAT_U=4` default | `lat-u4-e2-1`/`lat-u5-e2-1`, `lat-u4-a0-l5-1`/`lat-u5-a0-l5-1` |
| 2026-12-29 | `A1B0` cube-pair cut `ENUM_Q_CUBE_PAIR_A=1` (`PR #762`, `#777`, `#778`, `#781`, `#782`, `#783`, `#786`, `#789`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Math, pole identities, C control flow and max moment `54.5 < 64` verified.<br>`A13.1.4` (`aws-west2`): `-64.57%` nodes (`2.82×`), `-68.11%` core-s (`3.14×`), `cpc_cuts == cpa_kill == 792,136,237`, identical `Q=12,694`, `surv=757`.<br>Replays (`replay-a-l48-t17-2`, `replay-a-deep-1`): `313,602` lines, `330,999/330,999` confirmed, `0` failed, `max_gap=2.93e-13`.<br>`certify_consts_a.py` (`-O3 -fno-math-errno -march=native`): `50/50` OK (`max_w=6.46e-14`, `max_exact_W=5.41e-09`).<br>Promoted at `ENUM_Q_VERSION = 5` (`#782`), widened to `t=13,16 L=4..8` and `t=14,15 L=4..7` at `ENUM_Q_VERSION = 6` (`#786`), runtime-hardened (`#781`: `cpc_cert`, `vb_prepare_checked`, build guards) | [reviews/CUBE_PAIR_A_astra.md](reviews/CUBE_PAIR_A_astra.md), [reviews/CUBE_PAIR_A_pr782_astra.md](reviews/CUBE_PAIR_A_pr782_astra.md), [PR #782](https://github.com/d-day/pisot-search/pull/782), [PR #786](https://github.com/d-day/pisot-search/pull/786), [PR #781](https://github.com/d-day/pisot-search/pull/781) |
| 2026-12-30 | `A1B0` cube-pair cut on AVX512-FP16 CPUs (`PR #804`, `ENUM_Q_VERSION = 7`) | Fable; ASTRA | Fable: approve with conditions.<br>ASTRA: relax with conditions.<br>Test runs after it, none counting toward the proof: see the link | [FP16 evidence runs](../analysis/cube-pair/README.md#fp16-evidence-runs-2026-12-30), [Fable review](reviews/PR804_FP16_fable.md), [ASTRA review](reviews/PR804_FP16_astra.md), [PR #804](https://github.com/d-day/pisot-search/pull/804) |
| 2026-12-31 | `A.6` Energy-LP, Toeplitz, tail penalty | ASTRA (`gpt-6.3-astra`, high effort; not the author) | **Reject** certification of the C decisions; real-arithmetic bounds and `vb_whole_lb` premise proven.<br>High: Toeplitz tolerance not propagated, joint `lat_prune` projection unproven, energy/tail rounding not enclosed.<br>Medium: binary64 slow-penalty counterexample (`0.805` vs `0.710`), signed products before size check.<br>No lost Pisot unit found; no node runs | [reviews/elbowroom_A6_astra_review.md](reviews/elbowroom_A6_astra_review.md) |
| 2026-12-31 | `A.10` 81 low-t L-cap certificates | ASTRA (`gpt-6.3-astra`, high effort; not the author) | **Approve.** 81 of 81 pass an independent exact checker (`analysis/astra/review_a10.py`); 40 branches and 546 skips covered.<br>Medium: `caps_check.py` relies on `assert`, which `python -O` disables.<br>Low: it accepts a negative fourth-root weight (shipped weights positive) | [reviews/no-fly-zone_A10_astra_review.md](reviews/no-fly-zone_A10_astra_review.md) |
| 2026-12-31 | Items 15–17: leaf factored test, `B0` parity, shared `A1B0` tree | ASTRA (`gpt-6.3-astra`, high effort; not the author) | 15: approve with conditions (uncertified `Q'(y_w)`).<br>16: approve.<br>17: **reject** unconditional cache reuse; missing parts or a partial one-shot run can give B0 an incomplete cache. No lost Pisot unit found | [reviews/A15_17_astra_review.md](reviews/A15_17_astra_review.md) |
| 2026-12-31 | `A.14` second review (`#946`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | **Hold** the t = 14 proof run: exact inequalities hold; scalar guard error exceeds `1e-7` on trace −2 inputs (four synthetic counterexamples) | [reviews/A14_astra_second_review.md](reviews/A14_astra_second_review.md) |
| 2026-12-31 | `A.6` `#903`, `#906` re-check (`#950`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Approve `#903`; approve `#906` with conditions, research only, off by default.<br>A.6 stays uncertified | [reviews/A6_903_906_astra_recheck.md](reviews/A6_903_906_astra_recheck.md) |
| 2026-12-31 | `A.14` exact guards, `PR #956` (`#961`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | **Reject** proof use at t = 14; research only.<br>Repeated-root check needed an integer bound; at t = 30 replay accepted a false upper bound | [reviews/A14_exact_astra_review.md](reviews/A14_exact_astra_review.md) |
| 2026-12-31 | `A.6` fix-first checks, `PR #958` (`#972`, `#984`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Approve for research; **reject** proof use at t = 14.<br>Re-check closed all three High routing issues; root tests can still discard branches, default parity unverified | [reviews/A6_fix_first_astra_review.md](reviews/A6_fix_first_astra_review.md), [reviews/A6_fix_first_astra_recheck.md](reviews/A6_fix_first_astra_recheck.md) |
| 2027-01-01 | elbowroom `A.6` `#958` delta and price (`#995`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Renames keep the research safeguards; proof use at t = 14 still blocked.<br>Price run: `1,699.7 -> 30,084.7` core-s (17.7×), nodes +41%.<br>The earlier exact run's 221.3M-node total, which the review could not explain, summed only three of its five working nodes; all five give 277,847,667, matching the price run (`benchmarks/history.jsonl`, `PR #1001`) | [reviews/A6_fix_first_astra_price_review.md](reviews/A6_fix_first_astra_price_review.md) |
| 2027-01-01 | backbone `A.14` `#956` delta (`#996`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Research only: both `#961` certificate defects closed; other floating-point decisions block proof use at t = 14.<br>Price run +72% core-s | [reviews/A14_exact_astra_recheck.md](reviews/A14_exact_astra_recheck.md) |
| 2027-01-01 | last-look `A.15` `ENUM_Q_LASTLOOK_EXACT` (`#997`) | ASTRA (`gpt-6.3-astra`, high effort; not the author) | Approve for research: both fixed-factor exits need exact confirmation.<br>**Hold** proof use at t = 14 (reference comparison, proof configuration, versioning).<br>Price runs: +1.4% core-s at t = 9–10; +0.7% at t = 12–13 (`price940-lastlook-t12-off-1`/`-on-1`, same node, 5/5 answers match) | [reviews/last-look_A15_lf_exact_astra_recheck.md](reviews/last-look_A15_lf_exact_astra_recheck.md) |
