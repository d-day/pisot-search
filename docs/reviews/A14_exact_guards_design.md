# A.14 repair: exact confirmation of the derivative-chain guards

> [!CAUTION]
> **TL;DR — research switch, off by default, not approved for proof use.**\
> `ENUM_Q_A14_EXACT=1` makes the double-precision guards of the derivative chain only *propose* an exclusion.\
> Integers then prove it, or the candidate is kept. Four exceptions apply from the outset:
>
> - **`unc`.** Below a parent the certificate could not decide, outside the size limits, and in fixed-factor mode, the double decision stands without a proof. Each case is counted.
> - **Certificate domain.** The proofs assume $t\le30$, $L\le10^5$ and the inherited premises listed below. They prove nothing about those premises.
> - **Exclusions the double code never proposed.** A node whose ancestor is proved to lack a full set of roots is pruned (`P`). A slice whose exact $F_0$ is not positive is skipped.
> - **Other float decisions stay.** Energy, lattice, Toeplitz, cube-pair, moment and leaf cuts are not covered. A candidate this switch keeps can still be dropped by one of them.

Author: `math-fable` (Claude Fable 5.2), 2026-12-31, updated 2027-01-01, for [#940](https://github.com/d-day/pisot-search/issues/940) step 4b.\
It implements the repair ASTRA set out in its second review of A.14 (PR #946, `A14_astra_second_review.md`).

The author wrote both the code and these proofs, so nothing here is an independent check.\
ASTRA must review this document and the code before any proof use (`MATH-ROLE`).

Code: the `a14x_*` block in [`enum_q.c`](../../muse-resume/pipeline/enum_q.c), placed just before `rec()`, and the `_a14x_*` functions in [`q_search.py`](../../muse-resume/pipeline/q_search.py).

## Changes after ASTRA's review (#961)

ASTRA reviewed the first version at `94694442` ([review](A14_exact_astra_review.md), PR #961) and rejected proof use.\
This version answers its three High findings. None of the answers has been reviewed.

| Finding | Repair | Test |
|---|---|---|
| High 1 | No clipped bound proves | `test_h_clipped_*`, `test_h_replay_*` |
| High 1 | Coefficient box `X` | `test_h_coefficient_box` |
| High 2 | Integer prime count | `test_h_multiple_root_*` |
| High 3 | Ten more sites, part 2 | `test_i` to `test_m` |
| High 3 | Split bounds in integers | `test_n_split_bounds` |

- **High 1, bounds at $2^{62}$.** A Newton bound that is not below $2^{62}$ is now no bound. The upper tail starts from a proved bound only: the box `X` when it is below $2^{62}$, then `N`, `M`, `C` and `E`. With none, the upper side is `unc` and the range does not move. The replay refuses a bracket bound whose saturated value would exclude more than the bracket does.
- **High 1, the review's $t=30$ case.** The proposal $[1,2^{62}+1023]$ used to be confirmed from a bound clipped to $2^{62}$, although $E_{11}>2^{62}$ is valid. It is now `unc`, and the review's record line fails the replay.
- **High 2, `D`.** The number of primes comes from exact bit lengths, not from `log2l`. See `D` below.
- **High 3.** The four paths the review named, the floors and the final route now pass through an exact check. See [Part 2](#part-2-the-other-double-decisions-of-the-chain) and [the gap list](#the-gaps-astra-named-status).
- **Wording.** The opening, the C comments and the Python switch comment now state the exceptions. The stale `1e-12` comment at the lifted bound is corrected to `1e-9`.

## What the switch covers

The switch covers sixteen sites in `enum_q.c` and three bounds in `q_search.py`.\
With the switch unset, or set to anything but the exact text `1`, none of the new code runs.

### Part 1: root brackets

These are the three sites the second review named.

| Site | Double rule | Counters |
|---|---|---|
| Range of `E_n` | rounding by `1e-7` | `a14x_lo`, `a14x_hi` |
| Leaf sign | threshold `1e-13` | `a14x_leaf` |
| Root finder | three tests | `a14x_brk`, `a14x_near4`, `a14x_gap` |

- **Range.** The ends are `floor(low*L + 1e-7) + 1` and `ceil(high*L - 1e-7) - 1`.
- **Leaf sign.** `hv[i] + c` is compared with `±1e-13`.
- **Root finder.** A bracket must change sign, the last root must be below `4 - 1e-10`, and two roots must be `1e-8` apart.

### Part 2: the rest of the chain

These are the paths of High 3.

| Site | Double rule | Counters |
|---|---|---|
| First coefficient | AM-GM start, ceiling, re-check | `a14x_e1` |
| $F_0$ and floors | sign of $F_0$, reciprocal floors | `a14x_f0` |
| Lifted bounds | range ends before the loop | `a14x_lift` |
| End products | `Q0_max`, `Q4_max` below a floor | `a14x_prod` |
| Shifted Newton | `Ewn > ewn_cap` | `a14x_wnew` |
| Variance | `V`, `Qsum` at most `1e-12` | `a14x_var` |
| Shifted size | `abs_au > u_mag + 1e-6` | `a14x_umag` |
| Tail sums | `ph2`, `ph4` below `req` | `a14x_tail` |
| Whole, inner level | `lb` above `F0` | `a14x_whole` |
| Whole, leaf | the same | `a14x_wleaf` |

### Split bounds

`q_search.py` puts bounds on $E_1,\dots,E_K$ before `enum_q` starts.\
With the switch on, three float bounds are compared with integer forms: the first $E_1$, and the ends from `_emax` and `_emax_prefix`.

### Not covered

These decisions in `enum_q.c` are made in floating point with the switch on, exactly as with it off.

- **A.6.** Energy LP (`vb_*`, `ck_c_interval*`, `ck_range_cut`), tail penalty (`tp_*`), lattice (`lat_*`), endpoint (`ep_*`), Toeplitz and Levinson.
- **Other cuts.** Cube-pair (`cpa`, `cpp`), the ASTRA moment prune, $\Phi_3$ forcing (`force_q1_zero`) and the leaf AM-GM cut `lf_reject`, which has its own exact check (#951).
- **Derived doubles.** `cur_q0_lb_term`, `cur_q4_lb_term`, `cur_q_lb_A1` and `cur_q_lb_B0` are read only by the energy code.
- **Fixed-factor mode** (`ENUM_Q_F`, `ENUM_Q_S`). Part 2 certifies nothing there.

## Claim levels

Each statement in this document has one of four levels.

- **Proven (by the author, unreviewed).** The lemma, the enclosure, the rule for "kept with a proof", each certificate of part 1, each exact test of part 2 given its premise, and the size bounds of the integer arithmetic.
- **Inherited (not re-proved here).** The root premise, the floors on $|Q(0)|$ and $Q(4)$, the whole-polynomial inequality with its two discriminant caps, the exclusive ceiling, and the exact leaf bound of #951.
- **Computer-assisted.** `analysis/test_a14_exact.py` compares the compiled decisions with Python integers, on ASTRA's four inputs and on built edge cases. `analysis/a14_exact_mutants.py` shows that 48 wrong changes to the code each fail a test.
- **Measured.** Nothing on search cells. A run over grid cells needs the dashboard harness and is proposed in the pull request.

Open items are in [the gap list](#the-gaps-astra-named-status) and in [Limits](#limits-and-open-items).

## Setting and premise

Write $E_0=L$ and let $E_1,\dots,E_t$ be the coefficients, so $Q(x)=\sum_{j=0}^{t}(-1)^jE_jx^{t-j}$.\
`rec()` works with the scaled derivatives

$$
G_d(x)=\sum_{j=0}^{d}(-1)^j\binom{t-j}{d-j}E_jx^{d-j},\qquad G_t=Q,\qquad G_n'=(t-n+1)\,G_{n-1}.
$$

**Premise (inherited, not re-proved here).** Every polynomial the search must keep has `t` distinct real roots in the open interval $(0,4)$.\
The second review states this as proven for the ordinary modes.

By Rolle's theorem each $G_d$ then has $d$ distinct real roots in $(0,4)$.\
So a prefix $E_1,\dots,E_n$ may be dropped once $G_n$ is shown **not** to have $n$ distinct real roots in $(0,4)$.

At level $n$ put $k=n-1$ and $H=G_n-(-1)^nE_n$, the part of $G_n$ that does not hold the unknown.\
Then $H'=(t-k)\,G_k$, and $H$ depends only on the prefix.

## The mathematics of part 1

One lemma turns a sign change of $G_k$ into a condition on $E_n$. The rest makes that condition exact.

### Lemma (critical values)

Let $0\le a<b\le4$ and suppose $G_n$ has $n$ distinct real roots.\
If $G_k(a)>0>G_k(b)$ then $\max_{[a,b]}G_n>0$. If $G_k(a)<0<G_k(b)$ then $\min_{[a,b]}G_n<0$.

*Proof.* Take the first case. $G_n'=(t-k)G_k$ changes sign from plus to minus on $[a,b]$, so it has a root $\rho\in(a,b)$ at which $G_n$ has a strict local maximum. The $n$ roots of $G_n$ are simple, so by Rolle its $k$ critical points lie one in each of the $k$ open gaps between consecutive roots, and none is a root. In the gap that holds $\rho$ the sign of $G_n$ is constant and $\rho$ is the only critical point, so $|G_n|$ has its maximum over the gap at $\rho$. If $G_n$ were negative there, $\rho$ would be a minimum of $G_n$, against the strict local maximum. Hence $G_n(\rho)>0$ and $\max_{[a,b]}G_n\ge G_n(\rho)>0$. The second case is the same with signs reversed. ∎

### Enclosure of the critical value

Let $w=b-a$ and $M_1=\sum_{j<k}(k-j)\,|c_j|\,4^{k-j-1}$, where $c_j$ is the coefficient of $x^{k-j}$ in $G_k$. Then $M_1\ge\max_{[0,4]}|G_k'|$.

For $x\in[a,b]$: $|G_k(x)|\le|G_k(a)|+wM_1$, so $|H(x)-H(a)|\le(t-k)\,w\,(|G_k(a)|+wM_1)=:R$.\
Since $a\in[a,b]$, this gives $H(a)\le\max_{[a,b]}H\le H(a)+R$ and $H(a)-R\le\min_{[a,b]}H\le H(a)$.

Both ends are rational numbers with denominator $2^{61n}$, computed exactly.

### From a bracket to integers

A **bracket** is a pair of grid points $a<b$ (multiples of $2^{-61}$ in $[0,4]$) where the exact integer values of $G_k$ have strictly opposite signs.\
By the lemma, each bracket gives a necessary condition on $E_n$.

| Bracket | Condition | Excluded |
|---|---|---|
| maximum, $n$ even | $E_n>-\max H$ | $E_n\le\lfloor-(H(a)+R)\rfloor$ |
| minimum, $n$ odd | $E_n>\min H$ | $E_n\le\lfloor H(a)-R\rfloor$ |
| maximum, $n$ odd | $E_n<\max H$ | $E_n\ge\lceil H(a)+R\rceil$ |
| minimum, $n$ even | $E_n<-\min H$ | $E_n\ge\lceil-(H(a)-R)\rceil$ |

The condition is **met** at $E_n$ when the sign of $G_n(a)=H(a)+(-1)^nE_n$ is already the right one: positive at a maximum bracket, negative at a minimum bracket.\
That is an exact statement about one point, and it needs no lemma.

An integer between the two is **undecided at this bracket**.\
This is how the integer boundary is handled: an upper end of $m+5\cdot10^{-8}$ gives $\lceil\cdot\rceil=m+1$, so only $E_n\ge m+1$ is excluded and $m$ stays.

The code narrows a bracket to at most 128 grid steps, and to 2 steps when an integer lies inside the enclosure.

### When a candidate is kept with a proof (`GOOD`)

Suppose all $k$ brackets are found, with $b_{i-1}<a_i$, signs that alternate, the last one a minimum, every condition met at $E_n\ge1$, and $G_n(4)>0$ exactly.

Then there are points $\xi_1<\dots<\xi_k$ in $[0,4]$ with $\operatorname{sign}G_n(\xi_i)=(-1)^{n-i}$. Also $\operatorname{sign}G_n(0)=(-1)^n$ and $G_n(4)>0$, so $\xi_1\ne0$ and $\xi_k\ne4$. The signs at $0,\xi_1,\dots,\xi_k,4$ alternate strictly, which gives $n$ sign changes in $n$ disjoint open intervals inside $(0,4)$. So $G_n$ has $n$ distinct real roots in $(0,4)$. ∎

This direction does not use the lemma, and it does not need the brackets to be the "right" ones.

### Certificates for an exclusion (`BAD`)

Each certificate proves that $G_n$ does not have $n$ distinct real roots in $(0,4)$.

- **`C` bracket.** The table above.
- **`N` strict Newton.** For distinct real roots Newton's inequality is strict: $E_nE_{n-2}\,n(t-n+2)<E_{n-1}^2\,(n-1)(t-n+1)$. A candidate that fails it is excluded.
- **`M` strict Maclaurin.** For distinct positive roots, $E_n^{\,n-1}L\binom t{n-1}^n<E_{n-1}^{\,n}\binom tn^{n-1}$. The failing set is an upper tail, found by bisection.
- **`E` end point.** $G_n(4)\le0$, as an exact integer. The leading coefficient is positive, so all roots below 4 would force $G_n(4)>0$.
- **`Z` zero.** $E_n<1$: positive roots force $E_n>0$.

Three more certificates cover the box, a double root and the ancestors.

- **`X` coefficient box.** $E_n\ge L\binom tn4^n$. Roots in $(0,4)$ give $0<e_n(y)<\binom tn4^n$, so $E_n=Le_n(y)<L\binom tn4^n$. Used only when $L\binom tn4^n<2^{62}$; for $t=14$, $L\le120$ it is below $2^{33}$.
- **`D` double root.** $\operatorname{Res}(G_n,G_n')=0$. Hadamard on the Sylvester matrix gives $|\operatorname{Res}|\le S^{2n-1}n^n$, with $S$ the sum of absolute coefficients ($n-1$ rows of norm at most $S$, $n$ rows at most $nS$). With $b(\cdot)$ the bit length, $S<2^{b(S)}$ and $n<2^{b(n)}$. Each `leaf_disc` prime is above $2^{61}$, so $m$ primes with $61m\ge(2n-1)b(S)+n\,b(n)$ have a product above $|\operatorname{Res}|$. If the resultant is zero modulo all of them, it is zero. $S$ is summed exactly; more than 64 primes, or an overflow, gives no result.
- **`P` parent.** An ancestor $G_j$, $j<n$, has one of the certificates above. By Rolle no descendant can have all its roots real, distinct and in $(0,4)$. `P1:1` is $E_1\notin[1,4tL)$, the root of $G_1$ outside $(0,4)$.

`D` is tried only when an integer lies inside an enclosure.\
If the critical value is exactly an integer $m$, then $E_n=m$ gives a double root and `D` settles it.

## How the code uses part 1

The code gives each candidate a status and acts on it at the three sites.

### Statuses

A candidate is a level $n$ with a prefix and one value of $E_n$.

| Status | Meaning | Effect |
|---|---|---|
| `GOOD` | all roots proved | kept (`refu`) |
| `BAD` | one certificate above holds | excluded (`conf`) |
| `UND` | neither proved | kept (`unde`) |
| `UNC` | no certificate attempted | double decision stands (`unc`) |

`GOOD` means that $G_n$ is proved to have $n$ distinct real roots in $(0,4)$.

### Site 1: the range

The double code proposes $[f_{\min},f_{\max}]$.\
The hook proves a lower tail and an upper tail excluded, then walks single integers toward the proposal.

1. **Tails.** The best `C` bound from the brackets (the binding one first, then all), `E` from the integer $H(4)$, `N`, and `M`. The upper tail starts from `X` when that is below $2^{62}$; without any certificate the upper side is `unc` and keeps the proposal.
2. **Single steps.** Each integer between a tail and the proposal gets its own status, at most 64 per side. The first one that is not `BAD` becomes the new end of the range.
3. **Rebuild.** If brackets are missing and the parent is `GOOD`, its roots are isolated exactly: one root of $G_k$ in each gap between $0$, the parent's brackets and $4$. The tails are then read again.
4. **Node prune.** If a status comes back with certificate `P`, the whole node is excluded.

The range is never narrowed below the proposal.\
Step 4 is an exclusion the double code did not propose; it carries its own certificate and its own record line.

### Sites 2 and 3: the leaf sign and the root finder

When the double code rejects a candidate $E_n$, the hook asks for its status.\
`GOOD` and `UND` keep it. `BAD` confirms the rejection.

After a kept bracket failure, the roots passed to the next level are rebuilt from exact sign changes (`a14x_fix_rr`).\
These roots only steer later proposals; no certificate depends on them.

The hook sits after both the scalar and the AVX2 root finder.

### The `UNC` rule, a deliberate limit

"Undecided means keep" holds for `UND`.\
It does **not** hold in two cases, where the double decision is left in place and counted as `unc`:

- **Sizes.** $t>32$, $n>30$, or a prefix coefficient below 1 or at least $2^{62}$. `main` refuses $t>30$, so in a run only the coefficient size can apply.
- **Below a parent that is not `GOOD`.** Brackets are missing and the parent is `UND` or `UNC`, so exact isolation has no proved starting point.

A derivative bound that does not fit gives no bracket. The candidate then follows the second case, or ends `UND` (kept) when the parent is `GOOD` and the rebuild fails.

Keeping every integer in the second case could mean keeping up to the Newton bound, so the code stops short of it.\
**A run with any `a14x_*_unc` above zero is not certified.**

In the unit tests a part 1 `unc` arises only through the size guard. On cells it has not been measured.

## Part 2: the other double decisions of the chain

Each part 2 site keeps the inequality the double code uses and replaces only the comparison.\
The double test stays as the proposal; an integer test then confirms it, refuses it or cannot decide.

| Result | Meaning | Effect |
|---|---|---|
| `conf` | the integer test holds | excluded |
| `refu` | the integer test fails | kept |
| `unde` | overflow or missing input | kept |
| `unc` | fixed-factor mode | double decision stands |

### Premises of part 2

These are inherited. Part 2 proves only that each comparison is exact under them.

- **Roots.** The premise above. Then $y_i\in(0,4)$, $w_i=4-y_i\in(0,4)$ and $u_i=2-y_i\in(-2,2)$ are real.
- **Floors.** A polynomial kept in the current mode and case has $|Q(0)|\ge q_0$ and $Q(4)\ge q_4$ for the integer floors the double code holds. The base floor is 1, or 2 for the even-parity case.
- **$F_0$.** A kept polynomial has an extra term below $F_0$: $1/(b\,|Q(0)|)<F_0$ or $1/(b\,Q(4))<F_0$ with $b=1$ (`B1`, `A0`) or $b=2$ (`A1`). In particular $F_0>0$.
- **Whole polynomial.** The inequality under "Whole polynomial" below, with the Hermite and Schur caps on the discriminant.
- **Ceiling.** The caller's ceiling is an exclusive end for $E_1/L$.

### Notation

`rec()` holds three exact integer sequences: $E_j=Le_j(y)$, $EW_j=Le_j(w)$ and $AU_j=(-1)^jLe_j(u)$.\
They give $|Q(0)|=E_t=\sum_j2^{t-j}AU_j$ and $Q(4)=EW_t=\sum_j(-1)^j2^{t-j}AU_j$.

Write $C_j=\binom tj$, $m=t-n$, and $N=L^2F_0$, an integer:

$$
N=2L\,(2t+\delta-\mathrm{trace}_k-a)-2E_1-L^2,
$$

with $a=1$ in the `A` modes and $\delta=1$ in `A1`, `B1` and `A1B0`. This is the double formula for `cur_F0` multiplied by $L^2$.

### First coefficient (`e1`)

The double code starts the $E_1$ loop at `ceil(t L (q/L)^(1/t) - 1e-9)`, stops it at the ceiling with a `1e-12` margin, and re-checks $E_1$ and $EW_1$ against the floors of each slice.

**Test.** For a sum $x$ ($E_1$ with $q=q_0$, or $EW_1=4tL-E_1$ with $q=q_4$): excluded when $x^t<q\,t^tL^{t-1}$.

*Proof.* The $t$ positive numbers $y_i$ have sum $E_1/L$ and product $|Q(0)|/L$. By AM-GM $|Q(0)|/L\le(E_1/(tL))^t$, so $|Q(0)|\ge q$ forces $E_1^t\ge q\,t^tL^{t-1}$. The same holds for $w_i$ with $EW_1$ and $Q(4)$. ∎

- **Start (`b`).** The failing set is a lower tail in $E_1$. The proposed start $g$ stands when $g-1$ fails. Otherwise the start steps down, at most 64 times, then falls back to 1.
- **Ceiling (`c`).** The loop goes on exactly when $E_1\cdot\mathrm{cden}<\mathrm{cnum}\cdot L$, with the ceiling read from the command line as the fraction $\mathrm{cnum}/\mathrm{cden}$.
- **Top (`T`) and final route (`F`).** $E_1\ge4tL$ is excluded since $t$ roots below 4 have a sum below $4t$. The route `k == t` is reached for $t=1$ only, and then tests $E_1\ge4L$.

### $F_0$ and the floors (`f0`)

The double code skips a slice when `cur_F0 <= 0.0` and derives floors as `floor(1/(b F0 (1 + 1e-9))) + 1`.

**Sign (`f`).** The slice is skipped exactly when $N\le0$. When the double sign was wrong, `cur_F0` is set to $N/L^2$.

A slice with $N\le0$ whose double $F_0$ came out positive is skipped too. The double code did not propose that exclusion.

**Floors (`q`).** For $N>0$ the exact floor is $\lfloor L^2/(bN)\rfloor+1$.

*Proof.* $1/(bX)<F_0=N/L^2$ with $X$ a positive integer gives $X>L^2/(bN)$, so $X\ge\lfloor L^2/(bN)\rfloor+1$. ∎

A double floor above the exact one is refused and lowered to it; a smaller one is left, since a smaller floor is still a floor.\
`B0` takes no floor from $F_0$. In `A1B0` the exact floor replaces `cur_qfA`, and the shared floor is the smaller of it and 2.

### End products (`prod`)

The double code forms `Q0_max` and `Q4_max` with `pow_int` and compares them with a floor minus `1e-12`.

**Test.** With $x=E_n$, $x'=E_{n-1}$ (or $EW_n$, $EW_{n-1}$): excluded when $x^{m+1}C_{n-1}^{\,m}<q\,x'^{\,m}C_n^{\,m+1}$.

*Proof.* Put $p_j=e_j/C_j$. Newton's inequalities $p_j^2\ge p_{j-1}p_{j+1}$ for positive real numbers make the ratio $p_{j+1}/p_j$ non-increasing, so $p_t\le p_n(p_n/p_{n-1})^m$. With $|Q(0)|=Lp_t$ this gives $|Q(0)|\le E_n^{m+1}C_{n-1}^m/(E_{n-1}^mC_n^{m+1})$. If that bound is below $q$, the floor cannot be met. ∎

In `A1B0` each case bit is tested against its own floor (`cur_qfA`, and 2 for `B0`), at both ends.

### Shifted Newton (`wnew`)

The double code rejects when `Ewn > Ewn1*Ewn1/Ewn2 + 1e-12`.

**Test.** Excluded when $EW_n\,EW_{n-2}\,C_{n-1}^2>EW_{n-1}^2\,C_n\,C_{n-2}$.\
This is the failure of Newton's inequality $p_{n-1}^2\ge p_np_{n-2}$ for the real numbers $w_i$, cross-multiplied.

### Variance (`var`)

At $n=2$ the double code rejects when `V <= 1e-12` or `Qsum <= 1e-12`.

**Test.** Excluded when $V_N\le0$ or $Q_S\le0$, where

$$
V_N=(t-1)E_1^2-2tL\,E_2=L^2\sum_{i<j}(y_i-y_j)^2,\qquad Q_S=4tL^2-4LE_1+E_1^2-2LE_2=L^2\sum_iu_i^2.
$$

Distinct real roots make both strictly positive for $t\ge2$.\
When the proposal is refused, `V` and `Qsum` are set from the integers; they only feed later proposals and the uncovered cuts.

### Shifted size (`umag`)

The double code rejects when $|AU_n|/L$ exceeds `u_mag_[n] + 1e-6`.

**Test.** Excluded when $AU_n^2\,t^n\,L^{2n-2}>C_n^2\,Q_S^{\,n}$.

*Proof.* $|e_n(u)|\le e_n(|u|)\le C_n(e_1(|u|)/t)^n$ by Maclaurin for non-negative numbers, and $e_1(|u|)/t\le(\sum u_i^2/t)^{1/2}$ by the power mean. So $|e_n(u)|\le C_n(Q_S/(tL^2))^{n/2}$. Squaring and clearing denominators gives the test. ∎

### Tail sums (`tail`)

The double code adds the known part of each end sum to the largest possible remainder and compares with `req`, a floor over $L$ minus `1e-9`.

**Test.** Let $P=\sum_{j\le n}2^{t-j}AU_j$ (or with signs $(-1)^j$ for $Q(4)$), $M=t^tL^{t-1}$ and, over $j>n$,

$$
T_{ev}=\sum_{j\ \mathrm{even}}C_j(2tL)^{t-j}(Q_St)^{j/2},\qquad T_{od}=\sum_{j\ \mathrm{odd}}C_j(2tL)^{t-j}(Q_St)^{(j-1)/2}.
$$

Excluded when $d=q-P>0$, $X=dM-T_{ev}>0$ and $T_{od}^2\,Q_S\,t<X^2$.

*Proof.* By the `umag` bound, $|AU_j|\le LC_j(Q_S/(tL^2))^{j/2}$, so the part of the sum with $j>n$ is at most $(T_{ev}+T_{od}\sqrt{Q_St})/M$ in absolute value. The end value is then at most $P+(T_{ev}+T_{od}\sqrt{Q_St})/M$. That is below $q$ exactly when $T_{od}\sqrt{Q_St}<X$, and for $X>0$ squaring is an equivalence. ∎

The square root is removed by squaring, so nothing is rounded.

### Lifted bounds (`lift`)

Before the loop over $E_n$ the double code narrows $[E_{\min},E_{\max}]$ from four tests: $EW_n\ge1$, the shifted Newton cap, the shifted size and the two tail sums.

**Rule.** An end moves to $p$ only when the first integer it drops fails the matching exact test above.

*Proof.* Each test is monotone on its side. $EW_n=\mathrm{base}\mp E_n$ and $AU_n=\mathrm{base}+E_n$ are affine in $E_n$. The `wnew` test fails on an upper set of $EW_n$. The `umag` test, for $AU_n$ of one sign, fails on a set that grows with $|AU_n|$. The `tail` test fails on a lower set of $P$, and $P$ is affine in $AU_n$. So if the first dropped integer fails, every integer beyond it fails. ∎

$EW_n\ge1$ is applied as an exact integer bound with no proposal; the loop makes the same test on each candidate.\
A refused or undecided proposal leaves the end where it was.

### Whole polynomial (`whole`, `wleaf`)

The double code computes a lower bound `lb` on the left side below and rejects when `lb > F0 * (1 + 1e-9)`, or `1e-7` at the leaf.

**Inherited inequality.** A kept polynomial in case $(a,\delta)$ satisfies

$$
2t\,\bigl(L^4D^2\,Q_0^{\,1+\delta}\,Q_4^{\,1+a}\bigr)^{-1/(2t)}+\mathrm{extra}\le F_0,
$$

with $D$ its discriminant, $Q_0=|Q(0)|$, $Q_4=Q(4)$ and extra $=\frac1{2Q_0}+\frac1{2Q_4}$ (`A1`), $\frac1{Q_4}$ (`A0`), $\frac1{Q_0}$ (`B1`), $0$ (`B0`).

The left side falls as $D$, $Q_0$ and $Q_4$ grow, so upper bounds on the three give a valid lower bound.

- **Inner level.** $Q_0$ and $Q_4$ are the `prod` bounds as exact fractions. $D$ is the smaller of the Hermite cap $V_N^{\,t(t-1)/2}\prod j^j/(t^2(t-1)L^2)^{t(t-1)/2}$ and the Schur cap, both exact fractions. The root is bounded below by $\tau/2^{48}$ with $\tau$ an exact integer floor.
- **Decision.** Confirmed when $\tau/2^{48}+\mathrm{extra}>N/L^2$ in integers. Refused only when $(\tau+1)/2^{48}+\mathrm{extra}\le N/L^2$ too. Otherwise undecided.
- **Shared mode.** In `A1B0` each bit is tested by itself. Where the mode is tested as a whole, a confirmation needs both cases.
- **Leaf.** The rejection, including its retry with the certified discriminant, is decided by `lfx_decide` of #951. A case the double code dropped and `lfx_decide` does not confirm comes back.

The caps and the inequality are not re-derived here. A `wleaf` confirmation rests on the theorem of #951, including its `B1` parity term.

### Split bounds in `q_search.py`

With the switch on, each float bound is compared with an integer one and replaced when it excludes more.

- **First $E_1$.** The smallest $E_1$ with $E_1^t\ge q\,t^tL^{t-1}$, from an integer root (`_a14x_e1min`).
- **`_emax`.** $\lceil LC_k\,c^k/t^k\rceil-1$ for the ceiling $c$, in fractions (`_a14x_emax`): Maclaurin with $e_1<c$.
- **`_emax_prefix`.** The smaller of the exact Maclaurin root and the Newton bound from the two previous coefficients (`_a14x_prefix`).

Each replacement is counted in `A14X_SPLIT` and printed as an `a14x_split` line.

> [!WARNING]
> The search found a case where the float bound is too small: `_emax(30, 100000, 103/2, 12)` returns `5665180902229907`, and the exact bound is `5665180902229909`.\
> It needs a split of depth 12 or more; the default depth is 6. No such case was found for $t\le20$ or $L\le1000$.

That the pieces of a deeper split tile the range without holes is integer code this change did not re-derive.

### Fixed-factor mode

With `ENUM_Q_F` or `ENUM_Q_S` the floors and $F_0$ belong to a factored polynomial, and part 2 has no exact form for them.\
Every part 2 proposal is then `unc`, and `a14x_mode_unc` is at least 1.

## Arithmetic

All certificate arithmetic is in integers.

### Part 1

It uses `__int128` for coefficients and two's-complement arrays of 64-bit limbs for values.

- **Grid.** $x=A/2^{61}$ with $0\le A\le2^{63}$.
- **Values.** With $t\le32$, $n\le30$, $E_j<2^{62}$ and $L<2^{31}$: $\binom{t-j}{d-j}<2^{30}$, so $2^{61d}|G_d(x)|<2^{61d+157}$ on $[0,4]$. The same bound holds for each Horner step.
- **Enclosure.** `a14x_m1` returns no bound unless each summand of $M_1$ is below $2^{120}$. There are at most 30, so $M_1<2^{125}$ (ASTRA's correction of the first version). Then $2^{61n}R<2^{61n+165}$.
- **Limbs.** `a14x_nl(n)` gives more than $63n+206$ bits, above $61n+166$ with the sign. The array has 36 limbs; $n=30$ needs 33.
- **Maclaurin.** Both sides are below $2^{2730}$, inside 48 limbs.

Three more points concern bounds at the edge of the range.

- **Newton.** Products use `__builtin_mul_overflow`; an overflow, or a bound not below $2^{62}$, means no bound.
- **Saturation.** Bracket bounds are clamped to $\pm2^{62}$, and a candidate at or above $2^{62}$ is `UNC`. A clamped value is only used where clamping weakens it: an upper bound is never selected unless it is below a proved start, which is at most $2^{62}$.
- **`D`.** $S$ fits in 128 bits: each coefficient is below $2^{92}$ and there are at most 31.

`long double` is used only to choose the next grid point in a bisection.\
Every sign that a certificate uses is the sign of an exact integer.

### Part 2

It uses the wide integers of #951 (`lfx_big`, 16384 bits) and `__int128` with overflow checks.

- **Overflow.** Any overflow gives `unde`, which keeps the candidate, and adds to `a14x_x_ovf`.
- **Floors.** A floor enters a test only when it is an integer between 1 and $2^{53}$; otherwise the result is `unde`.
- **Sizes.** At $t=30$, $L=10^5$ the Hermite power overflows, so `whole` is undecided there and keeps the candidate.
- **Casts.** The float-to-integer conversions of the range proposal and of the lifted bounds are clamped to $\pm2^{62}$; a NaN proposes nothing. Casts inside the uncovered cuts are unchanged.

## Counters

`enum_q` prints them only when the switch is on. `q_search.py` stores them as `research_counters`.

- **Per site.** `a14x_<site>_prop`, `_conf`, `_refu`, `_unde`, `_unc` for the sixteen sites. Each proposal has exactly one outcome.
- **Uncertified.** `a14x_mode_unc` counts fixed-factor decisions. `a14x_x_ovf` counts overflows of part 2.
- **Restored.** `a14x_restored` counts integers added back to ranges; `a14x_node_prune` counts step 4.
- **Certificates.** `a14x_newton`, `a14x_macl`, `a14x_disc`, `a14x_end4`, `a14x_parent`, `a14x_box`.
- **Work.** `a14x_brackets`, `a14x_nobracket`, `a14x_unclean`, `a14x_full`, `a14x_rebuild`, `a14x_rebuild_fail`, `a14x_rr`, `a14x_rr_fail`, `a14x_guard`, `a14x_evals`.

> [!IMPORTANT]
> **Rule for a covered run (ASTRA's condition).** Every piece and every resume segment reports all counters, and every `a14x_*_unc` and `a14x_mode_unc` is zero.\
> A piece with a missing report is undecided. Nothing enforces this rule yet: the certifier does not read these counters.

## Decision record

`ENUM_Q_A14_EXACT_LOG=<path>` appends one line per decision that was not a plain confirmation.\
`ENUM_Q_A14_EXACT_LOG_ALL=1` records every decision. Both need the switch.

```text
R t L n E1,..,Ek fmin fmax nmin nmax <o> <bound> <cert> <o> <bound> <cert>
S t L n E1,..,Ek <site> <E> <o> <cert>
P t L n E1,..,Ek <cert>
Q t L n E1,..,Ek <site> <E> <o> <what> <q> <mode> <trace_k>
```

- **`R`** is one range decision: the proposal, the final range, then the lower and the upper side. `bound` is what the certificate proves: every $E_n\le$ bound, or every $E_n\ge$ bound, is excluded.
- **`S`** is one candidate at a part 1 site. **`P`** is a pruned node.
- **`Q`** is one part 2 decision. `what` names the test within the site, `q` is the floor or $N$, and an empty prefix is written `-`.
- **Outcomes.** `c` confirmed, `r` refused, `u` undecided, `x` uncertified, `-` nothing proposed.
- **Certificates.** `C<i>:<A hex>:<B hex>:<sign>:<type>:<lo>:<hi>`, `N<bound>`, `M<E>`, `P<j>:<certificate of ancestor j>`, and bare `D`, `E`, `X`, `Z`.

`analysis/a14_exact_replay.py` checks a record with Python integers only.

```bash
python3 analysis/a14_exact_replay.py record.log
```

### What the replay does and does not show

The replay re-derives most decisions, but not all, and it cannot vouch for the record as a whole.

- **Checked.** Each bracket bound, each Newton and Maclaurin bound, a double root by a polynomial gcd, and each part 2 test recomputed from the prefix. A `P` line is checked by testing the ancestor's certificate on the prefix of the line.
- **Sturm counts.** Only restored ends (`r`) get a Sturm count. An undecided `u` is not shown to be a valid polynomial.
- **Not re-derived.** The ceiling line (`e1 c`), and a leaf that needs the factored bound of #951 (counted in `q_unreplayed`).
- **Case bits.** A `Q` line in `A1B0` does not say which case bit was removed. The replay checks the floor against the largest one the mode can justify.
- **Completeness.** The replay cannot tell whether a record holds every decision of a run.

## What was checked

All of this is on single, fully pinned polynomials or on direct calls of the helpers. No search cell was run.

- **Unit file.** `analysis/test_a14_exact.py`, 27 tests, 4.6 to 9.2 s on the author's laptop. ASTRA's own run of the first version did not finish in 9.5 s, so the 10 s limit is not safe on a slow machine.
- **ASTRA's four inputs** ($t=14$ to $17$, $L=2$). A test helper feeds the range hook proposals that drop the true coefficient, and each is refused. In the four pinned `RAW` runs themselves the default binary finds the inputs and the switch refuses nothing.
- **Real recoveries.** Four cubics ($L=144$, $169$) with a critical value within $4\cdot10^{-8}$ of the coefficient have three distinct real roots in $(0,4)$. The default binary drops each; with the switch on each is found. One step further out, nothing is found.
- **Ceiling.** With the ceiling $(45\cdot10^{13}+1)/(2\cdot10^{13})$ the default binary drops the $t=14$ input at $E_1/L=22.5$ and the switch finds it. With the ceiling $45/2$ both exclude it.
- **Other edges.** An upper end of $m+5\cdot10^{-8}$ keeps $m$. Newton equality, a double root and a root exactly at 4 are excluded.

The next group concerns wrong inputs and wrong code.

- **Bad inputs to the hook.** Wrong, missing or repeated double roots still give the exact range. A parent without $k$ real roots prunes the node. $t=33$ is `unc`.
- **Part 2 against an oracle.** For each site the compiled result is compared with the same test in Python integers, on the $t=14$ input and on neighbours of each boundary. Every site shows both a confirmation and a refusal.
- **Injected errors.** In patched copies the double code wrongly rejects at each part 1 site and at fourteen part 2 points, in six modes. The default loses the polynomial; the switch keeps it.
- **Mutation check.** 48 wrong changes (44 in `enum_q.c`, 4 in `q_search.py`), all rerun on the final code: each fails at least one test. One of them (M42) passed at first and led to a sharper test.
- **Split bounds.** The integer bounds equal the true coefficient for equal roots, are not below it for 60 random rational-root cases, and leave a grid of ordinary cases unchanged. The $t=30$ case above is pinned.

The last group concerns the switch being off.

- **Switch values.** Unset, empty, `0`, `2`, `1 ` (with a space), `11` and `on` give the same bytes as each other.
- **Against `main`.** Ten pinned inputs, six modes, the switch unset, empty, `0` and `2`, at `-O2` and at `-O3 -march=native`: 480 pairs against the `main` binary (`6f351455`), same exit code, output and stderr after removing timing fields.
- **Compiler warnings.** None with `-Wall -Wextra` at `-O3 -march=native` (gcc 15.2).

> [!NOTE]
> **Byte identity on cells is unproved.** The comparison above is on pinned single polynomials. On search cells it needs the harness run proposed in the pull request.\
> The four boundary cubics have $t=3$ and are not Pisot candidates. They show the rounding rule fails; they say nothing about a proof cell.

## The gaps ASTRA named: status

"Closed" means: with the switch on, the comparison is exact or the candidate is kept. It never means reviewed.

| Gap | Status | Still missing |
|---|---|---|
| First coefficient, `RAW` ceiling | closed | tiling of deeper splits |
| Lifted bounds | closed | none known |
| Products and shifts | closed | none known |
| Whole-polynomial bound | comparison closed | the inequality is inherited |
| Reciprocals behind `cur_q0_floor` | floors closed | energy-side doubles |
| The `k == t` route | hooked | a test at $t=1$ |
| `P` ancestor certificate | replay closed | review of the level state |
| $t>32$, level $>30$ | cannot occur | other `unc` causes |

### First coefficient to whole polynomial

These are the four paths of High 3.

- **First coefficient and `RAW` ceiling.** Site `e1` and the split bounds. Missing: an exact argument that the pieces of a split deeper than 1 tile the range; `analysis/test_split_deep.py` passes but is not a proof.
- **Lifted bounds.** Site `lift`. The energy-LP narrowing just before it (`ck_c_interval`, `ck_range_cut`) belongs to A.6 and stays in floating point.
- **Products and shifts.** Sites `prod`, `wnew`, `var`, `umag` and `tail`, both ends and both case bits. The shifted sums were already exact `__int128`.
- **Whole-polynomial bound.** Sites `whole` and `wleaf`. Missing: nothing in the comparison. The inequality, the Hermite and Schur caps and #951 are premises, and ASTRA's conditions on #951 carry over.

### Floors to size limits

These are the items ASTRA left conditional, and the floors.

- **Reciprocals behind `cur_q0_floor`.** Site `f0` uses exact division. `cur_q0_lb_term`, `cur_q4_lb_term`, `cur_q_lb_A1` and `cur_q_lb_B0` are still float roots of the floors; only the energy code reads them. Missing: the exact path belongs to the A.6 repair.
- **The `k == t` route.** Hooked as `e1 F`. For $t\ge2$ the `n == t` branch never recurses, so the route is not reached; ASTRA approved this at $t=14$. Missing: no test runs $t=1$.
- **`P` ancestor certificate.** The replay tests the ancestor's certificate on the actual prefix. In the run, the certificate comes from the per-level state of the current path. Missing: a review that this state always belongs to the current prefix, including after a resume.
- **$t>32$ or level above 30.** `main` refuses $t>30$ and $n\le t$, so these cases are reached only by the test helper. ASTRA's condition stands: do not raise the limits by relying on counters.

### Remaining causes of `unc`

Three ways remain for a double decision to stand without a proof.

- **Below a parent that is not `GOOD`.** Possible at $t=14$. Missing: a Sturm count to isolate the roots without the parent, or keeping every integer up to the proved bound.
- **Coefficient at or above $2^{62}$, or no proved upper start.** By the author's arithmetic neither can occur at $t=14$, $L\le120$, where the box is below $2^{33}$. Not machine-checked.
- **Fixed-factor mode.** Missing: exact forms of the factored floors (`sm_cm1`, `sm_cp1`) and of $F_0$ for the full polynomial.

## Limits and open items

These are the gaps a reviewer and a later change must close before proof use.

- **No review.** ASTRA reviewed the first version only. The repairs of High 1, High 2 and High 3 are unreviewed.
- **Restored candidates meet unrepaired cuts.** A coefficient this switch restores still passes through every uncovered float cut, which can drop it again.
- **Masks from other cuts.** In `A1B0` the floors of a node follow its case mask. Uncovered cuts also clear mask bits, and part 2 takes the mask as given.
- **Accepted candidates are not checked.** Only rejections are confirmed. A wrongly accepted candidate costs time; its children may be pruned by `P`, and nothing guarantees that.
- **Level order.** The per-level state assumes `rec()` visits levels in order from 2, which it does, including on resume.

Four more items concern evidence and tooling.

- **No grid evidence.** Speed and counter values on real cells are unknown, with the switch on or off.
- **Covered-run rule not enforced.** See [Counters](#counters). Proof work refuses the switch, so no certified row can depend on it today.
- **Record on nodes.** The harness does not yet collect the decision record from a node, and one file shared by parallel `enum_q` processes is untested.
- **Counters by level and case.** ASTRA asked for them; only per-site counters exist.

## Reproduce

```bash
python3 -m unittest analysis.test_a14_exact -v      # 27 tests, needs gcc
python3 analysis/a14_exact_mutants.py --check       # 48 changes, 0 bad patterns
python3 analysis/a14_exact_mutants.py M42           # one wrong change, one run of the test file
```
