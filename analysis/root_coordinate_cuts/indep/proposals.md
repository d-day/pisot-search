# Proposed checks after the sample replay

Neither run has started.\
Preview each command with `--pick-only` before requesting approval for that run.\
Both use the same code on `runs/astra-indep-3`.

## First priority — missing files and the watch item

Run `astra-indep-3` on one node.\
This checks two claims with little data transfer.

1. Read `claims_report.json` from `claims-t14-8` and require 5,554 distinct pairs in the published ranges for `t = 15`.\
   For each class, distribute the remaining roots over every interval between the mask sites.\
   Test parity and strict bounds on both sums with no certificates or split declarations loaded.
2. Read the saved root claims and the four single-value files for `t = 14`, `A0`, `L = 7`, `mask = 0`, `A₁ = 46`.\
   Verify one witness per class and check their combined coverage.\
   Do not let the larger files covering 46 and 47 supply the answer.

```bash
python3 cluster/ops/job.py start astra-indep-3 \
  --code ad3bb5d74782381f338a613a854c1da78dc39e97 \
  --workdir analysis/root_coordinate_cuts/indep \
  --program "cloud.py {out} {workers} small" \
  --wake auto --budget 0.50 --disk-gb 3 \
  --what "Check the four short witnesses and the 5554 pairs reported without a certificate file." \
  --learn "Do the four witnesses rule out the watched value, and are the other pairs empty by root sums alone?" \
  --series "This follows the corrected independent replay of the small sample."
```

Allow 2–6 minutes, mostly for listing the six sources and reading small files.\
This is an estimate with no measurement of storage access on the selected node.\
Reassess after 10 minutes or any discrepancy.

- At an assumed $0.14–$0.65 per hour, allow roughly $0.03–$0.20 for one node including startup, five minutes of grace and the 35% margin.
- The compute budget is $0.50. Listing, requests and transfer are separate. Allow another $0.05 as an estimate.
- The certificate input limit is 1 MiB. The report, metadata and claims are additional.
- Inspect `empty-groups.json`, `empty-summary.json`, `detail.json` and `result.json`. A missing input or incomplete result leaves the check undecided.

This tests whether the listed pairs are empty, without independently reconstructing which result files lacked certificates.\
The watch check concerns a single value.

## Second priority — unseen certificate groups

Run `astra-indep-4` after the small job confirms that staging works.\
The [eight items](selected.jsonl) span both rows, both endpoint conventions and masks with and without fixed roots.

- `t = 14` includes the group with the historical upper-cut issue, overlapping level-two sources, a retry group and a nonzero mask.
- `t = 15` includes the first named empty pair and three more groups outside the sample.
- The old `fb_t14_B0_L5_m0_c01_23.jsonl:6556` may come from a different sweep. Check the input manifest before identifying records across runs.

```bash
python3 cluster/ops/job.py start astra-indep-4 \
  --code ad3bb5d74782381f338a613a854c1da78dc39e97 \
  --workdir analysis/root_coordinate_cuts/indep \
  --program "cloud.py {item_out} {workers} {item}" \
  --items selected.jsonl --item-concurrency 2 --lease-min 15 \
  --wake 2 --budget 2 --disk-gb 3 \
  --what "Check eight groups of saved certificates across both rows with an independent program." \
  --learn "Do the saved witnesses and all their branches cover each claim in these groups?" \
  --series "This extends the independent review beyond the original sample."
```

Request two nodes, two items at a time on each.\
The wake count does not limit other nodes already taking shared jobs.\
Confirm the eligible set and cost in the preview.

Estimate 15–90 minutes, assuming tens of thousands of leaves per group.\
The two sample runs took 26 and 98 seconds on different machines with different parallelism.\
A large group on one process could take substantially longer.

- At the same assumed rates, two nodes cost roughly $0.15–$3 combined with the margin and startup. Each node has a $2 job budget.
- At most 128 MiB of certificate files per item, about 1 GiB across eight first attempts. Each node also reads listings and claim metadata.
- Allow roughly $0.15 for transfer and requests on first attempts, using the [project estimate](../../../docs/T14_T15_MULTINODE_PLAN.md) as a guide. Retries can repeat that cost.
- Reassess if any item fails, makes no progress for 15 minutes or exceeds 90 minutes. The work list can retry an item up to three attempts.
- A skipped or incomplete item remains undecided. Inspect `inventory.json`, `inputs.json`, `detail.json` and `result.json` before counting it.

## Input handling and limits

The node derives the source prefix from `PISOT_TEST_UPLOAD`.\
It compares the remote text report with the tracked copy and checks the saved root ranges.\
It lists the six sweep prefixes in report order.

The earliest source holding either a result file or its certificate owns that name.\
Only selected certificate objects are downloaded to temporary node storage.\
The job saves sizes, source names and digests alongside its results.

The work list omits superseded copies and does not reconstruct historical inventories.\
A complete corpus comparison still needs those checks, the remaining groups and reconciliation against the published totals.\
Size that run from measured throughput and actual transfer sizes after these jobs.
