# Independent ASTRA review of `#906`

> [!NOTE]
> **TL;DR** Approve with conditions for off-by-default research.\
> The integer test can safely confirm a rejection on the current call paths.\
> Correct the merged mode flag and close the test gaps below.\
> Keep proof use off.

I compared `af05c06` with `a3a5f46` on `review-906`.\
I derived the certificate in the [progress log](A6_tz_exact_astra.progress.md) before reading the [design](elbowroom_A6_tz_exact_design.md).

Line numbers refer to `af05c06`.\
Bare C references mean [`enum_q.c`](../../muse-resume/pipeline/enum_q.c).

**Proven** means a deduction with stated premises.\
**Computer-assisted** means a finite check against exact values or program behaviour.\
**Measured** means an observation on particular runs.

## 1. What a negative result proves

**Proven.** A prefix gives the first coefficients of a possible polynomial. Its lift replaces each root in the interval from zero to four by two unit-circle roots, counting multiplicity.

Write $Q(y)=\sum_{h=0}^t(-1)^h E_h y^{t-h}$ with $E_0=L>0$. Substitution gives

$$
H(z)=z^t Q(2+z+z^{-1})=\sum_{h=0}^t(-1)^h E_h z^h(1+z)^{2(t-h)}.
$$

A root $y$ gives $z^2+(2-y)z+1=0$. For $0\le y\le4$ both roots have modulus one. The real coefficients pair conjugates, so the sums $c_m=\sum_j z_j^m$ over these $2t$ roots satisfy $c_{-m}=c_m$ and $c_0=2t$. The Toeplitz matrix has entries constant along each diagonal. For real $v$ indexed from zero through $n$,

$$
v^T T_n v=\sum_{i,k=0}^n v_i v_k c_{|i-k|}
=\sum_j\left|\sum_{i=0}^n v_i z_j^i\right|^2\ge0 .
$$

This is positive semidefiniteness. Multiplication by $L^n$ clears every denominator without changing sign. A single integer vector giving $F<0$ excludes every completion. Equality gives no exclusion, even for a singular matrix.

This argument assumes the project's reduction to such a $Q$ ([earlier review](elbowroom_A6_astra_review.md), lines 31 and 68).\
It applies to both traces, A and B, either $\delta$, and each side of `A1B0`.

The factors $z-1$ in A and $(1+z)^\delta$ are external to $H$.\
They contribute no moments here.\
In S-mode the same argument applies to the remaining polynomial (C lines 923–931, 3067–3075, 3883–3891).

## 2. Exact arithmetic

**Proven for the stated inputs and defined C execution.** The only role of floating point in the certificate is to suggest an integer vector.\
The checks assume ordinary GCC semantics, 64-bit `long long` and the project's floating-point flags.

### Recovering the moments

The lift has matching high and low coefficients.\
The coefficient at distance $m$ from either end and the scaled Newton sums of $H/L$ are

$$
A_m=\sum_{h=0}^m(-1)^h E_h {2(t-h)\choose m-h},
\qquad S_0=2t,
$$

$$
S_m=L^m c_m=-m A_m L^{m-1}-\sum_{i=1}^{m-1} A_i L^{i-1}S_{m-i}.
$$

The input limits are $1\le t\le30$ and $1\le L\le100000$ (3435–3445). Pascal's table through row 63 fits signed 128 bits (3595–3602). The power table multiplies integers only when the floating estimate is below $10^{34}$ (3644–3648), far below $2^{127}$. Borderline rounding can affect availability, never the value of a retained power. Zero propagates.

The prefix is written at 3606, 3824 and 2917.\
Lines 1100–1120 check each multiply, add, subtract and final negation with overflow builtins.\
The initial doubling is bounded.

A failed check discards the result.\
Lines 1128–1131 also check the leading coefficient and compare every positive-index coefficient and sum with stored data.\
The form uses the recomputed sums.

### Forming and comparing integers

The candidate is the shifted previous polynomial minus its reversal times the reflection coefficient (1169–1173).\
Its entries through index $n$ are initialized, including the leading one.

