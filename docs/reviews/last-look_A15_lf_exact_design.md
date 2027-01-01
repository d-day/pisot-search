# Item A.15: an exact re-check of the leaf factored rejection

*Design and code: Fable, 2026-12-31, for issue #940 step 5.
It answers the conditions in [A15_17_astra_review.md](A15_17_astra_review.md), item 15.*

*Fable wrote both the derivation and the code, so a review by Fable is not independent.
ASTRA reviewed the first version in `last-look_A15_951_astra_review.md` (PR #952): approve with conditions.*

*The [fixed-factor section](#fixed-factor-mode) answers ASTRA's one coverage finding and is new since that review.
ASTRA must review it before any proof use.*

> [!NOTE]
> **TL;DR** — With `ENUM_Q_LF_EXACT=1` the floating-point A.15 rejection only proposes.\
> Integer arithmetic then decides: confirmed rejects the leaf, anything else keeps it.\
> The switch is off by default, so the default search is unchanged.

> [!IMPORTANT]
> Nothing here has proof status yet.\
> The bound is ASTRA's and is proven. ASTRA approved the integer decision for ordinary leaves, with conditions.\
> The fixed-factor part is the author's and is unreviewed.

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

Fixed-factor mode has its own leaf test with two floating-point exits.
With the switch on both exits propose in the same way; see [Fixed-factor mode](#fixed-factor-mode).

### Counters

They are printed on the summary line only when the switch is on.

- **`lf_exact_proposed`:** floating-point rejections handed to the integer decision.
- **`lf_exact_confirmed`:** proposals proven; equal to `leaf_factored_rejects` when the switch is on.
- **`lf_exact_refused`:** proposals proven wrong. Any value above zero is a finding about the floating-point test.
- **`lf_exact_undecided`:** proposals kept without a decision. `lf_exact_guard` counts those where a guard fired.
- **`lf_exact_table_diff`:** `1` if the table that `lf_reject` rounds from cosines differs from the fixed integer table.

`proposed = confirmed + refused + undecided` always holds.

Fixed-factor mode adds `lf_exact_div`, the proposals of the kind "not coprime to $F$".
There `lf_exact_confirmed` equals `sm_leaf_rej`.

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

## Fixed-factor mode

ASTRA's review of the first version found that this mode bypassed the exact check.
This section routes its two exits through the check and gives the justification ASTRA asked for.

### What the mode is

A non-empty `ENUM_Q_F` with one case (A0, A1, B0 or B1) turns the mode on, also when `ENUM_Q_S` is empty, but only while `vb_on` is set (`ENUM_Q_VB` not `0`; `enum_q.c` 3793–3794, 3867).

`muse-resume/pipeline/factor_branch2.py` (lines 107–134) visits every subset $S$ of $F$, but it does not call `enum_q` for each one.
It skips a subset when $t_{\rm rem}<0$ or the remaining ceiling is not positive, and it emits a constant remainder ($t_{\rm rem}=0$) directly.
`enum_q` runs only for the remaining subsets.

The polynomial of a leaf is $Q=h_S\,Q_{\rm rem}$ with $h_S=\prod_{m\in S}h_m$.
`enum_q` enumerates $Q_{\rm rem}$, of degree $t$ and leading coefficient $L$; $Q$ has degree $t_{\rm full}=t+\deg h_S$.

In this mode `lf_reject` does not run.
The leaf test is step `4s`, and it rejects a leaf in two places, both in floating point.

| Exit | Floating-point test | Exact check |
| --- | --- | --- |
| Not coprime | $\lvert\operatorname{Res}(Q_{\rm rem},h_m)\rvert<0.5$, some $m\in F$ | Division by each $h_m$ |
| Bound | Factored bound $>F_0(1+10^{-7})$ | Decision above, for $h_SQ_{\rm rem}$ |

### The exit "not coprime"

The mode's rule is that $Q_{\rm rem}$ must be coprime to every $h_m$ with $m\in F$.
Each $h_m$ is irreducible, so a common factor means $h_m\mid Q_{\rm rem}$.

The exact check divides $Q_{\rm rem}$ by each table $h_m$ with $m\in F$, in checked `__int128`.
It confirms when a remainder is zero, and refuses when no $h_m$ divides and every $m\in F$ is in the table.

The rule itself drops no polynomial that the whole run needs, for two reasons.

- **$m\in S$:** then $h_m^2\mid Q$, so $Q$ has a repeated root. The search assumes simple roots, as ASTRA's bound does.
- **$m\in F\setminus S$:** then $Q=h_{S\cup\{m\}}\,(Q_{\rm rem}/h_m)$, a leaf of the run for $S\cup\{m\}$.

The second reason needs the caller to run every subset of $F$.
`factor_branch2.py` does; this file takes that as given and does not check it.

### The exit "bound"

The exact check builds $Q=h_SQ_{\rm rem}$ by checked integer multiplication.
It then runs the [integer decision](#the-integer-decision) on $Q$, with $t_{\rm full}$ for $t$, in the one case of the mode.

So a confirmed rejection is ASTRA's bound for $Q$ itself, with $x=|Q(0)|$, $w=Q(4)$ and $E_1$ taken from $Q$.
It does not depend on what the floating-point test computed.

$F_{0n}=2L(2t_{\rm full}+\delta-k-a)-2E_1(Q)-L^2$ is the same formula as for an ordinary leaf.
Step `4s` uses the same mass: its $E_1$ is $E_1(Q_{\rm rem})+L\,e_1(h_S)$, the coefficient of $Q$.

The floating-point bound of step `4s` has one block per $m\in S$ and pools the roots of $Q_{\rm rem}$.
The exact decision takes every table $h_m$ that divides $Q$ as a block, and adds the B1 parity term.

Both are instances of ASTRA's bound, which holds for any set of dividing blocks.
So the exact decision may reject a leaf that step `4s` would keep, but it is asked only about leaves step `4s` rejects.

### Guards in this mode

Each of these keeps the leaf and adds to `lf_exact_guard`, besides the [guards above](#guards).

- **Outside the table:** an $m\in S$ with $\deg h_m>3$ (no exact $h_S$), or an $m\in F$ outside the table when no table member divides.
- **Degree:** $t_{\rm full}>30$, or the degree of the product differs from the mode's own $t_{\rm full}$.
- **Squared factor:** $h_m\mid Q_{\rm rem}$ with $m\in S$ reaching the bound exit; $Q'$ then vanishes at a root of $h_m$.

A refused or undecided "not coprime" proposal keeps the leaf without the bound test.
The floating-point values that test would use are not valid after such a proposal.

## Claim levels

The table keeps proven, computer-assisted and measured claims apart.

| Claim | Level | Basis |
| --- | --- | --- |
| The bound | Proven | ASTRA's review, item 15 |
| Confirmed implies bound $>F_0$ | Proven, unreviewed | This file; author is Fable |
| Table equals the $h_m$ | Computer-assisted | Exact division of $z^m-1$, test (a) |
| C code matches this file | Computer-assisted | Tests (b) to (d), Python integers |
| Every proposal confirmed | Measured | Cells with $t\le10$ only |
| No change with the switch off | Measured | Ordinary cells, against `main` |
| Fixed-factor exits | Proven, unreviewed | This file, new section |
| Fixed-factor, switch off | Computer-assisted | Test (h), two cells |

ASTRA's review covers the second row for ordinary leaves and found no false confirmation.
It takes two inputs as given, and so does this file.

- **`A.12` residues:** `ld_res_mod` and the prime table. ASTRA relied on distinct primes and the modular arithmetic and did not certify the prime generator.
- **The live mask:** which of A1 and B0 are still live at a leaf of the shared tree. Proof credit needs a sound mask.

The proof also rests on ASTRA's bound, including the endpoint term and the premise of simple interior roots.
The fixed-factor rows add one more given: the caller runs every subset of $F$.

## What was checked

The author ran one test file and four sets of small ordinary cells; nothing ran on a node.
For fixed-factor mode the only runs are the two small cells inside the test file.

### The test file

`analysis/test_lf_exact.py` is one file, standard library only, and runs in about six seconds.

- **(a) Table:** the eleven $h_m$ in `enum_q.c` equal the ones derived from $\Phi_m$, and no other $m\ge3$ has degree at most 3.
- **(b) Arithmetic:** floor roots for any starting value (`nan` and `inf` included), block resultants and discriminants agree with Python integers. ASTRA's stress example gives $392$.
- **(c) Decisions:** 150 polynomials, confirmed, refused, tie and guard, agree with a Python reference; a grid of $2^{-200}$ never reverses a decision.
- **(d) Fail open:** exact ties, a repeated root, wrong $Q(4)$ or $Q(0)$, $F_0\le0$, no live case and an oversized discriminant all keep the leaf.
- **(e) to (g):** the switch is off unless the value is exactly `1`; on small cells the output is unchanged; the pipeline treats it as a research switch.

- **(h) Fixed-factor cells:** $F=\{3,4,5,7\}$ with $S$ empty and with $S=\{5\}$; both exits, with an injected fault in each.
- **(i) Fixed-factor decisions:** 40 products $h_SQ_{\rm rem}$ agree with the Python reference; the guards of this mode keep the leaf.

Test (f) patches a copy so that the floating-point test proposes to reject every leaf.
Without the switch that copy prints nothing; with it, every wrong proposal is refused and the run equals the unpatched one.

Test (h) uses the same copy with two faults in step `4s`.
One answers "not coprime" for every leaf; the other answers "bound above $F_0$" for every leaf the first test lets through.

| Cell | Leaves | Real rejections |
| --- | --- | --- |
| $S$ empty, $t_{\rm full}=5$ | 253 | 224 not coprime, 6 bound |
| $S=\{5\}$, $t_{\rm full}=6$ | 442 | 279 not coprime, 154 bound |

Both cells are B1, trace −1, $L=3$.
With the switch on and no fault, every real rejection is confirmed and the output and tree are unchanged.

With the switch off, the file prints the same bytes as a copy whose step `4s` is restored to its old three lines.

With either fault and no switch, the copy prints nothing.
With the switch, fault one leaves exactly the leaves that Python finds coprime to $F$ (29 and 163 refused).

Fault two leaves exactly the leaves whose bound Python finds at or below $F_0$ (16 and 4 refused).
That is 7 and 5 fewer than step `4s` keeps; all twelve have even $x$, where the exact decision adds the B1 parity term.

### Measurements

All runs in this table were on one laptop, with `gcc 15.2`, on ordinary cells of at most a few seconds.
"Same as `main`" means identical standard output and identical standard error apart from `elapsed=`.

These runs were made for the first version.
The project's rule is that such comparisons run through the dashboard harness, so none was added.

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

Nothing was measured for fixed-factor mode beyond test (h).
The job harness has no way to run this mode: no cluster code sets `ENUM_Q_F`.

## Open gaps

These limits hold until someone closes them.

- **Review is partial:** ASTRA reviewed the ordinary path at `34352cfe`. The fixed-factor section and its code are unreviewed.
- **Larger $t$ unmeasured:** confirmation rates and cost are measured for $t\le10$ only. The integers grow with $t$, so cost per proposal at $t=14$ is unknown.
- **Default path unchanged:** with the switch off, item 15 still has ASTRA's open conditions.
- **Fixed-factor mode, switch off:** test (h) compares it with a copy whose step `4s` is restored to the old three lines, on two cells. No build of `main` was compared.
- **Fixed-factor mode, measurements:** two cells with $t_{\rm full}\le6$ only; an $m$ outside the table is guarded, never certified.
- **Inherited inputs:** the `A.12` residues and the live mask are taken as given, as ASTRA wrote. The all-subsets premise of fixed-factor mode is too.
- **No reference-cell run:** the switch has not run on a node or on a reference cell.

## Before proof use

These are decisions for Drew under `PROOF-PATH`; none is taken here.

1. ASTRA reviews the fixed-factor section and its code, and its other conditions are met (`MATH-ROLE`).
2. A reference-cell run with the switch on and off shows the same answers and the counters at $t=13$ or $14$.
3. Making the switch the default changes what a proof row asserts, so it needs an `ENUM_Q_VERSION` decision.
