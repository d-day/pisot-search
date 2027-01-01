# t=14 readiness: cut problems

> [!NOTE]
> **TL;DR:** Do not start a proof run of row t=14 yet. Several cuts that `enum_q` applies by default are rejected or only partly reviewed. If any of them changes after the run, most of the row would have to run again.

Assessed 2026-12-31 against `origin/main` `5b5bf5fe`. Tracking issue: #940. Companion notes: [work problems](work-problems.md) and [certification problems](certification-problems.md).

## Why cuts come first

A cut that is wrong or unproven makes every cell that used it unprovable. Production `enum_q` does not log the branches it rejects, so a finished cell cannot be replayed branch by branch afterwards ([reviews/elbowroom_A6_lat_joint.md](../reviews/elbowroom_A6_lat_joint.md)).

A fix that changes a decision in `enum_q.c` is a `PROOF-PATH` change and very likely an `ENUM_Q_VERSION` bump. A bump moves every in-flight split state aside and restarts the cell (`q_search.py`, the `enum_version` check on resume).

## Summary table

Each row is a cut used by the t=14 row today. "Blast" is how much of the row a change would force to run again.

| Item | Status | Blast |
|---|---|---|
| `A.6` energy, Toeplitz, lattice | ASTRA rejected | Whole row |
| `A.14` derivative guards | Rounding unproven | Whole row |
| `A.15` leaf AM-GM | Approved with conditions | Whole row |
| `A.17` shared cache | Reuse rejected | Five `B0` cells |
| `A.9` survivor decider | Same-model review | All survivors |
| `A.5` lattice tail | Rounding unproven | Whole row |
| `L ≥ 7` closures | Approved, units only | Seven cells |

## The blockers

These items need a decision or a fix before a proof run starts. Each one names the evidence and the open piece.

### A.6: energy-LP, Toeplitz and tail penalty

ASTRA rejected certification of the C decisions on 2026-12-31 ([reviews/elbowroom_A6_astra_review.md](../reviews/elbowroom_A6_astra_review.md)). The real-arithmetic bounds are proven; the floating-point decisions are not.

- **Toeplitz tolerance:** rejects with a fixed tolerance and no error bound (`enum_q.c` 1027–1049). Exact re-check is PR #906, open and off by default.
- **Joint lattice bound:** assumes Gram factor 1 without proof (`enum_q.c` 1811–1843, 2133–2169). The fix exists as a design only ([reviews/elbowroom_A6_lat_joint.md](../reviews/elbowroom_A6_lat_joint.md)).
- **Energy and tail:** decisions run without end-to-end enclosures.
- **Slow penalty:** a binary64 counterexample (0.805 vs 0.710).
- **Signed products:** formed before the size check. Build guard and overflow fix are PR #903, open.

ASTRA found no lost Pisot unit, and about 34,000 exact replays gave 0 wrong. Parity between two runs cannot certify a rejection that both runs share.

> [!WARNING]
> A t=14 run on `ENUM_Q_VERSION = 7` cannot be checked after the fact for these decisions. Either fix them first, or add a rejection log that a replay can read.

### A.14: derivative chain guards

The mathematics is proven by hand. The double-precision sign, interval and root guards are not ([reviews/backbone_A14_derivative_chain_prunes_review.md](../reviews/backbone_A14_derivative_chain_prunes_review.md)).

- **Error at t=14:** reaches `2.3e-5` against a `1e-7` allowance.
- **Growth:** 6 to 10 times per step in t, so t=15 is worse (`3.0e-4`).
- **Evidence:** 0 of 1,424 real polynomials lost, but those have trace ≥ 0 and `L ≤ 4`.
- **Wanted:** a second reviewer and an error bound valid at t=14.

### A.15: leaf factored AM-GM

ASTRA approved this with conditions on 2026-12-31 ([reviews/A15_17_astra_review.md](../reviews/A15_17_astra_review.md)). The derivative products must be certified, and numerical rejections get no proof credit until checked.

### A.17: shared A1B0 cache

ASTRA proved the tree rule but rejected unconditional cache reuse. A missing `A1` part file can turn unfinished `B0` work into a finished empty result.

- **Switch:** PR #938 merged `PISOT_QCACHE_REUSE`; `0` stops every reader using the shared cache.
- **Default:** reuse stays on unless the node sets `0`.
- **Needed:** set `PISOT_QCACHE_REUSE=0` for t=14 and get a `PROOF-PATH` go for it.
- **Cost:** reuse off means `B0` cells search their own tree. That cost is not priced.

## Weaker spots to settle

These items do not block a start, but each should have a written decision before the row is called certified.

- **A.9 survivor decider:** reviewed only by the same model as the author. Every survivor of the row passes through it.
- **A.5 lattice tail:** `u = 4` is approved, but floating-point safety under `ENUM_Q_TP_FAST=1` at `t = 14..17` is unproved.
- **A.13 root caps:** no gap found; doc fixes and checker hardening (`python -O` skips assertions) are not applied.
- **A.18:** approved going forward; its effect on exclusions made before PR #696 is undecided.
- **Cube-pair A and FP16:** approved with conditions (PR #804, `ENUM_Q_VERSION = 7`).

## The closures carry the most weight

The `L ≥ 7` closures (PR #920) take t=14 from 27 to 20 cells. Sampled tree sizes for `L = 7..8` total about `7×10¹²` nodes, three times the whole `L ≤ 6` row.

- **Scope:** units only. Non-units in the closed cells are unchecked (issue #295).
- **Thin spot:** the `WATCH` certificate at t=14 `A0` `L=7` `A_1=46` ([reviews/CELLBLOCK.md](../reviews/CELLBLOCK.md)).
- **Unread code:** `certify2.py` lines 719–1182 and 1359 onward were never read by a reviewer.

## Docs drift

[CUTS_AND_EXCLUSIONS.md](../CUTS_AND_EXCLUSIONS.md) still lists `A.6`, `A.9`, `A.13`, `A.14` and `A.18` as not reviewed. [FABLE_REVIEW.md](../FABLE_REVIEW.md) is the current source; the summary should follow it.

## Order of work

Each step is a decision for Drew or a reviewed fix. None needs node time except the last.

1. **A.6:** fix and review the three high findings, or add a rejection log first.
2. **A.14:** get a second review and a t=14 error bound.
3. **A.15:** meet ASTRA's conditions.
4. **A.17:** approve `PISOT_QCACHE_REUSE=0` for t=14.
5. **Version:** decide the `ENUM_Q_VERSION` that the whole row runs on, then freeze it.

## What this rests on

These notes come from reading the repository, not from new runs. Every result cited is computer-assisted; none is proven.

- **Read:** `docs/FABLE_REVIEW.md`, the `A.6`, `A.14`, `A.15–17` and closure reviews, open PRs.
- **Not read:** `docs/CUTS_AUDIT.md`, the `PISOT_EXCLUSIONS` hook.
- **Inferred:** "whole row" blast, because each cut applies in every cell.