Lines 1132–1145 reject nonfinite or zero scale before `ilogbl`.\
Capping the shift at 58 gives magnitude below $2^{59}$ before rounding.\
The explicit strict $2^{60}$ check precedes conversion, and the integer helper checks again, including the all-zero case.

Grouping equal lags gives exactly the computation at 1077–1095,

$$
q_0=\sum_i v_i^2,\quad q_d=2\sum_{i=0}^{n-d} v_i v_{i+d}\ (d>0),\quad
F=\sum_{d=0}^n q_d S_d L^{n-d}.
$$

Every partial dot product has at most 32 terms of magnitude below $2^{120}$. Doubling leaves magnitude below $2^{126}$. Unsigned negation at 1073 handles even $-2^{127}$. Opposite signs select the negative accumulator. Each magnitude is below $2^{381}$ and either total is below $2^{386}$.

At 1046–1072 let $B=2^{64}$. A limb is one base-$B$ digit. Each inner multiply plus digit and carry is at most $(B-1)^2+2(B-1)=B^2-1$. The row's terminal carry goes into a fresh digit. The two passes produce four then six digits. Addition into seven digits needs at most $2B-1$ per step. The bound above rules out a lost final carry. Highest differing digit decides, and equal totals keep the node.

## 3. What happens after a keep

**Proven by control flow.** A failed proposal cannot revive stale Levinson data in its descendants.

- **Reset.** `vb_set_moment` clears `tz_ok_[n]` at 1025 before calls at 3075, 3100, 3156 and 3891.
- **Return.** Guards, mismatch, invalid vector and nonnegative form return zero before any success update (1128–1149, 1173–1185).
- **Descend.** The next step checks its parent before reading the polynomial (1156). Each descendant starts cleared. Unavailable moments also clear the flag (3166, 3952).
- **Consume.** The normal, combined and ASTRA product calls check validity (3101, 3157, 1540–1584). S-mode has no product call here.

Other cuts may still reject independently.\
A mismatch does not invalidate `vb_ok_`, so this is a guarantee about Levinson state only.

## 4. Switch off

**Proven at source level for defined executions.** Only `strcmp` equality with `"1"` enables the change (3495–3496).\
Otherwise the old rejection returns immediately (1167–1168) and no new fields print (3998–3999).

**Measured.** The unit file compares settings of one new build (310–325).\
I did not run an independent parent binary comparison.\
The design's parent comparison remains the author's evidence.

## 5. Pipeline and reporting

**Computer-assisted.** The proof worker refused only raw `1` among `1`, ` 1`, `1 `, `01`, `0` and empty.\
The test worker accepted all six in a direct call to `check_research_env`.

[`q_search.py`](../../muse-resume/pipeline/q_search.py) lines 56–87 register exact activation.\
[`worker.py`](../../muse-resume/pipeline/worker.py) lines 322–358 and 792–798 enforce refusal before dispatch.\
The checkpoint fingerprint includes the setting at `q_search.py:612`.

All seven fields parse at lines 97–109.\
The research row keeps them at 123–128.

**Medium · merged mode is wrong.** I fed two identical records with `tz_exact=1 tz_exact_calls=3` to both mergers.\
Both returned mode `2` and calls `6`.\
A reader checking for mode `1` could misclassify a split run.

Add `tz_exact` to both `RESEARCH_MAX_COUNTERS` (`q_search.py:177–203`) and `COUNTER_MAX_KEYS` ([`piece_store.py`](../../cluster/piece_store.py), 81–82, 413–420).\
Test that mode stays one while the six event counts sum.

## 6. Test sensitivity and conditions

**Computer-assisted.** [`test_tz_exact.py`](../../analysis/test_tz_exact.py) expands the lift independently, uses rational Newton sums and checks a full double sum against the C lag calculation (117–144, 218–276).\
Both signs must occur.

A reversed sign fails those checks.\
Accepting equality fails the level-one case (286).\
Ignoring stored corruption fails line 301.\
Accepting every proposal fails the injected disagreement (328–341).

**Measured.** `timeout 10s python3 -B -m unittest analysis.test_tz_exact -v` exited `124` after seven passes.\
Running `analysis.test_tz_exact.TzExact.test_e_wrong_float_rejections_are_refused` alone under the same cap passed in 7.437 seconds.

