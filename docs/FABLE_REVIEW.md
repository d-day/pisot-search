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
- **Gap:** no write-up of the argument exists. Floating-point test with a margin.
- **Status:** not reviewed.

### 8. ASTRA mass-moment prefix prune — commit `55702cd` (no PR)

- **Claim:** a Fourier-minorant bound on mass moments excludes prefixes.
- **Used:** `enum_q` v0.5, on automatically at L ≥ 7 (`astra_dfs`, `astra_mode_prune`; `ENUM_Q_ASTRA` controls it).
- **Read:** the code around `astra_dfs` in `enum_q.c`.
- **Gap:** no write-up found.
- **Status:** not reviewed.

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

### C.1 Degree-16 extension of the D(1) = 16 proof: the degree-9 conditions

- **Purpose:** today P₁ is proved unique at degree 16 only among units (constant term ±1); non-units at degree 16 are not covered. The proof of D(1) = 16 in [trace-minus-1-proof/pisot-minimum.pdf](trace-minus-1-proof/pisot-minimum.pdf) pads P to degree 17, which works only for degree d ≤ 15. Padding to degree 19 instead would cover every negative trace at d ≤ 17, units and non-units together. The paper's octics a, b become nonics (degree 9). The conditions below are the degree-9 versions of the paper's Lemma 1 and Proposition 1. They need checking before any enumeration built on them counts.
- **Setup:** P is the minimal polynomial of a Pisot number θ, with degree d ≤ 17 and trace −k, k ≥ 1, so P = x^d + k x^(d−1) + ⋯. Let F = x^(19−d) P, F\* = x^19 F(1/x) = x^d P(1/x), A = F − F\* and B = F + F\*. Then A(1) = 0 and B(−1) = 0, and with t = 2 + x + 1/x, A = (x − 1) x⁹ a(t) and B = (x + 1) x⁹ b(t) for monic a, b ∈ ℤ[t] of degree 9.
- **Claims to check:**
  1. **Root sums:** S_a = 17 − k and S_b = 19 − k. This uses d ≤ 17, so that F\* does not reach x¹⁸ and A, B both begin x¹⁹ + k x¹⁸.
  2. **Parity and coprimality:** a ≡ b (mod 2) coefficientwise, and gcd(a, b) = 1. The paper's proofs carry over unchanged.
  3. **Winding and order:** F has 18 zeros inside the unit disc (19 − d at 0, d − 1 conjugates) and F\* has one (1/θ), so F/F\* winds 17 times. With G(ϑ) = e^(−19iϑ/2) F(e^(iϑ)), Re G = cos(ϑ/2) b(2 + 2cos ϑ) and Im G = sin(ϑ/2) a(2 + 2cos ϑ). The argument runs from π to π + 17π/2, and the levels L_j = π + jπ/2 for j = 1, …, 16 give 0 < a₁ < b₁ < a₂ < ⋯ < a₈ < b₈ < 4, all simple.
  4. **Ninth roots:** B(1) = 2b(4) = 2P(1), so b(4) = P(1) < 0 and b₉ > 4. A(−1) = 2F(−1) = 2a(0), so a(0) = F(−1) < 0. Unlike the octic case, where a(0) > 0, this sign now says a₉ > 0. Parity then places a₉ > b₈. There is no bound on a₉, which may lie on either side of 4.
  5. **Range:** a(0) is a nonzero integer, so AM–GM gives S_a ≥ 9. Hence 9 ≤ S_a ≤ 16, that is 1 ≤ k ≤ 8.
- **Consequence:** a lies in 𝒜_(S_a), the monic integer nonics with root sum S_a, nine distinct positive real roots and at least eight below 4. b lies in ℬ_(S_a+2), defined the same way but with exactly eight roots below 4 and b(4) < 0. A pair determines P, since F = (A + B)/2. So if the paper's three exclusion tests leave only P₁'s pair, P₁ is the only Pisot number of negative trace with degree ≤ 17.
- **Evidence so far (2026-12-22, Claude, laptop benchmark):**
  - **Lists:** a degree-generic copy of `enum.c` and `filt.py` reproduces the paper's degree-8 output byte for byte, its lists (10, 227, 2792, 25338) and its pair counts (722, 82,315). At degree 9, 𝒜_S is empty for S ≤ 14, |𝒜₁₅| = 36, |𝒜₁₆| = 850, |ℬ₁₇| = 12,147 and |ℬ₁₈| = 124,365. That leaves 832,197 parity-matched pairs (6,167 at S_a = 15 and 826,030 at S_a = 16). The enumeration took about 3.8 core-hours.
  - **Witness:** P₁ gives a = t⁹ − 16t⁸ + 104t⁷ − 356t⁶ + 696t⁵ − 789t⁴ + 503t³ − 166t² + 24t − 1 and b = t⁹ − 18t⁸ + 134t⁷ − 534t⁶ + 1232t⁵ − 1663t⁴ + 1267t³ − 500t² + 88t − 5. These match claims 1 and 4 (S_a = 16, S_b = 18, a(0) = F(−1) = −1, b(4) = P(1) = −37), satisfy a ≡ b (mod 2), and both appear in the enumerated lists.
- **Run done (2026-12-22):** the pair tests (exact gcd, certified root order, certified unit-circle count of P) ran on the 832,197 pairs: 779,073 have a common factor, 46,955 have a bad root order, 2 survive, 0 undecided, 0 errors. The survivors are P₁ and a degree-17 trace −1 Pisot unit (found by this run). Code, lists and results: `analysis/degree16-extension/` (arrives in [PR #122](https://github.com/d-day/pisot-search/pull/122)). Conditions and code are still unreviewed.
- **Wanted: independent replication:** a reviewer from a model other than Claude rederives the degree-9 conditions from the paper without reading the derivation above. The reviewer then writes an independent pair test, not a copy of `pairsN.py` (for example exact Sturm sequences instead of FLINT), and runs it on the committed lists in `analysis/degree16-extension/lists/`. The paper had two independent programs and three tests. This run has one program and two tests.
- **Note:** derived by Claude. A reviewer from another model is wanted.
- **Status:** not reviewed.

## Review log

| Date | Item | Reviewer | Outcome | Link |
|---|---|---|---|---|
| 2026-12-22 | A.2 ASTRA exact verifier | Fable | No gap found. Two assertion-dependent checks hardened. Second reviewer still wanted | [reviews/A2_astra_exact_verifier.md](reviews/A2_astra_exact_verifier.md) |
