> [!NOTE]
> **TL;DR — Approve with conditions.**\
> With `ENUM_Q_LF_EXACT=1`, each confirmed ordinary A.15 rejection excludes every completion in the supplied live cases for either trace.\
> Both product checks are complete.\
> Proof credit still requires a sound case mask and correct A.12 residues.

# Independent review of the A.15 integer check

I reviewed [#951](https://github.com/d-day/pisot-search/pull/951) for [#940](https://github.com/d-day/pisot-search/issues/940) against the [original conditions](A15_17_astra_review.md).\
I found no false confirmation in the new decision.

Line numbers refer to [`enum_q.c` at `34352cfe`](https://github.com/d-day/pisot-search/blob/34352cfee7a8a35b7a8fca4dd27e17ce174e89ae/muse-resume/pipeline/enum_q.c), the [design](https://github.com/d-day/pisot-search/blob/34352cfee7a8a35b7a8fca4dd27e17ce174e89ae/docs/reviews/A15_lf_exact_design.md) and the [tests](https://github.com/d-day/pisot-search/blob/34352cfee7a8a35b7a8fca4dd27e17ce174e89ae/analysis/test_lf_exact.py) at that head.\
I compared [`main` at `dd3d067a`](https://github.com/d-day/pisot-search/blob/dd3d067abf0c8c2104ad6912d029871d6a0b4cab/muse-resume/pipeline/enum_q.c).

## Where the verdict applies

A leaf fixes the integer polynomial $Q$.\
The mask records which cases can still have a completion.

A block groups roots for the arithmetic–geometric mean inequality (AM–GM).\
The pool contains all remaining pairs.

- **Ordinary A.15** (`3441–3455, 3513–3518`). Only an ordinary, non-raw leaf can set `leaf_ld_ok`. Both floating tests must propose before the sole `lf_rejects++`. With the switch on that increment requires `lf_exact_confirm`, including during sampling.
- **Shared tree** (`2712–2722, 3457–3480`). With tracking on, check each surviving A1 and B0 bit. With tracking off, check both. An empty tracked mask triggers a guard. The earlier whole-bound retry can replace `cm`. A.15 cannot recover an incorrectly dropped case.
- **Fixed factors** (`3783–3798, 3403–3434`). Nonempty `ENUM_Q_F` with `vb_on` and a single case activates `smode` even with empty `ENUM_Q_S`. Both `sm_leaf_rej++` exits use floating values and bypass this check. This path needs its own justification.
- **Other exits** (`2892–2897, 3475, 3496, 3505–3512, 4201–4217`). Degree one bypasses A.15. Whole-bound and sign tests can reject independently. A guard keeps a leaf at A.15 only.

## Proven under the A.15 premises

Assume the [unit-case residue identity](A15_17_astra_review.md#proven-identities) and distinct roots inside $(0,4)$ for any valid completion.\
Its positive root contributions must sum to the available mass $F_0$.

### Products

The check recomputes both products from integer coefficients.\
It needs no accuracy guarantee for a floating derivative or logarithm.

Use $y=2+z+z^{-1}$ and write $a=1$ in A and $a=0$ in B. Let $\delta$ be the case digit, $k=1,2$ for trace $-k$, $d=2t+2+a+\delta$, $x=|Q(0)|$ and $w=Q(4)$. Lines `2701–2711` check the endpoints against the same $Q$.

Each conjugate pair contributes $Q'(y)^2 y^{1+\delta}(4-y)^{1+a}$ to the derivative product. For a monic table divisor $h_m$, the determinant of multiplication by $Q'\bmod h_m$ equals the product of $Q'$ at its roots. Lines `2612–2657` build the transposed matrix in ascending powers and expand with the correct signs. Lines `2725–2739, 2754–2763` therefore give exactly

$$
P_m=|\operatorname{Res}(h_m,Q')|^2
|h_m(0)|^{1+\delta}|h_m(4)|^{1+a}.
$$

Here the resultant is the determinant above. The table lifts are distinct monic cyclotomic factors.

For all pairs, the squared derivative product of $Q$ alone is $L^{4-2t}\operatorname{disc}(Q)^2$. The endpoint products are $x/L$ and $w/L$. Thus `2741–2746, 2765–2774` calculate the scaled pair product directly.

$$
L^d P_{\rm pair}
=L^4\operatorname{disc}(Q)^2 x^{1+\delta}w^{1+a}.
$$

For a block of degree $e_m=2\deg h_m$, the nonzero integral resultant with the reversed completion gives a numerator product at least one. For the $R=2t-\sum e_m$ remaining roots it gives at least $L^{-d}$, since their factors' leading coefficients multiply to at most $L$.

AM–GM now requires

$$
F_0\ge b+\sum_m e_m P_m^{-1/e_m}
+R\left(\frac{\prod_m P_m}{L^dP_{\rm pair}}\right)^{1/R}.
$$

When $R=0$ all pairs already belong to blocks. Their product is $P_{\rm pair}$, so the code correctly omits the pool and skips the discriminant.

### Cases and comparison

The trace changes the mass alone.\
The exact test uses the following numerator at `2750–2751`, in agreement with `4070–4077`.

$$
L^2 F_0=2L(2t+\delta-k-a)-2E_1-L^2.
$$

A1 and B0 share this value. Lines `2778–2786` use the endpoint minimum $b=u/(2xw)$. In B1 the nonzero integer $P(-1)$ has the parity of $P(1)=-w$ and hence of $x$, giving the stronger even case.

| Case | $u$ |
| --- | --- |
| A0 | $2x$ |
| A1 | $w+x$ |
| B0 | $0$ |
| B1, odd $x$ | $2w$ |
| B1, even $x$ | $4w$ |

Lines `2573–2609` test integer powers monotonically, bracket by doubling and bisect. A floating seed changes the starting point only.

Each scaled term rounds down at $s=48$. The cap $2^{62}$ preserves a lower bound and disables an upper decision for a capped pool. Block terms cannot reach it since $P_m\ge1$ and $e_m\le6$.

For their integer sum $T$ and $A=2xw$, lines `2787–2803` require the strict inequality

$$
(TA+u2^s)L^2>(L^2F_0)2^s A.
$$

Division by the positive common factor gives $T/2^s+b>F_0$, impossible for any completion. Every live case must pass.

Adding one grid unit per uncapped term gives the upper test for refusal. An unresolved comparison keeps the leaf. A refusal says this bound failed to exclude a case, without establishing existence.

## Integer audit

I found no unchecked overflow in the new decision for the CLI range `3672–3677`, with either requested trace.\
The following bounds assume the source's 64-bit words and 128-bit intermediates.

- **A.12** (`2259–2333, 2658–2697`). I checked the modular Euclidean recurrence, including the sign $(-1)^{mn}$, leading power $m-\deg r$, zero remainder and constant divisor. The leading terms $L,tL$ are below every selected prime. I rely on A.12's distinct primes and modular arithmetic. I did not independently certify the prime generator.
- **Reconstruction.** With $S=\sum |Q_i|$, the Sylvester determinant has $t-1$ row norms at most $S$ and $t$ at most $tS$. The integer bit bound therefore puts twice the absolute discriminant below the modulus. The mixed-radix reconstruction of $\operatorname{Res}(Q,Q')/L$ takes the smaller of $V,M-V$, removing the sign. No A.12 floating log bound enters this calculation.
- **Word operations** (`2511–2565`). In base $B=2^{64}$ the largest multiply-add is $(B-1)^2+2(B-1)=B^2-1$. The final carry goes into a fresh slot. Unsigned subtraction detects borrow in the high half. Magnitudes include the signed minimum. Multiplication destinations are separate from inputs.
- **Sizes** (`2574–2581, 2703–2798`). Differentiation needs at most 68 magnitude bits. Checked operations cover Horner evaluation, division and matrix entries. At most 12 capped values fit in 66 bits. The 64 primes need at most 3,968 bits. The power comparison's early failure follows from the two operands' minimum word lengths.
- **Guards** (`2531, 2675, 2772, 2791–2812`). A word-count check can conservatively decline a fitting product. Overflow stays set through the decision. A guard returns `-2` and increments both `lf_exact_guard` and `lf_exact_undecided`. A tie returns `-1`. Neither rejects.

**Capacity** — Each block determinant has at most six terms of magnitude at most $2^{381}$, so its magnitude is below $2^{384}$. Both endpoint factors are at most seven. Each $P_m$ therefore fits in 780 bits.

The pool right side needs at most $11\cdot780+60\cdot54=11820$ bits. Even using 3,968 bits for the discriminant, the scaled denominator times a trial power needs at most $2\cdot3968+4\cdot17+2\cdot63+2\cdot127+3721=12105$ bits. Both leave ample room below 16,384 bits.

## Computer-assisted checks

I ran `python3 -m unittest analysis.test_lf_exact -v` on files extracted from the pinned head.\
All nine tests passed in 5.127 seconds, with no skips.

**Table** (`2503–2509, 2815–2822, 3845–3861, 4239`).\
Test `411–434` checks all eleven lifts by exact polynomial division.\
Startup builds the full table at every degree.

The diagnostic compares count, order, indices, degrees and active coefficients.\
Skipping large divisors happens later at `2429, 2727`.\
The diagnostic measures coefficient agreement only and never gates confirmation.

The flag is binary per invocation.\
Across pieces it counts mismatches because [`q_search.py:180–204`](https://github.com/d-day/pisot-search/blob/34352cfee7a8a35b7a8fca4dd27e17ce174e89ae/muse-resume/pipeline/q_search.py#L180-L204) and [`piece_store.py:414–419`](https://github.com/d-day/pisot-search/blob/34352cfee7a8a35b7a8fca4dd27e17ce174e89ae/cluster/piece_store.py#L414-L419) sum that field.

**Unchecked proposal division** (`2409–2434`).\
I bounded all 318 eligible degree/divisor combinations separately for $Q$ and $Q'$ with the intended table.\
All products and updates fit signed 128 bits.

To reproduce, represent coefficient $i$ by a vector supported at $i$ with weight $100000$ for $i=0$ and $2^{63}$ otherwise. For $Q'$ multiply weights by $t-i$ and drop the constant.

For each division step save $f=w_i$, then form $h_jf$ and $w_{i+j}-h_jf$ as vectors. Their absolute coordinate sums bound every input by linearity.

The largest bounds used 120 bits for $Q$ and 123 for $Q'$, both at $t=30$ with $h_{14}$.\
This check assumes the intended rounded table.\
A reported mismatch warrants investigation before relying on the proposal code.

## Measured results and limits

The local checks support the implementation on their inputs.\
They give no coverage claim for a completed search row.

- **Ordinary runs** (tests `606–628`). Four cells produced 2,020 confirmations and 229 output leaves with the same solutions on and off.
- **Injected failure** (tests `631–652`). Forcing proposals in B1 recovered all 87 otherwise lost leaves, with 605 confirmed rejections.
- **Off path** (`2495, 3513–3518, 3770–3773, 4237–4239`). Only literal `1` activates the check. The old rejection short-circuits and the new summary is silent when off. I verified the remaining C source against `main` outside the four diff hunks.
- **Byte comparisons** (tests `402–408, 606–625`). The test compares settings of one build and strips `elapsed`. The author's separate `main` comparison is reported at design `209–221`. I did not repeat it. Timing, bounded runs and sample paths preclude a universal byte guarantee (`3132, 3521–3525, 4203–4209, 4233`).

> [!CAUTION]
> The original numerical conditions remain open for switch-off rejections.\
> A.15 supplies no proof for fixed-factor exits, earlier mask deletions or past rows.\
> I ran no node or reference cell and assessed no version change.

## Re-check at `1b2fbd13`

**2026-12-31 · Fixed-factor bypass closed.**\
With `ENUM_Q_LF_EXACT=1`, both [step `4s` exits](https://github.com/d-day/pisot-search/blob/1b2fbd13254f6834ee75a2f9f9e6bd3e3cd53acf/muse-resume/pipeline/enum_q.c#L3506-L3514) require a floating rejection and exact confirmation.\
A failed divisibility proposal skips the bound.

**Division** (`2842–2854`). A zero remainder proves a repeated factor if the index is already in $S$.\
Otherwise move **all** remaining divisors from $F$ into $S$ to reach the unique branch for a squarefree $Q$.

The [design](https://github.com/d-day/pisot-search/blob/1b2fbd13254f6834ee75a2f9f9e6bd3e3cd53acf/docs/reviews/A15_lf_exact_design.md#L214-L220) correctly assumes complete coverage of feasible branches.\
[The caller](https://github.com/d-day/pisot-search/blob/1b2fbd13254f6834ee75a2f9f9e6bd3e3cd53acf/muse-resume/pipeline/factor_branch2.py#L107-L134) visits every subset, skips infeasible ones and emits constant remainders directly.\
One invocation cannot certify coverage.

**Scope** (design `192–193`). Activation also requires `vb_on` (`3793–3794, 3867`).\
The partition assumes matching sets, including the parser's eight-entry limit (`3870–3876`).

**Bound** (`2855–2871, 2705–2746`). Checked multiplication supplies the full degree, endpoints and first coefficient to the ordinary decision.\
Unknown fixed factors, excessive or inconsistent degree and repeated factors keep the leaf here.\
An unknown member outside $S$ cannot invalidate a known divisor or the full bound.

**Verification** (`analysis/test_lf_exact.py:710–857`). All 11 tests passed locally in 6.929 seconds.\
Only forced proposals rejected the extra 7 and 5 leaves.\
Even the stronger B1 term for even $x$ (`2778`) cannot initiate a rejection.\
Switch-off output matched the restored exits in both fixtures after removing `elapsed`.\
This experimental mode does not affect the $t=14$ row.
