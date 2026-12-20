# ASTRA • Excluding a branch from its first coefficient

**Scope** — ordinary trace −2, Case B with δ = 1, against d-day/pisot-search at c44ad14346f9d15e107aa330344c92c896a9d182. This note uses the energy majorant and residue product inequality in muse-resume/pipeline/enum_q.c. It does not establish degree minimality or a new global L cap.

The endpoint at −1 has two effects. A large endpoint value permits a small residue there, but it also uses more of the available logarithmic energy. Charging both effects together lets us eliminate the endpoint value before we know the polynomial.

## Results

For all 24 pairs $12\le t\le17,\ 4\le L\le7$, the standalone baseline retained 987 first coefficients. A single kernel rejected **279 (28.3%)**. Each exclusion has a rational upper certificate conditional on the two existing inequalities. The largest upper bound is −0.096824.

At $t=17,L=7$ this eliminates $A_1=33$ and $76\ldots89$, equivalently $E_1=205$ and $149\ldots162$. For $A_1=33$ the choice $\lambda=6$ gives an upper bound of −3.998794. All 16 remaining coefficients are free at that point.

At depth two the single kernel rejected 24,239 of 51,716 baseline prefixes. Of these, 9,305 already had an excluded parent. The additional 14,934 cuts apply to 42,411 surviving children. These deeper counts use floating point. The full kernel bank rejected 24,623, so the cheapest kernel captured 98.4% of that count.

### Three-level runs with pruning enabled

| t, L | Depth-three survivors before → after | Median ms before → after | Ratio |
|---|---:|---:|---:|
| 12, 4 | 19,858 → 8,321 | 116.01 → 59.14 | 1.96× |
| 14, 5 | 54,128 → 23,582 | 325.67 → 157.64 | 2.07× |
| 17, 7 | 209,405 → 90,673 | 1,393.91 → 755.72 | 1.84× |

These are complete three-level traversals of the standalone JavaScript model, with one warmup and five measured runs per mode in alternating order. They omit the C engine's derivative interlacing, supplied ceilings and shards, other arithmetic sieves and ASTRA residue grid. Some rejected prefixes may already be absent from production. No C speedup has been measured.

## Derivation

Write $N=2t$, $d=N+3$, $H(x)=x^t Q(2+x+x^{-1})$, $A_j=[x^j]H$, $A_0=L$ and $c_k$ for the power sums of its unit roots. Put $m=|Q(0)|$, $F=2(A_1+L)/L^2-4/L-1$ and let $\Delta$ denote the squared absolute Vandermonde of those N roots.

The endpoint residue is at least $1/m$. The whole-polynomial AM–GM condition requires $Fm>1$ and

$$0\le \log\Delta+\log(m/L)+(2N+3)\log L+N\log((F-1/m)/N).$$

For any $a\ge1$ add one charge $a/2$ at −1. Its interaction with the N roots contributes $a\log(m/L)$ because $|H(-1)|=m$. In the repo's CK notation, $v=K_M(0)$, $p=\kappa_0$, $w_k=-\kappa_k\ge0$. Dropping unknown nonpositive terms gives

$$\log\Delta+a\log(m/L)\le U_n(a)=p(N+a/2)^2-(N+a^2/4)v-\sum_{k=1}^n w_k(c_k+(-1)^k a/2)^2.$$

Here $w_k$ is the weight, while the scripts store its square root. Put $a=1+\lambda$. The terms still involving m are bounded above by

$$\sup_{m>1/F}\big[-\lambda\log(m/L)+N\log(1-1/(Fm))\big]
=\lambda\log\frac{LF\lambda}{N+\lambda}+N\log\frac{N}{N+\lambda}=J(\lambda).$$

Substitute $x=1/(Fm)$ and maximize $\lambda\log x+N\log(1-x)$ at $x=\lambda/(N+\lambda)$. Use $J(0)=0$ by continuity. Relaxing m to real values preserves necessity.

**Reject the entire prefix** if any tested $\lambda\ge0$ gives

$$U_n(1+\lambda)+(2N+3)\log L+N\log(F/N)+J(\lambda)<0.$$

For fixed first coefficient and a fixed parent, this is a concave quadratic in the next moment. Its nonnegative interval can also be intersected with the next coefficient range before iteration. The patch tests individual prefixes.

### Constant work per tested charge

For $M=N$, the existing uncharged and half-charged sums suffice. Since $v=p-\sum w_k$,

$$U_n(1+\lambda)=U_n(1)+\lambda[U_n(1)-U_n(0)]+\lambda(1+\lambda)\sum_{k>n}w_k/4.$$

Precompute the last term and J per first coefficient and depth. The pilot checked 14,027,541 evaluations against direct expansion. Maximum absolute difference was $8.11\cdot10^{-13}$ or less. This agreement does not certify floating-point rounding.

## Rational first-level check

For $M=N$, $p=(v+\log N)/N$, $w_1=1-2/N$, and

$$v=1-\log N+h,\qquad h=\sum_{j\ge1}\frac1{j(N^2j^2-1)}\in[0,2/(N^2-1)].$$

To see this, subtract $\sum_{s=1}^{N-1}\log|1-e^{2\pi i s/N}|=\log N$ from the same sum weighted by $\cos(2\pi s/N)$. Expand the log in its cosine series, taking finite partial sums before summing over s. The factor cosine minus one cancels the zero site.

Orthogonality leaves the initial $-N/2$ and the groups $1/j-(N/2)[1/(jN-1)+1/(jN+1)]$. Group boundaries cost a vanishing remainder. The displayed bound follows from $\sum j^{-3}<2$ and the kernel definition $v=1-N/2-G_1$.

Thus at depth one the score equals

$$b(1+h)+a^2\log(N)/4-(1-2/N)(A_1/L+a/2)^2+(2N+3)\log L+N\log F+J(\lambda),$$

where $b=a-a^2(N-1)/(4N)$. Use the upper endpoint for h only when $b>0$. The Python checker uses fractions, range reduction to [1,2], and 15 terms of the atanh log series with geometric remainder. It rounds each final upper bound upward in millionths.

## Reproduction and limits

- Run **python certify.py** beside first.csv and sample.csv. It regenerates certificates.csv with the selected charge and upper bound for every listed prefix. Run with assertions enabled.
- Run **node prefix.cjs 300 619** for the sample table. It generates integer coefficients from the Newton recurrence, applies Newton inequalities at both endpoints, the CK bank, a Toeplitz bound and a real tail projection when available. Depths one and two have no sampled parents. From depth three, parents come from a reservoir of at most 300 baseline survivors per level and pair. Rates at those depths are descriptive. The tz column tests a separate Toeplitz charge relaxation. The ancestor and fresh columns track the full CK bank, freshSingle tracks the single kernel.
- Run **node timing.cjs** for the three-level comparison. Node 22.24.0 was used. Counts refer to prefixes and may include prefixes with no real-rooted completion.
- **endpoint-dual.patch** applies to the pinned source with git apply. It passed git apply --check. No C compiler was available, so compilation and production replay remain open. Default off. Set ENUM_Q_ENDPOINT_DUAL=1 for counters only, or 2 for experimental pruning. Counters precede several later sieves. Compare end-to-end runs and final output sets before interpreting them.
- The patch is limited to ordinary B1, trace −2, M=N. It does not use the even-m parity bonus. Keep it out of proof runs until numerical errors are bounded. The first-level rational list provides a separate auditable route for those 279 cuts.
