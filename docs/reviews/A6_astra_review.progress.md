# TL;DR

Independent A.6 review of `35aa98f`. Entries are in work order.

## 1. Before reading the derivation or implementation

**Proven algebra, conditional on the premises below.** Put two points per root on the circle with real part (2-y)/2.
Their moments are sums of Chebyshev polynomials, bounded in absolute value by 2t. Newton recursion makes the kth one affine in E_k with slope -k/L.
Every Gram matrix of consecutive powers must be positive semidefinite. For distinct points the determinant at size 2t is the squared Vandermonde product, equal to disc(f)^2 times both absolute endpoint values.
Orthogonalizing the monomials gives decreasing squared residual norms with successive factors 1-|alpha|^2. Keeping the known factors and bounding later ones by 1 gives an upper bound. Endpoint exponents must be accounted for separately.

**Independent energy derivation.** Give +1 and -1 masses (a-1)/2 and (b-1)/2 to supply the extra endpoint powers by ordered interactions.
Subtract their mutual interaction. This requires nonnegative masses, or another argument. A majorant for log chord distance with negative nonconstant cosine coefficients bounds ordered energy by a constant minus weighted squares of shifted moments, after subtracting the diagonal using squared masses.
One may discard unobserved squares and intersect bounds for different interpolation grids. A lower threshold for the product is still needed for each case.

**Independent tail derivation.** In the log of the reversed polynomial, each unknown from index n has degree at least n, so products of two unknowns first occur at 2n.
The same holds after the circle substitution with leading term of degree one. Minimize the retained weighted sum of affine squares over reals, relaxing integrality.
For certification any proposed residual v gives a lower bound 2 v·x - ||v||² for ||x||². If v is only approximately orthogonal, bound its cross terms on a proved coefficient box or certify the solve.
These are requirements for a sound implementation. No numerical safety inferred.
## 2. Source inspection

**Proven algebra.** The implementation uses y = 2 + z + 1/z, rotating my initial convention by a half turn.
The slope is therefore (-1)^(n+1) n/L, and y = 0 corresponds to -1. The endpoint powers, last reflection coefficient and charged diagonal signs match.

**Open checks.** The bank takes steps of 1, 2 and 4. The unguarded Newton path checks the scale after signed products.
I am checking whether the joint lattice and dual charges have a common norm bound and whether the product threshold follows from the residue identity.
## 3. Threshold and local check

**Proven algebra.** With s = P(0), the fixed polynomial is P* - sP. The mass follows by comparing the constant terms of P*/(P* - sP) at zero and infinity.
The pair product follows from the nonzero integer resultant of the lift with P*, and the two simple endpoint residues give the factors of two in A1.

**Computer-assisted.** The synthetic `check_tp_fast.py` C harness at `-O0`, 12 instances and seed 1, returned zero violations in 2,890 exact comparisons.
The two optimized attempts did not finish under the nine-second cap. No grid work. This checks the dual arithmetic on those rows, not the bank or joint projection.
## 4. Independent stress cases

**Computer-assisted.** Binary64 evaluation of the slow formula with a cancelling one-row input gave 0.8050578013 against an exact energy of about 0.7102096013.
This is a synthetic counterexample to the portable arithmetic claim, not a grid result or a failure of the default fast path.
All nine source replacement patterns of `lat_check.py` occur once. I did not launch its grid driver.

**Proven algebra.** A box-corrected dual value need not bound the unrestricted minimum. I constructed a two-column example where adding the projected norm overcharges.
A joint Gram bound or exact completion of squares avoids this issue. Whether the computed projection causes a false rejection in the search remains undecided.
## 5. Disposition

**Reject the certification claim.** The report separates the exact inequalities from the machine decisions and gives rechecks for each.
The embedded binary64 regression passed. The local Markdown structure check found the expected table and both code blocks.
Math typesetting on GitHub was not checked. No node work or proof setting changes.
