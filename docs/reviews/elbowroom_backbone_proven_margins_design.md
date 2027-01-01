# elbowroom + backbone: proven-margin repair design

> [!NOTE]
> **TL;DR:** Both cuts can stay ON with near-zero added cost, by proving an error bound for each fast decision.\
> **backbone (A.14):** feasible. About six extra Horner passes per node certify both range ends. Root-spacing tests get no margin and go to a rare exact fallback.\
> **elbowroom (A.6):** feasible for the energy bank, tail penalty, lattice pads and the Toeplitz rejection. The joint Toeplitz endpoint factors and the endpoint-first window get no margin.\
> Every lemma here is a proposal by Fable. ASTRA has checked none of it, and no cost figure is measured.

This replaces the exact re-checks of `#958` (17.7× core time) and `#956` (+72%).\
It is a design only: no code, no node run, no proof-path change.

Line numbers refer to `muse-resume/pipeline/enum_q.c` at `origin/main` `0d2f746a`.\
That file has no `A14_EXACT` or `a6x_` symbol, so the `#956` and `#958` checks are not on `main`.

## The pattern

Each float decision that can remove a coefficient, a case or a prefix gets three outcomes.

- **Certain:** the float value clears the threshold by more than a proven bound `m`. Reject, as today.
- **Keep:** the float value does not propose a rejection. Keep, as today. A wrong keep loses no polynomial.
- **Marginal:** the proposal lies within `m`. Keep the branch, or run the exact fallback.

ASTRA warned that a band around a threshold presupposes the missing error bound. Here the bound comes first.\
Where the bound is computed from the operands themselves, no assumption about the forward error is left.

Symbols: `u = 2^-64` (x87 `long double`, already required at line 83), `v = 2^-53` (`double`), `N = 2t`.\
`G_n = Q^(t-n)/(t-n)!` has integer coefficients `(-1)^i C(t-i,n-i) E_i`, leading coefficient `L C(t,n)`.

## Lemmas to prove

Six statements carry the whole design.\
Each is listed as steps so ASTRA can mark the one that fails.

**Lemma H (Horner with running error).**

- Let `p` have coefficients that are exact `long double` values and let `x` be a `long double`.
- Run Horner as `y = x*y + a_i` with `mu = |x|*mu + |y|`, starting from `mu = |a_0|/2`.
- Then `|fl(p(x)) - p(x)| <= rho := u (2 mu - |y|)(1 + 2^-40)`.
- This is Higham, Accuracy and Stability, Algorithm 5.1; the factor covers the rounding of `mu` itself.
- For `t <= 17`, `L <= 120` every `|[x^j] G_n| <= L C(t,n) 5^n < 2^49`, so the coefficients are exact.

**Lemma B (critical value from any certified bracket).**

- Assume the prefix has a valid completion, so `G_(n-1)` and `G_n` have only simple roots in `(0,4)`.
- Let `[a,b]` lie in `[0,4]` with `G_(n-1)(a)` and `G_(n-1)(b)` of certified strict signs `-s` and `s`.
- Then `(a,b)` holds an odd number of roots of `G_(n-1)`.
- At the largest, `alpha`, the derivative `G_n' = (t-n+1) G_(n-1)` changes sign from `-s` to `s`, so `G_n` has a local extremum there and interlacing requires `-s G_n(alpha) > 0`.
- Since `G_n'(alpha) = 0`, Taylor gives `|G_n(x) - G_n(alpha)| <= M2 (b-a)^2 / 2` for `x` in `[a,b]`, with `M2 = L C(t,n) n(n-1) 4^(n-2)` bounding `|G_n''|` on `[0,4]`.
- Write `G_n = base + (-1)^n E_n`.
- Then `-s (-1)^n E_n > s fl(base(x)) - rho - M2 (b-a)^2 / 2`, which is a strict one-sided bound on the integer `E_n`.
- Dropping every other critical point only weakens the range, so one certified bracket per range end is enough.
- The lemma never uses the accuracy of the float root finder, the AVX2 path or fused operations.

**Lemma P (positive-term expressions).**

- An expression built from exact leaves by `+`, `*`, `/` and `sqrt` on positive values, with `k` operations, has `fl` value within a factor `(1 +- v)^k` of the true value.
- So an upper bound rounded up by `(1 + 2^-40)` is sound for `k <= 4096`.
- Where `log`, `exp` or `pow` occurs, the lemma needs hypothesis **H-libm**: the library error is at most `2^10` ulp.

**Lemma T (Toeplitz forms).**

