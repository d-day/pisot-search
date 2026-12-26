# Pisot search: class-level pruning proposals (trace −2)

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

Claude · 20 December 2026 · requested by Drew (d-day)

## Summary

**Correction (07:40):** my first estimate of a large non-unit speedup was wrong.\
The sign choice D = P\* − sign(c0)·P is still proved and still lowers the leading coefficient from |c0| + 1 to |c0| − 1.\
But the off-circle root of D grows by the same factor: in 12 random cases, (leading coefficient) × |x| ≈ β for both signs.\
Once that is counted, both signs give about the same number of candidates (section 1).\
For |c0| = 2, D is monic and splits into cyclotomic factors times one Salem factor.\
The Salem factor can sit anywhere up to |x| ≈ 2β < 24, so it is not a cheap sieve (section 2).\
On the unit side (L ≥ 2), the exact lemmas I proved and tested remove nothing from the saved survivors and don’t touch the tree.\
Several directions that look promising on paper are dead ends (section 5).

Repo snapshot: d-day/pisot-search at 96bd662 (2026-12-20).\
No existing file is changed by this note.

| Rank | Proposal | Class it removes | Status | Size of the effect |
| --- | --- | --- | --- | --- |
| 1 | Pair sign and mass identity for non-units | Rules out an off-circle root x > 1 for every non-unit; gives W + 2a = −(m+1)/(m−1) with negative pair mass a | Proved (section 1); 600/600 random checks | Settles the root-location gap the repo listed and gives one fixed mass identity per task |
| 2 | Non-unit sign choice: D = P\* − sign(c0)·P | Lowers L from \|c0\|+1 to \|c0\|−1 | Proved; 900 random checks, 0 failures | Corrected: little or no saving.<br>The off-circle root’s range grows by the same factor, so a Monte Carlo model puts the count ratio between the signs at 0.5 to 2.3 at t = 17 |
| 3 | \|c0\| = 2 Kronecker structure | D = cyclotomic factors × one Salem factor, and every Taylor coefficient of P\*/D is an integer | Proved; 200 random factorizations | Not a cheap sieve: about 10^24 raw Salem candidates at t = 17 (Monte Carlo).<br>It needs energy pruning like the unit search |
| 4 | Component integrality for L ≥ 2 | Q with a cyclotomic component of unit resultant and W below 1 or 2 | Proved | 0 of 5,086 saved survivors removed; leaf-only, 0 nodes saved |
| 5 | A0 endpoint parity bit | Floor on the mass at z = 1 in case A0 rises from 1/Q(4) to 2/Q(4) when Q(4) is even | Proved | 0 effect: no A0 survivors at t ≤ 11 |
| 6 | Exterior-root window | Pins β near L(1+W)/2 | Proved identity; checked on P₂ to 10^-12 | Weak alone; the conditional β > 3 route removes 6 of 5,086 survivors |

I installed sympy, mpmath, numpy and scipy in my own cloud sandbox to run these tests. sympy and mpmath are listed in cluster/requirements.txt.

## 1. Non-unit sign choice: leading coefficient |c0| − 1 instead of |c0| + 1

For every non-unit task, enumerate the half-form of D = P\* − sign(c0)·P.\
Its leading coefficient is |c0| − 1.\
The plan in branch\_b.py uses S = P\* + P for c0 ≥ 2 and T = P\* − P for c0 ≤ −2, which both have leading coefficient |c0| + 1.

### Argument

Let P be a Pisot polynomial of degree d with c0 = P(0), m = |c0| ≥ 2, s = sign(c0), and D = P\* − sP.

1. **Leading and constant terms.**\
   The z^d coefficient of D is c0 − s = s(m − 1).\
   The constant term is 1 − s·c0 = 1 − m.\
   So |lc(D)| = |D(0)| = m − 1.
2. **Circle roots.**\
   P\*/P is unimodular on the circle with winding 1 − (d − 1) = 2 − d.\
   So it hits s at least d − 2 times, and D has at least d − 2 simple roots on the circle.\
   This is the repo’s own argument (handoff\_verify2/nonunit/REPORT.md) and works for either sign of s.
