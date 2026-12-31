# Item A.15: an exact re-check of the leaf factored rejection

*Design and code: Fable, 2026-12-31, for issue #940 step 5.
It answers the conditions in [A15_17_astra_review.md](A15_17_astra_review.md), item 15.*

*Fable wrote both the derivation and the code, so a review by Fable is not independent.
ASTRA must review this file and the code before any proof use.*

> [!NOTE]
> **TL;DR** — With `ENUM_Q_LF_EXACT=1` the floating-point A.15 rejection only proposes.\
> Integer arithmetic then decides: confirmed rejects the leaf, anything else keeps it.\
> The switch is off by default, so the default search is unchanged.

> [!IMPORTANT]
> Nothing here has proof status yet.\
> The bound is ASTRA's and is proven; the integer decision below is the author's and is unreviewed.

## What ASTRA asked for

ASTRA approved the mathematical bound of item 15 and set conditions on the arithmetic.

- **Derivative products:** the products $\prod |Q'(y)|$ over the roots of each cyclotomic factor come from `long double` values at cosines. They must be certified.
- **Final comparison:** the pair product and the last comparison with $F_0$ are in double precision. A numerical rejection gets no proof credit until checked.
- **Repair:** use the eleven fixed integer polynomials, a small integer determinant, enclosures of each term, and keep uncertain or overflowing cases.

## What the switch does

The floating-point test `lf_reject` stays as it is and runs first.
When it and the certified-discriminant retry of `A.12` both reject, `lf_exact_confirm` decides again in integers.

| Outcome | Meaning | Leaf |
| --- | --- | --- |
| Confirmed | Bound proven above $F_0$ | Rejected |
| Refused | Bound proven not above $F_0$ | Kept |
| Undecided | Tie or guard | Kept |

- **Confirmed:** the bound is above $F_0$ in every live case.
- **Refused:** the bound is at or below $F_0$ in some live case.
- **Undecided:** the bound is too close to $F_0$ for the grid, or a guard fired.

A kept leaf goes on to the later filters, as any other leaf does.
So the switch can only add leaves to the output, never remove one.

### Counters

They are printed on the summary line only when the switch is on.

- **`lf_exact_proposed`:** floating-point rejections handed to the integer decision.
- **`lf_exact_confirmed`:** proposals proven; equal to `leaf_factored_rejects` when the switch is on.
- **`lf_exact_refused`:** proposals proven wrong. Any value above zero is a finding about the floating-point test.
- **`lf_exact_undecided`:** proposals kept without a decision. `lf_exact_guard` counts those where a guard fired.
- **`lf_exact_table_diff`:** `1` if the table that `lf_reject` rounds from cosines differs from the fixed integer table.

`proposed = confirmed + refused + undecided` always holds.

## The bound that is checked

This is the bound of ASTRA's review, in its notation.
$Q(y)=\sum_i Q_i y^{t-i}$ with $Q_0=L$ and $Q_i=(-1)^iE_i$; $x=E_t=|Q(0)|$ and $w=Q(4)$.
The case is $(a,\delta)$ with $a=1$ in A and $\delta\in\{0,1\}$, and the trace is $-k$.

$$
F_0 \;\ge\; \sum_m e_m P_m^{-1/e_m} \;+\; b_{\rm end} \;+\; R\left(\frac{\prod_m P_m}{L^4\operatorname{disc}(Q)^2\,x^{1+\delta}w^{1+a}}\right)^{1/R}.
$$

The sum runs over the table polynomials $h_m$ that divide $Q$, with $e_m=2\deg h_m$ and $R=2t-\sum_m e_m$.
The last term is left out when $R=0$.
The denominator is ASTRA's $L^dP_{\rm pair}$, since $P_{\rm pair}=\operatorname{disc}(Q)^2x^{1+\delta}w^{1+a}L^{4-d}$.

