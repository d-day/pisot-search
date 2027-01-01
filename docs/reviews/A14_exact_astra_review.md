> [!CAUTION]
> **TL;DR — Reject proof use at `t=14`.**\
> Keep `ENUM_Q_A14_EXACT` restricted to research.\
> Other cuts can still lose candidates, and the repeated-root check needs an integer bound.\
> At `t=30`, replay accepted a false upper bound with zero uncertified decisions.

# Independent review of the A.14 exact guards

I reviewed [#956 at `94694442`](https://github.com/d-day/pisot-search/pull/956) for [#940](https://github.com/d-day/pisot-search/issues/940).\
The comparison base is [`b1f88ede`](https://github.com/d-day/pisot-search/commit/b1f88ede474e40477724056e5311252056727a51).

| Question | Verdict | Scope |
|---|---|---|
| 1. Exclusions | Reject | Unconditional guarantee |
| 2. Proof readiness | Reject | Ordinary `t=14` |
| 3. Switch off | Approve with conditions | Search decisions against base |
| 4. Claims | Reject | Headline and replay guarantee |

Line numbers below refer to the pinned [C source](https://github.com/d-day/pisot-search/blob/94694442df42a5a067ff2bafa7552bc5323aa7d5/muse-resume/pipeline/enum_q.c).\
I use the ordinary trace −2 premise from the [first review](A14_derivative_chain_prunes_review.md) and [second review](https://github.com/d-day/pisot-search/pull/946).

- **Prefix** means the coefficients fixed so far, with positive leading coefficient $E_0=L$.
- **$G_n$** is the derivative of order $t-n$ of $Q$ divided by $(t-n)!$, with $G_t=Q$ and $G_n'=(t-n+1)G_{n-1}$.
- **Certificate** means evidence that a prefix cannot have the required distinct roots in $(0,4)$.
- **Sturm count** means an exact root count from signs of polynomial remainders.
- **Mask** records which of the shared cases `A1` and `B0` remain possible.

## High 1 — A clipped upper bound can certify a false tail

The range code can mark every integer above the proposed maximum excluded without ever checking the first unsupported integer.\
Zero `unc` counters alone cannot certify the general switch.

At `2625–2640, 2729–2730, 2819–2820`, the code clips bounds at $B=2^{62}$.\
For a true upper exclusion starting above $B$, replacing its start by $B$ strengthens the exclusion.

The candidate check at `2878` would return `UNC` for such a coefficient.\
The range shortcut at `2985–3008` need never call it.

For example, take $t=30$, $L=100000$ and the prefix through $E_{10}$ from

$$
Q(x)=100000(x-3)^{15}(x-4)^{15}.
$$

For $n=11$ the exact Newton maximum is $5076462892346959895$. The numerator product fits in 127 magnitude bits.

For the proposal $[1,B+1023]$, the code sets `hb=B+1`, skips the loop and counts `hi_conf`. Yet $E_{11}=5072841955135500000$ exceeds that proposal and passes Sturm. After 15 differentiations there are 15 simple interior roots by repeated Rolle, and four more differentiations leave 11.

The [replay](https://github.com/d-day/pisot-search/blob/94694442df42a5a067ff2bafa7552bc5323aa7d5/analysis/a14_exact_replay.py#L170-L186) detects a clipped Newton value, but clips bracket bounds itself.\
I supplied a synthetic range line with $f_{\max}=B-1$ and got one confirmation, zero failures and zero uncertified decisions.

Reproduce with the pinned replay module on the Python import path.\
The bracket surrounds the first root of $G_{10}$ on the $2^{-61}$ grid.

```python
from math import comb
import a14_exact_replay as r

E = [100000 * sum(comb(15, i) * comb(15, j-i) * 3**i * 4**(j-i)
                  for i in range(j+1)) for j in range(1, 12)]
p, B = E[:-1], 1 << 62
a = 0x6295783154e3403c
lower, lo, hi = r.bracket(30, 100000, p, 11, a, a+1, 1)
assert not lower and lo > E[-1] > B
assert r.valid(30, 100000, p, 11, E[-1])
cert = f"C1:{a:x}:{a+1:x}:1:0:{B}:{B}"
line = (f"R 30 100000 11 {','.join(map(str,p))} "
        f"1 {B-1} 1 {B-1} - 0 - c {B} {cert}")
print(r.replay([line]))
```

This disproves the level certificate.\
The example has repeated roots in $Q$ and supplies an artificial proposal.\
I did not establish that a search cell reaches this state or loses a complete polynomial.

**Repair.** Prove a finite coefficient domain before clipping, and intersect both tails with that domain in C and replay.\
When a bound or Newton product is unavailable, keep the uncovered side or mark it uncertified.\
Never use the initial `hb=B` as a proof.

For $t=14$, $L\le120$, the root premise gives

$$
E_j\le L\binom{14}{j}4^j\le120\cdot5^{14}<2^{40},\qquad
\sum_{j=0}^n\binom{14-j}{n-j}E_j4^{n-j}
\le120\binom{14}{n}8^n\le120\cdot9^{14}<2^{52}.
$$

This excludes the saturation example for a valid completion and bounds both integer shifts.\
Check conversions on malformed prefixes too.\
The floating casts and increments at `3132–3136` precede the hook and can exceed signed range outside the small domain.

## High 2 — The repeated-root certificate still trusts a logarithm

A zero remainder for each chosen prime proves a repeated root only if their product exceeds a bound on the absolute resultant.\
The resultant is an integer that vanishes at a common root of $G_n$ and its derivative.

At `2838–2850`, let $S$ be the sum of absolute coefficients. Hadamard's determinant bound gives $S^{2n-1}n^n$. The modular calculation uses integer arithmetic, but the prime count depends on `log2l` with eight spare bits.

I found no documented one-sided error bound for that decision and no observed wrong residue.

**Repair.** Compute $S$ exactly and use the bit length $b$ of a positive integer.\
Require $m$ distinct primes above $2^{61}$ with

$$
61m\ge (2n-1)b(S)+n b(n).
$$

Then their product strictly exceeds the bound.\
If 64 primes do not suffice, keep the candidate or use an exact polynomial gcd.\
Alternatively require complete replay of every `D`, including ancestors, using the independent gcd check at replay lines `105–106, 196–210`.

## High 3 — The three hooks cannot certify a whole search

The hook at `3138` precedes other range restrictions.\
The hooks at `3717, 3843–3846` cannot recover an earlier return, skipped coefficient or removed case.

For ordinary `t=14`, close these paths or disable them before proof use.\
None of them increments an A.14 `unc` counter.

- **First coefficient** (`4267–4278, 4318–4335`). Compare both endpoint sums $A$ against their required products $q$ by $A^{14}\ge q\,14^{14}L^{13}$. Include the caller's initial split at [`q_search.py:1460–1476`](https://github.com/d-day/pisot-search/blob/94694442df42a5a067ff2bafa7552bc5323aa7d5/muse-resume/pipeline/q_search.py#L1460-L1476) and verify deeper split coverage.
- **Lifted bounds** (`3225–3283`). These convert constraints on shifted coefficients into a narrower range. Use exact signed division and outward tail bounds before preparing dependent state.
- **Products and shifts** (`3438–3502`). Cross-multiply endpoint products in wide integers. Form variance and shifted sums exactly, then round square roots and remaining magnitudes upward. Check both case bits.
- **Whole polynomial** (`2218–2240, 3645–3703`). Confirm each proposed case removal with rational upper bounds for the endpoints and discriminant. Compare integer powers as in [#946](https://github.com/d-day/pisot-search/pull/946), including the `B1` extra term. Keep unresolved cases even on the retry.

**Floors** (`4293–4317`) need a stated arithmetic contract or exact division.\
The comments calling the reciprocal floors exact overstate the code.

For ordinary trace −2, $t=14$, $L\le120$ and positive $F_0$, its integer numerator gives $F_0\ge1/L^2$.

With binary64 round-to-nearest, exact small inputs and no reassociation, the two divisions and two subtractions have total absolute error below $200\cdot2^{-53}$ since the first terms are at most 58 and 6. Relative error is below $3.2\cdot10^{-10}$.

The factor $1+10^{-9}$ dominates this and the remaining rounding of the factor, product and division. Hence the computed reciprocal cannot exceed the true one. Taking its floor plus one is conservative.

This argument covers both ordinary floors and the positive sign test under those assumptions.\
For an integer-only decision use $N=L^2F_0$ and $\lfloor L^2/(bN)\rfloor+1$ for residue factor $b=1$ or $2$, handling $N\le0$ first.

## What can stay conditional

Some open cases have no effect in the stated domain.\
Others require a run to lose proof credit whenever evidence is incomplete.

- **Ceiling — approve for ordinary calls.** [`q_search.py:234–237`](https://github.com/d-day/pisot-search/blob/94694442df42a5a067ff2bafa7552bc5323aa7d5/muse-resume/pipeline/q_search.py#L234-L237) supplies half-integers. A positive gap is at least $1/(2L)$, larger than rounding and the subtraction at `4273`. Arbitrary `RAW` ceilings still need integer cross-products. The [#946](https://github.com/d-day/pisot-search/pull/946) counterexample remains.
- **Final route — approve at `t=14`.** The `n==t` branch at `3709–3743` always continues before recursion at `3856`. Entry at `rec(1,...)` reaches `3095–3101` directly for `t=1` only.
- **Ancestor `P` — approve with conditions.** Repeated Rolle forces every ancestor to have simple interior roots. A valid ancestor failure therefore excludes all descendants, even without a floating proposal. Require the actual prefix and a sound underlying certificate. The range hook can prune a node, while the other hooks reject one candidate.
- **Size limits — approve at `t=14`.** The command line caps $t$ at 30 (`3880`) and $n\le t$. The `t=33` test calls a helper directly. Do not extend the limits by relying on counters alone.
- **Missing brackets — approve with conditions.** `UND` keeps the candidate. `UNC` can leave a rejection in place (`2884–2890, 2927–2934, 2980, 3020`). Require every piece and resume segment to report all counters, with every `*_unc` zero. Missing evidence leaves the run undecided. Otherwise keep or use Sturm.

## Arithmetic that checks out

The bracket proof needs opposite signs of the derivative at the two ends.\
It does not require proving that the interval isolates just one critical point.

**Rounding** (`2647–2759`). Under the root premise, every local maximum is positive and every local minimum negative.

The derivative bound encloses the required extremum on the correct side of $H(a)$. Negation reverses the endpoints for even $n$.

For $E_n>X$, exclusion uses the floor of the lower bound. For $E_n<X$, it uses the ceiling of the upper bound.

Complete ordered brackets with strict alternating witness signs and correct endpoints prove `GOOD`.

**Sizes** (`2585–2669, 2710–2726, 2813–2835`). Under the design limits each coefficient is below $2^{92}$ in magnitude. Each accepted derivative summand is below $2^{120}$, so the sum is below $2^{125}$, correcting the design's claim about the sum.

This suffices for signed 128 bits and the four-limb width product. The scaled radius is below $2^{61n+165}$ since $w\le4$ and $|G_k|<2^{157}$. The allocated limbs cover the sum and sign.

The 48-limb Maclaurin products fit in 3072 bits. Newton checks both large multiplications and divides the positive numerator minus one, correctly enforcing strictness.

The absolute coefficients of $G_n$ equal $E_j/(L\binom tj)$ after dividing by its leading coefficient and $\binom nj$. This gives the strict Newton and Maclaurin tests for simple positive roots. The endpoint checks use positivity of $E_n$ and $G_n(4)$ directly.

**Range walk** (`2955–3022`). A limit of 64 steps leaves the next unchecked integer in range.\
This is safe only when the starting tail is valid.\
The bracket rebuild checks fresh integer signs, and guessed roots after `a14x_rr_fail` cannot certify anything by themselves.

## Switch off and claim wording

I found no changed default search rule in the diff from `b1f88ede`.\
Only the exact string `1` enables the hooks and counters.\
The [worker](https://github.com/d-day/pisot-search/blob/94694442df42a5a067ff2bafa7552bc5323aa7d5/muse-resume/pipeline/worker.py#L335-L360) refuses that setting outside test runs.

**Byte identity is unproved.** The [switch test](https://github.com/d-day/pisot-search/blob/94694442df42a5a067ff2bafa7552bc5323aa7d5/analysis/test_a14_exact.py#L469-L479) compares the same build after removing elapsed time.\
The author reports 40 comparisons against the base.\
I did not repeat them.

The binary and [checkpoint fingerprint inputs](https://github.com/d-day/pisot-search/blob/94694442df42a5a067ff2bafa7552bc5323aa7d5/muse-resume/pipeline/q_search.py#L594-L615) change.\
Fresh `main` at `3e2a99d8` also contains [#951](https://github.com/d-day/pisot-search/pull/951), absent from the reviewed head.\
Compare normalized outputs after integration before claiming parity there.

**Narrow the [design](https://github.com/d-day/pisot-search/blob/94694442df42a5a067ff2bafa7552bc5323aa7d5/docs/reviews/A14_exact_guards_design.md).** Its opening, C lines `2535–2538` and the Python switch comment promise proof or retention.\
State the `UNC` exception, certificate domain, independent `P` prune and remaining floating decisions at the outset.

- **Replay** (design `199–214`). Only `r` restorations get Sturm checks. An undecided `u` may be invalid. Replay checks repeated roots by polynomial gcd. It does not establish log completeness.
- **Coverage** (design `224`). The helper injects empty ranges. The four pinned `RAW` runs in the test expect the default to find the inputs without any refusals. The boundary cubics demonstrate actual recoveries.
- **Diagnostics** (design `167–171, 246`). A missing derivative bound can end in `UND`, and a bad accepted parent need not trigger `P`. The lifted-bound comment at `3241` says `1e-12` while `3242` adds `1e-9L`.

## Verification and limits

I checked the diff, the earlier A.14 arguments, the design, tests, mutation definitions and replay code.\
I used Python integers and fractions to check the synthetic example above.

- **Local test.** `timeout 9.5s python3 -m unittest analysis.test_a14_exact -v` timed out before printing results. Its local outcome is undecided.
- **CI.** [Pinned run](https://github.com/d-day/pisot-search/actions/runs/53017875888) reported 128 of 128 suites passing across six analysis jobs. I could not verify the individual file from the available log excerpts. The PR showed 19 passed checks and one skipped.
- **Outside scope.** No grid or node run, mutation rerun, ledger comparison, fixed-factor extension review or independent certification of other cuts. This review changes no search code or proof setting.