3. **The other two roots.**\
   D\* = −sD, so roots come in pairs ζ, 1/ζ̄.\
   The remaining two roots are either on the circle or a real reciprocal pair x, 1/x.
4. **Where the pair sits.**\
   If c0 ≥ 2 and d is odd, D(−1) = −2P(−1) > 0 while D → −∞ as z → −∞.\
   If c0 ≤ −2 and d is even, D(−1) = 2P(−1) > 0 and again D → −∞.\
   Either way D has a root x < −1.\
   In every parity a pair with x > 1 is impossible.\
   G = P\*/D has Taylor coefficient ν\_1 = (|c1| − 2m)/(m − 1)² ≥ m²/(m − 1)² > 1 by the proved bound |c1| ≥ m(m + 2).\
   But a pair with x > 1 would force ν\_1 < −(m + 1)/(m − 1).\
   The only other option is that all d roots lie on the circle, with the single negative mass at z = −1 (600/600 random cases had a negative pair).
5. **Mass identity.**\
   F = (P\* + sP)/D has positive residue masses r\_ζ = −P\*(ζ)/(ζD'(ζ)) at the decreasing crossings and mass a at each of x and 1/x.\
   Then F(0) = (1 + s·c0)/(1 − s·c0), so **W + 2a = −(m + 1)/(m − 1)**.\
   Since W > 0, the pair mass a is negative and |a| > (m + 1)/(2(m − 1)).
6. **Stronger resultant floor.**\
   Res(P, P\*) = Res(P, D) because D ≡ P\* mod P. So the product of |P(ρ)| over all d roots of D is at least (m − 1)^−d, against (m + 1)^−d with the other sign.\
   For m = 2 the floor is 1.
7. **Size of the pair.**\
   D has one root outside the circle, so M(D) = (m − 1)|x|.\
   By Jensen, log M(D) ≤ log M(P) + log 2, so (m − 1)|x| ≤ 2β.\
   Across 400 random non-unit Pisot polynomials the ratio (m − 1)|x|/(2β) never went above 0.66.

The search stays complete even in the two parities where step 4 is unproved.\
Let the half-form Q have either all roots in (0, 4), or one root outside \[0, 4\] and the rest inside.

### Tests

- **Random Pisot non-units:** 300 polynomials with d = 5 to 16 and c0 in {±2, ±3, 4, ±5, 7}.\
  All 300 had |lc(D)| = |c0| − 1, exactly d − 2 circle roots, a real off-circle pair, positive circle masses, negative pair mass, and W + 2a equal to the predicted value to 10^-5.
- **Pair sign:** 600 polynomials with β > 0, covering all four sign and parity cases (138 to 171 each).\
  Every one had x < −1.
- **Counting check with enum\_q:** I counted polynomials with leading coefficient L and all roots in (0, 4), with no other pruning.\
  The count grows like L^t, so the ratio N(m + 1)/N(m − 1) is close to ((m + 1)/(m − 1))^t:

| t | m = 2 | m = 3 | m = 4 | m = 5 | m = 6 |
| --- | --- | --- | --- | --- | --- |
| 5 (measured / predicted) | 233 / 243 | 31.6 / 32 | 12.9 / 12.9 | 7.65 / 7.59 | 5.42 / 5.38 |
| 6 (measured / predicted) | 567 / 729 | 59.5 / 64 | 21.0 / 21.4 | 11.3 / 11.4 | 7.53 / 7.53 |
| 7 (measured / predicted) | 1,344 / 2,187 |  |  |  |  |

The raw counts behind this, for L = 1 to 7 at t = 5 and 6, were 67, 2,093, 15,615, 66,139, 201,821, 505,985, 1,093,645 and 127, 6,721, 71,975, 399,827, 1,514,519, 4,528,573, 11,403,875.

### Corrected size estimate

The counting check above uses the wrong domain: it puts all roots in (0, 4).\
D’s off-circle pair adds one root of Q outside \[0, 4\], at y₀ = x + 1/x + 2.\
Jensen bounds the pair by (leading coefficient) × |x| ≤ 2β, and in practice the product is close to β for both signs:

| c0 | d | β | lc · \|x\| with lc = \|c0\|−1 | lc · \|x\| with lc = \|c0\|+1 |
| --- | --- | --- | --- | --- |
| 2 | 16 | 24.09 | 23.97 | 24.37 |
| 2 | 8 | 13.08 | 13.87 | 12.06 |
| −2 | 13 | 20.96 | 21.05 | 20.94 |
| 3 | 9 | 15.08 | 13.77 | 16.14 |
| 5 | 9 | 17.11 | 18.79 | 15.39 |

A smaller leading coefficient lets x range proportionally farther, and the room for the outside root cancels the L^t factor.\
I modelled the raw count as L^t times the volume of half-forms with t − 1 roots in (0, 4) and one root from x ∈ (−β/L, −1), estimated by Monte Carlo.\
Ratios N(|c0|+1)/N(|c0|−1) at t = 17 came out as 0.48 and 0.96 for |c0| = 2 (β = 6, 11), 2.3 and 1.65 for |c0| = 3 (β = 6, 11), and 0.70 for |c0| = 5 (β = 8).\
So the sign choice gives no reliable saving in candidate count.\
What it does give is the mass identity, the pair location and, for |c0| = 2, a monic D.

## 2. |c0| = 2: cyclotomic factors times one Salem factor

For c0 = ±2, the polynomial D = P\* − sign(c0)·P from section 1 is monic up to sign, with constant term −1.\
All its roots lie on the circle except one reciprocal pair.\
By Kronecker, every irreducible factor with all roots on the circle is cyclotomic.\
The one factor that holds x has Mahler measure |x|, so it is a Salem polynomial or a reciprocal quadratic z² − az + 1 with |a| ≥ 3.\
The cyclotomic part is a finite sieve.\
The Salem factor is not, because it can sit anywhere up to |x| ≈ 2β < 24 (see the size estimate below).

**Check.**\
For 200 random Pisot polynomials with c0 = ±2 and d = 6 to 18, I factored D. Every one was some cyclotomic factors times exactly one factor holding the off-circle pair.\
The shapes were: 1 cyclotomic factor + pair factor (91), pair factor alone (50), 2 cyclotomic + pair (50), 3 cyclotomic + pair (9).

**Constraints the sieve can use:**

- **Degree:** the cyclotomic degrees plus the Salem factor’s degree add up to d ≤ 37.
- **Root sum:** the root sum of D is −(c1 − 2) for c0 = 2 and c1 + 2 for c0 = −2.\
  With the proved bounds c1 ≥ 8 and c1 ≤ −8, it is at most −6 in both cases.\
  Each Φ\_n adds μ(n) ≥ −1, so the Salem factor must carry most of that negative sum.
- **Location and size of the pair:** x < −1 (proved for d odd with c0 = 2 and d even with c0 = −2; 600/600 numerically otherwise), and |x| ≤ 2β < 24.
- **Masses:** W + 2a = −3, with W > 0 and a < −3/2.
- **Integrality by component (section 4’s lemma):** every factor here is monic.\
  So any set of cyclotomic factors with unit resultant against the rest of D carries a positive integer mass, and an even one when J(1) is odd.\
  The component that holds the Salem factor carries an integer total that includes 2a.\
  The component masses add up to −3.
- **Resultant floor:** the product of |P(ρ)| over all roots of D is at least 1.

**Suggested build.**\
(1) Enumerate the Salem or quadratic factor through its trace polynomial R(y).\
R is monic, has one root below 0, and has the rest in (0, 4), with the trace window above.\
(2) For each R, run Astra’s cyclotomic-subset sieve (cyclo2.py) with the component masses above.\
(3) Send the few survivors to Stage 1.

**Estimated size (corrected).**\
I estimated by Monte Carlo the number of monic integer half-forms of degree e with e − 1 roots in (0, 4) and one root in (−22, 0).\
This is the raw domain for the Salem factor before any mass test.\
It is about 1.9×10^6 at e = 4, 1.9×10^12 at e = 8, 7.6×10^17 at e = 12 and 3.5×10^24 at e = 17.\
A far pair makes the discriminant large, so the resultant test alone barely prunes it.\
What does prune is the first moment: ν\_1 ≥ 4 together with W > 0 forces the circle roots of D to sum to less than −(|x + 1/x|/2 + 2).\
That is a crowding toward −1, the same kind of constraint the unit search prunes with energy bounds.\
So a complete |c0| = 2 search needs an enum\_q-style enumerator for monic half-forms with one root below 0, with the charged-energy prune adapted to the pair.\
I have not built that, so there is no measured run here.

## 4. Unit-side lemmas (L ≥ 2): proved, but they don’t move the search

All four results below are exact, but none of them shrinks the Q tree.\
The saved survivors explain why.\
Of the 5,086 Stage-1 survivors, 4,593 are B1, 491 are B0, 2 are A1 and none are A0. 4,148 of them are a single irreducible non-monic Q of full degree, and their masses W have median 0.5.

### 4a. Component integrality for every L

If J is a product of monic factors of D with |Res(J, D/J)| = 1, then the total mass on J’s roots is a positive integer, and an even integer when J(1) is odd.\
Proof: the partial fraction B\_J/J of P\*/D has integer coefficients, because D/J is invertible mod J over Z. Its value at 0 is the mass of J. Its value at 1 is half that mass, by conjugate symmetry.\
This is Astra’s Round 2 component lemma, which holds unchanged for L ≥ 2.

**Test:** 5 of the 5,086 survivors have such a component, and the lemma removes 0 of them.\
It only acts at the leaf, so it saves 0 nodes.\
Don’t wire it into the unit search.\
It is essential for section 2, where every factor is monic.

### 4b. A0 endpoint parity bit

In case A0 (c0 = 1, d odd), D(−1) gives P(−1) = −(−1)^t Q(0) exactly.\
Since P(1) ≡ P(−1) mod 2, the mass at z = 1 is r\_1 = |P(1)|/Q(4) ≥ (1 + \[Q(0) even\])/Q(4).\
This mirrors Astra’s B1 rule, but enum\_q.c and q\_search.py only charge 1/Q(4) for A0.

**Test:** there are no A0 survivors at t ≤ 11, so the effect is 0.\
It is a one-line change if anyone wants completeness.

### 4c. Exterior-root window

F(1/β) = −1 gives the exact identity

```latex
\frac{2}{L}\left(\beta-\frac1\beta\right)-1=\sum_\zeta r_\zeta\,\frac{1-\beta^{-2}}{|\zeta-\beta^{-1}|^2}
```

so W(β − 1)/(β + 1) ≤ (2/L)(β − 1/β) − 1 ≤ W(β + 1)/(β − 1).\
On P₂ both sides equal 4.3364152861 (difference about 10^-12).\
This pins β close to L(1 + W)/2.\
For example, L = 4 with W = 0.5 forces β into \[2.84, 3.95\].

**What it buys:** alone, only L < 2(β − 1/β) < 24 for d ≤ 37, which Astra’s whole-branch certificates already beat.\
If someone proved β > 3 for every trace −2 Pisot number (P₂ has β = 3.0014), the right-hand inequality would force W ≥ (16/(3L) − 1)/2.\
That is 0.83 for L = 2, 0.39 for L = 3 and 0.17 for L = 4.\
I tested this conditional cut on the survivors: it removes 6 of 5,086.\
Not worth chasing.

### 4d. Case B identity at z = 1

In case B, z = 1 is a root of P\* − P. Differentiating F there gives

```latex
\sum_\zeta \frac{r_\zeta}{2\sin^2(\theta_\zeta/2)}=\frac4L+\frac12\Big(\sum_i P_{\alpha_i}(1)-\frac{\beta+1}{\beta-1}\Big)>\frac4L-\frac12-\frac1{\beta-1}
```

where P\_α is the Poisson kernel.\
Combined with the window in 4c, this forces a root of Q near 4 only when L = 2.\
That covers 7 of 5,086 survivors, so it is not worth building.

## 5. Dead ends, so nobody re-runs them

1. **Congruence filters on Q alone cannot exist.**\
   Any integer polynomial D that is palindromic or anti-palindromic, with D(0) = 0 and no z^d term, equals P\* − sP for some integer P: choose the lower half of P’s coefficients freely and solve for the upper half.\
   The one exception is case B with even d, where the middle coefficient 2c\_{d/2} must be even.\
   That is exactly the existing 2 | Q(0) filter.\
   So every remaining arithmetic cut has to be tied to positivity of the masses, as the Φ₃ integrality is.\
   Note that Q(4) ≡ Q(0) mod 4 holds for every integer polynomial, so the q\_search comment about it adds nothing.
2. **Checking the moment grid inside the tree won’t prune.**\
   The prefix does fix the coset of each mass moment μ\_j (step 1/L), as Astra’s ASTRA\_RESULTS §5 suggested.\
   But the moment body with total mass W has volume about (2W√π)^j/√(j!), while the lattice cell has volume L^−j.\
   So the expected number of grid points is about (2√π·WL)^j/√(j!).\
   For W = 0.5 and L = 4 that is about 10^5 at j = 10, and it keeps growing until j ≈ 50.\
   Stage 1 kills candidates only through finite support past the midpoint and per-orbit AM-GM, which need the whole Q. This is an estimate, not a measurement.
3. **No symmetry folds the four cases.** z → −z flips the sign of the trace, P\* is not Pisot, and the other Galois conjugates are not Pisot.\
   A0, A1, B0 and B1 have to be searched separately (or share enumeration as A1/B0 already do).
4. **Using the interlacing partner for units.**\
   S = P\* + sP has leading coefficient 2 instead of L, but its circle masses sum to −2a for an unknown pair mass a.\
   It loses the fixed budget W that drives all the pruning, so the D side stays the right object for units.\
   For non-units both sides have a pair, which is why the sign choice in section 1 costs nothing.
5. **Global analytic degree bounds stay far from 38.**\
   Adding the Blaschke bound and the higher power-sum terms to the resultant identity gives about d ≥ 11 at β = 3, L = 2.\
   That cannot replace any part of the search.
6. **Factor-based generation for units.** 4,148 of the 5,086 survivors have an irreducible Q of full degree, and only 5 have a cyclotomic component.\
   Cuts keyed to cyclotomic factors (section 4a, Fable’s S-mode) have nothing to act on.

## 6. Where the next cuts should aim

1. **Measure both signs before building the non-unit branch.**\
   Either sign needs an enumerator for half-forms with one root below 0, which enum\_q does not have.\
   Once it exists, count nodes for both signs on a few small tasks before choosing one.\
   For |c0| = 2 the monic sign also makes every Taylor coefficient of P\*/D an integer, which may be worth more than the leading coefficient itself.
2. **Redo the non-unit c1 windows and the β ceiling for the new D.**\
   The windows in branch\_b.py are written for the other sign, and the handoff flagged them as unverified anyway.
3. **For units, aim at B1 and at t = 16–17.**\
   B1 is 90% of all survivors.\
   After Astra’s certificates, the open pairs are L of about 4 to 8 at the top t, where node counts grow 10 to 14 times per unit of t.\
   The one lever I see there is Fable’s: the feasible set is thin in Q(0), Q(1) and Q(2), which only become known at the last levels.\
   A basis that fixes those values first would attack the peak in nodes at depth t − 3 to t − 1.\
   That is a rebuild of the tree, not a new cut.
4. **Probability prior (my guess, not proved):** most of the remaining chance of a degree below 38 sits at d = 34–37 (about 5 to 10%) and in non-units.\
   So the top t of the unit search and the non-unit branch are where pruning pays off most.

## Caveats and reproduction

- The proofs here are drafts and have not been refereed.\
  The numerical checks use floating point.\
  The size estimates in sections 1 and 2 are Monte Carlo models of the raw candidate domain (vol.py, ratio\_mc.py, bothsigns.py), not measured search runs.
- Nothing was pushed to the repo and no PR was opened.
- The test scripts are in analysis/claude-cuts (nonunit\_sign.py, nonunit\_pair.py, checks.py, component.py, a0par.py, cond.py, surv.py, fac.py), with a README.\
  The raw counts come from enum\_q built with `gcc -O3 -march=native`, run as `enum_q t L 4t 1` with no ENUM\_Q\_MODE, for t = 5 to 7 and L = 1 to 7.\
  The t = 7 runs for L ≥ 4 hit my 60-second limit.
