# A cube-pair bound for three more cases

The shared tree tracks four possibilities, two for each polynomial.\
The separate tree needs two.\
A negative upper bound rules out one possibility below the current prefix, conditional on the unit-case pole identities in [the kernel appendix](../astra/kernel.md).

## 1. Recover the mass from the prefix

The mass $W$ is the sum of the positive residues at the simple unit-circle poles. Both shared cases have the same mass, and the separate case has less at fixed $L,A_1$.

The prefix fixes the first $j$ coefficients after the leading coefficient $L$ in the reciprocal polynomial

$$
G=z^tQ(2+z+1/z)=\sum_{i=0}^{2t}A_i z^i,\qquad A_0=L,\quad A_1=2tL-E_1.
$$

The array `AZ_` in [the enumerator](../../../muse-resume/pipeline/enum_q.c) holds these coefficients. The ledger field `A_coeffs_asc` describes $(1+z)^\delta G$.

Write $H=(z-1)^\epsilon(z+1)^\delta G$ up to sign. The negative sum of its roots equals the ratio of its second and first leading coefficients, so for trace $-2$,

$$
A_1/L-\epsilon+\delta=2+L(1+W)/2.
$$

| Case | $(\epsilon,\delta)$ | $W$ |
|---|---|---|
| `A1` | $(1,1)$ | $2A_1/L^2-4/L-1$ |
| `B0` | $(0,0)$ | $2A_1/L^2-4/L-1$ |
| `A0` | $(1,0)$ | $2A_1/L^2-6/L-1$ |

This agrees with `cur_F0`. A valid completion needs $W>0$. Use the exact integer numerator over $L^2$ before taking any logarithm.

## 2. Keep the positive endpoint

The first test leaves the root at $+1$ in both A cases. A bit denotes one polynomial and one choice of $f$, where $f=1$ means $Q(1)=0$ and $f=0$ means $Q(1)\ne0$. Remove $(z+1)^\delta\Phi_3^f$ from $H$ to form $R_0$.

Write $r=2t=M$, $s_k=(-1)^k$, $h_k=\cos(k\pi/3)$, and let $c_k$ be the Newton sums (sums of powers of the roots) of $G$. Each removed cube pair subtracts $2h_k$ from the signed moment. The negative endpoint has already cancelled.

$$
a=\delta+\lambda,\qquad b=2f+\mu,\qquad
m_k+q_k=s_k c_k+\epsilon s_k+a/2+(\mu/2-f)h_k.
$$

Thus the offset from $s_k c_k$ is as follows.

| Case | Endpoint part | Cube part |
|---|---|---|
| `A1` | $s_k+(1+\lambda)/2$ | $(\mu/2-f)h_k$ |
| `B0` | $\lambda/2$ | $(\mu/2-f)h_k$ |
| `A0` | $s_k+\lambda/2$ | $(\mu/2-f)h_k$ |

For each nonnegative pair $(\lambda,\mu)$ set

$$
T=N+(a+b)/2,\quad S=a^2/4+b^2/8,\quad I=b^2\log(3)/16,
$$

$$
C=2-\delta-f+a/2+b/4,\qquad m_1+q_1=C+L(1+W)/2.
$$

Here $N$ counts remaining roots and $D$ is the degree of the proposed Pisot polynomial. The two entries in the last column of the second table add to $E$. Take $0\log0=0$ and abbreviate

$$
R=\lambda\log\lambda,\quad E_2^0=-\lambda\log2,\quad
V=\mu\log(\mu\sqrt3/2),\quad E_3^0=-(\mu/2)\log3.
$$

| Bit | $N$ | $D$ |
|---|---|---|
| `A1·f0` | $r+1$ | $r+4$ |
| `A1·f1` | $r-1$ | $r+4$ |
| `B0·f0` | $r$ | $r+2$ |
| `B0·f1` | $r-2$ | $r+2$ |
| `A0·f0` | $r+1$ | $r+3$ |
| `A0·f1` | $r-1$ | $r+3$ |