The injected run recovered five nodes and confirmed 7,634 proposals.\
The reference visited 81,872 nodes and the perturbed float-only build visited 81,867.\
This demonstrates recovery from the injection, without establishing the definiteness of every recovered prefix.

### Gaps to close

These cases would distinguish specific regressions that the current assertions can miss.

- **Medium · arithmetic overflow.** The large case at 298 and 306 hits the missing-power guard first inside the decision.\
  Use `t=n=3`, `L=1`, `E=(1,10^15,0,0)` and a nonzero vector.\
  The third Newton sum overflows with all powers available. Require one guard and no confirmation.
- **Medium · stale state.** The injected test compares aggregate output. A stale flag may leave those counts unchanged if the later product gate never binds.\
  Seed a valid sibling, force a keep, assert the flag clears, then step a child and check no new proposal or product use.
- **Low · ambiguous sign assertion.** Lines 295 and 307 allow either result for `E=(1,21,190)`.\
  The sums are $(10,11,-13)$ and the vector $(1,-2,1)$ gives $60-88-26=-54$.\
  Require confirmation and use a separate constant vector for a nonnegative trial on that infeasible prefix.
- **Low · helper range.** The guard at 1128 admits `t=2,n=3`, which reaches row `-2` at 1106.\
  Current recursion stops at `k==t` (2657–2664). Add `n > t` before recomputation and test the wrapper directly, bypassing the driver's precomputation at line 70.
- **Low · comparison coverage.** A shared regression in both new-build settings escapes lines 310–325.\
  Compare a pinned parent in the harness and add raw `1 ` and `01` to the C settings test. Include trace −1 and S-mode, absent from the listed cells.

## 7. Limits on proof use

**High · pre-existing risks.** This review does not clear the full search for proof use.\
Two separate paths still need justification.

- **Before the certificate.** `vb_prepare` can do signed arithmetic before the size check (995–1013).\
  With `t=30,L=100000,n=6` and zero earlier positive-index coefficients, the first product for the sum exceeds signed 128 bits.\
  This synthetic state is not known to reach that line in a search. A later recomputation cannot repair undefined behaviour. Use the checked preparation path or prove bounds first.
- **After ordinary float acceptance.** A small error in a positive `om` may depress `vb_sD_`, `vb_s0_` or `vb_s4_` enough to cross a product threshold (1182–1185, 1223–1229, 3157–3159).\
  Bound the logs outward or disable these product decisions pending certification. The enabled recheck never sees such a proposal.

**Low · wording.** C lines 1161–1165 still call the old threshold rigorous.\
The [design](elbowroom_A6_tz_exact_design.md) at lines 49 and 61 also overstates what follows from the float proposal.

A rounded proposal may correspond to a nonnegative exact form.\
State any margin conditional on exact hypotheses, and restrict the harmless-keep claim to this individual rejection.\
Line 84 should allow for library calls such as `ilogbl` and `ldexpl`.

## Node proposals

**Exploratory only.** I ran no node commands or jobs.\
The parent session should obtain live placement, an estimate including startup, cost and approval before any run.

1. **Start with `A11.0.8`.** Compare the parent, reviewed build off and reviewed build on with the same compiler, machine and inputs.\
   [`reference_cells.json`](../../analysis/reference_cells.json) records 361 seconds for one historical pass. Three comparable serial passes would take about 18 minutes before overhead. This is a rough estimate.
2. **Then consider deep prefixes.** Separately price bounded, noncached `t=13..17` slices across both traces and combined modes.\
   The six reference entries all have `t=11`. They cannot establish behaviour at those depths.

Use the dashboard harness with cell feed, separate checkpoints and saved partial results.\
Compare solution sets, nodes, per-piece reasons, confirmed rejections and core-seconds.\
Require calls to equal confirmations plus keeps, and confirmations to equal `vb_infeasible`.

Stop on a solution difference, unexplained off-tree difference, mismatch, broken accounting or budget limit.\
Preserve both sides and inspect any keeps.\
No partial run contributes to proof.

I did not run full CI, repeat the author's mutation experiments, measure production overhead, or verify a real deep-cell disagreement.
