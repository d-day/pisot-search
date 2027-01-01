# elbowroom + backbone: proven-margin repair design

> [!NOTE]
> **TL;DR:** Revision 2, after ASTRA rejected revision 1 as a proof design.\
> Fixed-size rounding margins are gone. A fast float test now only **proposes** a rejection, and a small interval routine with outward rounding **confirms** it. Unconfirmed means keep.\
> **backbone (A.14):** every exit has a confirm step or a safe "undecided" outcome. Estimated +2–7% core time against +72%.\
> **elbowroom (A.6):** bank, tail penalty and Toeplitz exits are confirmed for an estimated +5–12%. The moment search and the lattice search get **no margin**: one is bypassed and one falls back to the exact check, and neither cost is known.\
> Every lemma is a proposal by Fable. No cost figure is measured.

This replaces the exact re-checks of `#958` (17.7× core time) and `#956` (+72%).\
It is a design only: no code, no node run, no proof-path change.

Line numbers refer to `muse-resume/pipeline/enum_q.c` at `b62e9be3`, the head ASTRA reviewed.

## Changes since ASTRA review

ASTRA's review of `b62e9be3` is on pull request `#1007`. Each blocking finding has one reply.

1. **Lemma P fails (16 squarings).** Accepted; Lemma P and the `2^10` ulp library hypothesis are **withdrawn**. Lemma I (interval kernel) and Lemma G (series logarithm) replace them. Each operation widens its own result, so reuse and cancellation are covered by construction. Variance and shifted sums are exact integers before any sign test (B5).
2. **Backbone coverage.** **Fixed by fail-safe.** First range, floors, mass sign and masks are integer or kernel tests (B0). An overflowing Newton cap is discarded (B2). Failed root isolation never rejects: the prefix continues on certified brackets or is recorded as **undecided** (B3, B4).
3. **Default consumers.** **Fallback.** The moment search is bypassed as in `#958`, apart from its first closed-form test. B1 forcing is confirmed in the kernel once per slice, or bypassed. Changed weights live in new arrays, so cube-pair and endpoint-dual read the same bits as `main`. Unsupported modes exit with status 2.
4. **Energy slack unproved.** **Fixed by removing the slack argument.** Lemma E is now one-sided: an upper enclosure of the bank against a lower enclosure of the requirement. No `eps_E`, `r_c` or `r_req` remains to bound.
5. **Tail and lattice.** Tail penalty: **fixed**, by re-evaluating the dual certificate in the kernel on proposal. Lattice search (E8): **not feasible by a margin**; fallback is the `#958` exact enumeration on proposals only.

Rows ASTRA marked Change, Conditional or Partial:

| Row | ASTRA asked | Now |
|---|---|---|
| B0 | First range and masks | Integer and kernel tests |
| B1 | Round allowance outward | Kernel, actual bracket width |
| B2 | Discard overflowing cap | Discarded |
| B4 | Keep descendants | Undecided ladder |
| E1 | Actual absolute sum | Enclosed `A`; a priori bound dropped |
| E2 | Enclose whole comparison | All terms enclosed, sum from `j=1` |
| E3 | Confirm at every consumer | One accessor, checked by CI |
| E7 | Enclose dots and norms | Signed kernel dots |
| E10 | Derived arithmetic | Checked on every derived step |

E9 (Sound) and Lemmas H, B, T and L are unchanged apart from ASTRA's notes on T and B1.

## The pattern

Each float decision that can remove a coefficient, a case or a prefix gets four outcomes.

- **Confirmed:** the float test proposes and the kernel comparison holds strictly. Reject.
- **Keep:** no proposal, or the confirmation fails. A wrong keep loses no polynomial.
- **Exact:** the listed exact routine decides that one proposal.
- **Undecided:** nothing can decide. The prefix is written to the run's undecided list, and the cell row does not count toward the proof until an offline exact tool closes it. Resume carries the list.

Symbols: `u = 2^-64` (x87 `long double`, required at line 83), `N = 2t`.\
`G_n = Q^(t-n)/(t-n)!` has integer coefficients `(-1)^i C(t-i,n-i) E_i`, leading coefficient `L C(t,n)`.

## Lemmas to prove

**Lemma I (interval kernel). New.**

