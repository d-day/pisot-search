<!-- docs-lint: off -->
# The inequality behind the root-bound certificates

Status: **computed, not reviewed.** Written by Fable. Every step below is tested numerically
(section 8), but nobody has reviewed it independently. Do not call anything here proved.

This file states exactly what `certify.py` evaluates and why a negative value excludes a node.
Sections 1–3 and the first half of 5 are the argument of ASTRA's whole-branch caps
([docs/ASTRA-branches.md](../../docs/ASTRA-branches.md), reviewed in
[docs/reviews/no-fly-zone_A1_astra_L_caps.md](../../docs/reviews/no-fly-zone_A1_astra_L_caps.md)), carried out with five
sites, eight vanishing patterns and the first coefficient kept as a variable. Section 4 (an exact
resultant identity) and the pair-reduced energy in section 5 are new.

## 1. Setting

Let $P$ be the minimal polynomial of a Pisot unit of degree $d$ and trace $-2$, with roots
$\alpha_1=\theta>1$ and $|\alpha_i|<1$ otherwise. Write $s=P(0)=\pm1$, $P^*(z)=z^dP(1/z)$ and
$D=P^*-sP=zH$. Then

$$H=(z-1)^e(z+1)^\delta H_0,\qquad H_0(z)=z^tQ(2+z+1/z)=Lz^{2t}+A_1z^{2t-1}+\dots,$$

with $e=1$ exactly in case A ($s=+1$), $\delta$ the second character of the case name, $Q$ an
integer polynomial of degree $t$ with leading coefficient $L>0$, and $d=2t+e+\delta+2$. In
`enum_q`'s notation $E_1=2tL-A_1$.

Two facts are taken from the project's standing setup (items A.1 and A.2 of
[docs/FABLE_REVIEW.md](../../docs/FABLE_REVIEW.md)). Section 8 tests both again.

- **Roots.** $H$ has $d-2$ simple roots, all on the unit circle. So $Q$ has $t$ simple roots in
  $(0,4)$, and $Q(0)Q(4)\ne0$.
- **Masses.** $r_\zeta=|P^*(\zeta)|/|H'(\zeta)|>0$ at each root $\zeta$ of $H$, and
  $\sum_\zeta r_\zeta=F:=2\bigl(A_1-L(2+e-\delta)\bigr)/L^2-1$.

Since $F>0$ and $E_1=L\sum y_i>0$, the first coefficient lies in
$L(2+e-\delta)+\lfloor L^2/2\rfloor+1\le A_1\le 2tL-1$. This is the range every root certificate
must cover.

## 2. Sites, masks and the integers $X_j$

Work with $w=-z$. The five sites $j=0,\dots,4$ are the points with $y=2+z+1/z=j$. They sit at
angles $\varphi_j=0,\pi/3,\pi/2,2\pi/3,\pi$ in $w$, in orbits of size $1,2,2,2,1$.

The **mask** records which of $Q(1),Q(2),Q(3)$ vanish (bits 1, 2, 4). Let $J$ be that set,
$U=Q/\prod_{j\in J}(y-j)$ and $R=H_0/\prod_{j\in J}(z^2+(2-j)z+1)$. Then $R$ has $N=2t-2|J|$
roots, leading coefficient $L$, and

$$X_j:=|U(j)|=|R(\beta_j)|=L\prod_{\zeta}|\beta_j-\zeta|\ \in\ \mathbb Z_{\ge1}\qquad(j=0,\dots,4),$$

where $\beta_j$ is a point of site $j$ and $\zeta$ runs over the roots of $R$. The $X_j$ are
nonzero because the roots are simple. The eight masks cover every possibility.

Integer facts used:

- $X_0\equiv X_2\equiv X_4$ and $X_1\equiv X_3 \pmod 2$, because $U$ has integer coefficients.
- In B0, $Q(0)$ is even (section 4). If $2\notin J$ this makes $X_0,X_2,X_4$ even.
- At a stripped site $j\in J$, $\nu_j:=|P^*(\beta_j)|\ge1$ and $\nu_j^2\in\mathbb Z$, since
  $P^*(\beta_j)$ is a nonzero integer of an imaginary quadratic field.

## 3. Arithmetic–geometric mean

