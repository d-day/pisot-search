# A.6 "fix first": certified re-checks of the float rejections

> [!NOTE]
> **TL;DR:** Four new research switches make `enum_q.c` check a floating-point rejection again with exact integers and outward-rounded intervals. The rejection stands only when that check proves it. Anything else keeps the node. They cover four families of tests, not a whole run. All four are off by default, and none may be used for proof work until ASTRA has reviewed this note and the code.

> [!CAUTION]
> The author of this note also wrote the code. Under `MATH-ROLE` the author cannot be the reviewer. Every "proven" below means "derived here, and not yet reviewed". Nothing here is approved for the proof.

Issue #940, step 3. Reviews this answers: [elbowroom_A6_astra_review.md](elbowroom_A6_astra_review.md) (findings 1, 2 and 3) and `A6_903_906_astra_recheck.md` (PR #950). The first switch of this family, `ENUM_Q_TZ_EXACT`, is described in [elbowroom_A6_tz_exact_design.md](elbowroom_A6_tz_exact_design.md).

## The switches

Each switch covers one family of float rejections.

| Switch | Re-checks | Finding |
|---|---|---|
| `ENUM_Q_EN_EXACT=1` | Energy bank, tail penalty | High 3 |
| `ENUM_Q_TZP_EXACT=1` | Toeplitz product bounds | High 1, open half |
| `ENUM_Q_LAT_EXACT=1` | Lattice tail test | High 2 |
| `ENUM_Q_AM_EXACT=1` | Moment search | #950, High |

- **Energy bank:** point tests, range cuts and the tail penalty.
- **Toeplitz product:** `vb_sD_` and `vb_toep_logD`.
- **Lattice:** `lat_prune`.
- **Moment search:** `astra_mode_prune`, which calls `astra_dfs`.

Each switch is read in `main` and is on only for the exact value `1`. Each is listed in `RESEARCH_ENV` in `q_search.py`, so proof work refuses it, as with `ENUM_Q_TZ_EXACT`.

**One switch turns on the set.**

- **Since #972:** any one of the four names turns on all four and the direct guard `ENUM_Q_TZ_EXACT` (see [ASTRA's review (#972)](https://github.com/d-day/pisot-search/pull/972)).
- **Why:** a partial set left float decisions in place. `TZP_EXACT` alone kept the float direct test and the float moment search. `EN_EXACT` alone kept the float Toeplitz part of the product tests.
- **Names:** the four names stay, and each family keeps its own counters.

**The rule, for all four:** the float test only proposes. The rejection stands when the same inequality is derived again from the exact integers `E_h`, `L` and binomials, with enclosed constants. A guard, an overflow, a budget stop or an undecided comparison keeps the node or the case.

No float table of the search enters a certified bound. The tables `ck_const_`, `ck_kap_T_`, `ck_s_`, `vb_c_`, `vb_phi_`, `cur_reqA_` and `tp_p` only choose which bank member or which vector to try.

S-mode is not covered. With any of the four switches set, an S-mode run stops at start-up with exit code 2.

## Claim levels

Each statement below carries one of three levels.

| Level | Meaning here |
|---|---|
| Proven by the review | A premise from ASTRA's review |
| Derived here | My derivation; needs ASTRA's review |
| Computer-assisted | Checked by the synthetic tests |

The synthetic tests are `analysis/test_a6_fix_first.py`.