| Bit | $(J,U)$ | $(E_-,E_3)$ |
|---|---|---|
| `A1·f0` | $(N+\lambda,D+\mu)$ | $(R,E_3^0)$ |
| `A1·f1` | $(N+\lambda+\mu,D)$ | $(R,V)$ |
| `B0·f0` | $(N,D+\lambda+\mu)$ | $(E_2^0,0)$ |
| `B0·f1` | $(N+\mu,D+\lambda)$ | $(E_2^0,V)$ |
| `A0·f0` | $(N,D+\lambda+\mu)$ | $(E_2^0,E_3^0)$ |
| `A0·f1` | $(N+\mu,D+\lambda)$ | $(E_2^0,V)$ |

To see the endpoint terms, put $X=|R_0(-1)|$, $Y=|R_0(e^{2\pi i/3})|$. Removed poles use at least $\delta/X+2f/(\sqrt3Y)$ of the mass. An absent negative endpoint gives $X\ge2$ and an absent cube pair gives $Y\ge3^{\epsilon/2}$, as justified below.

Apply the resultant and arithmetic–geometric mean inequality of [the appendix, §§1–3](../astra/kernel.md) to the remaining masses. Maximizing jointly over removed mass shares gives $J=N+\delta\lambda+f\mu$ and $J\log(W/J)+E$. The $\log L$ coefficient before absorbing $W$ is $D+N+\lambda+\mu=U+J$.

For the majorant (an upper bound on the pair logarithm) use $p,v,w_k$ from §5 of that appendix. Omitting unknown nonpositive terms gives the necessary prefix inequality

$$
0\le B_j=pT^2-v(N+S)-I+U\log L+J\log(LW/J)+E
-\sum_{k=1}^{j}w_k(m_k+q_k)^2,\qquad 1\le j<t.
$$

Each further term can only lower the score. Keep a separate mask along each path, restoring the parent on backtracking. A negative score clears its bit.

Only an empty mask rules out the prefix. Both shared alternatives use the same $f$ at a given leaf.

## 3. Charging the positive endpoint

A different charge at $+1$ can make a positive score negative. Adding a second site on top of the retained root would involve $\log0$. Instead, in either A case remove $z-1$ as well and recompute the remaining polynomial $R$, with $X,Y$ now evaluated on $R$ and $Z=|R(1)|$.

The distances between $+1$ and the other sites are $2$ and $\sqrt3$. They enter the derivative at each removed pole, so the total mass floor is

$$
e=\frac{\delta}{2X}+\frac{2f}{3Y}+\frac{1}{2^\delta3^f Z}.
$$

The last derivative contains $\Phi_3(1)^f=3^f$. For an absent site, integrality gives $X\ge1$ or the integer norm gives $Y\ge1$.

Write $d=1+\eta$ for twice the positive endpoint charge, with $\eta\ge0$. Leave $D,a,b$ unchanged and replace the other quantities by

$$
N=r-2f,\quad T=N+(a+b+d)/2,\quad S=(a^2+d^2)/4+b^2/8,
$$

$$
I=(b^2/16+bd/4)\log3+(ad/2)\log2,
$$

$$
J=N+\delta\lambda+f\mu+\eta,\qquad U=D+N+\lambda+\mu+\eta-J,
$$

$$
E=\delta\lambda\log(2\lambda)+f\mu\log(3\mu/2)
+\eta\log(2^\delta3^f\eta),
$$

$$
m_k+q_k=s_kc_k+a/2+(\mu/2-f)h_k+(d/2)s_k,
\qquad C=3-\delta-f+(a-d)/2+b/4.
$$

Indeed each removed site with floor $\alpha/X_i$ contributes $l\log(l/\alpha)$ after the same mass maximization. Ordered interactions between the positive site and the others contribute twice each product of charges times the log distance. The same inequality for $B_j$ follows.

At $\eta=1$ the positive charge weighs one, exactly reproducing §2. The changes in $N$ and $S$ cancel, $T,J,U$ and the moments agree, and both $I$ and $E$ increase by $a\log2+(b/2)\log3$. This checks the endpoint constants including the absent-site corrections.

Here are two first-coefficient examples with $f=0$ and $\mu=0$. The intervals in this note enclose **one thousand times** the score. Positive excess $1/64$ improves even on excess zero in both examples.

