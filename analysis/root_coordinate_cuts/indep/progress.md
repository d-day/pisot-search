# Independent check in progress

Starting point `2623fc5f`, 2026-12-28.\
I read the brief and statements before opening the proof blocks in §§2, 3, 5 and 6.\
The original derivation is in `3a0c6d51`.

## Derivation before reading proofs

The circle map g has degree d−2 by counting zeros minus poles in the disk. Each positive turn needs a distinct preimage of 1. Since D/z has degree at most d−2, these are all its roots, simple and positive crossings.

The product of the d−1 inner moduli is 1/θ, strictly below any single one. Thus at 1/θ, P still has sign s, so D is negative there and H(0)<0.

Match the principal parts of Φ at the circle poles by the kernels with weight 1/c. At zero the residue is −2/L. Inversion negates the difference, leaving just the stated Laurent term.

Divide by z−1/z. Each paired kernel contributes 2/c times 1/(yᵢ−y), each endpoint half as much. Strict increase between poles, the positive limit at infinity and the one-sided limits give the asserted ordering.

Reading the two subleading coefficients gives the sums. Modulo two the endpoint factors coincide and their square is zy. Cancelling gives Q̃=yW̃, then cancel y for the three cases with endpoints.

In the Sylvester map (a,b)↦aQ+bW̃ with degrees below m,t, the t shifts of W̃ in those cases can be cancelled by shifts of Q modulo two. In B0, t−1 shifts of Q can be cancelled by shifts of yW̃.

Each cancelled column supplies a factor of two to the determinant even if a leading coefficient vanishes modulo two. The stripped polynomial gives the integer site bounds. At poles and mask sites coprimality supplies nonvanishing for W̃.

Auxiliary products are absolute resultants. On each fixed ordering the tangent to log of a positive affine distance majorizes it globally. Add weighted tangents, strict order slacks and the two zero residuals.

Choose adverse box ends for each variable and A₁, then group algebraic constants before bounding. Equality excludes only with a strict term.

Enumerate weak compositions at mask sites. At each cut enumerate all possible ranks, including both extremes. At a factor declaration remove fixed roots and take the inverse image of the parent parity under multiplication modulo two.

Combine alternative proofs by union, children by intersection. Use open endpoints for sums of nonempty sets of strictly bounded variables.

## Questions from the statements

Three conventions matter for the calculation.

- §8 says all products run over all roots. At a masked site that gives zero for `X`. Use U for `X` and `XG`, all Q roots for `n`.
- §9 uses free sums in the residuals, unlike the full sums in §4. Subtract fixed traces exactly once.
- §9 gives the reversed index as 2−j in a cubic example. In general use degree minus one minus j.

## After reading the proofs

The statement after Theorem 3 in §5(ii) overstates what follows at the endpoints.\
The example below has degree three and trace −2, with no rational root and one root in each interval (−1,0), (0,1), (2,3).

$$P(z)=z^3-2z^2-z+1,\qquad P^*(z)=z^3-z^2-2z+1.$$

The difference is z(z−1), so s=1, e=1, δ=0, t=0 and Q=1. Thus 4 is a pole in A0. At z=1, S(1)=2P(1)=−2, so (2) gives W̃(4)=−1.

Independently, polynomial division gives

$$S=(z+1)(2z^2-5z+2)=(z+1)z(2y-9).$$

Hence W̃(4)=8−9=−1. The root-mode guards in Python and both Rust crates use 1 here when Q(4) is odd. See the [review](../../../docs/reviews/B_root_coordinates_astra.md) for scope.

## Development record

These are the steps before the first pilot.

- `1be4b223` added independent polynomial construction and patterns.
- `8604218d` added tangent evaluation and coverage.
- The new test input `moment(2,1,1,1)` became `moment(2,1,1,2)` with the parent’s approval. For Q=y²−3y+c the square sum is 9−2c, hence 7 then 5. The expectation stayed 5.
- `c57e1281` added a job entry point and tests. All eight tests passed after correcting that input.
- The sample inventory had 148 files and 32 claim ranges matching the text report. Two real witnesses and two invalid edits were checked locally.
- The staged item path expects merged certificate and claim files under `t14/` and `t15/` and the original `claims_report.json` alongside those folders. No corpus was staged.

