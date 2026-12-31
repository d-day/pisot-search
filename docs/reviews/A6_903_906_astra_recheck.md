# A.6 independent ASTRA re-check of #903 and #906

> [!IMPORTANT]
> **TL;DR** **Approve #903** for the two specific defects in findings 4 and 5.\
> **Approve #906 with conditions** for research with the switch off by default.\
> Keep A.6 uncertified. A second floating-point moment test and the product bounds can still reject without this certificate.

I compared the [original findings](A6_astra_review.md) with [main at `8cbd8d71`](https://github.com/d-day/pisot-search/blob/8cbd8d7163c4471ad84c89fd4a2714926d532c24/muse-resume/pipeline/enum_q.c).\
Each section cites `enum_q.c` at the linked PR head unless it names another file.

## #903 · Approve the two guards

The build now refuses a 53-bit `long double`.\
The moment calculation can decline a prefix safely when the integers would be too large.

### Finding 4 · Precision

**Verified in [`546718b7`](https://github.com/d-day/pisot-search/blob/546718b706ac9d400eb4eaa2ce0e68c8f337bda3/muse-resume/pipeline/enum_q.c#L76).** Lines 76–82 protect both the slow numerator allowance at 1712–1713 and the denominator allowance at 2028–2031.\
Both assume at least 64 bits of precision.

**Limit.** The type width alone cannot guarantee the active x87 precision or rounding mode.\
Lines 641–677 check those for the cube-pair cut only.

The build rules reject `-mpc64` (`cluster/enum_q_flags.py:70–72`).\
Assume the approved compiler flags, ordinary binary arithmetic, full precision and rounding to nearest.

The fast denominator repeats the small constant in double precision at 2020, but also adds the larger pad at 2021 and shrinks the result at 2023.\
Finding 3 still needs an error bound through the entire calculation.

### Finding 5 · Integer preparation

**Proven for the call sites.** Lines 1006–1037 test both estimates before integer products.\
Every subsequent product, signed sum, difference and negation in preparation uses an overflow check.

The alternate path at 956–994 checks as it goes.\
Its overflow handler at 951–955 also switches off the cube-pair cut for the slice.

The raw operations in `vb_set_moment` (1040–1047) are covered. Preparation checks the slope, its product with the absolute cap and both endpoints of each affine expression. Every intermediate coefficient choice lies between those endpoints.

The root uses `E1` itself. Deeper calls start with positive `Emin` and cap `Emax` (2580–2609). Subsequent restrictions only shrink the interval, including resume and sampling (2644–2776).

**What zero means.** Neither caller rejects because preparation returned zero.\
Other independent tests still apply.

- **Root** (3770–3778, 3839–3842) clears moment and Toeplitz validity, with tail validity already clear. The failure branch also clears `cpp_on` and `cpa_on`.
- **Recursion** (2608–2611, 2739–2742, 2956–2958, 3055) skips the moment interval and tail setup, clears all three validity flags before descending and carries probe masks forward. Both preparation paths require a valid parent.

**Exclusions on 80-bit nodes.** I agree for defined search executions under the same floating-point assumptions.\
The estimates retain their order and thresholds.

All search coefficients entering the estimates are nonnegative. Thus the absolute sums bound both endpoints and partial sums. Even a factor of two in the $10^{36}$ estimate would leave ample room below $2^{127}$.

Reordering the three factors is exact when they fit. Because the final power is at least one, the new first product cannot exceed the triple product in magnitude. The old undefined cases have no reference answer to preserve.

### Other integer operations

The following checks separate bounded products from remaining assumptions.\
No claim here covers arbitrary malformed state.

- **Tail** (1629–1640, 1655–1679). Absolute sums guard the unchecked products. Even the partial product before a zero `HZ_` factor is below $60\cdot 2\cdot10^{34}$ by 3531–3535. At most 59 corrections of size about $10^{35}$ fit with the initial $10^{36}$ term.
- **Endpoint** (1700–1704, 2864–2867). Twice at most 31 prepared coefficients of size about $10^{30}$ plus 64-bit offsets fits signed 128 bits.
- **Shifted coefficients** (2683–2689, 2901, 2922). The finite check below bounds even the sum of absolute terms.
- **Leaf division** (2409–2433, 3494–3508). The finite check assumes the eleven intended integer divisors were built correctly.
- **Outside the fix** (2583–2596, 2619, 2626, 2662, 2775). Range conversions, the forced alternating sum and loop increments still require representable 64-bit values. I have no reachable overflow example for these sites.

**Computer-assisted.** I used Python integers for every $1\le n\le t\le30$. Take $B_0=100000$, $B_1=12000000$ from 3323–3328 and 3705–3713, and $B_i=2^{63}$ thereafter.

The largest bound below occurs at $(t,n)=(30,25)$. Replacing 4 by 2 only decreases it.

$$
\sum_{i=0}^n {t-i\choose n-i}4^{n-i} B_i
< 8.03\cdot10^{37}<2^{127}.
$$

For each listed divisor I propagated coefficient vectors through monic division of $Q$ and $Q'$. For each product and updated remainder with vector $a$, I evaluated $\sum_i |a_i|B_i$. The largest bound was below $1.41\cdot10^{36}$.

## #906 · Approve with conditions

The exact check is sound for the direct rejection in [`45fbcaa1`](https://github.com/d-day/pisot-search/blob/45fbcaa1c20679f9168793042ff213cba396604f/muse-resume/pipeline/enum_q.c#L1028).\
Limit the claim to `vb_levinson` and keep proof use off.

### High · Two other decisions remain outside the check

The switch cannot certify every floating-point Toeplitz rejection in the program.\
Both paths below can eliminate candidates.

- **Separate moment test.** `astra_dfs` narrows the allowed interval at 1427–1435 and skips candidates at 1466–1471, before its own small-pivot fallback. Exhausting the alternatives can return failure at 1487.
- **Product bounds.** Lines 1184–1187 accumulate floating logarithms. Lines 1225–1232 combine them with tail estimates. Their consumers at 1273–1285, 1343–1347 and 1546–1586 can reject without a negative form.

The separate test starts with `M_tilde` and uses endpoint-adjusted moments (1497–1516, 1532–1539).\
Its matrix differs from the one proved below.

It defaults on for `L >= 7` (175, 3538–3540) and can run after a keep even with `tz_ok_[n]` clear (3102–3108, 3158–3165).\
I found no false rejection here.

**Conditions.** Scope the switch description at 29–31 to direct power-sum infeasibility.\
Before proof use, bound or independently recheck the other decisions, or leave them disabled.

Also address the earlier unchecked preparation at 995–1014, for example with #903.\
A later exact check cannot undo prior signed overflow.

### Proven · Why the integer matrix is correct

The lift replaces each root in $[0,4]$ by a conjugate pair on the unit circle, counting multiplicity.\
Use only the polynomial being enumerated, including the remaining polynomial in S-mode (3547–3551, 3837–3839).

With $E_0=L>0$, the lift and its coefficient at distance $m$ from either end are

$$
H(z)=\sum_{h=0}^t(-1)^h E_h z^h(1+z)^{2(t-h)},
$$

$$
A_m=\sum_{h=0}^m(-1)^h E_h {2(t-h)\choose m-h}.
$$

The external endpoint factors do not contribute. Write $c_d=\sum_j z_j^d$ over the $2t$ roots of $H$. Newton's identities for $H/L$ give $S_m=L^m c_m$ with $S_0=2t$ and

$$
S_m=-mA_mL^{m-1}-\sum_{i=1}^{m-1}A_i L^{i-1}S_{m-i}.
$$

Conjugation gives $c_{-d}=c_d$. The Toeplitz matrix $T_n$ has constant diagonals with entries $c_{|i-j|}$. Multiplying by $L^n$ gives integer entries $S_d L^{n-d}$ for $d=|i-j|$. For any integer vector $v$,

$$
F=L^n v^T T_n v=L^n\sum_j\left|\sum_{i=0}^n v_i z_j^i\right|^2\ge0.
$$

Thus a strictly negative value excludes every completion. Equality gives no rejection. The accuracy of the floating polynomial used to suggest $v$ affects only the chance of finding a witness.

### Proven · Arithmetic through degree 30

Assume defined C execution, GCC overflow builtins and 64-bit `unsigned long long`.\
The sums may exceed signed 128 bits, in which case the check declines to decide.

- **Inputs** (3437–3441, 3597–3608, 3646–3650). Pascal rows through 63 fit. The power table multiplies only below an estimated $10^{34}$ and propagates a missing power as zero.
- **Recomputation** (1099–1133). The guard requires $1\le n\le t\le30$. Every Newton step checks overflow, including negation. Missing powers and stored differences give a keep. The form uses recomputed sums.
- **Vector** (1077–1095, 1134–1151). Finite scaling and a strict range check precede conversion. Each lag sum has at most 31 products of magnitude below $2^{120}$. Doubling nonzero lags gives magnitude below $2^{126}$.
- **Accumulation** (1043–1095). Unsigned absolute value handles $-2^{127}$. Each term is below $2^{381}$, so each sign total is below $2^{386}$. Seven 64-bit words suffice.

For base $B=2^{64}$ the largest inner multiply plus word and carry is $(B-1)^2+2(B-1)=B^2-1$. Each row ends in a fresh word.

Adding each six-word product needs at most $2B-1$ per position. No final carry is lost. Comparing from the highest word gives the exact sign.

### Verified · Routing and default behaviour

The direct test at 1169–1177 runs before the small-pivot fallback.\
All four callers use it at 3077, 3102, 3158 and 3893.

`vb_set_moment` clears the current flag at 1025.\
An unconfirmed proposal returns before setting it, and children check the parent at 1158.

**Limit.** A mismatch leaves `vb_ok_` set.\
Treat any mismatch as a reason to investigate the run, since other consumers can still use stored moments.

Only raw `1` enables the check (3497–3498).\
Otherwise the old return runs and no new counters print (1170, 4001).

This preserves the decision rule for defined runs.\
The checkpoint fingerprint still changes with the binary and Python source (`q_search.py:592–612`).

The worker refuses the active switch for proof work (`q_search.py:56–87`, `worker.py:335–358,794`).\
Both mergers now take the maximum of the mode flag (`q_search.py:179–203`, `cluster/piece_store.py:81–82,419`).

**Low · Wording.** Lines 1163–1168 still call the old threshold rigorous while acknowledging its missing derivation.\
The [design](https://github.com/d-day/pisot-search/blob/45fbcaa1c20679f9168793042ff213cba396604f/docs/reviews/A6_tz_exact_design.md#L49) at 49 and 61 assumes a margin the floating proposal cannot guarantee and describes a keep too broadly.

## Verification and limits

I read both `gh pr diff` outputs and compared the C changes with `origin/main`.\
I ran the following non-grid checks from archives of the two heads.

| File | Passed | Seconds |
|---|---:|---:|
| `test_enum_q_vb_prepare.py` | 6 | 1.522 |
| `test_enum_q_build_flags.py` | 2 | 0.273 |
| `test_tz_exact.py` | 7 | 6.194 |

The build checks covered both new width tests.\
The exact checks covered groups (a), (b), (c) and (f), including overflow, both signs, invalid depth and stale state.

I left the two grid cases at `analysis/test_tz_exact.py:376–409` to the dashboard harness.\
The off comparison there uses one new build, so it cannot detect a change shared by both settings.

I did not rerun the authors' cell comparisons, run nodes or measure speed.\
The joint lattice and energy bounds in findings 2 and 3 remain open.