| Case | $(t,L,A_1)$ | $\lambda$ |
|---|---|---|
| `A1` | $(13,6,32)$ | $6$ |
| `A0` | $(16,6,37)$ | $0$ |

| $\eta$ | `A1` | `A0` |
|---|---|---|
| $1$ | $[3500,3501]$ | $[1448,1449]$ |
| $0$ | $[-200,-199]$ | $[-924,-923]$ |
| $1/64$ | $[-212,-211]$ | $[-957,-956]$ |

This shows a gain for the indicated single inequalities.\
It leaves the incremental gain over a full mask or existing cuts open.\
Use §2 alone for the initial six bits.

## 4. Leaving fourth roots alone

No fourth-root split is required for a valid prefix test, even in `B0·f0`. With $g=\nu=0$ there is no evaluation at $i$, so $Q(2)=0$ is allowed. A fourth-root pair then participates in the remaining resultant, masses and moments exactly like any other remaining pair.

For an explicit test at both exceptional orders, compare the uncharged $f=0$ score with the two unsplit scores using $(4,2)$ for $f=0$ and $(4,4)$ for $f=1$. The input is $(t,L,A_1)$. The corresponding $E_1$ values are $142$ and $161$.

| Input | Uncharged | `f0`, `f1` |
|---|---|---|
| $(13,7,40)$ | $[2314,2315]$ | $[-4690,-4689],[-11582,-11581]$ |
| $(16,6,31)$ | $[738,739]$ | $[-4258,-4257],[-11330,-11329]$ |

Thus even at depth one both bits can die without the split.\
These are algebraic examples, with no claim that earlier production filters reach them.\
Uniform exclusion of an entire cell, as in a whole-cell certificate, is a stronger question.

## 5. Starting pairs at order $2t$

These are starting guesses.\
I kept the deeper-prefix choices from [the B1 table](../astra/ASTRA-central.md) and substituted some smaller charges to cover shallow prefixes, using the single-coefficient examples above.\
I did no fit to production traffic.

| Case | `f0` | `f1` |
|---|---|---|
| `A1` | $(6,0),(10,28),(20,0),(16,16)$ | $(12,20),(16,10),(6,24),(24,4)$ |
| `B0` | $(4,2),(10,28),(20,0),(16,16)$ | $(4,4),(12,20),(16,10),(6,24)$ |
| `A0` | $(4,2),(10,28),(20,0),(16,16)$ | $(4,4),(12,20),(16,10),(6,24)$ |

The fixed examples in [the checker](check_a.py) use the first archived coefficient prefix from each of four A records, stopping before the final coefficient.\
They favor branches that reached the end of a search.\
They cannot estimate rejection rates or savings.

## 6. Which existing facts enter

Only the mathematical lower bound at the absent negative endpoint of `B0` uses the parity fact. In even case B, $P^*+P=-zG$ and evaluation at $-1$ gives $G(-1)=2P(-1)\ne0$. Since $\Phi_3(-1)=1$, $X=|Q(0)|\ge2$, independent of the code path.

This is the content needed from `A.16` in [the audit](../../../docs/CUTS_AUDIT.md), proved directly here. To avoid even that theorem use $X\ge1$ and replace $E_2^0$ by zero for B only. The examples use $X\ge2$ and no bound on $Q(4)$ in B.

In `A0` the retained factor $z-1$ gives the two at $-1$ without parity. At an absent cube pair, with $\omega=e^{2\pi i/3}$, $|G(\omega)|=|Q(1)|\ge1$, and the retained factor in A contributes $\sqrt3$. No code-level `par_B0` check or `cur_qfA` floor enters these deductions.

The proof treats each alternative separately. It needs neither cache completeness nor the correctness of `A.17`, `ALIVE_A1` or `ALIVE_B0`.

Start with all bits even when `a1b0_alive_on` is set. Do not apply a B-only floor to A, transfer an A-only rejection to B, or narrow the existing mask in a count-only experiment.

## 7. Rounding and implementation

The extra A root does not by itself require a larger guard.\
The guard alone does not certify an unspecified floating implementation.

In this checkout `cp_prepare` multiplies the mass by $1+10^{-6}$ and `cp_cut` tests against $-10^{-5}$. In exact arithmetic the equivalent threshold on the **unpadded** score is

