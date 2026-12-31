# t=14 readiness: work problems

> [!NOTE]
> **TL;DR:** The fleet can run row t=14, but money and time leave room for about one pass. Close stale jobs, update node code and run a small proof-mode trial first, so a mistake costs a few cells rather than the row.

Assessed 2026-12-31 against `origin/main` `5b5bf5fe`. Tracking issue: #941. Companion notes: [cut problems](cut-problems.md) and [certification problems](certification-problems.md).

## What one pass costs

The row has 20 cells (`L = 2..6`, four cases). One cell, `B14.1.5`, has a measured cost; the rest are sampler estimates.

| Measure | Value | Source |
|---|---|---|
| Tree, `L = 2..6` | about `2.5×10¹²` nodes | v6 sampler |
| Measured rate | 107k nodes per core-s | `B14.1.5` |
| Core-hours | about 5,000–6,500 | inferred |
| Money | about $65–$85 | inferred |

- **Measured cell:** `B14.1.5`: 173.4B nodes, 449 core-hours, 14 h 29 min on one 32-core node, $5.80.
- **Sampler:** `docs/samples/2026-12-30-v6-20000.json`; per-L totals only, not per case.
- **Not counted:** the `A1B0` cube-pair saving (measured −61% nodes on `A14.1.4`), the extra cost of reuse off for `B0`, and survivor checking.

> [!CAUTION]
> The money range is a guess from two numbers. Use it to judge room for a rerun, not as a quote.

## Money room

Each big node has a $50 cap. On 2026-12-31 the four 32-core nodes had about $93 of cap left in total ([FLEET.md](../FLEET.md), `job.py status`).

- **One pass fits.** A second pass, after a cut fix, does not fit without raising caps.
- **Oracle first:** the Oracle flex nodes have most of their cap left; use them before AWS and Google.
- **Every node preemptible:** stops must lose at most a piece, not a cell.

## Wall time

Whole-cell runs are bound by the biggest cell. A model from the sampler on 2026-12-31, for 7–8 nodes of 32 vCPU, gave a floor of about 96 hours against 35–40 hours with perfect sharing. That model is not committed and used the 27-cell row from before PR #920.

- **Piece queue required:** the run should go through the piece queue, not whole cells.
- **Write rate:** issue #312 asks whether the piece tables keep up at t=14. It is open.
- **Prefix exclusions:** steps 3–4 of [T14_FABLE_PLAN.md](../T14_FABLE_PLAN.md) gain about 1.4× on the measured cell. Do not wait for them.

## Ways work gets lost or doubled

Each item below has happened before or is open in the code today.

- **Stale jobs:** 14 old test jobs show "on" (`certsearch-stage2-*`, `claims-t14-1`, `pq-*` and others). A woken node can take one of them instead, as `dynstress-1` did on 2026-12-30.
- **Node code:** all compute nodes were stopped; which commit each runs was not checked. They need PR #878 (survivor `fsync`), #938 (reuse switch) and the pin policy.
- **Version bump mid-row:** a new `ENUM_Q_VERSION` restarts every in-flight cell. Freeze the version first ([cut problems](cut-problems.md)).
- **Old cell record:** `B14.1.5` ran on 2026-12-27 code. If it does not count, it runs again ([certification problems](certification-problems.md)).
- **Preemption:** a whole-cell stop loses the cell; the piece queue loses only pieces.

## Survivor checking time

Survivor checking at t=14 was never priced. The plan says so ("Not included: the survivor verification time").

- **Measured:** `B14.1.5` gave 1,782,510 survivors; 76 hit the 1M inline budget and all 76 were EMPTY at 20M.
- **Unknown:** survivor counts for the other 19 cells.

## Order of work

These steps are cheap and each lowers the risk of losing the big run.

1. **Close stale jobs:** stop or finish the 14 "on" test jobs (needs Drew, since they were not started here).
2. **Update nodes:** move every node to the commit the row will run on.
3. **Price the row:** run the sampler per case on that commit, and price reuse off.
4. **Trial:** run `L = 2..4` (about 5% of the tree) as a proof job through the piece queue.
5. **Full row:** run `L = 5..6` only after the trial certifies.

## What this rests on

Numbers come from committed files and the status feed on 2026-12-31. No node was started and nothing was run.

- **Read:** `job.py status`, `docs/sampler_runs.json`, `docs/samples/`, the `B14.1.5` record, the plans in `docs/`.
- **Not checked:** live node commits, S3 run folder sizes, the write-rate limit itself.
- **Inferred:** core-hours and money, from the sampler total and one measured rate.
