# Independent review of `ENUM_Q_CUBE_PAIR_A=1`

The positive mass argument holds for ordinary unit completions.  
Proof use also depends on the actual numeric inputs and on coverage when work resumes.

## Scope and progress

I read commit `af036bc8db80c5c4de29566da99bae1fe3c19229` by object ID.  
At inspection the clean checkout pointed to `c351ab1c` and local `origin/main` to `affea18a`.  
The requested source, notes and tests showed no differences between the pinned object and checkout.

- **First pass** — Checked the winding proof, charges, score, gate and moment recurrence.
- **Evidence** — Located both local benchmark directories and the replay output. Its summary reports seven started cells.
- **Scope** — No repository changes, grid work, cloud jobs, proof settings or new benchmark runs. All results below concern this pin.

## Decision

**Request changes before proof use.**  
I found no wrong sign, false cut or cursor error in the intended tree.  
The current default-off research implementation can stay in that role.

- **Blocking, high confidence** — Bind numerical validation to the actual executable and all eligible inputs, or confirm proposed removals with outward bounds. The existing evidence samples the initial constants and a small subset of decisions.
- **Blocking, high confidence** — Make promotion an explicit version and settings change with approval. The pinned worker correctly refuses the research switch in proof work.
- **Expansion, high confidence** — Keep `cpc_allow` at `{13, 4, 7}`. The case for further measurements is strongest at `A13.1.8`. Other cells have sparse or absent evidence.
- **Confidence** — High in the exact inequality and sign logic, high in the recorded sample comparisons, moderate in portability across untested builds. I do not certify an unconditional floating-point exclusion.

## Mathematical review

A valid completion must satisfy a nonnegative score for its own case at every prefix.  
Only that implication is needed.

### Poles and total mass

I independently checked `proof_a.md` §§1–2 against the hypotheses in `REVIEW.md`.  
Take a monic integer unit with constant sign s, trace −2, degree D greater than two, one simple positive root θ above one, and every other root strictly inside the circle.

On the circle the reciprocal-to-original ratio has angle D times the input angle minus twice the argument of the polynomial. The inside factors each wind once and the exterior factor never winds. The net angle change is therefore −2π(D−2).

Start away from s. Continuity forces at least D−2 distinct preimages of s, one per intervening lift of its angle. In the difference below the leading and constant terms cancel, leaving room for exactly that many nonzero roots counted with multiplicity.

$$
\mathcal D=P^*-sP=szH.
$$

All crossings and the origin are simple. Each intervening level is crossed exactly once and downwards, so the angular derivative is negative there. Global monotonicity is unnecessary.

The inside moduli multiply to 1/θ. Each exceeds this product since at least two are strictly below one. Thus P retains sign s at 1/θ, so H is positive at θ and has positive leading coefficient L.

At a crossing differentiating the ratio gives the following normalized weight, with ordinary residue equal to −ζ times this weight.

