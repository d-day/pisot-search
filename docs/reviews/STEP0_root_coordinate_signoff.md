# Step 0: the evidence for using the root-coordinate closures

This page collects what is known about the root-coordinate certificates before Drew decides whether Step 2 of [`docs/T14_FABLE_PLAN.md`](../T14_FABLE_PLAN.md) may use them.\
Step 2 lets the search skip whole cells that the certificates close.\
It is a proof-path change under `PROOF-PATH` in `AGENTS.md`, so only Drew can approve it.

*Written by Claude Opus 5.5, 2026-12-30.*\
*Claim level: every run below is a test job (computed, unreviewed as proof work).*\
*This page approves nothing by itself; the decision below is Drew's.*

## What Step 2 would use

A cell is closed when the certificates exclude every `A_1` in its window, for all 8 masks (`0..7`).\
A certificate is a short record that proves a set of patterns cannot hold a Pisot unit.

| Trace, cases | Closed cells | Data |
|---|---|---|
| `t = 14`, all cases | `L = 7`, `L = 8` | `claims-t14-8` |
| `t = 15`, all cases | `L = 8`, `L = 9` | `root_t15` |
| `t = 15`, `B1` | `L = 7` | `root_t15` |

- `claims-t14-8` is the claims run from the stage 1a, 1b and fin searches.
- `root_t15` is the t=15 folder of the 2026-12-23 certificate archive (`t14-cuts2`).
  It is not part of `claims-t14-8`, which has no t=15 ranges at `L = 8, 9`.
- `t = 14` `A0` `L = 7`: `claims-t14-8` covers `A_1 = 46` in all 8 masks, and both checkers passed its certificates.
  The report flags it (`WATCH`): stage 1a excluded it with one thin certificate per class, and a closer look is asked for.

## Checker runs

Two checkers written apart from each other were run on the same data.\
The first family is ours (`certify2.py`, `rust/certcheck`, `rust/certcheck-fast`, written by Fable and hardened by Opus).\
The second is ASTRA's independent checker from [PR #710](https://github.com/d-day/pisot-search/pull/710), written from the derivation.

| Data | Our checkers | Independent |
|---|---|---|
| `claims-t14-8` | pass | pass |
| `root_t15` | pass | pass |

**`claims-t14-8`:**

