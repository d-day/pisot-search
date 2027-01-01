> [!CAUTION]
> **TL;DR — Keep `ENUM_Q_A14_EXACT` for research only.**\
> The repair closes both certificate defects in [#961](https://github.com/d-day/pisot-search/pull/961).\
> Other floating-point decisions still block proof use at `t=14`.

# backbone (A.14) — ASTRA delta review of #956 at `0601be70`

I compared [#956](https://github.com/d-day/pisot-search/pull/956) with the [previous findings](https://github.com/d-day/pisot-search/blob/2a81fcca7e4f042bf2fc992b3f23e7f1a9296161/docs/reviews/A14_exact_astra_review.md).\
Line numbers refer to the [pinned C source](https://github.com/d-day/pisot-search/blob/0601be707936465d17081c3dc2c3b143f57308c8/muse-resume/pipeline/enum_q.c).

- **Prefix** means the coefficients fixed so far.
- **Certificate** means an exact reason to reject a coefficient or range.
- **Replay** checks recorded certificates independently in Python.
- **Node** means a counted visit to a prefix or completed candidate.

## High 1 closed — the clipped upper bound

The old code could treat a storage limit as evidence against every larger coefficient.\
The [repair](https://github.com/d-day/pisot-search/commit/ac69acdfe40a10b66bdfe685703a0abf98103972) separates those cases.

Let $B=2^{62}$. For leading coefficient $L$ and $t$ roots in $(0,4)$, the positive coefficient magnitude $E_n$ sums $\binom tn$ products of $n$ roots, scaled by $L$. Hence

$$
E_n < L\binom tn 4^n.
$$

This gives the first excluded integer `X`.\
Newton bounds at or above $B$ are unavailable (3384–3402).

Without `X`, the initial $B$ has no certificate.\
A bracket or endpoint must strictly improve that value, so clipping a larger threshold to $B$ cannot authorize rejection (3579–3603).

Without evidence the side becomes `unc`, leaving the floating decision in place.

**Reproduction.** I ran the unchanged High 1 Python block from [#961](https://github.com/d-day/pisot-search/pull/961) against each revision’s replay module.\
Its exact root check still accepts the synthetic `t=30` coefficient above the proposed maximum.

| Revision | Confirmations | Failures |
|---|---:|---:|
| `94694442` | 1 | 0 |
| `ac69acdf` | 0 | 1 |
| `0601be70` | 0 | 1 |

The [repaired replay](https://github.com/d-day/pisot-search/blob/0601be707936465d17081c3dc2c3b143f57308c8/analysis/a14_exact_replay.py#L175-L186) flags the false record because clipping strengthens its upper exclusion.\
For the separate C proposal ending at $B+1023$, both Newton and `X` exceed $B$, so the code reaches `unc` by inspection.

> [!NOTE]
> **Low — two size statements in the [design](https://github.com/d-day/pisot-search/blob/0601be707936465d17081c3dc2c3b143f57308c8/docs/reviews/A14_exact_guards_design.md#L132) are inaccurate.**\
> For `t=14` and `L≤120`, the largest `X` is 183,207,198,720 at `n=12`, below $2^{38}$ but above $2^{33}$.\
> C also accepts `X` equal to $B$ despite the strict wording in the design and C comment.\
> Equality is safe because the exact product itself proves the exclusion.

## High 2 closed — repeated roots

The required integer bound is now present (3416–3443).\
It covers the repeated-root decision `D` at ordinary `t=14`, including calls on shorter prefixes.

The resultant vanishes exactly when a polynomial and its derivative share a root.\
For degree $n$, let $S$ sum the absolute coefficients and let $b$ denote bit length.

The determinant has $n-1$ rows of norm at most $S$ and $n$ of norm at most $nS$. Thus for the code’s prime count $m$,

$$
|\mathrm{Res}|\le S^{2n-1} n^n
< 2^{(2n-1)b(S)+n b(n)}
\le 2^{61m}<\prod_{i=1}^m p_i.
$$

Zero residues at all those distinct primes force the integer to vanish. I reproduced the prime selection at 2422–2441 in Python. All 64 values were distinct, with minimum 4,611,686,018,427,385,483 above $2^{61}$.

The unsigned sum checks overflow.\
Overflow or a need for more than 64 primes yields no `D` certificate and leaves this test undecided (3492–3493).

## What the merges changed

Only `ac69acdf` changed A.14 directly.\
I compared the full C block, outside hook and switch lines, replay, mutants and test file across each merge.

- **`94694442 → feb3cb32`** — All five comparisons matched. The merge added separate optional Toeplitz and leaf checks that can change which candidates reach or survive the hooks.
- **`ac69acdf → 0601be70`** — All five matched again. Renamed switches prefer the new spelling when both are set. The A.14 switch kept its name.

**Proof remains blocked.** High 3 still applies to the initial split, lifted ranges, product and shift bounds, and whole-polynomial case removals.\
Even complete records with zero `unc` cannot certify those other decisions.

## Five extra nodes and the cost

The supplied 2027-01-01 comparison used one machine, 59 cells at `t=9–10`, the same `0601be70` build and no cache.\
Answers matched.

| Switch | Nodes | Core-seconds |
|---|---:|---:|
| Off | 196,751,175 | 1,747.8 |
| On | 196,751,180 | 3,013.4 |

**Plausible, attribution undecided.** An undecided check (`unde`) or a disproved rejection (`refu`) can widen a range or keep a candidate (3522–3528, 3574–3576, 3616–3618).\
An uncertified check (`unc`) preserves the floating decision.

One restored prefix can add several visits (3684, 4334), while a proved ancestor failure can remove a subtree (3623).\
The net five cannot identify five decisions or their causes without per-prefix records.

**Cost rose 72.4%.** The range check runs even at shared nodes (3735).\
These are candidates for measurement, with no speedup claimed.

- **Precompute** the checked `X` value and availability once per degree for fixed `t,L`.
- **Try cheap bounds first** when integer endpoint arithmetic fits, falling back to the existing wide calculation on overflow.
- **Reuse exact evaluations** at identical points within one prefix, keyed by polynomial and evaluation mode. Invalidate them whenever inputs change.

I checked the source delta and synthetic replay only.\
I did not rerun C, grid jobs, benchmarks or earlier full reviews.