$$
r_\zeta=-\frac{P^*(\zeta)}{\zeta\mathcal D'(\zeta)}
=-\frac{1}{\psi'}=\frac{|P^*(\zeta)|}{|H'(\zeta)|}>0.
$$

Put h equal to minus the sum of the roots of H. The constant terms of the Laurent expansions of the ratio P* over the difference at zero and infinity give the mass by subtraction. The pole at zero contributes no constant.

$$
W=(h-2)/L-(2+L-h)/L,\qquad h=A_1/L-\epsilon+\delta.
$$

Consequently the shared numerator is twice the unshifted first coefficient minus four times L minus L squared. For `A0` the multiplier four becomes six. The `+1` and `−1` factors follow by direct evaluation of the ratio at the endpoints.

These deductions depend on a positive exterior root and on the unit hypothesis. A modulus-only hit still needs a sign check. Non-units, circle roots, factored quotients and negative exterior roots have no clearance from this argument.

### Removing poles and adding charges

I checked the pair energy and truncation against `astra/kernel.md` §§1–3 and 5.  
They apply to either factor choice even before divisibility is known.

Keep the positive endpoint. Remove the negative endpoint when present and the primitive cube pair exactly when Q vanishes at one. Integer nonvanishing at −1 and the positive integer norm at the cube roots give the removed mass floor.

$$
e=\delta/X+2f/(\sqrt3Y).
$$

When the negative endpoint is absent, X is at least two from the retained positive endpoint in `A0`, or from twice the original polynomial value at −1 in `B0`. When the cube pair is absent, Y is at least the absolute value contributed by the retained endpoint, since Q at one is a nonzero integer.

The integer resultant of the remaining polynomial with the reciprocal has absolute value at least one. Multiplying the remaining derivatives gives the factor below, where Δ is the squared absolute Vandermonde of the remaining roots.

$$
L^N\Delta(X/L)^\delta(Y/L)^{2f}.
$$

Apply arithmetic–geometric mean to the remaining weights. Add charges a/2 and b/4 at the negative endpoint and each cube site, respectively. Their ordered mutual interaction is b squared times log three divided by sixteen, since the other distances are one.

Optimizing the removed mass shares gives the following coefficients, including zero excess by continuity. Absent sites instead contribute minus the excess times the log of the respective lower bound.

$$
N=2t+\epsilon-2f,\quad D=2t+\epsilon+\delta+2,\quad
J=N+\delta\lambda+f\mu,\quad U=D+N+\lambda+\mu-J.
$$

The even-order Hermite remainder has nonnegative node product and negative derivative of the interpolated logarithm, so the interpolant is an upper bound. The cosine transform gives the bank formula at `enum_q.c:3288–3306`. The positive series difference in §5 gives nonnegative weights, including the reflected frequencies, so dropping later subtractions is safe.

The signed moment and accumulated score therefore agree with `kernel_a.md` §2 and `enum_q.c:523–536,567–574`.

$$
y_k=(-1)^k(c_k+\epsilon)+(\delta+\lambda)/2+(\mu/2-f)\cos(k\pi/3).
$$

$$
0\le B_j=pT^2-v(N+S)-I+U\log L+J\log(LW/J)+E-\sum_{k=1}^j w_k y_k^2.
$$

Retaining fourth and sixth roots is safe. No value at those sites appears in a denominator. The optional positive-endpoint construction in §3 removes that root first, and at unit excess its interaction and entropy increments cancel. Its lowercase d denotes twice the charge, distinct from degree D. It is unused here.

All 24 charge pairs across the six bits agree with §5. They need no optimality assumption. One negative upper bound suffices for its bit, while the other alternatives keep their own bits. This avoids relying on either shared-cache completeness or the earlier alive-mask theorem.

### Evidence for the identities

The earlier `REVIEW.md` predates the pole proof and the real-unit suite.  
The four archived example prefixes still test arithmetic only.

- **Prior review** — I inspected `review_poles/poles.py`, `NOTES.txt` and `poles.out`. They report 938 units, zero failures and one genuinely unsettled coprime candidate. I did not rerun that sample. The endpoint check uses exact fractions through `ev`.
- **My check** — `python -I -B analysis/cube-pair/astra_a/proof_checks_poles.py` passed 246 constructed examples and both recurrence examples, with masses 3 and 5.
- **My check** — `python -I -B analysis/test_cube_pair_real_units_a.py -v` passed all 17 tests on 208 units. I counted 157 with t at least 13 and L at least 4. All 157 have positive traces from 3 to 10.
- **Limit** — The sole trace −2 example in that file has degree 38 and L equal to 1. The minimum score lower bound in the 157 examples was about 63.09. Changing N by one or choosing an odd order produced no negative scores in the controls, so the separate identity checks matter.


## Implementation and numerical safety

The direct sum has ample margin under explicit accuracy assumptions.  
The source does not enforce all of them.

### Gate and state

I followed the control flow in `muse-resume/pipeline/enum_q.c`.  
Line numbers refer to the pinned object.

- **Gate** — Lines 467–522 require raw `"1"`, parsed trace parameter 2, `MODE_A1B0`, bank slot zero of order twice t and the inclusive allow-list row. The caller skips factored mode. An absent or wrong first bank member disables this cut. The probe independently permits `MODE_A0` and t from 13 through 17.
- **Initialization** — Lines 3350–3371 and 3417–3470 use the full polynomial. `AZ_[1]` equals twice t times L minus the first E value. The local `a1` adds L for `A1`, exactly canceling the extra term in its mass formula. Ledger `A_coeffs_asc` cannot replace `AZ_` for the Newton sums.
- **Mask** — Lines 539–593 start from `0x0F` or `0x30`, compute every live pick from the parent, and clear a bit only on a finite score strictly below `CPA_KILL_BELOW`. A second valid pick can clear a bit even if another is nonfinite. A nonfinite result alone cannot clear it under normal floating-point semantics.
- **Branches** — Lines 2601–2614 and 2642–2649 test the current moment in both branches of `ENUM_Q_A1B0_ALIVE`. The existing mask affects which prefixes arrive. The new test never consults or mutates it. An empty mask skips the entire prefix only when cutting is enabled outside test builds.
- **Backtracking** — Depth-indexed storage preserves the parent across siblings. No update occurs at the leaf. At line 2700 `cpa_carry` copies only the mask. This is safe because `vb_ok_[n]=0` prevents every descendant from using an uninitialized accumulator through line 664. Preserve that invariant.
- **Resume** — Lines 2405–2436 and 3352–3353 replay ancestors, stop before processing the cursor candidate and resume inclusively. `resuming` suppresses counts while rebuilding scores. The trace can still contain those ancestors. In `q_search.py:1134–1179` suffix pieces separate at their first larger coefficient. Plain splits can count a shared killed ancestor more than once.
- **Build** — Exclude `CPA_TEST_CUT`, `CPC_TEST_ALLOW_*`, `CK_DUMP_A`, perturbations and threshold overrides from proof binaries. Reject finite-only or unsafe math optimizations. I ran `gcc -O3 -fno-math-errno -march=native -fsyntax-only muse-resume/pipeline/enum_q.c` in the Ubuntu login shell. It passed. This did not execute the enumerator.

### Integer recurrence and charged moments

The recurrence computes scaled Newton sums without taking powers of approximate roots.  
Here is a bound on every possible true completion in both the current and proposed ranges.

$$
A_n=\sum_{i=0}^n(-1)^i {2(t-i)\choose n-i}E_i,\qquad
S_n=L^nc_n=-n A_n L^{n-1}-\sum_{i=1}^{n-1} A_iL^{i-1}S_{n-i}.
$$

The signs of the last E contribution in `vb_set_moment` are correct. For a possible completion the roots of Q are in the open interval from zero to four, and G has its roots on the circle. Thus

$$
0<E_i\le L{t\choose i}4^i,\quad |A_i|\le L{2t\choose i},\quad |S_i|\le 34 L^i.
$$

The absolute binomial expansion at each index is bounded by the sum of all coefficients of the polynomial below. Its value at one is at most eight to the eighteenth power.

$$
L((1+x)^2+4x)^t.
$$

Even through depth 17, bounding the absolute Newton base, the last E contribution together with its base term, and all cross terms gives

$$
17\cdot8^{18}\cdot8^{16}+16\cdot8{34\choose17}\cdot34\cdot8^{16}<8.7\cdot10^{31}<2^{127}-1.
$$

This also leaves ample room for the binomial table, powers and intermediate products on such a path. At tested depths the denominator is at most two to the power 48, and the numerator has magnitude at most 34 times that. With at least 53 bits of precision, integer conversion, division, conversion to double and adding an exact dyadic offset cost less than 1e−12 in absolute error.

The magnitude check in `vb_prepare:672–679` comes after signed products and additions. It cannot by itself detect signed overflow safely. The completion bound above does not audit every infeasible prefix or every other pruning routine. For a whole-program guarantee, establish the range for all reached parents or use checked operations before relying on this guard.

I enumerated the offsets of all 24 C picks over the six residue classes. The largest absolute offsets in bit order are 20.5, 16.5, 19, 15, 20 and 16. In particular,

$$
|y_k|\le34+20.5=54.5<64.
$$

This is a bound for possible completions with the specified picks. It need not hold on arbitrary probe lines, for larger picks, or for a rearranged difference of squares.

### Floating-point budget

I verified the sufficient budget in `kernel_a.md` §7 for the actual update order.  
The following conditions separate the mathematical result from the numerical assumption.

For a possible completion, W has a positive integer numerator and denominator at most 64. It is at least 1/64 and below 17. Line 3370 uses floating subtraction, although §1 recommends an exact numerator. Under binary64 nearest rounding, its exact small integer inputs and bounded quotients give absolute error below 1e−14, far smaller than this positive minimum.

Here is one sufficient, conditional bound for the math library. Assume nearest arithmetic with at least binary64 precision, ordinary evaluation order or correctly rounded fused operations, and absolute function errors at most 1e−14 for the relevant sine, cosine, logarithm and square root calls on these arguments. This is a hypothesis, not a verified property of every node.

For orders 26 through 34, reduction of the cosine arguments modulo the order keeps the angle below 2π. The rounded angle error is below 5e−15. The smallest sine for a log sample exceeds 0.09. The resulting log-sample error is below 2e−13 by the derivative bound and each exact sample has magnitude below two.

With at most 33 terms, allowing the cosine error and summation rounding gives absolute transform error below 1e−11. Substitution in lines 3294–3306 gives errors below 1.1e−11 for v, 4.3e−13 for p and 2e−12 for each used weight. Clamping a weight at zero cannot enlarge its distance from a nonnegative target.

For these picks T is below 60 and N plus S below 300. Thus the two bank errors contribute less than 5e−9 to the constant. The relative mass error is below 6.4e−13. With J below 90, the mass logarithm contributes below 1e−10 error including the pad and library rounding.

The other log multipliers are below 100 each, their arguments are bounded away from zero, and the initial expression has absolute term sum below 10,000. Even allowing 1e−9 for the remaining evaluation leaves the constant error below 1e−7. The offsets use the exact six-entry `cp_cos` table.

Using the looser §7 tolerances on constant, weights and moments gives the following total input error for at most sixteen updates.

$$
10^{-7}+16(65^2\,10^{-11}+2\cdot129\,10^{-10})=1.1888\cdot10^{-6}.
$$

The 48-operation bound for the two products and subtraction per term adds at most

$$
\frac{48}{2^{53}-48}(10^6+16\cdot3\cdot65^2)<6.41\cdot10^{-9}.
$$

The combined error is below 1.2e−6. The padded exact score exceeds the unpadded one by the following positive amount.

$$
J\log(1+10^{-6}).
$$

Thus the strict threshold of −1e−5 is conservative under those assumptions, even without spending the pad as additional error allowance. Equality is safe. The finite checks at lines 516 and 573 guard exceptional results, not finite errors, signed overflow or compiler transformations.

### What still needs to be verified

The constants test is useful but covers a sample of mass-dependent values.  
I read `analysis/test_cube_pair_consts_a.py:49–81,110–225` and its mutation controls.

- **Covered** — It checks every used first-slot weight against tightened rational enclosures, offsets exactly and the combined bank and padded constants. The bank depends only on order. Individual p and v errors are reported, while the combined effect is checked.
- **Missing** — It compiles with `-O2` and dumps only the first eligible slice at L equal to 5 for `A1B0` and 6 for `A0` per order. The padded comparison uses the dumped floating mass with a separate mass tolerance. It cannot certify every logarithm in the deployed executable.
- **Recommended closure** — Check the actual bank and every permitted initial score, indexed by order, L, first coefficient, bit and pick, against outward rational bounds using the exact mass. Bind the check to the proof binary, flags, target and math library. Disable uncertain picks or retain their bits. Alternatively confirm every proposed removal with a rigorous upper bound.
- **Review requirement** — `REVIEW.md` explicitly asks for rational replay of every kill. The sampled job meets this only for recorded calls. If a uniform numerical proof replaces exhaustive replay, record that change of acceptance criterion explicitly for approval. More random samples alone cannot supply it.


## Proof settings and checkpoints

The worker currently keeps the research switch out of proof runs.  
The helper functions do not provide equivalent isolation on their own.

- **Current switch** — `q_search.py:49–80` and `worker.py:335–356,778–783` agree with the raw comparison in C. Only the exact string `1` activates either A switch. Proof workers refuse both. Whitespace and `01` leave the cut off. I found no activation mismatch for this switch.
- **Test isolation** — `worker.py:377–402,499–535,1040–1044` requires separate test paths, checks shared settings and compares the recorded environment on resume. Missing, unreadable or incomplete local metadata passes the environment check. The no-test branch checks queue segments, without proving local path separation in both directions.
- **Identity** — `q_search.py:532–553` binds resumable filtering to code and research settings. The shared cache at lines 758–765 uses mode, trace, ceiling, t, L and version. The split state at lines 1313–1334 checks version, cell, mode and trace. Neither independently keys on the research switch.
- **Legacy path** — `run_case` at lines 927–939 and 980–985 accepts a checkpoint by line count and walk identity. Equal counts need not imply identical ordered inputs. A version bump alone does not invalidate that file. Isolate old directories or bind this checkpoint to the invocation and ordered input digest if used for proof.
- **Other inherited settings** — `_run_enum_q` at lines 1210–1219 copies the parent environment and sets `ENUM_Q_RESUME` only for a resume spec. A stray cursor can therefore reach a plain piece. The research list omits that variable and `ENUM_Q_SAMPLE_PATHS`. These are pre-existing hardening issues, independent of the cube-pair calculation. I found no evidence of either in the benchmark.

### Promotion requirements

Make the approved configuration unambiguous at all proof entry points.  
Do not simply remove `ENUM_Q_CUBE_PAIR_A` from the refusal list.

1. **Approval** — Obtain `PROOF-PATH` approval for the exact gate, numerical policy and new default. Keep both probes research-only.
2. **Version** — Advance `ENUM_Q_VERSION` from 4 to the next unused version, normally 5 at this pin. Specify how older queues, shared caches, saved filters, legacy checkpoints and split state remain separate. Preserve older evidence.
3. **Settings** — Match the C default and Python settings exactly. For a default-on design, accept only the defined default forms on proof workers and reject other nonempty raw values, including padded strings. Keep test-only overrides explicit. Validate before cache reads. Clear inherited cursors before setting a spec-owned one and prohibit sampling in proof work.
4. **Checks** — Test changed, missing and malformed settings at restart, stale and fresh caches, both `A1` and its `B0` consumer, and split and cursor reentry. Retain a way to audit actual cut activity when `research_settings()` is empty, since lines 104–115 currently suppress research counters then.

## Evidence from the two runs

I checked saved artifacts in the local run collection.  
I did not rerun either benchmark, either production replay, the grid tests or the ledger checker.

### Matched benchmark

Both `cp-a-off-2` and `cp-a-on-2` have clean `e7bb9d0` run metadata with 32 workers.  
I compared the pinned `enum_q.c`, `q_search.py` and `worker.py` against that commit with `git diff` and found no changes.

| Metric | Off | On |
|---|---:|---:|
| Nodes | 6,555,110,420 | 2,322,465,138 |
| Core seconds | 27,467.56 | 8,758.82 |
| Wall seconds | 1,681 | 1,025 |
| Q count | 12,694 | 12,694 |
| Survivors | 757 | 757 |
| Prefilter rejects | 11,195 | 11,195 |
| Exact checks | 1,499 | 1,499 |

- **Sources** — `run.json`, `report.md`, `results.jsonl` and the on-run `worker_excerpt.log` support the counts. Both reports say the answers matched the committed ledger. This is recorded comparison evidence. I did not independently compare all survivor identities to both ledger stores, inspect the PR or verify dollar costs.
- **Performance** — Nodes fell 64.57% and summed core time fell 68.11%. The 3.14-fold speedup is for core time. Wall time improved by a factor of 1.64. The on-run included both switches. This measures one cell with the probe enabled.
- **Counters** — All 559 searched pieces were counted. The on-run had both mode flags set, zero shadow nodes, and 792,136,237 prefix removals in both counters. I checked equality separately at every depth 1 through 12. Both counters share the same decision function, so agreement checks wiring only.

### Exact and high-precision replay

I checked `replay-a-l48-t17-2/program.json` for the pinned SHA, requested cells, 40-minute cap and absence of `--seeds`.  
I recomputed the following totals from `out/windows.jsonl` and compared them with `out/summary.json` and `out/report.txt`.

| Cell | Lines | Confirmed bits |
|---|---:|---:|
| `A13.1.4` | 54,954 | 51,696 |
| `A13.1.5` | 51,441 | 55,287 |
| `A13.1.6` | 50,963 | 53,083 |
| `A13.1.7` | 51,544 | 57,497 |
| `A13.1.8` | 52,536 | 56,645 |
| `A14.1.7` | 51,387 | 55,766 |
| `A14.1.8` | 578 | 1,005 |

All 3,698 nonempty windows had matching recorded line counts and successful evaluator exits. The totals are 313,403 lines, 330,979 bit removals and 250,462 empty masks. The rational evaluator reported zero undecided comparisons. The second evaluator reported zero ambiguous scores, mask errors, unconfirmed removals or pick disagreements.

The largest high-precision discrepancy was 2.9323e−13 over 1,690,584 pick scores. The smallest reported distance to the decision threshold across windows was about 1.50e−5. These results are strong evidence on the retained lines. I did not independently recalculate each trace.

Only `A13.1.4` reached depth 12. Its replay recorded 38,678 empty masks in total, two at depth 12. The corresponding full cut benchmark counted 45,538,395 removals at depth 12 alone. The two runs have different traversal and counting rules, so these counts do not define a coverage fraction.

### Replay tools and limitations

The two implementations offer different checks.  
The overall success flag does not establish coverage.

- **Rational** — `replay_a.py:69–128,171–253` rebuilds coefficients, Newton sums and padded score intervals using `check_a.py`. For every observed bit removal it requires some upper endpoint strictly below threshold. It checks selected paths against the full generator. Its gap measures distance outside the enclosure, which can be zero inside a wide interval.
- **Independent** — `second_eval.py:51–76,91–176,205–345` uses independent tables, exact rational moments and 50-digit `mpmath` evaluation. It checks both masks, slot shape, finiteness, the C decision rule and score distances. This is high precision without outward rounding. It explicitly rejects `MODE_A0`.
- **Asymmetry** — The first evaluator alone accepts some missed cuts and skips nonfinite score comparisons. Its structural assertions and output-mask check are weaker than the second evaluator's. Reject malformed and nonfinite records, enforce both masks and require comparable coverage before relying on an `A0` replay.
- **Sampling** — `replay_job.py:129–175` enables only the probe at this pin, caps lines and time and can filter by depth. A signal exit is consistent with intentional truncation. In 5,792 recorded windows, 134 had status `-15`, including 22 with no lines. I saw only zero and `-15` statuses. The record does not distinguish every termination cause.
- **Reporting** — Lines 324–351 ignore zero-line windows and do not use enumerator status to determine success. A crash after emitting a valid prefix or an unstarted requested cell can escape the summary. Record explicit stop causes, reject unexpected exits and separate passed comparisons from completed coverage.
- **Restart** — Lines 240–247 and 275–322 reuse window names without binding source, flags, depth filter, cap or evaluator identity. Use a fresh output location or verify a manifest before reusing results. Otherwise a shallow sample can satisfy a later deep target.
- **Harness** — I found no per-cell `active` and `done` feed in the pinned replay driver. Its outputs are traces and aggregate files. Before another grid run, wire sampled-cell visibility through the approved harness in its own small PR under `MISSING-HARNESS`. The older example invocation in `analysis/cube-pair/README.md` lacks the required declaration.

### Expansion and remaining work

The mathematics and conditional budget extend to the proposed orders and L values.  
The evidence for enabling a real cut varies substantially by tree.

- **Current row** — Retain the research gate. For depth coverage target 10–12 at `A13.1.5` and `A13.1.6`, 9–12 at `A13.1.7` and more terminal prefixes at `A13.1.4`. Use independently selected diverse seeds, record distinct prefixes, and distinguish bit deaths from empty masks.
- **Next candidate** — `A13.1.8` reached depth 8 only once. Seek depths 9–12 with `--seeds` fixing the first K coefficients and `--min-depth` set to K plus one. Require matched cut-on and cut-off outputs and shared-cache checks before broadening the gate.
- **Higher orders** — `A14.1.7` stopped at depth 8. `A14.1.8` stopped on time at depth 4. No cells at t from 15 through 17 started. L from 4 through 6 at t from 14 through 17 was never requested. Set separate per-cell targets through depth t minus one and report insufficient samples as undecided.
- **Actual scheduling** — `worker.py:767,845–877,954–969` excludes `A14.1.8` under the certified or claimed root cap. At t equal to 17, `A1` has degree 38, above the default degree cap 37. Standalone `B0` does not activate this cut. Replays of those shared trees test generality and do not establish a default production benefit.
- **Separate tree** — `MODE_A0` needs explicit gate design, its own mass numerator, bits 4 and 5, independent evaluator support, fixtures and matched tests of output, resumption, split behavior and factored-mode exclusion. A new allow-list row by itself cannot enable it.
- **Picks** — Thirteen of sixteen shared picks were the sole deciding pick at least once in these recorded windows. None of this proves optimality or redundancy. I would keep the reviewed table unchanged.

### Tests and documentation

I inspected `analysis/test_cube_pair_cut_a.py`, including the gate, alive settings, seven mutation controls, repeated ancestor counts, cursor and deep split cases.  
I did not execute it or `analysis/test_cube_pair_consts_a.py` because both invoke the enumerator.  
I did not run `make test` or `make check`.

- **Historical wording** — `proof_a.md` describes a count-only ordinary build and version 3. The pin has an optional real cut and version 4. `REVIEW.md` predates the C implementation, pole review and real-unit suite.
- **Different switch** — The opening of `analysis/cube-pair/README.md` describes the older `B1` switch as off. `cp_prepare` defaults it to 2. The newer A switch really is off by default.
- **Remaining uncertainty** — I found no direct counterexample. The missing numerical certification, scope of replay and proof configuration prevent a proof recommendation today. The supplied artifacts support further controlled investigation.

**Verdict — Request changes before proof use.**

