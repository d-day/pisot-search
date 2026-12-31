# cellblock: closed cells in the proof

> [!NOTE]
> **TL;DR:** The search no longer covers 14 cells at `t = 14` and `t = 15`, for Pisot units.
> Drew approved cellblock (the closed-cells proof import) on 2026-12-31; the import ([PR #920](https://github.com/d-day/pisot-search/pull/920)) was merged the same day as `21f90806`.
> Neon and ASTRA reviewed its code, and both replays passed on `main` before the merge.

*Written by Claude, 2026-12-31.*\
*Claim level: merged proof exclusions, certified and reviewed once; this page began as the proposal.*\
*This page approves nothing; the decision is Drew's, under `PROOF-PATH` in `AGENTS.md`.*

## Terms

These words are used below.

- **Cell:** one trace `t`, one case (`A0`, `A1`, `B0`, `B1`) and one `L`.
- **Closed cell:** certificates exclude every `A_1` in its window, for all 8 masks (`0..7`).
- **Proof universe:** the list of cells a row needs ledger records for.
- **cellblock (the closed-cells proof import):** letting closed cells leave the proof universe.

## What it means

Before the import pull request the closures worked in test runs only.\
cellblock lets them count in the proof.\
The next two bullets describe the code as it was then.

- **Search:** `muse-resume/pipeline/worker.py` uses `COORD_EXCL_L` (line 889) only with `PISOT_TEST_COORD_CAPS=1`, and refuses it outside a test run (lines 852–857).
- **Proof universe:** `muse-resume/pipeline/watch_status.py` keeps a copy (lines 93–100) that it never applies.

The [Step 0 page](STEP0_root_coordinate_signoff.md) listed this as gap 7, "claim levels".

## Which cells

Each `COORD_EXCL_L` entry is the first excluded `L`.\
The cell at that `L` and every higher one is skipped (`worker.py` lines 904–907).

| Case | New `t=14` | New `t=15` |
|---|---|---|
| `A0` | `L = 7, 8` | `L = 8, 9` |
| `A1` | `L = 7` | `L = 8` |
| `B0` | `L = 7, 8` | `L = 8, 9` |
| `B1` | `L = 7, 8` | `L = 7, 8` |

- **Entries:** `7` for all of `t = 14`; at `t = 15`, `7` for `B1` and `8` for the rest.
- **Already excluded:** higher `L` is skipped today by `ROOT_EXCL_L` or `ASTRA_EXCL_L`.
- **Row sizes:** `t = 14` would go from 27 cells to 20, and `t = 15` from 30 to 23.
- **Data:** `claims-t14-8` for `t = 14`; the archive folder `root_t15` for `t = 15`.

## Evidence so far

This is what has been run and checked so far.

### Approval and checkers

The approval and the checker work stand like this.

- **Step 2:** Drew approved it for units on 2026-12-30, with conditions ([Step 0](STEP0_root_coordinate_signoff.md), line 128).
- **Our checkers:** hardened in PR #837, merged.
- **Independent checker:** PR #710, merged into `main` on 2026-12-31 as `32a7706b`.
- **Replay driver:** PR #882 makes `replay_folder.py` fail closed; on `main` through PR #710.
- **Claims table:** PR #883 builds it from the window bound; on `main` through PR #710.

### `t = 15`

The test run `indep-t15-closed-4` passed on 2026-12-31.\
It ran on `aws-west2` with code `c7e919b5`.\
Its results are in S3 under `queue/test-runs/indep-t15-closed-4/`, not in this repository.

| Result | Value |
|---|---|
| Groups | 72 |
| Claims | 72 |
| Certificates | 157,139 |
| `failed` | 0 |
| `uncovered` | 0 |

- **Scope:** 9 cells × 8 masks, including `A1` and `B1` at `L = 9`, which are already excluded.
- **Table `sha256`:** `8660d3d8320d6fa2366335aad66fe25728fb39e5907f8ccf97a6e6e10d595220`.
- **Table review:** Gemini Neon passed it with notes; the replay script's fixes from Neon are in `c7e919b5`.
- **Windows:** checked against ASTRA's ([`T15_windows_astra.md`](T15_windows_astra.md)).
- **ASTRA's condition:** for proof sign-off, a reviewed tool must check that the claims cover all windows (same page, line 90).

### `t = 14`

The `t = 14` evidence is listed here.

- **Claims run:** `claims-t14-8` passed; 1,296 claims (both traces), 0 uncovered, 0 failed certificates.
- **Hardened rerun:** `claims-t14-9`, same claims, passed.
- **Independent replay:** `astra-indep-5` agreed on all 1,296 claims, on PR #710's code.
- **Windows:** `analysis/test_coord_caps.py` checks them against the saved `claims-t14-8` report.
- **Fail-closed replay:** `replay-stored-t14-1` ran `replay_folder.py` with a separate claims table (next section).

### Stored-set replay

PR #902 (`ea20c4d8`, merged 2026-12-31) added `analysis/root_coordinate_cuts/indep/replay_stored.sh`.\
It replays the closed cells from the S3 set saved by PR #896.

It first checks every download against `analysis/root_coordinate_cuts/certs/closed_cells.sha256`: same names, same bytes, nothing extra or missing.

It then runs `replay_folder.py` with the committed claims table.\
The PR added `indep/claims_table_t14.json` (64 rows).

| Result | `t=14` | `t=15` |
|---|---|---|
| Test run | `replay-stored-t14-1` | `replay-stored-t15-1` |
| Files matched | 701 of 701 | 791 of 791 |
| Groups | 64 | 72 |
| Claims | 64 | 72 |
| Certificates | 77,270 | 157,139 |
| `failed` | 0 | 0 |
| `uncovered` | 0 | 0 |
| Refused | 0 | 0 |
| Time | 146 s | 427 s |

- **Complete:** both runs finished complete; the `t = 15` totals equal those of `indep-t15-closed-4`.
- **Review:** Gemini Neon passed PR #902 with notes, 0 blockers; its 6 notes were fixed in `749151eb` before merge.
- **Code run:** both used `d05c60aa`, before those fixes, which only harden checks; Drew chose to merge without a rerun.
- **Level-2 rows:** the claim filter leaves out 716 at `t = 14` and 18 at `t = 15`; Neon confirmed all belong to non-closed cells.
- **Claim level:** these are test runs, so under `CLAIM-LEVELS` they do not count toward the proof; a reviewed import PR would make them count.

## Precedent: PR #146

PR #146 brought the `ROOT_EXCL_L` whole-cell exclusions into the proof.\
The switch is commit `a9569eea`; the merge commit is `9e878272`.

- **Evidence:** `analysis/root_caps/` (certificates, checker, derivation), `analysis/test_root_caps.py`.
- **Code:** `worker.py`, `watch_status.py`, `cluster/certify_rows.py`, `analysis/test_quickfix.py`.
- **Outputs:** `docs/certified_rows.json`, `docs/dashboard.html`.
- **Docs:** `README.md`, `docs/CUTS_AND_EXCLUSIONS.md`, `docs/DESIGN_SUMMARY.md`, `docs/FABLE_REVIEW.md`, two images.

It was approved and merged before its independent review, which followed on 2026-12-26.

## What changes

The import pull request makes these changes, following PR #146.\
`PISOT_TEST_COORD_CAPS` is now redundant: still accepted, with no effect on cells.\
A follow-up pull request removes it.

### Code and tests

These code and test files would change.

- **`worker.py`:** apply `COORD_EXCL_L` without the test setting.
- **`watch_status.py`:** apply it in `_l_cap`, which `cluster/certify_rows.py` and `analysis/frontier.py` use.
- **`cluster/certify_rows.py`:** name the closures in `SCOPE`, which already says units only.
- **Tests:** update `analysis/test_coord_caps.py` and `analysis/test_quickfix.py`.

### Outputs and docs

These outputs and pages would be brought up to date.

- **Ledger summary:** rebuild `docs/certified_rows.json`, then refresh `checks/certify_pin.json`.
- **Dashboard:** show these cells as excluded in `docs/dashboard.html`.
- **Docs:** update `README.md`, `docs/CUTS_AND_EXCLUSIONS.md` and the Step 0 page.

## What it would and would not certify

The import has a narrow reach.

- **It would:** remove these cells from what the search must cover.
- **It would not certify `t = 14` or `t = 15`:** every other cell in the row still needs a ledger record.
- **Units only:** non-units in skipped cells are not checked (Step 0, gap 1).

## Questions for Drew

One question is open and one is decided.

1. **Is a proof-level replay needed?**
   - The Step 0 page says runs count "once imported with a reviewed PR".
   - `docs/TEST_RUNS.md` says test runs count toward nothing.
   - Neither says whether a reviewed test run is enough to import.
   - *Recommended:* a reviewed test run plus a reviewed PR, after a `t = 14` replay like the `t = 15` one (now run: `replay-stored-t14-1`).
2. **Where are the certificates kept for good?**
   - Git holds text reports, not the certificates of these runs.
   - The `t = 14` sources are in S3 ([review request](../ASTRA_REVIEW_ROOT_COORDINATE_CUTS.md)).
   - The `t = 15` replay read a node folder, `/var/lib/pisot/data/certs837/t15`; an older [archive](../../analysis/root_coordinate_cuts/README.md) exists off the nodes.
   - **Decided by Drew, 2026-12-31:** one S3 folder with a committed hash list.

The maths is not an open question: ASTRA has reviewed every part of the derivation, and Gemini Neon reviewed the checker code (Step 0 page, "Mathematics reviews" and gaps 2–3).
The import PR itself gets an ordinary code review.

## Order of steps

The work goes in this order.

1. ~~Land PR #710 and the replay commits on `main`.~~ Done: `32a7706b`.
2. ~~Save the certificates to one S3 folder and commit the hash list.~~ Done: PR #896 (`fa4bdc1c`), 1,492 files, list in `analysis/root_coordinate_cuts/certs/closed_cells.sha256`.
3. ~~Replay the stored S3 set, checked against the hash list.~~ Done: PR #902 (`ea20c4d8`), test runs only.
4. ~~Drew makes the `PROOF-PATH` decision.~~ Done: approved on 2026-12-31.
5. Code PR like #146: open ([PR #920](https://github.com/d-day/pisot-search/pull/920)). Neon reviewed #920 on 2026-12-31 (pass with notes); ASTRA reviewed #920 on 2026-12-31 (pass with notes, the resume finding fixed); replays `replay-stored-t14-2` and `replay-stored-t15-2` passed on `main` `7147a622`.
6. Rebuild `docs/certified_rows.json` in that PR: done there; no row changes status.
