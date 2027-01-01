# elbowroom + backbone: proven-margin repair design

> [!NOTE]
> **TL;DR:** Revision 3, after ASTRA's second review closed 12 of 19 rows and rejected the rest.\
> A fast float test only **proposes** a rejection, and a small interval routine with outward rounding **confirms** it. Unconfirmed means keep, always: there is no offline undecided list any more.\
> **backbone (A.14):** only a certified result rejects. Estimated +2–7% core time against +72%, plus the subtrees of children that can no longer be set aside.\
> **elbowroom (A.6):** bank and Toeplitz exits are confirmed for an estimated +4–10%. Tail and lattice reuse the `#958` confirms on proposals; the moment search, cube-pair and endpoint-dual are bypassed. None of those costs is known.\
> Every lemma is a proposal by Fable. No cost figure is measured.

## Changes in pass 3

ASTRA's second review, of `d43d73c9`, left B3, B4, B5, B6, E5, E6 and E8 open or partial. Closed rows are unchanged, except that B1 and E10 no longer say "undecided".

**Drew's decision:** the offline undecided list is removed. A decision that is undecided, uncertified or guard-failed keeps the branch in the live search, as if no rejection had been proposed.

1. **Pending work.** **Fixed by removal.** No prefix is ever set aside, so there is nothing to persist, carry or replay. A piece that cannot finish is incomplete under the existing rules.
2. **Root handoff (B3, B4).** **Fixed.** Only certified `BAD` rejects; `GOOD`, `UND` and `UNCERT` all keep, and root arrays are hints. A kept leaf is an ordinary survivor row (see "Leaves and the Python path").
3. **Stale energy state (E5).** **Fixed:** every bank sum of a child is rebuilt before any proposer runs. **Fallback:** cube-pair and endpoint-dual pruning is bypassed (M3). Exact last look is required.
4. **Tail (E6).** **Fixed by reuse** of the `#958` penalty routine: exact rows from retained vectors, every column correction subtracted in both modes, all three exits covered. Otherwise the penalty is zero.
5. **Lattice (E8).** **Fallback:** both `#958` per-case hooks confirm from the pre-penalty budget before each bit removal. Any guard failure preserves the case.
6. **Bound types (B5, B6).** **Fixed.** Pre-loop narrowing is three certified integer intersections. `log D` and `log P = log D + 2t log L` get separate accessors.

This replaces the exact re-checks of `#958` (17.7× core time) and `#956` (+72%).\
It is a design only: no code, no node run, no proof-path change.

Line numbers refer to `muse-resume/pipeline/enum_q.c` at `b62e9be3`; `#956` and `#958` lines refer to `0601be70` and `9323cc17`.

## The pattern

Each float decision that can remove a coefficient, a case or a prefix gets four outcomes.

- **Confirmed:** the float test proposes and the kernel comparison holds strictly. Reject.
- **Keep:** no proposal, or the confirmation fails. A wrong keep loses no polynomial.
- **Exact:** the listed exact routine decides that one proposal.
- **Never set aside:** there is no fourth outcome. When nothing can decide, the answer is keep, and the search continues below the node on certified information only.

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

**Lemma C (close pair). New in pass 3; optional; not yet reviewed.**

- Assume a valid completion. Let `beta` in `[a,b]` be a root of `G_(n-2)`, known from a Lemma B bracket at level `n-1`, where validity forces `G_(n-1)(beta)` to have sign `sigma`.
- If `G_(n-1)(a)` and `G_(n-1)(b)` have certified sign `-sigma`, then `[a,b]` holds adjacent roots `alpha_1 < beta < alpha_2` of `G_(n-1)`.
- `G_n` has opposite strict signs at `alpha_1` and `alpha_2`, and `G_n'` vanishes at both, so `|G_n(alpha_i)| <= M2 (b-a)^2 / 2`. Hence `|fl(base(x)) + (-1)^n E_n| <= rho + M2 (b-a)^2` for any `x` in `[a,b]`: a two-sided range from the very pair that defeats Lemma B. Without this lemma the design is still sound. The pair then falls to B4's wide range.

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
| B3 | Signs, `3737–3741`, `3779`, `3848` | Exact `BAD`, else keep |
| B4 | Root spacing, `3117`, `3866–3867` | Never rejects |
| B5 | Lifted ranges, `3260–3303`, `3463–3520` | Integer + tables |
| B6 | Whole bound, `2364–2378`, `3688–3725` | Confirmed, typed logs |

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
- **No bracket:** B4's ladder. Its last step is the trivial end (`1`, or `L C(t,n) 4^n`, which fits 64 bits), intersected with B2 and B5. The prefix stays live.
- **Order:** masks, floors, `req0`, `req4` and scan centres are derived after the certified range, never from the float range.
- **Cost:** six Horner passes per node, estimated under 1%. Counters `pm_b1_cert`, `pm_b1_widen`, `pm_b1_nobracket`.

