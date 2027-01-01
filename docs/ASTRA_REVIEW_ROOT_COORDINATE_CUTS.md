# Review request for GPT-6.3-Astra: the root-coordinate certificates (t = 14 and 15)

*Prepared 2026-12-26 on `main` at `6770102` (after PRs [#258](https://github.com/d-day/pisot-search/pull/258) and [#434](https://github.com/d-day/pisot-search/pull/434)).*\
*Refreshed 2026-12-28 on `main` at `288150b`.*\
*Principal investigator: Drew (`d-day`). Author of the claim under review: Fable (with Claude agents).*\
*Updated 2026-12-28: the claims check was run again as `claims-t14-8`, after the checker changed ([PR #625](https://github.com/d-day/pisot-search/pull/625)). The earlier run, `claims-t14-7`, is kept below as history.*\
*Also updated 2026-12-28: "Where this review sits" is new, and the status of the other reviews under "Background" is current.*\
*Drew asked on 2026-12-28 for an independent re-implementation: see "The re-implementation we ask for" and "The cluster is there to use".*

## What we are asking

The search has to rule out a very long list of candidate polynomials.\
A certificate rules out a whole block of them at once, and an exact checker re-does every certificate in exact arithmetic.\
A block counts as ruled out only if a checker accepted its certificates.

Please review, independently, the mathematics behind these certificates: the inequality (`DERIVATION2.md`), the exact checker `certify2.py`, and the two Rust ports that accepted the claims below.\
Nothing here has had an independent mathematical review.\
`DERIVATION2.md` §15 says so itself: "Nothing here is reviewed."

Please do not rely on Fable's conclusions, its test results or its summaries, including the ones in this file.\
Work from the statements and the code.

These exclusions do not feed the production caps ([PR #184](https://github.com/d-day/pisot-search/pull/184) is additive).\
A gap you find changes no live search today.\
It would stop anyone from using these exclusions later.

## The re-implementation we ask for

The most useful review is a second implementation, written without reading the first.\
If two programs written independently agree on every certificate, one program's bug is unlikely to be in the other.\
Nobody has done this yet.

Please work in this order:

1. **Derive first.**
   From the statements in `DERIVATION2.md` §1 to §10, derive the inequality yourself before you read the proofs.\
   Note each place where you disagree or cannot follow.
2. **Write your own checker.**
   It takes one certificate and decides, in exact arithmetic, whether it is valid.\
   Do not copy or import `certify2.py`, `rust/certcheck`, `rust/certcheck-fast` or anything under `gen/`, including `Pat.constraint`.\
   Take only the file format of a certificate from them.
3. **Write your own coverage step (§8 to §10).**
   Decide yourself which patterns exist for each `(A_1, class)`, and when a set of certificates covers them.\
   This includes the 5,554 `t = 15` pairs that count as covered by empty patterns.
4. **Compare.**
   Run your checker on real certificates and compare its answers with the claims check.\
   Every difference is a finding until it is explained.
5. **Try to break both.**
   Change accepted certificates (a coefficient, a class, a dropped pattern) and see which program still accepts them.\
   Report each case where one program accepts and the other does not.

Where to start small:

- **A sample in the repository:** [certs/sample_t14_L8.tgz](../analysis/root_coordinate_cuts/certs/sample_t14_L8.tgz), the cell `t = 14`, `L = 8`: 148 certificate files and 32 claims, 2.7 MB packed.
- **The watch item:** `t = 14`, `A0`, `L = 7`, `A_1 = 46` (item 6 below).
- **The full set:** about 5.8 GB of JSON lines in S3; the README says where ([analysis/root_coordinate_cuts/README.md](../analysis/root_coordinate_cuts/README.md)).

What to send back:

- **Your program,** on a branch, with its tests.
- **The differences** between your answers and the claims check, with the certificates they concern.
- **The run record:** which jobs ran, on which cells, and how long they took.

## Where this review sits

This review is "Step 0" of the plan for the `t = 14` row, [docs/T14_FABLE_PLAN.md](T14_FABLE_PLAN.md).\
That plan is only a plan: as last updated on 2026-12-27, nothing in it has been run, and nothing in it is switched on.

- **What depends on this review:** the plan's whole-cell closures (Step 2), `E_1` prefix skips (Step 3) and level-2 prefix skips (Step 4).
- **What using them would be:** a change to the proof path, which needs Drew's approval.
- **What the plan asks first:** a review of Theorems 1 and 2 and of §10 before any result becomes a cap.\
  This brief asks for more than that: all of §2 to §15.
- **Where it is tracked:** [docs/ASTRA_REVIEW_QUEUE.md](ASTRA_REVIEW_QUEUE.md) lists this review as outstanding (issue `#215`).

## What changed on 2026-12-28

The exact checker learned one more fact about the auxiliary polynomials.\
Some of them are mirror images of each other under `y -> 4 - y`: `c7(4 - y) = -c14(y)`, and the same for `c5`/`c10`, `c9`/`c18`, `c11`/`c22`, `c13`/`c26`, `c15`/`c30` and `c21`/`c42`.\
`c8`, `c12`, `c16`, `c20`, `c24`, `c28` and `c36` are their own mirror images; `c17` and `c19` have none.

- **Why:** four retry cells were stopping with "empty cell without a certificate".\
  The float search had a certificate for each; the exact checker refused it because the bound was a tiny positive number instead of exactly 0.
- **What the checker does now:** `LinForm::upper` is the least of the old bound and a bound that writes one polynomial of a mirror pair in the roots of the other.\
  The old bound is always one of the candidates, so nothing the checker accepted before is refused now.\
  The coverage of `A_1` by empty sums keeps the old bound.
- **Where to read it:** the "Mirror images" paragraph of `DERIVATION2.md` §9, and `Table::refl` and `LinForm::upper` in `rust/certcheck/src/table.rs` (the same code is in `rust/certcheck-fast/src/table.rs`).
- **Review so far:** `gpt-6.3-astra` at high effort reviewed [PR #625](https://github.com/d-day/pisot-search/pull/625) before it merged.\
  It re-derived the pair list from the polynomials, confirmed the identity and the pair accounting, and found no way for the fast path to accept an invalid certificate.\
  Its two conditions (a direct regression test and documentation fixes) were met.\
  That review covered the change only, not the rest of this brief.
  The identity was first derived by Fable, so a review of it by someone else is still welcome.
- **Retry search:** the four retry cells were searched again (`retry-mirror-1`, up to 20,000,000 solves per set).\
  All four finished without an error and none excluded its cell: every set ended with a feasible pattern left, so no exclusion rests on them.

## What was checked, and what came out

A claims check (`rust/certsearch/claims.py`, run `claims-t14-8`) built one claim per range of first coefficients `A_1` and had the checker accept every claim.\
The earlier run, `claims-t14-7`, built the same number of claims but ended `INCOMPLETE`; its history is under "How the runs ended".\
The full reports are [claims-t14-8](../analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt) and [claims-t14-7](../analysis/root_coordinate_cuts/certs/claims-t14-7/claims_report.txt).

| | t = 14 | t = 15 |
|---|---:|---:|
| claims | 1,040 | 256 |
| certificates checked | 10,050,791 | 2,119,233 |
| failed | 0 | 0 |
| claims not covered | 0 | 0 |

- **Verdict of `claims-t14-8`:** `PASSED` (exit status `0`): 1,296 claims checked, 0 uncovered; 12,170,024 certificates checked, 0 failed.\
  The report says: "Computed, unreviewed; this says which claims the checker accepted, not that any window is closed."
- **Pairs alive at t = 14, L = 2..9:** 31,872 before, 355 after (L = 2: 59, 3: 101, 4: 103, 5: 74, 6: 18, 7 to 9: 0).
- **What was settled, not closed:** 4 retry searches and 2 undecided root cells that had ended with an error are now `RETRY SETTLED`: a retry source re-ran them without an error.\
  Their `A_1` values stay alive and uncertified, so no exclusion rests on them, and none of them closes a window.\
  `claims-t14-7` stopped at exactly these items (`INCOMPLETE`).
- **Accepted by:** `certcheck-fast` in mode `both` (see "Which tools checked the claims"), not by `certify2.py`.
- **Same claims as before:** the numbers in the table are the same as in `claims-t14-7`, and the report differs from the earlier one only in the verdict, the commit, the checker hash and the `RETRY` lines.\
  The hash of the claims file differs, and the claim files were not compared line by line.
- **Where the certificates are:** in S3, in the output of six earlier sweep jobs, not in git (see "Where the certificates are").

## Where the certificates are

The certificates are the files the checker accepted, one line each.\
They are not in git, and the claims run did not save them in its own output.\
They are in the job bucket, in the output of the sweep jobs that found them.

The claims run read six sources.\
Each source is a job output under `queue/test-runs/<id>/out/` in the bucket:

| Source job | Folder read | GB pulled |
|---|---|---:|
| `certsearch-stage1a-1` | `sweep/cells` | 6.51 |
| `certsearch-fin-1` | `fin/results` | 3.28 |
| `certsearch-stage1b-1` | `sweep/cells` | 0.44 |
| `certsearch-stage1b-2` | `sweep/cells` | 0.45 |
| `certsearch-stage1b-3` | `sweep/cells` | 0.47 |
| `certsearch-stage1b-4` | `sweep/cells` | 0.49 |

- **What was pulled:** only the result files and certificate files of each folder.
  The 12,130 result files the claims were built from come from these six folders after the merge.
- **Three retry sources:** `certsearch-cap-1`, `certsearch-compare-7` and, new in `claims-t14-8`, `retry-mirror-1` (`compare/rust`, only `fb_*.res.json`).
  They settle retry errors, and their results are not certified: they never exclude or claim anything.
- **The run's own output:** `queue/test-runs/claims-t14-8/out/` (and `claims-t14-7/out/` for the earlier run).
  It holds `claims_report.json`, `claims_report.txt`, `claims/` (the four claim files and `windows.json`) and `bin/certcheck-fast`.
  `program.json` and `program.log` (about 2 GB each run, mostly one `GAP` line per certificate) sit next to `out/`.
  Only the text reports are in git.
- **The working copies:** `claims-t14-7` linked the merged files into `claims_data` on `aws-east1`; `claims-t14-8` pulled the six sources again on `aws-west2`.
  Both nodes are parked, not deleted.
  Nobody checked whether the folders are still on their disks, and nothing depends on them, because they were copies of the six sources.
- **Checked on 2026-12-27 and again on 2026-12-28:** all six sources and the retry sources still exist in S3, with files in them (11.65 GB for the six, by the run's own count).
  The count of certificate files was not compared with the 12,130 result files, and no file was hashed again.
- **No deleted disk is a source:** none of the frozen disks removed on 2026-12-27 is an input of this run.

## How the runs ended

### `claims-t14-8` (2026-12-28): `PASSED`

| | |
|---|---|
| Job | `claims-t14-8`, a program job on `aws-west2` |
| Program | `rust/certsearch/claims.py` at commit `4b0e114` (ref `runs/claims-8`: `main` plus the windows file) |
| Exit status | `0` (`PASSED`) |
| Starts | 1 |
| Wall clock | 35 min 41 s, 2026-12-28 08:25:08 to 09:00:49 UTC |

- **Checker:** `certcheck-fast`, mode `both`, built from that commit, so it includes the mirror-image bound; sha256 `85fec3a6...5e30543`.\
  `claims-t14-7` used `b8e0e3a4...f32184d`.
- **Disk:** declared `--disk-gb 30`.\
  The six sources hold 11.65 GB; the run's pre-flight asked for 13.97 GB and found 69.9 GB free.
- **`inspect` step:** 12,130 result files, 0 problems, 0 masks or cells not finished.
- **`RETRY SETTLED`:** the 2 undecided root cells (`006-t14-A1-L6-root-m0`, `008-t14-B0-L6-root-m0`) and 9 retry files at `t = 14` (first named: `fb_t14_A1_L2_m0_c00_8.res.json`).\
  The retry sources add no exclusion and their results are not certified; the `A_1` values stay alive.
- **Unchanged lines:** the notes about `--first-wins` (20 files left out; their 83,875 certificates were checked: 0 failed), thin exclusions (632 at `t = 14`, 4,004 at `t = 15`), the watch item and the 5,554 `t = 15` pairs without a certificate file are the same as before.
- **Cost:** about 36 min of node time at `$0.40` an hour, plus cross-region transfer that was not measured.

The program arguments were those of `claims-t14-7` with one more retry source:

```
claims.py {out} --workers {workers} --t 14 --t 15 --level2 --first-wins
  --windows data/windows_t14_6.json
  --source certsearch-stage1a-1 --source certsearch-fin-1:fin/results
  --source certsearch-stage1b-1 --source certsearch-stage1b-2
  --source certsearch-stage1b-3 --source certsearch-stage1b-4
  --retry-source certsearch-cap-1 --retry-source certsearch-compare-7
  --retry-source retry-mirror-1
```

### `claims-t14-7` (2026-12-26): `INCOMPLETE`

The run read every source and checked every claim it built.\
It stopped with exit status `4`, which means "ran to the end, but not every claim could be settled".\
That is not a failure of the check: it found 0 failed certificates and 0 uncovered claims.

| | |
|---|---|
| Job | `claims-t14-7`, a program job on `aws-east1` |
| Program | `rust/certsearch/claims.py` at commit `03c85cf` (ref `runs/claims-6`) |
| Exit status | `4` (`INCOMPLETE`) |
| Job list | `stopped`, `GIVEN UP` |
| Starts | 2 |
| Wall clock | 33 min 9 s, 2026-12-26 07:53:25 to 08:26:34 UTC |

- **Exit statuses of `claims.py`:** `0` passed, `3` failed, `4` incomplete.
  The job runner leaves `3` and `4` alone at once (no retry), so the job list shows `GIVEN UP`.
  `job.py start claims-t14-7 --retry` would run it again ([docs/JOBS.md](JOBS.md)).
- **Start 1 (07:53 to about 08:00 UTC) failed on disk:** it stopped with `not enough disk` while copying `certsearch-stage1b-2`, with 0.3 GB free of the 0.5 GB it needed.
  The job declared `disk_gb: 0`, so the node did not reserve space.
- **Start 2 (08:00:15 to 08:26:34 UTC) ran to the end:** it began with 70.6 GB free, and the free space stayed flat over the first sources, so it seems to have reused the copies of start 1.
  What freed or added about 60 to 70 GB of disk between the two starts was not found.
- **Cost:** about $0.35 of node time at `$0.63` an hour, which is an estimate from the fleet file.

#### Why it was `INCOMPLETE`

Two items stopped the verdict from being `PASSED`.\
Both leave their `A_1` values alive, so no exclusion rests on them.

- **One cell with an undecided job:** `006-t14-A1-L6-root-m0` of `certsearch-stage1a-1`.
  Its search ended with `RuntimeError('empty cell without a certificate ...')`.
- **Four retry files that ended in an error:** at `t = 14`, among them `fb_t14_A1_L2_m0_c00_8.res.json`, `fb_t14_A1_L6_m0_c11_36_w.res.json` and `fb_t14_B1_L4_m0_c11_15.res.json`.
  The report text names three of the four; this brief does not name the fourth.

Other lines of the report that a reviewer should know:

- **Left out by `--first-wins`:** 20 files of `certsearch-fin-1` differ from, or are missing in, the copy in `certsearch-stage1a-1`.
  The first source owns the name.
  The 83,875 certificates of the left-out files were also checked: 0 failed.
- **`RETRY SETTLED`:** 1 undecided job (`008-t14-B0-L6-root-m0`) and 5 retry files had only errors that a retry source re-ran without error.
  Their `A_1` stay alive, and the retry results are not certified.
- **Thin exclusions:** 632 root jobs at `t = 14` and 4,004 at `t = 15` excluded `A_1` values with at most one certificate per excluded `A_1`.
  The checker accepted them; the report lists them for a closer look.
- **`t = 15` without certificate files:** 5,554 claimed `(A_1, class)` pairs (item 5 below).

The job's program arguments were:

```
claims.py {out} --workers {workers} --t 14 --t 15 --level2 --first-wins
  --windows data/windows_t14_6.json
  --source certsearch-stage1a-1 --source certsearch-fin-1:fin/results
  --source certsearch-stage1b-1 --source certsearch-stage1b-2
  --source certsearch-stage1b-3 --source certsearch-stage1b-4
  --retry-source certsearch-cap-1 --retry-source certsearch-compare-7
```

## What to read

| File | What it is |
|---|---|
| [analysis/root_coordinate_cuts/DERIVATION2.md](../analysis/root_coordinate_cuts/DERIVATION2.md) | The inequality, step by step (§15: what is not rigorous) |
| [analysis/root_coordinate_cuts/certify2.py](../analysis/root_coordinate_cuts/certify2.py) | The exact checker of record |
| [rust/certcheck/](../rust/certcheck/) | Rust port of the exact checker |
| [rust/certcheck-fast/](../rust/certcheck-fast/) | Fast Rust checker that accepted the claims |
| [analysis/root_coordinate_cuts/gen/collect.py](../analysis/root_coordinate_cuts/gen/collect.py) | What counts as an exclusion, and the `A_1` windows |
| [analysis/root_coordinate_cuts/README.md](../analysis/root_coordinate_cuts/README.md) | The cells, the evidence and the limits |

## The parts most in need of review

1. **Theorems 1 to 4 and the certificate inequality (§2 to §9).**
   Are they correct as stated?
2. **Pattern coverage (§10).**
   A coverage error was found there on 2026-12-23 ("the class of a child"), by the author, not by a test.
   An independent re-implementation of §8 to §10 is the proper review.
3. **The generator and the checker share code.**
   `gen/rootgen.py` builds its float model from the same `Pat.constraint` that the checker uses.
   A wrong constraint there would be wrong in both.
4. **Certificate trees that declare q_8, q_12, q_16 or q_24.**
   They went through fewer real-unit tests than q_5 and q_7 (§12).
5. **Patterns that are empty without a certificate.**
   At t = 15, 5,554 claimed `(A_1, class)` pairs have no result file with a certificate file.
   They count as covered only if the checker finds their patterns empty without one.
   Is that step sound?
6. **One watch item: t = 14, A0, L = 7, `A_1` = 46.**
   One certificate per class excluded it in 0.0 s, and the claims check asked for a closer look.
   The baseline's own certificate also excludes it.
7. **Level 2 (§13) and the residues modulo 3 and 4 (§14).**
   Section 14 follows a suggestion of yours (ASTRA's stage 3).
   Please keep that attribution.

Section 15 lists the other limits of the derivation.

## Which tools checked the claims

The claims were accepted by Rust programs, not by `certify2.py`.\
So a bug in a port could accept a certificate that `certify2.py` would reject.

- **`certify2.py`:** the exact checker of record, in Python.
- **`rust/certcheck`:** an exact port of `certify2.py`, checked against a test corpus (`rust/certcheck/corpus`).\
  Since 2026-12-28 it also uses the mirror-image bound described above.
- **`rust/certcheck-fast`:** a faster checker, 18 to 53 times faster than the exact one.
  It accepts most certificates on a fast path and hands the rest to the exact function.
  In mode `both`, as run here, it also counts the disagreements between the fast path and the exact function.
  In `claims-t14-7` at t = 15 it accepted 2,119,013 certificates on the fast path, left 220 to the exact function, and the two disagreed 0 times.
  `claims-t14-8` ran with 0 disagreements as well, but its per-t fast-path counts are not copied here.
  That agreement is the checker with itself, so it is not independent evidence.
- **`rust/certsearch`:** the search that finds certificates, in floating point.
  It proves nothing: a wrong search can only miss an exclusion, never create one, because every exclusion must pass a checker.
  You do not need to review it.

`certify2.py` has not been run on the certificates of this claims check.\
Earlier checks of archived t = 14 data with both Python and Rust passed, but that is different data.

## What this check does not cover

- **t = 14 at L = 10 and above.**
  The check covers L = 2 to 9.
  `certify2.a1_range` is not empty up to L = 49 to 53 at t = 14, depending on the case.
  The repository relies on the production caps and on the root-coordinate "line" there, which the README calls evidence, not proof.
- **Stage 2 and 2b results.**
  36 GB in S3, not claims-checked.
- **Four retry searches and two undecided root cells:** they are settled, not closed.\
  Their `A_1` values stay alive, and the retry searches (`retry-mirror-1`) found no exclusion.
- **Nothing here says a window is closed.**
  The README defines "closed" as all eight masks and every admissible `A_1` covered by the exact checker.
- **The two families are not nested.**
  The production caps exclude cells that this search leaves open, and the other way round.
  These certificates are a second, different inequality, not a stronger version of the first.

## How to run anything

Please do not build or run heavy code on Drew's laptop.\
The laptop is on a slow connection, so please do not ask for bulk downloads either.\
Results stay in the cloud, and small reports can be copied.

- Reading the files above needs no run.
- Small local checks need no approval: unit tests and single-inequality checks.
- Grid tests, sweeps, benchmarks and certificate runs go through the job queue after a proposal to Drew.
  Say exactly what to run and why, and Drew approves it.
- The queue and its commands are in [docs/JOBS.md](JOBS.md).
  The claims checks were program jobs, described under "Program jobs" there.
  The short entry page for a new researcher is [docs/RESEARCH_QUICKSTART.md](RESEARCH_QUICKSTART.md), and the proposal rule is in [docs/TEST_RUNS.md](TEST_RUNS.md).

### The cluster is there to use

Drew has a cluster of cloud nodes, and he wants you to use it, for development as well as for the final run.\
Anything that takes more than a few minutes on one machine belongs on the cluster, not on the laptop.

- **Many nodes at once:** a work-list job (`job.py start ... --items`) splits a sweep into items, and every active node takes items from the list.
  See [docs/WORK_LIST_JOBS.md](WORK_LIST_JOBS.md) and section 3 of [docs/RESEARCH_QUICKSTART.md](RESEARCH_QUICKSTART.md).
- **One node:** a program job (`--program`), which is what the claims checks used.
- **Splitting the work:** by `CASE`, `L` and mask.\
  The Rust checker took 36 minutes on one node for all 1,296 claims.\
  A new program in Python will be slower, so split it.
- **Start small, then scale:** one cell on one node first, then the sweep.
- **Each start needs Drew's yes.**
  Send a proposal that says what runs, why, on how many nodes, for how long and at what cost.\
  Do not start nodes yourself, and say so when a proposal waits for an answer.
- **Results stay in the cloud.**
  Small reports can be copied.

A cheaper but weaker check is a `certify2.py` run over a sample of the claims.\
`rust/certsearch/claims.py` has `--engine python` with `--sample N` and `--only CASE[:L[:MASK]]` for that.\
It uses the same checker as before, so it does not replace the re-implementation.

## Background

[docs/CUTS_AUDIT.md](CUTS_AUDIT.md) maps every rule the search uses to skip work or reject candidates, which are certified and which are unreviewed.\
It was audited on 2026-12-26 and is written for a researcher handed this repository.\
It is background, not the review target, and it is a summary written by an agent: the review itself should come from `DERIVATION2.md` and the code.

It lists four active mechanisms (`A.6`, `A.9`, `A.10`, `A.13`) as not yet reviewed.\
They are separate from this request.

The audit is older than some reviews:

- **`A.13`:** ASTRA reviewed it on 2026-12-26 and found no gap ([reviews/no-fly-zone_A13_root_caps.md](reviews/no-fly-zone_A13_root_caps.md)).
- **`A.6` and `A.9`:** waiting for an ASTRA review, listed in [docs/ASTRA_REVIEW_QUEUE.md](ASTRA_REVIEW_QUEUE.md).\
  Fable has reviewed them, which is not an independent review.
- **`A.10`:** not in the queue; the audit lists it as unreviewed, and no later review was found.

## What to send back

- **A verdict:** no gap found, or a gap with the step, a counterexample if you have one, and which certificates or cells it affects.
- **A review file** in the style of [reviews/no-fly-zone_A1_astra_L_caps.md](reviews/no-fly-zone_A1_astra_L_caps.md), to be saved under `docs/reviews/`, and a line for the review log in [FABLE_REVIEW.md](FABLE_REVIEW.md).
- **If you find a gap:** say so first.
