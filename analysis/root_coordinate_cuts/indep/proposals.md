# Proposed checks after the watch run

I recommend only `astra-indep-3c` for the next approval.\
It tests two small items on one AWS node.\
`astra-indep-3b` tested storage access without a work list.

All three proposals use `0d4fcbce` on `runs/astra-indep-5`.\
None has run.\
Preview and approve each separately under the [proposal rule](../../../docs/TEST_RUNS.md#before-you-start-propose-then-wait).

## First proposal — one node and two items

The [two items](test2.jsonl) are byte-for-byte copies of the smallest entries in [the eight-group list](selected.jsonl).\
This tests the work-list runner, input reads and winning results before using two nodes.

| Item | Files | Bytes |
|---|---:|---:|
| `t14-B1-L4-m3` | 12 | 656,952 |
| `t15-A0-L2-m2` | 28 | 874,397 |

Give the picker both eligible nodes in this read-only preview.

```bash
python3 cluster/ops/job.py start astra-indep-3c \
  --code 0d4fcbcec49a51b4db1a59a7db9b973c8a4ffe83 \
  --workdir analysis/root_coordinate_cuts/indep \
  --program "cloud.py {item_out} {workers} {item}" \
  --items test2.jsonl --item-concurrency 1 --lease-min 15 \
  --node aws-east2 --node aws-west2 --wake auto --budget 0.50 --disk-gb 1 \
  --what "Check the two smallest groups of saved certificates on one machine." \
  --learn "Can one machine read both groups, check the claims and save one result for each group?" \
  --series "This tests the work list before two machines share the eight groups." \
  --pick-only
```

`--wake auto` wakes at most one machine.\
[Work lists require sharing](../../../cluster/jobs.py#L472), so both named nodes could take items if both are up.\
`--alone` is incompatible with `--items`.

For a guaranteed single participant, keep only the picker’s choice in the start command.\
Set `picked` to that name, preview the command below with `--pick-only` and check the placement again.\
The parent runs it without that flag only after approval.

```bash
python3 cluster/ops/job.py start astra-indep-3c \
  --code 0d4fcbcec49a51b4db1a59a7db9b973c8a4ffe83 \
  --workdir analysis/root_coordinate_cuts/indep \
  --program "cloud.py {item_out} {workers} {item}" \
  --items test2.jsonl --item-concurrency 1 --lease-min 15 \
  --node "${picked:?use the confirmed AWS placement}" --wake auto --budget 0.50 --disk-gb 1 \
  --what "Check the two smallest groups of saved certificates on one machine." \
  --learn "Can one machine read both groups, check the claims and save one result for each group?" \
  --series "This tests the work list before two machines share the eight groups."
```

Allow 2–6 minutes, about $0.11–$0.19 for compute including startup and grace, plus an estimated $0.05 for requests and transfer.\
The job limit is $0.50.\
The estimate allows roughly 1,700 certificates, sequential reads and work-list setup.

Stop at six minutes or the first failed read, lease, result write or discrepancy.\
Require both winning results from the same node, 40 files, 1,531,349 bytes, two covered claims and 12 empty pairs.\
A pass cannot establish that another node can take over a lease.

## Placement and access

Before each approval, quote the `--pick-only` placement, cores and prices.\
Check `python3 cluster/ops/job.py status` and quote the source, age and node states.\
Defer if placement, available memory, budget or prerequisites differ.

The [program environment](../../../cluster/node/program_job.py) strips `AWS_*` variables.\
Each program needs the AWS CLI and an instance role able to read and list the source prefixes.

The runner also needs permission to upload results and use the `pisot-pieces-table` policy without deletes.\
Check recent `botocore` with `PISOT_AWS_LIB=1` and the startup clock check `require_clock()`.\
These jobs use neither large result pointers nor automatic splitting.

## Second proposal — eight groups

Run `astra-indep-4` only after [the required one-node test](../../../docs/WORK_LIST_JOBS.md#checks-before-the-first-real-use) passes and the results reconcile.\
Preview both nodes and obtain fresh approval.

The [eight items](selected.jsonl) contain 214 certificate files totaling 663,239,121 bytes.\
They include both rows and both endpoint conventions.\
The largest group is 216,281,553 bytes.

| Item | Root | Level two |
|---|---:|---:|
| `t14-A0-L4-m0` | 2 | 12 |
| `t14-A1-L6-m0` | 2 | 8 |
| `t14-B0-L5-m0` | 2 | 14 |
| `t14-B1-L4-m3` | 1 | 0 |
| `t15-A0-L2-m2` | 1 | 0 |
| `t15-A1-L7-m0` | 1 | 0 |
| `t15-B0-L3-m0` | 2 | 0 |
| `t15-B1-L5-m0` | 2 | 0 |

```bash
python3 cluster/ops/job.py start astra-indep-4 \
  --code 0d4fcbcec49a51b4db1a59a7db9b973c8a4ffe83 \
  --workdir analysis/root_coordinate_cuts/indep \
  --program "cloud.py {item_out} {workers} {item}" \
  --items selected.jsonl --item-concurrency 2 --lease-min 15 \
  --node aws-east2 --node aws-west2 --wake 2 --budget 3 --disk-gb 3 \
  --what "Check eight groups of saved certificates across both rows with an independent program." \
  --learn "Do the saved witnesses and all their branches cover each claim in these groups?" \
  --series "This extends the independent review beyond the sample and the four short witnesses."
```

Request two nodes with two simultaneous items each.\
Expect 35–120 minutes and about $0.95–$2.70 combined for compute, with $3 per node as the job limit.\
Allow $0.10 more for requests and transfer.

Check all 47 claims, including 34 at level two, and the 12 listed missing-file pairs in these groups.\
Compare the identity of `fb_t14_B0_L5_m0_c01_23.jsonl` before attributing a finding to a historical line.\
This run cannot settle the other groups.

## Deferred proposal — full corpus

Keep `astra-indep-5` deferred until the eight groups pass.\
Use their measured time and memory to check that one `aws-west2` node can finish within nine hours.\
If the estimate exceeds that window, leave the run deferred and plan smaller stages.

The [full list](full.jsonl) contains 421 items with 11,260 files totaling 11,206,742,735 bytes.\
This is the size of the uncompressed objects in the six listings, including later copies.\
The largest group is 582,255,548 bytes.

- 417 groups have claims.
- `t15-A0-L7-m0` and `t15-B0-L7-m0` have six files and no published root claims.
- `t14-A0-L4-m0-overridden` and `t14-A1-L4-m0-overridden` contain the ten later certificate files from `certsearch-fin-1`.\
  Check them separately so they cannot support claims.

```bash
python3 cluster/ops/job.py start astra-indep-5 \
  --code 0d4fcbcec49a51b4db1a59a7db9b973c8a4ffe83 \
  --workdir analysis/root_coordinate_cuts/indep \
  --program "cloud.py {item_out} {workers} {item}" \
  --items full.jsonl --item-concurrency 16 --lease-min 15 \
  --node aws-west2 --wake auto --budget 6.50 --disk-gb 16 \
  --what "Check all saved certificates in six sources and compare the covered ranges with the published claims." \
  --learn "Does the independent calculation cover every claim and accept the later copies when checked separately?" \
  --series "This extends the eight groups to all saved groups in both rows."
```

Request one node with 16 simultaneous items, keeping the same total parallelism as the earlier plan.\
Estimate 3–9 hours and about $2.22–$6.44 for compute, with a $6.50 job limit.\
Allow $1 more for requests and transfer.

Require 10,050,791 primary certificates for `t = 14` and 2,119,233 for `t = 15`.\
Require another 83,875 checked separately, 1,296 claims and 5,554 missing-file pairs.\
No invalid witness, uncovered range or open listed pair is acceptable.

## What fits under the caps

The parent reported $4.00 remaining on `aws-east2` and $11.93 on `aws-west2`.\
These are planning figures only.\
Check the live balances again before every proposal.

Under [Budget of a job](../../../docs/JOBS.md#budget-of-a-job), each node gets the smaller of its remaining cap and the job limit.\
Job time counts at the hourly rate plus 35%.\
Restarting a node preserves that limit, while restarting a stopped job or using `--retry` renews it.

The [wake check](../../../docs/JOBS.md#wake-nodes) requires spending below 95% of the lower hard or pacing cap before startup.\
With a $30 cap that means below $28.50.\
A positive remaining balance alone does not ensure a node can wake.

- `aws-east2` could use $0.50 for the first job and $3 for the second, leaving $0.50 before other charges.\
  Exclude it from the full run.
- `aws-west2` could use $0.50 for the first job, $3 for the second and $6.50 for the full run, leaving $1.93 before other charges.\
  Only the chosen first node incurs the first limit.

The former $10 per-node plan could exhaust the eastern balance before that job finished.\
Verify that startup, grace, other work and storage costs still fit before seeking approval.

## Estimates and stopping rules

These are planning estimates before live placement.\
The sample took 26 seconds on one machine and 98 seconds on another, with different parallelism.\
I assumed 9–25 milliseconds per certificate on one core, roughly 915 bytes each, and extra time for reading and the slowest item.

For estimating only, I used $0.39 and $0.52 per hour, a 35% margin and ten extra minutes for startup and grace.\
The live preview supersedes those assumptions.\
Requests and transfer are estimates outside the compute limits.

- Abandon on the first reproducible discrepancy, access failure, missing input, or changed hash or size.\
  Keep `inputs.json`, `detail.json` and the failing attempt for diagnosis.
- Reassess if no progress appears for 15 minutes or the fleet sustains more than about 0.5 item completions per second.\
  Respect the shared table limit.
- Stop at the upper time estimate or budget, whichever comes first.\
  Any extension, retry after stopping or different placement needs a fresh proposal.
- Treat a timeout, skipped item, missing result or partial list as undecided.\
  A runner can skip an item after three failed attempts.

## Comparing the result

Use a single complete `winning_results.jsonl` from a finishing node.\
From this directory run the matching check below.

```bash
python3 corpus.py winning_results.jsonl test2.jsonl
python3 corpus.py winning_results.jsonl selected.jsonl
python3 corpus.py winning_results.jsonl full.jsonl
```

The [comparison](corpus.py) rejects missing, repeated, incomplete or mismatched items.\
The manifests pin certificate names and sizes, while the node records each downloaded hash.\
The claims and missing-pair report have pinned hashes before the run.

This checks the saved witnesses against the supplied claims.\
It does not reconstruct the claims from the search or approve a search exclusion.