Nothing in this note is at the level "measured on grid cells". See [What was run](#what-was-run).

## Notation

The same symbols are used in every section.

- `N = 2t`. A case is `(ia, dl)`: a half charge at `+1` when `ia = 1`, at `−1` when `dl = 1`. `B0 = (0,0)`, `A0 = (1,0)`, `B1 = (0,1)`, `A1 = (1,1)`.
- `A_i = Σ_{h≤i} (−1)^h E_h C(2(t−h), i−h)`, `A_j = A_{2t−j}`, `A_0 = L`.
- `S_k = L^k c_k`, where `c_k` is the `k`-th power sum of the lifted roots. Newton: `S_m = −m A_m L^{m−1} − Σ_{i=1}^{m−1} A_i L^{i−1} S_{m−i}`.
- `x_k = c_k + o_k`, with `o_k = (dl·(−1)^k + ia)/2`. So `x_k = (2 S_k + (dl·(−1)^k + ia) L^k) / (2 L^k)`, a quotient of exact integers.

## Interval layer

**Derived here.** An interval has two `long double` end points. Every operation moves its end points outward by one unit in the last place (`nextafterl`).

A correctly rounded result `r` of an exact value `x` satisfies `pred(r) < x < succ(r)` in every rounding mode, so the true value stays inside.

- **Integers:** a 128-bit integer becomes an interval from four 32-bit pieces. Each piece is exact; the sum is rounded outward.
- **Logarithm:** `log p = e·ln 2 + 2·atanh((m−1)/(m+1))` with `m` in `[0.707, 1.4143)`. The series is cut after 25 terms and the remainder bound `z^{2K+2}/((2K+3)(1−z²))` is added.
- **π and ln 2:** Machin's formula with the alternating-series remainder, and `2·atanh(1/3)`.
- **Cosine:** `cos(πp/q)` is reduced on the integers to `[0, π/4]`, then a Taylor series with the alternating-series remainder. `cos(π/2)` is exactly 0.
- **Decisions:** every decision is a comparison that is false for a NaN. A bad interval can only keep a node.

At start-up the code checks that `long double` carries 64 mantissa bits and that the enclosures of π and ln 2 are narrow and contain the known values. If not, the run stops with exit code 2.

**Assumption to review:** the basic operations `+ − × ÷` and `sqrtl` on `long double` are correctly rounded (IEEE 754 on x87). No libm function other than `sqrtl`, `frexpl`, `ldexpl`, `floorl`, `ceill`, `rintl` and `nextafterl` enters a certified bound.

The comparisons also need ordinary NaN behaviour, a correct `nextafterl`, gradual underflow and a precision that does not change during a call.

**Supported build** (#972, finding 4). The argument is made for one case only.

- **Platform:** Linux x86-64, GCC 13 or newer.
- **Formats:** SSE2 or AVX for `double`; x87 extended precision for `long double`, with a 64-bit significand.
- **Evaluation:** `FLT_EVAL_METHOD` 0, or GCC's 16 on AVX512-FP16 targets. Both leave the two types at their own precision.
- **Flags:** the project's `-O3 -fno-math-errno`. `-fno-math-errno` permits an inline square root, which the premise allows.
- **Forbidden:** fast math, reassociation, reciprocal approximations, reduced x87 precision and mixed x87/SSE evaluation.

`cluster/enum_q_flags.sh` refuses the forbidden flags. This change leaves those restrictions as they are.

Three guards stand in the code: the compile-time width check, the `CPC_FP_OK` gate in `a6x_init` and the run-time probe of the x87 precision.

- **Not proved by them:** that the library functions are correct, or which instructions the compiler chose. The macro alone does not establish the instruction mix.
- **Not checked by them:** the operating system. `CPC_FP_OK` tests the compiler, the target and the formats only.
- **binary128:** a wider `long double` is not supported. The width check alone would let it compile; `CPC_FP_OK` refuses it.

## Premise: what a case needs

**Proven by the review** ("the whole-polynomial premise"). For the slice, `F0 = f0num / L²` with `f0num = 2·a1 − 2(trace_k + is_A)·L − L²`, an exact rational. With `d = N + dl + (ia ? 3 : 2)`, a lift of case `(ia, dl)` needs

```text
log D  >=  need(extra) = −(d + N)·log L − N·log((F0 − extra)/N),      extra >= 0
```

`extra` is the endpoint term. The code uses a lower bound of it from the Newton maxima `q0 >= Q(0)`, `q4 >= W(4)` of the candidate: `extra >= (ia ? ½ : 1)/q0` when `dl = 1`, plus `(dl ? ½ : 1)/q4` when `ia = 1`. If `extra >= F0` there is no lift at all.

The certified need `Rex` is a lower bound of `need`: the upper end of `F0`, the lower end of `extra`, the upper end of the logarithm.

The code takes the maximum with its rounded lower bound of the need with `extra = 0`, so `Rex` can fall slightly below the exact zero-extra need. It is never above the true need.

## Energy bank (`ENUM_Q_EN_EXACT`)

**Proven by the review** ("the energy bank"). For bank member `M` and level `n`, every lift of the case has

```text
log D  <=  const(dl, ia) + Σ_{j=1..n} κ_j x_j²  −  Σ_{k>n} |κ_k| x_k²,       κ_k <= 0 for k >= 1
```

with `G_k = Σ_{m=1}^{M−1} cos(2πkm/M)·log(2 sin(πm/M))`, `v = 1 − M/2 − G_1`, `κ_0 = (v + log M)/M`, `κ_k = (2/M²)((M−k)(G_k + v) + k − M/2)`, `const(dl, ia) = κ_0 (N+q)² − (N+q2)·v − (dl·ia/2)·K(π)`, `q = (dl+ia)/2`, `q2 = (dl+ia)/4`, `K(π) = κ_0 + Σ_k (−1)^k κ_k`.

**Derived here.** The code encloses these constants once per member and stores upper bounds only: `khi_k >= κ_k` and `chi >= const`. An upper end above 0 is cut to 0, which the proven sign allows.

If an enclosure of `κ_k` lies wholly above 0, the member is switched off. That would contradict the review, so it is a defect and not a bound.

The certified upper bound is

```text
U_n = chi + Σ_{j=1..n} khi_j · lower(x_j²)
```

Since `khi_j <= 0`, the lower end of `x_j²` is the right one. `x_j` comes from the exact integer `2 S_j + (dl·(−1)^j + ia) L^j`, so the half-integer offset is exact. The review's input `c = −½ + 2⁻⁷⁰` with offset `½` gives `2⁻⁷⁰`, not 0.

**Point test.** The case is dead when `U_n < Rex`. With the endpoint maxima there is one more form for `ia` or `dl` set: `U_n(B0) + dl·log(q0/L) + ia·log(q4/L) < Rex`, which is the split form of `log D = log Δ + dl·log(U/L) + ia·log(V/L)` with the plain bank bound for `log Δ`.

**Range cut.** For fixed `E_1..E_{n−1}`, `x_n(E_n)` is affine in `E_n` with slope `(−1)^{n+1}·n/L`, and `U_n = base + khi_n·x_n²`. So `U_n` cannot rise when `|x_n|` grows. The code proves "dead for every `E_n` on this side of `Eb`" from two exact facts:

1. the case is proven dead at `E_n = Eb`;
2. the exact sign of `x_n(Eb)` shows that `|x_n|` cannot fall on that side.

A whole range is covered by one half-line, or by two that meet where `x_n` changes sign, or by the level `n−1` test when that already proves the case dead for every `E_n`. A side that is not proven is given back to the search in full.

> [!IMPORTANT]
> The half-line step is an argument on true values, not on intervals. Let `T(E)` be the true bank value of the chosen member with `E_n = E`. Then `log D <= T(E) <= T(Eb) <= U_n(Eb) < Rex`, because `κ_n <= 0` and `x_n(E)² >= x_n(Eb)²` exactly. The range test uses the need without endpoint extras, so `Rex` does not depend on `E_n`.

**Tail penalty.** See the next section. With the penalty `pen_lo`, the test is `U_n − pen_lo < Rex` for the same bank member.

**What EN does not certify.** When the float Toeplitz bound, not the energy bound, is what rejects a case, `ENUM_Q_EN_EXACT` alone lets it stand. `ENUM_Q_TZP_EXACT` is the switch for that part.

## Tail rows and the dual bound

**Derived here** (rows) and **proven by the review** (dual bound).

**Exact rows.** With `P_p` the truncation that keeps `A_1..A_{n−1}`, and `1/P_p = Σ h_j z^j`, the power sums of a completion are, for `n < k <= 2n−1`,

```text
c_k = c_k(P_p) − k·Σ_{j=n..k} (A_j / L)·h_{k−j}
```

This is exact for `k <= 2n−1`, because the second-order term starts at `z^{2n}`. So `L^k c_k = base_k + Σ_i g_{k,i}·A_{n+i}` with exact integers, where `A_j` for `j > t` is folded to `A_{2t−j}`. All products are overflow-checked; an overflow drops the row.

**Dual bound.** For any real vector `λ` on the tail rows, any weights `w_k > 0` and every completion with `|A_j| <= B_j = L·C(2t, j)`:

```text
Σ_k w_k x_k²  >=  ( |λ·b| − Σ_i B_i·|(Gᵀλ)_i| )₊²  /  Σ_k λ_k² / w_k
```

The code takes `λ` from the float projection as an exact number, uses `w_k = −khi_k` (a lower bound of `|κ_k|`, which only lowers the left side), and rounds the numerator down and the denominator up. A row with `khi_k = 0` gets `λ_k = 0`.

## Lattice (`ENUM_Q_LAT_EXACT`)

**The defect** (review, finding 2). The float test deducts the boxed dual penalty and then charges the projected coordinates as if the two were orthogonal parts of one norm. They are not.

The review's example: unit weights in `R³`, columns `e1, e2`, `a = (2, 0, 1)`, box `|x_j| <= 1`, dual vector `(1, 0, 1)`, budget 2.1. The point `(−1, 0)` costs exactly 2 and must survive, but the float rule leaves it only 0.1.

**Derived here: the joint factor.** Take any real vectors `λ_0..λ_J` on the tail rows and the functionals `l_j(x) = λ_j·r(x)` of the exact residual rows `r`. Write `l_j = (W^{−1/2} λ_j)·(W^{1/2} r)`. Then

```text
Σ_j l_j(x)²  <=  Λ · Σ_k w_k r_k(x)²,        Λ >= λ_max( Gram ),   Gram_ij = λ_iᵀ W⁻¹ λ_j
```

`Λ` is bounded by the largest absolute row sum of the Gram matrix (Gershgorin), with interval entries rounded outward. The vectors are the float code's projection directions `sw·Q_z` and its dual vector, scaled by `σ = sqrt(dhi)`.

**Slack.** Every lift of the case has `Σ_{k>n} w_k x_k² <= slack = U_n − Rex`, from the energy inequality and the need. So every completion with `Σ_j l_j(x)² > Λ·slack` is excluded.

**The listing.** The dual functional satisfies `|l_*(x)| >= nl/σ` on the whole box, so the projected coordinates must fit in `S = Λ·slack − (nl/σ)²`.

The code lists the integer points of the box inside that budget with outward intervals. For a coordinate not yet fixed, its largest possible contribution `Σ |γ_{z,i}|·B_i` is added to the window.

**The leaf test.** A point that the listing leaves is tested with all its exact power sums `S_k`, `k = n+1..2t−1`: it is dead when `Σ w_k x_k² > slack` on those rows. The rejection stands only when no point is left.

| Result | Meaning | Counter |
|---|---|---|
| `2` | Dual bound above slack | `lat_exact_tail` |
| `1` | No point is left | `lat_exact_confirm` |
| `0` | A point may be left | `lat_exact_refuse` |
| `−1` | A guard fired | `lat_exact_guard` |
| `−2` | Budget ran out | `lat_exact_budget` |

Only `1` and `2` reject.

- **Budget:** 4,096 coordinate attempts per call, window exits included.
- **Guards:** a guard inside the listing also ends it and is counted as a budget stop.
- **Early exclusion:** a point can be excluded by a partial sum, before all its rows are used.

On the review's example the factor is `1 + 1/√2 ≈ 1.707`, `S ≈ 1.585`, and `(−1, 0)` is left: not confirmed.

**Endpoint-first.** The endpoint-first cut uses the same float lattice record, and no certified form exists yet.

With `ENUM_Q_LAT_EXACT=1` the cut is now skipped before its window is computed. The window's casts and its signed difference have no proven finite bounds (#972, High 2). `lat_exact_ep_refuse` counts the skipped nodes.

> [!IMPORTANT]
> Points for the reviewer: (1) the Gram matrix uses the same lowered weights `w_k = −khi_k` as the slack inequality, which stays valid because lowering a weight lowers the left side; (2) the dual vector is one of the vectors of the Gram matrix, so its row and column are in every row sum; (3) the listing window uses `sqrt(S_rem)` rounded up.

## Toeplitz product (`ENUM_Q_TZP_EXACT`)

**Proven by the review** (the product structure) and **derived here** (the certified form).

For a positive measure of `Ns` unit atoms with moments `c_d = S_d/L^d`, `det T_{Ns−1} = Π_{j<Ns} β_j`, where `β_j` is the least value of `vᵀ T_j v` over monic `v`, and `β_j` does not increase with `j`. So for any monic trial vectors `v_j`:

```text
log det T_{Ns−1}  <=  log Ns + Σ_{j=1..J} log U_j + (Ns − 1 − J)·log U_J,      U_j = v_jᵀ T_j v_j
```

The trial vectors are the float Levinson polynomials rounded to integers over `2^sh`. Each `U_j` is then evaluated exactly as a 448-bit integer form, the same arithmetic as `ENUM_Q_TZ_EXACT`. A bad float step only ends the sum early.

Two forms bound `log D` for a case with half charges:

- **Split:** `log Δ + dl·log(q0/L) + ia·log(q4/L)`, with the product bound for `log Δ`.
- **Joint:** add one atom at `−1` (`dl`) and one at `+1` (`ia`). The Vandermonde product gives `det T′ = Δ·(U/L)^{2dl}·(V/L)^{2ia}·4^{dl·ia}`, so `log D = ½(log Δ + log det T′) − dl·ia·log 2`. Both determinants get the product bound.

**Premise to review:** `Δ = det T_{N−1}` for a genuine lift equals `Π_{i<j} |z_i − z_j|²`, the quantity in the need inequality. The joint identity is new in this note.

## Moment search (`ENUM_Q_AM_EXACT`), version 1

The float moment search in `astra_dfs` has no certified form here. Version 1 is a fail-open wrapper: when the search says "branch infeasible", the rejection stands only if the certified energy and Toeplitz bounds prove the same case dead at that level.

So this switch does not certify the moment search. In effect it turns that cut off, except where another certified bound already proves the case. A certified moment search is an open item.

Since #972 the switch is on whenever any of the four is, so the float moment search never rejects alone under the set. Before, it did with `TZP_EXACT` or `EN_EXACT` alone, and it defaults on from `L = 7`.

## Integer limits in `rec`

These were unproved for every command-line input (#950, item 4). The fix is in the default path, because the old code was undefined there.

- **Range conversions:** `rec_ll(x, side)` equals the cast for `|x| < 2⁶²`. Outside, it saturates at `±2⁶²`. A NaN takes the side that cuts nothing.
- **Range top:** a prefix cap `E_n <= ehi[n]` with `0 < ehi[n] < 2⁶² − 1` is applied first. If the top is still not below `2⁶²`, or is a NaN, the range cannot be listed. The run stops with exit code 3 and writes no result row.
- **Forced alternating sum:** uses checked 64-bit `long long` arithmetic, including the final negation for even `t`. On overflow the whole range is kept.
- **Loop increments:** after the checks `Emax < 2⁶²`, and the range is only narrowed afterwards. So `Emax + 1`, `E++` and the cut counts of one range cannot overflow. This does not bound a cumulative counter such as `ck_range_cut` over many calls.

`rec_sat_hits` counts saturations and is printed only when nonzero. Since #972 the pipeline keeps a positive count on ordinary runs too.

**A stop with exit code 3 is an incomplete run.** `enum_q` flushes its output before it stops, so partial output can exist. Both pipeline callers in `q_search.py` raise `EnumError` on a nonzero exit code before they accept any result.

**Completed work.** Where `main` converted a NaN or a value outside the 64-bit range, the C standard left the result undefined. This change does not show that no completed row met such a conversion, so reuse of those rows needs its own review.

**Cache.** `ENUM_Q_VERSION` stays 7 and the ordinary cache key is unchanged. So a cache hit returns the old binary's answer and cannot check the new binary.

> [!WARNING]
> This part is not behind a switch. It is not identical to `main` in one case (#972, finding 5): a range top in `[2⁶², 2⁶³)` that no prefix cap brings below `2⁶²`. `main` converted it and went on; this code stops with exit code 3. With a cap below `2⁶² − 1`, both give `Emax = ehi[n]`. No grid cell is known to reach that top. For ordinary finite inputs inside these limits the values are the same. The old out-of-range sentinel casts (`1e150`, `1e300`) were undefined, so there is no portable old answer to keep for them. Identical output against `main` on cells is shown below only outside the test harness.

## Counters

Printed on stderr only when the switch is on. All are integers and are in `_RESEARCH_COUNTER_RE`.

Every family has `calls`, `confirm`, `refuse` and `guard`. The extra counters are:

- **`en_exact_*`:** `pt_calls`, `pt_confirm`, `rng_calls`, `rng_confirm`, `tail_calls`, `tail_confirm` (point test, range cut, tail penalty), and `phi3_off` (E_1 slices where the `Φ₃` forcing test was not run).
- **`tzp_exact_*`:** `energy`, `split`, `joint` (which bound proved the case).
- **`lat_exact_*`:** `budget`, `tail`, `ep_refuse` (nodes where endpoint-first was skipped), `gram_max_ppm`.
- **`am_exact_*`:** none.

`refuse` means the check ran and did not prove the case. `guard` means it could not run: an overflow, a bad interval or an unsupported size. Both keep the node.

`lat_exact_gram_max_ppm` is the largest joint factor times 10⁶ and is merged by maximum.

## Also in this change: `ENUM_Q_TZ_EXACT` wording

This is the condition of #950 on #906. No code of that switch changed.

- **Description:** `ENUM_Q_TZ_EXACT` certifies one decision, the direct power-sum infeasibility test in `vb_levinson`.
- **Comment:** the `vb_levinson` comment no longer calls the float threshold "rigorous".
- **Design note:** [elbowroom_A6_tz_exact_design.md](elbowroom_A6_tz_exact_design.md) no longer assumes a margin that the float proposal cannot guarantee.

## What was run

**Computer-assisted, synthetic only.** `analysis/test_a6_fix_first.py`: 22 tests, about 7 s on the laptop. Two of them run `enum_q` briefly on one slice each (`B1 7 2 26 2`, `A0 7 3 23 2`); none runs a whole grid cell.

- **Exact:** the integer and fraction checks.
- **60 digits:** the transcendental references.
- **Sampled:** the lattice comparison looks at most 49 points per trial, not every point.
- **Build:** the driver is compiled at `-O0`.

| Group | Compared | Result |
|---|---|---|
| Enclosures | 21 constants | all inside |
| Bank | `M = 34` | all inside |
| Energy | 28 bounds | all above |
| Case dead | 328 decisions | 111 claims, exact |
| Slack | 164 values | all exact |
| Ranges | 113 claims | every member exact |
| Tail | rows, penalty | all below |
| Lattice | 24 decisions | 17 confirmed, 7 kept |
| Toeplitz | 23 bounds | all above |

- **Enclosures:** π, ln 2, 9 logarithms and 10 cosines against 60 digits.
- **Bank:** `34·log 34` for the review's input, every `κ_k` and the 4 constants.
- **Energy:** 7 prefixes with 4 cases each, the review's large input among them, and the `2⁻⁷⁰` offset.
- **Ranges:** 98 half-lines and 15 whole ranges; every member is tested exactly.
- **Tail:** the rows against Newton's identities, the penalty against the exact least-squares minimum.
- **Lattice:** the review's counterexample, one more hand example, and decisions on real rows.
- **Toeplitz:** 11 levels and 12 case bounds on a real lift (`t = 6`, `L = 2`).

**Mutation check.** Twelve single defects were planted in a scratch copy of `enum_q.c`, and the tests failed on all twelve. One was missed at first and a test was added for it.

Examples of the defects: no joint factor, the box term dropped, the wrong sign of the offset at `−1`, the range side condition dropped.

For the #972 changes, seven more defects were planted for the first commit, and each made a test fail. That script was not kept.

**Mutation check on the final code.** All twelve first defects were planted again, with seventeen for the #972 changes: 12 of 12 and 17 of 17 made a test fail. The unchanged source passed.

One of the seventeen was missed at first: a NaN range top accepted under a prefix cap. A test was added for it.

- **Switches:** the set not turned on; the direct guard or the moment check left off; endpoint-first not skipped; the `Φ₃` forcing left on.
- **Proofs:** the float Toeplitz part accepted again; the float moment search accepted alone; a lost mask bit never given back (energy and Toeplitz); the direct guard confirming a non-negative form.
- **Range:** no prefix cap before the top check; the cap off by one; a NaN top accepted; the cap's own limit not checked.
- **Gates:** the platform gate removed; S-mode not refused; the saturation count dropped on ordinary runs.

**Not run.** No run over grid cells counts for this note.

- **Off against `main`:** not shown through the test harness. Earlier laptop runs with a private script, before the tail, lattice, moment and integer-limit parts existed, gave identical output on 7 small cells. They broke `DASHBOARD-TESTS` and count for nothing.
- **On against off:** not measured through the harness. The same private runs saw every energy proposal confirmed and about 4× run time on one cell. They also count for nothing.
- **Proposed run:** see the pull request.

## Changes after ASTRA's review (#972)

[ASTRA's review (#972)](https://github.com/d-day/pisot-search/pull/972) approved the four checks for research with conditions and rejected proof use at `t = 14`. It found no lost candidate. These changes answer its conditions.

| Item | Change | Test |
|---|---|---|
| High 1 | One switch turns on all | `j_one_switch` |
| High 1 | Each mask bit proven | `j_mask_bits` |
| High 1 | Moment search proven | `j_moment_search` |
| High 1 | Direct test, then moment search | `j_direct_check` |
| High 2 | Endpoint-first skipped | `j_one_switch` |
| High 3 | No float Toeplitz part | `j_mask_bits` |
| High 3 | `Φ₃` forcing off | `j_one_switch` |
| Finding 4 | Platform check | `k_start_up` |
| Finding 5 | Cap before top check | `h_range` |
| Finding 5 | Keep `rec_sat_hits` | `i_research` |

- **One switch turns on all:** any of the four names turns on all four and `ENUM_Q_TZ_EXACT`.
- **Each mask bit proven:** a lost A1/B0 bit or a plain-mode case comes back unless its own case is proven dead.
- **No float Toeplitz part:** the product tests no longer accept a float Toeplitz rejection beside the energy check.
- **Cap before top check:** the prefix cap comes before the `2⁶²` check on the range top.
- **Keep `rec_sat_hits`:** a positive count stays on ordinary runs.

- **Forcing test.** The `Φ₃` test (`phi3_forces_q1_zero`) is a float decision outside A.6 that can fix `E_t` on a whole `E_1` slice. No certified form exists, so the set turns it off. The endpoint-dual cut itself is not changed.
- **Platform.** `a6x_init` now needs `CPC_FP_OK`: x86-64 GCC 13 or newer, binary64 doubles evaluated as doubles, and the 64-bit x87 `long double`. Elsewhere the switches stop the run with exit code 2.
- **Wording.** The threshold, the listing budget, the range contract, the 64-bit forced sum and the test scope above are corrected. So is [elbowroom_A6_tz_exact_design.md](elbowroom_A6_tz_exact_design.md) on the margin.
- **Sequence test.** `j_direct_check` runs the order of the search on one node: the float direct test proposes, the exact guard keeps, and the moment search that follows is kept too.
- **Not covered.** [What the switches do not cover](#what-the-switches-do-not-cover) lists the other float decisions and what each needs.

**Checked, outside the test harness.** These runs break `DASHBOARD-TESTS` and count for nothing as measurements. They were made for the first #972 commit (`fdaef447`) and were not repeated after it.

- **Builds:** local `gcc 13.3` at `-O1` to `-O3 -march=native`, no warnings.
- **Switch off:** unset, empty, `0`, `2` or `yes` gave byte-identical output to `main` on 9 small inputs, 153 pairs, at `-O2`.
- **Switch on:** 7 of those inputs gave the same solutions as `main`. Node counts rose up to 2.6×, and run time rose a lot on the `B1` inputs.

## What the switches do not cover

The set re-checks four families of float rejections and nothing else.

> [!WARNING]
> A run with the set on is not a certified run. Every other float decision in `enum_q.c` rejects as before.

The tables list those other decisions (#972, "Other conditions for proof use"). The "Needs" column is the author's proposal, not a reviewed result.

- **Own review:** a proof of the error bound of the float test as it stands.
- **Keep path:** an exact or outward-rounded second decision that keeps the case when undecided.

### Other cuts

These are the cuts outside A.6.

| Decision | Reviewed as | Needs |
|---|---|---|
| Cube-pair cuts | `CUBE_PAIR_A_astra.md` | Own review |
| Endpoint-dual cut | `A.3` | Own review |
| `Φ₃` forcing | `A.7` | Keep path |
| Endpoint-first cut | `A.11` | Keep path |
| Moment search | `A.8` | Keep path |

- **Cube-pair:** the `A1B0` cut has an error budget and ASTRA's review. The plain cut is still listed for review in `docs/FABLE_REVIEW.md`.
- **Endpoint-dual:** `A.3` measured the rounding error far below the margin. That is measured, not proved.
- **`Φ₃` forcing:** off under the set. Without the set it is a float test, also with `ENUM_Q_ENDPOINT_DUAL=1`.
- **Endpoint-first:** skipped under the set. Its margins are measured, not proved.
- **Moment search:** under the set only the fail-open wrapper acts. A certified search is open.

### Ranges

These tests narrow the range of `E_n` or drop one candidate.

| Decision | Reviewed as | Needs |
|---|---|---|
| Slice tests | `A.14` | Keep path |
| Interlacing range | `A.14` | Keep path |
| Endpoint maxima | `A.14` | Own review |
| Shifted coefficients | `A.14` | Own review |
| Whole-polynomial bound | `A.14` | Own review |

- **Slice tests:** `F0 > 0`, the endpoint floors from `F0` and the least `E_1`. The exact integer `f0num` is at hand, so an exact test is cheap.
- **Interlacing range:** the range of `E_n` from the float roots of the level before, with the Newton and Maclaurin caps and a `1e-7` allowance.
- **Endpoint maxima:** `Q0_max` and `Q4_max` against the floors, and the cap on `W(4)`, with a `1e-12` allowance.
- **Shifted coefficients:** the magnitude and tail bounds in `u = 2 − y`, and the variance test at level 2.
- **Whole-polynomial bound:** `calc_whole_lb` and `mode_whole_lb` below the leaf, with a relative margin of `1e-9`.

`A.14` found no gap in the mathematics of these. It left the double-precision guards as measured, not proved. The guard band is an open item in [ASTRA_REVIEW_QUEUE.md](../ASTRA_REVIEW_QUEUE.md).

### Roots, leaves and S-mode

These decide at the leaf, or belong to the factored search.

| Decision | Reviewed as | Needs |
|---|---|---|
| Leaf sign alternation | `A.14` | Keep path |
| Leaf bound | `A.12` | Has a keep path |
| Leaf-factor rejection | `A.15` | Has a keep path |
| S-mode | none | Own review |

- **Leaf sign alternation:** decided from float values with a `1e-13` guard. ASTRA proposes exact root isolation when the sign is uncertain.
- **Leaf bound:** a float rejection at the leaf is decided again with the certified discriminant bound of `A.12`.
- **Leaf-factor rejection:** `ENUM_Q_LF_EXACT=1` (#951) confirms it exactly. That switch is off by default and is not part of this set.
- **S-mode:** the set refuses it. The factored search needs a review of its own.

## Open gaps

These are known and not solved by this change.

- **Moment search:** no certified form; `ENUM_Q_AM_EXACT` only fails open.
- **Endpoint-first cut:** no certified form; skipped under `ENUM_Q_LAT_EXACT`.
- **`Φ₃` forcing test:** no certified form; off under the set.
- **Other float decisions:** not covered by any of these switches. See [What the switches do not cover](#what-the-switches-do-not-cover).
- **Default path against `main`:** needs a comparison of both binaries on fresh inputs through the dashboard before parity is relied on. The run must not reuse cached results: a cache hit cannot check the new binary.
- **Review's Toeplitz stress input** (`α₀ = √0.998999, …`): its moments are not rational, so it is not in the tests.
- **Cost:** not measured through the harness. The lattice listing is capped at 4,096 coordinate attempts per call.
- **Sizes:** `n <= 31`, `t <= 30`, at most 8 unknown coefficients, bank size `3 <= M <= 500`. Outside these the check does not run and the node is kept.
- **Review:** this note and the code need ASTRA before any proof use.