- If a lift exists, `T_n = (c_|i-j|)` is positive semidefinite, so `q(w) = w^T T_n w >= 0` for every real `w` (proved in `elbowroom_A6_tz_exact_design.md`).
- Also `beta_n = min q(w)` over monic `w` of degree `n`, because the monic orthogonal polynomial minimises the norm.
- So `beta_n <= q(w)` for the float vector `w` too, whatever its error.
- Evaluate `q` as `sum_d q_d c_d` in `long double`.
- With `c_d` rounded once from the checked integer `S_d / L^d`, `|fl(q) - q| <= err := (2n+10) u A (1 + 2^-40)`, where `A = sum |w_i| |w_j| |c_|i-j||` is accumulated alongside.

**Lemma E (energy budget).**

- The threshold `req` is built for `F0 (1 + 1e-6)`.
- Since `(F(1+e) - x)/(F - x) >= 1 + e` for `0 <= x < F`, it sits at least `C = N log(1 + 1e-6)` below the true requirement.
- With weights rounded toward zero, constants rounded up, and each `x = c_n + o_n` formed as one rounding of `(2 S_n + 2 o_n L^n) / (2 L^n)`, every term `kappa_j x^2` has relative error at most `4v` and all terms share a sign.
- So the float bank value minus `req` errs by at most `eps_E(t,n) = v (n+8) (N+1)^2 K_n + r_c + r_req`, with `K_n = sum_(j<=n) max_m |kappa_(j,m)|`.
- If `eps_E < C`, every "bank below `req`" decision is sound as written.

**Lemma L (joint lattice charge).**

- For any real rows `u_0..u_m` and residual `r`, `sum_k (u_k . r)^2 <= lam ||r||^2`, where `lam` is the largest eigenvalue of the Gram matrix `(u_k . u_l)`.
- By Gershgorin, `lam <= lam_bar := max_k sum_l |u_k . u_l|`.
- Take `u_0` as the normalised dual vector and `u_1..` as the computed projection columns.
- Then the dual penalty plus all projected charges is at most `lam_bar` times the energy budget.
- This is the stacked-rows repair ASTRA offered in finding 2.

## backbone (A.14)

Seven decisions; one has no margin.\
The table is an index and the blocks below give the six items for each.

| Id | Decision | Verdict |
|---|---|---|
| B0 | First floors, `4307–4330` | Exact integers |
| B1 | Range ends, `3136–3157` | Margin, near zero |
| B2 | Newton cap, `3144–3150` | Exact integers |
| B3 | Signs, `3737–3741`, `3779`, `3848` | Margin + fallback |
| B4 | Root spacing, `3117`, `3866–3867` | **No margin** |
| B5 | Lifted ranges, `3170–3293`, `3463–3508` | Margin |
| B6 | Whole bound, `2364–2378`, `3659–3725` | Margin, unchanged |

**B0 — first-coefficient floors.**
- **Bound:** none needed. `F0 = (2 a_1 - 2(k+I) L - L^2) / L^2` is rational, and `floor(1/(b F0)) + 1` is one integer division.
- **Guard:** replace the `(1 + 1e-9)` float reciprocals by the integer form. Once per slice.
- **Cost:** zero. Counter `pm_b0_diff` counts floors that differ from the float value.

**B1 — range ends `Emin`, `Emax`.**
- **Bound:** Lemma B with Lemma H, in `long double` on integer coefficients. `m = rho + M2 (b-a)^2 / 2`.
- **Guard:** keep the float pass to pick the two binding critical points. For each, certify a bracket `x +- d`, trying `d = 2^-44 4^i`, `i = 0..7`. Then `Emin = floor(bound) + 1` or `Emax = ceil(bound) - 1`, with no `1e-7` shift.
- **Size:** a priori `m <= L C(t,n) [2n 8^n u + 2 n(n-1) 4^(n-2) d^2]`. At `t=14`, `L=7`, `n=13` that is at most `8e-5` of one integer. At `t=17`, `L=120` the a priori figure reaches 1, so rely on the computed `rho`.
- **In margin:** the integer is kept, so the range grows by one. No bracket certified: take the trivial end (`1`, or `L C(t,n) 4^n`) and count it.
- **Cost:** six Horner passes per node, estimated under 1%. Counters `pm_b1_cert`, `pm_b1_widen`, `pm_b1_nobracket`.