$$
B_j<-10^{-5}-J\log(1+10^{-6}).
$$

Replacing that logarithm by $10^{-6}$ is slightly more conservative. Applying the extra $J$ threshold to the padded score would guard twice. The fixed examples check the exact pad, without floating arithmetic.

Here is one sufficient error budget for a direct sum of squares. For a possible completion $|c_k|\le 2t\le34$, so the §5 table gives $|m_k+q_k|<64$. Also $w_k<2$ by §5 of the appendix, since for $k\le M/2$ the series $H_k$ is bounded by $\sum_{i\ge1}1/(3i^3)<1$.

Suppose the computed padded constant (including all logs) has absolute error at most $10^{-7}$, each weight at most $10^{-11}$, and each charged moment at most $10^{-10}$. With $y$ the exact charged moment, $|\widehat y|<65$. Thus perturbing the inputs to at most sixteen terms costs less than

$$
10^{-7}+16(65^2\,10^{-11}+2\cdot129\,10^{-10})<1.3\cdot10^{-6}.
$$

For binary64 round-to-nearest, each term uses two products and one subtraction. With exact inputs the arithmetic error is bounded by $\gamma_{48}$ times the sum of absolute terms including the initial constant, where $\gamma_n=nu/(1-nu)$ and $u=2^{-53}$. This follows by expanding products of the rounding factors.

Even allowing a computed constant of magnitude $10^6$ and computed weights below $3$, that adds under $10^{-8}$, assuming normal operations or exact zeros. Rejecting below $-10^{-5}$ is therefore sufficient **under those checks**. Skip the test when an input is invalid or a bound cannot be verified.

This does not bound errors in the existing trigonometric bank, integer intermediates, compiler transformations or a rearranged accumulation. For a proof path, validate actual constants and weights with outward bounds and check the exact scaled Newton data, or confirm proposed deaths with a rational upper bound. Keep any unresolved bit.

For a faster probe write $x_k=s_kc_k$ and $o_k=\epsilon s_k+a/2+(\mu/2-f)h_k$. Reuse the plain running sum `ck_s_[0][j][0]` when current, precompute the offset squares, and accumulate three linear sums. With $\langle u\rangle=\sum_{k\le j}w_ku_k$ the energy subtracted is

$$
\langle x^2\rangle+a\langle x\rangle+2\epsilon\langle sx\rangle
+(\mu-2f)\langle hx\rangle+\langle o^2\rangle.
$$

Bank member zero must actually have $M=2t$. The half-charge variant in `MODE_A1B0` includes both endpoints, and in `MODE_A0` it includes only the positive one. Consequently the B1 difference of variants does not supply $\langle x\rangle$ here.

Also `ed_init` is B1-only, and the branch for `a1b0_alive_on` bypasses the existing `cp_cut` call at internal depths. A probe needs its own initialization, a valid parent state, and coverage of both branches. Use full ordinary $Q$ only, with no factored search mode.

## 8. What the arithmetic checks

The checker rebuilds $G$ by binomial expansion and checks the recorded coefficients.\
It compares the signed Newton formula against formal division by the proposed cube factor, followed by a separate Newton recursion.\
That comparison works even before divisibility is known.

For each logarithm reduce its argument to $[1,2]$ by inversion and powers of two. Write $z=(x-1)/(x+1)$. The odd series for $2\operatorname{atanh}z$ through power $31$ underestimates $\log x$ by at most $2z^{33}/(33(1-z^2))$.

For the kernel series floor each of $4096$ summands at scale $10^{22}$ and add back at most one unit per term on the upper side. After $r'$ terms the integral bound for the remaining sum is

$$
\frac{k^2}{2(r')^2(M^2-k^2)}.
$$

Take opposite endpoints in differences and reverse bounds under negative multipliers. The constant uses $(T^2/M-N-S)(1+H_1)+(N+S)\log M$. The checker requires separated signs on these examples and compares the two positive-endpoint formulations at $\eta=1$ by interval overlap.

The expected masks for the archived inputs were calculated here.\
There are no corresponding A-case masks from a production trace.\
Neither those expectations nor the algebraic examples certify a floating cut.
