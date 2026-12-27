# Review of items A.6 and A.9 (same-model review)

*Reviewer: `math-fable`, 2026-12-26.\
Reviewed: `docs/FABLE_REVIEW.md` items 6 and 9, `docs/FABLE_OPTIMIZATION_RESULTS.md`, `docs/SURVIVOR_BUDGETS.md` §5, `muse-resume/pipeline/enum_q.c`, `muse-resume/pipeline/pisot_solver.py` and `analysis/astra/verify.py`, as read in the local checkout of `C:\Dev\pisot-search` on 2026-12-26.\
`enum_q.c`, `pisot_solver.py` and `analysis/astra/verify.py` are identical on `origin/main` at `15050ea` and at `a334aa9`.*

**Verdict: no gap found in the mathematics of either item.**\
One floating-point test in `A.6` rests on a thin measured margin.\
One sentence in `A.9` overstates "exact".

This is a same-model review: both items were written by Fable, so a blind spot shared with the author would stay hidden.\
A reviewer from another model is still wanted for both items.

To reproduce: read the files above, replay the formulas in exact arithmetic, and run `python3 analysis/test_v04_bounds.py` (tests 4 to 6 need `numpy`) and `python3 analysis/test_recertify.py`.\
No `enum_q` run, no search and no node was used.

## How this review was done

This section says what "reviewed" means here, so that nobody reads it as stronger than it is.

- **Derived first:** each bound was derived from its statement before the code was read.
- **Then compared:** indices, signs and scaling in the code were matched to the derivation.
- **Then rounding:** floating-point steps were checked by replay in exact or high-precision arithmetic.
- **Claim levels:** `proven` means the derivation closed. `computer-assisted` means formulas were replayed in exact or high-precision arithmetic. `measured` means only a sample supports the margin.
- **Not used:** earlier review files and the summaries in `docs/FABLE_REVIEW.md`.

## A.6: energy-LP, Toeplitz/Verblunsky and tail-penalty bounds

The claim is that the unit-circle moment, Toeplitz/Verblunsky and energy-LP bounds, plus the certified affine tail penalty, are valid lower bounds.\
They are on by default in every non-RAW mode of `enum_q.c`.

### What was checked

Each numbered claim below is a statement the review tried to prove or break, with the evidence and a claim level.

1. **Energy-LP bound:** valid for any charges `q_w ≥ 0`, any bank member `M` and any truncation `n`.
   - Evidence: expand the double integral of `K_M` in Fourier modes, remove the diagonal, use `K_M ≥ ℒ` on atom–atom and atom–charge pairs, and drop modes `k > n`, which are `≤ 0`. Code: `ck_const_` (`enum_q.c:2285`) and `ck_level` (`:360`).
   - Test: 108,120 random cases at `t = 12..17`, 0 violations, smallest gap 0.0024.
   - Level: `proven`.
2. **Majorant and closed form:** `K_M` majorises `log|2 sin(φ/2)|`, and the code's closed form is that interpolant with `κ_k ≤ 0` for `k ≥ 1`.
   - Evidence: in `x = cos φ` the interpolant has double nodes, every derivative of `½ log(2 − 2x)` is negative, and the node polynomial is `≥ 0`. For all 255 bank members at `t = 8..17`: contact to `8e-14`, max `κ_k = 0.0`, `K − ℒ ≥ −2e-15` on a 4,000-point grid.
   - Level: majorant `proven`; closed form and sign of `κ_k` `computer-assisted`. The sign rests on the cited Cohn–Kumar theorem plus the start-up check at `:2265`, which was not re-proved.
3. **Verblunsky identities and signs** (`vb_levinson`, `vb_tail_`): `det T_{N−1} = ∏β_k` and `T = V*V`; the Szegő recursion at `z = ±1`; `Φ_N(0) = 1`. Code `:333-356` and `:2146-2155` match. Level: `proven`, with a `computer-assisted` check at `t = 6` to 12 digits.
4. **Exact moments and tail rows** (`vb_prepare` `:301`, `vb_set_moment` `:323`, `tp_build`): Newton's identities on `L∏(z − z_j)`. An exact-integer replay of 615 rows in 66 cases (`t = 9..17`, `L = 2, 3, 7`) equals the true `L^k c_k`. Level: `proven` for the lemma, `computer-assisted` for the code.
5. **Tail certificate** (`tp_node_prepare`, `tp_pen`): a valid lower bound on the tail energy for any `λ`, with `|A_j| ≤ L·C(2t,j)`. Cauchy–Schwarz with `ρ = rb + X·rg`; coefficients at `:930-948` and `tp_B_` at `:2304` match. Level: `proven`.
6. **Mode wiring** (`A0`, `A1`, `B0`, `B1`, `A1B0`): `:2165-2172`, `:403-413`, `:1631-1641`, `:2388-2406`. Variant 1 carries charge ½ at `−1` iff `δ`, and ½ at `+1` iff case A; `A1B0` takes the weaker of the two. Level: `proven` by reading.
7. **`__int128` guards:** they only switch bounds off and never feed a wrong value forward (`:309`, `:317`, `:781-785`, `:804-827`, `:2143`). Magnitude sums are capped at `1e36`, below the `1.7e38` range. Level: `proven` by reading, not executed.
8. **Energy and tail float tests** (`lb_ck > cur_F0*(1+1e-6)`, `ck_c_interval`, both tail tests): rounding of the double sums is at most about `1e-11` in `log D`, against a slack of `N·1e-6 ≈ 3e-5`. Level: an explicit estimate, not a formal proof and not measured against the C binary.
9. **Toeplitz `log D` bound** (`vb_toep_mode_lb`): 19-digit decimal Levinson against 90 digits on about 18,000 synthetic configurations gave a worst error of `2.1e-8` in the log sums, against a slack of `3e-5`. Level: `measured`.
10. **Toeplitz infeasibility test** (`om < -1e-9L`, `enum_q.c:344`): the same experiment gave a worst `α` error of `3.0e-11` at `t = 14`, `4.9e-11` at `t = 15` and `1.3e-10` at `t = 17`. A false verdict needs an error above `5e-10`, and none occurred. Level: `measured`, with no proved margin.

