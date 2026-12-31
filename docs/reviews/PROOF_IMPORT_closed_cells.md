# Proposal: closed cells in the proof

> [!NOTE]
> **TL;DR:** The search could stop covering 14 cells at `t = 14` and `t = 15`, for Pisot units.
> The evidence is from test runs only.
> Four choices below are needed before any code is written.

*Written by Claude, 2026-12-31.*\
*Claim level: proposal; nothing here is proof yet.*\
*This page approves nothing; the decision is Drew's, under `PROOF-PATH` in `AGENTS.md`.*

## Terms

- **Cell:** one trace `t`, one case (`A0`, `A1`, `B0`, `B1`) and one `L`.
- **Closed cell:** certificates exclude every `A_1` in its window, for all 8 masks (`0..7`).
- **Proof universe:** the list of cells a row needs ledger records for.
- **Proof import:** letting closed cells leave the proof universe.

## What it means

Today the closures work in test runs only.\
The proof import would let them count in the proof.

- **Search:** `muse-resume/pipeline/worker.py` uses `COORD_EXCL_L` (line 889) only with `PISOT_TEST_COORD_CAPS=1`, and refuses it outside a test run (lines 852–857).
- **Proof universe:** `muse-resume/pipeline/watch_status.py` keeps a copy (lines 93–100) that it never applies.

The [Step 0 page](STEP0_root_coordinate_signoff.md) listed this as gap 7, "claim levels".

## Which cells

Each `COORD_EXCL_L` entry is the first excluded `L`.\
The cell at that `L` and every higher one is skipped (`worker.py` lines 904–907).

| Case | `t = 14` new | `t = 15` new |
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

### Approval and checkers

- **Step 2:** Drew approved it for units on 2026-12-30, with conditions ([Step 0](STEP0_root_coordinate_signoff.md), line 128).
- **Our checkers:** hardened in PR #837, merged.
- **Independent checker:** PR #710, open, not on `main`.
- **Replay driver:** PR #882 makes `replay_folder.py` fail closed; merged into `runs/indep-t15`, not `main`.
- **Claims table:** PR #883 builds it from the window bound; merged into `runs/indep-t15`, not `main`.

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

- **Claims run:** `claims-t14-8` passed; 1,296 claims (both traces), 0 uncovered, 0 failed certificates.
- **Hardened rerun:** `claims-t14-9`, same claims, passed.
- **Independent replay:** `astra-indep-5` agreed on all 1,296 claims, on PR #710's code.
- **Windows:** `analysis/test_coord_caps.py` checks them against the saved `claims-t14-8` report.
- **Missing:** no `t = 14` replay with the fail-closed `replay_folder.py` and a separate claims table.

## Precedent: PR #146

PR #146 brought the `ROOT_EXCL_L` whole-cell exclusions into the proof.\
The switch is commit `a9569eea`; the merge commit is `9e878272`.

- **Evidence:** `analysis/root_caps/` (certificates, checker, derivation), `analysis/test_root_caps.py`.
- **Code:** `worker.py`, `watch_status.py`, `cluster/certify_rows.py`, `analysis/test_quickfix.py`.
- **Outputs:** `docs/certified_rows.json`, `docs/dashboard.html`.
- **Docs:** `README.md`, `docs/CUTS_AND_EXCLUSIONS.md`, `docs/DESIGN_SUMMARY.md`, `docs/FABLE_REVIEW.md`, two images.

It was approved and merged before its independent review, which followed on 2026-12-26.

## What would change

No code is written yet.\
The change would follow PR #146.

### Code and tests

- **`worker.py`:** apply `COORD_EXCL_L` without the test setting.
- **`watch_status.py`:** apply it in `_l_cap`, which `cluster/certify_rows.py` and `analysis/frontier.py` use.
- **`cluster/certify_rows.py`:** name the closures in `SCOPE`, which already says units only.
- **Tests:** update `analysis/test_coord_caps.py` and `analysis/test_quickfix.py`.

### Outputs and docs

- **Ledger summary:** rebuild `docs/certified_rows.json`, then refresh `checks/certify_pin.json`.
- **Dashboard:** show these cells as excluded in `docs/dashboard.html`.
- **Docs:** update `README.md`, `docs/CUTS_AND_EXCLUSIONS.md` and the Step 0 page.

## What it would and would not certify

- **It would:** remove these cells from what the search must cover.
- **It would not certify `t = 14` or `t = 15`:** every other cell in the row still needs a ledger record.
- **Units only:** non-units in skipped cells are not checked (Step 0, gap 1).

## Questions for Drew

1. **Is a proof-level replay needed?**
   The Step 0 page says runs count "once imported with a reviewed PR".
   `docs/TEST_RUNS.md` says test runs count toward nothing.
   Neither says whether a reviewed test run is enough to import.
   *Recommended:* a reviewed test run plus a reviewed PR, after a `t = 14` replay like the `t = 15` one.
2. **Where are the certificates kept for good?**
   Git holds text reports, not the certificates of these runs.
   The `t = 14` sources are in S3 ([review request](../ASTRA_REVIEW_ROOT_COORDINATE_CUTS.md)).
   The `t = 15` replay read a node folder, `/var/lib/pisot/data/certs837/t15`; an older [archive](../../analysis/root_coordinate_cuts/README.md) exists off the nodes.
   *Recommended:* one S3 folder with a committed hash list.
3. **Who reviews the maths?**
   `MATH-ROLE` asks for `math-fable` or `ASTRA`, never the author.
   Fable wrote the derivation, and ASTRA wrote the independent checker.
   *Recommended:* ASTRA reviews the import; a different reviewer covers ASTRA's own checker.
4. **Do PR #710 and the replay commits land on `main` first?**
   *Recommended:* yes, so the proof can be rerun from `main`.

## Order of steps

1. Land PR #710, then `runs/indep-t15` (PRs #882 and #883), on `main`.
2. Settle storage and save the certificates.
3. Get the independent maths review.
4. Drew makes the `PROOF-PATH` decision.
5. Open a code PR like #146.
6. Rebuild `docs/certified_rows.json` in that PR.