**B2 — Newton and Maclaurin cap.**
- **Confirm:** `E_n <= floor(C(t,n) C(t,n-2) E_(n-1)^2 / (C(t,n-1)^2 E_(n-2)))` in checked 128-bit integers.
- **Overflow:** discard the cap and keep the B1 range. No float cap is used, widened or not.
- **Casts:** every range end is intersected as a checked integer before any cast to 64 bits.
- **Cost:** one division per node. Counter `pm_b2_ovf`.

**B3 — sign tests inside the loop.**
- **Rule:** the bracket test and the `1e-13` leaf test may reject only when `E_n` is outside the certified range (B1, B2, B5).
- **Inside the range:** call `a14x_status` of `#956` directly. Only `A14X_BAD` rejects. `GOOD`, `UND` and `UNCERT` all keep. The Boolean helper `a14x_keep`, which drops `UNCERT`, is not used.
- **Kept child, `k < t`:** it recurses like any other child. Its own range comes from B1 at the next level, on certified brackets only. Its root array `rr` is a hint for the proposers. Each entry is reset to NaN at child entry, a NaN entry gives no bracket, and no rejecting code reads `rr`.
- **Leaf, `k = t`:** see "Leaves and the Python path". The `EW_t >= 1` test stays only as the exact sign of `Q(4)`.
- **Cost:** about 0.72 × (share of marginal nodes), from the `#956` price, plus the subtrees of kept children. Counters `pm_b3_bad`, `pm_b3_good`, `pm_b3_und`, `pm_b3_uncert`.

**B4 — root spacing and the top root. Never rejects.**
- **Why:** a valid `G_n` may have two roots closer than any fixed gap, and a 61-bit grid need not separate them. Only certified brackets are used, which covers rounded zeros, iteration limits, and the scalar and AVX2 finders.
- **Ladder for a range end:** (1) a Lemma B bracket. (2) Lemma C, when two probes have the same sign. (3) A certified point of the `#956` level table; it gives an exact half-line in `E_n`, because `G_n = base + (-1)^n E_n`. (4) The trivial end, intersected with B2 and B5.
- **Wide range:** after step 4 the loop may be long. It runs. Each child outside the float range is a proposal and goes through B3; a child that no certified test kills recurses. Nothing is recorded: a piece that runs out of time is incomplete under the existing piece rules, like any slow piece.
- **Cost:** zero on the fast path; unbounded in the worst case (see "Cost estimate"). Counters `pm_b4_pair`, `pm_b4_table`, `pm_b4_wide`, `pm_b4_wide_children`.

**B5 — lifted ranges, shifts and floors.**
- **Exact first:** `t L^2 V = (t-1) E_1^2 - 2 t L E_2` and `L^2 Qsum` are integers. Their sign tests are exact. `ph2`, `ph4`, `AU_n` and `EW_n` stay in checked 128-bit integers.
- **Tables:** `u_mag_`, `u_tail_`, `Q0_max`, `Q4_max` and `ewn_cap` are upper enclosures from the kernel, built from the exact integers.
- **Tests:** each comparison is integer against an upper table entry, one kernel step. No fixed pad.
- **Pre-loop narrowing, `3260–3303`:** three intersections with B1's range, as checked integers, used by the loop and every later derivation. Each is skipped when a step overflows or has no enclosure.
  - **`EW`:** `1 <= ew_int`, and the upper end as one checked integer division in B2's form. No `1e-9`.
  - **Magnitude:** `|au_base + E| <= hi(L u_mag_[n])`, rounded outward to integers. No `1e-5`.
  - **Shifted sums:** `ph2_base` and `ph4_base` are exact integers over `L`. The kernel uses `lo(req0)`, `lo(req4)` and `hi(u_tail_[n])`, rounded outward. No `1e-7`.
- **Cost:** near zero. Counters `pm_b5_keep`, `pm_b5_maskkeep`, `pm_b5_preskip`.

