**Pass — Theorem 4 gives a positive integer in all four cases, and §§8–9 use its logarithm correctly for Pisot units.**\
Reviewer `gpt-6.3-astra` (high effort), 2026-12-30.

## What I checked

I checked the proof in §6 and followed the term `n` through the certificate inequality.\
Line numbers refer to [`analysis/root_coordinate_cuts/DERIVATION2.md`](https://github.com/d-day/pisot-search/blob/5ea0681dc26d6304c58755277f862ee3e7f578ab/analysis/root_coordinate_cuts/DERIVATION2.md) on `origin/main` at `5ea0681dc26d`.

I took Theorems 1–3 as given, including the corrected §5.\
The inputs are strict interlacing (lines 91–96) and the polynomial congruences (lines 126–133).\
The bounds at individual integer sites play no part in this proof.

## Findings

The divisor in §6 is correct.\
The extra factor of two in `B0` is necessary even for a quartic unit.

### Statement and boundary cases — lines 67–73, 83–96 and 167–170

Equations (1) and (2) supply the degrees, leading coefficients and roots.\
The letter records $e$ and the digit records $\delta$, as the endpoint cases on lines 149–153 confirm.\
For clarity, $[\mathrm{B0}]$ means one in `B0` and zero elsewhere.

| Case | $(e,\delta)$ | $(m,t')$ |
|---|---|---|
| `A0` | $(1,0)$ | $(t+1,t)$ |
| `A1` | $(1,1)$ | $(t+2,t)$ |
| `B0` | $(0,0)$ | $(t,t-1)$ |
| `B1` | $(0,1)$ | $(t+1,t)$ |

In `B0`, $d=2t+2\ge3$ forces $t\ge1$.
In each other case $t=0$ is allowed.
Then $Q=L$, the empty product is one and $n=L^m$.

### Signed resultant — line 172

The resultant is the determinant of the Sylvester matrix, so it is integral for integer polynomials.
Evaluating the second polynomial at the roots of the first gives

$$
\operatorname{Res}(Q,\widetilde W)
=L^m\prod_{i=1}^{t}\widetilde W(y_i)
=L^m 2^t\prod_{i=1}^{t}\prod_{k'=1}^{m}(y_i-v_{k'}).
$$

Each evaluation contributes one leading coefficient of two.
Every root of $Q$ is a pole in (3), so strict interlacing makes every difference nonzero.
Reversing the arguments multiplies the resultant by $(-1)^{tm}$, which disappears in the absolute value defining $n$.

### Divisibility — lines 173–177

For `A0` and `B1` take $a=0$, and for `A1` take $a=1$.
Theorem 3 makes the following quotient integral, and the subtracted term has degree $m-1$, so $R$ is monic of degree $m$.

$$
R=(\widetilde W-y^a Q)/2,\qquad
\operatorname{Res}(Q,\widetilde W)=2^t L^m\prod_i R(y_i)=2^t\operatorname{Res}(Q,R).
$$

In `B0`, $m=t$ and $R=(Q-y\widetilde W)/2$ has integer coefficients, degree $t+1$ and leading coefficient $-1$.
Evaluate at the roots of $\widetilde W$ instead.

$$
\operatorname{Res}(\widetilde W,Q)=2^t\prod_{k'=1}^t 2R(v_{k'})
=2^{2t}\prod_{k'=1}^t R(v_{k'})
=2^{t-1}\operatorname{Res}(\widetilde W,R).
$$

