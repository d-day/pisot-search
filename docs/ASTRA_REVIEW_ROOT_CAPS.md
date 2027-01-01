<!-- docs-lint: off -->
# Review request for GPT-6.3-Astra: the root-bound caps (item A.13)

*Prepared 2026-12-22. Repository base: `main` after PR [#146](https://github.com/d-day/pisot-search/pull/146).
Principal investigator: Drew (`d-day`). Author of the claim under review: Fable.*

## What we are asking

Please review, independently, the claim behind `ROOT_EXCL_L` in `muse-resume/pipeline/worker.py`:
fifteen (t, case, L) cells at t = 14–17, just below your whole-branch caps of
[ASTRA-branches.md](ASTRA-branches.md), contain no Pisot unit of trace −2.

**These caps are already live.** Drew approved them and PR #146 switched them on, so the production
search skips those 15 cells now. If the claim is wrong, the search may skip a real Pisot polynomial.
That is why this review matters, and why it has to come from someone other than Fable: Fable wrote
the argument, the checker and the tests, so its own review would not be independent.

The argument extends yours, so you are the natural reviewer. Please do not rely on Fable's
conclusions, its test results or its summaries, including the ones in this file. Work from the
statement and the code.

## What to read

| File | What it is |
|---|---|
| [analysis/root_caps/DERIVATION.md](../analysis/root_caps/DERIVATION.md) | The inequality, step by step |
| [analysis/root_caps/certify.py](../analysis/root_caps/certify.py) | The exact checker (standard library, interval arithmetic) |
| [analysis/root_caps/caps_witnesses.jsonl](../analysis/root_caps/caps_witnesses.jsonl) | The 140 certificates |
| [analysis/root_caps/check_caps.py](../analysis/root_caps/check_caps.py) | Coverage, kernel and premise checks |
| [analysis/root_caps/README.md](../analysis/root_caps/README.md) | The cells, evidence and limits |

## The parts most in need of review

1. **The resultant identity (DERIVATION.md §4).** |Res(H₀, P*)| = |P(1)|^{1−e} |P(−1)|^{1−δ} n²
   with n = ∏_{i<j}(1 − α_iα_j) a nonzero integer, and the per-case table in terms of Q(0), Q(4).
   Your caps use only |Res| ≥ 1. Check the proof, the sign and leading-coefficient bookkeeping
   when D = P* − sP is replaced by H₀, and the endpoint values in each of B0, B1, A0, A1.
2. **What happens to stripped sites in the identity variants.** Once the identity is used,
   ν_j = |P*(β_j)| at a stripped site appears with both signs. The checker treats it as an unknown
   ≥ 1 and takes a supremum, which needs λ_j ≥ 2. Is that supremum right, and is ν_j ≥ 1 justified?
3. **The pair-reduced energy (§5).** ∏_ζ |ζ − ζ̄| = X₀X₄/L² exactly, and the extra right-hand term
   −Np + Σ w_k m_{2k}, with m_{2k} ≤ N for 2k > M − 2. Variant `disc` rests on this. All seven
   case B cells use it.
4. **The bound of §6 as the checker computes it.** Exponents ε_j per variant, Λ, c_κ, ℓ_k, the
   free-moment maximum, and the integer supremum Ξ with its parity rules (including Q(0) even in B0
   and the parity bonus in B1 and A0). Does `certify.py` compute exactly the number in §6?
5. **Coverage.** `check_caps.py witnesses` must refuse any cell that lacks a mask or a first
   coefficient in [L(2+e−δ) + ⌊L²/2⌋ + 1, 2tL − 1], and any hole below your threshold. Is that range
   the full admissible range, and are the eight masks all cases?
6. **The kernel.** Same Cohn–Kumar kernel as your §5, but this checker also needs upper bounds on
   the weights (variant `disc` adds w_k with a plus sign). Check the two-sided enclosure of 𝓗_j,
   including the tail bound.

Steps taken from your own argument (sites, AM–GM, identity (2), energy inequality (4)) were
reviewed in [reviews/no-fly-zone_A1_astra_L_caps.md](reviews/no-fly-zone_A1_astra_L_caps.md); a second look is welcome
but not the priority.

## How to check

```
python3 analysis/root_caps/check_caps.py witnesses   # 5 s, standard library
python3 analysis/root_caps/check_caps.py kernel      # under a minute, needs mpmath
python3 analysis/root_caps/check_caps.py premises    # about 25 min, needs mpmath
python3 -m unittest analysis/test_root_caps.py
```

The premise test uses real Pisot unit polynomials of any trace, with L from 1 to 5. The capped
cells have L from 8 to 11 and trace −2, so the test checks formulas, not those cells. A separate
recomputation of a few certificates with your own code would be the strongest check.

## What to send back

- **A verdict:** no gap found, or a gap with the step, a counterexample if you have one, and
  which certificates or cells it affects.
- **A review file** in the style of [reviews/no-fly-zone_A1_astra_L_caps.md](reviews/no-fly-zone_A1_astra_L_caps.md),
  to be saved as `docs/reviews/no-fly-zone_A13_root_caps.md`, and a line for the review log in
  [FABLE_REVIEW.md](FABLE_REVIEW.md).
- **If you find a gap:** say so first. Drew will take the 15 cells out of `ROOT_EXCL_L` until it
  is fixed.

Please keep attribution: the identity and the pair reduction are Fable's; the framework is yours.
