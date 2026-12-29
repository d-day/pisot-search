# Independent check in progress

Starting point `2623fc5f`, 2026-12-28.\
I read the brief and statements before opening the proof blocks in §§2, 3, 5 and 6.\
The original derivation is in `3a0c6d51`.

## Derivation before reading proofs

The circle map g has degree d−2 by counting zeros minus poles in the disk. Each positive turn needs a distinct preimage of 1. Since D/z has degree at most d−2, these are all its roots, simple and positive crossings.

The product of the d−1 inner moduli is 1/θ, strictly below any single one. Thus at 1/θ, P still has sign s, so D is negative there and H(0)<0.

Match the principal parts of Φ at the circle poles by the kernels with weight 1/c. At zero the residue is −2/L. Inversion negates the difference, leaving just the stated Laurent term.

Divide by z−1/z. Each paired kernel contributes 2/c times 1/(yᵢ−y), each endpoint half as much. Strict increase between poles, the positive limit at infinity and the one-sided limits give the asserted ordering.

Reading the two subleading coefficients gives the sums. Modulo two the endpoint factors coincide and their square is zy. Cancelling gives Q̃=yW̃, then cancel y for the three cases with endpoints.

In the Sylvester map (a,b)↦aQ+bW̃ with degrees below m,t, the t shifts of W̃ in those cases can be cancelled by shifts of Q modulo two. In B0, t−1 shifts of Q can be cancelled by shifts of yW̃.

Each cancelled column supplies a factor of two to the determinant even if a leading coefficient vanishes modulo two. The stripped polynomial gives the integer site bounds. At poles and mask sites coprimality supplies nonvanishing for W̃.

Auxiliary products are absolute resultants. On each fixed ordering the tangent to log of a positive affine distance majorizes it globally. Add weighted tangents, strict order slacks and the two zero residuals.

Choose adverse box ends for each variable and A₁, then group algebraic constants before bounding. Equality excludes only with a strict term.

Enumerate weak compositions at mask sites. At each cut enumerate all possible ranks, including both extremes. At a factor declaration remove fixed roots and take the inverse image of the parent parity under multiplication modulo two.

Combine alternative proofs by union, children by intersection. Use open endpoints for sums of nonempty sets of strictly bounded variables.

## Questions from the statements

Three conventions matter for the calculation.

- §8 says all products run over all roots. At a masked site that gives zero for `X`. Use U for `X` and `XG`, all Q roots for `n`.
- §9 uses free sums in the residuals, unlike the full sums in §4. Subtract fixed traces exactly once.
- §9 gives the reversed index as 2−j in a cubic example. In general use degree minus one minus j.

## After reading the proofs

The statement after Theorem 3 in §5(ii) overstates what follows at the endpoints.\
The example below has degree three and trace −2, with no rational root and one root in each interval (−1,0), (0,1), (2,3).

$$P(z)=z^3-2z^2-z+1,\qquad P^*(z)=z^3-z^2-2z+1.$$

The difference is z(z−1), so s=1, e=1, δ=0, t=0 and Q=1. Thus 4 is a pole in A0. At z=1, S(1)=2P(1)=−2, so (2) gives W̃(4)=−1.

Independently, polynomial division gives

$$S=(z+1)(2z^2-5z+2)=(z+1)z(2y-9).$$

Hence W̃(4)=8−9=−1. The root-mode guards in Python and both Rust crates use 1 here when Q(4) is odd. See the [review](../../../docs/reviews/B_root_coordinates_astra.md) for scope.

## Development record

These are the steps before the first pilot.

- `1be4b223` added independent polynomial construction and patterns.
- `8604218d` added tangent evaluation and coverage.
- The new test input `moment(2,1,1,1)` became `moment(2,1,1,2)` with the parent’s approval. For Q=y²−3y+c the square sum is 9−2c, hence 7 then 5. The expectation stayed 5.
- `c57e1281` added a job entry point and tests. All eight tests passed after correcting that input.
- The sample inventory had 148 files and 32 claim ranges matching the text report. Two real witnesses and two invalid edits were checked locally.
- The staged item path expects merged certificate and claim files under `t14/` and `t15/` and the original `claims_report.json` alongside those folders. No corpus was staged.

## Pilot diagnosis on 2026-12-28

The parent reported 26 seconds on `aws-east2` for `astra-indep-1`, exit status 3.\
Six `B0` certificates failed and one sample claim was left open.\
Both programs accepted the control and rejected all five edits.

- In `d27f0332` the last root could take the entire sum of 22.
- In `ddf840e1` the other free roots contribute their lower bounds first. Fixed roots were already removed.
- The [review](../../../docs/reviews/B_root_coordinates_astra.md#why-six-bounds-were-too-high) records the six calculations. All nine unit tests passed.
- I proposed a fresh replay with six separate Rust comparisons in `exact` mode.

## Corrected replay and follow-up

The parent reported `astra-indep-2` at `c7420e0` on `oci-e3-ad2` with 10 cores and 98 seconds of program time.\
I changed my checker after seeing the first disagreement, so this is a corrected replay.

- 148 files, 10,272 certificates checked, 0 failed.
- 32 claims, 0 uncovered, `complete: true`.
- `b0_exact` was true separately for `c00-32`, `c00-348`, `c00-365`, `c00-366`, `c00-534` and `c01-25`.
- Both checkers accepted the control and rejected `negative`, `positive`, `coordinate`, `class` and `drop`.

A separate synthetic witness exposed another loose case after the replay.\
The last companion root could already have a cut, which prevented the sum bound from being used.\
The revised code compares the two complete affine upper bounds and retains the smaller one.

## Staging for unseen groups

I pushed `ad3bb5d7` to `runs/astra-indep-3` for the [two proposals](proposals.md).\
I did not run the queue or contact storage.

- The 16 local tests passed, including the upper-cut example, the eight-way split and simulated object selection.
- The dashboard descriptions passed the wording check.
- The parent still needs to preview each placement before requesting approval. The time and cost estimates depend on the machines and input sizes.
