# A.10 review of the low-degree L caps

**TL;DR — Approve the replacement certificates.**\
All 81 inequalities pass independently.\
They cover all 546 eligible skips from `CLAIMED` across 40 branches for trace −2 Pisot units with `t = 2..11`.

> [!IMPORTANT]
> The certificates justify the worker's existing skips.\
> The original cap argument remains unverified.\
> This review makes no change to what the worker skips.

Reviewed `5bfccde8764fdf2aa24d2ac958ad9eedf05fd9de` on `origin/main`.\
I derived the bound and ran [my checker](../../analysis/astra/review_a10.py) before reading [the existing checker](../../analysis/astra/caps_check.py) or prior reviews.

## Terms and evidence

The scope is the unit case of the search, where the constant coefficient is 1 or −1.

- **Branch** means a choice of case, half-degree `t` and bit `delta`. A worker cell also specifies the integer `L`.
- **Witness** means one row of [integer parameters](../../analysis/astra/caps_low_witnesses.json) for a factor pattern within a branch.
- **Mass** means a positive number attached to a root by the rational function below.
- **Moment** means a sum of powers of reflected roots. The kernel is a polynomial that bounds the log of a distance from above.

**Proven below.** The unit identities, simple roots, factor alternatives, integer bounds, kernel estimates and decreasing tail follow from the stated assumptions.\
This rederives the [A.1 inequality family](../ASTRA-branches.md) for the required range.

**Computer-assisted** checks with exact rational bounds certify 81 signs and slopes.\
The checker reads the worker tables and compares the thresholds.\
I checked the meaning of those tables and the loop conditions in the source.

**Measured** timings and the optimiser's floating-point scores carry no proof weight.\
The replay ignores `z` and `slope` in the input.\
It needs neither numerical kernel samples nor a search ledger.

## Which cells the worker skips

The worker keeps the old table in both `claimed` and `certified` modes.\
Only the justification changes.

[`worker.py` lines 859–908](../../muse-resume/pipeline/worker.py) select the first degree limit at least as large as the polynomial degree.\
The other three static exclusion tables start above `t = 11`.

[Lines 975–1002](../../muse-resume/pipeline/worker.py) try all four case and bit combinations.\
The cap test is strictly `L > l_cap(...)`.\
[`q_search.py` lines 227–252](../../muse-resume/pipeline/q_search.py) give the ceiling, degree and reconstruction.

Write $\epsilon=1$ for A and $0$ for B.\
The JSON field `d` is $\delta$, while `n` includes the A endpoint.

$$
n=2t+\epsilon,\qquad D=n+\delta+2,\qquad
L_{\rm first}=\mathrm{cap}+1.
$$

With the default degree limit 37 all these degrees qualify.\
Requiring a positive ceiling and limiting `L` to 60 gives the last eligible integer.

$$
L_{\rm last}=\min(60,4t+2\delta-5-2\epsilon).
$$

Summing the nonnegative interval lengths gives 546 before sharding, explicit selection, live exclusions or completed work.\
At `t = 1` the largest possible last integer is 1, so no cell qualifies.

Each table row gives the largest certified start over all its factor patterns and the first integer above the cap.\
Both endpoints are inclusive.\
Every start is strictly earlier, including in branches where the eligible skip interval is empty.