**B2 — Newton and Maclaurin cap.**
- **Bound:** none needed. `E_n <= floor(C(t,n) C(t,n-2) E_(n-1)^2 / (C(t,n-1)^2 E_(n-2)))` in checked 128-bit integers.
- **Guard:** drop the `pow` form. ASTRA's second review shows the Newton form is never weaker.
- **In margin:** overflow keeps the float range end widened by one.
- **Cost:** one division per node. Counter `pm_b2_ovf`.

**B3 — sign tests inside the loop.**
- **Bound:** B1 already proves which `E_n` can be valid. A float sign failure for an `E_n` inside the certified range is marginal by definition.
- **Guard:** the bracket test (`flo`, `fhi`) and the leaf test (`1e-13`) may reject only when `E_n` is outside the certified range.
- **In margin:** exact fallback, which decides the sign of `G_n` at the critical point from integer brackets, or proves a repeated root by the resultant. This is the `#956` machinery, called only here.
- **Cost:** expected at the rate of `pm_b1_widen`, roughly `2m` per range end. Counters `pm_b3_fb_dead`, `pm_b3_fb_alive`, `pm_b3_fb_undecided`.

**B4 — root spacing and the top root. No proven margin.**
- **Why:** a valid `G_n` may have two roots closer than `1e-8`. The best general bound uses `disc >= 1` and gives a gap near `(L C(t,n))^-(n-1)`, below `1e-20` at `t=14`. A close pair also does not empty the child range: at most one integer survives, and it can be valid.
- **Guard:** these tests stop rejecting. A failed test sends the child to the B3 fallback, which returns isolating intervals for all roots. At `k == t`, use the integer test `EW_t >= 1`.
- **Cost:** unknown until counted. Counter `pm_b4_sep`, split by the two tests.

**B5 — lifted ranges, shifts and floors.**
- **Bound:** partial sums `ph2`, `ph4` are integer sums of `AU_j 2^(t-j)`; keep them in 128-bit integers. Tails and products are positive-term, so Lemma P applies.
- **Guard:** round each upper bound up by `(1 + 2^-40)`. Replace each fixed pad (`1e-7`, `1e-9`, `1e-12`) on a difference by `2^-50 (|a| + |b| + |c|) scale` from the operands. The fixed `1e-7 * scale` fails once `|ph2| > 2e8`, which `4^t` passes at `t=15`.
- **In margin:** keep the case or the integer. Never centre later state on a discarded range.
- **Cost:** near zero. Counters `pm_b5_widen`, `pm_b5_maskkeep`.

**B6 — whole-polynomial comparisons.**
- **Bound:** Lemma P with H-libm. The exponent error is near `100 v`, far inside the `1e-7` and `1e-9` relative margins, when `log_disc_max`, `Q0_max`, `Q4_max` are certified upper bounds (B5, and cap tables rounded up at start-up).
- **Guard:** unchanged. The leaf keeps `ENUM_Q_LASTLOOK_EXACT`.
- **Cost:** zero. Counter: none new.

## elbowroom (A.6)

Ten decisions; two have no margin and one needs a changed inequality.\
Most guards stay as written once their lemma is proved.

| Id | Decision | Verdict |
|---|---|---|
| E1 | Toeplitz rejection, `1202` | Margin + fallback |
| E2 | Split product, `1211–1321`, `3550`, `3605` | Margin |
| E3 | Joint endpoint factors, `1214–1215` | **No margin** |
| E4 | Bank constants, `4242`, `4274`, `4378` | Enclosure |
| E5 | Energy tests, `1225–1363`, `1626–1695` | Margin, unchanged |
| E6 | Tail penalty, `1793–1962`, `2153–2177` | Margin, unchanged |
| E7 | Lattice joint charge, `2304–2362` | Gram factor |
| E8 | Lattice search pads, `2225–2262` | Margin |
| E9 | Endpoint-first window, `2044–2143`, `3412–3421` | **Not covered** |
| E10 | Integer domain, `1017` | Checked integers |

**E1 — direct Toeplitz rejection.**
- **Bound:** Lemma T. No forward error bound for the recursion is needed, and none is usable: the a priori recursion grows by about `1e3 k 2^k` per step.
- **Guard:** `om < -1e-9` proposes. Reject when `fl(q) < -err`. Worst case `err <= (2n+10) u N 4^n`; the computed `A` is far smaller for typical vectors.
- **In margin:** the existing integer certificate `tz_exact_infeasible`, then keep with `tz_ok_[n] = 0`.
- **Cost:** one `O(n^2)` form on rejected nodes only (2–16% of nodes), estimated near 1%. Counters `pm_e1_cert`, `pm_e1_fallback`, `pm_e1_keep`.

