# ASTRA A2: the t=15 windows at `L = 8, 9`

This page records ASTRA's review A2, its follow-up, and what has happened to its conditions since.\
A2 asked whether the root-coordinate certificates close the eight t=15 cells at `L = 8` and `L = 9`.\
It is gap 4 of the Step 0 page, [`STEP0_root_coordinate_signoff.md`](STEP0_root_coordinate_signoff.md).

*Written by Claude Opus 5.5, 2026-12-31.*

*Sources: ASTRA's replies of 2026-12-30 and 2026-12-31, and Gemini Neon's review of 2026-12-31.*

*The replies are agent threads, not repo files; this page restates them.*

*Claim level: every run named below is a test job (computed, unreviewed as proof work).*

*The file name avoids a clash with [`deadlift_A2_astra_exact_verifier.md`](deadlift_A2_astra_exact_verifier.md), an older and unrelated review.*

## Terms

These words have a narrow meaning on this page.

- **Cell:** one trace `t`, one quadrant (`A0`, `A1`, `B0`, `B1`) and one `L`.
- **Window:** the range of `A_1` values a cell can hold.
- **Mask:** one of 8 sign patterns (`0..7`); a cell is closed only when all 8 are excluded.
- **Claim:** a record saying that certificates exclude a range of `A_1` for one mask.

## What A2 found

A2 is a mathematics-only review of the argument, done on 2026-12-30.\
Its verdict: the eight cells are closed, if the certificate checker is correct and the recheck passes.

| Point | Verdict |
|---|---|
| Window bound | re-derived |
| Masks | exhaustive |
| Printed ranges | sound |
| Aggregation | sound |

- **Window bound:** ASTRA re-derived the window as

  $$L(k+e-\delta)+\frac{L^2}{2} \;<\; A_1 \;<\; 2tL .$$

  `analysis/root_coordinate_cuts/DERIVATION2.md` §1 defines the polynomials but does not state this bound.
- **Masks:** the 3 mask bits say which of the integer sites 1, 2, 3 are roots, so the 8 masks cover every case.
- **Printed ranges:** `certify2.py` and both Rust checkers print a range only when every integer, class and starting pattern in it is covered.
- **Aggregation:** `recheck.py` (lines 30–63) groups ranges by cell and mask and finds any missing integer.
- **Coverage:** each of the 64 printed ranges (8 cells × 8 masks) covers its whole window by itself.

The windows ASTRA computed, which match the recheck log:

| Case | `L=8` | `L=9` |
|---|---|---|
| `A0` | `57..239` | `68..269` |
| `A1` | `49..239` | `59..269` |
| `B0` | `49..239` | `59..269` |
| `B1` | `41..239` | `50..269` |

- **Condition:** ASTRA would accept the recheck once the checker version and the data provenance are recorded.
- **Suggested:** replay the 64 relevant claims and their certificates through its independent checker.
- **Not checked by A2:** the certificate contents, binary provenance, and the positive-weight theorem underneath.

## What has happened since

These runs on `root_t15` are the recheck A2 asked for.\
Each records its code version.

| Run | Checker | Result |
|---|---|---|
| `cc837-t15-certcheck` | ours | pass |
| `cc837-t15-fast-exact` | ours | pass |
| `cc837-t15-fast-fast` | ours | pass |
| `indep-t15-1` | independent | pass |

- **Our checkers:** code `16aee3f5`, the checker code of PR #837, now merged.
  436,457 certificates, 0 failed, all claims covered; the `certcheck` run hashed its inputs.
- **Independent checker:** ASTRA's checker core from PR #710, through the driver `replay_folder.py`, code `db9e8e25`.
  117 claims, 0 uncovered; 436,457 certificates, 0 failed, in 96 groups.
- **Windows:** a local script, not a reviewed tool, checked that every mask's claims cover the whole window from `table_t15.json`, for each closed t=15 cell.

## ASTRA's follow-up

On 2026-12-31 ASTRA was asked whether these runs meet its condition.

| Question | Verdict |
|---|---|
| Runs meet A2 | yes, conditions |
| Archive provenance | yes |
| `B1` `L = 7` | yes, conditions |

- **Runs:** yes, if Neon passes `replay_folder.py`.
  For proof sign-off, the check that the claims cover all 64 windows must be done by a reviewed tool.
