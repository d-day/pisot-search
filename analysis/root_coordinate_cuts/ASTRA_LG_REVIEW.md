# Looking-glass review

**1. Cuts — proved in form, gain unknown.** All seven ideas have companion versions, with different constants and endpoint rules.\
The measured case B gap needs roughly 3,700 times fewer companion nodes for a tenfold win.\
No measurement establishes that gain.

**2. Prefixes — proved for the real relaxation.** Interlacing and the discriminant test reject no additional real completions under the matching resultant bound.\
Projecting the resultant onto `Q` can strengthen one production bound, and integrality can help too.\
Neither extra rejection rate has been measured.

**3. Corollary — proved in scope.** The dual identity and `D1`–`D4` hold in the target rows.\
The strict upper bound in `D2` needs a qualification outside them.\
Even in case B the theorem does not give a strict ceiling of four.

## Scope and arithmetic

I reviewed `3971753a`, the same tip as `looking-glass/3-phase0-result`, in `t3/astra-looking-glass-companion-cuts`.\
I use [Theorems 2–4](DERIVATION2.md) for units and the notation of [proposal 1](../../docs/T16_T17_CUT_PROPOSALS.md).

**Estimated from [Phase 0](LOOKING_GLASS_P0.md).** In the sampled band at `t = 14` and `L = 2..8`, the case B base-ten log counts were as follows.

| Tree | Log nodes |
|---|---:|
| Production | 12.65 |
| Raw original | 18.67 |
| Raw companion | 15.21 |

The original cuts save about six orders of magnitude together.\
The switch saves about 3.46 with the same basic tests.\
The reported unrounded deficit of 2.57 means about 370-fold for parity and 3,700-fold for a tenfold win, before any difference in cost per node.

Phase 0 reports relative standard errors of 45% to 81% for the raw arms.\
These totals give no separate credit to any one cut and include no outer budget loop.\
Pricing the companion as a production `L = 2` cell credits it with cuts it never ran.

## What the dual identity proves

**Proved**\
Write $X=\tilde Q$, $W=\tilde W$, $x_i=\tilde y_i$ and $h=A/L$. The roots of $X$ include the prescribed endpoints. Theorem 2 gives

$$
T=\frac W X=\frac2L-\sum_i\frac{\rho_i}{y-x_i},
\qquad \rho_i>0,\qquad \sum_i\rho_i=F=\frac{2A}{L^2}.
$$

Between poles the derivative is a sum of positive inverse squares weighted by the $\rho_i$. At each zero $v_i$ the reciprocal thus has positive residue $1/T'(v_i)$. Subtract its principal parts and its limit at infinity.

The remainder has no poles and vanishes at infinity, hence is zero. Comparing the first inverse power gives

$$
\frac X W=\frac L2+\sum_i\frac{\tau_i}{y-v_i},
\qquad \sum_i\tau_i=\frac{L^2F}{4}=\frac A2,
\qquad \sum_i(v_i-x_i)=h.
$$

**Proved, `D1`–`D3`.** Comparing the coefficient of $z^{d-1}$ in equation (2) with that from $P$ gives

$$
4m+w_1+2(e-\delta)=L+2k.
$$

Interlacing puts each of the first $m-1$ roots strictly between consecutive poles. Since all gaps are positive and sum to $h$, the last gap is at most $h$, strictly less for $m>1$. Thus

$$
x_m<v_m\le x_m+h\le4+h.
$$

Equality at the far right requires a single pole at four. At either prescribed root $a$ of $X$, the reciprocal vanishes and $W(a)\ne0$, giving

$$
\sum_i\frac{\tau_i}{v_i-a}=\frac L2.
$$

At four the individual terms can have either sign. Treating this as a sum of positive terms would be wrong.

**Proved, `D4`.** Put $R=|\operatorname{Res}(X,W)|$. Multiplicativity and Theorem 4 give