- `claims-t14-9`: the same claims run again with the hardened checkers (PRs #811, #819, #837).
  - 1,296 claims, 0 uncovered.
  - 12,170,024 certificates, 0 failed.
  - `certcheck-fast` in mode `both` (fast path and exact check on every record).
  - Same `claims_sha256` (`e6f8c3f3…`) as `claims-t14-8`.
  - Code `a66b403b`, checker `sha256` `fd7a21b6…`.
- `astra-indep-5`: the independent checker on the same inputs.
  1,296 claims agree, 0 failed certificates, 0 uncovered claims.
  Code `cc7ff83c`.

**`root_t15`:**

- `cc837-t15-certcheck`, `cc837-t15-fast-exact` and `cc837-t15-fast-fast`: our three checkers.
  436,457 certificates, 0 failed, all claims covered.
  Code `16aee3f5` (PR #837's checker).
- `indep-t15-1`: the independent checker through a new driver, `replay_folder.py`.
  117 claims, 0 uncovered.
  436,457 certificates, 0 failed, in 96 groups.
  Code `db9e8e25`.

**Windows:** in `root_t15`, the claims of every mask cover the whole `A_1` window from `table_t15.json`, for each closed t=15 cell.\
That was a local script, not a reviewed tool.

## Mathematics reviews

These are the written reviews of the derivation behind both checkers (`analysis/root_coordinate_cuts/DERIVATION2.md`).

| Part | Reviewer | Verdict |
|---|---|---|
| Theorems 1, 2 | ASTRA | pass |
| Theorem 3 (§5) | ASTRA | pass, fixed |
| Theorem 4 (§6) | ASTRA (A15) | pass |
| §8–10 coverage | ASTRA | pass, conditions |
| Mirror bound | ASTRA | pass, conditions |
| Steps 2–4 logic | ASTRA (A4) | sound, conditions |
| Units only | ASTRA (A4b) | units only |
| Empty boxes | ASTRA (A5) | sound |
| t=15 windows | ASTRA (A2) | conditional, [notes](T15_windows_astra.md) |

- `DERIVATION2.md` §15 says an independent re-implementation of sections 8–10 "would be the proper review".
  PR #710 is that re-implementation.
- ASTRA's coverage review was not blind: it had already written its checker.
- The mirror-bound conditions were met before PR #625 merged.
- Theorem 4: [`A15_theorem4_astra.md`](A15_theorem4_astra.md) (PR #869), 2026-12-30.
  Its exact tests on 593 units were rerun by Claude and pass.
  Building `Q` and `W~` from `P` needs `P(0) = ±1`, so the scope stays units only.

## Gaps

These are the things that are not done.\
Each one is a condition of a yes, or a reason for a no.

1. **Units only.**
   The certificates exclude Pisot units only (A4b).
   Skipping a closed cell drops its non-units unchecked, so the row's result becomes "no Pisot unit" for those cells unless non-units are handled separately.
2. **Theorem 4: closed.**
   ASTRA passed it on 2026-12-30 (PR #869, merged).
3. **Outside review of the checker code: closed.**
   Gemini Neon read `rust/certcheck` and `rust/certcheck-fast` against the derivation (PR #872, merged).
   It found no way for either checker to accept a bad certificate or claim.
   Its worst finding refuses some sound certificates (an empty-pattern test mismatch from PR #837); the full corpus still passed.
4. **t=15 windows: recorded.**
   - A2 found the eight t=15 cells at `L = 8, 9` closed if the checkers are correct.
   - ASTRA's follow-up extends this to `B1` `L = 7`.
   - [`T15_windows_astra.md`](T15_windows_astra.md) records both replies.
     The cells stay closed under conditions: gap 5, and a reviewed window check for all 8 masks.
   - The replay against a reviewed claims table (PR #883) now passes (`indep-t15-closed-3`, a test run).
   - PRs #882 and #883 reached `main` through PR #710; still to do: a proof-level run, if one is required.
5. **`replay_folder.py`: outputs checked.**
   - Gemini Neon failed the driver on 2026-12-31.
   - Its saved `indep-t15-1` outputs were then checked against the folder (`indep-t15-check-1`, pass).
   - The fixed driver is PR #882 (Neon: pass with notes).
     Its reviewed claims table is PR #883 (Neon: pass with notes).
   - With both, test job `indep-t15-closed-3` passed on the closed cells.
     72 claims, 0 uncovered; 157,139 certificates, 0 failed.
   - Both are merged, and reached `main` through PR #710 (`32a7706b`).
6. **PR #837: closed.**
   Merged on 2026-12-31, with Neon's finding 1 fixed and the fix reviewed by Neon (pass).
7. **The proof import, gap 7 (cellblock)** (was "claim levels"; [proposal](CELLBLOCK.md)).
   Drew approved it on 2026-12-31.
   The import pull request is open ([PR #920](https://github.com/d-day/pisot-search/pull/920)), awaiting code review.
   The runs are test jobs; they count only once that PR is merged.
8. **Unread code.**
   `certify2.py` lines 719–1182 and 1359 onward were not read by the Fable audit.
   Neither the independent checker nor `rust/certcheck` depends on them.

## Decision

**Drew approved Step 2 for units on 2026-12-30, with gaps 4–7 as conditions.**

- **Done under it:** the test-only caps (PR #870, merged as `44227c33`), smoke run `coordcaps-2` passed.
- **Proof use:** Drew approved it on 2026-12-31 as a separate `PROOF-PATH` decision.
  The import pull request ([PR #920](https://github.com/d-day/pisot-search/pull/920)) applies the caps in proof work.
  `PISOT_TEST_COORD_CAPS` is now redundant; a follow-up pull request removes it.
- **Row result for skipped cells:** units only (gap 1).

## Related

These are the plan, issue, pull requests and reviews behind this page.

- [`docs/T14_FABLE_PLAN.md`](../T14_FABLE_PLAN.md), Steps 0 and 2.
- Issue #215, the outside review of the checkers; Neon's review is PR #872.
- [PR #710](https://github.com/d-day/pisot-search/pull/710), the independent checker and its review.
- [`docs/reviews/B_mirror_pairs_astra.md`](B_mirror_pairs_astra.md), the mirror-bound review.
- PR #837, the hardened checker.
