# Multi-node plan for the t=14 and t=15 exclusions

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

**Status: stages 0, 1 and 2 have run (2026-12-24 and 2026-12-25), and the claims check has run on the `t=14` and `t=15` results of stages 1a and 1b.**\
"Results so far" below says what ran and what it showed.\
Every result is computed and unreviewed.\
The claims check has not run on stage 2.\
The cost and time figures in the stage descriptions are estimates made before the runs, scaled from Python log times and the speedups recorded in the repository.

## What this plan is for

This plan spends a few node-hours on the t=14 and t=15 root-level exclusions.\
It aims to push them as far as the current method goes.

An exclusion is a certificate that rules out a block of candidate polynomials.\
The Rust search and checker are now much faster than the Python ones.\
Work that used to stall can finish, and several nodes can work at the same time.

The plan does not break the mathematical barrier at t=14, L ≤ 6.\
There the solver finds points that satisfy every constraint of the family, so no multiplier choice and no extra search time can exclude them.\
Only new mathematics can.

## What the faster Rust code helps with, and what it does not

This section says where the speedup pays off, so that compute goes only where it can change a result.

| Work | What removes the bottleneck | Recorded speedup | Helps? |
|---|---|---|---|
| Nearly closed squares at t=14 and t=15 | Rust solver quality | closed cases where Python stalled | yes, a few branches each |
| t=15, L = 2 to 6 at root level | Rust search | about 150 times at root level | yes, it has never been run |
| Finishing level 2 at t=14 | Rust search | about 12 times at level 2 | modestly |
| Polynomial-set sweep over all survivors | Rust search | about 150 times at root level, not measured with large sets | yes, this is the part that splits across nodes |
| Rechecking saved certificates | Rust checker | 47 times fast mode, 11 times exact mode | yes, but Python stays the checker of record |
| t=14, L ≤ 6, squares with a feasible point | nothing | none | no, the barrier is mathematical |

* **A level-2 job is slower to speed up than a root-level job.**\
  Level 2 is where most of the remaining work is.
* **The 3-job benchmark in the repository records about 9 times,** not 50 to 100 times.\
  The root-level parity run records about 150 times.

## Results so far

This section says what the stages did so far, so the plan below can be read against facts.\
A "checked certificate" here means the checker accepted it.\
It does not mean any branch is closed: that needs claims, and only the claims of `t=15` stage 1b are built and checked (see "Stage 2 and the claims check" below).

| Step | Where | Result |
|---|---|---|
| Stage 0: recheck of t=15 | aws-west2 | 436,457 certificates, 0 failed, 117 claims, 0 uncovered, with Python and with Rust (fast and exact) |
| Stage 0: recheck of t=16 | aws-west2 | 1,185,013 certificates, 0 failed, 183 claims, 0 uncovered, with Python and with Rust |
| Stage 0: recheck of t=17 | aws-east2 | 1,257,282 certificates, 0 failed, 153 claims, 0 uncovered, with Python and with Rust |
| Stage 1: gate | gcs-cent1 and aws-west2 | passed on both, 33 steps, 0 failed |
| Stage 1: pilots | pilot 2 on aws-west2 | pilot 1 passed with 28,996 certificates and no claims; pilot 2 (Rust check) passed with the same count |
| Stage 1a: t=14 level 2 and nearly closed squares | aws-west2 | 68 cells, 84,991 excluded, 4,733 survivors in 57 cells, 0 errors; 2 jobs decided nothing (cells 006 and 008) |
| Stage 1a: check | aws-west2 | 6,504,888 certificates, 0 failed, 0 disagreements between fast and exact, 9 min 20 s, about $0.09 |
| Stage 1b: t=15 whole-window root cells | aws-east1, aws-east2, aws-west2, gcs-cent1 | 20 cells split into 4 jobs, all passed; 2,092,309 certificates, 0 failed; 1,526 root survivor entries; 9 to 11 minutes per job |

* **Stage 1b was small.**\
  Its output is about 1.9 GB in all, not the 180 GB first estimated.\
  Splitting it over four nodes was for the dashboard and for speed, not for disk.
