# A.14 repair: exact confirmation of the derivative-chain guards

> [!CAUTION]
> **TL;DR — research switch, off by default, not reviewed.**\
> `ENUM_Q_A14_EXACT=1` makes three double-precision guards in `rec()` only *propose* an exclusion.\
> Integers then prove it, or the candidate is kept.\
> ASTRA must review this document and the code before any proof use (`MATH-ROLE`).\
> Two limits from the outset: a decision marked `unc` keeps the double result without a certificate, and other float cuts in `rec()` are not covered.

Author: `math-fable` (Claude Fable 5.2), 2026-12-31, for [#940](https://github.com/d-day/pisot-search/issues/940) step 4b.\
It implements part of the repair ASTRA set out in its second review of A.14 (PR #946, `A14_astra_second_review.md`).

The author wrote both the code and these proofs, so nothing here is an independent check.\
Code: the `a14x_*` block in [`enum_q.c`](../../muse-resume/pipeline/enum_q.c), placed just before `rec()`.

## Changes after ASTRA's review (#961)

ASTRA reviewed the first version at `94694442` ([review in #961](https://github.com/d-day/pisot-search/pull/961)). This version repairs its High 1 and High 2 findings.\
High 3 and the other items stay open; see [Limits and open items](#limits-and-open-items).

| Finding | Repair | Test |
|---|---|---|
| High 1 | No clipped bound proves | `test_h_clipped_*`, `test_h_replay_*` |
| High 1 | Coefficient box `X` | `test_h_coefficient_box` |
| High 2 | Integer prime count | `test_h_multiple_root_*` |

- **High 1, bounds at $2^{62}$.** A Newton bound that is not below $2^{62}$ is now no bound. The upper tail starts from a proved bound only: the box `X` when it is below $2^{62}$, then `N`, `M`, `C` and `E`. With none, the upper side is `unc` and the range does not move. The replay refuses a bracket bound whose saturated value would exclude more than the bracket does.
- **High 1, the review's $t=30$ case.** The proposal $[1,2^{62}+1023]$ used to be confirmed from a bound clipped to $2^{62}$, although $E_{11}>2^{62}$ is valid. It is now `unc`, and the review's record line fails the replay.
- **High 2, `D`.** The number of primes comes from exact bit lengths, not from `log2l`. See `D` below.

## What the switch covers

The switch covers the three sites the second review named.\
Every other guard in `enum_q.c` behaves as before.

| Site | Double rule | Counters |
|---|---|---|
| Range of `E_n` | rounding by `1e-7` | `a14x_lo`, `a14x_hi` |
| Leaf sign | threshold `1e-13` | `a14x_leaf` |
| Root finder | three tests | `a14x_brk`, `a14x_near4`, `a14x_gap` |

- **Range.** The ends are `floor(low*L + 1e-7) + 1` and `ceil(high*L - 1e-7) - 1`.
- **Leaf sign.** `hv[i] + c` is compared with `±1e-13`.
- **Root finder.** A bracket must change sign, the last root must be below `4 - 1e-10`, and two roots must be `1e-8` apart.

With the switch unset, or set to anything but the exact text `1`, the new code does not run.

## Claim levels

Each statement in this document has one of four levels.

- **Proven (by the author, unreviewed).** The lemma, the enclosure, the rule for "kept with a proof" and each certificate below, with the size bounds of the integer arithmetic.
- **Computer-assisted.** `analysis/test_a14_exact.py` compares the compiled decisions with Sturm counts in Python integers, on ASTRA's four inputs and on built edge cases. `analysis/a14_exact_mutants.py` shows that 23 wrong changes to the code each fail a test.
- **Measured.** Nothing on search cells yet. A run over grid cells needs the dashboard harness and is proposed in the pull request.
- **Open.** See "Limits and open items". The largest: the other float cuts are unchanged, and some decisions stay uncertified.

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

## The mathematics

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
- **`X` coefficient box.** $E_n\ge L\binom tn4^n$. Roots in $(0,4)$ give $0<e_n(y)<\binom tn4^n$, so $E_n=Le_n(y)<L\binom tn4^n$. Used only when $L\binom tn4^n<2^{62}$; for $t=14$, $L\le120$ it is below $2^{33}$.
- **`D` double root.** $\operatorname{Res}(G_n,G_n')=0$. Hadamard on the Sylvester matrix gives $|\operatorname{Res}|\le S^{2n-1}n^n$, with $S$ the sum of absolute coefficients ($n-1$ rows of norm at most $S$, $n$ rows at most $nS$). With $b(\cdot)$ the bit length, $S<2^{b(S)}$ and $n<2^{b(n)}$. Each `leaf_disc` prime is above $2^{61}$, so $m$ primes with $61m\ge(2n-1)b(S)+n\,b(n)$ have a product above $|\operatorname{Res}|$. If the resultant is zero modulo all of them, it is zero. $S$ is summed exactly; more than 64 primes, or an overflow, gives no result.
- **`P` parent.** An ancestor $G_j$, $j<n$, has one of the certificates above. By Rolle no descendant can have all its roots real, distinct and in $(0,4)$. `P1:1` is $E_1\notin[1,4tL)$, the root of $G_1$ outside $(0,4)$.

`D` is tried only when an integer lies inside an enclosure.\
If the critical value is exactly an integer $m$, then $E_n=m$ gives a double root and `D` settles it.

## How the code uses this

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
Step 4 is the one exclusion the double code did not propose; it carries its own certificate and its own record line.

### Sites 2 and 3: the leaf sign and the root finder

When the double code rejects a candidate $E_n$, the hook asks for its status.\
`GOOD` and `UND` keep it. `BAD` confirms the rejection.

After a kept bracket failure, the roots passed to the next level are rebuilt from exact sign changes (`a14x_fix_rr`).\
These roots only steer later proposals; no certificate depends on them.

The hook sits after both the scalar and the AVX2 root finder.

### The `UNC` rule, a deliberate limit

"Undecided means keep" holds for `UND`.\
It does **not** hold in two cases, where the double decision is left in place and counted as `unc`:

- **Sizes.** $t>32$, $n>30$, a prefix coefficient below 1 or at least $2^{62}$, or a derivative bound that does not fit.
- **Below an undecided parent.** Brackets are missing and the parent is `UND`, so exact isolation has no proved starting point.

Keeping every integer there could mean keeping up to the Newton bound, so the code stops short of it.\
**A run with any `a14x_*_unc` above zero is not certified.** No test input so far produced one outside the size guard.

## Arithmetic

All certificate arithmetic is in integers: `__int128` for coefficients and two's-complement arrays of 64-bit limbs for values.

- **Grid.** $x=A/2^{61}$ with $0\le A\le2^{63}$.
- **Values.** With $t\le32$, $n\le30$, $E_j<2^{62}$ and $L<2^{31}$: $\binom{t-j}{d-j}<2^{30}$, so $2^{61d}|G_d(x)|<2^{61d+157}$ on $[0,4]$. The same bound holds for each Horner step.
- **Enclosure.** `a14x_m1` returns no bound unless $M_1<2^{120}$. Then $2^{61n}R<2^{61n+165}$.
- **Limbs.** `a14x_nl(n)` gives more than $63n+206$ bits, above $61n+166$ with the sign. The array has 36 limbs; $n=30$ needs 33.
- **Maclaurin.** Both sides are below $2^{2730}$, inside 48 limbs.
- **Newton.** Products use `__builtin_mul_overflow`; an overflow, or a bound not below $2^{62}$, means no bound.
- **Saturation.** Bracket bounds are clamped to $\pm2^{62}$, and a candidate at or above $2^{62}$ is `UNC`. A clamped value is only used where clamping weakens it: an upper bound is never selected unless it is below a proved start, which is at most $2^{62}$.
- **`D`.** $S$ fits in 128 bits: each coefficient is below $2^{92}$ and there are at most 31.

`long double` is used only to choose the next grid point in a bisection.\
Every sign that a certificate uses is the sign of an exact integer.

## Counters

`enum_q` prints them only when the switch is on. `q_search.py` stores them as `research_counters`.

- **Per site.** `a14x_<site>_prop`, `_conf`, `_refu`, `_unde`, `_unc` for the six sites. Each proposal has exactly one outcome.
- **Restored.** `a14x_restored` counts integers added back to ranges; `a14x_node_prune` counts step 4.
- **Certificates.** `a14x_newton`, `a14x_macl`, `a14x_disc`, `a14x_end4`, `a14x_parent`, `a14x_box`.
- **Work.** `a14x_brackets`, `a14x_nobracket`, `a14x_unclean`, `a14x_full`, `a14x_rebuild`, `a14x_rebuild_fail`, `a14x_rr`, `a14x_rr_fail`, `a14x_guard`, `a14x_evals`.

## Decision record

`ENUM_Q_A14_EXACT_LOG=<path>` appends one line per decision that was not a plain confirmation.\
`ENUM_Q_A14_EXACT_LOG_ALL=1` records every decision. Both need the switch.

```text
R t L n E1,..,Ek fmin fmax nmin nmax <o> <bound> <cert> <o> <bound> <cert>
S t L n E1,..,Ek <site> <E> <o> <cert>
P t L n E1,..,Ek <cert>
```

- **`R`** is one range decision: the proposal, the final range, then the lower and the upper side. `bound` is what the certificate proves: every $E_n\le$ bound, or every $E_n\ge$ bound, is excluded.
- **`S`** is one candidate at one site. **`P`** is a pruned node.
- **Outcomes.** `c` confirmed, `r` refused, `u` undecided, `x` uncertified, `-` nothing proposed.
- **Certificates.** `C<i>:<A hex>:<B hex>:<sign>:<type>:<lo>:<hi>`, `N<bound>`, `M<E>`, `P<j>:<certificate of ancestor j>`, and bare `D`, `E`, `X`, `Z`.

`analysis/a14_exact_replay.py` checks a record with Python integers only.\
It recomputes each bracket bound, each Newton and Maclaurin bound, each resultant, and uses a Sturm count to confirm that every restored end really has $n$ distinct real roots in $(0,4)$.

```bash
python3 analysis/a14_exact_replay.py record.log
```

## What was checked

All of this is on single, fully pinned polynomials. No search cell was run.

- **ASTRA's four inputs** ($t=14$ to $17$, $L=2$). At every level a proposal that drops the true coefficient is refused. The widened range equals the Sturm range at every level for $t=14,17$ and at the last five for $t=15,16$.
- **Integer boundary.** Four cubics ($L=144$, $169$) with a critical value within $4\cdot10^{-8}$ of the coefficient have three distinct real roots in $(0,4)$. The default binary drops each; with the switch on each is found. One step further out, nothing is found.
- **Other edges.** An upper end of $m+5\cdot10^{-8}$ keeps $m$. Newton equality, a double root and a root exactly at 4 are excluded.
- **Bad inputs to the hook.** Wrong, missing or repeated double roots still give the exact range. A parent without $k$ real roots prunes the node. $t=33$ is `unc`.
- **Injected errors.** In a patched copy the double code wrongly rejects at each site. The default loses the polynomial; the switch keeps it. That copy is built with AVX2 and FMA where the processor has them.
- **Switch values.** Unset, empty, `0`, `2`, `1 ` (with a space), `11` and `on` give the same bytes as each other.
- **Mutation check.** 23 wrong changes. The first 20 failed at least one test on the first version. After the repairs, M10 (pattern updated) and the new M21 to M23 were rerun, and each fails a test. Run one with `python3 analysis/a14_exact_mutants.py M11`.
- **The repairs.** The four `test_h_*` tests pass on this version and fail on the first one.
- **Switch off against `main`, after the repairs.** On the eight pinned inputs (the four fixtures and the four cubics), in `RAW` and the default mode, with the switch unset, empty, `0` and `2`: 64 pairs, same exit code, output and stderr as the `main` binary (`-O2`).
- **Switch off against `main`.** On the ten pinned inputs above, with the switch unset, empty, `0` and `2`, the branch binary gives the same exit code, output and counters as the `main` binary (40 runs, `-O3 -march=native`).
- **Compiler warnings.** None with `-Wall -Wextra` at `-O1`, `-O2`, `-O3`, `-O3 -march=native` and `-O3 -mavx2 -mfma` (gcc 15.2).

> [!NOTE]
> The four boundary cubics are concrete inputs on which the default binary drops a polynomial with all roots real, distinct and inside $(0,4)$.\
> They have $t=3$ and are not Pisot candidates. They show the rounding rule fails; they say nothing about a proof cell.

## Limits and open items

These are the gaps a reviewer and a later change must close before proof use.

- **Re-review.** ASTRA reviewed the first version (#961). The repairs of High 1 and High 2 are not reviewed yet.
- **High 3, not done.** Four paths the three hooks cannot recover: the first coefficient (and the `RAW` ceiling), the lifted bounds, products and shifts, and the whole-polynomial bound. Also the float reciprocals behind `cur_q0_floor`, and the `k == t` route (`roots[t-1] >= 4.0 - 1e-10`).
- **Casts before the hook.** The floating casts in `rec()` that make the proposal can exceed the signed range on malformed prefixes, outside the $t=14$ domain.
- **Restored candidates meet unrepaired cuts.** A coefficient this switch restores still passes through every other float cut, which can drop it again.
- **`unc`.** See the rule above. A Sturm count would remove the second case; it is not written.
- **Accepted candidates are not checked.** Only rejections are confirmed. A wrongly accepted candidate costs time, and its children are pruned by `P` when brackets go missing.
- **Level order.** The per-level state assumes `rec()` visits levels in order from 2, which it does, including on resume.
- **No grid evidence.** Speed and counter values on real cells are unknown. Byte identity with the switch off rests on the unit test, on 40 pinned runs against `main`, and on the diff: three `if(... a14x_on ...)` hooks and one counter print.
- **Record on nodes.** The harness does not yet collect the decision record from a node, and one file shared by parallel `enum_q` processes is untested.
- **Counters by level and case.** ASTRA asked for them; only per-site counters exist.
- **Shared masks.** The hook does not account for `A1`/`B0` bits. It changes no mask bit itself.

## Reproduce

```bash
python3 -m unittest analysis.test_a14_exact -v      # about 4 s, needs gcc
python3 analysis/a14_exact_mutants.py --list
```
