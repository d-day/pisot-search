# ASTRA | Pruning the trace −2 search at L = 4–7

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

**Recommendation.** Test both possibilities for the cube-root factor as soon as a coefficient is chosen. With four coefficients left, require the same two integers $Q(0)$ and $Q(1)$ to work across multiple energy bounds.

This leaves **72 of 3,974** sampled B1 prefixes that passed a reconstruction of the single-endpoint test. Only **10 of the 72** pass a further necessary test for an isolated central real root within radius ½. Keep all 72 for a complete search.

## What the experiment measured

The target is the ordinary trace −2 unit search through degree 37, $13\le t\le17$. The measurements cover **B1 only**, with $d=2t+3$ and four free coefficients. The separate positive-root certificates below cover all eligible A and B cases in six cells.

| L | Sample | After reference endpoint | Eight tests | Both kernel orders | Joint integers | Pruned vs reference | Also passes a central sign test |
|---|---:|---:|---:|---:|---:|---:|---:|
| 4 | 5,652 | 1,495 | 349 | 126 | 41 | 97.3% | 2 positive |
| 5 | 6,116 | 1,399 | 524 | 67 | 12 | 99.1% | 0 |
| 6 | 6,219 | 560 | 170 | 48 | 12 | 97.9% | 7 negative |
| 7 | 6,306 | 520 | 60 | 19 | 7 | 98.7% | 1 negative |
| **All** | **24,293** | **3,974** | **1,103** | **260** | **72** | **98.2%** | **10** |

Each count is a number of distinct partial polynomials. The 10 are compatible with necessary sign inequalities. They are neither confirmed roots nor completed polynomials. A zero in a sampled row does not close that cell.

