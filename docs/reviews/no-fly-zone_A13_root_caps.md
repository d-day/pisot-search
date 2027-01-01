# Independent review of the 15 root caps

I found no gap that would lose a trace −2 Pisot unit in any of the 15 cells.  
I independently checked all 140 witnesses and matched every covered coefficient to the worker's additional exclusions.  
The written derivation needs sign and notation corrections, and the checker needs Python assertions enabled.

Reviewed by `ASTRA` on 2026-12-26 at `8b2638c4` for item `A.13`.  
`Fable` supplied the resultant identity and pair reduction within the `ASTRA` energy framework.

## 1. Roots, masses, and coefficient conventions — proven

The mass formula gives a strict lower limit on the first coefficient.  
I checked the setup directly against `analysis/root_caps/DERIVATION.md:16–36`, `analysis/astra/planted_check.py:94–118`, `muse-resume/pipeline/q_search.py:50–75,110–125` and `muse-resume/pipeline/enum_q.c:2329–2332`.

Let $P$ be the monic minimal polynomial of degree $d>2$, with constant $s=\pm1$, trace $-2$, outside root $\theta>1$ and other roots strictly inside. Put

$$P^*(z)=z^dP(1/z),\qquad D=P^*-sP,\qquad f=sP/P^*.$$

No two roots are reciprocal. Indeed a common root of $P$ and $P^*$ would make them proportional by irreducibility, contradicting the root counts. On the circle $f$ has modulus one and winding number $d-2$, since $P$ has $d-1$ zeros inside and $P^*$ has one.

Hence $f=1$ at least $d-2$ distinct times on the circle.  
Since $D$ vanishes at zero and has degree at most $d-1$, these are all its other zeros, all simple, and every crossing has positive angular derivative.

On $(0,1/\theta)$ the function starts at one, tends to positive infinity and never returns to one, so $L=f'(0)=-D'(0)>0$.

The point $1$ occurs exactly for $s=1$ (case `A`, $e=1$). The point $-1$ occurs exactly for $(-1)^d=s$ ($\delta=1$). Pairing all other roots with their inverses gives

$$D=s z(z-1)^e(z+1)^\delta H_0,\quad d=2t+e+\delta+2,\quad H_0=z^tQ(2+z+1/z).$$

Here $H_0$ is reciprocal of degree $2t$ with coefficient $A_n$ at $z^{2t-n}$, $A_0=L$. By successively removing the outer coefficients using $z^t(2+z+1/z)^j$, $Q$ is integral of degree $t$ with leading coefficient $L$. Its distinct roots $y_i=2+2\cos\theta_i$ are strictly in $(0,4)$.

At a circle root $\zeta$, the angular derivative is $\zeta f'(\zeta)>0$. Thus the residue of $P^*/(zD)$ is $-1/(\zeta f'(\zeta))=-r_\zeta$, with $r_\zeta=|P^*(\zeta)|/|(D/z)'(\zeta)|$. Write $c=A_1/L+\delta-e$.

At zero $D=-Lz(1+cz+\cdots)$, so the residue there is $(c-2)/L$. At infinity $D=sLz^{d-1}(1+c/z+\cdots)$ and the coefficient of $z^{d-1}$ in $P^*$ is $s(L+2)$, so the coefficient of $1/z$ in the quotient is $(L+2-c)/L$. Summing finite residues gives

$$F=\sum r_\zeta=2(c-2)/L-1>0.$$

The second descending coefficient of $Q$ is $-E_1=-L\sum y_i$. Expansion of $H_0$ gives

$$E_1=2tL-A_1,\qquad \texttt{a1}=A_1+\delta L.$$

The pipeline's `a1` includes multiplication by $(1+z)^\delta$. Its formula gives exactly the same $F$. Integrality and strict positivity of $F,E_1$ imply

$$L(2+e-\delta)+\lfloor L^2/2\rfloor+1\le A_1\le 2tL-1.$$

## 2. Resultant and stripped sites — proven

The resultant supplies a lower bound on the product of the numerators in the masses.  
See `analysis/root_caps/DERIVATION.md:38–107` and `analysis/root_caps/certify.py:222–277,301–351`.

Use $\operatorname{Res}(U,V)=\operatorname{lc}(U)^{\deg V}\prod_{U(\alpha)=0}V(\alpha)$. Since $P^*=\prod(1-\alpha_i z)$, the diagonal factors in the resultant of $P,P^*$ have product $(-1)^dP(1)P(-1)$. The off-diagonal product is the square of the nonzero symmetric integer

$$n=\prod_{i<j}(1-\alpha_i\alpha_j).$$

