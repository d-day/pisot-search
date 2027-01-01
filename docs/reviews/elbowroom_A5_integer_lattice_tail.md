# Review of item A.5: the integer-lattice tail

*Reviewer: Fable, 2026-12-22. Reviewed: [INTEGER_LATTICE_TAIL.md](../INTEGER_LATTICE_TAIL.md)
and `tp_build`, the capture block of `tp_node_prepare`, `lat_check_leaf`, `lat_dfs` and
`lat_prune` in `muse-resume/pipeline/enum_q.c`.*

**Verdict: reviewed, no gap found in the lattice step, given item 6.** The step rejects a
node only when no integer completion can meet a condition the search already holds. I
found no error in the logic. In an exact test of 31,849 rejected nodes, none was rejected
wrongly. The step's allowances for rounding are chosen by hand, not derived, so that part
rests on measurement: the rounding used at most 16% of the allowance.

**A gap was found elsewhere on the way**, in the older leaf test of the same program. It
is described [below](#found-on-the-way-the-leaf-test-loses-real-polynomials-from-t--15)
and is now item 12 of the review list.

The document under review is a proposal with measurements and no proof. The argument
below is mine, written against the code.

## The claim, and what it rests on

At a node the coefficients A₁..A_n are fixed and u = t − n are still unknown. From
item 6 the search holds, for each charge variant, a condition every valid completion
meets:

    Σ_{k>n} w_k (c_k + o_k)² ≤ T,    T = bnd_no_tp − req.

Here c_k are the power sums of the roots of A, and w_k ≥ 0 and o_k are the kernel weights
and charge offsets. The older tail penalty (item 6) minimises the rows k = n+1..2n−1 over
real unknowns. This step uses that the unknowns are integers, and adds the rows up to
k = 2t − 1. It runs when u is 2 or 3.

**This review takes the condition as given.** Whether T, the weights and the offsets are
right is item 6, which is not reviewed yet.

## The argument, checked step by step

| Step | What it needs | Checked |
|---|---|---|
| Any set of rows may be used | Every term is ≥ 0, so a sum over fewer rows is still at most T | Yes. Rows with w_k = 0 are skipped in both places |
| Rows n+1..2n−1 are linear in the unknowns | Newton's identities, with A_j = A_(2t−j) | Yes. A product of two unknowns first appears in row 2n+2. The exact test asserts linearity on every node |
| Rows up to 2t−1 are known exactly | The same identities; A_(2t) is not needed below row 2t | Yes |
| Splitting the linear rows | Their sum is the least value over real unknowns plus a squared distance in the QR coordinates | Yes, for an exact QR |
| Search radius | S = T − (tail penalty) + margin, so the penalty must not exceed that least value | Yes. Item 6 certifies it, and the exact test confirms it on every node decided: the penalty never exceeds the least value |
| Stored basis | Orthonormal, and each coordinate equal to y_z + Σ R_zi x_i up to the stated error | Yes. The error term `err[z]` bounds the mismatch for every point in the box. The basis is orthonormal to 1.1·10⁻¹⁵ |
| The box | \|A_j\| ≤ L·C(2t, j) | Yes. A/L is monic of degree 2t with all roots on the unit circle |
| Every integer is tried | At each level all integers in the interval are visited, outward from the nearest | Yes |
| Leaf of the lattice search | The full sum to row 2t−1 is compared with T, not with S | Yes. The rows are computed in double precision with an error bound of 10⁻¹¹ times their running magnitude; my estimate of the true error is under 3·10⁻¹³ times it |
| Giving up | If the budget of 64 search nodes runs out, the node is kept | Yes |
| Several variants | The node goes only if every variant fails | Yes |

## Differences between the document and the code

The document is a proposal; the code is narrower in each place.

| Document | Code |
|---|---|
| Unknowns E, in a Maclaurin and Newton box | Unknowns A, in the box \|A_j\| ≤ L·C(2t, j) |
| u up to 4 or 5 | u = 2 or 3 (`lat_max_u = 3`) |
| "Budget-cap the enumeration" | 64 search nodes, then the node is kept |
| "Gate on slack < ~15" | The same (`lat_slack = 15`) |

## Rounding

The code works in double precision and protects itself with fixed allowances, not with
derived error bounds:

| Where | Allowance |
|---|---|
| Search radius S | 10⁻⁴ + 10⁻⁵(1 + \|bound\|) |
| Each coordinate | `err[z]` + 10⁻⁷(\|y_z\| + 1) |
| Total at the leaf of the lattice search | 10⁻⁵(1 + \|bound\|) |

The risk would be a coordinate that is small only because large terms cancel: the
allowance scales with the result and the rounding scales with the terms. The patched build
measures this on every call, as an upper estimate of the rounding divided by the
allowance. The estimate counts the cancellation inside the dot products and takes every
unknown at the edge of its box.

| Rounding, as a share of the allowance | Small cells and survivors (t ≤ 13) | Next to real polynomials (t ≤ 17) |
|---|---:|---:|
| In the rows and the constant part of a coordinate | 2.5% | 16% |
| In the sum over unknowns already fixed | 0.002% | 0.00005% |
| Calls of the lattice step measured | 121,207 | 224,583 |

So the allowances held everywhere, by a factor of 6 at worst. That worst case is at the
largest t tested, and the share grew with t.

## Tests

`analysis/astra/lat_check.py` (new). Output: `analysis/astra/lat_check_run.txt`. The test
builds `enum_q.c` with `lat_prune` changed only to print the nodes it rejects.

**`prunes`: rejected nodes decided again, exactly.** For each printed node the test takes
T, the weights and the offsets from the run and everything else from the integers. All
quantities are then rational, so there is no rounding at all. It lists every integer point
whose linear rows stay within T + 1/2 and compares the full sum of each with T.

Nodes come from 150 runs on small cells at trace −2 (t = 6 to 11, five modes, the first
coefficient fixed just below its ceiling) and from 1,195 runs next to the survivors of the
production search (t = 11 to 13, the last five levels free within ±6).

| | |
|---|---:|
| Rejected nodes decided again | 6,271 |
| of which at t = 6 to 11 | 3,713 |
| of which at t = 12 and 13 | 2,558 |
| Charge variants decided | 8,659 |
| of which rejected by the tail penalty alone | 573 |
| of which rejected by the lattice search | 5,576 |
| of which rejected with the quadratic rows | 2,510 |
| Integer points listed and summed exactly | 8,906 |
| **Rejected nodes with a point that meets the condition** | **0** |
| Smallest (full sum − T) over all points | 0.0015 |

**`broken`: can the test fail?** Four copies with a deliberate error in the lattice step.

| Deliberate error | Rejected nodes decided again | Found wrong |
|---|---:|---:|
| Search radius a quarter of the right one | 4,913 | 1,024 |
| Tail penalty subtracted three times | 4,746 | 451 |
| Only the nearest integer tried at each level | 4,029 | 712 |
| Quadratic rows allowed a quarter of the right total | 4,042 | 633 |

**`planted`: real Pisot polynomials.** The search is run along the path of real Pisot unit
polynomials with t ≥ 6, once with every coefficient fixed and once with the last five
levels free within ±6. Each polynomial must be printed, and nodes rejected next to it are
decided exactly as above.

| | |
|---|---:|
| Real Pisot unit polynomials (t = 6 to 17; L = 1 to 4 and above; all of trace ≥ 0) | 2,564 |
| Runs of each kind (A1 and B0 are also run in the shared mode) | 3,745 |
| Runs in which the lattice step was called | 3,745 of 3,745 |
| **Polynomials the lattice step loses** | **0** |
| Rejected nodes decided again | 25,578 |
| Integer points listed and summed exactly | 737,833 |
| Rejected nodes with a point that meets the condition | 0 |
| Polynomials not printed, with the lattice step on or off | 6 (8 runs of each kind) |

The last row is the gap described next. The lattice step is not involved: the same six
are missing with `ENUM_Q_LAT=0`.

## Found on the way: the leaf test loses real polynomials from t = 15

Six real Pisot unit polynomials are not printed by `enum_q`. All have L = 1, trace +1 and
t = 15 to 17 (degrees 33 to 37, the family xⁿ(x² − x − 1) ± (x² − 1)). They are printed
in RAW mode and rejected in every other mode, with the energy bounds, the tail penalty,
the leaf factored test and the lattice step each switched off in turn.

The cause is step 4 of `rec`, the comparison of the whole-polynomial AM–GM bound `lb`
with the total mass:

    if(lb > cur_F0 * margin) continue;      /* margin = 1 + 1e-7 at the leaf */

At the leaf, `lb` uses the discriminant of Q, computed in double precision from the values
of Q at the roots of Q'. The comment calls it exact. Those values come from sums with heavy
cancellation, and the error grows quickly with t. For these six polynomials the bound is
met with equality (lb = F0 to 80 digits), so any error above the margin rejects them.

`analysis/astra/leaf_check.py` (new) measures this. Output:
`analysis/astra/leaf_check_run.txt`.

It runs the search along the path of each polynomial and compares the numbers of the leaf
test with their values at 80 digits, the discriminant being taken from its exact integer
value. The margin of the test is 10⁻⁷, relative, on `lb`.

| Polynomials | t | Number | Largest error of the log discriminant | Largest relative error of `lb` | Error above the margin | Not printed |
|---|---:|---:|---:|---:|---:|---:|
| Real Pisot units | 6 | 236 | 1.3·10⁻¹² | 1.3·10⁻¹³ | 0 | 0 |
| | 7 | 233 | 1.4·10⁻¹¹ | 1.8·10⁻¹² | 0 | 0 |
| | 8 | 227 | 3.9·10⁻¹¹ | 4.6·10⁻¹² | 0 | 0 |
| | 9 | 221 | 8.0·10⁻¹⁰ | 6.9·10⁻¹¹ | 0 | 0 |
| | 10 | 224 | 2.5·10⁻⁹ | 1.9·10⁻¹⁰ | 0 | 0 |
| | 11 | 219 | 2.8·10⁻⁸ | 2.1·10⁻⁹ | 0 | 0 |
| | 12 | 218 | 1.6·10⁻⁷ | 1.3·10⁻⁸ | 0 | 0 |
| | 13 | 221 | 1.2·10⁻⁶ | 7.8·10⁻⁸ | 0 | 0 |
| | 14 | 212 | 1.7·10⁻⁶ | 1.2·10⁻⁷ | 1 | 0 |
| | 15 | 219 | 2.2·10⁻⁵ | 1.3·10⁻⁶ | 75 | 1 |
| | 16 | 210 | 1.3·10⁻⁴ | 8.0·10⁻⁶ | 152 | 2 |
| | 17 | 126 | 1.4·10⁻³ | 8.5·10⁻⁵ | 120 | 3 |
| Production survivors | 11 | 3 | 1.1·10⁻¹⁰ | 4.4·10⁻¹² | 0 | |
| | 12 | 27 | 6.9·10⁻⁸ | 3.6·10⁻⁹ | 0 | |
| | 13 | 1,163 | 6.3·10⁻⁷ | 2.4·10⁻⁸ | 0 | |

The error grows by a factor of about 6 for each step in t, on average. A real polynomial
is lost only when the error is above the margin *and* pushes `lb` up past F0. So most
polynomials with an error above the margin are still printed: they have room between `lb`
and F0. The six lost ones have none. At each t, three or four of the real polynomials meet
the bound with equality. Two more survivors at t = 11 never reach the leaf test (see the
next section).

What this means for the search:

* **t ≤ 12: not affected.** The largest error measured is 13% of the margin.
* **t = 13: nothing can be lost at the errors measured, but the room is small.** The
  largest error is 78% of the margin on the real polynomials and 24% on the production
  survivors. This is measured on 1,384 polynomials, not proved for every leaf.
* **t = 14: the error can exceed the margin** (1 of 212 real polynomials). None was lost.
* **t = 15 to 17: affected.** A real polynomial whose bound is met with equality, or
  nearly, can be rejected, and six were.
* **No trace −2 polynomial is known to be lost.** The six lost polynomials are outside
  the production search (it runs trace −2 and L ≥ 2). Whether a polynomial of trace −2
  with L ≥ 2 can sit that close to equality is not known, so the search is not proved
  complete at t = 14 to 17 until this is fixed.
* **Fix, not made here:** compute the leaf discriminant with an error bound (or exactly,
  from integers) and add the bound to the margin. This changes production code. The
  rejections are not logged, so the cells with t ≥ 14 have to be run again after the fix.
  For t = 13 a proved error bound below the margin would settle it without a rerun.

## Found on the way: a production cut missing from the list

Two of the 1,195 production survivors are no longer printed by the current `enum_q`.
The lattice step is not the reason: they go with it on or off. They are rejected by the
endpoint-first integer cut (`ep_on`, commit `e54d1da`, enum_q v0.6), which is on by default
in B1 together with the endpoint parity rule. Both survivors had already been certified
empty, so nothing is lost. But the review list said the endpoint-first work was "an
experiment with no production change". That is out of date. It is now item 11 in section
A, not reviewed.

## Limits of this review

* **One reviewer.** A second review from another model is still wanted.
* **Conditional on item 6.** The exact test takes T, the weights and the offsets from the
  run. A wrong T would pass this test.
* **The rounding allowances are not proved.** They held on every call measured, on one
  compiler and one CPU, with a factor of 6 to spare at t = 17. Nothing was measured above
  t = 17.
* **What was sampled.** Small cells with t ≤ 11 at trace −2; the neighbourhoods of the
  1,195 production survivors at t = 11 to 13; and real Pisot polynomials with t = 6 to 17,
  none of negative trace. Deep nodes at t ≥ 14 away from a real polynomial were not
  sampled, because a capped search rarely reaches them.
* **Defaults only.** `ENUM_Q_LAT_U` above 3, other budgets, and `ENUM_Q_TP_FAST=1` were not
  tested. Production sets none of them.
