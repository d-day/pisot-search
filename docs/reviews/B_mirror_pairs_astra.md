# Review of the mirror-image bound in the exact checker (PR #625)

*Reviewer: `gpt-6.3-astra` at high effort, 2026-12-28. Not the author: Claude Sonnet 5.5 wrote the change; Fable derived the identity.*\
*Reviewed: [PR #625](https://github.com/d-day/pisot-search/pull/625) at `4c43e6d3` (merged at `e58392ef`), against `main` at `e63716bb`.*

**Verdict: approve with conditions.** The mirror arithmetic is sound.\
No new way was found for the fast checker to accept a certificate that the exact checker would refuse.\
The two conditions (a regression test and documentation fixes) were met before the merge.

Nobody else has reviewed this change.\
A first, low-effort `gpt-6.3-astra` pass on Fable's derivation came earlier.\
It checked the same derivation, so it does not count as independent.

## The claim

Some auxiliary polynomials of the root-coordinate certificates are mirror images under `y -> 4 - y`.\
For `c7(y) = y^3 - 5y^2 + 6y - 1` and `c14(y) = y^3 - 7y^2 + 14y - 7`, `c7(4 - y) = -c14(y)`.\
So the roots in increasing order satisfy `s_j = 4 - r_(d-1-j)`.

The old linear bound did not know this.\
It returned a tiny positive number (`2^-88`) for a form whose exact value is `0`.\
The exact checker then refused correct certificates ("the bound is not negative at A1 = N").

`LinForm::upper` is now the least of two bounds.\
One is the old bound (`upper_plain`); the other writes one polynomial of a pair in the roots of the other (`upper_mirrored`).\
The old bound is always among the candidates, so nothing accepted before can be refused now.

The coverage of `A_1` by empty sums keeps `upper_plain` on purpose.

## What was checked

Six items were reviewed; four were confirmed as they stood, and two had a problem that was fixed before the merge.

| # | Item | Verdict |
|---|---|---|
| 1 | Soundness of each bound | Confirmed |
| 2 | Pair accounting | Confirmed |
| 3 | Other users, fast path | Confirmed |
| 4 | Strictness at exactly 0 | Confirmed |
| 5 | Tests | Problem, fixed |
| 6 | Documentation | Problem, fixed |

### 1. Soundness

Every candidate bound is a valid upper bound of the same number, for every coefficient vector.

- **The pair list.** All 23 polynomials were expanded by the binomial theorem, and all 103 roots isolated by exact integer sign evaluations, independently of the PR.
  The result is seven pairs (`c5`/`c10`, `c7`/`c14`, `c9`/`c18`, `c11`/`c22`, `c13`/`c26`, `c15`/`c30`, `c21`/`c42`).
  It is also seven self-mirrors (`c8`, `c12`, `c16`, `c20`, `c24`, `c28`, `c36`) and two without a mirror (`c17`, `c19`).
- **The enclosures.** All 86 directed reflected root positions have complementary endpoints at denominator `2^88`.
- **`mirror_poly`.** It uses the correct Horner recurrence and the `(-1)^d` correction.
- **The elimination identity** `a.r + b.s = 4 sum(b_j) + sum_k (a_k - b_(d-1-k)) r_k` is exact for arbitrary rational coefficients.
  The trace bound stays valid with the minimum coefficient subtracted, whatever the signs.
- **The half-root bound** for an even self-mirror takes the right enclosure end for each signed difference.
  An odd-degree self-mirror would need a root at `2`; the table rejects rational roots, so none occurs.
- **The example** `c14.0 + c7.2 - 4` has old bound exactly `2^-88` and new bound exactly `0`.

### 2. Pair accounting

`upper_mirrored` processes each reflection orbit once.

With both polynomials present, the first one met marks both done.\
With one present, the partner is zero-filled, whichever index is lower.\
No contribution is skipped or counted twice.

### 3. Other users and the fast path

The chain `U_new <= U_plain <= U_fast` holds, so the fast path stays sound.

- **`FLin`** still bounds the plain formula, and its acceptance implication survives the tightening.
  The least slope in its monotonicity argument is above `0.0223` over the table.
- **Empty-sum code** (`SumsCtx` and both implementations) keeps the plain formula, and leaf mode does not call `LinForm::upper`.
- **`process_group`** still orders records by an upper bound of their exact printed value.
- **The printed bound.** "Least negative proved bound" can become more negative where a certificate improves; the fast and exact checkers still print the same maximum.

### 4. Strictness

A bound of exactly 0 is still refused unless a positive slack multiplier exists.

- **`check_leaf`** rejects negative slack multipliers, keeps positive ones and validates their indices.
- **The endpoint comparison** is unchanged.
- **The fast path** needs strict negativity and falls back to the exact function on zero.

### 5. Tests: a problem, fixed

The forced-refusal test stopped at an earlier node than the historical failure.\
On the base code the historical stop was solve `886`, with `c14` in the pattern.\
The forced stop was solve `183`, with no `c14` and a float margin of `-0.0254644`.

So that test covered the shape of the diagnostics event, not the historical failure, and a comment claiming otherwise was wrong.

- **Fix, in the PR before merge:** a direct regression, `the_historical_zero_bound_certificate_is_accepted`.
  It takes the historical pattern and a certificate reconstructed by the reviewer (`den 1`, `lden 15`, 25 zero coordinates, `nu = [1, -1]`, unit multipliers on 15 slacks).
  The exact judge accepts it at bound 0 and refuses the same pattern with no multipliers.
- **The forced test** now says it covers only the event shape and the replay.
- **`#[cfg(test)]`:** the test hook (`force_refuse`) is fully behind it; production calls `accept_why` directly.
- **The randomized mirror tests** are meaningful, though a lower enclosure alone cannot prove soundness.

### 6. Documentation: a problem, fixed

Several texts did not match the code.

- **`DERIVATION2.md` section 9** gave only the cubic case.
  It now states the reversal `d-1-j` and the degree-dependent sign (`c5(4 - y) = c10(y)` has sign `+`).
  It also states that the half-root bound uses signed enclosure ends and no trace.
- **`fast.rs`** had a comment naming `upper` where it meant `upper_plain`.
- **The `certsearch` README and a test comment** described the forced stop as a real one.

## What was not checked

The reviewer did not check these.

- The five historical diagnostic cells themselves.
- The external Q corpus, grid searches, benchmarks and cloud jobs.
- Unrelated fixed-point arithmetic.

## What was run

All release unit suites passed offline in a separate WSL copy: `certcheck` 9, `certcheck-fast` 10, `certsearch` 11 (12 after the added test).\
The original base diagnostic test also passed there and reproduced the eight historical refusals.

## After the merge

`claims-t14-8` ran the merged checker over the whole claims set and ended `PASSED`.\
It built 1,296 claims, with 0 uncovered and 12,170,024 certificates checked, 0 failed.

Its report is in [PR #435](https://github.com/d-day/pisot-search/pull/435), under `analysis/root_coordinate_cuts/certs/claims-t14-8/`.\
That is the checker agreeing with itself on a bigger set, not a second review.

## Still open

A second reviewer is still wanted, as for most items of the review queue.\
So far there is one reviewer other than the author and Fable.

Whether that is enough before the proof relies on the change is for Drew to decide.\
The change does not remove the old bound, so dropping it later would need a new review.