* **The Python check was far too slow for stage 1a.**\
  `recheck.py` uses one core: 10 of 68 folders took 75 minutes.\
  The sweep suite (PR #247) now checks with the Rust checker by default and fails closed on any failure, missing line or count that is too low.
* **One cell needs a closer look.**\
  t=14, case A0, L=7, A_1 = 46 was excluded with one leaf per class in 0.0 seconds, although it was closed before only with the baseline's certificate.\
  The claims check `claims-t14-2` covers it: the accepted root claims for `t=14 A0 L=7 mask=0` include `A_1` 46 to 46.\
  A reviewer should still look at it.
* **Open before anything counts:**
  * the claims of stage 2, built with `collect.py` and checked
  * a review of PR #247 by someone other than its author (it was reviewed twice by a fresh reviewer; the fixes are in `cee733f`)
  * ASTRA's review of PR #184

### Stage 2 and the claims check

This section says what stage 2 searched, what the claims check has verified, and what is still unverified.\
Stage 2 retries the survivors of stage 1 with larger sets of helper polynomials, so it can only add exclusions.\
The claims check is the step that makes a result count: it builds the claims and checks each one against the certificates.

| Step | Where | Result |
|---|---|---|
| Stage 2: first jobs `certsearch-stage2-1` to `-3` | `aws-east1`, `aws-east2`, `gcs-cent1` | all three ended `INCOMPLETE` at the 150-minute cap; 35 of 96 cells finished, 0 failed steps; the check step was skipped |
| Stage 2b: the 61 unfinished cells, dealt again | `aws-east1`, `aws-east2`, `gcs-cent1` | `certsearch-stage2b-2` passed with its exact re-check; `certsearch-stage2b-1` ended `INCOMPLETE` at the 120-minute cap with 11 cells unfinished; `certsearch-stage2b-3` stopped at 7 of 23 steps when `gcs-cent1` was powered off at about 22:27 UTC, by a cause not found |
| Stage 2 yield | read-only count on the nodes | about 11.6% of 536 retried survivors closed (62), counted during the first jobs; computed and not checked |
| Claims check `claims-stage1b-1` | `aws-east1` | passed: 255 claims from 7,896 result files, 0 uncovered; 2,092,309 certificates, 0 failed; Rust engine, all four `certsearch-stage1b-*` sources, `t=15` only |
| Claims check `claims-t14-1` | `aws-east1` | failed at the merge step, before anything was checked: `certsearch-stage1a-1` and `certsearch-fin-1:fin/results` hold different copies of 10 level-2 cells |
| Claims check `claims-t14-2` | `aws-east1` | passed with `--first-wins`: 974 claims from 12,130 result files, 0 uncovered; 12,170,024 certificates, 0 failed; `t=14`, `t=15` and level 2; about $0.71 |

* **"Given up after 3 crashes" in the job list is the same `INCOMPLETE` ending (fixed since).**\
  At the time of stage 2, a sweep that ended `INCOMPLETE` (exit `4`) was counted as a crash and retried 3 times.\
  `program_job.py` now maps program exit `3` and `4` to `78`, so `job_loop.py` leaves such a job alone at once without retrying (`docs/JOBS.md`, "Program jobs").\
  `certsearch-stage2-1` ended `INCOMPLETE` on its first start, at the 150-minute cap, then was started again 3 times.\
  Each restart ended `INCOMPLETE` within about a minute with the same 35 steps and 0 failed, and the node then gave the job up.\
  `certsearch-stage2b-1` did the same: 4 starts, last status 4, 24 steps, 0 failed.\
  Read from the jobs' `program.json` and `program.log` in S3 on 2026-12-25.\
  Nothing crashed, but the restarts did no new work.
* **The code of the claims check is PR #258.**\
  `claims-stage1b-1` and `claims-t14-1` ran from `runs/claims-1`, which is the head `e924d41` of `feat/certsearch-claims-step`.\
  `claims-t14-2` ran from `runs/claims-2`, which is the head `caf1837`; it adds `--first-wins`.\
  The PR is a draft and the code has been reviewed once by a fresh reviewer, before `--first-wins`.
* **`--first-wins` lets the first source decide a name clash.**\
  The two runs of the 10 cells have the same result counts and different certificates.\
  The first `--source`, `certsearch-stage1a-1`, owns those 20 files, and the `certsearch-fin-1` copies are left out and listed in the report.
* **The report carries notes for the reviewer.**\
  632 root jobs at `t=14` and 4,004 at `t=15` excluded an `A_1` value with at most one certificate each ("thin exclusions").\
  5,554 claimed (`A_1`, class) pairs of `t=15` have no result file with a certificate file that excludes them, so they are covered only because the checker found their patterns empty.\
  The checker accepted all of them, but a reviewer should look at them.
* **Level 2 is not closed.**\
  355 (cell, mask, `A_1`) entries have accepted claims, and all 355 still have an open `A_2`.
* **Not covered by any claims check yet:**
  * the stage 2 and 2b results, which are in S3 (about 36 GB over six jobs) but have not been used as sources
* **About 27 cells were never searched** (11 from `certsearch-stage2b-1` and 16 from `certsearch-stage2b-3`).\
  Finishing them is not recommended before the claims check covers the stage 2 results.
* **Spend for stage 2 and 2b was about $7 over three nodes.**\
  The last claims check, `claims-t14-2`, cost about $0.71 of node time on `aws-east1`, and the two before it cost less.\
  All four cloud nodes are stopped.

### Things learned about the machines

* **`test.sh ... end` powers the node off.**\
  Plan a restart before the next run on it.
* **`job.py wake` starts only nodes with `WAKE=auto`.**\
  `cluster/ops/start.sh NODE --yes` powers a node on.
* **Another session can power nodes off between runs.**\
  aws-east1 and gcs-cent1 were stopped in the middle of a job once.\
  Starting the node again resumed the job.
* **aws-east2 needs `m4` installed to build the Rust checker.**\
  Its first start of a job failed to build `certcheck-fast` once, for a reason not found, and a retry worked.\
  Its cluster file holds `PISOT_HOLD=0` (read on 2026-12-25).
* **`test.sh` refuses a node that takes jobs** (`PISOT_JOBS` set), so a recheck and a program job needed the setting switched between them.\
  `job.py start <id> --recheck FOLDER --node <node>` now starts a recheck on such a node (`docs/JOBS.md`).
* **All four cloud nodes were stopped** after stage 1b.\
  What runs now is in `docs/FLEET.md` and the live feeds, not here.

## The nodes

A node is a machine that takes jobs.\
This section lists what the plan uses, so that each job has a place.

This table says only what each node is used for here.\
Sizes, prices and states are in `docs/FLEET.md`, which is made from `docs/fleet.json`.

| Node | Used here |
|---|---|
| `aws-east1` | recheck, then a sweep job |
| `aws-east2` | a sweep job |
| `aws-west2` | a sweep job |
| `gcs-cent1` | the pilot and completion job |
| `oci-big-1` | a sweep job, once it exists again; it is torn down, and it cannot exist while the Oracle small group does |
| `oci-e5-ad1`, `oci-e3-ad2`, `oci-s3-ad1` | not used |
| `oci-free-micro` | not used; the micro runs the orchestrator |
| `local-pc` | not used, it is kept light |

* **Sizes and prices** are in `docs/FLEET.md`.\
  They were copied here once and drifted: `aws-west2` read $0.40 here and $0.52 there.
* **Settings:** the cluster files of `aws-east2` and `gcs-cent1` were read on 2026-12-25.\
  `aws-east2` has `PISOT_HOLD=0`.\
  `gcs-cent1` has `PISOT_HOLD=1` and sets `PISOT_JOBS`, the work queue and the status feed.\
  The others were not read again, and a cluster file can be out of date, so the live node settings are checked first.
* **Budgets:** $30 per node, $200 for AWS in total and $300 for Google in total.\
  `job.py wake` refuses to start nodes if the fleet's modelled spend plus their remaining budgets would pass $200.

## The stages

Each stage has its own approval.\
A stage that fails its gate stops the plan.

| Stage | What | Nodes | Estimate |
|---|---|---|---|
| 0. Recheck | Check the saved t=15 certificates again, where the files already are | 1 | about 15 minutes, under $1 |
| 1. Pilot, then completion | Gate, then one pilot cell, then the nearly closed squares, t=15 at L = 2 to 6, and level 2 at t=14 | 1 | 3 to 6 node-hours, about $3 to $5 |
| 2. Polynomial-set sweep | The sets below, over all t=14 and t=15 survivors | 3 to 4 | 6 to 15 node-hours, about $5 to $12 |

* **Total:** about $9 to $18 (an estimate), well under $30 on any node.
* **Stages 1 and 2 may run at the same time,** because stage 2 results count as provisional until the stage 1 gate has passed.\
  If the gate fails, the cost at risk is the sweep's $5 to $12.
* **The recheck of t=14** already passed on 2026-12-24 with both checkers, so it is not repeated here.

### Stage 0: recheck of t=15, with the data left where it is

A recheck verifies saved certificate files again with the exact checker.\
It changes no result and counts toward nothing.\
The files are large, so no step here sends them through the owner's laptop (see "Where the data lives").

* **Input:** the t=15 folder on the node that made it, aws-west2, if it is still there.\
  It is copied inside that node into `$DATA/recheck_inputs/`, which sends nothing over the network.
* **Tie to the archive:** the run records the name, size and sha256 of every input file in `inputs.txt`.\
  These are compared with the same files in the WSL archive.\
  That comparison reads the archive on the laptop and sends nothing out.
* **Command:** `./test.sh aws-west2 start --recheck <folder> ...`, then `wait`, then `end`.\
  The copy inside the node needs its own approval.
* **If the folder is gone or does not match the archive:** copy it from another node through S3, never up from the laptop, and ask first.
* **A different node** is a mild extra, not a requirement.\
  It guards against faults local to one machine, such as a bad disk or an edited checker.\
  The hashes of the files and of `certify2.py` are the main protection.
* **Second opinion:** the Rust checker on the same folder, with `--certs`.
* **Checker of record:** `certify2.py`.\
  The Rust checker is faster and has been reviewed once, not independently.

### Stage 1: pilot, then completion

A pilot is one small run that proves the setup before the big one.\
The gate is the Rust search's own self-check against the exact judge.

1. **Gate** on the exact commit and binary, with and without `CERTSEARCH_SEED=0`.
2. **Pilot:** one cell, then the `certify2.py` recheck of its output, on a different node if one is free.
3. **Completion, in this order:**
   * t=15, L=7: 10 branches left (A0 7, A1 1, B0 2).
   * t=14, L=7, A0: A_1 = 46, closed so far only with the baseline's certificate.
   * t=14, L=6: 19 branches.
   * t=15, L = 2 to 6 at root level: never run, and expected to leave open squares as at t=14 (inferred).
   * t=14 level 2: L=4 has 11 of 113 branches done, and L=3 and L=2 have none.

**Scale-up gate after the pilot:**
* the gate passes with and without `CERTSEARCH_SEED=0`
* wrong-trace controls fail, as they should
* every Python exclusion in the pilot cells is kept
* `certify2.py` reports 0 failed and 0 uncovered

### Stage 2: polynomial-set sweep

A polynomial set is the list of auxiliary polynomials the search combines into a certificate.\
Different sets move the exclusion line a little.\
This stage tries more of them on every survivor.

| Set group | State | Priority |
|---|---|---|
| q_14, q_18, q_17, q_19 | the run stopped after 5 of 25 jobs | high |
| q_30, q_42 | the run stopped after 4 of 169 jobs | high |
| composites of small degree: N = 34, 42, 66, 70, 75 | showed violations on a float screen only | medium |
| the same sets at level 2 | never tried | medium |
| q_11 | already won 2 of 27 at t=14, L=6 | done |

**Left out because the data say they are unlikely to help:**
* larger node caps, because jobs were not node-limited
* prime N above 30, because the margins grow with degree
* the three mod 3 and mod 4 pair relations, which won 0 of 25
* PSD and Toeplitz conditions, which were ruled out by construction

## How the work is split and checked

This section says how jobs share the nodes and how the results come back together.\
It matters because a wrong exclusion that arrives fast is worse than a right one that arrives slowly.

* **One program job per node.**\
  A program job runs on one node, so 3 or 4 parallel nodes means 3 or 4 jobs in one series.\
  Each job is pinned with `--node` and given its own shard file.
* **Shards:** split by (t, case, L, mask, A_1).\
  Whole-window jobs left serial tails, so the shards are small.
* **Dashboard:** each job appears as its own test-run box.\
  The program writes `run.json`, `stages.json` and `results.jsonl` itself, as `docs/JOBS.md` describes, so its cells fill in.
* **Merge:** each job's `out/` folder is copied to S3 by the harness.\
  A node pulls them from S3 into one folder per t, runs `collect.py`, and rechecks the union there.\
  Nothing is merged on the laptop.
* **What is pinned for reproducibility:**
  * the `runs/<id>` commit
  * the binary's sha256
  * the `certify2.py` sha256
  * the numpy and scipy versions
  * every `CERTSEARCH_*` switch
  * the set list, the node cap and the hash of the windows file

## Where the data lives

The certificate files are large, and the owner's internet upload is slow.\
So the plan keeps the data in the cloud and moves only small reports to the laptop.

| What | Size | Where it is |
|---|---|---|
| all certificate files from the t=14 to t=17 runs | about 5.8 GB raw, 2.3 GB packed | node disks and WSL archives |
| t=14 archive (gcs-cent1) | 1,018 MB | WSL archive |
| t=15 and t=16, L = 9, 8, 7 archive (aws-west2) | 385 MB | WSL archive |
| t=16, L = 11, 10 and t=17, L = 8 archive (aws-east1) | 249 MB | WSL archive |
| t=17, L = 11, 10, 9, 7 archive (aws-east2) | 174 MB | WSL archive |

* **Rule:** no step sends certificate files up from the laptop or pulls a whole `out/` folder down to it.
* **Run checks where the files are,** tied to the archive by the sha256 of each file.
* **If files must move between nodes,** they go through S3.\
  A transfer inside AWS costs about $0.02 per GB between regions, and from AWS to Google about $0.09 per GB (rough figures, not checked against current prices).
* **Merges and rechecks run on a node.**
* **Only these come back to the laptop:** `report.md`, `recheck_result.json`, `stages.json` and `run.json`.
* **Each proposal says in advance** how much data a step would send or fetch through the laptop.

## What has to be built first

The sweep cannot start until this code exists.

1. **A sweep suite in `rust/certsearch/suite.py`.**\
   It has `gate`, `bench`, `parity` and `fin` now.\
   `fin` retries t=14 survivors with fixed sets, so it does not do this job.
2. **A review of that suite by someone other than its author,** then merge.
3. **Current node code and `PISOT_JOBS` on each node that takes a program job.**\
   `cluster/ops/update.sh` does the first, and the cluster file does the second.
4. **A `runs/<id>` branch** with the program and its data, never merged.

## Risks

* **Fast wrong answers.**\
  The search proves nothing by itself.\
  Only checked certificates count, so every output goes through `certify2.py` with claims, not through `certcheck --files`, which checks no claims and still prints "all claims covered".
* **The gate is thin.**\
  The exact-judge gate covers one unit, because `units1.json` has a single trace-2 unit.\
  More units are needed.
* **Untested changes.**\
  Changes 15 to 18 and leaf mode have had no comparison run since the Newton loop changed.
* **The checkers disagree in one known case.**\
  A record `certcheck` accepts and `certify2.py` refuses.\
  `certify2.py` stays the checker of record.
* **One model made everything.**\
  The derivation, both searches and both checkers came from the same model family.\
  ASTRA should review Theorems 1 and 2 and section 10 before any result becomes a cap.
* **t=15 is weaker than t=14.**\
  The smallest L closed in all four cases is 7 at t=14 and 8 at t=15.

## Approvals

Each of these needs a yes from the repository owner before it happens.

* the sweep suite PR, and its review
* staging certificate folders onto a node
* starting any node
* each stage's start, with its budget
* adding a result as a cap

**Defer option:** hold stage 2 until ASTRA has reviewed PR #184.\
Stages 0 and 1 do not depend on it.

## Not checked

* live node state beyond "stopped" for the three AWS nodes
* the live settings of the Oracle nodes and of the Google node; only the `aws-east2` and `gcs-cent1` cluster files were read, on 2026-12-25
* the Rust source and the mathematics
* every cost and time figure, which is an estimate
* whether `test.sh` accepts a node that has `PISOT_JOBS` set
* whether the original certificate folders are still on the stopped nodes, which needs a node to be powered on to see
* whether the nodes' S3 access allows copies from one node to another