**B6 — whole-polynomial comparisons.**
- **Two log bounds:** `log D` is the Toeplitz-scale bound of E2. `log P = log D + 2t log L` is the discriminant-scale bound; it is the `d + 2t` exponent of `1242–1247` and `1535–1539`.
- **Accessors:** `pm_logD_cert` gives an upper enclosure of `log D`; `pm_logP_cert` adds `hi(2t log L)`. Each certified source is tagged `D` or `P` where it is defined. The `2371` site takes `P`. CI fails on an untagged or mixed read.
- **Form:** a valid completion needs `2t exp(X/2t) + extra <= F0`, with `X >= -d log L - log P`.
- **Confirm, per bit:** reject when `lo(extra) >= F0`, or when `lo(-d log L) - pm_logP_cert > hi(2t log((F0 - lo(extra))/(2t)))`. `F0` is an exact rational. `extra` includes the B1 parity term `1/E`.
- **Sources:** the level-2 bound from exact `V` with start-up constants enclosed upward, and E2's split sum. Any other source, the joint minimum included, only proposes. At the leaf, `ENUM_Q_LASTLOOK_EXACT` guards its own exit and is unchanged.
- **Cost:** two series logarithms per proposal, about 0.2 µs against 9 µs per node; estimated +1–5%. Counters `pm_b6_prop`, `pm_b6_cert`, `pm_b6_keep`.

## Leaves and the Python path

A leaf is a complete `Q`, so the existing survivor file already records it. No new record is needed.

- **In C:** at `k = t`, a float rejection inside the certified range is a proposal. `a14x_status` decides it, and only `BAD` rejects. `GOOD`, `UND` and `UNCERT` leaves are emitted as survivors on the existing path, unchanged. The survivor file already goes through split, cache, transfer and resume.
- **Solver undecided returns (`pisot_solver.py:605–633`, `953–958`): out of scope, no change.** `root_count_mismatch`, `multiple_root_in_Q`, `BUDGET_EXCEEDED` and `ERROR` leave a survivor row that is neither `EMPTY` nor a complete `FOUND`. Such a row is undecided under the project's rules, today as well. The new leaves are few, but they are the ones most likely to land there. With `STAGE2_INLINE_LLL=0` (`566–606`) the row carries no status and stage 2 decides it.
- **Float prefilter (`q_search.py:483–502`): needs a change, but not in this design.** Its inputs are exact, and inside a `1e-9` band it compares exactly. Outside the band it rejects on a float. That is a fixed margin of the kind Lemma P was, and it applies to every leaf on `main` today. The fix is to run the exact comparison always, as its own `PROOF-PATH` item.

## elbowroom (A.6)

Thirteen decisions, with the shared consumers M1 and M2 that ASTRA named, and M3 from its second review.

| Id | Decision | Outcome |
|---|---|---|
| E1 | Toeplitz rejection, `1202` | Confirmed, exact fallback |
| E2 | Split product, `1211–1321` | Confirmed |
| E3 | Joint endpoint factors, `1214–1215` | Proposes only |
| E4 | Bank constants, `4229–4259`, `4377` | Enclosures |
| E5 | Energy tests, `1626–1678`, `3192–3232` | Confirmed, state rebuilt |
| E6 | Tail penalty, `1793–2009`, `3396–3408`, `3550`, `3605` | Confirmed, or zero |
| E7 | Lattice joint charge, `2304–2362` | Gram factor, enclosed |
| E8 | Lattice search, `2153–2351` | **No margin**; exact, per case |
| E9 | Endpoint-first window, `2044–2143` | Refused (Sound) |
| E10 | Integer domain, `1017` | Checked integers |
| M1 | Moment search, `1523–1620` | **No margin**; bypass |
| M2 | B1 forcing, `245–262`, `3162–3167` | Confirmed, or bypass |
| M3 | Cube-pair, endpoint-dual, `345–357`, `917–923` | **No margin**; bypass |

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
- **Kept state:** `1282–1285` returns before `ck_level(0, n)` runs, so bank 0 can hold a sibling's sum. Under the switch one routine, `pm_level_state(n)`, fills every bank, member and case sum of the child (`ck_s_`, `pm_S_hi`, `cp_cross`) before any proposer. Early returns come after it. A debug build poisons the level's slots at child entry and aborts on a read of an unset slot.
- **Dependent cuts:** see M3. When last look is on, its exact confirm must be on too (`3745`, `4003–4004`), or start-up exits with status 2.
- **Cost:** two widening steps per bank member per child, estimated +1–3%. Counters `pm_e5_prop`, `pm_e5_keep`.