The last resultant includes $2^{t+1}$ because of the degree of $R$.
Thus in every case the normalized absolute value is a nonzero integer.
Dividing the root product by $2^{t'}$ leaves the claimed $2^{[\mathrm{B0}]}$.

### Comparison with the earlier integer — lines 179–181

The displayed square identity also follows, although the certificate does not need it.
Pair each root of $H_0$ with its reciprocal.
On these roots $P^*=S/2$, and (2) gives the pair product

$$
P^*(z)P^*(1/z)=
(4-y)^{1-e}y^{1-\delta}\widetilde W(y)^2/4.
$$

Multiplying over the pairs and including the leading factor $L^d$ gives

$$
|\operatorname{Res}(H_0,P^*)|=
|Q(4)|^{1-e}|Q(0)|^{1-\delta}
\left(\frac{|\operatorname{Res}(Q,\widetilde W)|}{2^t}\right)^2,
$$

since $d-(1-e)-(1-\delta)=2m$.
Evaluating (1) at the applicable endpoints gives

$$
|Q(4)|=2^{1-\delta}|P(1)|\quad(e=0),\qquad
|Q(0)|=2^{1-e}|P(-1)|\quad(\delta=0).
$$

Together these supply $2^{2(1-e)(1-\delta)}$, exactly the square of the extra factor in the root product on line 169.

### Logarithm and exclusion — lines 234–244, 250–252, 268–288 and 306–308

Section 8 uses all $t$ roots of $Q$ against all $m$ roots of $\widetilde W$, including fixed roots on both sides.
Replacing $Q$ by the free factor $U$ would omit pairs whenever $Q$ has fixed roots.
Using $\widetilde Q$ would include any extra endpoint poles.

$$
f_n=[\mathrm{B0}]\log 2+m\log L+
\sum_{i=1}^t\sum_{k'=1}^m\log|y_i-v_{k'}|=\log n\ge0.
$$

For a rational evaluation point, a full group of fixed conjugates contributes through its monic polynomial.
Two fixed groups contribute an absolute resultant.
The distinction between fixed and free roots in the linear equalities does not change this product.

On the common sign domain each absolute difference is a positive affine function, so its logarithm is concave.
With $\lambda_n\ge0$, this term preserves concavity and contributes a nonnegative amount at a unit.
The tangent bounds $G$ from above, while a unit requires $G\ge0$.

A negative upper bound excludes the pattern.
At zero, §9 correctly requires some $\kappa_c>0$ multiplying a strictly positive slack.
A positive weight on `n` alone cannot give strictness.

### Exact checks — lines 169 and 175–177

The example in `test_b0_examples` attains equality.\
Its trace is $+1$, which suffices to test the trace-independent theorem.

$$
P=z^4-z^3-1,\quad Q=y-2,\quad \widetilde W=2y-5,\quad
\operatorname{Res}(Q,\widetilde W)=-1,\quad n=2|2-5/2|=1.
$$

Omitting the factor of two would give a negative logarithm at this unit.

I ran three methods of `TheoremAndMirror` in `analysis/root_coordinate_cuts/indep/test_theorem4_mirror.py` from `origin/feat/astra-indep-certcheck` at `11578c129897`, with its `test_circle.py` helper.\
All three passed under Windows `python`.

- **`test_units`** checked 593 units of degrees 3–7 by exact arithmetic.
- **`test_b0_examples`** checked the quartic and a zero resultant when the polynomials share a root.
- **`test_integer_roots`** checked 824 coprime pairs and 122 pairs with a common root.

I also expanded the signed Sylvester determinants by permutations on the same 593 units.\
Both argument orders, the signed root evaluation and the appropriate identity with $R$ agreed in every case.

| Case | Units | Odd $n$ |
|---|---:|---:|
| `A0` | 105 | 66 |
| `A1` | 71 | 40 |
| `B0` | 90 | 57 |
| `B1` | 327 | 188 |

## Conditions

The algebra needs only integer polynomials with the stated degrees, leading coefficients, congruences and no common root.\
It uses neither the trace nor $P(0)$ directly.

The construction from $P$ does use $s=P(0)=\pm1$ (lines 11–23).\
For example, $D(0)=1-s^2$ would otherwise be nonzero, breaking (1).\
The search conclusion remains limited to Pisot units of trace $-2$ under the stated certificate hypotheses.

## What I did not check

I relied on the earlier reviews for the prerequisites and the separate mirror bound.

- **Prerequisites** — `docs/reviews/B_root_coordinates_astra.md` at `11578c129897`.
- **Mirror bound** — `docs/reviews/B_mirror_pairs_astra.md` at `5ea0681dc26d`.

I checked the displayed identity on lines 179–181 without auditing the older derivation or repeating the reported 937-unit comparison.\
I did not audit the checker implementations, numerical enclosures, other constraints or coverage, or replay any certificates.\
This review alone does not authorize skipping any cell.