### Gaps and weak points

These are the places where the review could not close an argument, or where a document says more than the code does.

- **Thin margin (claim 10).**
  The comment at `enum_q.c:340-343` says `|alpha error| < 1e-10`, but nothing proves it, and the proxy reached `1.3e-10` at `t = 17`.
  The measured margin is about 17 times at `t = 14` and 10 times at `t = 15`, on synthetic data in a proxy arithmetic.
  - **Failure scenario:** a real survivor whose true `1 − α_k²` is below about `1e-9` at a level where earlier levels were healthy, with Levinson error above `5e-10`, would count as infeasible and be skipped.
  - **How likely:** by a rough estimate, such near-degenerate survivors pass AM–GM only for `L ≳ 29` at `t = 14` and `t = 15`. No instance was found.
- **Uncovered rounding (claim 5).**
  - `gb` is a rounded long double (`:829`).
  - `256ε·a0` is scaled by `|gb + off|`, so it does not cover that rounding when `gb ≈ −off`.
  - The uncovered error is at most about `1e-14` in the penalty, absorbed by the `1e-6` slack at `:1687` and `:1808`.
  - This is not a soundness gap, but "rows are exact" overstates it.
- **No long-double guard.**
  `gam` hard-codes the x87 epsilon.
  The leaf code checks `LDBL_MANT_DIG` (`:1347`), but the tail penalty and Levinson do not.

### Not checked

This list is what the review did not read or run, so a gap here is not a pass.

- **`vb_whole_lb` premise** (the AM–GM form, the exponent `d + 2t` of `L`, `extra_min`): it belongs to items 14 and 15. Both known witnesses pass it, but they have `L = 1`, so the `L` exponent is untested.
- **Earlier exact prunes and modes:** `Q0_max`, `Q4_max`, S-mode, `ENUM_Q_TP_FAST=1` and `lat_prune` (item 5).
- **The C binary:** `enum_q` was not run, so nothing compares its floats with exact arithmetic.
- **`analysis/test_v04_bounds.py`:** tests 1 to 3 passed. Tests 4 to 6 did not run, because WSL has no `numpy`. The file re-implements the formulas in Python and does not exercise `enum_q.c`.

## A.9: direct test of the polynomials ASTRA's walk leaves

The claim is that when the walk of item 2 runs to full depth, the polynomials it leaves are the only ones in the simplex that can be Pisot.\
Each is decided by a Schur–Cohn count of its roots outside the unit circle.

### What was checked

The claims below follow the same format as for `A.6`.

1. **Completeness flag:** `info['complete']` is set only when the walk ran every level with no cap and no early return.
   - Evidence: `analysis/astra/verify.py:143` is the only place it is set. The cap return (`:104`) and early returns (`:73`, `:77`) skip it. `_astra_attempt` requires it at `pisot_solver.py:309`. A walk cut at 5 prefixes returned `info = {}`.
   - Level: `proven` by reading, plus one run.
