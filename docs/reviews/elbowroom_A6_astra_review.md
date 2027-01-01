# A.6 independent review of the circle bounds

> [!CAUTION]
> **TL;DR — Reject the claim that the current C decisions are certified.**\
> The real-arithmetic bounds hold with the premises below.\
> The default paths still need error bounds or checked decisions.\
> I found no lost Pisot unit.

I reviewed `muse-resume/pipeline/enum_q.c` at `35aa98f745f1c259b6df9b45de8de624d4c12f7b`.\
Line numbers without a filename refer to that version.

**Proven** means a mathematical implication under stated hypotheses.\
**Computer-assisted** identifies finite exact checks.\
**Measured** describes a floating-point run or a sample.\
A stress input to a helper is not evidence that a search prefix reaches it.

## What blocks approval

These are ranked by their effect on the proof and whether the code runs by default.

1. **High — Toeplitz rejection.** Lines 1027–1049 assert a tolerance without propagating prior recursion errors. The rejection precedes the small-pivot fallback.
2. **High — Joint lattice bound.** Lines 1811–1843 and 2133–2169 need a simultaneous projection inequality. The stand-alone dual proof does not supply it.
3. **High — Energy and tail decisions.** Lines 1455–1507, 1982–2006, 2789–2807 and 3616–3652 use estimates without end-to-end enclosures. The fast path has useful exact sample checks.
4. **Medium — Portability.** Lines 1687–1688 and 2000–2006 can overstate the slow penalty on binary64-only platforms. The example below fails at the arithmetic level.
5. **Medium — Integer domain.** Lines 992–1009 do some signed arithmetic before the size test. I can bound it for a restricted target domain below. The helper does not enforce that domain.

## Proven — the whole-polynomial premise

The bound converts an upper bound on a product into a lower bound on the mass consumed by the roots. The sign of the endpoint values matters.

Write $s=P(0)=\pm1$, $P^*(z)=z^dP(1/z)$, $I=[s=1]$, $k=-\operatorname{tr}P\in\{1,2\}$, $N=2t$, $f=Q/L$. Use $H=z^tQ(2+z+1/z)$, $A=(1+z)^\delta H$, and $J=P^*-sP$. The reduction requires $L>0$, $P$ monic integral, no unit-circle root, and exactly one exterior root. The fixed polynomial is $J=z(z-1)A$ in A and $J=-zA$ in B. These signs agree with `pisot_solver.py:555–588` and `stage1.py:41–57`. I assume this case reduction, including the assignment of $L$ and distinct interior $y_j$. I do not certify the upstream search caps.

