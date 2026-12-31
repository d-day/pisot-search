# A.6 independent ASTRA review of `#958`

> [!CAUTION]
> **TL;DR** Approve with conditions for research.\
> Reject proof use at `t = 14`.\
> The four checks have sound mathematical cores under the assumptions below.\
> The default range guard can stop on a representable value, and other decisions can still discard a branch.

I compared [the pinned change](https://github.com/d-day/pisot-search/compare/97e7b4ac9dfa6d316a8abacbdc4a67df829bee8f...8f56c3831a5f538647ee3f0238337cf2c1341bb8) with [the original review](A6_astra_review.md) and [the re-check in `#950`](https://github.com/d-day/pisot-search/blob/9f32747e68c76d544cb771b424ef0d6b31fa1ca8/docs/reviews/A6_903_906_astra_recheck.md).

Line numbers refer to [`enum_q.c`](https://github.com/d-day/pisot-search/blob/8f56c3831a5f538647ee3f0238337cf2c1341bb8/muse-resume/pipeline/enum_q.c) at `8f56c383`.\
I found no demonstrated loss of a Pisot candidate.

## Decisions

Each verdict covers the named decision.\
A keep lets the next test run.

| Item | Verdict | Scope |
|---|---|---|
| `TZ_EXACT` | Approve | Direct test |
| `TZP_EXACT` | Approve with conditions | Product sites |
| `AM_EXACT` | Approve | Fallback only |
| `LAT_EXACT` | Approve with conditions | Joint bound |
| `EN_EXACT` | Approve with conditions | Bank and tail |
| Precision | Approve with conditions | x86-64 below |
| Range guards | Approve with conditions | Stop safely |
| Default parity | Reject | Blanket claim |

Switch names omit `ENUM_Q_`.\
All four new switches require raw `1` (5158–5168).

- **Case** means one choice of endpoints attached to the polynomial.
- **Mask** records which of `A1` and `B0` may still work.
- **Lift** means the polynomial on the circle obtained from the candidate by substitution.
- **Slack** is an upper bound on the energy still available to later moments.

## High 1 · Product and moment decisions

The two decisions in `#950` have different callers.\
Turning on the product check alone leaves an indirect way for the floating product to reject.

**Under the original premises**, the lifted roots are distinct unit atoms in conjugate pairs. Their matrix of power sums is the product of the square Vandermonde matrix and its conjugate transpose.

Its determinant is the squared absolute Vandermonde product $\Delta$. Adding the endpoint $-1$ multiplies that determinant by $|H(-1)/L|^2=(U/L)^2$.

Adding $+1$ gives $(V/L)^2$. With both, their mutual squared distance contributes four.

Thus the [design](https://github.com/d-day/pisot-search/blob/8f56c3831a5f538647ee3f0238337cf2c1341bb8/docs/reviews/A6_fix_first_design.md#L183-L206) has the right sign and factor.

$$
\log D=\tfrac12(\log\Delta+\log\det T')-\delta I\log 2.
$$

The minimum squared norm of a monic polynomial cannot increase with degree because multiplication by the variable preserves the norm. Each trial norm bounds its own minimum from above.

The last successful one also bounds every remaining minimum. This proves the repeated last term at 1751 even after an early stop.

The split form uses upper endpoint estimates and the joint form uses **whole** added atoms (1777–1786).

**Integer check** (1075–1153, 1678–1754). For at most 31 entries, the scaling gives shifts 18 through 58 and rounded magnitudes below $2^{60}$. The monic entry is checked.

Each doubled lag sum has magnitude below $2^{126}$. With two remaining factors bounded by $2^{127}$ each, each sign total is below $2^{385}$. Seven 64-bit words suffice.

Unsigned borrow rejects negative differences. One extra unit in the lower retained word covers every omitted word. Division by the enclosed positive scale and upward logarithms preserve the upper bound.

**Routing.** Lines 2025–2041, 4750–4757 and 4810–4815 recheck the combined product decisions, including each lost mask bit.\
Lines 2291–2332 independently feed floating `vb_toep_logD` into the moment search.

The float interval at 2154–2161 and skip at 2193–2198 remain.\
The wrapper at 2275–2286 sends every negative branch result through a separate proof for the same case, including early failures before recursion.

**Repair for proof use.** Pair `TZP_EXACT` with the direct `TZ_EXACT` guard and either disable the moment search or require `AM_EXACT`.\
A certified moment search is necessary only to recover rejections beyond those independent bounds.

Add tests forcing an unconfirmed failure for each mixed-mode bit and a failed direct check followed by moment search.\
The moment cut defaults on from `L = 7` (5210–5212).

## High 2 · Joint lattice bound

The new factor accounts for overlap between the projected directions and the boxed dual bound.\
On the original example the factor is $1+1/\sqrt{2}$, leaving about 1.585 for projected cost 1 at budget 2.1.

**Proof.** Drop zero weights from every vector. Let $W$ contain the remaining lowered weights and let $B$ have rows $\lambda_j^T W^{-1/2}$, including the scaled dual when present.

For residual $r$, the squared norm of $BW^{1/2}r$ is at most the largest absolute row sum of $BB^T$ times $r^TWr$.

The code includes each cross term in both affected rows (2774–2784, 2876–2899). The stored positive rounded square root is a valid choice of scale.

The code bounds its actual squared denominator from below. Subtracting the dual contribution only after applying the joint factor is valid.

**Listing** (2799–2862). The box allowance covers unknown coordinates. Positive diagonal intervals justify stopping on either side.

The recursion subtracts a lower cost from an upper budget. Equality survives. Missing later power sums remove only nonnegative costs.

Both rejection exits in `lat_prune` require confirmation (3460–3463, 3479–3481).

**Remaining risk.** Endpoint-first refuses both proposed cuts, but still computes them (4588–4638).\
The casts at 4604–4605 precede refusal, and the initial endpoints of magnitude `9e18` do not by themselves bound the signed difference at 4616.

I have no reachable overflow example.\
Correctly rounded arithmetic alone cannot justify those casts or that subtraction.

**Repair for proof use.** Bypass endpoint-first before computing its window, or prove finite representable bounds and widen the difference.\
If re-enabled for pruning, derive its own joint bound including the parity cost.

## High 3 · Energy, ranges and tails

The new checks rebuild their bounds from integer coefficients.\
A poor floating proposal can select a less useful bound.

**Energy.** The earlier sign proof permits clipping a positive upper endpoint to zero. Multiplying it by the lower squared moment gives an upper term (1337–1413).

The half charges enter the checked numerator before division.

Newton ratios for both endpoints round up, so the extra mass rounds down (1453–1498). The shared slice is valid for both mixed cases because their endpoint differences agree.

For the reviewed traces, $t\le30$, $L\le100000$ and $E_1<4tL$ put the slice numerator well inside 64 bits (5497–5519). The guarded powers stop near $10^{34}$, well below signed 128-bit capacity.

Checked Newton sums, doubled offsets and shifted endpoints decline the affected bound on overflow. This assumes the intended trace input.

For a range, the signed slope and exact numerator show that the absolute moment cannot decrease past the tested boundary. The threshold omits endpoint extras and stays fixed.

The two adjacent boundaries cover the sign change. Unknown sides are restored separately (1578–1651, 2051–2065).

I traced the root, alternative windows, point refill and both tail uses through 4351–4415, 4581, 4725–4746, 4764–4804 and 5612.

The quadratic term in the logarithm of the omitted polynomial starts at degree $2n$. Thus the folded linear rows through $2n-1$ are exact. The checked recurrence stops at the first unavailable row.

Cauchy–Schwarz permits any stored vector. Subtracting upper box errors and dividing the squared lower numerator by an upper denominator gives a lower penalty for the **same** member (2559–2715, 2951–2962).

**Repair for proof use.** Cover the product, moment and lattice consumers too.\
With `EN_EXACT` alone, 2027–2028 explicitly accepts a floating product rejection.

> [!WARNING]
> **Separate B1 exclusion.** The floating charged-bank test at 244–263 can still force `Q(1) = 0` at 5630.\
> Even `ENUM_Q_ENDPOINT_DUAL=1` allows preparation (225–229, 268–276, 5620–5630).\
> Counting only at 922 does not disable this forcing step.

Prove that implication using enclosed constants or disable the forcing path.\
Checking the alternating sum only enforces a decision already made.

## Finding 4 · Arithmetic assumptions

One step to each adjacent representable value covers a correctly rounded finite result in the same format.\
The strict decision must use the safe endpoint.

**Checked by inspection** (1211–1369, 1653–1672). The four integer chunks scale exactly. The logarithm series bounds its omitted positive factor before multiplying by the signed argument.

Machin's formula and the reduced sine and cosine series include the first omitted term. The comparisons need ordinary NaN behaviour, correct adjacent values, gradual underflow and stable precision throughout the call.

- **Supported case.** Linux x86-64 GCC with SSE2 or AVX for ordinary doubles and x87 extended precision for `long double`, with a 64-bit significand. The [GCC x86 options](https://gcc.gnu.org/onlinedocs/gcc/x86-Options.html) distinguish this from 53-bit x87 precision.
- **Evaluation.** Native `FLT_EVAL_METHOD=0` and GCC method `16` with AVX512-FP16 both leave these types at their own precision on that build. Method `16` does not turn the bounds into half precision. The macro alone cannot establish the instruction mix.
- **Flags.** [GCC's `-fno-math-errno`](https://gcc.gnu.org/onlinedocs/gcc/Optimize-Options.html#index-fno-math-errno) permits inline square root. The project’s `-O3 -fno-math-errno` is compatible with the premise here. Keep the [flag restrictions](../../cluster/enum_q_flags.sh), including no fast math, reassociation, reciprocal approximations or mixed x87/SSE evaluation.
- **Limits.** The width guard at 90–92 rejects binary64. The runtime probe catches reduced x87 precision. Neither proves library correctness. The separate cube-pair guard at 593–601 does not gate A.6.

Do not infer binary128 support from the width check.\
The tight enclosures at higher precision can exclude the short decimal comparison literals at 1664–1665 and stop the run safely.

## Finding 5 · Default range handling

The new code checks the remaining sites identified in `#950`.\
The earlier checked moment preparation and width guard remain in place.

**Medium · The design overstates equivalence** (design 208–220, C 4242–4337).\
A raw top of exactly $2^{62}$ converts legally on the old path and gives $2^{62}-1$ after subtraction.

Now `rec_top` exits with code `3` before either subtraction or intersection with a prefix cap.\
Test `h` confirms the helper behaviour.\
I have no grid example reaching that top.

For ordinary finite inputs inside the new limits, the helper conversions and successful checked sum have the old values. Saturating a cut outside the surviving positive range preserves its intersection.

The old out-of-range sentinel casts had undefined behaviour. There is no portable old answer to preserve for them.

The forced sum uses checked **64-bit** `long long`, including the final even-degree negation.\
On any overflow it leaves the range alone.\
The design says 128 bits.

The initial positive range bounds its width, the empty-window markers and the loop increment at 4522.\
This per-range argument does not bound a signed cumulative counter such as `ck_range_cut` over arbitrarily many calls.

**Disposition.** Accept a conservative stop as an incomplete run.\
The child flushes stdout, so partial output may exist.\
Both [pipeline callers](https://github.com/d-day/pisot-search/blob/8f56c3831a5f538647ee3f0238337cf2c1341bb8/muse-resume/pipeline/q_search.py#L978-L979) raise `EnumError` before accepting results (978–979 and 1303–1304).

Correct the stated range contract or apply the cap after safe wide intersection.\
Compare both binaries on fresh inputs through the dashboard before relying on parity.

Version `7` and the ordinary cache key remain unchanged (34, 836–840, 962–967, 1438–1442).\
A cache hit cannot verify the new binary.\
Review reuse explicitly if a formerly undefined conversion affected completed work.

**Observability.** `rec_sat_hits` is parsed but dropped for ordinary runs by `research_counter_fields` (139–148).\
Retain positive counts if the default comparison relies on them.

## Other conditions for proof use

Each active exclusion needs a separate argument or a path that keeps undecided cases.\
These switches cannot certify a whole run.

- **Other cuts.** Establish the applicable cube-pair and endpoint-dual guarantees separately, including the forcing step above. Check the independent whole-polynomial and leaf decisions at 4859–4939.
- **Ranges.** Cover the endpoint floors, initial mass and mean tests, later `Q0_max` and `Q4_max` comparisons, and shifted coefficient and tail bounds (4310–4327, 4437–4478, 4644–4707, 5491–5558).
- **Roots.** Bound the interlacing and sign decisions or fall back to exact root isolation when uncertain (4302–4308, 4925 onward).
- **S-mode.** The new switches stop active S-mode with code `2` at 5483–5487. Exclude it from this claim or supply a separate review of the factored search.

## Wording and evidence

The narrower `#906` description correctly isolates the direct decision (1801–1816).\
The [revised explanation](https://github.com/d-day/pisot-search/blob/8f56c3831a5f538647ee3f0238337cf2c1341bb8/docs/reviews/A6_tz_exact_design.md#L50) still implies that losing a margin forces a nonnegative form.\
Either sign is possible.

Three details in the new design need qualification.

- **Threshold** (84). The code takes the maximum with its rounded lower bound for zero extras. This can fall below the true zero-extra threshold.
- **Listing** (164–174). The budget counts coordinate attempts, including window exits. Guards inside the listing also set `over` and count as budget stops. A partial sum can already exclude a leaf.
- **Tests** (247–267). Integer and fraction checks are exact. The transcendental references use 60-digit decimals. The lattice comparison samples a neighbourhood of at most 49 points per trial (test lines 750–770).

**Computer-assisted.** All 17 tests passed in 6.807 seconds from an archive of the pinned head.\
The driver compiles at `-O0` (test line 342).

```bash
timeout 9s python3 -B -m unittest analysis.test_a6_fix_first -v
```

I also compiled to assembly with GCC 15.2 on x86-64.\
The build emitted no warnings and showed x87 division, `fsqrt` and calls to `nextafterl`.

```bash
gcc -O3 -fno-math-errno -march=native -Wall -Wextra -S muse-resume/pipeline/enum_q.c -o enum.s
```

Preprocessing gave method `0` locally and `16` with `-mavx512fp16`, both with 64 significand bits for `long double`.\
I did not execute an FP16-targeted binary.

I checked switch registration, worker refusal and counter merging in source.\
I did not run grid cells, nodes, mutation tests, timing comparisons or an optimized end-to-end search.