**E6 — tail penalty and tail tests.**
- **Retained data:** keep the dual vectors (`lb_a`, `lg_a`) and the rows `G_loc` per level, member and case. The stored `tp_cf_` holds only rounded aggregates, so it only proposes, in both `tp_fast` modes; the box-correction mode is no longer refused.
- **Confirm:** reuse `a6t_parts` and `a6t_pen_lo` of `#958` (`2702–2730`). They rebuild exact rows from the integers and enclose `N(X) = N0 + N1 X + N2 X^2`.
- **Column corrections:** `nl = lo|N(X)| - sum_i hi|EB_i + EG_i X| * hi(B_i)` over **every** tail column `i < t-n`, each step rounded down, before squaring. A missing or unbounded column gives penalty zero, because one omitted column can cancel the numerator. The penalty is `lo(nl^2) / hi(den)`, with `den = D0 + 2 D1 X + D2 X^2` from certified positive weights. `nl <= 0`, `hi(den) <= 0` or no enclosure gives zero.
- **Three exits, per case:** `3396–3408`, `3546–3556` and `3601–3610`. Each clears a case bit only on the certified penalty with Lemma E's upper bank, and with B6 for the whole bound.
- **Cost:** one row rebuild per prefix, cached on `E_1..E_(n-1)`, plus one quadratic per proposal. Unmeasured: the tail share of `#958`, on proposals only. Counters `pm_e6_prop`, `pm_e6_cert`, `pm_e6_zero`.

**E7 — lattice joint charge.**
- **Confirm:** Lemma L. Gram entries are signed kernel dots, enclosed before the absolute value. A nonpositive lower bound on a norm skips the step (alive).
- **Directions:** radii and integer limits outward, charges down, remaining budgets up.
- **Cost:** one extra Gram matrix per lattice preparation. Counters `pm_e7_lam_max`, `pm_e7_skip`.

**E8 — lattice search. No margin.**
- **Why:** projection errors against the original rows, the pad after `y0 + X*y1` cancels, and the leaf induction each need a proof I cannot give cheaply.
- **Two sites, both gated:** the negative-slack exit, which skips the search (`2325`), and the no-point exit (`2340–2342`). Before either clears a case bit, call `lat_confirm` of `#958` (`3474–3477`, `3493–3495`).
- **Budget:** the confirm starts from the original pre-penalty budget, `bnd_no_tp - req`, enclosed. It never uses `S`, which already has a float penalty subtracted.
- **Guard failure:** a guard, refusal, budget exhaustion or timeout preserves the case. The bit stays set, `mask_io` receives confirmed removals only, and the function returns keep.
- **Cost:** unknown. It lies between near zero and the lattice share of `#958`'s 17.7×, which was never split out.
- **Later option, own review:** a rational triangular factor with an exact residual bound times the box. Counters `pm_e8_prop`, `pm_e8_exact_dead`, `pm_e8_exact_alive`, `pm_e8_guard`.

**E9 — endpoint-first window.** Refused under the switch, as `#958` does. Counter `lat_exact_ep_refuse`.

**E10 — integer domain.**
- **Confirm:** `__builtin_*_overflow` on `vb_prepare` and on every derived step: moments, `AZ_`, `AU_`, `EW_`, lifted bases and casts.
- **Overflow:** elbowroom cuts go off for the level and its descendants. A backbone test whose integer overflows is skipped, which is keep. Start-up checks that the integers the recursion itself needs fit for `t <= 17`, `L <= 120`.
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

**M3 — cube-pair and endpoint-dual. No margin.**
- **Why:** `cp_cut` and `ed_cut` reject on float bank sums with `1e-5` and `1e-6` pads. Separate arrays do not certify them. Under the switch both keep. Their hit counters still run, so step 1 prices the loss.
- **Later option, own review:** a kernel confirm from two-sided bank sums, once their constants have enclosures. Counters `pm_cp_bypass`, `pm_ed_bypass`.

## Cost estimate

None of this is measured. The figures are operation counts against about 9 µs per node.

| Cut | Bounded part | Open part |
|---|---|---|
| backbone | +2–7% | Kept subtrees, wide ranges |
| elbowroom | +4–10% | E6, E8, M1, M3 |

