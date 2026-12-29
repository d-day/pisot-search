# Proposed checks after the watch run

I recommend `astra-indep-4` first.\
It tests whether two AWS nodes can read and check larger groups, including level-two claims.\
Defer `astra-indep-5` until the first run settles and the parent has a measured rate.

## Placement and approval

Both commands use `49a85f69` on `runs/astra-indep-4`.\
Neither has run.\
The parent must preview each separately under the [proposal rule](../../../docs/TEST_RUNS.md#before-you-start-propose-then-wait).

- Add `--pick-only` to the proposed command and quote the placement, cores and hourly prices.
- Check `python3 cluster/ops/job.py status` and quote the source, age and node states.
- Confirm an approved work-list test on one node has already succeeded, as required for first use in [the work-list notes](../../../docs/WORK_LIST_JOBS.md#checks-before-the-first-real-use).\
  `astra-indep-3b` tested storage on one node without a work list.
- Ask for approval of that single run and cost.\
  Defer if the placement, available memory, budget or prerequisites differ.

Restrict both runs to `aws-east2` and `aws-west2`.\
The [program environment](../../../cluster/node/program_job.py) strips `AWS_*` variables.\
Each program needs the AWS CLI and an instance role able to read and list the source prefixes.

The runner also needs permission to upload results and use the `pisot-pieces-table` policy without deletes.\
Check recent `botocore` with `PISOT_AWS_LIB=1` and the startup clock check `require_clock()`.\
These jobs use neither large result pointers nor automatic splitting.

## Eight groups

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
  --code 49a85f695253cd8e38f81cc7134c9c314f8600de \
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

## Full corpus

The [full list](full.jsonl) contains 421 items with 11,260 files totaling 11,206,742,735 bytes.\
This is the size of the uncompressed objects in the six listings, including later copies.\
The largest group is 582,255,548 bytes.

- 417 groups have claims.
- `t15-A0-L7-m0` and `t15-B0-L7-m0` have six files and no published root claims.
- `t14-A0-L4-m0-overridden` and `t14-A1-L4-m0-overridden` contain the ten later certificate files from `certsearch-fin-1`.\
  Check them separately so they cannot support claims.

```bash
python3 cluster/ops/job.py start astra-indep-5 \
  --code 49a85f695253cd8e38f81cc7134c9c314f8600de \
  --workdir analysis/root_coordinate_cuts/indep \
  --program "cloud.py {item_out} {workers} {item}" \
  --items full.jsonl --item-concurrency 8 --lease-min 15 \
  --node aws-east2 --node aws-west2 --wake 2 --budget 10 --disk-gb 12 \
  --what "Check all saved certificates in six sources and compare the covered ranges with the published claims." \
  --learn "Does the independent calculation cover every claim and accept the later copies when checked separately?" \
  --series "This extends the eight groups to all saved groups in both rows."
```

Request two nodes with eight simultaneous items each.\
Estimate 3–10 hours and about $4–$12.50 combined for compute, with $10 per node as the job limit.\
Allow $1 more for requests and transfer.

Require 10,050,791 primary certificates for `t = 14` and 2,119,233 for `t = 15`.\
Require another 83,875 checked separately, 1,296 claims and 5,554 missing-file pairs.\
No invalid witness, uncovered range or open listed pair is acceptable.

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
python3 corpus.py winning_results.jsonl selected.jsonl
python3 corpus.py winning_results.jsonl full.jsonl
```

The [comparison](corpus.py) rejects missing, repeated, incomplete or mismatched items.\
The manifests pin certificate names and sizes, while the node records each downloaded hash.\
The claims and missing-pair report have pinned hashes before the run.

This checks the saved witnesses against the supplied claims.\
It does not reconstruct the claims from the search or approve a search exclusion.