Evaluating $D$ at the roots of $P^*$ gives $-sP$ there.  
The change of degree from $d$ to $d-1$ costs only a factor of modulus one since the leading coefficient of $P^*$ is $s$.

Removing $s z$ costs nothing in absolute value, and removing the endpoint factors divides by their respective endpoint magnitudes, proving

$$|\operatorname{Res}(H_0,P^*)|=|P(1)|^{1-e}|P(-1)|^{1-\delta}n^2.$$

At an absent endpoint $D$ has magnitude twice that of $P$. Therefore the multiplier of $n^2$ in cases `B0`, `B1`, `A0`, `A1` respectively is

$$|Q(0)Q(4)|/4,\qquad |Q(4)|,\qquad |Q(0)|,\qquad 1.$$

Let $J$ be the subset of $\{1,2,3\}$ where $Q$ vanishes. Its eight possibilities have bits $1,2,4$. Divide out every present factor once, obtaining

$$U=Q/\prod_{j\in J}(y-j),\qquad R=H_0/\prod_{j\in J}(z^2+(2-j)z+1),\qquad N=2t-2|J|.$$

At site $j$, $X_j=|U(j)|=|R(\beta_j)|$ is a positive integer by simplicity. With both 1 and 3 present their quadratic factors are distinct, and each contributes distance factor 2 at the other site. In particular when only those two vanish, $X_1=|Q'(1)|/2$ and $X_3=|Q'(3)|/2$.

Each discarded quadratic divides the resultant by $\nu_j^2=|P^*(\beta_j)|^2$, a positive integer norm. Also $|Q(0)|=\kappa_0 X_0$ and $|Q(4)|=\kappa_4 X_4$, with $\kappa_0=\prod_{j\in J}j$ and $\kappa_4=\prod_{j\in J}(4-j)$. Modular evaluation of $U$ links the parities within $\{0,2,4\}$ and within $\{1,3\}$.

In `B0`, $Q(0)$ is even, forcing $X_0$ even unless 2 was removed. In `B1` and `A0` the other endpoint determines the parity of the pole numerator through $P(1)\equiv P(-1)$ and $Q(0)\equiv Q(4)$ modulo two. An even numerator has magnitude at least two.

## 3. Energy and upper bound — proven

The key step is to omit conjugate pairs before applying the pointwise majorant.  
See `analysis/root_caps/DERIVATION.md:109–181` and `analysis/root_caps/certify.py:280–437`.