- An interval is a pair `[lo, hi]` of `long double`. Integers below `2^64` in size enter exactly.
- For `+`, `-`, `*`, `/` and `sqrt` in round-to-nearest, the rounded result `r` is within half an ulp of the true result. So the true result lies in `[pred(r), succ(r)]`, taken with `nextafterl`.
- Each kernel operation computes its endpoint candidates and widens each one that way. By induction on the expression, the final interval holds the true value.
- The induction never counts operations, so squaring chains, reused factors and cancellation need no separate case. ASTRA's 16-squaring example widens by itself.
- A wider integer (`__int128`) enters through one conversion, widened the same way.
- Division by an interval holding zero, a square root of an interval reaching below zero, infinity or NaN returns **no interval**, which means keep.
- A rejection needs a strict comparison between endpoints of two intervals.
- Hypothesis **FE**, checked at start-up with exit status 2: 64-bit mantissa, round-to-nearest, extended precision control. Kernel functions are built without fast-math or contraction.

**Lemma G (logarithm and friends). New; replaces H-libm.**

- Write `x = 2^e m` with `m` in `[0.75, 1.5)` (exact), and `z = (m-1)/(m+1)`, so `|z| <= 1/5`.
- `log m = 2 sum_(k<16) z^(2k+1)/(2k+1) + R` with `|R| <= 2 |z|^33 / (33 (1 - z^2)) < 2^-75`.
- Evaluate the sum in the kernel, add `[-2^-75, 2^-75]`, then add `e` times a stored pair of neighbouring values around `log 2`.
- No `exp` and no `pow` is enclosed. Every comparison is put in logarithmic form, or a library root `r` is shrunk by `2^-40` and accepted only if the kernel shows `r^t` is below its target.
- Start-up cosines use Taylor series with remainder after exact reduction of the rational angle.
- The library functions stay in the float proposers only.

**Lemma H (Horner with running error).** Unchanged; ASTRA's note accepts it for these degrees.

- Let `p` have exact `long double` coefficients and let `x` be a `long double`.
- Run Horner as `y = x*y + a_i` with `mu = |x|*mu + |y|`, starting from `mu = |a_0|/2`.
- Then `|fl(p(x)) - p(x)| <= rho := u (2 mu - |y|)`, with `rho` evaluated upward in the kernel.
- For `t <= 17`, `L <= 120` every coefficient of `G_n` is below `2^49`, so it is exact.

**Lemma B (critical value from any certified bracket).** Unchanged.

- Assume the prefix has a valid completion, so `G_(n-1)` and `G_n` have only simple roots in `(0,4)`.
- Let `[a,b]` lie in `[0,4]` with `G_(n-1)(a)` and `G_(n-1)(b)` of certified strict signs `-s` and `s`.
- Then `(a,b)` holds an odd number of roots of `G_(n-1)`.
- At the largest, `alpha`, `G_n' = (t-n+1) G_(n-1)` changes sign from `-s` to `s`, so interlacing requires `-s G_n(alpha) > 0`.
- Taylor gives `|G_n(x) - G_n(alpha)| <= M2 (b-a)^2 / 2` on `[a,b]`, with `M2 = L C(t,n) n(n-1) 4^(n-2)`.
- With `G_n = base + (-1)^n E_n`: `-s (-1)^n E_n > s fl(base(x)) - rho - M2 (b-a)^2 / 2`.
- One certified bracket per range end is enough. The lemma never uses the accuracy of the root finder, the AVX2 path or fused operations.

**Lemma T (Toeplitz forms).** Unchanged in substance; the error term follows ASTRA's note.

- If a lift exists, `T_n = (c_|i-j|)` is positive semidefinite, so `q(w) = w^T T_n w >= 0` for every real `w`.
- `beta_n = min q(w)` over monic `w` of degree `n`, so `beta_n <= q(w)` for the float vector `w`, whatever its error.
- Evaluate `q = sum_d q_d c_d` in a frozen order: inner sums first, then the outer sum.
- Each `c_d` is the kernel enclosure of the checked integer `S_d / L^d`.
- `|fl(q) - q| <= err := (2n+10) u A`, with `A = sum |w_i| |w_j| |c_|i-j||` enclosed and rounded up. No a priori bound on `A` is claimed.

**Lemma E (one-sided bank). Rewritten.**

