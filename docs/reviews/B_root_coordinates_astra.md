# Independent check of the root-coordinate certificates

**Finding in [§5(ii)](../../analysis/root_coordinate_cuts/DERIVATION2.md#5-theorem-3-the-parity-link)** — the companion polynomial can be odd at an endpoint pole.\
The stronger bound stated there would be unsafe.\
The three root-mode implementations inspected use the weaker, valid bound.

*Reviewer* `gpt-6.3-astra`, high effort, 2026-12-28.\
I did not write the original derivation or checkers.\
**Verdict pending** for the certificate runs at `t = 14` and `t = 15`.

## Counterexample

Theorem 3 gives the right congruences.\
The subsequent consequence (ii) claims evenness at integer roots of the augmented polynomial, except at 2 in `B0`.

$$P(z)=z^3-2z^2-z+1.$$

The signs at −1, 0, 1, 2, 3 are −, +, −, −, +. Hence there is one root in each of (−1,0), (0,1), (2,3). Neither possible rational root is a zero, so this monic cubic is irreducible and defines a Pisot unit of trace −2.

Subtracting P from its reciprocal gives z(z−1). Thus `A0` has t=0, L=1, Q=1, with the extra pole at 4. Evaluating S at 1 gives twice P(1), so W̃(4)=−1.

Direct expansion also gives

$$S=(z+1)(2z^2-5z+2),\qquad \widetilde W(y)=2y-9.$$

The statement allows degree three.\
The cubic cannot occur in either target row.\
In general the extra endpoint is a root of Q̃ without being a root of Q.

## Which checks depend on this

The relevant terms are `W4` in `A0` and `W0` in `B1`.\
At either endpoint use 1 for odd Q and 2 for even Q, as in §8.\
Interlacing gives nonvanishing, while Theorem 3 gives parity.

I inspected these paths after writing my checker.\
The files match the corresponding sources at the report’s commit `4b0e114c`.

- [Python](../../analysis/root_coordinate_cuts/certify2.py) sets `wmin` at lines 383–386 and uses it at line 691.
- [Rust](../../rust/certcheck/src/rootmode.rs) computes `q_odd` from the class and removed factors, then sets the endpoint bounds at lines 325–342 and uses them at line 946.
- [Fast Rust](../../rust/certcheck-fast/src/rootmode.rs) has the same guards. Its [fast path](../../rust/certcheck-fast/src/fast.rs) uses `rl.w` at line 747.

I found no use of the false stronger endpoint bound there.\
An erroneous class assignment could still affect a certificate.\
The independent coverage walk must test that possibility against real trees.

## Independent construction

I committed the [derivation](../../analysis/root_coordinate_cuts/indep/progress.md) before reading the proof blocks.\
The root order, two sums, parity link and power of two in the resultant agree with my derivation.

The [implementation](../../analysis/root_coordinate_cuts/indep/) uses standard Python.\
It reads the record format, including the order of the strict inequalities indexed by `kap`.\
It does not import the generator or the original checkers.

- `numbers_exact.py` constructs real cyclotomic polynomials and isolates every root by rational sign changes. It encloses correctly rounded `Decimal.ln` values with adjacent representable numbers.
- `patterns.py` constructs the interlaced order. When Q loses a factor, the possible quotient classes are all preimages of the parent class modulo two.
- `witness.py` uses exact rational derivatives and maximizes the tangent over enclosing intervals. It checks signs for the distances with positive weight.
- `coverage_check.py` unions verified ranges and intersects the children of each split. Empty pairs are checked again with every certificate and split disabled.

In §8 the `X` product must use the free roots of U.\
Using every Q root at a masked site would give zero.\
In §9 the reversed index in the mirror identity generalizes to degree minus one minus the index.

## Run record

Local checks preceded the cluster pilot.\
The first sample witness in `root_t14_A0_L8_m0_c00_57_59.jsonl` gave a negative upper bound.

- Eight unit tests passed, including the four factors with even evaluations.
- A second single check accepted line 134 of `root_t14_A0_L8_m0_c11_60_66.jsonl` with `c5` in state `w`.
- A negative weight and a coincident root were rejected by the new checker.
- The 32 sample claim ranges matched the [text report](../../analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt).
- The first named empty pair follows from the sum alone. With `t = 15`, `A0`, `L = 2`, `mask = 2`, `A₁ = 57`, the total 1.5 cannot include the fixed root 2.

## Sample pilot

The parent reported that `astra-indep-1` ran `d27f0332` on `aws-east2` in 26 seconds.\
The program exited with status 3.\
It read 148 files and checked 10,272 certificates and 32 claims.

- Both programs accepted the control.
- Both rejected `negative`, `positive`, `coordinate`, `class` and `drop`.
- My checker rejected six original records and left the claim at `claims_t14_L8.jsonl:17` open for first coefficients 49 through 51 in classes `00` and `01`.
- The other 31 claims were covered.

## Why six bounds were too high

My first checker allowed the last companion root to use the entire sum of 22.\
That is a valid upper bound, but it ignores the contributions required from the other 13 roots.\
The reported Rust acceptance is mathematically justified for all six witnesses.

The affected records are in two files.

- `00` refers to `root_t14_B0_L8_m0_c00_49_51.jsonl`.
- `01` refers to `root_t14_B0_L8_m0_c01_49_51.jsonl`.

Every record uses only the logarithm `n`, with weight 1 and no strict slack. The only declared polynomial is `c7` in state `n`. No mirrored partner, fixed root or integer site weight occurs, so neither mirror cancellation nor the `B0` rule for `W2` explains these differences.

Write the two equality weights after division by `lden` as u and w. The 196 distances each contribute one to the gradient dotted with the point, by homogeneity. For the largest first coefficient A in the record the constant term of the tangent is

$$
C=\log\left(2\cdot 8^{14}\prod_{i,j}|y_i^*-v_j^*|\right)-196-u(28-A/8)-22w .
$$

All six have positive u, so smaller first coefficients only lower the bound. The maximum uses 51 at `00:32` and `01:25`, and 50 elsewhere. The last coordinate has positive coefficient

$$
g=w+\sum_{i=1}^{14}\frac{1}{v_{14}^*-y_i^*}.
$$

Let the lower cut for each free root be the left endpoint of its interval. Since each companion root exceeds the corresponding free root, the first 13 companion roots must consume at least the sum of the first 13 lower cuts. Thus the replacement cap and bound are

$$
H=22-\sum_{i=1}^{13}\ell_i,\qquad B_{\rm new}=B_{\rm old}-g(22-H).
$$

The table gives rounded values for reproducing the correction.

| Class:line | g | H |
|---|---:|---:|
| `00:32` | 16.785337823 | 4.499336019 |
| `00:348` | 7.734912736 | 9.048917340 |
| `00:365` | 17.018340775 | 4.609252283 |
| `00:366` | 26.559000783 | 4.054294151 |
| `00:534` | 3.686649822 | 8.185980679 |
| `01:25` | 16.785337823 | 4.499336019 |

These are the resulting upper bounds with the common multiplier denominator divided out.

| Class:line | Original | Corrected |
|---|---:|---:|
| `00:32` | 205.116295 | −88.638262 |
| `00:348` | 88.746734 | −11.428760 |
| `00:365` | 269.732725 | −26.228946 |
| `00:366` | 460.278599 | −16.341417 |
| `00:534` | 29.543625 | −21.383827 |
| `01:25` | 205.116295 | −88.638262 |

The [second calculation](../../analysis/root_coordinate_cuts/indep/test_b0.py) rebuilds the boxes directly from counts and brackets the two cubic roots by bisection.\
It computes the gradients by differentiating products, and bounds the logarithm with a rational series and a geometric remainder.

Every corrected result lies inside the separate interval, each narrower than 5 × 10⁻²³.\
The signs are strict by more than 11, so the zero rule and rounding cannot explain the discrepancy.

## Corrected replay

I changed the checker after seeing the six disagreements.\
The parent reported the following results from `result.json` for `astra-indep-2` at `c7420e0` on `oci-e3-ad2`.\
The program ran for 98 seconds on 10 cores.

- All 148 files were read.
- All 10,272 certificates passed, with 0 failures.
- All 32 claims were covered, with 0 uncovered and `complete: true`.
- In `exact` mode, `certcheck-fast` individually accepted `c00-32`, `c00-348`, `c00-365`, `c00-366`, `c00-534` and `c01-25`.
- Both programs accepted the control.
- Both rejected `negative`, `positive`, `coordinate`, `class` and `drop`.

This establishes agreement on the sample after correction.\
The checker learned from the first run, so this sample cannot serve as an independent first attempt again.\
It leaves the rest of the corpus and the validity of the general method open.

## Another loose bound

After the replay I tested the last root when it already has an upper cut.\
The replay version then ignored the sum bound.\
The Rust [format notes](../../rust/certcheck/README.md) describe this issue at `fb_t14_B0_L5_m0_c01_23.jsonl:6556`, which I have not retrieved.

I constructed a separate [test](../../analysis/root_coordinate_cuts/indep/test_indep.py) in `B1` with t=4, L=2 and first coefficient 3. The five companion roots sum to 6 and the first four exceed 0, 1, 1 and 1. So the fifth is below 3 even though its explicit cut is 4.

With the multipliers in `test_last_root_with_cut`, the tangent reduces to

$$
-1/2-v_1+(v_5-y_4)/2.
$$

The lower bound on the fourth free root is 2. Using 4 gives an upper bound of 1/2, whereas 3 gives zero, enough because the weighted slacks are strict. The implementation now takes the lesser of both bounds and preserves the original cut as a candidate.

This change came after `astra-indep-2`.\
The synthetic test passes locally.\
The effect on real claims is undecided.

## Different ways to split a pattern

There is a second distinction when a split record is missing.\
The independent walk follows explicit cuts.\
The Rust notes describe inserting every root of a factor at once in state `q` or `w`.

I checked line 133 of `root_t14_A0_L8_m0_c11_60_66.jsonl` in the sample.\
It cuts at the second root of `c5` in state `w`.\
The seven free roots in the affected interval have eight possible distributions.

Two distributions are empty by the interval check.\
The other six require further evidence.\
Both constructions reach the same distribution list if the intermediate split is present.

With that record removed, my walk cannot use its descendants through that path.\
The direct partition can still reach them because strict interlacing forbids a free root at that cut.\
I have not run the two programs on the altered file.

## What remains open

The [proposed jobs](../../analysis/root_coordinate_cuts/indep/proposals.md) test different parts of the argument.

- The four watch witnesses for `t = 14`, `A0`, `L = 7`, `A₁ = 46`.
- The full list of 5,554 empty pairs at `t = 15`.
- Unseen root and level-two claims from the six sweep sources.

No search exclusion is approved by this review.