## Pilot diagnosis on 2026-12-28

The parent reported 26 seconds on `aws-east2` for `astra-indep-1`, exit status 3.\
Six `B0` certificates failed and one sample claim was left open.\
Both programs accepted the control and rejected all five edits.

- In `d27f0332` the last root could take the entire sum of 22.
- In `ddf840e1` the other free roots contribute their lower bounds first. Fixed roots were already removed.
- The [review](../../../docs/reviews/B_root_coordinates_astra.md#why-six-bounds-were-too-high) records the six calculations. All nine unit tests passed.
- I proposed a fresh replay with six separate Rust comparisons in `exact` mode.

## Corrected replay and follow-up

The parent reported `astra-indep-2` at `c7420e0` on `oci-e3-ad2` with 10 cores and 98 seconds of program time.\
I changed my checker after seeing the first disagreement, so this is a corrected replay.

- 148 files, 10,272 certificates checked, 0 failed.
- 32 claims, 0 uncovered, `complete: true`.
- `b0_exact` was true separately for `c00-32`, `c00-348`, `c00-365`, `c00-366`, `c00-534` and `c01-25`.
- Both checkers accepted the control and rejected `negative`, `positive`, `coordinate`, `class` and `drop`.

A separate synthetic witness exposed another loose case after the replay.\
The last companion root could already have a cut, which prevented the sum bound from being used.\
The revised code compares the two complete affine upper bounds and retains the smaller one.

## Staging for unseen groups

I pushed `ad3bb5d7` to `runs/astra-indep-3` for the [two proposals](proposals.md).\
I did not run the queue or contact storage.

- The 16 local tests passed, including the upper-cut example, the eight-way split and simulated object selection.
- The dashboard descriptions passed the wording check.
- The parent still needs to preview each placement before requesting approval. The time and cost estimates depend on the machines and input sizes.

## Watch and missing pairs on 2026-12-29

The parent ran `astra-indep-3` at `ad3bb5d7` on `oci-e5-ad1`.\
The first copy of `claims_report.txt` failed with status 1 and the program exited 4 before checking anything.\
The runner removes `AWS_*` variables, leaving this Oracle program without a usable role.

The original error text was discarded.\
Commit `4d16f812` adds a 20-second `head-object` probe and filters the first 300 characters of error text.\
Simulated failures tested the diagnostics separately from the proof.

The parent reran the same code as `astra-indep-3b` on `aws-east2`.\
I checked the saved reports and input hashes.\
Exit status was 0 after 9.956 seconds.

- `cloud_tag` begins `6f628cbb`.
- `report_sha256` begins `16ec558b`.
- `root_sha256` begins `ea7ba395`.
- `t = 14`, `A0`, `L = 7`, `mask = 0`, `A₁ = 46` had four witnesses from `certsearch-stage1a-1`, four checked, zero failed, one claim and zero uncovered.
- `c00` and `c01` each used 709 bytes and gave −1.0242769941545042.
- `c10` and `c11` each used 729 bytes and gave −0.36046836977037944.
- `t = 15` had 5,554 pairs in 121 groups, zero open pairs and no gaps in any group.

Commit `f9c52cef` gives the second calculation by direct products and rational logarithm bounds.\
The [mask sums](empty121.csv) exclude all 5,554 pairs, including 38 at equality.\
Changing 57 to 55 in `A0`, `L = 2`, `mask = 2`, `class = 11` left the new value open as required.

The earlier sample result remains a replay after correcting my loose upper bound.\
I tested the eight distributions at `root_t14_A0_L8_m0_c11_60_66.jsonl:133`.\
I have not compared the programs after deleting that split.

## Next two runs

I listed the six sources and read small reports, claim files and the four watch inputs.\
The listings give 11,260 certificate files and 11,206,742,735 bytes including later copies.\
Three pilot groups would have exceeded the old 128 MiB limit.

The [proposals](proposals.md) use `49a85f69` on `runs/astra-indep-4`.\
The manifest covers every listed certificate by exact name and size, with a 600 MiB limit per group.\
The 580 root ranges match the report and the 716 level-two claims lie in groups with root claims.

All 24 local tests passed, including wrong-size and missing-result cases.\
I did not start either job, operate nodes, write to cloud storage or download the corpus.\
The parent must preview placement and request approval for each run.

## One-node work-list proposal

The earlier `astra-indep-3b` was a program run without a work list.\
The parent requested the first-use test in [the work-list notes](../../../docs/WORK_LIST_JOBS.md#checks-before-the-first-real-use).\
The [revised proposals](proposals.md) put `astra-indep-3c` first.

I checked both lines of [the two-item file](test2.jsonl) byte for byte against the committed `selected.jsonl`.\
They cover 40 files and 1,531,349 bytes.\
All 26 local tests passed, including rejection of missing, repeated and mixed-node results.

The code is `0d4fcbce` on `runs/astra-indep-5`.\
The picker can consider both AWS nodes, but the start must restrict participation to the one it selects.\
`--wake auto` alone does not prevent another running node from taking a shared item.

- `astra-indep-3c` has a $0.50 limit on one node.
- `astra-indep-4` needs a pass first and has a $3 limit on each of two nodes.
- `astra-indep-5` stays deferred with a proposed $6.50 limit on `aws-west2` alone.

The parent supplied the remaining balances.\
I did not query live node states, run `job.py` or start a job.

## Two-item result and the missing split

The parent reported that `astra-indep-3c` at `0d4fcbce` completed in about 40 seconds with 26 seconds of program time.\
Both winning records came from `aws-east2/1`.\
I relied on the parent’s reconciliation for these results.

- `t14-B1-L4-m3` took 5.4 seconds for 12 files and 868 certificates, one claim and zero empty pairs.
- `t15-A0-L2-m2` took 8.0 seconds for 28 files and 1,060 certificates, one claim and 12 empty pairs.
- Together they covered both claims with zero failed certificates in 1,531,349 bytes.

Neither group tested level-two claims or takeover by another node.\
The earlier placement proposals are historical.\
The parent handles run planning.

I checked all 197 witnesses in the three `c11` files for `t = 14`, `A0`, `L = 8`, `mask = 0`.\
Deleting `root_t14_A0_L8_m0_c11_60_66.jsonl:133` in memory left precisely `60..66` open.\
Restoring that split closed every gap in `57..223`.

I did not run the Rust programs on the mutation.\
The supplied file has the split.

Commit `fa4ee708` adds the regression test and checks per-item counts for [the eight groups](../../../docs/reviews/B_root_coordinates_astra.md#expected-counts-for-eight-groups).\
The expected 214 files total 663,239,121 bytes, with 13 root claims, 34 level-two claims and 12 empty pairs.\
All 27 local tests passed, including rejection of swapped counts with unchanged totals.

## Eight groups complete

I read the two `astra-indep-4` exports from `aws-east2` and `aws-west2`.\
Both `winning_results.jsonl` files contained the same 7,204 bytes.\
I reconciled one with `corpus.py` at `b6b94d82` against [the eight items](selected.jsonl).

All eight items at `0d4fcbce` completed on their first attempt.\
There were no failed certificates or uncovered claims.\
The independent checker agreed with `claims-t14-8` on these groups.

- 611,835 certificates at `t = 14` and 105,772 at `t = 15` give 717,607 in all.
- 214 files held 663,239,121 bytes.
- 13 root claims and 34 level-two claims give 47 in all.
- All 12 empty pairs belonged to `t15-A0-L2-m2`.

These item times include staging and round `seconds_total` to whole seconds.

| Group | Certificates | Seconds |
|---|---:|---:|
| `t14-A0-L4-m0` | 182,771 | 1,543 |
| `t14-A1-L6-m0` | 176,944 | 2,254 |
| `t14-B0-L5-m0` | 251,252 | 1,997 |
| `t14-B1-L4-m3` | 868 | 10 |
| `t15-A0-L2-m2` | 1,060 | 20 |
| `t15-A1-L7-m0` | 12,646 | 119 |
| `t15-B0-L3-m0` | 10,532 | 93 |
| `t15-B1-L5-m0` | 81,534 | 807 |

The parent reported about 62 minutes elapsed, `--item-concurrency 2` and no work-list splitting.\
`aws-west2` finished six items and `aws-east2` finished two.\
The latter started about 40 minutes later for an unknown reason.

No lease expired, so takeover was untested.\
Neither Rust program was rerun on these groups.\
I also checked the earlier `astra-indep-3c` winning records against `test2.jsonl`.

## Full-list audit

All eight entries match [the full list](full.jsonl) byte for byte.\
A new full run would recheck them.\
I recorded the [comparison limits](../../../docs/reviews/B_root_coordinates_astra.md#what-the-full-comparison-checks) after a synthetic swap of one claim passed full reconciliation but failed the selected comparison.

Commit `64b23b68` tests the two unclaimed groups and the two later copies with simulated storage.\
All 16 synthetic witnesses passed with no claims.\
One invalid witness per group made each result incomplete.

All 28 local tests passed.\
I changed no checker or reconciliation logic.\
The real certificate-only groups and the full result were still undecided then.

## Per-item claim counts for the full list

I reproduced the aggregate-count gap with one shifted claim at `t = 14` and another at `t = 15`.\
Both donors still had positive counts.\
The previous comparison accepted both changes.

Commit `7e019996` checks the required count for every item.\
I checked the 580 published root ranges and the 716 records in [the saved level-two input](claims_l2_t14.jsonl) against all three original claim files.\
The four certificate-only items require zero claims.

All 33 tests passed, including the synthetic full summary, both transfers and an incorrect explicit split.\
The revised comparison printed byte-identical output for the saved two-item and eight-item runs.\
I did not start a job.

The [review](../../../docs/reviews/B_root_coordinates_astra.md#limits-of-the-full-comparison) describes what a matching total cannot establish about the underlying ranges.\
At that stage the full run was deferred.

## Full-corpus replay on 2026-12-29

`astra-indep-5` ran `cc7ff83ca456f03af7614a9e745e3b12ac94651e`.\
The independent checker agreed with `claims-t14-8` on 580 root claims and 716 level-two claims.\
All 421 items completed with zero failed certificates and zero uncovered claims.

I compared the two `winning_results.jsonl` files byte for byte and reconciled both with `corpus.py` and `full.jsonl`.\
Each contained 421 lines and 377,261 bytes.\
Their common SHA-256 digest was `c648722857e7f265153dc41ec57b96c7c6d0478c7fa86570d587ebed7e9060c8`.

- 10,050,791 primary certificates at `t = 14`.
- 2,119,233 primary certificates at `t = 15`.
- 83,875 later copies checked separately with no claim credit.
- 11,260 files and 11,206,742,735 bytes in all.
- 5,554 listed empty pairs across 121 groups, matching `empty121.csv` group by group.

I checked each recorded job name, program revision, payload tag and applicable claim and report hash.\
All eight earlier groups matched their `astra-indep-4` counts.\
The review records the [execution details](../../../docs/reviews/B_root_coordinates_astra.md#execution-and-retry).

The parent reported 16:02 to 18:35 EST, or 21:02 to 23:35 UTC, totaling 2 hours 33 minutes.\
`aws-east2` finished 216 items and `aws-west2` finished 205.\
`aws-east1` was eligible but unused.

The settings were `--items full.jsonl`, `--item-concurrency 8`, `--wake 2`, `--budget 5` and `--disk-gb 16`.\
The parent reported approval for `--cell-feed no` under `CELL-VISIBLE`.\
The parent reported about $2.50 in all, subject to ledger lag.

The parent reported about 25% CPU use per 32-core node.\
A snapshot of `pieces/wl.astra-indep-5` contained 1,194 records, including 421 items, 394 leases, 378 results and one manifest.\
The parent saw no `CloudWatch` throttling events and reported no work-list pacer.

I confirmed a 20.026-second S3 `head-object` timeout on `aws-west2` for `t14-B0-L9-m4`.\
It succeeded on attempt two on `aws-east2` and was the only winner above attempt one.\
No lease expired, so the retry did not test takeover.

The checker changed after the initial six disagreements and again for the last companion root with a cut.\
Neither Rust checker ran in this replay.\
The summary alone cannot detect substituted ranges or an altered split between levels that preserves an item’s total.

The [review](../../../docs/reviews/B_root_coordinates_astra.md#what-remains-open) leaves the §5(ii) wording, Drew’s review decision and draft `#710` open.\
No window is claimed closed.\
Steps 2 through 4 of `T14_FABLE_PLAN.md` still need Drew’s approval under `PROOF-PATH`.