| Branch | Start | First skip |
|---|---:|---:|
| `A2.0` PASS | 3 | 7 |
| `A2.1` PASS | 2 | 7 |
| `B2.0` PASS | 2 | 10 |
| `B2.1` PASS | 2 | 10 |
| `A3.0` PASS | 4 | 7 |
| `A3.1` PASS | 2 | 7 |
| `B3.0` PASS | 3 | 10 |
| `B3.1` PASS | 2 | 10 |
| `A4.0` PASS | 4 | 7 |
| `A4.1` PASS | 2 | 7 |
| `B4.0` PASS | 3 | 10 |
| `B4.1` PASS | 2 | 10 |
| `A5.0` PASS | 4 | 7 |
| `A5.1` PASS | 2 | 7 |
| `B5.0` PASS | 4 | 10 |
| `B5.1` PASS | 2 | 10 |
| `A6.0` PASS | 4 | 7 |
| `A6.1` PASS | 3 | 7 |
| `B6.0` PASS | 4 | 10 |
| `B6.1` PASS | 3 | 10 |
| `A7.0` PASS | 4 | 7 |
| `A7.1` PASS | 3 | 7 |
| `B7.0` PASS | 4 | 10 |
| `B7.1` PASS | 4 | 10 |
| `A8.0` PASS | 4 | 7 |
| `A8.1` PASS | 5 | 7 |
| `B8.0` PASS | 4 | 10 |
| `B8.1` PASS | 5 | 10 |
| `A9.0` PASS | 6 | 7 |
| `A9.1` PASS | 6 | 7 |
| `B9.0` PASS | 6 | 10 |
| `B9.1` PASS | 6 | 10 |
| `A10.0` PASS | 7 | 10 |
| `A10.1` PASS | 7 | 10 |
| `B10.0` PASS | 7 | 10 |
| `B10.1` PASS | 7 | 11 |
| `A11.0` PASS | 8 | 10 |
| `A11.1` PASS | 7 | 10 |
| `B11.0` PASS | 8 | 11 |
| `B11.1` PASS | 8 | 11 |

The 40 branches require both cube-root alternatives.\
Only `B3.0` subdivides the absent alternative, giving 79 ordinary records and two split records.\
The checker requires the complete set with no duplicates and prints the one-based record numbers.

The least negative upper bound occurs at record 48, `A7.1`.\
The largest slope occurs at record 18, `B4.0`.\
Rounding both upward gives

$$
\max Z_{\rm bound}\le -0.060466,\qquad
\max Z'_{\rm bound}\le -0.043279.
$$

## From a unit to positive masses

The first step explains why a hypothetical solution supplies all the roots and positive numbers needed by the inequality.

Let $P$ be the monic irreducible integer polynomial of a Pisot unit of degree $D$ and trace $-2$. Thus the next coefficient is 2, one root exceeds 1, and all other roots have modulus less than 1.

Put $s=P(0)$, equal to $+1$ in A and $-1$ in B. These are the signs in [`stage1.py` line 42](../../muse-resume/pipeline/stage1.py). In the worker's positive-$L$ cell the definitions are

$$
P^*(z)=z^DP(1/z),\qquad
L=sP'(0)-2,\qquad zH=P^*-sP.
$$

$$
H=s(z-1)^\epsilon(z+1)^\delta z^t Q(2+z+z^{-1}).
$$

Here $Q$ has integer coefficients, degree $t$ and leading coefficient $L$. In particular $H(0)=-L$ and the leading coefficient of $H$ is $sL$. Only cells with $L\ge2$ are in question.

On the unit circle $J=P^*/(sP)$ has modulus one. Its winding number is $1-(D-1)=2-D$ by counting interior roots of numerator and denominator. The equation $J=1$ has at most $D-2$ distinct solutions there since $H$ has that degree.

A continuous argument changing by $-2\pi(D-2)$ crosses at least $D-2$ successive multiples of $2\pi$ starting away from a crossing. Thus all roots are on the circle, simple, and every crossing is downward.

Set $G=1/(1-J)$. At each root $\zeta$ of $H$, the angular derivative of the argument of $J$ is $\zeta J'(\zeta)<0$. The residue of $G$ divided by $\zeta$ is therefore