- **backbone:** the bounded part is B1, B6, and B3 with under 1% of nodes marginal. Extra nodes without the list: children that `a14x_status` cannot decide now recurse, and so do the `UNCERT` children the old helper dropped. They sit at near-double roots, a thin set, so the count should be small. Each one costs a subtree, so the total is heavy-tailed. The one unbounded term is the wide range of B4 step 4; Lemma C is aimed at it.
- **elbowroom:** the bounded part is E1, E2 and E5. Extra nodes: none from the list, which elbowroom never used. Its losses are the bypasses (M1, M3), preserved lattice cases (E8) and zero penalties (E6). An earlier pricing run, `price940`, put cube-pair off at about +28% core time (recalled, not re-read).
- **Abandon rule for backbone:** more than 10% of nodes reach the B3 routine, or `pm_b4_wide_children` exceeds 1% of nodes.
- **Abandon rule for elbowroom:** if E6 and E8 confirms together cost more than +25%, price the tail and lattice steps switched off instead.

## Unsupported under the switch

Start-up exits with status 2 for the factored `S` mode, the endpoint-first window, last look without its exact confirm, a failed FE check, and any `t`, `L` outside `t <= 17`, `L <= 120`.

## Implementation plan for a Sonnet coder

Every step is off by default behind one research switch, `ENUM_Q_PROVEN_MARGINS=1`, listed in `RESEARCH_ENV`.

1. **Counters first.** Every `pm_*` counter with the switch only counting. Price M1 with the existing switch.
2. **Guards before any rejection changes.** FE and domain checks, refused modes, checked integers (E10), `pm_level_state`, and the bypasses (M1, M3, E3 accessor, typed log accessors).
3. **Kernel with unit tests.** Interval operations, series logarithm, cosine, Horner with running error, Toeplitz form. Test each against Python `Fraction` and `mpmath.iv`, including ASTRA's 16-squaring case.
4. **backbone.** B0, B2, B1, then B3 and B4 on `a14x_status`, then B5 and B6. Lemma C only after its review.
5. **elbowroom.** E4 tables, E5, E1, E2, M2, then E7, and E6 and E8 through the `#958` hooks.
6. **Tests.** Injection per site (bracket, constant, Gram dot, overflow, cancellation, omitted tail column), every mask and parity, an overturned proposal followed by a sibling, and each E8 guard. Each must end in keep, exact or confirmed, with the case bit intact.
7. **Measurement.** Through `cluster/ops/job.py` only: fresh uncached default runs against `main`, switch off against on, with per-site counters and core-seconds. Propose it to Drew first.

## What ASTRA must check

Each item is a claim that is new or changed in this revision.

- **Lemma C:** the sign argument, the `M2 (b-a)^2` allowance, and whether it is worth having.
- **B3, B4:** that only `BAD` rejects, that `rr` is never read by rejecting code, and the half-line claim of ladder step 3. For leaves, the judgement that the solver's undecided returns are out of scope and the float prefilter is a separate item.
- **B5, B6:** the three pre-loop intersections and their rounding, and the `D` and `P` tags at every consumer.
- **E5, M3:** that `pm_level_state` covers every slot a later cut reads, and that bypassing cube-pair and endpoint-dual is enough.
- **E6:** that the `#958` routine, used at all three exits in both modes, is all the tail penalty needs. For E8, that both gated sites confirm from the pre-penalty budget and no path clears a bit unconfirmed.

## What was and was not checked

This is a reading-and-derivation exercise only.

- **Read:** ASTRA's second review, and `345–357`, `915–923`, `1240–1287`, `1768–1773`, `1948–1982`, `2320–2352`, `3258–3304`, `3394–3409`, `3544–3611` at the base. Elsewhere: `#956` `3465–3529`, `#958` `2700–2731` and `3472–3496`, `q_search.py:483–606` with `whole_lb`, `pisot_solver.py:605–633` and `950–958`.
- **Not read:** `a14x_pt_bad`, `a14x_rebuild`, `a6t_build`, the body of `lat_confirm`, `lat_dfs`, `astra_dfs`, `cpa_cut`, and the ledger code that decides when a survivor row counts.
- **Not done:** no code run, no numeric test, no node job.
- **Assumed:** the `#956` and `#958` routines are sound as ASTRA reviewed them; a `#956` certified point is monotone in `E_n`; a survivor row without `EMPTY` or a complete `FOUND` cannot count toward the proof. Every cost figure is an estimate. The size of the kept subtrees and wide ranges is a guess until step 1 counts them.
