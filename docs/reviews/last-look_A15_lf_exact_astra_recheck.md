> [!NOTE]
> **TL;DR — Approve for research with `ENUM_Q_LASTLOOK_EXACT=1`.**\
> Both fixed-factor exits now require exact confirmation.\
> **Hold proof use at `t=14`** until the reference comparison and proof configuration are settled.

# Last-look (A.15) — ASTRA recheck

I checked [the changes since `34352cfe`](https://github.com/d-day/pisot-search/compare/34352cfe...764e4eed) through `main` at `764e4eed`.\
I used [the ordinary proof and its fixed-factor addendum in #952](last-look_A15_951_astra_review.md) and checked the changed arithmetic and exits.

I ran no grid or node jobs.\
The supplied timing pair used one node with caching off at `0b339cda` on `2027-01-01`.

## What can discard a leaf

A leaf fixes the polynomial being tested.\
The [fixed-factor design](last-look_A15_lf_exact_design.md#fixed-factor-mode) writes it as a product of chosen factors from a list `F` and a remaining polynomial.

With one case, `vb_on` and nonempty `ENUM_Q_F`, [the parser](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/enum_q.c#L4000-L4028) enters this mode even for empty `ENUM_Q_S`, the chosen subset.\
The new switch name takes precedence over `ENUM_Q_LF_EXACT` and only literal `1` enables it.

**Gap closed.** [Step 4s](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/enum_q.c#L3626-L3662) has exactly two rejection sites.\
Both use [the integer check](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/enum_q.c#L2983-L3036) added in `1b2fbd13`, independently of the ordinary factored switch.

- **Common factor.** Only zero remainder on exact division confirms.\
  A divisor already in `S` gives a repeated root.\
  Otherwise a polynomial with simple roots belongs in the branch that moves **all** remaining divisors from `F` into `S`.\
  A failed proposal skips the bound.
- **Mass bound.** Checked multiplication rebuilds the full polynomial.\
  The [common decision](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/enum_q.c#L2852-L2947) uses its degree, derivative, endpoints and first coefficient.\
  Only return value `1` rejects.\
  A tie, refusal or arithmetic guard keeps the leaf at this step.

I found no other A.15 rejection.\
The [ordinary exit](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/enum_q.c#L3741-L3746) still needs confirmation.

Raw and degree-one paths can skip A.15.\
The whole-polynomial bound, sign tests and earlier cuts can discard candidates independently.

> [!IMPORTANT]
> A branch transfer proves no global exclusion by itself.\
> [The caller](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/factor_branch2.py#L103-L134) visits subsets, skips infeasible ones, emits constant remainders directly and checks divisibility again on returned leaves.

For fixed-factor proof use, verify complete runs with matching sets within the parser's eight-entry limit.\
Also verify [the caller's rounded factors](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/factor_branch2.py#L30-L47) against the exact polynomials used for division.

## Conditions from `#952`

These verdicts concern the enabled check.\
The [original numerical objections](A15_17_astra_review.md#code-and-numerical-gap) still apply when it is off.

- **Derivative products — met.** Integer division and determinants use the fixed table.\
  Floating evaluations can propose a rejection only.
- **Pair product and final comparison — met.** The full degree reaches the discriminant calculation and the remaining root count.\
  Integer lower bounds must strictly exceed the available mass in every supplied case.
- **A.12 residues — met for this change.** The [reviewed routine](../FABLE_REVIEW.md) now guards nonpositive degree. [The call](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/enum_q.c#L2813-L2831) passes the full degree after checked differentiation.\
  I rely on the prior modular arithmetic review.
- **Live cases — met locally, unverified upstream.** The mask lists cases still possible.\
  A.15 checks both when tracking is off and every retained case otherwise.\
  The [earlier retry](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/enum_q.c#L3685-L3709) can replace the mask.\
  A.15 cannot restore a feasible case lost there.
- **Fixed-factor coverage — met for both C exits.** Complete branch coverage remains a caller premise.\
  I did not verify a completed run.

## Proof use at `t=14`

I found no new mathematical gap in the enabled A.15 decision.\
It still assumes the [residue identity and simple interior roots](A15_17_astra_review.md#proven-identities), correct modular residues and preservation of feasible cases.

- **Evidence.** The [design](last-look_A15_lf_exact_design.md#before-proof-use) asks for matching reference answers and counters with the switch off and on at `t=13` or `14`.\
  The supplied lower-degree pair leaves this open.\
  Check proposal counts, refusals, guards and table differences in the pending `t=12–13` pair.
- **Process.** Obtain `PROOF-PATH` approval. [The worker](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/worker.py#L336-L370) blocks activation under either name outside tests.\
  Promote the default, update `RESEARCH_ENV` and its exact-value rule together, and reject unapproved rollback.
- **Provenance.** I recommend bumping [`ENUM_Q_VERSION`](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/q_search.py#L34-L66) from `7` so caches and checkpoints cannot silently carry forward unchecked exclusions.\
  Earlier rows gain no credit from this change.
- **Replay.** I found [aggregate counters](https://github.com/d-day/pisot-search/blob/764e4eed/muse-resume/pipeline/enum_q.c#L4470-L4471), no per-leaf decision log or design requirement to replay one.\
  The check runs inline.\
  Independent replay would need recorded inputs or a fresh enumeration.

## Cost at `t=14`

Across 59 cells at `t=9–10`, answers and node counts matched at 1,706.6 versus 1,731.3 core-seconds (+1.4%, reportedly within noise).\
I see no A.15 threshold at `t=14`.\
Larger coefficients can need more primes, but a sharp increase looks likelier if proposals per node or retained leaves surge.
