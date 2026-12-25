# Nimble fleet cleanup: preparing for granular work and work stealing

This plan lays out the cleanup sequence needed so nodes can stop, start, update, and switch between proof and speculative testing quickly.\
Status: partially implemented (`PISOT_MODE`, `make test`, `.gitignore`, and this inventory); remaining steps follow in order below (`2026-12-21`, ahead of `PR #55` `docs/GRANULAR_WORK_DESIGN.md` and `PR #44`).

> **Cleanup note.**\
> Files referenced below that no longer exist (`cluster/control/`, `docs/control-mockup.html`, `cluster/all_shards_watchdog.sh`, `muse-resume/old_racer/`, `docs/archive/`, `analysis/test_patches.py`) were removed in the dead-code cleanup.\
> Their last copies remain in git tag `archive-2026-12`.

## Terms

These short names describe the work-sharing and isolation mechanisms below.

| Term | Meaning |
| :--- | :--- |
| Piece | Subtask chunk of a cell stored in `q_search_checkpoint/split_*.json` (planned to move to shared S3). |
| Patient drain (`SIGUSR1`) | Clean shutdown giving running pieces up to 180 s to checkpoint and release leases immediately. |
| Speculative mode | Isolated test-run mode (`PISOT_MODE=speculative`) that never touches proof checkpoints or ledgers. |

## Core goals

The fleet must meet three responsiveness goals simultaneously; this cleanup prepares a small, clean surface for the queue refactor.

| # | Goal | Current state |
| :--- | :--- | :--- |
| 1 | Stop, start, and share work on short notice | Close at whole-cell granularity; needs piece-level sharing. |
| 2 | Update rapidly from git | Close, but tracked ledger and runtime clutter block clean checkouts. |
| 3 | Switch between proof search and speculative testing cheaply | Previously blocked by `PR #44` invariant 8 (teardown required). |

## What blocks nimbleness today (measured)

These eight blockers were observed in the repository and shadow ledgers.

