# A.6 ASTRA re-check of `#958`

> [!CAUTION]
> **TL;DR** Approve the revised checks for research under the [first review's assumptions](https://github.com/d-day/pisot-search/pull/972).\
> All three High routing issues are closed under the set. I found no new High issue.\
> Reject proof use at `t = 14`. Independent root tests can still discard branches, and default parity remains unverified.

## Terms

These distinctions matter when reading a rejection count.

- **Set** means the four research switches and the direct integer check they enable together.
- **Mask** records which alternatives, A1 and B0, remain possible.
- **Refusal** keeps a case when the proposed rejection lacks independent support.
- **Parity** here means agreement with the old search on fresh inputs.

## Scope and provenance

The [reviewed head](https://github.com/d-day/pisot-search/tree/c30f21aa7986a52ab89720247703008a1ccce372) includes a merge of `main`.\
From `8f56c383` to that merge (`121567a2`), the enumerator, Python switch registry, A.6 tests and two design notes have no net change.

- **`fdaef447`** contains the C changes and the `test_j_*` additions.
- **`cfe8ba36`** changes tests and the Python description.
- **`c30f21aa`** changes tests and both design notes.

All three commits have the same [`enum_q.c`](https://github.com/d-day/pisot-search/blob/c30f21aa7986a52ab89720247703008a1ccce372/muse-resume/pipeline/enum_q.c) blob, `4f636fdb`.\
This verifies the split of changes. Git alone cannot establish which model wrote them.

## High 1 · Closed for the four switches

The four names are aliases for one set (`enum_q.c:5165–5186`).\
Any literal `1` enables all four checks, both shared flags and the direct guard.\
`ENUM_Q_TZ_EXACT` alone still protects only the direct test.

- **Direct test.** At 1057 and 1799–1833 the new level starts with product bounds disabled. A failed floating test needs the negative integer form to reject. A refusal leaves those bounds disabled, including for descendants.
- **Callers.** This covers level one (5589), the mixed search (4758) and the ordinary search (4818). Active factored search cannot reach 4729 with the set.
- **Combined product.** The unmasked route at 4819–4822 needs confirmation for every case (2001–2007, 2032–2041). The masked route at 1983–1997 returns dead exactly for an empty mask. At 4759–4764 each lost bit needs its own confirmation (2042–2047).
- **Indirect use.** The other consumer of the floating product is the moment search (2293–2339). Its early mass failures, empty intervals, positivity failures and exhausted alternatives (2103–2272) all return through `am_branch_feasible`. A budget stop keeps the branch.
- **Moment decision.** At 2281–2292 a floating failure needs an independent bound on that same case. This covers both calls (4765–4767, 4823–4825), including the default from `L = 7` (5228–5230). A retained A1 can only save work on B0, never eliminate it.

This closes the routing issue under the original arithmetic premises.\
The moment algorithm itself remains unproved. The fallback establishes case exclusion by another argument.

## High 2 · Closed for endpoint-first

The endpoint-first window is unreachable under the set.\
At 4604–4605, a ready window increments `lat_exact_ep_refuse` and skips the entire alternative. An unready window enters neither arm.

The casts (4621–4622), signed difference (4628), parity loop and both exits (4627, 4647) are all inside that alternative.\
The earlier coefficient preparation still runs. The separate `lat_prune` calls (4757, 4817) still require `lat_confirm` (3467, 3486).

This is a bypass. Re-enabling the window would require finite bounds on both conversions, safe width arithmetic and a proof including the parity penalty.

## High 3 · Closed for the bank and forcing route

The energy check now travels with the product, moment and lattice checks.\
I traced the level-one decision (5630), point checks (4735, 4774), interval checks (4367–4421) and tail checks (4594, 4751, 4810).\
The product helper's energy-only fallback (2035) cannot accept a floating product rejection on its own.

For B1 at trace −2 the charged-bank function (244–265) has exactly one caller. The set takes the other arm at 5650–5651. The flag `force_q1_zero` starts clear, resets per slice (5522, 5632) and has no other positive assignment. Thus 4342–4351 cannot fix the last coefficient from this test.

`ENUM_Q_ENDPOINT_DUAL=1` still allows preparation (225–233, 266–277, 5638–5640).\
Outside the set, counting at 922 alone still permits forcing. Under the set the bypass works in both modes 1 and 2.

Cube-pair has a separate mask (345–362). Neither it nor `ed_cut` sets the forcing flag. Both can still independently eliminate a branch in pruning mode.

## Finding 4 · Closed for active checks, partly closed in the description

At 1656–1670 `a6x_init` first requires `CPC_FP_OK` (593–601), then probes precision and enclosed constants. Failure returns status `2` from `main` (5501–5505).\
The supported case still assumes the reviewed Linux x86-64 build, project flags and library behavior.

**Low · Qualify the startup promise.** The outer condition at 5352 requires `vb_on` and a non-raw mode.\
Raw mode and `ENUM_Q_VB=0` bypass the gate (5133–5145). They also bypass the relevant pruning routes.\
Limit the exit promise in [the design, line 359](https://github.com/d-day/pisot-search/blob/c30f21aa7986a52ab89720247703008a1ccce372/docs/reviews/A6_fix_first_design.md#L359) to active checks in builds that compile.

The macro checks GCC version, architecture, formats and evaluation method 0 or 16. It cannot identify the OS, exclude every mixed instruction sequence or verify library accuracy.\
The test with `-mfpmath=387` checks preprocessed source only. I verified the link to exit `2` by reading the caller.

## Finding 5 · Range handling closed, parity still open

Let `B = 2^62` and let `x` be the rounded top **before** subtracting one.\
I compared `rec_top` and its two callers (4262–4282, 4332–4339) with `main` at `7c38a914`.

| Top | Prefix cap | Outcome |
|---|---|---|
| NaN | Any | Exit `3` |
| `x ≥ B` | `1…B−2` | Return cap + 1 |
| `x ≥ B` | Absent or zero | Exit `3` |
| `x ≥ B` | `≥ B−1` | Exit `3` |
| `−B < x < B` | Any valid | Old conversion |

The cap must be present at this level. Negative caps fail argument validation earlier (5124–5127, exit `2`).\
For a rescued top the subtraction gives the cap exactly. A very negative top saturates down to an empty positive range.

**Low · State the exact exception.** The design (247, 260) gives the correct strict cap test but also describes any cap bringing the top below `B`.\
At `x = B` and cap `B−1`, the old result fits and the new run stops. Zero means no cap.\
Say “no cap in `1…B−2` at this level” and describe a conservative policy limit, since some stopped ranges fit in 64 bits.

**Limited equivalence.** Inside the conversion limits, successful checked sums and casts retain their values. Saturation outside the surviving positive interval preserves its intersection.\
The alternating sum and final negation use checked 64-bit arithmetic (4342–4350). Overflow leaves the range intact. Old undefined conversions offer no portable comparison.

- **Failure.** Partial stdout can survive the flush. Both Python callers raise `EnumError` before accepting it (`q_search.py:982–983,1307–1308`).
- **Diagnostics.** Positive `rec_sat_hits` survive ordinary parsing and aggregation (C 5704, Python 120–149, 179, 204–240). This includes forced-sum overflow. The cap shortcut itself is silent.
- **Reuse.** Version `7` and the ordinary key are unchanged (34, 844). A cached answer cannot verify this binary.

The revised warning reasonably limits the comparison to ordinary values, subject to the boundary clarification above.\
Full parity needs fresh uncached dashboard comparisons and separate review of old rows. I found no grid witness for the boundary.

## Finding 6 · Wording partly closed

The zero-extra lower bound (110), coordinate attempts and early leaf exits (202–204), checked sum width (248), decimal references and 49-point sample (289–292) now agree with the implementation.\
The [direct-check note](https://github.com/d-day/pisot-search/blob/c30f21aa7986a52ab89720247703008a1ccce372/docs/reviews/A6_tz_exact_design.md#L54) correctly allows either sign when the margin fails.

**Medium · The summary still overstates the proof.** In `A6_fix_first_design.md:343`, replace “Moment search proven” with “Unconfirmed moment rejection refused”.\
Line 35 should require a proof of the same **case exclusion**. The fallback need never establish the failed moment inequality (236–240).

**Low · Align the descriptions with the code.**

- **Activation.** `q_search.py:54–63` describes individual raw settings. Distinguish the requested names from the effective set. The direct guard can run with its own variable absent.
- **Preparation.** `A6_tz_exact_design.md:46` still describes the old unchecked order. At C 1016–1046, size estimates precede checked integer operations. Independent recomputation remains useful.
- **Test scope.** The design (287) calls the runs one slice each. One test invokes two small searches without prefix limits (897–927). The S-mode test exits before searching (878–886). The loop at C 5515 can visit multiple first coefficients.

## Finding 7 · Coverage list partly closed

[What the switches do not cover](https://github.com/d-day/pisot-search/blob/c30f21aa7986a52ab89720247703008a1ccce372/docs/reviews/A6_fix_first_design.md#what-the-switches-do-not-cover) correctly warns against certifying a run.\
**Medium · It omits independent non-leaf root rejections.** The range and final sign rows do not cover these exits.

- **Brackets.** Either root solver rejects a zero endpoint or matching signs (4985, 5054).
- **Separation.** Before recursion, 5068–5072 discard a largest root at least `4 − 1e−10` or a neighbouring gap below `1e−8`. Even accurately computed distinct roots can satisfy these tests in principle.

Add both decisions to the inventory under [A.14, claim 8](A14_derivative_chain_prunes_review.md). Prove the required separation on admissible prefixes or isolate roots exactly before rejecting uncertain or close cases.\
I have no example of a lost admissible candidate.

### Proof use at `t = 14` remains rejected

These are the remaining obligations for the applicable configuration. Independent prior reviews retain their own scopes.

- **Cube-pair and endpoint-dual.** Check the A1B0 error budget, runtime guards and allowed range (`L = 4…7` at `t = 14`, 555–569). B1 has separate [replay evidence](T1_tp_fast_and_cube_pair_replay.md). Establish coverage for B1 and endpoint-dual or disable their pruning. Sampled agreement alone cannot prove every decision.
- **Ranges.** Cover initial mass, endpoint floors and first-coefficient bounds (5509–5578), interlacing and Newton caps (4312–4339), shifted coefficients and tail restrictions (4431–4490), and both `Q0_max` and `Q4_max` comparisons (4654–4721).
- **Roots.** Cover the non-leaf exits above and the leaf sign guard (4937–4944). Use a conservative fallback for undecided signs.
- **Whole polynomial and leaves.** Bound the pre-leaf comparisons and remaining floating operations at 4873–4931. Contrary to line 432, a missing local discriminant bound leaves `cur_log_disc_max` available to reject (4901–4907, 4924–4928). The separate `ENUM_Q_LF_EXACT` guard at 4948 remains optional.
- **S-mode.** Active factored search exits with `2` under the set (5240–5251, 5501–5505). Keep it outside the claim pending its own review.

For the ordinary configuration the bypassed or independently checked routes also need coverage. The four research switches remain off by default.

## Verification and mutation verdict

**Computer-assisted.** All 22 tests passed in 5.228 seconds with no skips.\
I used a local archive of the pinned head, WSL GCC `15.2.0` and the file's `-O0` driver.

```bash
timeout 9.8s python3 -B -m unittest analysis.test_a6_fix_first -v
```

**Adequate for focused regression checks.** The reported 29 of 29 mutations cover meaningful failures, including a NaN accepted under a cap.\
I did not reproduce that count. It cannot establish proof readiness or full branch coverage.

- **`fdaef447`** tests each switch, real counters and mask restoration. The mask oracle shares `a6x_case_dead` with the implementation. It checks routing, with separate arithmetic tests supplying evidence for the bounds.
- **`cfe8ba36`** adds the direct-to-moment sequence and build check. The synthetic sequence calls both helpers explicitly (232–246). Its mass failure precedes the recursive moment search. It cannot catch every bypass at a production caller.
- **`c30f21aa`** adds both capped and uncapped NaN failures (868–872). The valid cap and boundary cases distinguish the one-unit adjustment from the final maximum.

For stronger regression coverage, force an inner moment failure through the mixed caller with each bit separately unconfirmed. Include the default `L = 7` activation and endpoint-dual count-only mode.\
The two small search fixtures use `L = 2` and `L = 3`. The latter requests moments explicitly.

I checked the worker refusal and switch registry in source.\
I ran no separate grid job, node, optimized comparison or mutation campaign. The design's earlier out-of-harness measurements carry no weight in this verdict.