There are at least 22 remaining roots, each of positive mass. With $B$ the monic product of the removed factors including endpoints, the remaining mass $y$ equals $F$ minus the pole contributions $r_j\pi_j/(|B'(\beta_j)|X_j)$, where $r_j$ counts the removed points at that site. For $\tau>0$, summing $\tau r-1-\log(\tau r)\ge0$ gives

$$0\le \tau y-N(1+\log\tau)-\sum_{\zeta:R(\zeta)=0}\log r_\zeta.$$

The numerator product on $R$ is $|\operatorname{Res}(R,P^*)|/L^d$. The derivative product is $L^N\Delta\prod_j(X_j/L)^{r_j}$ with $\Delta$ the ordered product of root distances. This proves equation (2), including $d+N$.

Give each root unit weight and split each nonnegative site charge evenly. In the variable $w=-z$, conjugation cancels sine moments. Summing the kernel over all ordered pairs gives $pT^2-\sum w_k(m_k+s_k)^2$, from which the diagonal subtracts $v(N+S)$.

The logarithmic sum over distinct points is $\log\Delta+2\sum q_j\log(X_j/L)+\mathcal I(q)$. The site term follows from the products of distances between two orbits and within each two-point orbit,

$$\mathcal I(q)=\sum_{i<j}q_iq_j\log(j-i)+\tfrac14\sum_{j=1}^3q_j^2\log(j(4-j)).$$

For `disc` omit precisely the $N$ ordered root-to-conjugate pairs. Their distance product is

$$\prod_\zeta|\zeta-\bar\zeta|=\prod_\zeta|\zeta^2-1|=|R(1)R(-1)|/L^2=X_0X_4/L^2.$$

On the right remove their kernel values, contributing $-Np+\sum_k w_km_{2k}$. The majorant therefore still bounds the retained sum from above. Replacing $m_{2k}$ by $N$ for $2k>M-2$ raises this bound since $w_k>0$.

For `old` use only the nonzero integer resultant. For `circ` substitute the identity and discard $-2\log|n|\le0$, leaving endpoint exponents $(2\delta-1,2e-1)$ on $X$. For `disc` adding the exact pair logarithm back raises each exponent by one.

An absent endpoint in `circ` leaves $-\log X$ outside the charged energy. In `disc` the absent endpoint instead costs $-\log L$. With $b=1$ only in `B0`, the constants are

$$\Lambda=d+N+\sum\lambda_j-[\texttt{disc}](2-e-\delta),$$
$$c_\kappa=-(1-e)\log(\kappa_4/2^b)-(1-\delta)\log(\kappa_0/2^b)$$

for the identity variants, and $c_\kappa=0$ for `old`. The charge is half the sum of the positive part of the exponent and $\lambda_j$. The leftover site term includes $-\lambda_j\log X_j$.

At a stripped identity site the additional expression is $2\log\nu-c\nu/X$ with $c=\tau r_j/|B'(\beta_j)|>0$. Maximizing over real $\nu\ge1$ gives $\max(1,2X/c)$ as optimizer. Up to $X=c/2$ the derivative including the leftover term is $(c-\lambda X)/X^2$, then $(2-\lambda)/X$.

Thus $\lambda\ge2$ makes the nearest allowed integers bracketing $c/\lambda$ sufficient, including the plateau at equality. Ordinary poles have the first derivative throughout, with the numerator minimum included in $c$, and supremum zero when $\lambda=0$. The code checks both parity groups and rounds the maximum upward.

Adding the nonnegative sum of polynomial squares supplies $NR_0$ and linear coefficients $2R_k$ from autocorrelations. The retained conjugate correction adds $w_{k/2}$ at even indices in `disc`. Completing each free square yields

$$\sup_m\{\ell_km-w_k(m+s_k)^2\}=\ell_k^2/(4w_k)-\ell_ks_k.$$

Here only $m_1=A_1/L-\sum_{j\in J}(2-j)$ is fixed. These operations all give upper bounds. A negative result contradicts positivity.

## 4. Constants and arithmetic — proven and computer-assisted

I checked the mathematical majorant separately from its numerical sample.  
See `docs/ASTRA-branches.md:96–111` and `analysis/root_caps/certify.py:27–191,418–437,459–480`.

In $x=\cos\theta$, interpolate $\frac12\log(2-2x)$ at the nontrivial $M$th-root cosines, double except for a single $-1$ when present. The remainder is nonpositive since all positive derivatives are negative and the node product is nonnegative. This proves the majorant, including the singular point by limit.

For the unnormalized cosine transform $G_k$ of the nonzero node logs, $G_0=\log M$ by factoring $(z^M-1)/(z-1)$. Sampling the values and derivatives gives, with $w_{M-1}=0$,

$$w_k+w_{M-k}=-2(G_k+v)/M,\qquad kw_k-(M-k)w_{M-k}=1-2k/M.$$

The derivative relation follows by summing $\sin(k\theta)\cot(\theta/2)=1+\cos(k\theta)+2\sum_{i=1}^{k-1}\cos(i\theta)$ over nonzero nodes. In $G_j-G_0$ the singular site cancels. Grouping the log cosine series by residues $0,\pm j$ modulo $M$ yields the initial $-M/(2j)$ and the convergent groups

$$1/i-\tfrac M2(1/(Mi-j)+1/(Mi+j))=-j^2/[i(M^2i^2-j^2)].$$

The final truncated group tends to zero and the midpoint counts both equal residues with half weights. Solving gives the formulas at `certify.py:165–190`. The series increases strictly with $j$, ensuring positive weights through $M-2$.

For $i>n$, bound the coefficient of $i^{-3}$ between $j^2/M^2$ and $j^2/(M^2-j^2/(n+1)^2)$. Integral comparison bounds the remaining sum of $i^{-3}$ between $1/[2(n+1)^2]$ and $1/(2n^2)$. The code uses both bounds with $n=3000$.

The checker brackets arithmetic on a $2^{-192}$ grid, bounds square roots by integer square roots, and bounds logs by a range-reduced series with geometric tail.  
The series argument has square at most $1/8$, so the factor $8/7$ suffices.

The comparison to zero uses rational upper endpoints, with floats only for reporting in this path.

## 5. All witnesses and worker cells — computer-assisted

A separate rational implementation verified every integer in every stored range.  
The following are exactly the additional values of $L$, listed by $t$ and case.

- **$t=14$:** `A0` 9; `A1` 8, 9; `B0` 9; `B1` 9.
- **$t=15$:** `A0` 10; `A1` 9; `B0` 10; `B1` 9.
- **$t=16$:** `A0` 10; `A1` 10; `B1` 10 (no `B0`).
- **$t=17$:** `A0` 11; `B0` 11; `B1` 10 (no `A1`).

`worker.py:689–734,784–804` applies both tables as inclusive first exclusions in `claimed` and `certified`.  
Each new interval ends one below the old threshold.

The static schedule at degrees through 37 for $t=12,\ldots,17$ has 263 tasks under `CLAIMED`, then 185 after `ASTRA_EXCL_L` and 170 after `ROOT_EXCL_L`, before other filters.

`check_caps.py:54–114` checks mask coverage and contiguity. I independently expanded the strict inequalities, compared sets of tuples and counted multiplicities. All 27,384 required tuples appeared exactly once across 120 cell-mask groups.

The independent calculation used 1,600 series terms, 24 logarithm terms, rational bounds on a decimal grid, site differences, cosine recurrence and a convex endpoint maximum for uncertain linear terms. All 46 `old`, 33 `circ` and 61 `disc` certificates passed. The largest upper bounds rounded upward to eight decimal places were

- **`old`:** witness line 63, $t=15$, case `A1`, $L=9$, mask 4, $A_1=125$; bound −0.00369388.
- **`circ`:** witness line 22, $t=14$, case `A1`, $L=9$, mask 4, $A_1=83$; bound −0.01817924.
- **`disc`:** witness line 56, $t=15$, case `A0`, $L=10$, mask 7, $A_1=279$; bound −0.33889392.

No cell has weaker evidentiary status.  
No degree-dependent floating tolerance enters this conclusion.

## 6. Explicit controls and limits

I used both independent exact checks and the repository diagnostics.  
Only the former support an exact statement about individual energy slacks.

**Computer-assisted.** I checked six units $z^d-9z^{d-1}+s$ at $(d,s)=(31,1),(32,1),(30,-1),(31,-1),(14,1),(12,-1)$ and the degree-16 and degree-38 controls from `analysis/astra/caps_check.py:223–232`.

Strict reciprocal polynomial reduction after multiplying by $2z+1$ counts one outside root, and $P(1)<0$ locates it above one.  
The degree-38 control has trace −2 and $L=1$.

I computed signed $n$ by Newton identities on pair-product power sums $(p_k^2-p_{2k})/2$, and resultants by integer Sylvester determinants.

The ordered product after removing conjugates equals the square of the ordered distance product for the roots of $U$, since the two lifted quadratics have resultant $(y_i-y_j)^2$.  
I checked this using derivative resultants.

For charges $(3/2,2,1/2,4/3,5/4)$ and all five witness kernel sizes, 36 inequalities had strictly positive rational lower bounds on slack.  
Four gave exact equality by divisibility of $R/L$ into $z^M-1$ with $12\mid M$, so every retained difference is an interpolation node.  
The degree-32 example has mask 5, $X_0=X_4=45$ and pair product 25.

**Measured.** `python -B analysis/root_caps/check_caps.py witnesses` passed, as did all six tests in `python -B -m unittest analysis/test_root_caps.py`.  
The `kernel` diagnostic passed with widest enclosure about $7.9\times10^{-13}$.

The reduced `premises --coef 0 --random 0 --family-n 1` passed on five negative-trace units with 120 bound decompositions.

**Unchecked.** I did not repeat the roughly 25-minute full premise sweep, run any search, inspect live machines, or revalidate other caps.  
The static schedule count makes no claim about live queue sizes.

## 7. Corrections and a checker risk

The following changes would make the text agree with the verified calculations.  
None changes the verdict on the stored certificates.

- **Sign.** `DERIVATION.md:18–23,76,91` omits $s$ in the factorization and gives $P(1)=Q(4)$ in `B1` where $P(1)=-Q(4)$. The parity and absolute values survive.
- **Square.** `DERIVATION.md:106,222` needs $|n|\ge1$ and $2\log|n|$. Both negative-trace controls give $n=-1$, and `check_caps.py:183–189,301` uses the square or its positive square root.
- **Sites.** `analysis/root_caps/README.md:61–63` should specify $U$ after stripping. Using the full $Q$ for the degree-32 mask-5 example gives 225 in place of 25.
- **Witness coefficients.** `analysis/root_caps/README.md:55` calls the polynomials integral. `certify.py:453–456` divides integer numerators by `Pden`, here $2^{30}$.
- **Defaults.** `docs/FABLE_REVIEW.md:236–237` describes the node launcher at `cluster/node/run.sh:214,221`. Standalone `worker.py:575–576` defaults to `none`.
- **Assertion risk.** `check_caps.py:62–74,87,113` depends on enabled assertions. Under `python -O`, dropping line 15 of `caps_witnesses.jsonl` leaves mask 5 uncovered at $(14,\texttt{A1},8)$ but suppresses the rejection. This follows from source inspection. Use normal Python and consider explicit errors or an early refusal in optimized mode.
