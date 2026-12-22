# Mathematics awaiting review

*Started 2026-12-21. Reviewer: **Fable**, for every item. Keep this file current: add new mathematical claims, and record each review's outcome.*

This is a list of the mathematical claims in this repository that have not been independently reviewed. Each entry gives the claim, where it is used, what to read and how to run its checker.

The mathematics is number theory: integer polynomials, their roots, energy bounds and exact rational arithmetic. There is no cryptography. See [AGENTS.md](../AGENTS.md) for vocabulary that sounds like security jargon but is not.

## How to review

- **Work from the claim and the files.** Do not rely on earlier conclusions, test results or summaries, including the ones in this file. Each review should stand on its own.
- **Check the premises, not only the arithmetic.** Most items already have a machine checker for their inequalities. The open question is usually whether the stated setup (pole representation, factor cases, rounding direction) is correct.
- **Record the outcome here:** reviewed, with gaps found, or not yet. Link the review.
- **A gap in section A is urgent.** Those claims already decide what the production search skips.

## A. Already used by the production search

Review these first. If one is wrong, the search may have skipped a real Pisot polynomial.

### 1. ASTRA whole-branch L caps — PR [#7](https://github.com/d-day/pisot-search/pull/7)

- **Claim:** for t = 12–17, some (t, case, δ, L) cells contain no Pisot unit, proved by rational energy inequalities.
- **Used:** the worker skips **78 of 263** tasks (`ASTRA_EXCL_L` in `muse-resume/pipeline/worker.py`, commit `f04d000`).
- **Read:** [docs/ASTRA-branches.md](ASTRA-branches.md).
- **Check:** `python check_branches.py` inside `docs/ASTRA-branches.zip` (48 witnesses).
- **Gap:** the arithmetic is machine-checked. ASTRA's own note says the pole representation and factor cases still need review before relying on the caps.
- **Status:** not reviewed.

### 2. ASTRA exact residue-simplex verifier — PR [#3](https://github.com/d-day/pisot-search/pull/3)

- **Claim:** `verify.py` proves a survivor's residue simplex is empty using exact necessary conditions.
- **Used:** default first step when certifying a survivor EMPTY (`astra_exact` in `muse-resume/pipeline/pisot_solver.py`, commit `d6d1918`). It closed t=11 in PR #69.
- **Read:** [docs/ASTRA_RESULTS.md](ASTRA_RESULTS.md) §4 and [analysis/astra/verify.py](../analysis/astra/verify.py).
- **Check:** `python3 analysis/astra/verify.py certificates/trace2_partial_certificate.json`, and `python3 analysis/astra/planted_check.py` (runs the walk on real Pisot polynomials and checks none is lost).
- **Status:** reviewed 2026-12-22 by Fable, no gap found: [reviews/A2_astra_exact_verifier.md](reviews/A2_astra_exact_verifier.md). Two assertion-dependent checks were hardened. Fable is not independent here (item 9 is built on this file), so a second reviewer from another model is still wanted.

### 3. ASTRA endpoint-dual cut for B1 — PR [#6](https://github.com/d-day/pisot-search/pull/6)

- **Claim:** in Case B with δ = 1, charging the endpoint at −1 against the energy budget excludes whole branches from their first coefficient.
- **Used:** `enum_q` v0.6.1 (commit `1129285`), on by default in B1 (`ed_init`, `ed_cut`; `ENUM_Q_ENDPOINT_DUAL=0` disables).
- **Read:** [docs/ASTRA-early.md](ASTRA-early.md).
- **Check:** `python certify.py` inside `docs/ASTRA-early.zip`.
- **Gap:** the C version uses floating point with a margin (`val < -1e-6`). Check that the margin covers the rounding error.
- **Status:** not reviewed.

### 4. L = 1 uniqueness — PR [#5](https://github.com/d-day/pisot-search/pull/5), §3