- A valid completion satisfies, for every bank member `m`: `const_m + sum_(j<=n) kappa_(j,m) x_j^2 >= req`.
- ASTRA's review proves `kappa <= 0`. So the upper weight is `min(hi(kappa), 0)`, which is exactly zero where the true weight is zero.
- `S_hi[n] = S_hi[n-1] + min(hi(kappa_n), 0) * lo(x_n^2)`, each step widened upward, bounds the true partial sum by induction on `n`. `x_n` is enclosed from its integers.
- Reject only when `hi(const_m) + S_hi[n] < lo(req)` for some `m`.
- The `1e-6` cushion in `F0` stays in the code as unused extra room. Nothing rests on it.

**Lemma L (joint lattice charge).** Unchanged.

- For real rows `u_0..u_m` and residual `r`: `sum_k (u_k . r)^2 <= lam ||r||^2`, with `lam` the largest Gram eigenvalue.
- By Gershgorin, `lam <= lam_bar := max_k sum_l |u_k . u_l|`.
- With `u_0` the normalised dual vector and `u_1..` the projection columns, the dual penalty plus all projected charges is at most `lam_bar` times the energy budget.

## backbone (A.14)

Seven decisions. None rejects on a float value alone.

| Id | Decision | Outcome |
|---|---|---|
| B0 | First range, floors, masks, `4283–4349` | Integer + kernel |
| B1 | Range ends, `3136–3157` | Confirmed |
| B2 | Newton cap, `3144–3150` | Integer, or discarded |
| B3 | Signs, `3737–3741`, `3779`, `3848` | Exact, then undecided |
| B4 | Root spacing, `3117`, `3866–3867` | Never rejects |
| B5 | Lifted ranges, `3463–3520` | Integer + tables |
| B6 | Whole bound, `2364–2378`, `3688–3725` | Confirmed |

**B0 — first range, floors and masks.**
- **Loop end:** `ceiling` is `cnum/cden` (line 3913). Test `E1 * cden < cnum * L` in integers. Also `E1 < 4 t L` for the strict upper endpoint.
- **Mass sign:** `F0 L^2 = 2 a_1 - 2(k+I) L - L^2` is an integer. Its sign is exact.
- **Floors:** `floor(1/(b F0)) + 1` is one integer division. No `1e-9`.
- **AM–GM and both mask tests:** `E1 >= t L (q/L)^(1/t)` is `E1^t >= t^t L^(t-1) q`. Clear a bit only when the kernel shows `hi(E1^t) < lo(t^t L^(t-1) q)`. The same for `EW_1`.
- **Root terms:** `cur_q0_lb_term` and its partners are guessed by the library and verified by the `t`-th power (Lemma G). A failed check sets the term to the moment-search bypass.
- **Cost:** once per slice. Counters `pm_b0_diff`, `pm_b0_keep`.

**B1 — range ends `Emin`, `Emax`.**
- **Confirm:** Lemma B with Lemma H. The allowance `rho + M2 (b-a)^2 / 2` is one kernel expression, rounded up, using the actual bracket width.
- **Brackets:** the float pass picks the two binding critical points. Try `x +- d` with `d = 2^-44 4^i`, `i = 0..7`. A point that is not finite or not in `[0,4]` gives no bracket.
- **No bracket:** take the trivial end (`1`, or `L C(t,n) 4^n`, which fits 64 bits). If the range is then wider than `PM_WIDE_MAX = 2^16`, the prefix is **undecided**.
- **Order:** masks, floors, `req0`, `req4` and scan centres are derived after the certified range, never from the float range.
- **Cost:** six Horner passes per node, estimated under 1%. Counters `pm_b1_cert`, `pm_b1_widen`, `pm_b1_nobracket`.

**B2 — Newton and Maclaurin cap.**
- **Confirm:** `E_n <= floor(C(t,n) C(t,n-2) E_(n-1)^2 / (C(t,n-1)^2 E_(n-2)))` in checked 128-bit integers.
- **Overflow:** discard the cap and keep the B1 range. No float cap is used, widened or not.
- **Casts:** every range end is intersected as a checked integer before any cast to 64 bits.
- **Cost:** one division per node. Counter `pm_b2_ovf`.