$$
R=2^{t'}n|W(0)|^\delta |W(4)|^e,
\qquad t'=t-[\mathrm{B0}],\quad n\ge1.
$$

The product of the absolute numerator values at the roots of $W$ is $R/2^m$. The product of its absolute derivatives there is $|\operatorname{disc}W|/2^{m-2}$ by multiplying the root differences. Dividing and using the arithmetic–geometric mean inequality on the positive residues gives

$$
\frac{R}{4|\operatorname{disc}W|}=\prod_i\tau_i
\le \left(\frac{A}{2m}\right)^m.
$$

Rearranging gives exactly `D4`. A larger admissible budget and a smaller resultant only weaken the resulting lower bound.

### What the exact check can miss

**Proved counterexample to unrestricted strictness.** The `A0` example in [section 5](DERIVATION2.md) has

$$
P=z^3-2z^2-z+1,\quad Q=1,\quad X=y-4,\quad W=2y-9.
$$

The signs at $-1,0,1,3$ alternate, giving two roots with absolute value below one and one above one. Neither possible rational root works, so this is a Pisot unit. Here $k=-2$, $L=1$, $A=1/2$, and the only companion root is exactly $4+A/L$.

The trace is positive two. This leaves the target claim intact.

**Checked by inspection.** [The check](gen/dual_check.py) reads `Q[1]` in `setup`, so a constant `Q` is outside its input format.\
Grouping the [stored units](data/units1.json) by `k` and `case` gives just one trace −2 unit among 937, in `A1` at `L = 1`, and none in the measured case B band.

The check uses stored polynomials and parameters.\
It does not independently reconstruct the pair from `P` in its seven exact tests.\
Its sum follows algebraically from the leading coefficients, and its pole sums follow from endpoint factors.

The Sturm test alone does not compare the two ordered root lists. The separate maximal Cauchy index matters. For the stated degrees it gives $m$ simple real poles with positive residues.

The reciprocal then decreases strictly between poles, crosses once in each gap and once to the left, and stays positive to the right. Thus the combined tests do recover interlacing.

**Proved limitation**\
Case B has no prescribed pole at four. The stored `B0` pair $Q=y-2$, $W=2y-9$ has its top root above four. The stored `B1` pair $Q=y-2$, $W=2y^2-9y+4$ has one at four.

These have other traces. They disprove a general case B ceiling, without deciding whether such a unit exists at trace −2.

In case A the last root is necessarily above four.\
The all-interior arm omits that entire admissible shape.\
In either case, a count from the restricted tree is a lower bound only for a search retaining those branches with the same other tests, not for every redesigned tree.

## Which cuts transfer

**Proved inequalities, unmeasured effectiveness.** The following are necessary conditions on companion prefixes.\
They use the ideas in [`enum_q.c`](../../muse-resume/pipeline/enum_q.c), without carrying over its numerical constants, gates or error bounds.

Let $M=A/2$ or a valid upper bound. For a polynomial $U$ of leading coefficient two and degree $r$ with roots $u_i$, write

$$
D(U)=\prod_{i<j}(u_i-u_j)^2,\qquad
p_a(U)=\prod_i|u_i-a|=|U(a)|/2.
$$

First take $U=W$ and $r=m$. Since $|\operatorname{disc}W|=2^{2m-2}D(W)$, `D4` gives

$$
D(W)\ge \frac{R}{4^m}\left(\frac mM\right)^m
\ge C,\qquad C=\frac{2^{t'}}{4^m}\left(\frac mM\right)^m.
$$

Here the endpoint values required in $R$ are nonzero integers, so replacing them and $n$ by one is safe. Keeping stronger known floors improves $C$. The budget is fixed by the original first coefficient, not by the companion trace alone.

### 1. Energy LP

**Proved**\
The energy test bounds products of distances from above using known power sums. For interior roots take $B=4$. To cover every branch choose $B>4+2M/L$, and set $s=4/B$.

Lift each root to the two distinct circle points solving

$$
z+z^{-1}=s u_i-2.
$$

There are $N=2r$ points. Each pair contributes $s^2u_i(B-u_i)$ to the squared distance product. Between two pairs the product of the four distances is $s^2(u_i-u_j)^2$, by evaluating one monic quadratic at the roots of the other.

Hence

$$
\Delta_z=\prod_{a<b}|z_a-z_b|^2
=s^{2r^2}D(U)^2p_0(U)p_B(U).
$$

For $U=W$ use $p_0\ge1/2$. At $B=4$ in the interior branch use $p_B\ge1/2$. For the wider interval use $p_B\ge(B-4-2M/L)^m$ since every factor exceeds that gap.

These give a lower bound on $\Delta_z$.

For the upper bound let $K(\theta)=\kappa_0+\sum_{k=1}^{d}\kappa_k\cos(k\theta)$ majorize $\log|1-e^{i\theta}|$ with $\kappa_k\le0$ for positive indices, as in the production energy bank. Put $c_k=\sum_a z_a^k$. Then

$$
\log\Delta_z\le H_j=
\kappa_0N^2-NK(0)+\sum_{k=1}^{\min(j,d)}\kappa_k|c_k|^2.
$$

Summing the majorant over ordered distinct points gives the full sum after subtracting the diagonal. Dropping nonpositive terms increases it. Each $c_k$ is the sum of degree-$k$ polynomials in the $u_i$, so Newton's identities determine it through depth $j$.

Reject only if the upper bound falls strictly below the log lower bound.

For fixed circle sites $\xi$ carrying nonnegative weights $q_\xi$, the left side gains

$$
2\sum_\xi q_\xi\log\prod_a|z_a-\xi|.
$$

On the right replace $N$ in the square by $N+\sum q_\xi$, shift $c_k$ by $\sum q_\xi\xi^k$, and subtract the entire fixed-site interaction $\sum_{\xi,\eta}q_\xi q_\eta K(\arg(\xi/\eta))$, including its diagonal. This follows by expanding the square and retaining only moving-point and cross terms.

A site over $a$ contributes the distance product $s^r p_a(U)$ by the same quadratic evaluation. This handles any extra nonnegative powers of site values below.

### 2. Toeplitz

**Proved**\
Put $c_0=N$ and $c_{-k}=\overline{c_k}$. The matrix $T_j=(c_{a-b})_{0\le a,b\le j}$ is a Gram matrix of powers at the lifted points. It is positive definite for $j<N$ because a nonzero polynomial of degree $j$ cannot vanish at all $N$ distinct points.

A prefix also gives a product bound without needing the full recurrence. Let $\beta_i$ be the squared distance of the vector of $i$th powers from the span of earlier powers. Orthogonalization and the Vandermonde determinant give

$$
\Delta_z=\det T_{N-1}=\prod_{i=0}^{N-1}\beta_i
\le \det T_j\,\beta_j^{N-1-j}.
$$

Multiplication by $z$ preserves length on the circle and sends each previous fit to an allowed fit at the next step, so $\beta_{i+1}\le\beta_i$. Compare with the same lower bound as above.

At the original scale a root at four repeats a circle point and one above four leaves the circle. The first makes the full determinant zero, and the second invalidates the circle Gram argument. The wider lift avoids both problems at a possible loss of strength.

### 3. Endpoint dual

**Proved**\
Production's separate positive endpoint mass on the original side has no identical counterpart. At zero the dual relation instead gives, with $a=|W(0)|$,

$$
\sum_i\tau_i/v_i=L/2-|X(0)|/a.
$$

The sign follows since both polynomials have positive leading coefficients and nonnegative roots of the same total count. For $\delta=1$ the subtracted term vanishes. For $\delta=0$ take $b\le |X(0)|$ positive, for instance two in `B0` by parity.

The arithmetic–geometric mean inequality on $\tau_i/v_i$ gives

$$
D(W)\,a\ge
\frac{2R}{4^m}\left(\frac{m}{L/2-b/a}\right)^m.
$$

Use $b=0$ for $\delta=1$. A nonpositive denominator is impossible because the sum is positive. The inequality follows by dividing the residue product by $a/2$ and bounding the resulting product from above.

For $b>0$ one can remove the unknown denominator with any $\lambda>0$,

$$
D(W)\,a^{1+\lambda}\ge
\frac{2R}{4^m}\left(\frac b\lambda\right)^\lambda
\left(\frac{m+\lambda}{L/2}\right)^{m+\lambda}.
$$

Indeed, give $b/(\lambda a)$ weight $\lambda$ alongside the $m$ terms. Their weighted sum is at most $L/2$, so their product with those exponents is at most the weighted mean to the total weight. This is an endpoint charge for the energy test.

At four the signed identity in `D3` precludes copying the argument unchanged.

### 4. Cube pair in `A1B0`

**Proved**\
Split each case on whether $W(1)$ vanishes. At scale four the two points over one are the primitive cube roots. In the nonzero branch $|W(1)|\ge1$ by integrality, so any nonnegative charge there has a known lower bound.

In the zero branch remove the root exactly,

$$
W=(y-1)U,\quad r=m-1,\quad a=|U(1)|>0.
$$

Theorem 3 gives $X=yW+2H$ with $H$ integral of degree $m+1$. At one, this makes $X(1)$ even and interlacing makes it nonzero. Therefore the removed residue is at least $2/a$.

For the remaining roots,

$$
|\operatorname{Res}(U,X)|=2^{r-1}|\operatorname{Res}(U,H)|\ge 2^{r-1},
\qquad
\prod_{v_i\ne1}\tau_i
=\frac{|\operatorname{Res}(U,X)|}{4^r D(U)a}.
$$

The first equality uses $X(u_i)=2H(u_i)$ and the one-degree difference in the leading-coefficient powers of the resultants. The inequality uses coprimality and integrality. For the second equality, $W'(u_i)=(u_i-1)U'(u_i)$ contributes the extra product $a/2$, and the numerator values contribute $|\operatorname{Res}(U,X)|/2^m$.

Apply the same weighted mean argument with $2/(\lambda a)$ of weight $\lambda>0$ and the remaining residues. It gives

$$
D(U)a^{1+\lambda}\ge
\frac{2^{r-1}}{4^r}\left(\frac2\lambda\right)^\lambda
\left(\frac{r+\lambda}{M}\right)^{r+\lambda}.
$$

Squaring this inequality supplies the extra power of the site value for the charged energy test. The moments of $U$ follow by subtracting the known pair. On a wider lift use the moved site over one.

The `A1` and `B0` companions have different degrees, so the shared original tree and its four-bit implementation do not transfer literally.

### 5. Forcing the factor Φ₃

**Proved**\
If a charged upper bound rules out the nonzero branch, integrality forces $W(1)=0$. With all preceding coefficients fixed this determines the constant coefficient uniquely by summing them and changing the sign. If only the zero branch fails, keep the nonzero branch.

Both branches must fail to reject a case. Forcing $W(1)=0$ also forces $Q(1)\ne0$ by interlacing.

### 6. ASTRA moment test

**Proved**\
Work with the positive residues in $y$. Define $b_i=\sum_k\tau_k v_k^i$, so $b_0=A/2$. Write $X_i,w_i$ for coefficients in descending order with $X_0=L,w_0=2$.

Multiplication of the reciprocal series by $W$ gives, through the known prefix,

$$
X_i=\frac L2 w_i+\sum_{\ell=0}^{i-1} w_\ell b_{i-1-\ell},
\qquad X_i\in\mathbb Z,\qquad X_i\equiv w_{i+1}\pmod2.
$$

Use $w_{m+1}=0$ and impose the parity only when the right side is known. Each new moment has coefficient two, so each candidate integer fixes it. Divisibility by the prescribed endpoint factors is an additional requirement.

When the budget is only bounded, keep every admissible first coefficient.

For any polynomial $g$ nonnegative on $[0,B]$, $\sum_k\tau_k g(v_k)\ge0$. Using squares and squares times $y$ or $B-y$ gives positive semidefinite moment matrices with the available indices. A discriminant upper bound $D(W)\le D_*$ gives the stronger test

$$
\sum_k\tau_k g(v_k)\ge
m\left(\frac{2^{t'}\prod_k g(v_k)}{4^m D_*}\right)^{1/m}.
$$

This follows from the residue product and the arithmetic–geometric mean inequality. For instance $g=1\pm T_i(sy/2-1)$ is nonnegative because the Chebyshev polynomial $T_i$ is a cosine on this interval.

A certified polynomial lower bound on $\log g$ for strictly positive variants gives a lower product bound by summing known power sums and exponentiating. The circle masses proportional to $\tau_k/[v_k(4-v_k)]$ instead change sign above four and are singular at four.

### 7. Lattice tail and endpoint-first

**Proved**\
With $j$ leading coefficients fixed after the leading two, remaining integer coefficients form a vector $x$. For any charged energy test with required lower bound $H_{\min}$ on its left side, a necessary condition is

$$
\min_{x\in\mathbb Z^{m-j}}
\sum_{k=j+1}^{\min(2j+1,d)}(-\kappa_k)
|c_k(x)+q_k|^2\le H_j-H_{\min},
\qquad q_k=\sum_\xi q_\xi \xi^k.
$$

Here $H_j$ includes the same fixed charges. Each omitted square costs nonnegative energy, so even the displayed subset must fit. The coefficients of the reversed normalized lift are affine in $x$, with the unknown part starting at order $j+1$.

Its square starts at $2j+2$, so through $2j+1$ the logarithmic series, hence the power sums, are affine in $x$. This justifies the same least-squares relaxation or an integer tail test, using the actual coefficient grid even for a rescaled lift.

Fixing an endpoint value first imposes one integer linear equation on that tail. One may minimize separately for each allowed value and use its own endpoint bound. Production's endpoint parity penalty must be rederived from the companion relation.

An incomplete search of the integer tail cannot reject a prefix.

## What an original prefix determines

**Proved**\
A length-$j$ prefix means the first $j$ coefficients after $L$. Multiplication by the prescribed endpoint factors gives $X_1,\ldots,X_j$. For $j\ge1$ this fixes $A$, while the case and $L$ already fix the companion trace.

Parity fixes $w_{i+1}$ modulo two for $0\le i\le j$ within degree.

In `A1` the separate relation $W\equiv yQ$ also fixes the constant term modulo two.

The real companion generally remains undetermined even with a complete $Q$. To see the freedom, let $p_i=\rho_i/F$ and $S=\sum_i x_i$. Theorem 2 gives

$$
W=2\prod_i(y-x_i)-2h\sum_i p_i\prod_{\ell\ne i}(y-x_\ell),
\qquad p_i>0,\quad \sum_i p_i=1.
$$

For $j\ge2$, with $E_2(x)$ the second elementary symmetric sum, this implies

$$
w_2=2E_2(x)+2h\left(S-\sum_i p_i x_i\right).
$$

Since the weighted mean lies between zero and four, the interval has width at most $8h$ using just those endpoints. The same expansion bounds further coefficients through moments of the $p_i$. The original moment test already searches related integer possibilities.

Do not count overlapping gains twice.

**Proved, `D2`.** For every completion with distinct admissible $x_i$ and positive $h$, every positive choice of $p_i$ above gives interlacing by monotonicity and the required trace and top gap. Thus the real test alone rejects zero such completions.

Integer or parity restrictions can reject a prefix if no allowed coefficient remains. For a trial companion prefix of length $j$, the two derivatives of order $m-j$ are known and must interlace.

Indeed, at a zero of $X'$ between consecutive roots, $W'=T'X$ has the sign of $X$, opposite to $X''$ there because $X''/X=-\sum_i(y-x_i)^{-2}$ at a stationary point. Hence the residues of $W'/X'$ are negative, reproducing the interlacing argument. Repetition gives the derivative test.

Differentiating a degree-$m$ polynomial down to degree $j$ multiplies its root sum by $j/m$ by coefficient comparison. Thus the top derivative gap cannot exceed $jh/m$.

**Proved, `D4`.** Write $D_X=\prod_{i<k}(x_i-x_k)^2$. The same derivative product on the original side gives

$$
R=L^{2m}D_X\prod_i\rho_i
\le D_X(2A/m)^m.
$$

For any fixed required floor $R_0$, if $D_X\ge R_0(m/(2A))^m$, choose all $\rho_i=F/m$. This attains the upper bound on $R$, so the resulting real companion automatically satisfies `D4` with $R\ge R_0$. Conversely if the original inequality fails, no such pair exists.

This proves zero incremental rejections for that matched relaxation. It does not enforce integrality, a variable floor involving the actual endpoint values, or other constraints on individual residues.

An upper bound on $D(W)$ for each trial prefix follows by dividing the circle product upper bound by the positive lower bounds for the endpoint products and scale factor, then taking a square root. If every admissible trial prefix fails, the original prefix fails.

The discriminant itself generally needs the full companion. A trace-only upper bound is shared by a whole slice and cannot distinguish its deeper prefixes.

### How this compares with production

**Proved**\
There is a stronger comparison available than the fixed-floor argument. It uses the same resultant as `D4`, without guessing a companion. Put $D_Q=\prod_{i<j}(y_i-y_j)^2$, $p_a=|Q(a)|/L$, and let $F_I$ be the sum of the $t$ original residues at interior roots.

At an interior root $y_i$, $|W(y_i)|=\rho_i|X'(y_i)|$. Multiplication and Theorem 4 give

$$
2^{t'}\le |\operatorname{Res}(Q,W)|
=L^{m+t}D_Q p_0^\delta p_4^e\prod_{i\in I}\rho_i.
$$

The factor $L^m$ comes from the resultant, $L^tD_Q$ from the derivatives of $Q$, and the two endpoint products from the fixed factors in $X$. Bounding the product by the mean to the power $t$ gives

$$
F_I\ge t\left(\frac{2^{t'}}{L^{m+t}D_Qp_0^\delta p_4^e}\right)^{1/t}.
$$

This is sharp for equal interior residues in the real relaxation. With prescribed endpoint residues held fixed, taking equal interior residues maximizes the resultant while preserving their remaining total. The resulting companion satisfies `D4` automatically.

Thus any strength here comes from the original resultant floor, not a second independent discriminant constraint.

For a prefix, use upper bounds on $D_Q,p_0,p_4$ in the denominator, and subtract lower bounds for the endpoint residues from $F$ to upper-bound $F_I$. If that upper bound falls below the displayed lower bound, every completion fails.

The routine `calc_whole_lb` already uses bounds on these same quantities. Its interior term, written with normalized endpoint products, is

$$
2t\left(L^{4t+2+\delta+e} D_Q^2 p_0^{1+\delta}p_4^{1+e}\right)^{-1/(2t)}.
$$

With the same inputs, dividing the new interior term by that routine's interior term and cancelling powers gives

$$
\left(\frac{|Q(0)|^{1-\delta}|Q(4)|^{1-e}}
{4^{[\mathrm{B0}]}}\right)^{1/(2t)}.
$$

Use the corresponding upper bounds in this ratio for a prefix. It is at least one because nonzero integer endpoints have magnitude at least one and both are even in `B0`. It is exactly one in `A1`.

In `B1` at $t=14$, a value of 100 for the upper bound on $|Q(4)|$ would raise that term by $100^{1/28}\approx1.18$.

**Estimated impact**\
In that example only prefixes with available interior budget between the old bound and about 1.18 times it could newly fail this comparison. Other production cuts may already reject them. The example estimates the width of the affected range, not its population.

### How often could the tests fire?

**Proved**\
The coarse width-$8h$ interval for $w_2$ alone contains an integer of the required parity whenever $h>1/4$, since that grid has spacing two.

**Estimated.** Below that threshold a uniform random offset would give a miss probability of about $1-4h$. The offsets here are arithmetic, so this is a scale estimate only.

**Conjectured.** I expect fewer early hits than late hits from the combined integer tests. The recorded totals give no defensible percentage.

**Unmeasured experiment.** On the same sampled paths, count first failures after production by depth for the projected resultant, parity, derivative and discriminant tests separately.\
Weight skipped descendants by their sampling weights and record time per call.

For the companion comparison use the same budget coverage and include the top-root branches, with the tenfold target above.

**Review boundary.** I read the saved measurements, source and unit metadata.\
I did not rerun the checker, sample paths, run jobs, or certify numerical implementations.\
No change to the proof path is proposed.