- **Claim:** every monic (L = 1) unit denominator is covered by the exact cyclotomic sieve, so L = 1 needs no search.
- **Used:** the worker searches only L ≥ 2 (`worker.py`, `range(2, 61)`).
- **Read:** [docs/ASTRA-Round-2.md](ASTRA-Round-2.md) §3.
- **Check:** `cyclo2.py` inside `docs/ASTRA-Round-2.zip`.
- **Status:** not reviewed.

### 5. Integer-lattice tail — PR [#20](https://github.com/d-day/pisot-search/pull/20)

- **Claim:** exact quadratic tail rows and a Fincke–Pohst lattice search prune nodes without losing any valid Q.
- **Used:** `enum_q` v0.8 (commit `d83ae6f`), on by default (`lat_on`, `ENUM_Q_LAT=0` disables).
- **Read:** [docs/INTEGER_LATTICE_TAIL.md](INTEGER_LATTICE_TAIL.md) and `lat_prune` in `enum_q.c`.
- **Evidence so far:** output parity on test tasks only. No proof review.
- **Status:** not reviewed.

### 6. Energy-LP, Toeplitz and tail-penalty bounds (v0.4/v0.5) — PR [#1](https://github.com/d-day/pisot-search/pull/1)

- **Claim:** unit-circle moment, Toeplitz/Verblunsky and energy-LP bounds, plus the certified affine tail penalty, are valid lower bounds.
- **Used:** on by default in every non-RAW mode.
- **Read:** [docs/FABLE_OPTIMIZATION_RESULTS.md](FABLE_OPTIMIZATION_RESULTS.md).
- **Check:** `python3 analysis/test_v04_bounds.py`.
- **Note:** originally written by Fable. A second reviewer from another model would add independence.
- **Status:** not reviewed.

### 7. MUSE Φ₃ forced Q(1) = 0 — commit `fdc0649` (no PR)