2. **One polynomial per path, none missing:** each surviving path is exactly one polynomial, and every `P` in the simplex that passes the walk's conditions is in the list.
   - Evidence: the enumerated integer `c` at `verify.py:107` equals `(seq·D)[n+2] = P_desc[n+1]`, because `D[1] = −L`. Case A walks to index `d//2` and case B to `d−2`, with the forced-coefficient check at `:110-112`. The rest follows from `P[i] − sign·P[d−i] = D[i]` (`:133-136`).
   - Level: `proven`, conditional on item 2 (the walk's necessary conditions), which was not re-reviewed.
3. **Dropping `P` with `resultant(P, P*) = 0` loses nothing:** `|P(0)| = 1` and exactly one root outside force `P` irreducible. If `β` and `1/β` were both roots, `P` would be reciprocal with roots paired across the circle, impossible for degree `≥ 3`. Level: `proven`.
4. **The count is exact:** `outside` returns the number of roots with `|z| > 1` when no root is on the circle, and raises on a tie.
   - Evidence: Rouché on `|z| = 1`. For `|a_n| > |a_0|`, `a_n p − a_0 p*` has the same zeros inside as `p` plus one at 0, and none on the circle. The reversal branch uses `out(p) = n − out(p*)`.
   - Test: against numeric roots on random polynomials, 4,204 agree, 0 mismatch and 1,186 ties were raised.
   - Level: `proven`, with a `computer-assisted` cross-check.
5. **Right polynomial:** `P` leading-first, times `2z + 1`, with `P_desc[0] = 1` and `P_desc[1] = k`. The degree-16 witness appears leading-first in the candidate list with count 1, and its reversal gives 15. Level: `proven`, with a `computer-assisted` control.
6. **No EMPTY from a cut or undecided walk:** `pisot_solver.py:306-314` and `:324`. `test_exact_root_count` and `test_astra_candidates_settles_without_lll` pass in WSL. Level: `proven` by reading; tests `measured`.
7. **Every EMPTY rests on an exact count:** false as worded, see below. On 78 of the 110 hard survivors rerun (626 candidates, counts matching the recorded file), every count was exact and `≥ 2`, with 0 ties. Level: `measured`.

### Gaps and weak points

These are the places where a document says more than the code does.

- **Wording gap (claim 7).**
  - At `pisot_solver.py:207-216`, a tie (`n_out is None`) with a clear "not Pisot" numerical verdict drops the candidate using `mp.polyroots` at 60 digits.
  - A wrong EMPTY would need that root-finding, on a squarefree polynomial of degree about 40, to be wrong by more than `1e-9`.
  - That is not credible, but it is not exact.
  - `docs/SURVIVOR_BUDGETS.md` §5 states this correctly, and item 9 of `docs/FABLE_REVIEW.md` did not.
- **Asserts that vanish.**
  The `assert`s at `verify.py:132` and `:137` disappear under `python -O`.
  They are not load-bearing: integrality holds by construction.

### Not checked

This list is what the review did not read or run, so a gap here is not a pass.

- **Item 2 itself:** the moment and PSD conditions, the range `[lo, hi]` and the fixed-mass terms.
- **Hard survivors:** the 32 slower ones were not rerun, and tie frequency in case B is unknown.
- **Recording:** `recertify.py`, `cluster/certify_rows.py` and how they record the method.

## Could either item skip a real Pisot polynomial at t = 14 or 15?

Nothing was found that does.

- **`A.6`, integer side:** no. `ipowL_` stops at `1e34`, `vb_prepare` at `1e30` and `1e36`, and tail rows need `L^k` up to `k = 2t−5` (available for `L ≤ 22` at `t = 15`). Beyond those the bounds switch off, and nothing is wrongly cut.
- **`A.6`, energy sums:** no `t`-dependent risk found. Rounding is about `1e-11` against a slack of `3e-5`.
- **`A.6`, Toeplitz:** the only `t`-dependent precision. Levinson error grows with `t`, and the measured margin on the infeasibility test is about 17 times at `t = 14` and 10 times at `t = 15`. This is undecided as a proof, with no failure observed.
- **`A.9`:** no. The integers have arbitrary precision, and nothing depends on `t`.

## Mismatches between documents and code

These are recorded here and not fixed in this change.

- **`docs/FABLE_REVIEW.md` item 9:** says each leftover "is decided by an exact Schur–Cohn count". The code decides ties numerically.
- **Bank range:** `docs/FABLE_OPTIMIZATION_RESULTS.md` §3.2 and the `enum_q.c` header say `M = N..3N+2`. The code (`:2250-2252`) uses steps of 1, 2 and 4, an upper end `3(N+maxpts)+2` and at most 128 members. Harmless.
- **Toeplitz gate:** §3.3 lists the Toeplitz terms as always in `logD_max`. The code evaluates them only when `lb_ck >= toep_gate * cur_F0` (`:1818`). Harmless.
- **"Exact interval for E_n":** the `enum_q.c:20` header says exact, but `ck_c_interval` is double precision with a `1e-6` tolerance.
- **"The rows are exact":** §9. They are exact integers, then rounded to long double before the certificate.
- **`|alpha error| < 1e-10`:** the comment at `enum_q.c:341` is not supported by the measurement at `t = 17`.
- **`search_complete`:** the `certify_Q_simplex` docstring lists it, but the results of `astra_exact` and `astra_candidates` omit the key.

## What would settle the open points

Two things would close what this review left open.

- **Toeplitz margin:** a node run under the harness that decides pruned nodes again in exact arithmetic would settle claims 8 to 10 of `A.6`. It needs a proposal to Drew first.
- **A second reviewer:** both items still want a reviewer from another model.