**B3 — sign tests inside the loop.**
- **Rule:** the bracket test and the `1e-13` leaf test may reject only when `E_n` is outside the B1 range.
- **Inside the range, `k < t`:** the `#956` exact routine returns dead, alive with isolating intervals, or unresolved. Dead rejects. Unresolved goes to B4's ladder.
- **Leaf, `k = t`:** a float sign failure inside the range keeps the leaf. It is emitted, and `pisot_solver.py` decides it exactly. The `EW_t >= 1` test stays only as the exact sign of `Q(4)`.
- **Cost:** about 0.72 × (share of marginal nodes), from the `#956` price. Counters `pm_b3_fb_dead`, `pm_b3_fb_alive`, `pm_b3_fb_unres`.

**B4 — root spacing and the top root. Never rejects.**
- **Why:** a valid `G_n` may have two roots closer than any fixed gap, and a 61-bit grid need not separate them.
- **Ladder:** (1) exact routine as in B3. (2) If unresolved, continue with the brackets that are certified; dropping a critical point only widens the child range. (3) If an end has no bracket and the trivial range exceeds `PM_WIDE_MAX`, the prefix is **undecided**.
- **Covers:** rounded zeros, iteration limits, and the scalar and AVX2 finders, because only certified brackets are used.
- **Cost:** zero on the fast path. Counters `pm_b4_sep`, `pm_b4_dropcrit`, `pm_undecided`.

**B5 — lifted ranges, shifts and floors.**
- **Exact first:** `t L^2 V = (t-1) E_1^2 - 2 t L E_2` and `L^2 Qsum` are integers. Their sign tests are exact. `ph2`, `ph4`, `AU_n` and `EW_n` stay in checked 128-bit integers.
- **Tables:** `u_mag_`, `u_tail_`, `Q0_max`, `Q4_max` and `ewn_cap` are upper enclosures from the kernel, built from the exact integers.
- **Tests:** each comparison is integer against an upper table entry, one kernel step. No fixed pad.
- **Cost:** near zero. Counters `pm_b5_keep`, `pm_b5_maskkeep`.

**B6 — whole-polynomial comparisons.**
- **Form:** a valid completion needs `2t exp(X/2t) + extra <= F0`, with `X >= -d log L - logP_max`.
- **Confirm, per bit:** reject when `lo(extra) >= F0`, or when `lo(-d log L - hi(logP_max)) > hi(2t log((F0 - lo(extra))/(2t)))`. `F0` is an exact rational. `extra` includes the B1 parity term `1/E`.
- **Sources for `log_disc`:** the level-2 bound from exact `V` with start-up constants enclosed upward, and E2's split sum. Any other source, the joint minimum included, only proposes.
- **Leaf:** `ENUM_Q_LASTLOOK_EXACT` guards its own exit and is unchanged.
- **Cost:** two series logarithms per proposal, about 0.2 µs against 9 µs per node; estimated +1–5%. Counters `pm_b6_prop`, `pm_b6_cert`, `pm_b6_keep`.

## elbowroom (A.6)

Twelve decisions, with the two shared consumers ASTRA named as M1 and M2.

| Id | Decision | Outcome |
|---|---|---|
| E1 | Toeplitz rejection, `1202` | Confirmed, exact fallback |
| E2 | Split product, `1211–1321` | Confirmed |
| E3 | Joint endpoint factors, `1214–1215` | Proposes only |
| E4 | Bank constants, `4229–4259`, `4377` | Enclosures |
| E5 | Energy tests, `1626–1678`, `3192–3232` | Confirmed, one-sided |
| E6 | Tail penalty, `1793–2009`, `3550`, `3605` | Confirmed |
| E7 | Lattice joint charge, `2304–2362` | Gram factor, enclosed |
| E8 | Lattice search, `2153–2339` | **No margin**; exact |
| E9 | Endpoint-first window, `2044–2143` | Refused (Sound) |
| E10 | Integer domain, `1017` | Checked integers |
| M1 | Moment search, `1523–1620` | **No margin**; bypass |
| M2 | B1 forcing, `245–262`, `3162–3167` | Confirmed, or bypass |

**E1 — direct Toeplitz rejection.**
- **Confirm:** Lemma T. `om < -1e-9` proposes; reject when `hi(q) < -err`.
- **Otherwise:** the integer certificate `tz_exact_infeasible` with checked arithmetic, then keep with `tz_ok_[n] = 0`.
- **Cost:** one `O(n^2)` form on rejected nodes, estimated near 1%. Counters `pm_e1_cert`, `pm_e1_fallback`, `pm_e1_keep`.