- **Claim:** in B1, if a charged Cohn–Kumar test shows |Q(1)| ≥ 1 is impossible at depth 1, then Q(1) = 0 throughout that subtree, which fixes E_t.
- **Used:** `enum_q` v0.6.3, on by default in B1 (`phi3_forces_q1_zero`).
- **Read:** the code and comments around `phi3_forces_q1_zero` in `enum_q.c`; summary in [docs/DESIGN_SUMMARY.md](DESIGN_SUMMARY.md).
- **Read:** the argument is now written up in [reviews/A7_phi3_forced_q1.md](reviews/A7_phi3_forced_q1.md).
- **Check:** `python3 analysis/enum_cuts/phi3_check.py`.
- **Gap found:** one term of the test is (μ/2) log L where the argument gives μ log L, so the test fires on slices where nothing is proved. Fixed in PR [#128](https://github.com/d-day/pisot-search/pull/128), merged 2026-12-22.
- **Open:** 98 slices in the uncapped cells for t = 12 to 17 were forced without proof. 25 were rerun and gave no Q, including all those in cells already in the ledger. 73 are open; the review lists them.
- **Status:** reviewed 2026-12-22 (Fable), gap found. A second reviewer for the corrected inequality would help.

### 8. ASTRA mass-moment prefix prune — commit `55702cd` (no PR)

- **Claim:** a Fourier-minorant bound on mass moments excludes prefixes.
- **Used:** `enum_q` v0.5, on automatically at L ≥ 7 (`astra_dfs`, `astra_mode_prune`; `ENUM_Q_ASTRA` controls it).
- **Read:** the code around `astra_dfs` in `enum_q.c`.
- **Read:** the argument is now written up in [reviews/A8_astra_mass_moment.md](reviews/A8_astra_mass_moment.md).
- **Check:** `python3 analysis/enum_cuts/astra_moment_check.py planted` and `... replay`.
- **Gap:** none found in the argument. The walk runs in double precision with fixed tolerances; those margins are measured, not proved.
- **Status:** reviewed 2026-12-22 (Fable), no gap found in the argument.

### 9. Direct test of the polynomials ASTRA's walk leaves — PR [#103](https://github.com/d-day/pisot-search/pull/103)

- **Claim:** when the walk of item 2 runs to full depth, the polynomials it leaves are the only ones in the simplex that can be Pisot, and each is decided by an exact Schur–Cohn count of its roots outside the unit circle.
- **Used:** method `astra_candidates` in `muse-resume/pipeline/pisot_solver.py`, on by default since PR #103. It settles the survivors that block certifying t=12 and t=13.
- **Read:** [docs/SURVIVOR_BUDGETS.md](SURVIVOR_BUDGETS.md) §5 and `decide_astra_candidates` in `pisot_solver.py`.
- **Check:** `python3 analysis/test_recertify.py`; cross-check data in `analysis/survivor_budgets/`.
- **Note:** written by Fable. Needs a reviewer from another model.
- **Status:** not reviewed.

## B. Proposed, not used yet

Review before any of these is switched on for proof nodes.

| Item | What to review | Read |
|---|---|---|
| **ASTRA integer walk** — [#71](https://github.com/d-day/pisot-search/pull/71), archive in [#67](https://github.com/d-day/pisot-search/pull/67) | The premises (Foundations.md, Methods.md, kernel.md in `ASTRA-batch1.zip`), the corrected `independent.py`, and the +1 budget margin | `docs/ASTRA_WALK.md` on the #71 branch |
| **Cube-pair cut** — [#43](https://github.com/d-day/pisot-search/pull/43) | The cut itself, and how to make it exact (it is floating point with a −1e-5 margin) | `analysis/cube-pair/astra/ASTRA-central.md` |
| **TP_FAST** — [#42](https://github.com/d-day/pisot-search/pull/42) | The claim that the looser double-precision rounding keeps the tail-penalty bound valid | The PR description and the comment in its `enum_q.c` diff |
| **Trace −3 piggyback** — [#60](https://github.com/d-day/pisot-search/pull/60) | The claim that the trace −3 search space is a subset of trace −2's at each cell | `docs/TRACE3_PIGGYBACK.md` |
| **Claude pruning proofs** — [#14](https://github.com/d-day/pisot-search/pull/14) | The draft proofs, including the non-unit sign choice | [docs/CLAUDE_PRUNING_PROPOSALS.md](CLAUDE_PRUNING_PROPOSALS.md) |

## C. Results not used by the search

Lower priority. These are unrefereed results, not inputs to the search.

- **Prime-product results and the all-Pisot degree lower bound:** PR [#3](https://github.com/d-day/pisot-search/pull/3), [docs/ASTRA_RESULTS.md](ASTRA_RESULTS.md) §1–3.
- **Centered-conjugate expansion and Blaschke bound:** PR [#5](https://github.com/d-day/pisot-search/pull/5), [docs/ASTRA-Round-2.md](ASTRA-Round-2.md) §1.
- **Endpoint-first search tree:** commit `b8ad01c`, [docs/ASTRA-tree.md](ASTRA-tree.md). An experiment with no production change.

## Review log

| Date | Item | Reviewer | Outcome | Link |
|---|---|---|---|---|
| 2026-12-22 | A.2 ASTRA exact verifier | Fable | No gap found. Two assertion-dependent checks hardened. Second reviewer still wanted | [reviews/A2_astra_exact_verifier.md](reviews/A2_astra_exact_verifier.md) |
| 2026-12-22 | A.7 MUSE Φ₃ forced Q(1) = 0 | Fable | **Gap found:** wrong constant in the test, fixed in PR #128. 25 of 98 affected slices rerun, no Q lost; 73 open | [reviews/A7_phi3_forced_q1.md](reviews/A7_phi3_forced_q1.md) |
| 2026-12-22 | A.8 ASTRA mass-moment prune | Fable | No gap found in the argument. Floating-point margins measured, not proved | [reviews/A8_astra_mass_moment.md](reviews/A8_astra_mass_moment.md) |
