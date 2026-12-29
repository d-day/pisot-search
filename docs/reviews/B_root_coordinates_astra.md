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

Only small local checks have run.\
The first sample witness in `root_t14_A0_L8_m0_c00_57_59.jsonl` gave a negative upper bound.

- Eight unit tests passed, including the four factors with even evaluations.
- A second single check accepted line 134 of `root_t14_A0_L8_m0_c11_60_66.jsonl` with `c5` in state `w`.
- A negative weight and a coincident root were rejected by the new checker.
- The 32 sample claim ranges matched the [text report](../../analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt).
- The first named empty pair follows from the sum alone. With `t = 15`, `A0`, `L = 2`, `mask = 2`, `A₁ = 57`, the total 1.5 cannot include the fixed root 2.

The proposed sample pilot will compare a control and five altered inputs with `certcheck-fast` in `both` mode.\
No cluster run, watch-item comparison, full empty-pair check or full claim replay has taken place.\
No search exclusion is approved by this review.