Poles of the mass distribution sit at the roots of $B:=(z-1)^e(z+1)^\delta\prod_{j\in J}(\dots)$.
Put $r_j=$ (orbit size) if site $j$ is a root of $B$, else $0$, and $\alpha_j=r_j/|B'(\beta_j)|$.
Because $H=RB$, the mass at a pole is $|P^*(\beta_j)|/(|B'(\beta_j)|\,X_j)$. So the roots of $R$
carry total mass

$$y=F-\sum_j \alpha_j\,\pi_j/X_j,\qquad \pi_j=|P^*(\beta_j)|\ \ge 1 .$$

For any $\tau>0$, AM–GM and $\log x\le\tau x-1-\log\tau$ give

$$0\ \le\ N\log\frac yN-\sum_{\zeta}\log r_\zeta\ \le\ \tau y-N(1+\log\tau)-\sum_\zeta\log r_\zeta. \tag{1}$$

With $\Delta=\prod_{\zeta\ne\zeta'}|\zeta-\zeta'|$ (ordered pairs of roots of $R$),

$$-\sum_\zeta\log r_\zeta=-\log|\mathrm{Res}(R,P^*)|+(d+N)\log L+\log\Delta+\sum_j r_j\log\frac{X_j}{L}. \tag{2}$$

**Parity bonus.** In B1, $P(-1)\equiv P(1)=Q(4)\equiv Q(0)\pmod 2$, so $\pi_0\ge2$ whenever
$Q(0)$ is even. In A0 the same argument gives $\pi_4\ge2$ whenever $Q(0)$ is even.

## 4. The resultant: lower bound and exact identity

ASTRA's caps use $|\mathrm{Res}(R,P^*)|\ge1$ (a nonzero integer). That is variant `old`.

**Identity (new).** Let $n=\prod_{i<j}(1-\alpha_i\alpha_j)$. Then $n$ is a nonzero integer and

$$|\mathrm{Res}(H_0,P^*)|=|P(1)|^{1-e}\,|P(-1)|^{1-\delta}\,n^2. \tag{3}$$

*Proof.* $P^*(z)=\prod_i(1-\alpha_iz)$, so
$\mathrm{Res}(P,P^*)=\prod_{i,j}(1-\alpha_i\alpha_j)=\prod_i(1-\alpha_i^2)\cdot n^2$ and
$\prod_i(1-\alpha_i^2)=\pm P(1)P(-1)$. At a root $\beta$ of $P^*$ we have $D(\beta)=-sP(\beta)$, and
the leading coefficient of $P^*$ is $\pm1$, so $|\mathrm{Res}(D,P^*)|=|\mathrm{Res}(P,P^*)|$.
Finally $D=z(z-1)^e(z+1)^\delta H_0$ and $|P^*(0)|=1$, $|P^*(\pm1)|=|P(\pm1)|$; divide. The number
$n$ is symmetric in the roots, hence an integer, and nonzero because $\alpha_i\alpha_j=1$ would
make $P$ reciprocal. $\square$

Evaluating $D$ at $\pm1$ gives the endpoint values in terms of $Q$:

| case | $\lvert P(1)\rvert$ | $\lvert P(-1)\rvert$ | $\lvert\mathrm{Res}(H_0,P^*)\rvert$ |
|---|---|---|---|
| B0 | $\lvert Q(4)\rvert/2$ | $\lvert Q(0)\rvert/2$ | $\lvert Q(0)Q(4)\rvert\,n^2/4$ |
| B1 | $\lvert Q(4)\rvert$ | – | $\lvert Q(4)\rvert\,n^2$ |
| A0 | – | $\lvert Q(0)\rvert$ | $\lvert Q(0)\rvert\,n^2$ |
| A1 | – | – | $n^2$ |

So $|\mathrm{Res}(R,P^*)|=|\mathrm{Res}(H_0,P^*)|/\prod_{j\in J}\nu_j^2$ with
$|Q(0)|=\kappa_0X_0$, $|Q(4)|=\kappa_4X_4$, $\kappa_0=\prod_{j\in J}j$,
$\kappa_4=\prod_{j\in J}(4-j)$. Variants `circ` and `disc` use (3) with $n\ge1$. They must then
treat $\nu_j\ge1$ as an unknown at stripped sites, because it now appears with both signs.

## 5. Energy

For $M\ge4$ let $K_M(\vartheta)=p-\sum_{k=1}^{M-2}w_k\cos k\vartheta$ be the Hermite interpolant
of $\log|2\sin(\vartheta/2)|$ at the nonzero $M$-th roots of unity. With
$\mathcal H_j=\sum_{i\ge1}j^2/\bigl(i(M^2i^2-j^2)\bigr)$:

$$v:=K_M(0)=1-\log M+\mathcal H_1,\quad p=\frac{1+\mathcal H_1}{M},\quad
w_k=\max\!\Bigl(0,\frac1k-\frac2M\Bigr)+\frac{2(M-k)}{M^2}\bigl(\mathcal H_{\min(k,M-k)}-\mathcal H_1\bigr).$$

Two properties are used: $K_M(\vartheta)\ge\log|2\sin(\vartheta/2)|$ for all $\vartheta$ (all
derivatives of $\tfrac12\log(2-2x)$ are negative, so the Hermite remainder has a sign), and
$w_k>0$. The checker verifies $w_k>0$ for the $M$ it is given. The majorant property is the
Cohn–Kumar argument; it is the same kernel as in ASTRA's caps, and the review of item A.1 proved
it by hand. The checker does not re-verify it. Unlike ASTRA's checker, this one needs upper
bounds for the weights as well as lower bounds (variant `disc` adds $w_k$ with a plus sign), so
it encloses each $\mathcal H_j$ from both sides. `check_caps.py kernel` compares the enclosures
with the kernel built from its definition.

Put unit charges at the roots of $R$ and total charge $q_j\ge0$ on site $j$, spread evenly over
its orbit. Summing $K_M$ over all ordered pairs of distinct points and completing the double sum:

$$\log\Delta+\sum_j2q_j\log\frac{X_j}{L}+\mathcal I(q)\ \le\ pT^2-v(N+S)-\sum_{k=1}^{M-2}w_k\,(m_k+s_k)^2, \tag{4}$$

where $T=N+\sum q_j$, $S=\sum q_j^2/|\text{orbit}_j|$, $m_k=\sum_\zeta\cos k\vartheta_\zeta$ are
the moments of the roots of $R$, $s_k=\sum_jq_j\cos k\varphi_j$, and $\mathcal I(q)$ is the exact
site–site log-distance energy (a rational combination of $\log2$ and $\log3$).

**Pair-reduced energy (new).** The conjugate pairs satisfy
$\prod_\zeta|\zeta-\bar\zeta|=\prod_\zeta|\zeta^2-1|=X_0X_4/L^2$ exactly. Removing those pairs
from both sides of (4), with $\mathfrak D=\Delta L^2/(X_0X_4)$, gives the same inequality for
$\log\mathfrak D$ with the extra right-hand term
$-\sum_\zeta K_M(2\vartheta_\zeta)=-Np+\sum_kw_km_{2k}$. For $2k>M-2$ I use $m_{2k}\le N$.

## 6. The bound

Fix a cell (case, $L$, mask), a prefix $A_1,\dots,A_n$ and a witness: a variant, $M$, $\tau>0$,
$\lambda_0,\dots,\lambda_4\ge0$ and real polynomials $P_i$ of degree at most $M-2$. Combine (1),
(2), the resultant bound and (4), adding and subtracting $\lambda_j\log(X_j/L)$ at every site.

The exponents carried by the sites are $\varepsilon_j=r_j$ (`old`),
$\varepsilon_0=2\delta-1,\ \varepsilon_4=2e-1$ (`circ`) and $\varepsilon_0=2\delta,\
\varepsilon_4=2e$ (`disc`); interior sites keep $r_j$. Charges are
$q_j=(\max(\varepsilon_j,0)+\lambda_j)/2$. In `circ` a negative exponent leaves a bare
$-\log X_j$, which is kept in the integer supremum. In `disc` the factors $X_0$, $X_4$ from the
identity cancel against the conjugate pairs, which is why `disc` is the strong variant in case B.

Positivity of the root measure gives, with $R_k=\sum_i\sum_aP_{i,a}P_{i,a+k}$,

$$0\le\sum_\zeta\sum_i|P_i(e^{i\vartheta_\zeta})|^2=NR_0+2\sum_{k\ge1}R_km_k .$$

Adding this and maximising over everything unknown gives the number the checker computes:

$$\begin{aligned}
\mathcal B={}&pT^2-v(N+S)-\mathcal I(q)+\Lambda\log L-N(1+\log\tau)+\tau F(A_1)+c_\kappa+\Xi(\tau,\lambda)\\
&+NR_0-[\texttt{disc}]\,Np+[\texttt{disc}]\,N\!\!\sum_{2k>M-2}\!\!w_k
+\sum_{k=1}^{n}\bigl(\ell_km_k-w_k(m_k+s_k)^2\bigr)
+\sum_{k=n+1}^{M-2}\Bigl(\frac{\ell_k^2}{4w_k}-\ell_ks_k\Bigr).
\end{aligned}$$

Here $\ell_k=2R_k+[\texttt{disc},\,k\text{ even}]\,w_{k/2}$,
$\Lambda=d+N+\sum\lambda_j-[\texttt{disc}]\,(2-e-\delta)$ and, for the identity variants,
$c_\kappa=-(1-e)(\log\kappa_4-b\log2)-(1-\delta)(\log\kappa_0-b\log2)$ with $b=1$ in B0. The
moments $m_1,\dots,m_n$ are exact rationals from Newton's identities. The last sum is the
unconstrained maximum over the unknown moments.

$\Xi$ is the supremum over the integers $X_j\ge1$, taken exactly with the parity rules of
section 2. Per site the summand is $-\lambda_j\log X_j$ at a non-pole,
$-\lambda_j\log X_j-\tau\alpha_j\pi_j/X_j$ at a pole, and
$-\lambda_j\log X_j+\sup_{\nu\ge1}(2\log\nu-\tau\alpha_j\nu/X_j)$ at a stripped site in the
identity variants. The last one needs $\lambda_j\ge2$, which the checker enforces.

**Claim.** If a Pisot unit of trace $-2$ exists in the cell with this prefix, then
$\mathcal B\ge0$ for every witness. So one witness with $\mathcal B<0$ excludes the node.

## 7. One witness covers a range of the last coefficient

For a fixed witness, $m_n=(-1)^{n-1}nA_n/L+{}$(terms in $A_1,\dots,A_{n-1}$), and $A_n$ enters
$\mathcal B$ only through $m_n$ (and through $F$ when $n=1$). So $\mathcal B$ is a concave
quadratic in $A_n$ with leading coefficient $-w_nn^2/L^2<0$.

A certificate therefore claims a range of $A_n$. For a finite range the checker evaluates every
integer. For an open-ended range it checks the sign of the slope at the finite end, which proves
the whole half-line by concavity. This is how one rational witness excludes, for example, all 202
values of $A_1$ for $t=14$, B1, $L=9$, mask 0.

The caps use root certificates only: $n=1$, the prefix is $A_1$ alone, and the ranges together
cover every admissible $A_1$ of section 1 for each of the eight masks.

## 8. Arithmetic and tests

`certify.py` uses only the Python standard library. Rationals are exact. Each real number
($\log$, $\sqrt{\ }$, the series $\mathcal H_j$) is an interval with outward rounding at 192
bits, including a rigorous tail bound for $\mathcal H_j$. It reports the upper end of the interval
for $\mathcal B$.

`check_caps.py` holds the tests; its output is in `check_caps_run.txt`.

**`kernel`.** For every $M$ used by a certificate, $p$, $K_M(0)$ and each $w_k$ computed from the
definition of $K_M$ at 120 digits lie inside the checker's enclosures, and $K_M$ is above the
logarithm at 4,000 points.

**`premises`.** A certificate is a statement about every Pisot unit of a cell, so each step can
be tested on real Pisot unit polynomials of any trace, with the trace as a parameter. On each one
the script checks, from the polynomial itself:

- the range of the first coefficient (section 1) and the total mass;
- identity (3), the endpoint table and the parity relations, in exact integers (in the saved
  run $n>1$ on 3,004 of the 3,343 polynomials, so the test is not vacuous);
- the conjugate-pair product and identity (2), to 10 digits or better;
- inequality (4) and its pair-reduced form, at the true moments, with random charges;
- **the bound taken apart.** For random witnesses of each variant, the value $\mathcal B$ that
  `certify.py` returns must equal $G+{}$(slacks), where
  $G=\tau y-N(1+\log\tau)-\sum_\zeta\log r_\zeta\ge0$ is the quantity of (1) and the slacks are:
  the resultant step ($\log|\mathrm{Res}(R,P^*)|$, or $2\log n$ in the identity variants), the
  energy step, the terms $w_k(N-m_{2k})$ of `disc`, the integer supremum minus its value at the
  true integers, the squares at the true roots, and the free moments. Each slack is computed
  from the polynomial, independently of the checker, and must be $\ge0$.

The last test is an equation, so it is sharp: an error in any constant of the checker shows up as
a nonzero difference on every polynomial. It does not test the witnesses (those are checked
exactly) and it cannot test a step that is wrong only for polynomials unlike the ones tried.

**The tight unit.** For $P=z^8-z^7-z^6+z^2-1$ (trace $+1$, $H_0=z^6+1$) and the witnesses stored
in `tight_unit.jsonl`, the exact value of $\mathcal B$ is between $0$ and $3\times10^{-6}$ for
`old` and `circ`: the inequality holds with equality. `disc` is never tight on a real unit,
because the step $m_{2k}\le N$ always loses; its smallest value on this unit is $+0.11$.
Inequality (4) and its pair-reduced form are also met with equality on some of the test
polynomials: their smallest slack is $-3\times10^{-14}$, which is rounding.

What is **not** covered by a test: the majorant property of $K_M$ beyond the sampled check, and
any step that fails only for configurations unlike the units tried. Real Pisot units of trace
$-2$ are too rare to test on, so the trace is a parameter, as in the review of item A.1.