**E2 — Toeplitz product, split form.**
- **Bound:** Lemma T gives `beta_j <= bbar_j := fl(q_j) + err_j`. The prefix sum telescopes to `sum_(j<n) log bbar_j + (N-n) log bbar_n - (N-1) log N`, with positive weights only. Each later factor is at most 1.
- **Guard:** a product rejection stands only if it still holds with `bbar` logs rounded up and the endpoint maxima `Q0_max`, `Q4_max` (split bound). The fast float product stays as the proposer.
- **In margin:** keep the case and its mask bit.
- **Cost:** `bbar_j` is cached per level, at most one `O(n^2)` form per node, estimated under 5%; lazy evaluation on proposal costs less. Counters `pm_e2_prop`, `pm_e2_cert`, `pm_e2_keep`.

**E3 — joint endpoint factors `vb_s0_`, `vb_s4_`. No proven margin.**
- **Why:** `sum log(1 +- alpha_k)` needs each exact reflection coefficient. That is the forward error E1 avoids; a variational bound exists for `beta_j` only.
- **Guard:** the joint bound proposes; E2's split bound confirms. A joint-only proposal keeps the case.
- **Option for ASTRA:** `det T_N(mu + delta_(-1)) = Delta (U/L)^2`, so the charged product is a geometric mean of two Toeplitz determinants, each bounded by Lemma T. That is new mathematics and needs its own review.
- **Cost:** lost pruning, size unknown. Counter `pm_e3_joint_only`.

**E4 — bank constants and thresholds.**
- **Bound:** compute in `long double`, then round constants up and weights toward zero by a relative `2^-40`. Sound under H-libm; the weight signs are proved analytically in ASTRA's review.
- **Guard:** `tp_sw_ = sqrtl(w_down)(1 - 2u)`, so `sw^2 <= w`. At start-up tabulate `K_n` and `eps_E`, and exit with status 2 unless `4 eps_E <= N log1p(1e-6)`.
- **Check:** a CI script (mpmath, like `certify_consts_a.py`) compares a dump for each production `t` and trace with independent enclosures.
- **Cost:** zero at run time. Counter: start-up line `pm_e4_eps=`.

**E5 — energy point tests and moment intervals.**
- **Bound:** Lemma E. Estimated `eps_E` near `1e-10` at `t=14` against `C = 2.8e-5`.
- **Guard:** comparisons unchanged, including `bud < 0.0` at `1641`; the `1e-11` pads become redundant. Two changes: exact half-integer offsets before the one rounding, and the interval-to-`E_n` conversion widened outward by `2^-40 (|base| + |clo| + |chi|) L / n`.
- **In margin:** the widened range keeps one integer, which then meets its own point test.
- **Cost:** near zero. Counters `pm_e5_widen`, `pm_e5_zero_budget`.

