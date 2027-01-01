# Review of item A.4: L = 1 needs no search

*Reviewer: Fable, 2026-12-22. Reviewed: [ASTRA-Round-2.md](../ASTRA-Round-2.md) §3,
`cyclo2.py` in `docs/ASTRA-Round-2.zip`, and the L loop in `muse-resume/pipeline/worker.py`
(`range(2, 61)`).*

**Verdict: reviewed, no gap found.** No Pisot unit of trace −2 and degree ≤ 37 has L = 1,
so the worker is right to start at L = 2. The proof holds step by step, and an
enumeration I wrote separately agrees with ASTRA's on every one of the 16,085 cases.

## The claim, and what the search needs from it

When L = 1 the pole polynomial H is monic with all roots on the unit circle, so by
Kronecker's theorem it is a product of distinct cyclotomic polynomials. ASTRA lists
every such product up to a degree bound and shows the pole masses cannot fit, except
for one product per trace.

| Trace | Degrees covered | Products with positive total mass | Not excluded |
|---:|---:|---:|---|
| −1 | ≤ 16 | 145 | one, at degree 16 |
| −2 | ≤ 38 | 16,085 | one, at degree 38 |
| −3 | ≤ 72 | 2,694,067 | one, at degree 72 |

The search runs trace −2 up to degree 37. The one product that survives is at degree 38,
outside that range. **So the search needs only the sieve.** It does not need the Round 1
classification of the polynomials that belong to the surviving product; that result
(section C of the review list) matters for uniqueness at degree 38 and is not reviewed
here.

## The argument, checked step by step

| Step | What it needs | Checked |
|---|---|---|
| Shape of H | H = Φ₁^ε ∏ Φ_m over distinct m > 1, with ε = 1 exactly in case A | Yes. The roots are simple and on the circle; 1 is a root exactly in case A |
| Total mass | W = 2(r − k − ε) − 1 with r = −Σ μ(m), and W > 0 | Yes. It is the first-moment identity of [item A.1](no-fly-zone_A1_astra_L_caps.md) with L = 1, since the primitive mth roots sum to μ(m) |
| Mass of one orbit | At least f·(\|disc Φ_m\| ∏ \|Res(Φ_m, Φ_j)\|)^(−1/f), f = φ(m), over all other indices j including 1 | Yes. Res(Φ_m, P\*) is a nonzero integer; then AM–GM |
| Discriminant and resultant formulas | \|disc Φ_m\| = m^f / ∏ p^(f/(p−1)); \|Res(Φ_a, Φ_b)\| = p^φ(a) when b/a is a power of the prime p, else 1 | Standard; also checked against exact values, see below |
| Component lemma: integer | The mass of a linked component is a positive integer | Yes. Components have resultant ±1 with everything else and with z, so P\*/D splits over the integers; the mass is ±B(0) |
| Component lemma: even | It is even when J(1) is odd | Yes. Pairing ζ with its conjugate gives 2B(1) = J(1)·mass. J(1) is odd exactly when no index is 1 or a power of 2 |
| Rounding in `cyclo2.py` | Orbit bounds rounded down, component totals rounded up to the next allowed integer | Yes. `lower` finds the largest integer v with v^f·R ≤ (f·10⁷)^f |
| Every index is listed | φ(m) ≤ N forces m ≤ 2N² | Yes. φ(m)² ≥ m/2, by prime powers |
| Every product is listed | Each subset of indices with degree ≤ N is visited once | Yes |
| Pruning | A subtree is skipped only if W > 0 is unreachable in it | Yes. Indices are in order of φ, so each further index costs at least the current φ and raises r by at most 1 |

One consequence worth recording: **the result also covers every trace below −2.** For a
fixed product, W falls by 2 for each step of k while the mass floor stays the same, so a
product excluded at trace −2 is excluded at trace −3, −4 and so on. Up to degree 37 that
is all of them.

## Tests

`analysis/astra/l1_check.py` (new). Output: `analysis/astra/l1_check_run.txt`.

**ASTRA's script as shipped.** `cyclo2.py` reproduces the table above, in 35 seconds.

**`formulas`.** 72 indices have φ(m) ≤ 36, which is every index a denominator of degree
≤ 38 can use. For all of them the discriminant formula equals the exact integer
discriminant, and for all 2,556 pairs the resultant formula equals the computed
resultant.

**`sieve`: the enumeration redone.** Three independent pieces:

1. The number of products with positive mass, counted by dynamic programming with no
   search at all: 20 + 125 at trace −1, 2,746 + 13,339 at trace −2, 503,795 + 2,190,272 at
   trace −3. All equal ASTRA's counts.
2. The products at trace −1 and −2 listed again, in a different order (by index, not by
   φ) and with a different pruning rule (the exact best reachable r).
3. Each one excluded by separate code that uses exact discriminants and resultants in
   place of the closed formulas, and interval arithmetic in place of ASTRA's integer
   rounding.

The two tests agree on all 145 and all 16,085 products. One product survives in each:
indices 2, 3, 5, 7 at degree 16, and 2, 3, 5, 7, 11, 13 at degree 38, both in case A.

**`premises`: the lemma on real Pisot polynomials.** 1,060 real Pisot unit polynomials
have L = 1 (528 in case A, 532 in case B; five of negative trace, the rest of trace ≥ 0,
with the trace as a parameter).

| Fact used by the proof | Result |
|---|---|
| H is a product of distinct cyclotomic polynomials | 1,060 of 1,060 |
| Total mass equals 2(r − k − ε) − 1 | 1,060 of 1,060 |
| Each orbit's mass is at least its bound | 3,361 of 3,361; equal to the bound in 582 |
| Each component's mass is a positive integer | 1,159 of 1,159; exactly 1 in 121 |
| The mass is even when the lemma says so | 99 of 99; exactly 2 in 85 |
| Neither sieve excludes a real polynomial | 1,060 of 1,060 |

The bounds are met with equality often, so a bound set too high would have been caught.
In 118 polynomials the sieve's mass floor equals the true total mass exactly: the test
passes with no room to spare there.

## Limits of this review

* **One reviewer.** A second review from another model is still wanted.
* **The worker skips L = 1 whatever trace and degree it is given.** The sieve covers trace
  −1 up to degree 15, and trace −2 and below up to degree 37. Those are the worker's
  defaults. A run with a larger `--d-max`, or with trace 0 or above, would skip L = 1
  without a proof, and at trace −1, degree 16 it would miss a polynomial that exists.
* **Trace −3 to degree 72 was only counted again, not excluded again.** My separate
  enumeration confirms the 2,694,067 count; the exclusions at trace −3 are ASTRA's run
  alone. The search does not use them.
* **Out of scope.** The Round 1 classification behind "exactly 1, 1 and 3 polynomials",
  and everything for L ≥ 2.