| Blocker | Evidence | Cost |
| :--- | :--- | :--- |
| Cell-only work sharing | `docs/GRANULAR_WORK_DESIGN.md` §1; local `split_*.json`; `cluster/s3_queue.py` tracks cells only | Nodes sit idle while peers hold 14 cells; run end set by largest cell. |
| Serial hard pieces | Resumed pieces never re-split (~3,000 `resumed` vs 0 `split` in one night's ledgers) | One core grinds 110 s at a time while other cores idle at tails. |
| Mode bound to cluster lifetime | `PR #44` invariant 8 forbade flag flips | Handing a node to testing and back required two teardowns. |
| Proof ledger tracked in git | `muse-resume/pipeline/q_search_results.jsonl` (58 MB); forbids `git reset --hard` (`AGENTS.md`, `docs/CONTROL_SUMMARY.md` SOP A) | Every results merge forces code fetches and special cases in `update.sh`. |
| Production code in scratch path | Worker/kernel/solver live in `muse-resume/pipeline/` alongside `old_racer/`, `optimization/`, `race_new/`, `handoff_verify*/`, etc. | Refactors touch scratch names and new scripts copy wrong paths. |
| Two generations of cluster tooling | Canonical (`cluster/node/`, `cluster/ops/`, `cluster/s3_queue.py`) vs legacy (`aws_run.sh`, `gcp_*.sh`, `slurm_array.sbatch`, `all_shards_watchdog.sh`, disabled `cluster/control/`) | Operators must track generations; fixes miss one side. |
| No single test entry or CI | 15 test files scattered across folders; no `.github/` or `Makefile` | Regressions hit paid nodes before being caught. |
| Branch and PR sprawl | 8 open PRs and ~24 merged remote branches still live | Hard to tell active work from stale branches. |

## Target contracts (acceptance gates)

Numbers come from `docs/CONTROL_SUMMARY.md` §4 (measured `2026-12-20..21`).

| Contract | Acceptance gate |
| :--- | :--- |
| Stop | `SIGUSR1` patient drain to poweroff `<= 90 s`; leases released immediately (no 30 min TTL wait). |
| Start | Request to active service `<= 60 s` (33 s measured), searching `<= 30 s` after. |
| Share work | Idle core claims an open piece from any active cell within `30 s` (`PR #55` Part B); finish set by largest piece. |
| Update from git | `update.sh` fetch + checkout + conditional build `<= 60 s`, zero lost work, no per-file checkout hacks. |
| Proof → speculative | Edit `PISOT_MODE` + patient drain + start `<= 5 min`; proof checkpoints/ledger untouched on disk. |
| Speculative → proof | Same in reverse; speculative output stays isolated and never merges into proof ledger (`PR #44` invariants 1–7). |
| Proof safety | Switching, updating, or stealing never changes $Q$ or survivor sets (sorted-lines SHA-256 parity, `PR #55` §2.5, §3.9). |

## What this PR delivered

These four behaviour-preserving changes touched no search code (`enum_q.c`, `q_search.py`, `worker.py`, `s3_queue.py`), so no output parity run was needed.

| # | Deliverable | Detail |
| :--- | :--- | :--- |
| 1 | `PISOT_MODE` switch | `cluster/node/run.sh` reads `PISOT_MODE` (`proof` default, `speculative`); speculative runs isolate under `$DATA/speculative/<run-id>/` with no `--s3-queue`, no `--shard`, and mode-stamped job signatures. Amends `PR #44` invariant 8; switch only while drained (exit `75`). |
| 2 | Single test entry & CI | `make test` and `.github/workflows/tests.yml` run `analysis/`, `cluster/test_s3_queue.py`, `cluster/control/`, `cluster/node/test_update.py`, and `cluster/ops/test_ops.sh`. |
| 3 | Clean `.gitignore` | Ignores `q_search_checkpoint/`, shard result files, and speculative run folders so `update.sh` sees clean `git status`. |
| 4 | Cleanup roadmap | This inventory defining canonical vs legacy paths and PR ordering. |

## Cleanup sequence (follow-up PRs)

Execute these PRs in order; `PR #55` Parts A and B land on the seams created by step 1.

| # | PR | Change | Guard |
| :--- | :--- | :--- | :--- |
| 1 | This PR | `PISOT_MODE` switch, `make test` + CI, `.gitignore`, inventory | Existing tests green; proof path byte-identical. |
| 2 | Untrack ledger | `git rm --cached muse-resume/pipeline/q_search_results.jsonl`; S3 `done/` becomes ledger of record with read-only `fetch_results`; update `AGENTS.md` | Row count and SHA-256 match last tracked copy; nodes already write `$DATA/q_search_results.jsonl`. |
| 3 | Canonical layout | `git mv muse-resume/pipeline pipeline/` with 1-release symlink; update `cluster/node/{run,update}.sh`, `cluster/build_linux.sh`, ops, docs; drop symlink | `make test` + live node updates across rename and resumes in-flight work. |
| 4 | Archive legacy tooling | Move legacy scripts (`aws_run.sh`, `gcp_*.sh`, `slurm_array.sbatch`, `all_shards_watchdog.sh`, `cluster/control/`) to `cluster/archive/` with README | Grep gate proves nothing outside docs/archive references old paths. |
| 5 | Archive dead search gens | Move `muse-resume/{old_racer,optimization*,race_new,handoff_verify*,derivative_sieve}` to `archive/`; drop legacy build from `build_linux.sh` (keep `docs/ASTRA*.zip`) | `analysis/astra/verify.py` and pipeline controls still pass. |
| 6 | Granular queue | `PR #55` Part A (split at cursor), then Part B (shared S3 pieces) | `PR #55` §2.5 and §3.9 parity and chaos tests. |
| 7 | Branch hygiene | Delete merged remote branches; close or rebase open PRs (`#24, #32, #39, #42, #43, #44, #55, #56`) | `git branch -r --merged main` shows `main` only. |

## Non-goals and risks

Non-goals: no changes to proof semantics (`BUDGET_EXCEEDED` stays undecided; speculative finds need independent exact verification), no dashboard/control-panel changes, and no new queue design beyond `PR #55`.

| Risk | Mitigation |
| :--- | :--- |
| Untracking ledger loses rows | Step 2 gates on SHA-256 match against S3 `done/`; files stay on disks. |
| Renaming `muse-resume/pipeline` breaks nodes | Step 3 keeps a 1-release symlink and updates a drained node first; `update.sh` holds unsafe updates. |
| Speculative work contaminates proof | Namespace isolation + worker `--ckpt-dir` refusal + mode-stamped signatures. |
| Cleanup collides with queue refactor | Ordering lands seams first; every step is independently mergeable and revertible. |