**E2 — Toeplitz product, split form.**
- **Confirm:** with `bbar_j = hi(q_j) + err_j`, the bound is `sum_(j=1..n-1) log bbar_j + (N-n) log bbar_n - (N-1) log N`, plus the base and endpoint terms.
- **Directions:** logs of `bbar`, base and endpoint terms rounded up; `log N` rounded down; the required threshold rounded down. A term with no enclosure blocks the rejection.
- **Cost:** one cached form per level, estimated under 5%. Counters `pm_e2_prop`, `pm_e2_cert`, `pm_e2_keep`.

**E3 — joint endpoint factors `vb_s0_`, `vb_s4_`. Proposes only.**
- **Rule:** rejecting code reads the Toeplitz bound through one accessor, `pm_logD_cert`, which returns the E2 split value. A CI check fails if any other rejecting site reads the joint arrays under the switch.
- **Consumers covered:** product sites, B6's `log_disc_use`, `vb_toep_logD` and M1.
- **Cost:** lost pruning, size unknown. Counter `pm_e3_joint_only`.

**E4 — bank constants and thresholds.**
- **Confirm:** the signed Fourier sums, trigonometric inputs, cross term and `req` thresholds are kernel intervals (Lemmas I and G). No relative padding.
- **Isolation:** results go to new `pm_` arrays. Cube-pair and endpoint-dual keep reading the old arrays.
- **Check:** a CI script (`mpmath.iv`) confirms each stored interval meets an independent enclosure for every production `t` and trace.
- **Cost:** start-up only.

**E5 — energy point tests and moment intervals.**
- **Confirm:** Lemma E. `bud < 0` rejects only as `hi(const) + S_hi - lo(req) < 0`.
- **Intervals:** `R^2 = hi(bud) / lo(|kappa_n|)`, square root rounded up, offsets exact. A zero lower weight gives no constraint. Alternatives are intersected and hulled on outward endpoints, then converted to `E_n` outward in the kernel.
- **Endpoint logs:** from Lemma G, computed on proposal and shared with B6.
- **Cost:** two widening steps per bank member per child, estimated +1–3%. Counters `pm_e5_prop`, `pm_e5_keep`.

**E6 — tail penalty and tail tests.**
- **Confirm:** the dual inequality holds for any stored vectors. On proposal, recompute the certificate from its checked integers in the kernel: signed sums enclosed, penalty rounded down. This covers the reciprocal, conversions, cancellation, squaring and division without a count.
- **Modes:** the fast path gets the confirm. The box-correction mode is refused under the switch until it has its own enclosure.
- **Not confirmed:** penalty zero.
- **Cost:** at most 64 three-factor terms per proposal, estimated +1–2%. Counters `pm_e6_prop`, `pm_e6_zero`.

**E7 — lattice joint charge.**
- **Confirm:** Lemma L. Gram entries are signed kernel dots, enclosed before the absolute value. A nonpositive lower bound on a norm skips the step (alive).
- **Directions:** radii and integer limits outward, charges down, remaining budgets up.
- **Cost:** one extra Gram matrix per lattice preparation. Counters `pm_e7_lam_max`, `pm_e7_skip`.

**E8 — lattice search. No margin.**
- **Why:** projection errors against the original rows, the pad after `y0 + X*y1` cancels, and the leaf induction each need a proof I cannot give cheaply.
- **Fallback:** the float search proposes "no integer point". The `#958` exact enumeration confirms that one proposal. Budget exhaustion returns alive.
- **Cost:** unknown. It lies between near zero and the lattice share of `#958`'s 17.7×, which was never split out.
- **Later option, own review:** a rational triangular factor with an exact residual bound times the box.
- **Counters:** `pm_e8_prop`, `pm_e8_exact_dead`, `pm_e8_exact_alive`.

**E9 — endpoint-first window.** Refused under the switch, as `#958` does. Counter `lat_exact_ep_refuse`.

**E10 — integer domain.**
- **Confirm:** `__builtin_*_overflow` on `vb_prepare` and on every derived step: moments, `AZ_`, `AU_`, `EW_`, lifted bases and casts.
- **Overflow:** elbowroom cuts go off for the level and its descendants. A backbone integer that overflows makes the prefix **undecided**.
- **Cost:** near zero. Counter `pm_e10_ovf`.

