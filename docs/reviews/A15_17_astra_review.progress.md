# Independent review log

> [!NOTE]
> **TL;DR** — Work on items 15–17 started from `1686e8dd` on `review-15-17`.
> No jobs or proof settings are involved.

## Before reading the implementations

I used the definitions in `q_search.py:227–256,309–339`, `stage1.py:4–11,51–56` and the coefficient convention in `enum_q.c:1–14`.
I have not consulted earlier reviews.

**15.** Write a for the indicator of A, k for minus the trace, x for |Q(0)|, w for Q(4), and S for the root sum.
Then d = 2t + δ + 2 + a and F = 2(2t + δ − k − a − S)/L − 1.
At each conjugate pair the product of derivative magnitudes is Q′(y)² y^(1+δ) (4−y)^(1+a), by differentiating y = 2 + z + 1/z.
Multiplying gives P = disc(Q)² x^(1+δ) w^(1+a) L^(4−d).
Thus the product of the AM–GM inputs is 1/(L⁴ disc(Q)² x^(1+δ) w^(1+a)) or larger if content was counted in L.
A monic cyclotomic block removes its pair products from P.
Use the reciprocal block product to power 1/(2 deg h), times 2 deg h.
Pool remaining factors by weighted AM–GM, omitting an empty pool.
Add δ/(2^a x) + a/(2^δ w).
A numerical split needs both sides of the block-product enclosure since it occurs reciprocally in the two terms.

**16.** In B, −zA = P + P* for integral P and degree-d reversal P*.
At ±1 for even d this is twice an integer.
With δ = 0 this forces both x and w even, positive by the open interval, and w ≡ Q(0) mod 4.
No trace assumption enters.

**17.** A1 and B0 share F and its strict ceiling at each k.
Their endpoint charges, dimensions and reciprocal products differ.
A node may drop only when structurally impossible or impossible for both cases.
Any active-case mask must be inherited only by descendants and restored for siblings.
B0 parity cannot constrain a live A1.
Shared ranges need outward rounding, and reuse requires complete, compatible raw output followed by B0's own tests.

## Code inspection

- **15** — Verified the pooled exponent, endpoint parity improvement in B1 and discriminant retry. The retry reuses the same derivative remainder evaluation.
- **16** — Checked section 4 of the supplied proof against both Python paths and C guards, including nonempty fixed factors.
- **17** — Traced root floors, masks, energy intervals, lattice and moment budgets, cube-pair scope, leaf dispatch and cache publication. Found a way for a missing raw part to become a complete cache. Checking with synthetic files only.

## Synthetic checks

The first Windows run of `python analysis/astra/a15_17_review_check.py` passed all eleven lift and range checks.
The synthetic cubic gave a relative norm error of about 0.000302 in the rounding model.
It is outside the all-real domain.
An empty surviving part produced `cache_complete`, and a mocked exit-zero cursor produced `qcache_hit`.

After the independent derivation and source pass I compared the review list, the earlier A.5, A.6 and A.14 analyses and the cube-pair arithmetic budget.
The shared tree inherits limitations of the underlying tests.
I found no evidence of a lost Pisot unit.

## Final checks

The final targeted rerun passed after adding the signed parity example and directly comparing each lift with its recursively constructed cyclotomic polynomial.
I replaced Markdown trailing spaces flagged by the first whitespace check with explicit line breaks.
PowerShell rendered both documents and all 13 linked files resolved.
No production setting, search output or ledger was changed.
