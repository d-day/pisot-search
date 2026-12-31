# ASTRA A2: the t=15 windows at `L = 8, 9`

This page records ASTRA's review A2 and what has happened to its conditions since.\
A2 asked whether the root-coordinate certificates close the eight t=15 cells at `L = 8` and `L = 9`.\
It is gap 4 of the Step 0 page, [`STEP0_root_coordinate_signoff.md`](STEP0_root_coordinate_signoff.md).

*Written by Claude Opus 5.5, 2026-12-31, from ASTRA's reply as summarized in the session notes; the full reply is not in the repo.*\
*Claim level: every run named below is a test job (computed, unreviewed as proof work).*\
*The file name avoids a clash with [`A2_astra_exact_verifier.md`](A2_astra_exact_verifier.md), an older and unrelated review.*

## Terms

- **Cell:** one trace `t`, one quadrant (`A0`, `A1`, `B0`, `B1`) and one `L`.
- **Window:** the range of `A_1` values a cell can hold.
- **Mask:** one of 8 sign patterns (`0..7`); a cell is closed only when all 8 are excluded.
- **Claim:** a record saying that certificates exclude a range of `A_1` for one mask.

## What A2 found

A2 is a mathematics-only review.\
It read the argument, not the data.

| Point | Verdict |
|---|---|
| Window bound | re-derived |
| Masks | exhaustive |
| Printed ranges | sound |
| Closure | conditional |

- **Window bound:** ASTRA re-derived the window as

  $$L(k+e-\delta)+\frac{L^2}{2} \;<\; A_1 \;<\; 2tL .$$

  `analysis/root_coordinate_cuts/DERIVATION2.md` §1 does not state this bound.
- **Masks:** the 8 masks cover every case.
- **Printed ranges:** the report prints a range only from claims that fully cover it.
- **Closure:** the eight cells are closed if the checkers are correct.
- **Condition:** ASTRA would accept a recheck once the checker version and the data provenance are recorded.
  It suggested replaying the 64 relevant claims (8 cells × 8 masks) from S3.
- **Window coverage:** Claude checked that all 64 printed ranges cover their windows.

## What has happened since

A2's condition asked for a recheck with a known checker on known inputs.\
These runs on `root_t15` give that record; each writes its code version and a hashed input list.

| Run | Checker | Result |
|---|---|---|
| `cc837-t15-certcheck` | ours | pass |
| `cc837-t15-fast-exact` | ours | pass |
| `cc837-t15-fast-fast` | ours | pass |
| `indep-t15-1` | independent | pass |

- Our checkers: code `16aee3f5` (PR #837); 436,457 certificates, 0 failed, all claims covered.
- Independent checker: ASTRA's own checker core from PR #710, through the new driver `replay_folder.py`; code `db9e8e25`; 117 claims, 0 uncovered; 436,457 certificates, 0 failed.
- `root_t15` holds more claims than the 64 that A2 names, so these runs replay all 64 and more.
- Windows: in `root_t15`, the claims of every mask cover the whole window from `table_t15.json`, for each closed t=15 cell.
  That check was a local script, not a reviewed tool.

## Status

The eight t=15 cells at `L = 8, 9` are **closed under conditions**.\
They are not closed outright, for these reasons:

1. **ASTRA has not been asked** whether the runs above meet its condition.
2. **`replay_folder.py` is unreviewed** (Step 0 gap 5).
   The independent run depends on it.
3. **PR #837 is open** (Step 0 gap 6).
   Our checkers ran its code.
4. **Provenance stops at the archive.**
   The runs record what they checked, not that the files are the ones first produced.
   The node logs from the time the certificates were made carry no hashes.
5. **Units only.**
   Like every root-coordinate certificate, these exclude Pisot units only (A4b).

## Not covered by A2

- **`t = 15` `B1` `L = 7`:** Step 0 also lists this cell as closed.
  A2 reviewed only the cells at `L = 8, 9`, so no review has looked at this window.
- **`DERIVATION2.md` §1:** the window bound above should be written there.
  That is a separate docs fix, not part of this page.

## Related

- [`STEP0_root_coordinate_signoff.md`](STEP0_root_coordinate_signoff.md), gaps 4–6.
- [PR #710](https://github.com/d-day/pisot-search/pull/710), the independent checker.
- PR #837, the hardened checker.
