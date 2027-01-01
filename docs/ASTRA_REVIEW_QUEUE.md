# Items waiting for an ASTRA review

This is the list of mathematics that a model other than the author should still review, with `gpt-6.3-astra` as the reviewer.
It sits beside [FABLE_REVIEW.md](FABLE_REVIEW.md), which records every review and its status.
Update both when a review lands.

## How a review is run

Routing and effort levels are in [MODEL_ROUTING.md](MODEL_ROUTING.md).
These rules are specific to this list.

- **Fresh eyes:** give the reviewer the goal, the requirement and the files, not the author's conclusions or earlier review files.
- **Derive first:** the reviewer derives the claim from the statement before reading the derivation under review.
- **Plan only:** a subagent never starts a node or does anything on the `APPROVAL-GATE` list. It returns findings and a plan.
- **Record:** the review goes into `docs/reviews/`, and the status and review-log row in `docs/FABLE_REVIEW.md` are updated in the same PR.
- **Claim levels:** keep `proven`, `computer-assisted` and `measured` apart, as the existing reviews do.

## Queue

- **`A.13`:** done. Reviewed by ASTRA on 2026-12-26, no gap found: [reviews/no-fly-zone_A13_root_caps.md](reviews/no-fly-zone_A13_root_caps.md).
- **`C.1`:** wanted. See below.
- **`A.6`:** reviewed by ASTRA on 2026-12-31, gaps found: [reviews/elbowroom_A6_astra_review.md](reviews/elbowroom_A6_astra_review.md). See below.
- **`A.10`:** done. Reviewed by ASTRA on 2026-12-31, approved: [reviews/no-fly-zone_A10_astra_review.md](reviews/no-fly-zone_A10_astra_review.md). Two small checker findings in `caps_check.py`.
- **`A.9`:** wanted. See below.
- **Items 15–17:** reviewed by ASTRA on 2026-12-31: 15 approve with conditions, 16 approve, 17 reject cache reuse as it stands: [reviews/A15_17_astra_review.md](reviews/A15_17_astra_review.md).
- **`A.14`, exact re-check, second round:** not requested yet. ASTRA reviewed the first version of `ENUM_Q_A14_EXACT` (#956) in #961 and rejected proof use. The author's answers to High 1, High 2 and High 3 are on #956 and are unreviewed; see "Changes after ASTRA's review" and "The gaps ASTRA named: status" in [reviews/A14_exact_guards_design.md](reviews/A14_exact_guards_design.md). A later review should cover `a14x_box`, `a14x_newton`, the upper side of `a14x_range`, `a14x_disc_primes`, the ten part 2 sites, the split bounds in `q_search.py` and the replay.
- **Item 15, exact re-check (`ENUM_Q_LASTLOOK_EXACT`, old name `ENUM_Q_LF_EXACT`):** reviewed by ASTRA: ordinary exit approved with conditions ([reviews/last-look_A15_951_astra_review.md](reviews/last-look_A15_951_astra_review.md)), both fixed-factor exits approved for research ([reviews/last-look_A15_lf_exact_astra_recheck.md](reviews/last-look_A15_lf_exact_astra_recheck.md)).\
  Promotion to default at `ENUM_Q_VERSION = 8` (`PR #1002`): ASTRA sign-off wanted.

## C.1: the degree-9 conditions

The item shows that a Pisot number of negative trace and degree at most 17 gives a pair of monic degree-9 integer polynomials with five conditions.
A finite exclusion run over committed lists then leaves two survivors.
Details are in item `C.1` of [FABLE_REVIEW.md](FABLE_REVIEW.md).

- **Reviewed so far:** Fable, the same family as the author: [reviews/plus-one_C1_degree9_conditions_review.md](reviews/plus-one_C1_degree9_conditions_review.md). It found no gap in the five conditions and corrected two wording errors.
- **Task 1:** rederive the degree-9 conditions from the paper, without reading the derivation in `C.1` first.
- **Task 2:** write an independent pair test, not a copy of `pairsN.py`. Exact Sturm sequences are one option. Run it on the committed lists in `analysis/degree16-extension/lists/`.
- **Task 3:** re-enumerate the lists for `S_a = 16` and for the `b` lists. Fable re-enumerated only the `a` lists for `S_a ≤ 15`.
- **Open point:** completeness of the lists rests on `long double` margins in `enumN.c` that are measured, not proved.
- **Success:** the independent test reproduces the 832,197 pair count, the split into 785,232 common factors and 46,963 bad orders, and the two survivors.

## A.6: energy-LP, Toeplitz and tail-penalty bounds

The item claims that the unit-circle moment, Toeplitz/Verblunsky and energy-LP bounds, plus the certified tail penalty, are valid lower bounds.
They are on by default in every non-RAW mode of `enum_q.c`, so an error would remove real candidates.

- **Reviewed so far:** Fable, the same family as the author, on 2026-12-26: [reviews/A6_A9_same_model_review.md](reviews/A6_A9_same_model_review.md). No gap in the mathematics.
- **Open point 1:** the Toeplitz infeasibility test (`om < -1e-9L`, `enum_q.c:1038`) has only a measured margin, about 17 times at `t = 14` and 10 times at `t = 15`. A proof of the rounding error, or an exact decision near the threshold, would close it.
- **Open point 2:** the energy and tail float tests rest on an estimate, not a proof, and nothing compares the C binary with exact arithmetic.
- **Open point 3:** the tail penalty hard-codes the x87 epsilon without a `LDBL_MANT_DIG` guard.
- **Not covered by the first review:** the `vb_whole_lb` premise, `ENUM_Q_TP_FAST=1`, `lat_prune` and the C binary itself.
- **ASTRA review, 2026-12-31:** reject the claim that the C decisions are certified: [reviews/elbowroom_A6_astra_review.md](reviews/elbowroom_A6_astra_review.md).
  - **Proven:** the real-arithmetic bounds and the `vb_whole_lb` premise, for both traces and all four cases.
  - **High:** the Toeplitz tolerance is asserted, not propagated through the recursion; the joint `lat_prune` projection lacks a proof; the energy and tail decisions have no end-to-end enclosure.
  - **Medium:** the slow tail penalty can overstate on a binary64 `long double` (a constructed input gives `0.805` against an exact `0.710`); signed products in `enum_q.c:992-1009` come before the size check.
  - **Not found:** any lost Pisot unit. No node runs were made.
  - **Next:** repairs touch the proof path (`PROOF-PATH`) and need Drew's approval first.

## A.9: direct test of ASTRA's leftover polynomials

The item claims that when the walk of item 2 runs to full depth, the polynomials it leaves are the only ones in the simplex that can be Pisot, and that a Schur–Cohn count decides each.

- **Reviewed so far:** Fable, the same family as the author, in the same file as `A.6`. No gap, given item 2.
- **Open point 1:** a Schur–Cohn tie is decided by a 60-digit numerical root test, not exactly (`pisot_solver.py:207-216`). The review file says one sentence in the item overstates "exact".
- **Task:** decide ties exactly, or show that the numerical decision is always right.
- **Why ASTRA:** the walk of item 2 is ASTRA's own, so ASTRA can say whether the leftover set is what the walk was meant to leave. Fable wrote item 9 and is not an independent reviewer of it.

## Other open reviews

The root-coordinate review has been requested, and is listed here until it lands.

- **`A.14` guard band:** ASTRA's second review (#946) and its review of the exact re-decision (#961) are in; the second round is listed above and has not been requested. Turning the switch on for proof work needs approval because it touches the proof path.
- **Root-coordinate certificates (`#215`):** an independent re-implementation of the checker and of §8 to §10 was requested from ASTRA on 2026-12-28.\
  The brief is [ASTRA_REVIEW_ROOT_COORDINATE_CUTS.md](ASTRA_REVIEW_ROOT_COORDINATE_CUTS.md); no review has landed yet.