**E6 — tail penalty, fast path.**
- **Bound:** the dual inequality holds for any stored vectors. `gb`, `gx`, `G` are single roundings of checked integers (relative `3u`). Each certificate sum has at most 64 three-factor terms, so its error is at most `72 u` times the absolute sum, below both `gam` values. The double evaluation errs by at most `4v` of the absolute sum, below the `1e-12` pad, and a positive numerator implies the error terms are smaller than that sum.
- **Guard:** constants unchanged. Fold the offset into the integer before conversion (ASTRA's `-1/2 + 2^-70` case), use an integer `S_n` for the early moment at `3401`, and take `sw` from E4.
- **In margin:** penalty zero, as today.
- **Cost:** zero. Counter `pm_e6_offset_exact` (rows where the old sum differed).

**E7 — lattice joint charge.**
- **Bound:** Lemma L. ASTRA's finding is a gap in real arithmetic, which no rounding margin closes.
- **Guard:** `S = lam_bar (bnd_no_tp - req + eps_E) - tp_p`. `lam_bar` comes from the Gram matrix of the computed columns plus, per candidate `X`, the dots `r_b . q_z + X r_g . q_z` over the lower bound of the dual norm, all summed by absolute value and rounded up.
- **In margin:** if `lam_bar > 1 + 2^-10`, skip the lattice step for that variant (alive).
- **Cost:** one extra Gram matrix per lattice preparation, same order as the existing Gram–Schmidt. Counters `pm_e7_lam_max`, `pm_e7_skip`, `pm_e7_changed`.

**E8 — lattice search pads.**
- **Bound:** the coordinate `s = y + sum R_zi x_i` errs by at most `10 v (|y| + sum |R_zi| |x_i|)`. The leaf recurrence has `|fl(c_k) - c_k| <= (k+2)^2 v mag_k` by induction on `k`, so `1e-11 (mk + 1)` is sound for `k <= 63`.
- **Guard:** replace `1e-7 (|y| + 1)` at `2259` by `2^-48` times the absolute sum, plus `err[z]`. Leaf pads unchanged.
- **In margin:** the enumeration radius grows; budget exhaustion still returns alive.
- **Cost:** a few operations per search step. Counter `pm_e8_pad_max`.

**E9 — endpoint-first window. Not covered.**
- **Why:** ASTRA did not review its parity penalty or casts, and `#958` bypassed it. Lemma L would cover only its projection.
- **Guard:** refuse the window under the repair, as `#958` does, until its mathematics is reviewed.
- **Cost:** lost pruning, size unknown. Counter `lat_exact_ep_refuse` (existing name in `#958`).

**E10 — integer domain in `vb_prepare`.**
- **Bound:** none needed. Use `__builtin_*_overflow` on every signed step; overflow invalidates the level and its descendants.
- **Cost:** near zero. Counter `pm_e10_ovf`.

## Where a margin is not feasible

These are the decisions I could not bound.\
Each keeps its branch or uses an exact step instead.

- **B4:** root spacing and top-root tests. Exact fallback, rate to be counted.
- **E3:** joint endpoint factors. Confirm by the split bound, or review the determinant identity.
- **E9:** endpoint-first window. Stays refused.
- **E7:** repaired by a Gram factor, which is a change to the inequality and no error margin.
- **Out of scope:** the ASTRA moment search and factored `S` mode, which neither A.6 review covered.

## Implementation plan for a Sonnet coder

Every step is off by default behind one research switch, `ENUM_Q_PROVEN_MARGINS=1`, listed in `RESEARCH_ENV`.

1. **Counters first.** Add every `pm_*` counter with the switch only counting, so a run shows how often each margin would bind.
2. **Helpers with unit tests.** Horner with running error, the `long double` Toeplitz form with `A`, checked integer Newton cap, Gram row sums. Test each against Python `Fraction`.
3. **backbone B0, B2, B1.** Integer floors and cap, then the two certified brackets. Test with ASTRA's four fixtures in `analysis/astra/a14_guard_check.py`.
4. **backbone B3, B4.** Port the `#956` exact routine as the fallback, reached only from marginal children.
5. **backbone B5, B6.** Integer partial sums and operand-scaled pads.
6. **elbowroom E4, E5, E6, E10.** Directed constants, start-up budget check, exact offsets, checked integers. Expect identical trees.
7. **elbowroom E1, E2, E3.** Float form with margin, cached `bbar_j`, split confirmation.
8. **elbowroom E7, E8, E9.** Gram factor, absolute-sum pad, window refusal.
9. **Tests.** Failure injection per site (perturb a bracket, a constant, a Gram dot); each must end in keep or fallback.
10. **Measurement.** Through `cluster/ops/job.py` only: switch off against on, matched cells, reporting every counter and core-seconds. Propose it to Drew first.

## What ASTRA must check

Nothing below has had an independent review.\
Each item is a claim this design rests on.

- **Lemma B:** the sign rule at the largest root in a bracket, the `M2` bound, and that one bracket per end suffices.
- **Lemma H:** the running bound on x87 `long double`, and exactness of the coefficients for the stated `t`, `L`.
- **Lemma T:** the minimum-norm claim, the telescoped weights, and the `err` constant.
- **Lemma E:** the cushion inequality, the `eps_E` formula, and whether one cushion may serve each decision on its own.
- **Lemma L:** that `lam_bar` covers the boxed dual charge, using the counterexample in finding 2 as a test.
- **Lemma P and H-libm:** whether a `2^10` ulp library hypothesis is acceptable, or transcendental steps need enclosures.
- **E6:** the `72 u` count against both `gam` values, and the claim that `sw^2 <= w` is all the weights need.
- **E8:** the induction for the leaf recurrence.
- **B4, E3, E9:** agreement that no margin exists, and the E3 determinant identity if Drew wants the joint bound back.
- **Coverage:** that the rows above account for every decision in the two reviews and both re-checks.

## What was and was not checked

This is a reading-and-derivation exercise only.

- **Read:** the five named reviews and the cited line ranges at `0d2f746a`.
- **Not done:** no code run, no numeric test of any bound, no node job, no parity comparison.
- **Inferred:** all cost figures are operation counts against about 9 µs per node from the `#956` pricing run.
- **Estimated:** `K_n`, the `eps_E` size and the typical `rho`; each is computed at start-up or at run time in the design.
