# A.14 second review — certifying the derivative chain

> [!CAUTION]
> **TL;DR — Hold the `t=14` proof run.**\
> The exact inequalities below hold, but the scalar error already exceeds `1e-7` on a trace −2 test input.\
> The shift narrows the interval.\
> Every proposed exclusion needs independent confirmation.

ASTRA, 2026-12-31, second reviewer for [#940](https://github.com/d-day/pisot-search/issues/940), step 4.\
Line numbers refer to [`enum_q.c`](../../muse-resume/pipeline/enum_q.c) at `8cbd8d7163c4471ad84c89fd4a2714926d532c24`.

- **Proven.** For ordinary modes, the real inequalities follow from the unit reduction and simple interior roots.\
  The unrestricted rational ceiling has a separate counterexample.
- **Computer-assisted.** Four synthetic integer examples disprove a uniform `1e-7` forward error bound for the scalar guards on that input class.
- **Open.** I found no lost Pisot unit.\
  Neither reachability through all other cuts nor safety on the narrower set of genuine Pisot units follows from these examples.

## Terms

The enumeration chooses one integer coefficient at a time.\
One bad decision can remove every completion of a prefix.

- **Prefix** means the coefficients already chosen, starting with the leading coefficient `L`.
- **Guard** means a test that can remove a coefficient, a case or an entire prefix.
- **Critical value** means the polynomial evaluated at a zero of its derivative.
- **Enclosure** means an interval guaranteed to contain the exact answer.
- **Mask** records which of `A1` and `B0` are still possible in their shared search.

## Where the numerical argument fails

The interval test needs the correct side of each integer boundary.\
A bound on the error alone would still need a lower bound on the distance to that boundary.

At `2537–2563` the lower end uses `floor(lower + 1e-7) + 1` and the upper end uses `ceil(upper - 1e-7) - 1`, in coefficient units. Even a true upper end of $m+5\cdot10^{-8}$ would lose integer $m$ with zero error. This illustrates the rounding rule, without claiming such an extremum occurs.

The sign threshold at `3134–3141` is in units divided by $L$.\
The root thresholds at `3262–3265` are in units of the root coordinate.\
None supplies slack to the other two.

### Forward bound

Separate evaluation at a supplied point from the error in locating that point.\
The second part needs a certified bracket.

Write $G_n=L g_n=Q^{(t-n)}/(t-n)!$, with $Q$ of degree $t$ and roots in $(0,4)$. Let $\alpha$ be the intended critical point and $x$ the computed argument in $[0,4]$. Assume binary64 round-to-nearest, separate operations, exact integer conversion, no overflow or underflow and no reassociation.

$$
u=2^{-53},\qquad \gamma_m=mu/(1-mu),\qquad B=L\binom tn.
$$

For the computed scaled sign value $\widehat v=L(\mathrm{hv}+c)$ including final rounding, one conservative bound is

$$
|\widehat v-G_n(\alpha)|
\le \gamma_{4n+4} B\,8^n
 + \tfrac12 Bn(n-1)4^{n-2}|x-\alpha|^2 .
$$

Indeed each coefficient path has one division by $L$, at most $2(n-1)$ scaling operations, at most $2n$ Horner operations, a constant addition and final scaling. Expanding the rounded recurrence gives products of $1+\theta$ with $|\theta|\le u$. Each differs from one by at most $\gamma_{4n+4}$.

The absolute term sum is bounded by $B(|x|+4)^n$ by factoring $G_n$ over its interior roots. The same evaluation estimate covers the scaled nonconstant part. Taylor's theorem at $\alpha$ gives the second term by differentiating the factored polynomial twice.

At `t=14, n=13, L=2` the first term alone is about `0.096`.\
This loose upper bound alone proves no failure.\
The lower bounds below rule out a uniform bound as small as the shift.

The width test at `3193–3225, 3230–3259` is conditional. A Newton step may barely shorten a bracket, the loop stops after 40 iterations, and a rounded zero collapses the bracket. A wrong sign can lose the root earlier.

Taking $|x-\alpha|\le4$ is safe but useless. Neither spacing nor distance from 4 follows from a small residual.

### Reproducible lower bounds

The [arithmetic check](../../analysis/astra/a14_guard_check.py) uses four fixed inputs.\
It emulates scalar operations without fused multiply-add and checks the answers with integers and fractions.

```powershell
python -I analysis/astra/a14_guard_check.py
```

| Degree | Level, point | Error exceeds |
| --- | --- | --- |
| 14 | 13, 12 | `4.69e-7` |
| 15 | 13, 12 | `2.76e-6` |
| 16 | 13, 12 | `3.16e-5` |
| 17 | 15, 14 | `1.84e-4` |

Points count from one in increasing order.\
Each bound holds for **both** the scaled critical value and the scaled nonconstant operand before the inward shift, evaluated separately.

At `t=14` the scalar argument is `0x1.c3bbb77203684p+1`.\
The scaled value is `-0x1.312025efd6a29p+9`.\
The signed error is about `+4.69576814e-7` with enclosure radius below `4e-18` before decimal formatting.

For each $n$ the checker brackets all $n-1$ derivative zeros by disjoint sign changes, exhausting the degree. It bisects with integers on a $2^{-96}$ grid. For bracket $[a,b]$ it encloses $G_n(\alpha)$ by evaluating at $a$ with radius

$$
(b-a)\sum_{j=1}^n j\,|[x^j]G_n|\,4^{j-1}.
$$

Exact alternating signs and endpoint signs certify the full root pattern. The scalar coefficient arrays happen to be exact here. The checker compares the exact fractions of the rounded answers against the enclosure, without assuming the computed roots are accurate.

**Trace construction.** Each example has $L=2$, $E_1=4t-11$ and `B1` mass $F_0=7/2$. Put $H=z^t Q(2+z+1/z)$, $d=2t+3$.

The checker builds monic integer $P$ with constant $-1$, next-to-leading coefficient $2$ and linear coefficient $-4$. It verifies the full identity

$$
P^*+P=-z(z+1)H,\qquad P^*(z)=z^dP(1/z).
$$

Thus trace −2 is imposed on $P$, not inferred from the root sum of $Q$.\
These are arithmetic stress inputs.\
The selected extremum need not control the final interval, and the scalar signs passed.

### Separate ceiling counterexample

The generic command line accepts more ceilings than the production caller uses.\
This distinction matters for the scope of “never drop a valid `Q`”.

For the degree-14 example use `RAW`, $E_1=45$, $L=2$ and

$$
\mathrm{ceiling}=\frac{450000000000001}{20000000000000}
=22.5+5\cdot10^{-14}.
$$

The root sum is strictly below this ceiling. The condition at `3680` fails at 45 because it subtracts `1e-12`. Hence the loop cannot enumerate this valid `RAW` polynomial.

This is an arithmetic reproduction of the condition at `3304–3310, 3680`, not a binary run.

[`q_search.py:228–231`](../../muse-resume/pipeline/q_search.py) supplies half-integers in ordinary modes.\
A strictly positive gap is then at least $1/(2L)$, comfortably above the subtraction and binary64 rounding for $t\le17,L\le120$.

## Proven mathematics of the chain

The derivative test follows from interlacing.\
Between consecutive simple real roots there is exactly one derivative root.

Write $E_0=L$, $E_i=L e_i(y)$ for elementary symmetric sums of the roots of $Q$. At `2537–2546, 2782, 3816` the intended recursion is

$$
G_n(x)=\sum_{i=0}^n(-1)^i\binom{t-i}{n-i} E_i x^{n-i},
\qquad G_n'=(t-n+1)G_{n-1}.
$$

For ordered roots $r_i$ of $G_{n-1}$, the required sign at $r_i$ is $(-1)^{n-i}$. The signs at 0 and 4 are $(-1)^n$ and positive. These conditions are necessary by Rolle's theorem and sufficient by one sign change in each of $n$ disjoint intervals.

The unknown constant is $(-1)^n E_n$. This proves the open interval and the parity reversal before numerical shifts. Equality at a critical point would give a multiple root.

### Endpoint and shifted coefficients

The two endpoints turn into integer tests after multiplying by the leading coefficient.\
They also bound what later coefficients could contribute.

Taylor expansion at 4 and 2 gives the identities used at `2646–2709, 2862–2927`.

$$
EW_n=G_n(4)=L e_n(4-y),\qquad
AU_n=(-1)^nG_n(2)=(-1)^nL e_n(2-y).
$$

The new terms are $(-1)^nE_n$ and $E_n$ respectively. Thus the pre-loop bounds solve the same affine inequalities as the in-loop bounds, reversing direction for a negative slope. In particular `ph2` and `ph4` are partial sums for $|Q(0)|/L$ and $Q(4)/L$ with terms $AU_j2^{t-j}/L$ and $(-1)^j AU_j2^{t-j}/L$.

For either positive root list $v=y,4-y$ use $p_i=e_i(v)/\binom ti$. Newton's inequalities give decreasing ratios $p_i/p_{i-1}$, strictly for distinct roots. Hence

$$
p_n\le p_{n-1}^2/p_{n-2}\le p_{n-1}^{n/(n-1)},
\qquad Lp_t\le Lp_n(p_n/p_{n-1})^{t-n}.
$$

The second upper bound on $p_n$ follows by comparing the last available ratio to the geometric mean of all preceding ratios. This explains `2547–2554`, both future products, and the first-level arithmetic mean tests. At $n=t$ the endpoint products are exact integers.

With $S=E_1/L$, $e_2=E_2/L$, the variance sum and shifted sum of squares are

$$
V=(1-1/t)S^2-2e_2,\qquad W=4t-4S+S^2-2e_2.
$$

Both are positive for distinct roots and $t\ge2$. For $u_j=2-y_j$, apply the triangle inequality to $e_j(u)$, then Maclaurin to the absolute values and the root mean square bound. This gives $|AU_j|\le L\binom tj(W/t)^{j/2}$.

Summing these bounds with weights $2^{t-j}$ bounds either missing tail. This proves the real formulas, including the pre-loop rearrangements, without assuming any floating cancellation margin.

### Discriminant caps

The discriminant measures the product of squared root gaps.\
An upper bound on it weakens the rejection, which is the safe direction.

For a monic polynomial let $D$ denote that product and $M=t(t-1)/2$. At `3442–3455, 2904–2905` the first cap is

$$
D\le\left(\frac V{t(t-1)}\right)^M\prod_{j=1}^t j^j .
$$

Center the roots and maximize $D$ at fixed $V$. A maximum exists by compactness and has no collision.

Differentiating $\log D$ under the constraints gives $2\sum_{j\ne i}(x_i-x_j)^{-1}=\lambda x_i$ by summing the equations, then $\lambda=t(t-1)/V$ by multiplying by $x_i$ and summing. Thus the monic maximizer satisfies $p''-\lambda xp'+t\lambda p=0$, since the left side vanishes at all roots and has smaller degree.

Let $p_j$ be its monic derivative of degree $j$, and $R_j$ the absolute product of $p_j$ over the roots of $p_{j-1}$, with $R_1=1$. Differentiating the equation and evaluating at those roots gives $R_j=((j-1)/\lambda)^{j-1}R_{j-1}$ by exchanging the two monic root products. Now $D=t^tR_t$, proving the first cap.

For the interval cap first maximize on $[-1,1]$. Moving the two outermost roots outward increases the product, so they are endpoints. Stationarity at the interior roots gives $(x^2-1)p''=t(t-1)p$. Differentiating $t-j$ times gives

$$
(x^2-1)p_j''+2(t-j)xp_j'=j(2t-j-1)p_j.
$$

The monic solution has alternating parity by reflection and uniqueness of its coefficients. Evaluate at 1 and at the zeros of $p_{j-1}$ respectively. With $b_j=p_j(1)$ and $b_0=1$ this yields

$$
b_j=\frac{2(t-j)b_{j-1}}{2t-j-1},\qquad
R_j=b_{j-1}^2\left(\frac{j-1}{2t-j-1}\right)^{j-1}R_{j-1}\quad(j\ge2).
$$

**Computer-assisted link to the code.** The checker verifies for every $2\le t\le17$ that $t^t R_t$ equals the following product, taking $0^0=1$.

$$
\prod_{j=2}^t\frac{j^j(j-2)^{j-2}}{(2j-3)^{2j-3}}.
$$

Scaling to $[0,4]$ multiplies this by $2^{2M}$.\
Both caps for the monic polynomial require a further factor $L^{2t-2}$ for $\operatorname{disc}Q$.

### Whole-polynomial bound and floors

This test asks whether the roots require more positive mass than the polynomial can supply.\
Mass here means the positive contribution from one pole of a rational function.

Assume the ordinary unit reduction with monic integer $P$, one root outside the unit circle, no circle root, $s=P(0)=\pm1$, trace $-k$, $I=[s=1]$, $N=2t$, $d=N+2+I+\delta$. With $H$ as above put

$$
J=P^*-sP=s z(z-1)^I(z+1)^\delta H,\qquad
a_1=NL-E_1+\delta L.
$$

To see positivity, the circle map $sP/P^*$ winds $d-2$ times by counting zeros minus poles inside. Its preimages of 1 are exactly the $d-2$ simple nonzero roots of $J$.

Each crossing counts $+1$ or $-1$, so all count $+1$. The reciprocal angular derivative there is $r_\zeta=-P^*(\zeta)/(\zeta J'(\zeta))>0$.

In $P^*/J$ the constant Laurent coefficients at zero and infinity are $a_1/L^2-(k+I)/L$ and $1+(k+I)/L-a_1/L^2$. This follows by division using $[z]P=s(k+L)$. Subtracting cancels the polynomial part and sums the nonzero pole contributions. Hence `3694–3701` uses

$$
F_0=\sum r_\zeta=\frac{2a_1-2(k+I)L-L^2}{L^2}.
$$

Set $U=|Q(0)|$, $Z=Q(4)$, $C=\operatorname{disc}Q$. For each reciprocal pair of roots of $H$, the squared internal distance is $y_i(4-y_i)$. Between two pairs the product of the four squared distances is $(y_i-y_j)^4$ by subtracting their monic quadratics. Including leading coefficients and endpoint factors gives

$$
T=\prod_{H(\zeta)=0}|J'(\zeta)|
=\frac{C^2 U^{1+\delta} Z^{1+I}}{L^{N-2+\delta+I}} .
$$

The resultant $L^d\prod_{H(\zeta)=0}|P^*(\zeta)|$ in absolute value is a nonzero integer. Applying arithmetic mean–geometric mean to the $N$ masses and bounding endpoint numerators below by one yields exactly `calc_whole_lb` at `2193–2205`.

$$
F_0\ge N(L^{-d}/T)^{1/N}+X,\qquad
X=\frac{\delta}{2^I U}+\frac{I}{2^\delta Z}.
$$

Upper bounds for $C,U,Z$ decrease the right side. Each endpoint term alone is strictly below $F_0$ because the remaining masses are positive.

Let $f(b)=\lfloor1/(bF_0)\rfloor+1$. This gives the necessary integer lower bounds before numerical relaxation at `3674–3738`.

| Case | Minimum U | Minimum Z |
| --- | --- | --- |
| `A0` | 1 | $f(1)$ |
| `A1` | $f(2)$ | $f(2)$ |
| `B0` | 2 | 2 |
| `B1` | $f(1)$ | 1 |

In `B0`, evaluating $P^*+P=-zH$ at both endpoints gives even values. In `B1`, $P(-1)\equiv P(1)=-Q(4)\equiv Q(0)\pmod 2$. Thus even $U$ doubles the numerator minimum at $-1$, explaining `3113–3125`.

`A1` and `B0` have the same $F_0$ since $\delta-I=0$ in both. Their union takes the smaller floor and smaller lower bound unless one case is independently excluded. This proves `mode_whole_lb` at `2207–2214` and the mask rule, conditional on correct incoming bits.

If another cut proves $Q(1)=0$, solving that linear equation gives `2567–2572`. The forcing premise belongs to A.7.

## Repair design for a separate change

Use the [A.6 pattern](A6_astra_review.md) illustrated by [#906](https://github.com/d-day/pisot-search/pull/906).\
A float proposes a deletion.\
Only a checked implication may commit it.

### Cover the integers before entering the loop

A second check inside the loop cannot recover an integer the loop never visits.\
Start from a guaranteed superset and account for each removed range and mask bit.

1. **First coefficient** (`3304–3310, 3674–3740, 3816–3817`). Retain the rational ceiling and compare $E_1\,c_{\rm den}<L\,c_{\rm num}$ and $E_1<4tL$ with integers. Use the numerator of $F_0$ and integer division for the floors. For either first sum $A=E_1,EW_1$ and floor $q$, require $A^t\ge q\,t^t L^{t-1}$.
2. **Initial range** (`2537–2565`). Intersect the caller's exact prefix with $1\le E_n\le L\binom tn4^n$. Cross-multiply the positive Newton inequality for both lists. The Maclaurin ceiling is redundant. Use exact endpoints and parity only where applicable.
3. **Critical points** (`2542–2546, 2557–2563`). Isolate all roots of $G_{n-1}$ in disjoint rational intervals in $(0,4)$. Verify strict sign changes by integer Horner evaluation. The degree proves coverage. Use the float roots only to suggest brackets.
4. **Range confirmation.** Evaluate $G_n-(-1)^nE_n$ over each bracket by outward interval Horner. Translate to a strict lower or upper bound on $E_n$. For lower enclosure $[a,b]$ use $\lfloor a\rfloor+1$. For upper enclosure $[a,b]$ use $\lceil b\rceil-1$. Refine near an integer or keep it. Confirm both discarded tails before any empty return.
5. **Lifted bounds** (`2646–2709`). Use integer `ew_base` and `au_base`, exact signed floor and ceiling division, and the tail enclosures below. If a proposed tightening fails, restore the range before preparing dependent state at `2711`. Never center a later calculation on a discarded range.

### Confirm point decisions and preserve descendants

Uncertain state must remain usable all the way to a leaf.\
Restoring an integer while passing on corrupt roots would only move the same error down one level.

- **Products and shifts** (`2862–2927`). Cross-multiply rational future products against each integer floor. Form $V,W$ and the two partial sums exactly, scaling by $tL^2$ or $L$ as appropriate. Bound $\sqrt{W/t}$ from above by an integer square root rounded up on a dyadic grid. Sum nonnegative upper bounds exactly. Remove a case only when even its upper endpoint falls short.
- **Whole bound** (`2193–2214, 3065–3129`). Use rational cap products and endpoint maxima. At a leaf use an exact discriminant from the resultant with $Q'$, or a proven upper cap alone. With these upper inputs and $R=F_0-X$, reject if $R\le0$ or $R^N L^d T<N^N$ for $R>0$. Keep equality in the latter test. Apply per bit, including the `B1` extra.
- **Signs and roots** (`2521–2526, 3131–3145, 3170–3275`). Cover scalar and AVX2 brackets, rounded zeros, iteration limits, spacing and the upper endpoint. Confirm a wrong sign by enclosure, or count distinct open-interval roots exactly by a square-free Sturm sequence. Reject only if the count is below $n$. Handle zeros at 0 or 4 explicitly. The `k==t` route matters for `t=1`.
- **Undecided.** Rebuild from integers and isolate again, or recurse with the conservative coefficient box and all uncertified dependent cuts disabled. At an unresolved leaf retain the candidate for exact verification. A resource stop must leave the prefix pending. Never mark it exhausted.
- **Shared state.** Keep the incoming mask until each removal is proved. Recompute floors and cached bounds after restoring bits. The leaf discriminant recheck does not certify the earlier interval, final sign, floating cap or final transcendental comparison. Other consumers including A.6 and A.15 still need their own checks.

### Arithmetic limits and audit trail

The following limits apply to $2\le t\le17$, $1\le L\le120$.\
Enforce the coefficient box **before** using these estimates, including for invalid siblings.

- **Coefficients.** Each $E_i\le L\binom ti4^i\le120\cdot5^{17}<2^{47}$. The sum of absolute terms for $G_n(4)$ is bounded by $L\binom tn8^n\le120\cdot9^{17}<2^{61}$ by the binomial identity. The corresponding bound at 2 replaces 8 by 6. Signed 128-bit arithmetic suffices for these sums.
- **Larger products.** At $x=m/2^b$ in $[0,4]$, clearing denominators in Horner can require up to $61+nb$ magnitude bits. At `b=96` and `n=17` that is 1,693 bits. Use arbitrary precision for this path, powers, rational cross-products, resultants and Sturm remainders. Check fixed-width operations **before** evaluating them, including casts and loop increments. Overflow means widen or keep.
- **Counters.** Group `proposed`, `confirmed`, `overturned` and `undecided` by site, level and case. Count discarded integers separately from range events. Record `overflow`, `nonfinite`, `iteration_limit`, `root_rebuild` and `exact_fallback`. Require each proposal to have exactly one outcome.
- **Replay.** Save exact prefix, original and retained ranges, incoming and outgoing bits, arithmetic path, proof operands and first discrepancies. Check range coverage and mask conservation across resume. Missing evidence leaves that work undecided.

### Acceptance tests before enabling

Test the arithmetic helpers first.\
Then compare the compiled decisions with an independent exact oracle under the dashboard harness.

1. **Trace −2.** Replay the four fixtures through scalar, AVX2 and fused builds. At `t=14` pin every prefix, include both sides of each proposed boundary, and verify the true coefficient survives the chain. Check the separate `RAW` ceiling regression.
2. **Adversarial helpers.** Use rational roots just inside 4, pairs on both sides of `1e-8`, repeated roots, exact endpoint roots, extrema at an integer and within `5e-8` on either side. Scale rational products to integers with arbitrary precision. Distinguish helper inputs outside the production box.
3. **Failure injection.** Force a wrong bracket, rounded zero, exhausted iteration budget, nonfinite value and overflow. Perturb each range by one integer and clear one live bit. Require recovery or a pending result, including after resume.
4. **All modes.** Check `RAW`, the four single cases and all three nonempty shared masks. Exercise both parities, rational floor ties, nearly cancelling tails and whole-bound equality. Compare every omitted interval and bit with the oracle. Matching final outputs alone misses shared losses.
5. **Rollout.** Keep the repair off by default. Require harness support for rejection records and visible cell progress before any grid test. Stop at the first unsupported exclusion or missing record. Seek separate proof-path and version approval before adoption.

## Scope and reproduction

This is a source review and a small non-grid arithmetic check.\
It makes no change to the enumerator, defaults, certificates or version.

I read the [first review](A14_derivative_chain_prunes_review.md), the [A.6 review](A6_astra_review.md) and `docs/t14-readiness/cut-problems.md` at `23c2b663`.\
The derivations and fixtures above are independent of the earlier measurements.

The `enum_q.c` header and [A.14 description](../FABLE_REVIEW.md) overstate exactness.\
`EW` and `AU` use integer sums, but `cur_q0_floor` and `cur_q4_floor` come from floating reciprocals.\
The comment at `2665` says `1e-12` while `2666` uses `1e-9L`.

I did not run the C binary, search cells, inspect ledger coverage or recheck the earlier sample.\
The fixed-factor `S` extension, upstream case completeness, other cuts and checkpoint implementation remain outside this verdict.