- **Reference.** The sampler uses the circle Newton recursion, inequalities at both interval endpoints, Toeplitz and charged kernel bounds, a real tail test when applicable and the endpoint dual. The exact replay then adds the single-endpoint projection at $M=4t$ through $2j-1$ with integer parity, where $j=t-4$.
- **Sampling.** At each level and in each cell, at most 400 baseline parents are retained by reservoir sampling. All their passing children at $j=t-4$ are recorded before reservoir replacement. Seed 731 determines the draw. This does not sample uniformly from the full search or weight by subtree cost.
- **Comparison.** This reconstructs selected mathematics in [enum_q.c at d4c81b5](https://github.com/d-day/pisot-search/blob/d4c81b52794871bc21a5534b891e53e8185136ef/muse-resume/pipeline/enum_q.c). It omits production filters such as derivative interlacing, extra lattice checks, first-level cube forcing and other specialized caps. It does not reproduce the worker's floating margins. The 98.2% measures incremental rejection against this reference, not runtime savings or a production benchmark.
- **Arithmetic.** The sample generation and charge selection use floating point. Recomputing the first eight inequalities from the saved integer prefixes gave the same factor masks on all 24,293 rows. The projections, integer interval decisions and witness replays use integer arithmetic and outward rational bounds. This checks rejection inequalities on this sample, not completeness of the generator.

## How to use the central root

The known degree-38 prime construction has a positive interior root near **0.49600897018**, from the [reciprocal recurrence](https://github.com/d-day/pisot-search/blob/d4c81b52794871bc21a5534b891e53e8185136ef/docs/ASTRA-Round-2.md). I chose ½ as the test radius for that reason. A strongly isolated root at radius 0.55 would require a different radius.

If a single real conjugate lies in $[-1/2,1/2]$, the sign changes on one side of zero. Conjugate pairs contribute positive real factors there. Irreducibility gives simplicity and excludes rational endpoints. The sign condition also allows three real roots on one side, so passing it does not establish isolation.

A positive constant term forces a root somewhere in $(0,1)$ since $P(1)<0$. It gives no bound of ½. For a negative constant term, even that existence argument disappears. Schedule the ten promising prefixes first if looking for an example. Do not discard the other 62 on this basis.

### Six exclusions before choosing coefficients

**Subject to the repository's pole representation**, no eligible unit polynomial in these cells can have **any** positive real conjugate in $(0,1/2]$, even if there is more than one.

| t | L excluded for this positive-root condition | Cases |
|---|---|---|
| 13 | 6, 7 | A0, A1, B0, B1 |
| 14 | 6, 7 | A0, A1, B0, B1 |
| 15 | 7 | A0, A1, B0, B1 |
| 16 | 7 | A0, A1, B0, B1 |

A0 at $(13,5)$ is an additional single-case exclusion. The 25 cases require 100 rational checks, covering both factor choices and both mass ranges. The largest upper bound rounded up is **−0.974016**. None of these statements excludes an unrestricted cell.

## Derivation

### Pole data and the sign implication

Let $P^*(z)=z^dP(1/z)$, $\sigma=P(0)=\pm1$, $D=P^*-\sigma P$ and $H=D/z$. Use $\epsilon=1$ in A and 0 in B, and $\delta$ equal to the final digit of the case. Write $n=2t+\epsilon$, $d=n+\delta+2$. Up to an overall sign,

$$H=(z-1)^\epsilon(z+1)^\delta z^t Q(2+z+z^{-1}),\qquad |\operatorname{lc}(H)|=L.$$

The [pole identities](https://github.com/d-day/pisot-search/blob/d4c81b52794871bc21a5534b891e53e8185136ef/docs/ASTRA-Round-2.md) give simple unit-circle poles $\zeta$, positive residues $r_\zeta=-P^*(\zeta)/(\zeta D'(\zeta))$, $W=\sum r_\zeta$ and $-\sum \zeta=2+L(1+W)/2$. For real $0<|z|<1$,

$$F(z)=2P^*/D-1=2(z-z^{-1})/L+\sum_\zeta r_\zeta P_z(\Re\zeta),\qquad P_z(c)=\frac{1-z^2}{1-2zc+z^2}.$$

Here $F-1=2\sigma P/D$ and $D$ starts with $-Lz$. Put $V_z=1+2(z^{-1}-z)/L$. A sign change relative to zero at $z=1/2$ requires $\sum rP_z\ge V_z$. At $z=-1/2$ it requires $\sum rP_z\le V_z$.

### Why the positive exclusion covers even numbers of roots

Suppose $\alpha=e^{-h}$ is a positive root with $h\ge h_0=\log 2$. Then $P_\alpha(c)=\sinh h/(\cosh h-c)$ and $\sum rP_\alpha=V_h=1+4\sinh h/L$. Define the effective cosine $c(h)=\cosh h-W\sinh h/V_h$. At the root it lies in $[-1,1]$ since the normalized mean is $V_h/W$.

As a function of $u=P_\alpha(c)$, $P_{1/2}(c)$ equals

$$\frac{\sinh h_0\,u}{\sinh h-(\cosh h-\cosh h_0)u}.$$

This is increasing and convex over the range used. For $W\le W_0=(3/5)(1+3/L)^2$, the derivative $c'(h)=\sinh h-W\cosh h/V_h^2$ is nonnegative for all $h\ge h_0$. Jensen's inequality with weights $r/W$ therefore gives

$$\frac1W\sum rP_{1/2}\ge P_{1/2}(c(h))\ge P_{1/2}(c(h_0))=V_{h_0}/W.$$

For $W\ge W_0$ a separate certificate uses only the mass lower bound. This is why a positive root suffices in the six cells. The negative test in the sample still requires a sign change.

### Turn the root constraint into a weighted mass bound

Choose $z=1/2$ and $z\le s<1$, or $z=-1/2$ and $z\le s<0$. Define $A=s/z$, $g(\zeta)=|1-s\zeta|^2/|1-z\zeta|^2$. Then

$$g=A+(1-A)\frac{1-zs}{1-z^2}P_z,\quad \sum rg\le A(W-b_0),\quad b_0=(1-1/A)\frac{1-zs}{1-z^2}V_z.$$

A nonpositive right side excludes the case immediately. Taking $s=z$ recovers the unconditional test. For remaining poles with $m_k=\sum(-\zeta)^k$, the correction $-\sum\log g$ equals $2\sum_{k\ge1}\ell_k m_k$ with $\ell_k=((-s)^k-(-z)^k)/k$.

### Two mutually exclusive factor choices

Set $f=1$ exactly when $Q(1)=0$. Write $R=H/[(z+1)^\delta\Phi_3^f]$, $N=n-2f$, $\omega=e^{2\pi i/3}$, $X=|R(-1)|$, $Y=|R(\omega)|$. The endpoint consumes at least $\delta g(-1)/X$ of the weighted mass. The cube pair consumes at least $2fg(\omega)/(\sqrt3Y)$. The integer resultant and charged logarithm inequality are derived in `kernel.md` with the fourth-root charge set to zero.

For nonnegative $\lambda,\mu$ define

$$a=\delta+\lambda,\quad b=2f+\mu,\quad T=N+(a+b)/2,\quad S=a^2/4+b^2/8,\quad q_k=(a+b\cos(k\pi/3))/2,$$
$$J=N+\delta\lambda+f\mu,\quad U=d+N+\lambda+\mu-J,\quad x=L(W-b_0)/2.$$

The two endpoint corrections add to $E$.

| Site | Removed | Absent |
|---|---|---|
| −1 | $\lambda\log(\lambda/g(-1))$ | $-\lambda\log 2$ |
| Cube pair | $\mu\log(\mu\sqrt3/(2g(\omega)))$ | $-\epsilon\mu\log3/2$ |

Zero multipliers contribute zero. The necessary inequality, using kernel constants $p,v,w_k$ in the appendix, is

$$0\le pT^2-v(N+S)-b^2\log3/16+U\log L+J\log(2Ax/J)+E$$
$$\qquad+\sum_{k=1}^{M-2}\left[-w_k(m_k+q_k)^2+2\ell_k m_k\right]+\mathrm{err}.$$

For the neutral test $\mathrm{err}=0$. Otherwise use $2N\sum_{r\in(|s|,|z|)}r^{M-1}/((M-1)(1-r))$, including both terms. Unknown moments cost at most $\ell_k^2/w_k-2q_k\ell_k$ by completing a square. The replay also adds the maximum linear error from rounding each retained $\ell_k$ using $|m_k|\le N$.

### Whole-cell certificate

For a witness polynomial $\sum_i p_i z^i$ add the nonnegative sum of its squared absolute values at $-\zeta$ over the remaining poles. With $r_k=\sum_i p_i p_{i+k}$ this adds $Nr_0$ and replaces $\ell_k$ by $h_k=\ell_k+r_k$. Complete squares for $k\ge2$.

The first charged moment is $y=2-\delta-f+a/2+b/4+L(1+b_0)/2+x$. For $w=w_1$ use

$$-w(y-h_1/w)^2\le wh^2-2wh(y-h_1/w)$$

with the supplied positive tangent parameter $h$ and keep the term $h_1^2/w-2q_1h_1$. Maximize $J\log(2Ax/J)-2whx$ at $J/(2wh)$, raising this maximizer to $LW_0/2$ if needed in the large-mass neutral case. The resulting upper bounds are negative for every row in `positive.json`. The checker ignores numerical discovery scores.

## Implementation in the B1 search

### 1. Spend one extra running sum per prefix

Write $G(z)=z^tQ(2+z+z^{-1})=\sum A_i z^i$, $A_0=L$, $A_i=A_{2t-i}$. Let $c_k$ be its Newton sums. For B1, $W=2(A_1+L)/L^2-4/L-1$. The charged moment is

$$m_k+q_k=(-1)^kc_k+(1+\lambda)/2+(\mu/2-f)\cos(k\pi/3).$$

Use two bits to remember which factor cases are possible. A negative upper bound kills that bit for every descendant. Only a zero mask can reject a whole prefix. Unknown neutral moments contribute at most zero.

| Factor case | Four $(\lambda,\mu)$ choices at $M=2t$ |
|---|---|
| $Q(1)\ne0$ | $(10,28),(20,0),(16,16),(4,32)$ |
| $Q(1)=0$ | $(12,20),(16,10),(6,24),(24,4)$ |

The existing uncharged and half-charged sums give the quadratic term and the linear term without a cosine. Accumulate only $\sum_{k\le j}w_k(-1)^kc_k\cos(k\pi/3)$ additionally. All remaining terms depend on the first coefficient and depth. The pairs were selected empirically on a smaller sample with seed 119. Repeated shallow prefixes mean this is not a fully independent performance validation.

This stage alone removes **2,871 of 3,974** reference survivors. On the broader sample before the parity projection, it removes **16,073 of 24,293**. These counts overlap.

### 2. Use the unfixed coefficients before enumerating them

Given $A_0,\ldots,A_j$, choose a reference completion $G_0$. For any change $\Delta G$ respecting the prefix,

$$\log(G/G_0)=\Delta G/G_0+O(z^{2j+2}).$$

Thus the Newton sums through $K=2j+1$ are affine in the missing coefficients. For $j<i\le t$, the derivative of $c_k$ in $A_i$ is $-k([z^{k-i}]G_0^{-1}+\mathbf1_{i<t}[z^{k-2t+i}]G_0^{-1})$. Negative indices give zero.

The energy is now quadratic. Eliminate real variables by a Schur complement. With $y=Q(1)$ retained, every necessary bound takes the form $Uy^2+2Vy+C\le0$ with $U>0$ in this local notation. Intersect the integer intervals. Require $y=0$ for the factor case and $|y|\ge1$ otherwise. In the latter case $Y=|y|$, so a lower bound $|y|\ge m$ adds $\mu\log m$ to the cost. Iterate on the positive and negative sides separately. If the iteration limit is reached, retain the unresolved interval.

Use the four pairs above per factor case, then include all pairs in $\{0,4,8,12,16,20,24,28,32,40\}^2$. Test $M=2t$ and $M=4t$. The respective cumulative counts are **600**, **506** and **260**. This intermediate step allows different endpoint values across tests.

### 3. Require common integers at both sites

Keep $X=(-1)^tQ(0)>0$ and $y=Q(1)$. Their linear forms in $(A_{t-1},A_t)$ have rows $(-1)^t(-2,1)$ and $(-1,1)$. The determinant is a unit, so no lattice points are lost in the substitution. Eliminate the other two real variables.

The endpoint consumes at least $p_X/X$, where $p_X=1$ for odd $X$ and 2 for even $X$. Indeed $P(-1)$ is a nonzero integer with the parity of $P(1)$, and in B1 $|P(1)|=|Q(4)|\equiv Q(0)\pmod 2$. Use the single-site quadratic at $M=4t$ to bound the integer interval for $X$. Retain the branch if the interval is too long to scan.

For each $X$ require $WX>p_X$. In the neutral inequality use $R_1=N+f\mu$. Fixing $X$ instead of optimizing it adds the following correction to the upper bound,

$$R_1\log((W-p_X/X)/R_1)-(R_1+\lambda)\log(W/(R_1+\lambda))-\lambda\log(\lambda X).$$

For that same $X$ intersect the intervals in $y$ across both orders and every charge pair. The longer single-endpoint check leaves 153 prefixes. The joint check with eight charge choices leaves 121. The full grid leaves **72**.

### 4. Test the isolated-root hypothesis separately

Use $M=2t$ with $s=0.75,0.85$ for the positive test and $s=-0.30,-0.16,-0.43$ for the negative test. The tilted tests project to $y$ and intersect the surviving factor masks with the joint result. They do not require a common tilted and neutral tail. This relaxation may retain additional prefixes. It cannot justify dropping cases without either sign change.

## Files and replay

Run these from the extracted archive with Python 3.10 or later, assertions enabled. No Python packages are required.

```sh
python check_sample.py
python check_positive.py
python test_tail.py
python compare.py
python joint.py
```

- `check_sample.py` rebuilds integer Newton sums and verifies both mask bits against `sample.json`. Its kernel series uses 4,096 terms, downward rounding and an integral remainder. `check_positive.py` checks all 100 sign witnesses. See `kernel.md` for the kernel derivation.
- `test_tail.py` cross-checks 140 projections by evaluating full Newton recurrences and recovering the quadratic by finite differences. `compare.py` writes `compare.csv` and `survivors.json`. Run `joint.py` afterwards for `joint.csv`. These five output files including `exact.csv` and `positive.csv` reproduced byte for byte in a clean directory.
- `tail.py` and `combined.py` also run individually for the intermediate experiments without the reference parity filter. Those counts should be compared only within their own tables.
- Optional generation in a separate copy uses Node 22. Run `node audit.cjs 400 731` to overwrite `sample.json` and print depth counts. Use `node tune2.cjs 60 119` for the exploratory greedy ranking and `node discover_positive.cjs` to regenerate numerical witnesses. The rational checkers do not rely on discovery scores.

### Deployment limits

`cube-pair.patch` implements **only stage 1** in the ordinary B1 path. It is off by default and depends on the endpoint dual being enabled. `ENUM_Q_CUBE_PAIR=1` counts first hits. Mode 2 activates experimental floating-point cuts. The patch runs before the existing endpoint dual, so raw counter hits can overlap other cuts.

The patch passed `git apply --check` against the pinned source. A C compiler was unavailable here. The patch has not been compiled, timed or certified for production pruning. The full algorithm is implemented in the Python replay. No repository, worker or scheduler settings were changed.

**Next engineering step.** Start in counter mode on identical production shards. Compare actual survivor sets, node counts by depth and CPU time. Recheck borderline scores with conservative arithmetic and preserve each surviving factor case independently. Benchmark the two-order projection only on prefixes that survive the cheaper tests.
