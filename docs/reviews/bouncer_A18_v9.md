# Bouncer exact confirmation in version 9

> [!NOTE]
> **TL;DR** The independent ASTRA review approved the exact comparison in [#1030](https://github.com/d-day/pisot-search/pull/1030).\
> Version 9 requires it on proof workers.\
> Earlier rows still depend on the unproved floating-point margin in [#1011](https://github.com/d-day/pisot-search/issues/1011).

## What can reject a candidate

The prefilter bounds a sum from below before the slower factored filter runs.\
A candidate can fail this bound only when the lower bound strictly exceeds the available amount.

Let $E=2t$ and $g=F_0-\mathrm{extra}$. For nonzero discriminant and endpoints, the remaining product is positive. Weighted arithmetic–geometric mean gives the positive lower bound

$$
B=E(L^d P_{\mathrm{rest}})^{-1/E}.
$$

If $g\le 0$, then $B>g$. Otherwise both sides are positive, so taking the same positive integer power preserves strict order. The exact rejection test is

$$
g^E < \frac{E^E}{L^d P_{\mathrm{rest}}}.
$$

Equality survives. The earlier check for nonpositive $F_0$ is exact because the extra terms are nonnegative.

Degenerate inputs bypass the prefilter. Floating-point error can send more work to the factored filter, but cannot authorize rejection.

## What the reviewer found

An independent ASTRA reviewer checked the formula, both callers and the worker settings against the version 9 changes based on `5f6e438d`.\
The reviewer found that piece assembly accepted a version mismatch.

The assembler now rejects roots whose version or research settings differ from its own before stamping a result.\
Local checkpoints and uploaded split checkpoints also retain the settings that produced them.

A fresh independent ASTRA review approved the repair for proof use.\
It flagged an existing limitation in standalone checkpoints.\
The subsequent change also checks trace and enumeration mode before resuming.

## Before proof rollout

Measure the cost on the same five cells used by `price940-lastlook-t12-on-1`.\
These cover both degrees and include cells where a previous search emitted candidates.

- **Degree 12** — `A12.0.2`, `A12.0.5`, `B12.1.3`, `B12.1.4`.
- **Degree 13** — `A13.1.3`.

Use two separate dashboard test jobs on the same pinned revision and hardware.\
Set `ENUM_Q_BOUNCER_EXACT=0` for the baseline and leave it unset for the default run.

1. Compare both runs with the committed ledger and inspect any differences.
2. Check that all five rows report counts and that proposals equal confirmations plus refusals.
3. Investigate any refusal before rollout. An unconfirmed candidate continues to the factored filter.
4. Compare core-seconds on matched cells and record both runs in the benchmark history.

> [!CAUTION]
> Zero proposals cannot establish the cost per confirmation.\
> Keep the draft open until the measurements and proof-use decision are recorded.\
> After approval, update workers together and keep old or rollback work separate.