The block product is $P_m=|\operatorname{Res}(h_m,Q')|^2\,|h_m(0)|^{1+\delta}\,|h_m(4)|^{1+a}$.
The endpoint term is $b_{\rm end}=\delta/(2^a x)+a/(2^\delta w)$, plus $1/x$ in B1 when $x$ is even.

The bound holds for any set of dividing $h_m$, the empty set included.
With no block it is the plain AM–GM bound on all $2t$ roots.

## The integer decision

Every quantity in the bound is an integer or a ratio of integers, apart from the radicals.
The decision rounds each radical down to a grid of step $2^{-s}$, $s=48$, by integer power tests.

### The quantities

**Division.** For each of the eleven table entries with $\deg h_m\le t$, $Q$ is divided by the monic $h_m$ in `__int128`.
Each step is checked for overflow, and a zero remainder means $h_m\mid Q$ exactly.

**Block resultant.** Let $r=Q'\bmod h_m$, again by checked division.
Since $h_m$ is monic, $\operatorname{Res}(h_m,Q')=\prod_{h_m(y)=0}Q'(y)=\prod_{h_m(y)=0}r(y)$.

Multiplication by $r$ on $\mathbb{Z}[y]/(h_m)$ has the values $r(y_j)$ as eigenvalues.
So its determinant in the basis $1,y,y^2$ is that product.

The matrix is at most three by three; row $j$ holds $r\,y^j\bmod h_m$, with checked entries.
The determinant is expanded over its permutations in wide integers, so $N_m=|\operatorname{Res}(h_m,Q')|$ is exact.

**Discriminant.** $D=|\operatorname{Res}(Q,Q')|/L=|\operatorname{disc}Q|$ is an exact integer, as described [below](#the-exact-discriminant).

**The mass.** From $F_0=2(2t+\delta-k-a-E_1/L)/L-1$,

$$
F_0=\frac{F_{0n}}{L^2},\qquad F_{0n}=2L(2t+\delta-k-a)-2E_1-L^2 .
$$

**The endpoint term.** $b_{\rm end}=u/(2xw)$ with $u=w+x$ in A1, $u=2x$ in A0, $u=0$ in B0, and $u=2w$ or $4w$ in B1 for odd or even $x$.

### Rounding the radicals down

For a block, let $\tau_m$ be the largest integer with

$$
\tau_m^{\,e_m}\,P_m\;\le\;(e_m2^s)^{e_m}.
$$

Then $\tau_m/2^s\le e_mP_m^{-1/e_m}<(\tau_m+1)/2^s$.
For the pool, with $\mathrm{Den}=L^4D^2x^{1+\delta}w^{1+a}$, let $\tau_R$ be the largest integer up to $2^{62}$ with

$$
\tau_R^{\,R}\,\mathrm{Den}\;\le\;(R\,2^s)^R\prod_mP_m .
$$

Then $\tau_R/2^s$ is at most the pool term, and the pool term is below $(\tau_R+1)/2^s$ unless $\tau_R$ hit the cap.

The test "$\tau^e\cdot\mathrm{den}\le\mathrm{rhs}$" is true at $\tau=0$ and, once false, stays false as $\tau$ grows.
So the largest $\tau$ is well defined.

The code finds it by doubling steps and bisection from a floating-point starting value.
The starting value changes only the number of steps, never the result.

### The comparison

Let $T$ be the sum of the $\tau$ values, $n$ their number and $A=2xw$.

**Confirmed.** The case is excluded when

$$
(T\,A+u\,2^s)\,L^2\;>\;F_{0n}\,2^s\,A .
$$

All factors are positive, so dividing by $2^sAL^2$ gives $T/2^s+b_{\rm end}>F_0$.
The bound is at least $T/2^s+b_{\rm end}$, so the bound exceeds $F_0$ and no Pisot polynomial of this case has this $Q$.
A leaf is rejected only when this holds for every live case.

**Refused.** If no $\tau$ was capped and $((T+n)\,A+u\,2^s)\,L^2\le F_{0n}\,2^s\,A$, then the bound is below $(T+n)/2^s+b_{\rm end}\le F_0$.
The bound does not exclude the case, so the proposal was wrong.

**Undecided.** Otherwise the bound lies within $n\,2^{-48}$ of $F_0$, with $n\le12$.
The leaf is kept.

The floating-point test asks for a margin of $10^{-7}F_0+10^{-10}$, about $10^{4}$ grid widths or more.
So a tie means the floating-point value was wrong by about that much.

### Guards

Each of these keeps the leaf and adds to `lf_exact_guard`.

- **Range:** $t$ outside $1..30$, $E_0\ne L$, $x<1$ or $w<1$.
- **Consistency:** $Q(4)$ recomputed from the coefficients differs from the value passed in, or the last coefficient differs from $x$.
- **No case:** no live case, or $F_{0n}\le0$.
- **Zero:** $N_m=0$ (a repeated root at a cyclotomic factor) or $D=0$.
- **Size:** an overflow in a checked `__int128` step, a wide integer above $2^{16384}$, or a discriminant that needs more than the 64 primes.

Wide integers are fixed arrays of 256 limbs with a sticky overflow flag that is read before each decision.

## The exact discriminant

`A.12` already computes $\operatorname{Res}(Q,Q')$ modulo primes (`ld_res_mod`) to bound $\log|\operatorname{disc}Q|$ from above.
The exact decision uses the same residues and rebuilds the integer.

1. **Size.** With $S=\sum|Q_i|$, Hadamard gives $|D|\le|\operatorname{Res}(Q,Q')|\le t^tS^{2t-1}<2^B$, where $B=t\,\mathrm{bits}(t)+(2t-1)\,\mathrm{bits}(S)$ and $n<2^{\mathrm{bits}(n)}$. Only integers are used.
2. **Primes.** Take the first $k$ primes of `A.12`'s table with $61k\ge B+1$. Each is checked to exceed $2^{61}$, so their product $M$ exceeds $2^{B+1}>2|D|$.
3. **Residues.** $D\bmod p=\operatorname{Res}(Q,Q')\cdot L^{-1}\bmod p$. $L<p$, so the inverse exists.
4. **Rebuild.** Garner's mixed-radix form gives $V=D\bmod M$ in $[0,M)$. Since $|D|<M/2$, $|D|$ is $V$ or $M-V$, whichever is below $M/2$.

If every residue is zero then $M\mid D$ and $|D|<M/2$, so $D=0$; the guard fires.

## Claim levels

The table keeps proven, computer-assisted and measured claims apart.

| Claim | Level | Basis |
| --- | --- | --- |
| The bound | Proven | ASTRA's review, item 15 |
| Confirmed implies bound $>F_0$ | Proven, unreviewed | This file; author is Fable |
| Table equals the $h_m$ | Computer-assisted | Exact division of $z^m-1$, test (a) |
| C code matches this file | Computer-assisted | Tests (b) to (d), Python integers |
| Every proposal confirmed | Measured | Cells with $t\le10$ only |
| No change with the switch off | Measured | Byte comparison with `main` |

The proof of the second row rests on two things outside this file.
One is ASTRA's bound, including the endpoint term and the premise of simple interior roots.
The other is `ld_res_mod` and the prime table of `A.12`, reviewed by Opus but not by ASTRA.

## What was checked

The author ran one test file and four sets of small cells; nothing ran on a node.

### The test file

`analysis/test_lf_exact.py` is one file, standard library only, and runs in about five seconds.

- **(a) Table:** the eleven $h_m$ in `enum_q.c` equal the ones derived from $\Phi_m$, and no other $m\ge3$ has degree at most 3.
- **(b) Arithmetic:** floor roots for any starting value (`nan` and `inf` included), block resultants and discriminants agree with Python integers. ASTRA's stress example gives $392$.
- **(c) Decisions:** 150 polynomials, confirmed, refused, tie and guard, agree with a Python reference; a grid of $2^{-200}$ never reverses a decision.
- **(d) Fail open:** exact ties, a repeated root, wrong $Q(4)$ or $Q(0)$, $F_0\le0$, no live case and an oversized discriminant all keep the leaf.
- **(e) to (g):** the switch is off unless the value is exactly `1`; on small cells the output is unchanged; the pipeline treats it as a research switch.

Test (f) patches a copy so that the floating-point test proposes to reject every leaf.
Without the switch that copy prints nothing; with it, every wrong proposal is refused and the run equals the unpatched one.

### Measurements

All runs were on one laptop, with `gcc 15.2`, on cells of at most a few seconds.
"Same as `main`" means identical standard output and identical standard error apart from `elapsed=`.

| Runs | Proposals | Result |
| --- | --- | --- |
| 31 cells, trace −2, $t=6..10$, `-O2` | 3,968 | Same as `main`; all confirmed |
| 6 cells, trace −1, $t=7..8$, `-O2` | 16,711 | Same as `main`; all confirmed |
| 50 cells, trace −1, $t=5..8$, `-O1` | 139,033 | All confirmed |
| Same 50 cells, patched copy | 157,464 | 139,033 confirmed; 18,431 refused |

In every run `lf_exact_undecided`, `lf_exact_guard` and `lf_exact_table_diff` were `0`.
In the patched runs the 18,431 refused proposals were exactly the leaves the unpatched run prints.

A fault that made the floating-point bound 100 times too large changed nothing on six cells.
Every leaf there that has a cyclotomic factor is rejected anyway, so the patched copy uses the stronger fault.

Time with the switch on was within the noise of repeated runs (for example `0.41 s` off and `0.47 s` on for 3,327 confirmations).

## Open gaps

These limits hold until someone closes them.

- **No independent review:** ASTRA has not seen this file or the code.
- **Larger $t$ unmeasured:** confirmation rates and cost are measured for $t\le10$ only. The integers grow with $t$, so cost per proposal at $t=14$ is unknown.
- **Default path unchanged:** with the switch off, item 15 still has ASTRA's open conditions.
- **Fixed-factor mode:** the leaf test of fixed-factor mode (`ENUM_Q_F` with `ENUM_Q_S`, step `4s` in `enum_q.c`) is a different code path and is not covered.
- **Inherited inputs:** the live-case mask of the shared A1B0 tree and `A.12`'s modular resultant are used as given.
- **No reference-cell run:** the switch has not run on a node or on a reference cell.

## Before proof use

These are decisions for Drew under `PROOF-PATH`; none is taken here.

1. ASTRA reviews this file and the code (`MATH-ROLE`).
2. A reference-cell run with the switch on and off shows the same answers and the counters at $t=13$ or $14$.
3. Making the switch the default changes what a proof row asserts, so it needs an `ENUM_Q_VERSION` decision.
