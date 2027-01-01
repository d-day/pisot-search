# Cells to run again after the Φ₃ fix

Status: **not run yet.** Nothing here counts toward the proof until Drew decides how.

## Why

Until 2026-12-22 the searcher's Φ₃ cut used the wrong constant: `(μ/2)·log L` where the
inequality needs `μ·log L`. With the smaller constant the cut could force Q(1)=0 on an E₁
slice where that is not proved, and so skip every Q with Q(1)≠0 there. PR #128 corrected it
(`muse-resume/pipeline/enum_q.c`, pinned by `analysis/test_phi3_weight.py`). The derivation
and the checks are in `docs/reviews/bookends_A7_phi3_forced_q1.md` (PR #133).

Only case B, δ=1, in cells without an L cap, is affected. Cells searched before the fix
were searched with the wrong constant, and their "empty" results rest on it for the slices
below.

## What has to be run again

Two cells the nodes report as done, each with slices that the old constant forced and that
have not been searched since with the right one:

| Cell | Open E₁ slices |
|---|---|
| B13 δ=1 L=7 (`B13.1.7`) | 125 |
| B13 δ=1 L=8 (`B13.1.8`) | 141, 142, 143 |

## What was already rechecked, but not on the dashboard

These slices were searched again with the corrected constant on a laptop, each to the end,
and gave no Q. That was done with one-off scripts, before `AGENTS.md` required such runs to
be test runs, so there is no dashboard record. Running their cells again would give one.

| Cell | Slices rechecked |
|---|---|
| B12 δ=1 L=4, 5, 6, 7 | 66; 81, 82; 97, 98; 112, 113, 114 |
| B13 δ=1 L=2, 4, 5, 6 | 38; 72, 73; 89, 90, 111; 106, 107, 130 |
| B13 δ=1 L=7, 8 | 123, 124; 164 |

Rows for t ≤ 11 were produced before the cut existed (commit `fdc0649`) and are not
affected. Cells at t ≥ 14 are not finished by anyone; they will be searched with the
corrected code, as long as the node doing it is at or after `aa1b0cf`.

## How

Two ways. The first works today.

1. A verification job on just the two cells, on a node with the fix (jobs take a cell list
   since PR #137):
   `python3 cluster/ops/job.py start <id> --cells B13.1.7 B13.1.8 --kind verification --by Drew --node <node>`
   The neighbouring cell A13 δ=1 L=7 is 1.2×10¹¹ nodes, about 7 hours on one 32-core node;
   these two are probably of that order, but their size has not been measured.
2. Add an E₁ range to jobs and run only the four open slices. This is the least work: four
   slices instead of two whole cells. `enum_q` already takes an E₁ range on its command
   line; jobs have no way to pass one. Each of the four ran past 20 minutes on one laptop
   core, so their size is not known.

A verification run does not change the proof record. Whether the affected B, δ=1 cells of
t=12 and t=13 are also put back in the proof queue, so that the record itself comes from
the corrected searcher, is Drew's decision.

## Node code on 2026-12-22

aws-east1, aws-east2 and local-pc are on `main` with the fix built. gcs-cent1 and aws-west2
take it at their next start; runs in progress on them at the time still used the old
constant for B, δ=1.

## The job, ready to start

Not started. `AGENTS.md` wants one proposal (live node list with cores and cost per hour,
time estimate, cost, recommendation) and Drew's go before it runs. The command is fixed
here so that nothing else has to be decided:

```
python3 cluster/ops/job.py start phi3-rerun-1 \
  --cells B13.1.7 B13.1.8 --kind verification --by Drew --node <node> \
  --what "Search B13 delta=1 L=7 and L=8 again with the corrected Phi3 constant (PR #128). The old constant forced Q(1)=0 on E1 slices 125 and 141-143 without a proof." \
  --learn "Whether the corrected searcher finds any Q in these two cells. None means the earlier empty result stands; one means the old constant hid it." \
  --series "Phi3 constant fix recheck"
```

Pick `<node>` from the nodes with the fix (see the last section) when proposing. A cell the
proof queue already marks done is not reopened by a verification job; this run is evidence,
not the record.

## Proposal, shelved (2026-12-23)

Written under `AGENTS.md`; Drew shelved it, so **nothing has been started.** Node data was
read live at 00:15 UTC on 2026-12-23 and will be out of date when this is picked up: read
it again first.

| Node | State | Cores | $/h | Spent / cap | Code | Fit |
|---|---|---|---|---|---|---|
| aws-west2 | stopped | 32 | 0.60 | 1.89 / 8 (about 10 h left) | old, updates on start | best paid choice |
| local-pc | stopped | 8 | 0 | free | old, updates on start | free, about 4× slower |
| gcs-cent1 | running another thread's test | 32 | 0.45 | 3.23 / 8 (about 10 h left) | has the fix | wait for that test |
| aws-east1 | idle | 32 | 0.475 | 11.02 / 15 (about 8 h left) | has the fix | cap too tight |
| aws-east2 | running, no status feed, hold flag unchecked | 32 | 0.40 | 12.61 / 15 at last check | has the fix | cap too tight |

**Time:** unmeasured. The neighbouring cell A13 δ=1 L=7 took 1.2×10¹¹ nodes; at 1–5 M
nodes/s on 32 cores that is 7–33 h per cell, so 14–66 h for both if they are the same size.
**Cost:** $0.60/h on aws-west2, about $8–40 for the whole job; west2 has about $6 of cap left.

**Recommendation, two legs.** (1) Start the job on aws-west2 and local-pc together
(`--node aws-west2 --node local-pc`), let it run about 2 h, and read the real nodes/s.
(2) Propose the rest from that number, adding gcs-cent1 once its test is done and asking
whether to raise a cap. Starting the nodes is a deploy and needs Drew's approval.