$$
r_\zeta=-1/(\zeta J'(\zeta))=|P(\zeta)|/|H'(\zeta)|>0,\qquad F=\sum r_\zeta.
$$

The poles at zero and infinity give the following partial fractions, with $C$ read from polynomial division at infinity.

$$
G(z)=-z/L+C+1/(Lz)+\sum_\zeta r_\zeta\zeta/(z-\zeta),
\qquad C=(-\sum\zeta-2)/L.
$$

Since $G(z)+G(1/z)=1$, comparing constant terms gives $2C-F=1$. Hence the first reflected moment over all roots is

$$
-\sum\zeta=2+L/2+x,\qquad x=LF/2>0.
$$

## Integer bounds for each factor pattern

Separating special roots lets the proof use integer evaluations even when one of those evaluations would vanish.

Write $\omega=e^{2\pi i/3}$. Remove the factor at $-1$ and the primitive cube pair if present. Only in the split, also remove the fourth pair if present.

Simplicity and real coefficients make these alternatives exhaustive. Outside the split take $g=\nu=0$ and omit every fourth-site evaluation, even if $i$ is a remaining root.

$$
H=(z+1)^\delta\Phi_3^f\Phi_4^g R,\qquad
N=\deg R=n-2f-2g.
$$

Here $\Phi_3=z^2+z+1$ and $\Phi_4=z^2+1$. The factors are monic, so $R$ is integral. Let $X,Y,Z$ be the absolute values of $R$ at $-1,\omega,i$ respectively, and let $\Delta$ be the product of distances over ordered distinct roots of $R$.

The resultant of $R$ and $P$ is a nonzero integer because $P$ has no unit-circle root. Its product formula gives the first inequality. Factoring the derivative at each remaining root gives the second identity.

$$
\prod_{R(\zeta)=0}|P(\zeta)|\ge L^{-D},
\quad
\prod_{R(\zeta)=0}|H'(\zeta)|
=L^N\Delta(X/L)^\delta(Y/L)^{2f}(Z/L)^{2g}.
$$

The table gives lower bounds on total removed mass when present and on the evaluation when absent.

| Site | Present | Absent |
|---|---:|---:|
| $-1$ | $1/(2^gX)$ | $X\ge 2^{1-g}$ |
| Cube pair | $2/(\sqrt3Y)$ | $Y\ge 3^{\epsilon/2}$ |
| Fourth pair | $1/Z$ | $Z\ge 2$ |

For present sites the numerator has modulus at least one, by integrality at $-1$ and positive integer squared norm at $\omega,i$. The derivative magnitudes for the two pairs are $\sqrt3,2$.

The cube factor at $-1$ has value one, the fourth factor gives two, and at $\omega$ the other factors have modulus one. The fourth split has $\epsilon=\delta=f=0$.

For absent $-1$, case A supplies the factor $z-1$ and even B gives $|H(-1)|=2|P(-1)|$. Removing the fourth pair can divide this by two.

At an absent cube pair the A factor contributes $\sqrt3$ and the remaining nonzero norm is at least one. At an absent fourth pair in the split, $Z=|Q(2)|$ is nonzero and even since $Q(2)\equiv Q(0)\pmod2$ and $|Q(0)|=2|P(-1)|$.

## Combining the masses

The next inequality separates the root distances from the unknown total mass.

Choose nonnegative weights $\lambda,\mu,\nu$ and put

$$
a=\delta+\lambda,\quad b=2f+\mu,\quad c=2g+\nu,
\qquad E=\log\Delta+a\log(X/L)+b\log(Y/L)+c\log(Z/L).
$$

For a present site write its mass floor as $\alpha_i/X_i$ using the table. The product bound for the remaining masses gives a necessary nonnegative expression by adding $(D+N)\log L$ and the sum of their log masses to $E$, then adding each excess weight times $\log(L/X_i)$.

For present sites substitute $L/X_i=L(\alpha_i/X_i)/\alpha_i$. The $N$ remaining masses and the present floors have sum at most $F$.

The weighted arithmetic–geometric mean inequality bounds their weighted log sum by assigning each remaining mass $F/J_0$ and each floor $F l_i/J_0$, where $l_i$ is its excess weight. For absent sites use the evaluation floors directly. With $b_i$ the absent lower bounds this gives

$$
J_0=N+\delta\lambda+f\mu+g\nu,\qquad
U=D+\sum_{\rm absent}l_i,
$$

$$
A_0=\sum_{\rm present}l_i\log(l_i/\alpha_i)
-\sum_{\rm absent}l_i\log b_i,
$$

$$
0\le E+U\log L+J_0\log(2x/J_0)+A_0.
$$

## Bounding the distances

This is the analytic part of A.1.\
It needs a bound at every angle, including angles between sample points.

Interpolate $\frac12\log(2-2u)$ at $u=\cos(2\pi j/M)$ for $1\le j<M$, counting coincident nodes twice by matching derivatives. The node $-1$ occurs once for even $M$. The polynomial has degree at most $M-2$.

The Hermite remainder is nonpositive because every positive-order derivative is negative and the node product is squares times possibly $u+1$. Thus with $u=\cos\theta$ the polynomial majorizes the log distance.

$$
K(\theta)=p-\sum_{k=1}^{M-2}w_k\cos(k\theta),
\qquad v=K(0),\qquad Mp=v+\log M.
$$

The last identity follows by averaging on the grid, since the product of the nonzero distances from 1 is $M$. To derive the weights, let $C_k$ be the grid average of $K(\theta)\cos(k\theta)$ and take $w_{M-1}=0$. Orthogonality gives $-2C_k=w_k+w_{M-k}$ for $1\le k<M$, including the midpoint. Matching angular derivatives gives

$$
k w_k-(M-k)w_{M-k}=1-2k/M.
$$

Indeed twice the grid average of $K'(\theta)\sin(k\theta)$ uses $\cot(\theta/2)\sin(k\theta)$ off zero. This equals $1+\cos(k\theta)+2\sum_{j=1}^{k-1}\cos(j\theta)$, whose omitted value at zero is $2k$. In particular $w_1=1-2/M$.

For $j=\min(k,M-k)$ expand the log distance in the average $C_0-C_k$. The zero term cancels. The series follows by taking real parts of $-\sum_{m\ge1}r^m e^{im\theta}/m$ as $r$ tends to 1 from below.

Equivalently use ordinary partial sums, which converge at each nonzero grid point by Dirichlet's test. Frequencies $iM$ contribute $-1/(iM)$ and $iM\pm j$ contribute $1/(2(iM\pm j))$ each, counting both at a coincidence. Incomplete end groups vanish in the limit. Thus

$$
H_j=\sum_{i\ge1}\frac{j^2}{i(M^2i^2-j^2)},\qquad
C_0-C_k=\frac1{2j}+\frac{H_j}{M}.
$$

Solving the two grid identities, first at $k=1$, gives

$$
Mp=1+H_1,\qquad
w_k=\max(0,1/k-2/M)+\frac{2(M-k)}{M^2}(H_j-H_1).
$$

The difference has nonnegative summands and is positive for $j>1$. The replay retains 12 terms.

The integral test gives $\sum i^{-3}\le3/2$, so $0\le H_1\le 3/[2(M^2-1)]$. Both the original checker's numerator 2 and my looser numerator 3 safely bound it.

## Eliminating unknown moments

The final bound uses only the witness integers and the proposed starting value of `L`.

Reflect the remaining roots to $-\zeta$ with unit weights. Add weight $a/2$ at 1, $b/4$ at each reflected cube site and $c/4$ at each fourth site. Define

$$
T=N+(a+b+c)/2,\quad W=N+a^2/4+(b^2+c^2)/8,
$$

$$
m_k=\sum_{R(\zeta)=0}(-\zeta)^k,\qquad
2q_k=a+b\cos(k\pi/3)+c\cos(k\pi/2).
$$

Conjugation makes the moments real. Sum the majorant over ordered pairs, subtract the diagonal $vW$ and subtract the actual interaction $I$ between added sites.

The two within-pair distances are $\sqrt3,2$ and the endpoint-to-fourth distances are $\sqrt2$. The remaining cross-products are one. Hence

$$
I=(b^2/16)\log 3+(ac/4+c^2/8)\log 2,
$$

$$
E\le (T^2/M-W)(1+H_1)+W\log M-I
-\sum_{k=1}^{M-2}w_k(m_k+q_k)^2.
$$

Decode `h` and `v` in millionths. The first two vector entries give $\lambda,\mu$, the next gives $\nu$ only for `g4` rows, and the remaining $M-1$ give coefficients $p_i$. Write $\rho_k=\sum_i p_i p_{i+k}$ over valid indices. Adding the sum of squared moduli of this polynomial over the reflected remaining roots adds

$$
N\rho_0+2\sum_{k=1}^{M-2}\rho_k m_k\ge0.
$$

For $k\ge2$ completing the square bounds each combined term by $\rho_k^2/w_k-2q_k\rho_k$. Replacing the positive denominator by a lower bound is safe. For $k=1$ write $w=w_1$, $\beta=wh>0$. Removing the endpoint and pairs gives

$$
y=m_1+q_1=2-\delta-f+a/2+b/4+L/2+x.
$$

$$
-wy^2+2\rho_1m_1
\le(\beta+\rho_1)^2/w-2\beta y-2q_1\rho_1.
$$

The difference is a square divided by $w$. Maximizing $J_0\log(2x/J_0)-2\beta x$ over $x>0$ at $x=J_0/(2\beta)$ gives $-J_0(1+\log\beta)$. The only remaining dependence on $L$ is

$$
U\log L-\beta L,\qquad U>0.
$$

A strictly negative upper bound at $L_0$ contradicts the necessary inequality there. If $U/L_0-\beta\le0$, the derivative stays nonpositive for all larger $L$. This proves exclusion **including** $L_0$, with no assumed upper limit on $L$.

## Replay and limitations

Run the independent check from the repository root with standard Python.\
It prints each branch and fails on a missing pattern, invalid weight, failed sign or uncovered threshold.

```powershell
python analysis/astra/review_a10.py
```

The replay uses `Fraction` throughout. For each positive log argument, factor out an integer power of 2, leaving $1\le u\le2$.

With $z=(u-1)/(u+1)$ sum $2z^k/k$ for odd $k$ through 25. The positive remainder is at most $2z^{27}/(27(1-z^2))$. Use the same series for $\log 2$, reversing endpoints for negative multipliers.

The existing `python3 analysis/astra/caps_check.py low` also passed under WSL.\
Its ten-term weight bounds and interval logs give different numerical margins but the same starts.

### Findings in order of severity

No finding invalidates a shipped witness.\
The following risks concern future checks or broader claims.

1. **Medium — disabled checks.** [`caps_check.py` lines 119–134](../../analysis/astra/caps_check.py) and [line 167](../../analysis/astra/caps_check.py) use `assert` for proof conditions.\
   Under `python -O` a missing pattern or failed sign can still yield a success message.\
   Replace proof assertions with explicit exceptions or refuse optimized execution.

2. **Low — unchecked fourth weight.** [Lines 93–103](../../analysis/astra/caps_check.py) and [119–124](../../analysis/astra/caps_check.py) permit a negative $\nu$ when `g4 = 0`.\
   The absent-site substitution then reverses direction.\
   Require a positive split weight, or handle zero explicitly and reject negative values.

   I reproduced acceptance in memory with one-based rows 1, 10 and 2 at `L = 3` for `B2.0`.\
   Set row 10's `n` to 4 and give row 1 `g4 = 0` with `-1` inserted as its third vector entry.\
   [The split weights at lines 245 and 284](../../analysis/astra/caps_low_witnesses.json) are `57504916` and `304267250` before scaling.

3. **Scope — live overrides.** [`worker.py` lines 962–964](../../muse-resume/pipeline/worker.py) and [line 996](../../muse-resume/pipeline/worker.py) also accept explicit live exclusions.\
   For example, an external `A9.0.5` key would skip a cell below the certified start of 6.\
   Require separate evidence for any such key before attributing all runtime skips to this proof.

The [worker header at line 12](../../muse-resume/pipeline/worker.py) still credits the older LP argument.\
A documentation update should distinguish that history from the verified replacement.

This review does not certify actual run history, the remaining search, nonunits, other traces, larger branches or the original LP.\
No jobs, proof settings or witness files changed.