At a nonzero root $\zeta$ of $J$, the required mass is $r_\zeta=-P^*(\zeta)/(\zeta J'(\zeta))$. To see the sign, $B=sP/P^*$ has modulus one on the circle and takes the value one there at these roots. For $0<r<1$, $sP-rP^*$ has $d-1$ roots inside by Rouché. As $r$ tends to one, precisely one root goes to zero and one goes to infinity, since $J$ has a simple zero at zero and degree $d-1$. Thus each simple circle root is approached from inside. Its angular derivative $\zeta B'(\zeta)$ is real, nonzero and positive by radial inversion of $B$ near one. The mass is its reciprocal.

Let $a_1=[z]A=NL-E_1+\delta L$. The constant term of the Laurent expansion of $P^*/J$ at zero is $a_1/L^2-(k+I)/L$. At infinity it is $1+(k+I)/L-a_1/L^2$. Each simple pole away from zero contributes $r_\zeta$ to their difference. Thus

$$
F_0=\sum r_\zeta=2a_1/L^2-2(k+I)/L-1,\qquad d=N+2+I+\delta .
$$

Put $U=|Q(0)|$, $V=|Q(4)|$. Each endpoint numerator has absolute value at least one by integrality. A second endpoint doubles the derivative magnitude at the first.

| Mode | Degree | Extra minimum |
| --- | --- | --- |
| `A0` | $N+3$ | $1/V$ |
| `A1` | $N+4$ | $1/(2U)+1/(2V)$ |
| `B0` | $N+2$ | $0$ |
| `B1` | $N+3$ | $1/U$ |

The nonzero integer resultant $|\operatorname{Res}(H,P^*)|=L^d\prod_{H(\zeta)=0}|P^*(\zeta)|$ is at least one, even for a reducible lift. The product of $|H'|$ on those roots is $L^N\Delta$, where $\Delta$ is the squared absolute Vandermonde product. Each conjugate pair contributes $y_j(4-y_j)$ internally. Two distinct pairs contribute $(y_i-y_j)^4$. Therefore

$$
\Delta=\operatorname{disc}(f)^2 |f(0)f(4)|,\qquad
D=\Delta (U/L)^\delta (V/L)^I,\qquad
\prod_{H(\zeta)=0}|J'(\zeta)|=L^N D .
$$

AM–GM on the $N$ positive masses gives

$$
F_0\ \ge\ N\exp\!\left(\frac{-(d+N)\log L-\log D}{N}\right)+\mathrm{extra}_{\min}.
$$

This proves `vb_whole_lb` (1071–1077) given an upper bound on log $D$ and upper bounds on $U,V$. Newton's inequalities make the successive ratios of $e_i/\binom ti$ nonincreasing for both $y$ and $4-y$. Extending the last ratio to index $t$ gives precisely the real formulas at 2650–2656 and 2864–2887. Inserting upper endpoints decreases the extras and increases the split log bound. Dropping extras relaxes the threshold at 3767–3772. `A1B0` has the same $F_0$ in both cases because $\delta-I=0$ in each. The degrees, charges and extras still differ. The union or surviving mask is required (1120–1128, 1154–1214, 3778–3788). Changing trace only changes $k$ here.

## Proven — moments and Toeplitz bounds

The lift has $N$ distinct unit roots, in conjugate pairs. Its real power sums satisfy $c_0=N$ and $|c_j|\le N$. With $E_0=L$, $A_i$ hereafter denotes the coefficient of **the lift** $H$, before attaching any endpoints. Binomial expansion and Newton's identities give

$$
A_i=\sum_{h=0}^i(-1)^h E_h\binom{2(t-h)}{i-h},\qquad
S_n=L^n c_n=-nA_n L^{n-1}-\sum_{i=1}^{n-1} A_i L^{i-1} S_{n-i}.
$$

The slope in $E_n$ is $(-1)^{n+1}n/L$ (990–1022, 2590–2601, 2628–2637). The Gram matrix $T_n=(c_{|i-j|})_{0\le i,j\le n}$ is positive definite for $n<N$ because no polynomial of degree below $N$ can vanish at all atoms. Gram–Schmidt gives monic $\Phi_j$ with squared norm $\beta_j$. Reversal is denoted by a star. Orthogonality of $z\Phi_j$ to powers 1 through $j$ leaves only the constant condition, giving

$$
\alpha_j=\frac{\sum_{i=0}^j [z^i]\Phi_j\,c_{i+1}}{\beta_j},\quad
\Phi_{j+1}=z\Phi_j-\alpha_j\Phi_j^*,\quad
\beta_{j+1}=\beta_j(1-\alpha_j^2),\quad\beta_0=N.
$$

Hence $|\alpha_j|<1$ through $N-2$. The monic annihilator $H/L$ has constant one, so $\alpha_{N-1}=-1$. The determinant of $T_{N-1}$ is both $\Delta$ and $\prod_{j<N}\beta_j$. Evaluating the recurrence at $-1,+1$ supplies the factors $1+(-1)^j\alpha_j,1-\alpha_j$ respectively. For each unknown index before the last, put $w=N-1-j$, $p=w+I+\delta[j\text{ odd}]$, $q=w+\delta[j\text{ even}]$. Maximizing $p\log(1-a)+q\log(1+a)$ at $a=(q-p)/(p+q)$ proves the tail table at 3511–3520. The terminal contribution is $(I+\delta)\log 2$. The joint and split bounds at 1086–1094 are both upper bounds, so their minimum is valid.

Equality $|\alpha_j|=1$ rules out the required support at an early step, not all positive measures. A point mass at 1 has $\alpha_0=1$. The stronger wording at 140 and in `docs/FABLE_OPTIMIZATION_RESULTS.md:95–99` should be narrowed.

## Proven — the energy bank

The sign of every omitted Fourier coefficient is essential. It can be shown without trusting the numerical sign test at 3631–3632.

Let $x=\cos\theta$, $h(x)=\tfrac12\log(2-2x)$ and $T_j(\cos\theta)=\cos(j\theta)$. The node polynomial up to scale is

$$
W(x)=\frac{1-T_M(x)}{1-x}=M+2\sum_{j=1}^{M-1}(M-j)T_j(x).
$$

Its interior roots are double, and $-1$ is simple for even $M$. It is nonnegative on the interval. The degree at most $M-2$ Hermite interpolant $K$ majorizes $h$ because $h^{(M-1)}<0$ and the interpolation error has the sign of that derivative times $W$. For the coefficient signs, write $h$ as a constant plus half the integral from 1 to infinity of $1/s-1/(s-x)$. The interpolant of $1/(s-x)$ is $(W(s)-W(x))/((s-x)W(s))$. Its Chebyshev coefficients are nonnegative. Indeed, summing $(T_j(s)-T_j(x))/(s-x)$ against $r^j$ gives

$$
\frac{r}{1-2sr+r^2}\frac{1-r^2}{1-2xr+r^2}.
$$

The first series has nonnegative coefficients for $s>1$ by factoring the quadratic into two positive-root factors. The second is $1+2\sum_{m\ge1}r^mT_m(x)$. Coefficient extraction and the positive weights in $W$ prove the assertion. Interpolation uses finitely many values and derivatives away from 1, so integrating the differences gives $\kappa_j\le0$ for every nonconstant mode of $K$.

For a check of the actual table, let $G_j$ be the cosine sum of the nonzero grid values and $v=K(0)$ in angle coordinates. Discrete Fourier transformation of the samples and their derivatives gives, for $1\le j<M$,

$$
\kappa_j+\kappa_{M-j}=2(G_j+v)/M,\qquad
j\kappa_j-(M-j)\kappa_{M-j}=(2j-M)/M.
$$

The derivative equation follows by summing $\sin(j\theta)\cot(\theta/2)=1+\cos(j\theta)+2\sum_{h=1}^{j-1}\cos(h\theta)$ over the nonzero grid. The value equation at zero frequency uses the product of nonzero chord lengths $M$. Setting $\kappa_{M-1}=0$ gives $v=1-M/2-G_1$. Solving gives exactly 3622–3630, including the even midpoint.

Put charges $\delta/2$ at $-1$ and $I/2$ at $+1$. Let $q$ be their sum, $q_2$ the sum of squares, $o_j=(\delta(-1)^j+I)/2$. Expanding the ordered double sum of $K$ on atoms plus charges, then removing the diagonal and both ordered charge interactions, gives

$$
\log D\le \kappa_0(N+q)^2-(N+q_2)v-\tfrac{\delta I}{2}K(\pi)
+\sum_{j=1}^{\min(n,M-1)}\kappa_j(c_j+o_j)^2 .
$$

The cross term uses $K(\pi)$ even for odd $M$. Atom–charge pairs occur twice, which explains the halves. Plain energy with separate endpoint maxima also works (1080–1084). Every $M\ge 3$ works independently. For a required lower log threshold, each nonzero weight bounds $|c_n+o_n|$ by the square root of the remaining budget divided by the weight. Intersect within a case and take a hull or keep separate masks across cases (1452–1507, 2583–2644). A zero weight imposes only the budget check.

**Implementation difference.** The documented dense bank $N,\ldots,3N+2$ is valid, but 3616–3618 start at $\max(3,N)$, use strides 1, 2 and 4, and cap at the smaller of the start plus 127 and $3(N+\mathrm{maxpts})+2$. For $N=34$ the sequence includes 42 and 44 but skips 43. This changes strength only. Lines 3660–3667 select the available member nearest $2N$.

## Proven — the affine tail in isolation

At level $n$ put $p=n-1$ and split $H/L=P_p+U_p$ at degree $p$. Since $U_p=O(z^n)$, the logarithm differs from $\log P_p+U_p/P_p$ only from degree $2n$ on. With $h_j=[z^j]1/P_p$, this gives

$$
c_k=c_k^{(p)}-k\sum_{j=n}^{k}(A_j/L)h_{k-j},\qquad n<k\le 2n-1.
$$

Folding $A_j=A_{N-j}$ and centering $X=A_n-x_0$ gives residual rows $b+Xg+Gx$ after including the charge offset. Scaling by $L^k$ explains the multiplier $kL^{j-1}(L^{k-j}h_{k-j})$ at 1644–1651. Lines 1604–1661 stop on unavailable rows. Omitting a nonnegative cost weakens the test. The call at 2717–2732 uses $2n-1>t$, $n\le t-2$, and at most eight unknowns (1574, 1624). The current mode supplies the offsets and the corresponding requirement.

With $w_i=-\kappa_i>0$ on retained rows, minimizing the weighted squared norm over unrestricted real $x$ projects onto the orthogonal complement of the weighted columns. The result is a nonnegative quadratic in $X$. It can vanish even with more rows than columns. Take $t=6,n=4,H=z^{12}+1$ and no charges. All moments through 7 vanish. This corrects lines 1562–1565 and `docs/FABLE_OPTIMIZATION_RESULTS.md:361–362`. No strict positivity is needed.

For the implemented penalty let $B_j=L\binom{N}{j}$, valid by the elementary symmetric sums of unit roots. Cauchy–Schwarz and the triangle inequality give, for **any** nonzero vector $\lambda$ on the retained rows,

$$
\sum_i w_i(b_i+Xg_i+(Gx)_i)^2\ge
\frac{\left(\left|\lambda^T(b+Xg)\right|-\sum_j B_j|(G^T\lambda)_j|\right)_+^2}
{\sum_i \lambda_i^2/w_i}.
$$

Taking $\lambda_i=\sqrt{w_i}(r_{b,i}+Xr_{g,i})$ explains the quadratic numerator before squaring and the denominator at 1765–1809. Splitting the column correction by the triangle inequality is conservative. The zero vector yields no penalty. The fast projection can be arbitrarily inaccurate without breaking this *isolated exact inequality*. It does not require a correctly solved least-squares problem. Lines 182 and 3356–3358 set fast mode on by default despite the stale comment at 1686. The slow refinement is skipped at 1748. Both modes still form certificate sums in long double. Fast mode also evaluates the final quotient in double.

## Open — machine decisions and repairs

The following examples isolate specific proof obligations. Except for the indicated arithmetic counterexample, these are conditional failure scenarios and regression inputs.

### 1. Toeplitz feasibility and product

**Unproved.** Lines 1034–1038 bound neither errors inherited in the polynomial and pivot nor the effect on later logs. A small computed pivot disables later steps at 1049. It cannot undo the current return at 1038. The gate at 3021 is later still.

For scale, at $n=17$ the first-order quantity $21u\,2^{16}/10^{-3}$ is about $7.46\cdot10^{-11}$ for unit roundoff $u=2^{-64}$ and $1.53\cdot10^{-7}$ for $u=2^{-53}$. This illustrates the cost of just a dot product and conversions with exact input state. It is **not** a forward error theorem. The CLI also permits $t=30$ (3298–3303).

**Stress input.** Generate real Toeplitz moments with $\alpha_0=\sqrt{0.998999}$, $\alpha_1,\ldots,\alpha_{15}=0$, $\alpha_{16}=1-10^{-12}$, $c_0=34$. Solve the displayed recurrence for each next moment. Every pivot is positive and the previous pivot passes the gate. An upward error of $6\cdot10^{-10}$ in the last coefficient would reject this positive definite prefix. This illustrates sensitivity, not an observed C error or an integer lift.

**Repair.** Recheck every proposed infeasibility until a uniform bound is available. Form the integer matrix $L^n T_n$ with entries $S_{|i-j|}L^{n-|i-j|}$. A nonpositive leading principal determinant certifies failure for this support. Use arbitrary-precision fraction-free elimination or a certified negative quadratic form. Keep the branch if undecided. For product rejections use rational reflection factors and exact rational tail maxima, or enclosing intervals. A check only in a fixed band around the threshold presupposes the missing error bound.

### 2. Lattice pruning

**Proven in exact arithmetic with an orthogonal decomposition.** Write $a=\sqrt W(b+Xg)$, $C=\sqrt W G$ with diagonal weights $W$. For an exact thin QR factorization $C=QR$, full column rank and $y=Q^Ta$,

$$
\|a+Cx\|^2=\|(1-QQ^T)a\|^2+\|y+Rx\|^2 .
$$

Then a lower bound on the **unrestricted** first term can be subtracted before enumerating the second term. The trailing integer coefficients and their box are necessary for a lift. Backward triangular enumeration is legitimate. Budget exhaustion returns alive (2084, 2127). The extra Newton check at 2022–2080 recomputes the tail through $2t-1$ against the budget **before** the penalty (2165), correctly avoiding another subtraction there. It is double arithmetic despite the comment at 2010.

**Missing implication.** At 2150–2151 the code already deducts `tp_p[0][v]` before charging the projected coordinates at 2118–2125. A lower bound valid only inside the coefficient box need not be below the unrestricted minimum. In addition, the computed columns of $Q$ need a norm bound. Lines 1832–1838 address $Q^TC-R$, not $Q^TQ-I$ or simultaneous orthogonality to the dual vector. Line 2088 pads relative to the final coordinate, which may be small after cancellation of large terms at 2168. No derivation ties these errors, integer interval rounding and the Newton error at 2069 to the available slack.

**Counterexample to combining the two separate lemmas.** Use unit weights, $C=(e_1,e_2)$ in three dimensions, $a=(2,0,1)$, box $|x_j|\le1$ and $\lambda=(1,0,1)$. The boxed dual gives $(3-1)^2/2=2$, while the unrestricted minimum is 1. With budget 2.1 the point $(-1,0)$ costs 2 and must survive. Deducting 2 leaves about 0.1 for a projected cost of at least 1, so the combined rule kills the box. This does **not** show that the particular Gram–Schmidt code produces this vector. Exact projection would choose $e_3$. It shows why “any vector” cannot justify the second use.

**Repair.** Certify the full quadratic by rational completion of squares using downward weights, with outward integer intervals. Alternatively stack the normalized weighted dual direction and all projected directions as rows of $U_*$. Bound $\lambda_{\max}(U_*U_*^T)$ from above by an outward absolute row sum. Multiply the available energy by this factor before deducting both certified charges. Bound every dot product by its absolute term sum, including conversion, and retain uncertain points. The same joint-use question applies at 2823–2829 to the endpoint consumer. I did not review that separate cut in full.

### 3. Energy and fast penalty

**Estimated.** The relaxation at 3770 lowers the required log product by $N\log(1+10^{-6})$. The early comparisons at 1105–1127 include that cushion already. The $10^{-11}$ test is not the whole margin. Neither that cushion nor the range expansion at 2600 and 2636 proves that every earlier computation fits. The threshold includes a difference of floating terms at 3700. The constants use transcendental functions, a sign tolerance and clipping at 3622–3632. The prefix uses binary64 accumulation at 1054–1068. No directed bounds carry through to the endpoint powers, logs and final exponential.

**Stress inputs.** With $N=34$, no charges, $M=34$ and zero moments, the bank value is exactly $34\log34$. Set the helper's required value equal to it. A downward rounded constant can make the zero budget negative at 1466 or 1497 and delete the case before any interval padding. In a full search the error would have to consume the relaxation too. This is a boundary test for the helper.

For a fast-tail test take $t=17,n=15,L=15,E=15\cdot 2^{15}\binom{17}{15}$ as an arithmetic input. Then $nE/L=66{,}846{,}720$. A base within one unit of this magnitude can cancel almost completely at 2790. For odd $n$ use the negative base. A residual rounded away from zero can overcharge the early test before the integer moment is set at 2932. An exact subtraction at the integer scale removes that risk. This example is a scale test, not a claim about a feasible $E_1$.

The fast path uses $256\cdot2^{-52}$ (to printed precision), polynomial pads of order $10^{-12}$ and a $1-10^{-9}$ shrink (1687, 1984–1998). These look conservative for many inputs. A proof needs the original row conversion and offset addition, square-root weights, coefficient box, denominator and all coefficient and candidate rounding. For instance, $gb=-1/2+2^{-70}$ with offset $1/2$ can round to a zero sum in 64-bit significand arithmetic. A relative bound on the *sum* at 1763 misses that absolute error. The final pads may cover it. I found no complete bound demonstrating this.

**Repair.** Precompute enclosing bank constants, use exact half-integer offsets, round the constant up and weights down, and use intervals for moments, thresholds and endpoint maxima. For ambiguous early range cuts keep each affected case. For tail rejection take stored projection vectors as dyadic inputs and reevaluate the dual on rational rows, enclosing its denominator from above. Use an integer $S_n$ for the early moment. Retain uncertain candidates at every consumer.

### 4. Slow penalty on a 53-bit long double

**Computer-assisted counterexample.** The slow value of `gam` at 1688 is $256\cdot 2^{-63}$ to printed precision. The denominator constant at 2004 is the same scale. It is below one binary64 unit roundoff. The guards at 578 and 2314 protect other cuts. Neither guards this path. Wider IEEE quad precision makes the literal conservative for ordinary rounding. It does not prove the rest of the computation.

Use a unit-weight row, no active column in that row, $X=1$, $r_b=b$, $r_g=g$, and zero residuals on any other rows. Two further independent columns can be supported on two zero-residual rows. The following reproduces 1774–1779 and 2000–2006 with separate binary64 operations.

```python
from fractions import Fraction as F

b = float.fromhex("0x1.8c38fb36c99c8p+27")
g = float.fromhex("-0x1.8c38fb1bd1e40p+27")
a, h, d = b*b, b*g + g*b, g*g
gam = 256 * 1.0842021724855044e-19
num = abs(a+h+d) - (gam*a + gam*abs(h) + gam*d)
den = a+h+d + 2.7755575615628914e-17*(a+abs(h)+d)
pen = num*num/den*(1-1e-12)
assert F(pen) > (F(b)+F(g))**2
```

The computed penalty is about 0.805058. The exact energy is $12494139437025/17592186044416$, about 0.710210. A 0.75 budget would reject incorrectly. This is a synthetic arithmetic input with no fused operations, not a run of a 53-bit C binary on a grid cell. It does not implicate the fast default.

**Repair.** Use `LDBL_EPSILON` with a derived operation bound for the whole expression, or disable the unsupported decision when `LDBL_MANT_DIG < 64`. Check rounding mode and compiler assumptions as well. Guard the denominator separately. Test both arithmetic paths on cancellation cases.

### 5. Integer limits

**Proven for a restricted input class.** For $t\le17,L\le15$ and a genuine lift, $E_i\le L\binom ti4^i$. The sum of magnitudes for the lift coefficient is bounded by $L$ times a coefficient of $(1+6x+x^2)^t$, hence by $L8^t$. Also $|A_i|\le L\binom{2t}i$ and $|S_i|\le NL^i$. Thus the absolute sum for the base computation including a genuine candidate is at most

$$
(17\cdot8^{17}+34\cdot2^{34})15^{17}<3.78\cdot10^{36}<2^{127}-1 .
$$

This bounds the signed products on such prefixes, independent of whether the more conservative scale test disables them. It does not cover arbitrary inputs or all visited invalid siblings.

**Helper stress input.** At $t=30,L=100000,n=6$, set $E_0=L$ and earlier positive-index coefficients to zero, with a small cap and the prior state marked available. Then $L^6<10^{34}$ and the lift base passes the first gate. Line 1003 attempts $6\binom{60}6L^6>3\cdot10^{38}$ before 1009 can return. This synthetic state is outside the target and would fail the actual mass test. It disproves safety from those guards alone. Signed overflow is undefined even if the function later returns zero.

**Repair.** Use the checked path at 949–988 for every mode or prove bounds on all inputs reaching each operation. Selection currently depends on the cube-pair slice (799, 993). Ensure overflow invalidates descendant state. Keep the earlier guards in the separate tail builder.

## What was checked

These checks address different parts of the implementation.\
None establishes the complete binary decision for every prefix.

- **Computer-assisted — compiled tail.** `analysis/tp-fast/check_tp_fast.py:126–162,229–254` extracts the projection block, calls the C penalty, and compares it with exact fractions of the rows and stored vectors. It uses synthetic inputs and treats the printed square roots as given.
- **Computer-assisted method — lattice.** `analysis/astra/lat_check.py:279–292,340–410,415–450` instruments the C source and uses rational completion of squares. It takes the binary weights, offsets and budget as data. All nine source patterns matched once here. I did not run this grid check.
- **Limited constants.** `analysis/cube-pair/certify_consts_a.py:147–198,254–272` checks a specialized C dump. It does not check the full bank, range conversion and all branch decisions.
- **Numerical model.** `analysis/test_v04_bounds.py:29–86,126–164,182–217,301–353` tests mathematical formulas in Python. It does not execute the C rejection paths. I inspected it and did not run the full file under the local time limit.

### Local reproduction

**Measured.** The successful non-grid run used seed 1 and compared 2,890 values over 12 synthetic instances.\
There were 1,441 positive slow penalties and 1,409 positive fast penalties, with zero exact-comparison violations.

```bash
timeout 9s python3 analysis/tp-fast/check_tp_fast.py --instances 12 --workdir .a6-local --cflags=-O0
```

The initial default optimized attempt exited without a result at the time limit.\
An optimized retry with `-fwhole-program` returned timeout status 124.\
Both remain undecided.

Windows `python` checked the integer estimates, source pattern counts and the binary64 example above.\
No proof-path changes, node runs, grid comparisons or ledger checks were made.\
I did not assess the separate ASTRA moment search, experimental fixed-factor optimization, leaf tests, or upstream case completeness.

### Proposed follow-up

**Defer node work until a checked replay can see every rejection.**\
First wire a dashboard-compatible test build to record early interval losses, individual mask losses, Toeplitz failures, charged and plain bounds, tail and lattice rejections.

For a later bounded run, compare those decisions with the exact or outward checks above for both traces and all modes, including cases with both mask bits and each bit alone.\
Include the synthetic cases as unit tests outside the grid.

Report counts by cause and first discrepancies as the job runs.\
Stop on the first unsupported exclusion, missing record or approved limit.\
Unfinished coverage stays undecided.

No placement or price was queried under the review-only brief.\
Obtain a fresh placement, cost and time proposal before any run.\
Parity alone cannot certify a shared incorrect rejection.
