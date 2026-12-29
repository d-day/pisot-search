# Independent check in progress

Starting point `2623fc5f`, 2026-12-28.\
Read the brief and statements first, withholding the proof blocks in §§2, 3, 5 and 6.

## Derivation before reading proofs

The circle map g has degree d−2 by counting its zeros minus poles in the disk. Each of the d−2 positive turns needs a distinct preimage of 1. Since D/z has degree at most d−2, all these roots are simple and positive crossings. No other root is possible. The product of the d−1 inner moduli is 1/θ, strictly below any single one. Thus at 1/θ, P still has sign s, so D is negative there and H(0)<0.

Match the principal parts of Φ at the circle poles by the kernels with weight 1/c. At zero the residue is −2/L. Inversion negates the difference, leaving just the stated Laurent term. Divide by z−1/z. Each paired kernel contributes 2/c times 1/(yᵢ−y), each endpoint half as much. Strict increase between poles, the positive limit at infinity and the one-sided limits give the asserted ordering. Reading the two subleading coefficients gives the two sums.

Modulo two the endpoint factors coincide and their square is zy. Cancelling gives Q̃=yW̃. Cancel y for the three cases with endpoints. In the Sylvester map (a,b)↦aQ+bW̃ with degrees below m,t, respectively, the image modulo two is multiples of Q in those cases and of W̃ in B0. Equivalently, in B0 the t−1 shifts of Q can be cancelled by shifts of yW̃. Hence the determinant contains at least the claimed powers of two even if a leading coefficient vanishes modulo two.

The stripped integer polynomial gives the site lower bounds. The W bounds need both a parity and a reason the value cannot vanish. Coprimality supplies the latter at poles and mask sites. Auxiliary products are absolute resultants. On each fixed ordering, the tangent to log of a positive affine distance majorizes it globally. Add weighted tangents, strict order slacks and the two zero residuals, choose adverse box ends for each variable and A₁, and group algebraic constants before bounding. Equality excludes only with a strict term.

Enumerate weak compositions at mask sites. At each cut enumerate all possible ranks, including both extremes. At an auxiliary declaration remove the fixed roots and check the inverse image of the parent parity under multiplication modulo two. Test coverage by union of alternatives and intersection over children. Empty intervals are open at strict endpoints.

## Questions from the statements

- §8 says all products run over all roots. At a masked site that would give zero in X. Use U for X and XG as required by §§7–8, and all Q roots for n.
- §9 uses free sums in the residuals, unlike the full sums in §4. Fixed traces must be removed exactly once.
- §9 writes the reversed index as 2−j. That works for the cubic example only. Use degree minus one minus j.
- No certificate job has run yet.