- **Provenance:** checking the archive copy is enough for a mathematical closure.
  Keep the input hashes, checker versions, run settings and results.
- **`B1` `L = 7`:** the window argument applies unchanged; the window is `32..209` (178 values).
  Coverage must be checked for each of the 8 masks.

## Neon's review of `replay_folder.py`

Gemini Neon reviewed the driver on 2026-12-31 and failed it.\
The checker core it calls has no bypass, but the driver can report a pass when it should not.

- A group whose claims fail to load runs as certificates-only and skips coverage.
- A run that finds no groups ends with `complete: true`.
- The expected claim list is built from the claims it checks, so that comparison cannot fail.
- The outputs record no input names or hashes.

Two things followed on 2026-12-31:

- **Output check:** test job `indep-t15-check-1` compared the saved `indep-t15-1` outputs with the `root_t15` folder.
  All 96 groups had claims; 117 distinct t=15 claims; 436,457 certificates, matching per group; no duplicate files.
  So `indep-t15-1` did not hit any of the false-pass paths.
- **Fixed driver:** PR #882 makes `replay_folder.py` fail closed and take its expected ranges from a separate table.
  Neon passed it with notes; the table came later, in PR #883 (next section).

## Replay of the closed cells

On 2026-12-31 the fixed driver replayed the nine closed cells against a reviewed claims table, and it passed.\
The nine cells are `A0`, `A1`, `B0`, `B1` at `L = 8, 9`, and `B1` `L = 7`.\
This is a test run, so it does not count as proof (`CLAIM-LEVELS` in `AGENTS.md`).

| Result | Value |
|---|---|
| `complete` | `true` |
| Groups | 72 |
| Claims | 72 |
| Certificates | 157,139 |
| `failed` | 0 |
| `uncovered` | 0 |
| `bad_groups` | none |
| `refused` | none |

- **Run:** test job `indep-t15-closed-3`, node `aws-west2`, started 2026-12-31 03:23:40 UTC, 32 workers, 446.6 s.
- **Code:** commit `99bbce45d20af0ef1d02dbb5f3b1cf7271e6cf9a`, branch `feat/claims-table-t15` (PR #883, stacked on PR #882, branch `fix/replay-folder`).
  `git_commit` in `result.json` is null, because the job's code copy is not a git checkout; the commit is in the start log.
- **Program:** `replay_closed_t15.sh {out} {workers} /var/lib/pisot/data/certs837/t15`.
- **Claims table:** `claims_table_t15.json`, reviewed by Neon in PR #883 (pass with notes).
  Its `sha256` is `8660d3d8320d6fa2366335aad66fe25728fb39e5907f8ccf97a6e6e10d595220`.
- **Staged:** 562 certificate files of the nine cells.
- **Claim rows:** 72 kept and 27 left out from `claims_t15.jsonl`; 0 kept and 18 left out from `claims_l2_t15.jsonl`.
- **Unmatched:** 281 input files.
  They are expected to be `.res.json` summaries and tables, but they were not listed in this run.
- **Earlier run:** `indep-t15-closed-2` had 3 uncovered groups (`B0` `L = 8` mask 0, `B1` `L = 7` mask 4, `B1` `L = 8` mask 0).
  The staging pattern `root_t15_*` skipped the 9 `fb_t15_*` files; commit `99bbce45` fixed it.
  The passing run had 846 more certificates.

## Status

The eight t=15 cells at `L = 8, 9`, and `B1` `L = 7`, are **closed under conditions**.\
They need:

1. **A reviewed window check** for all 8 masks of each of these cells, in place of the local script.
   The replay with the reviewed claims table now passes, as a test run.
   What remains is merging PRs #882 and #883, and a proof-level run if one is required.
2. **Units only:** like every root-coordinate certificate, these exclude Pisot units only (A4b).

## Not part of this page

This item came up in A2 but needs its own change.

- **`DERIVATION2.md` §1:** the window bound above should be written there, as a separate docs fix.

## Related

These pages and pull requests hold the rest of the evidence.

- [`STEP0_root_coordinate_signoff.md`](STEP0_root_coordinate_signoff.md), gaps 4–6.
- [PR #710](https://github.com/d-day/pisot-search/pull/710), the independent checker.
- PR #837, the hardened checker, merged.