**M1 — moment search. No margin.**
- **Why:** `astra_dfs` decides with `1e-5` pads on a float recursion. A margin would be a new proof.
- **Fallback:** the closed-form test `A_lo > M_hi` is confirmed in logarithmic form like B6, from `pm_logD_cert`. The search itself is bypassed: keep.
- **Cost:** lost pruning, unknown. One matched pair with the existing switch at line 4006 prices it before any code.
- **Counter:** `pm_m1_bypass`.

**M2 — B1 forcing of the last coefficient.**
- **Confirm:** once per slice, evaluate `val` in the kernel with enclosed `ed_p0`, `ed_v0`, `w1` and exact `c_1`. Force only when `hi(val) < 0`.
- **No enclosure for a constant:** no forcing.
- **Cost:** zero at run time. Counters `pm_m2_cert`, `pm_m2_keep`.

## Cost estimate

None of this is measured. The figures are operation counts against about 9 µs per node.

| Cut | Bounded part | Open part |
|---|---|---|
| backbone | +2–7% | Undecided prefixes |
| elbowroom | +5–12% | M1 and E8 |

- **backbone, bounded part:** B1, B6, and B3 with under 1% of nodes marginal. Undecided prefixes are closed offline.
- **elbowroom, bounded part:** E1, E2, E5 and E6. The M1 bypass and the E8 exact confirm are both unpriced.
- **Abandon rule for backbone:** if more than 10% of nodes reach the B3 routine, the design does not pay.
- **Abandon rule for elbowroom:** if E8 confirms cost more than +25%, price the lattice step switched off instead.

## Unsupported under the switch

Start-up exits with status 2 for the factored `S` mode, the endpoint-first window, the tail box-correction mode, a failed FE check, and any `t`, `L` outside `t <= 17`, `L <= 120`.

## Implementation plan for a Sonnet coder

Every step is off by default behind one research switch, `ENUM_Q_PROVEN_MARGINS=1`, listed in `RESEARCH_ENV`.

1. **Counters first.** Every `pm_*` counter with the switch only counting. Price M1 with the existing switch.
2. **Guards before any rejection changes.** FE and domain checks, refused modes, checked integers (E10), bypasses (M1, E3 accessor), and the undecided list through checkpoint and resume.
3. **Kernel with unit tests.** Interval operations, series logarithm, cosine, Horner with running error, Toeplitz form. Test each against Python `Fraction` and `mpmath.iv`, including ASTRA's 16-squaring case.
4. **backbone.** B0, B2, B1, then B3 and B4 with the `#956` routine, then B5 and B6.
5. **elbowroom.** E4 tables, E5, E6, E1, E2, M2, then E7 and E8.
6. **Tests.** Injection per site (bracket, constant, Gram dot, overflow, cancellation), every mask and parity, resume with a nonempty undecided list. Each must end in keep, exact or undecided.
7. **Measurement.** Through `cluster/ops/job.py` only: fresh uncached default runs against `main`, switch off against on, with per-site counters and core-seconds. Propose it to Drew first.

## What ASTRA must check

Each item is a claim that is new or changed in this revision.

- **Lemma I:** the half-ulp claim for each operation on x87, subnormals included, and the FE hypothesis.
- **Lemma G:** the remainder bound, the `log 2` pair, and that no exit still needs `exp`.
- **Lemma E:** the one-sided induction and the use of `kappa <= 0`.
- **B6 and M1:** the logarithmic form of the comparison and the list of certified `log_disc` sources.
- **B3, B4:** that the ladder never rejects without a proof, and that an undecided prefix cannot count.
- **E6:** that a kernel re-evaluation of the stored certificate is all the tail penalty needs.
- **E8, M1:** agreement that no cheap margin exists.
- **Coverage:** that every exit in findings 1–5 has a row.

## What was and was not checked

This is a reading-and-derivation exercise only.

- **Read:** ASTRA's review, and lines `245–262`, `1251–1266`, `1523–1682`, `2364–2378`, `3118–3168`, `3190–3234`, `3463–3530`, `3684–3748`, `4227–4350` at `b62e9be3`.
- **Not read in this revision:** the tail and lattice code (`1793–2362`) and `astra_dfs`. E6, E7 and E8 rest on ASTRA's description and revision 1.
- **Not done:** no code run, no numeric test, no node job. ASTRA's counterexample is accepted, not re-derived.
- **Assumed:** the `#956` and `#958` exact routines are sound as ASTRA reviewed them. If either has open items, its row becomes keep-only.
- **Estimated:** every cost figure.
