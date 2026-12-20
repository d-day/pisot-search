# ASTRA • Whole-branch exclusions before coefficient search

Trace −2 Pisot units, degree at most 37, $12\le t\le17$. Repository snapshot [e54d1da](https://github.com/d-day/pisot-search/tree/e54d1dab7c714046231e7dbaedf520080d11074d). This is a proof draft with machine-checkable rational inequalities. It assumes the repository's pole representation stated below. The search engine is unchanged.

## Decision table

Every entry in the middle columns is the **first excluded L**, inclusive. The last column is the set of complete pairs removed from the worker's claimed-cap schedule before sharding or completed-task filtering.

| t | B0 | B1 | A0 | A1 | All eligible cases excluded for | Newly removed L |
|---|---:|---:|---:|---:|---:|---|
|12|9|8|9|8|$L\ge9$|9–12|
|13|9|9|9|9|$L\ge9$|9–13|
|14|10|10|10|10|$L\ge10$|10–13|
|15|11|10|11|10|$L\ge11$|11–14|
|16|11|11|11|11|$L\ge11$|11–14|
|17|12|11|12|outside scope|$L\ge12$|12–15|

This removes **25 of 75** distinct pairs and **78 of 263** case tasks. The independent schedule replay also obtains 50 remaining pairs with caps disabled initially. The new bounds apply above the thresholds without using the claimed caps or an L ceiling.

B1 at t=12 also loses L=8 while B0 remains. At t=17 the removed B1 task with L=11 leaves A0 and B0 possible. Keep every surviving case in a shared enumeration. These counts say nothing about CPU share. All pairs with L=4 through 7 remain open under this test.

## Why it works

A large first moment consumes logarithmic energy. To make that constraint stronger, place additional positive charges at −1 and the primitive cube roots. Handle exact collisions by removing their known factors first. Two borderline B0 rows also use the fourth roots. A nonnegative squared polynomial forces the remaining poles to pay for higher moments even before any coefficients are specified.

### 1. Inputs and factor cases

Let $\epsilon=1$ in A and 0 in B, $n=2t+\epsilon$, and let $\delta$ be the final digit in the case name. The degree is $D=n+\delta+2$. Up to sign the auxiliary polynomial after removing a factor z is

$$H=(z-1)^\epsilon(z+1)^\delta z^t Q(2+z+z^{-1}),\qquad |\operatorname{lc}(H)|=L.$$

Use the repository's unit-case identities in [ASTRA Round 2, section 2](https://github.com/d-day/pisot-search/blob/e54d1dab7c714046231e7dbaedf520080d11074d/docs/ASTRA-Round-2.md) and [q_search.py](https://github.com/d-day/pisot-search/blob/e54d1dab7c714046231e7dbaedf520080d11074d/muse-resume/pipeline/q_search.py). The roots are distinct on the unit circle. At each pole $\zeta$ the positive mass is $|P^*(\zeta)|/|H'(\zeta)|$, their sum is $F>0$, and $-\sum\zeta=2+L(1+F)/2$.

Write $H=(z+1)^\delta\Phi_3^f\Phi_4^g R_0$ with $f=1$ exactly when the cube-root pair is present. Normally leave all fourth roots in $R_0$ and take $g=0$ with zero fourth-root charge. Only in B0 with $f=0$ at t=13,16 split on presence of the fourth-root pair and remove it when present. Put $N=n-2f-2g$, $X=|R_0(-1)|$, $Y=|R_0(e^{2\pi i/3})|$, $Z=|R_0(i)|$ and let $\Delta$ be the squared absolute Vandermonde of the remaining N roots.

For the remaining poles the nonzero integer resultant with $P^*$ gives $\prod |P^*(\zeta)|\ge L^{-D}$. The product of derivative magnitudes is $L^N\Delta(X/L)^\delta(Y/L)^{2f}(Z/L)^{2g}$. The masses removed total at least

$$e=\delta/(2^g X)+2f/(\sqrt3 Y)+g/Z.$$

The cube-root and fourth-root numerators have modulus at least one by their integer norms. The derivative magnitudes of the corresponding cyclotomic polynomials there are $\sqrt3$ and 2. The fourth-root split only occurs for $\delta=f=0$. Thus AM–GM requires $F>e$ and

$$0\le \log\Delta+\delta\log(X/L)+2f\log(Y/L)+2g\log(Z/L)+(D+N)\log L+N\log((F-e)/N).$$

When $\delta=0$, $X\ge2^{1-g}$. Indeed A contains the factor $z-1$, and in even B the auxiliary polynomial at −1 equals $\pm2P(-1)$ before removing factors. When $f=0$, $Y\ge3^{\epsilon/2}$ by the same factor in A and the Eisenstein norm. In the fourth-root split with $g=0$, $Z=|Q(2)|\ge2$ since $Q(0)$ is even. When there is no fourth-root split, omit all Z terms, even if Z vanishes.

### 2. Charged energy

Choose nonnegative excesses $\lambda,\mu,\nu$ with $\nu=0$ outside the fourth-root split. Put $a=\delta+\lambda$, $b=2f+\mu$, $c=2g+\nu$. Add charge $a/2$ at −1, $b/4$ at each primitive cube root and $c/4$ at each primitive fourth root. Skip zero charges.

Set $T=N+(a+b+c)/2$, $S=a^2/4+(b^2+c^2)/8$. For the kernel of order M defined below, put $v=K_M(0)$, $p=(v+\log M)/M$. With $m_k=\sum_{R_0(\zeta)=0}(-\zeta)^k$ and $2q_k=a+b\cos(k\pi/3)+c\cos(k\pi/2)$, replacing the pair logarithms by the majorant yields

$$\log\Delta+a\log(X/L)+b\log(Y/L)+c\log(Z/L)
\le pT^2-v(N+S)-I-\sum_{k=1}^{M-2}w_k(m_k+q_k)^2,$$

$$I=(b^2/16)\log3+(ac/4+c^2/8)\log2.$$

Here I is the actual ordered interaction among the added sites. Products of distances between the cube and fourth orbits and between −1 and the cube orbit are one. The diagonal terms contribute $v(N+S)$. Conjugation makes all moments real.

### 3. Eliminate the unknown endpoint values

Define $J=N+\delta\lambda+f\mu+g\nu$ and $U=D+N+\lambda+\mu+\nu-J$. For each removed orbit write its mass floor as $s_i=\alpha_i/X_i$ with $\alpha_i=2^{-g},2/\sqrt3,1$ respectively. Maximize the remaining mass term and the excess logarithms jointly. For active excesses $l_i$ the maximum occurs at $s_i=Fl_i/J$ with $F-e=FN/J$. This follows by weighted AM–GM or differentiation. Use the lower bounds above for sites with no removal.

With $x=LF/2$ the combined contribution including $(D+N)\log L$ is at most

$$U\log L+J\log(2x/J)+E,$$

where E is the sum of the following entries, with zero multipliers interpreted by continuity.

| Site | Removed | Absent from the removed factors |
|---|---|---|
|−1|$\lambda\log\lambda$|$-\lambda(1-g)\log2$|
|cube|$\mu\log(\mu\sqrt3/2)$|$-\epsilon\mu\log3/2$|
|fourth|$\nu\log\nu$|$-\nu\log2$ in the split, otherwise 0|

The first removed entry uses $\delta g=0$ throughout the certificates.

### 4. Eliminate every moment and all larger L

For the supplied real polynomial $P_0(z)=\sum_{i=0}^{M-2}p_i z^i$, define $r_k=\sum_i p_i p_{i+k}$ using zero extension. Add the nonnegative quantity $\sum_\zeta |P_0(-\zeta)|^2=Nr_0+2\sum_{k\ge1}r_k m_k$ to the upper bound. Completing squares for $k\ge2$ contributes at most $r_k^2/w_k-2q_k r_k$ per k.

Write $w=w_1$, $C=2-\delta-f+a/2+b/4$. The charged first moment is $y=C+L/2+x$. Its contribution is

$$-w(y-r_1/w)^2+r_1^2/w-2q_1r_1
\le wh^2-2wh(y-r_1/w)+r_1^2/w-2q_1r_1$$

for any positive rational h. Now maximize $J\log(2x/J)-2whx$ over all positive x to get $-J\log(wh)-J$. The only remaining dependence on L is $U\log L-whL$. It decreases for all $L\ge L_0$ if $U/L_0<wh$.

**Certificate test.** Check that slope condition and strict negativity at $L_0$ of

$$pT^2-v(N+S)-I+Nr_0+\sum_{k=2}^{M-2}(r_k^2/w_k-2q_k r_k)
+wh^2-2wh(C+L_0/2-r_1/w)+r_1^2/w-2q_1r_1
+U\log L_0-J\log(wh)-J+E.$$

No first-coefficient choices, residue grids or search nodes are needed.

### 5. Rational kernel bounds

For completeness, let $K_M(\theta)=p-\sum_{k=1}^{M-2} w_k\cos(k\theta)$ interpolate $\log|2\sin(\theta/2)|$ at the nonzero Mth roots with matching angular derivatives. In the variable $\cos\theta$ use double nodes except a single node at −1 when M is even. The degree is at most $M-2$. All positive-order derivatives of $\frac12\log(2-2x)$ are negative. The Hermite remainder has nonnegative node product on $[-1,1)$, so K majorizes the logarithm.

Write $G_k$ for the cosine transform of the nonzero node values, without normalization. The product of distances from 1 gives $G_0=\log M$. The value and derivative transforms with $w_{M-1}=0$ give

$$w_k+w_{M-k}=-2(G_k+v)/M,\qquad k w_k-(M-k)w_{M-k}=1-2k/M.$$

For the latter use $\sum_{j=1}^{M-1}\sin(2\pi jk/M)\cot(\pi j/M)=M-2k$, obtained by summing a finite cosine series. These equations include the even midpoint. Thus $v=1-M/2-G_1$.

For $1\le k\le M/2$, expand the log in its cosine series in $G_k-G_0$. The zero site cancels. Orthogonality leaves $-M/(2k)$ and the groups $1/i-(M/2)(1/(iM-k)+1/(iM+k))$ for $i\ge1$. The edge terms vanish in the partial-sum limit. Consequently, with $H_j=\sum_{i\ge1}j^2/[i(M^2i^2-j^2)]$,

$$v=1-\log M+H_1,\quad
w_k=\max(0,1/k-2/M)+2(M-k)(H_{\min(k,M-k)}-H_1)/M^2.$$

This proves positivity through $M-2$. Ten terms of the **difference** give a lower bound on each weight since each summand increases with j. The first weight is exact. For $B=T^2/M-N-S$, the kernel constant is $B(1+H_1)+(N+S)\log M$. Bound $H_1$ between zero and $2/(M^2-1)$, choosing the endpoint by the sign of B.

## Reproduce

Extract the archive and work in its directory. Python needs only its standard library. Keep assertions enabled.

1. Run **python check_branches.py**. This checks all 48 witnesses and factor coverage and regenerates branches.csv. Values in upper_millionths are rounded upward. The least negative bound is −0.065916 at t=17, B1, L=11. The checker uses fractions and encloses logs by range reduction and a 15-term atanh series with a geometric remainder.
2. Run **python crosscheck.py**. This compares the scheduling logic with and without the exclusions and recomputes the scores using the original trigonometric data. The latter floating-point check is a diagnostic. It uses the full weights so the scores differ slightly.
3. Optionally run **node discover.cjs** in a copy of the folder to regenerate witnesses.json using floating optimization. This overwrites the witness file. Discovery is not required for verification. The recorded z and slope are diagnostics only. In each witness d denotes $\delta$, f denotes the cube split, and g4 is present only for the fourth-root split. Divide h and v entries by one million. The vector starts with $\lambda,\mu$, then $\nu$ only when g4 is present, followed by polynomial coefficients.

The scheduler comparison uses [worker.py](https://github.com/d-day/pisot-search/blob/e54d1dab7c714046231e7dbaedf520080d11074d/muse-resume/pipeline/worker.py) and the trace ceiling from q_search.py. No assumption about the completeness of earlier task runs is required. The arithmetic check certifies the displayed inequalities, not the underlying pole representation. Review that link and the factor cases before changing production caps.
