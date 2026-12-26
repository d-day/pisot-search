# Nimble Fleet Cleanup: Preparing for Granular Work and Work Stealing

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

> **Cleanup note.**\
> Files this record names that no longer exist (for example `cluster/control/`, `docs/control-mockup.html`, `cluster/all_shards_watchdog.sh`, `muse-resume/old_racer/`, `docs/archive/`, `analysis/test_patches.py`) were removed in the dead-code cleanup.\
> The last copy of each is in git tag `archive-2026-12`.\
> The text below is unchanged.

Status: proposal implemented in part by this PR; the rest is the agreed
sequence below.\
Written 2026-12-21 while the queue is being rebuilt for
granularity and work stealing (see PR #55, `docs/GRANULAR_WORK_DESIGN.md`,
and PR #44, speculative search mode).

## Demand

The fleet must become responsive and nimble:

1. Any node can stop and start, and share work, on a moment's notice.
2. Any node can be updated rapidly from git.
3. Any node can be taken off production proof search, handed to
   speculative performance testing, and brought right back to proof
   search — without a large penalty in either direction.

Today the fleet is close on (1) and (2) for whole cells, and explicitly
designed against (3).\
This PR cleans the repo up so the large queue
refactor lands on a small, well-defined surface instead of on every
script that ever ran a search.

## What blocks nimbleness today (measured in this repo)

These are the things that stopped machines sharing work quickly.

| Blocker | Evidence | Cost |
|---|---|---|
| Work is shared one cell at a time; pieces never leave the node | `docs/GRANULAR_WORK_DESIGN.md` §1; piece queue is local `q_search_checkpoint/split_*.json`; S3 queue (`cluster/s3_queue.py`) knows only cells | A node sits idle while others hold 14 cells; the run's end is set by the most expensive cell, not the fleet's total work |
| Hard pieces are serial | A resumed piece is never re-split; ~3,000 `resumed` vs 0 `split` attempts in one night's shadow ledgers | One core grinds 110 s at a time; cores idle at a cell's tail |
| Mode is a cluster lifetime, not a switch | PR #44, invariant 8: "changing mode means teardown and re-provision, never a flag flip" | Handing a node to speculative testing costs a teardown; handing it back costs another |
| The proof ledger is a tracked git file | `muse-resume/pipeline/q_search_results.jsonl` is 58 MB in the working tree; nodes must never `git reset --hard` because completed rows live in it (`AGENTS.md`, `docs/CONTROL_SUMMARY.md` SOP A) | Every results merge is a code change every node must fetch; updates need per-file checkouts and a special case in `cluster/node/update.sh` |
| Production code lives under a scratch name | The worker, kernel and solver are in `muse-resume/pipeline/`; `muse-resume/` also holds `old_racer/`, `optimization/`, `optimization2/`, `race_new/`, `handoff_verify*/`, `derivative_sieve/`, `inputs/` | Every refactor touches a name that means "resume scratch"; new contributors and new scripts copy the wrong path |
| Two generations of cluster tooling coexist | Canonical: `cluster/node/` + `cluster/ops/` + `cluster/s3_queue.py`.<br>Legacy: `cluster/aws_run.sh`, `cluster/gcp_*.sh` (4 scripts), `cluster/slurm_array.sbatch`, `cluster/all_shards_watchdog.sh`, `cluster/control/` (panel disabled in PR #35) | Operators must know which generation a node runs; fixes land in one and not the other |
| No single test entry, no CI | 15 test files across `analysis/`, `cluster/`, `cluster/control/`, `cluster/node/`, `cluster/ops/`; no `.github/`, no Makefile | A refactor of `worker.py` or `s3_queue.py` has no one-command gate; regressions are found on paid nodes |
| Branch and PR sprawl | 8 open PRs; ~24 remote branches already merged into `main` were still present at audit time | Reviewers cannot tell what is live; stale branches get mistaken for work in flight |

## Target contracts (what "nimble" means, measurably)

These are acceptance gates for the follow-up work, not aspirations.\
Numbers come from `docs/CONTROL_SUMMARY.md` §4 (measured 2026-12-20/21).

| Contract | Gate |
|---|---|
| Stop | Patient drain (`SIGUSR1`) to powered off ≤ 90 s; leases released so another node claims the work immediately, not after the 30 min TTL |
| Start | Request to service active ≤ 60 s (33 s measured today), worker searching ≤ 30 s after that |
| Share work | An idle core picks up an open piece from any active cell within 30 s (PR #55 Part B); run end is set by the largest piece, not the largest cell |
| Update from git | `update.sh` fetch + checkout + (only if `enum_q.c` changed) build ≤ 60 s on a node, with no in-flight work lost and no per-file checkout workarounds |
| Proof → speculative | One `node.env` change (`PISOT_MODE`) + patient drain + start: ≤ 5 min end to end, proof checkpoints and ledger untouched on disk |
| Speculative → proof | Same in reverse; speculative output stays in its own namespace and is never merged into the proof ledger (PR #44 invariants 1–7 still hold) |
| Proof safety | Switching, updating or stealing never changes a Q set or survivor set: parity by sorted-lines sha256 on a finished cell (PR #55 §2.5, §3.9) |

## What this PR does

Deliberately small and behaviour-preserving, so it can merge ahead of the
queue refactor without a parity run:

1. **Mode becomes a switch, not a lifetime.**\
   `cluster/node/run.sh` reads
   `PISOT_MODE` (`proof` default, `speculative`).\
   Speculative runs use
   `worker.py --ckpt-dir` isolation that already exists: their own
   checkpoint dir and results file under
   `$DATA/speculative/<run-id>/`, no `--s3-queue`, no `--shard`, no claim
   on the proof queue, and a mode-stamped job signature so a speculative
   "done" never satisfies a proof job.\
   This reverses PR #44 invariant 8
   and amends it: quarantine is now enforced by namespace and by the
   worker's own refusal to combine `--ckpt-dir` with `--s3-queue`, not by
   cluster lifetime.\
   Switching still happens only at a drained stop
   (exit 75) — never mid-task — so no work is lost in either direction.
2. **One test entry.**\
   `make test` (and `.github/workflows/tests.yml`) run
   every existing test suite: `analysis/`, `cluster/test_s3_queue.py`,
   `cluster/control/`, `cluster/node/test_update.py`, and the stubbed
   `cluster/ops/test_ops.sh`.\
   No test is rewritten; two suites that need
   Linux run in CI and in WSL locally.
3. **Runtime files stop polluting the checkout.**\
   `.gitignore` now covers
   `q_search_checkpoint/` anywhere, shard result files, and speculative
   run directories, so `git status` on a node shows only real edits —
   which is what `update.sh` checks before it will update.
4. **This document** as the inventory and sequence below, so the refactor
   PRs have one place that says what is canonical, what is legacy, and
   what happens in which order.

No search code (`enum_q.c`, `q_search.py`, `worker.py`, `s3_queue.py`)
changes in this PR, so no output parity check is needed for it.

## Cleanup inventory (follow-up PRs, in order)

Each row is one small PR.\
Do them in this order; the queue refactor
(PR #55 Parts A and B) lands between rows 2 and 3, on the seams row 1
creates.

| # | PR | Change | Guard |
|---|---|---|---|
| 1 | This PR | `PISOT_MODE` switch, test entry + CI, gitignore, this inventory | Existing tests green; proof path byte-identical |
| 2 | Untrack the ledger | `git rm --cached muse-resume/pipeline/q_search_results.jsonl`; S3 `done/` becomes the ledger of record; a read-only `fetch_results` step materialises the file for reporting.<br>Update `AGENTS.md` "check progress against … on origin/main" to name the S3 snapshot | Row count and sha256 of the materialised file match the last tracked version; nodes already use `$DATA/q_search_results.jsonl` via `run.sh`, so no node change |
| 3 | Canonical layout | `git mv muse-resume/pipeline pipeline/`; keep `muse-resume/pipeline` as a symlink for one release; point `cluster/node/{run,update}.sh`, `cluster/build_linux.sh`, ops and docs at the canonical path; then remove the symlink | `make test`; one node updates across the rename with in-flight work and resumes it |
| 4 | Archive legacy cluster tooling | `git mv cluster/{aws_run.sh,gcp_*.sh,slurm_array.sbatch,all_shards_watchdog.sh} cluster/archive/` and `cluster/control/ cluster/archive/control/` (panel disabled since PR #35); `cluster/archive/README.md` says what replaced each | Nothing outside docs and the archive references the old paths (`grep` gate in the PR) |
| 5 | Archive dead search generations | `git mv muse-resume/{old_racer,optimization,optimization2,race_new,handoff_verify,handoff_verify2,derivative_sieve} archive/` once row 3 lands; `cluster/build_linux.sh` drops its optional legacy-enumerator build | README's cited verifiers (`analysis/astra/verify.py`, pipeline controls) still run; the ASTRA `.zip` bundles in `docs/` stay — they hold code and data tracked nowhere else |
| 6 | Granular queue | PR #55 Part A (split at cursor), then Part B (shared S3 pieces) | PR #55 §2.5 and §3.9 parity and chaos tests |
| 7 | Branch hygiene | Delete every remote branch merged into `main`; close or rebase the 8 open PRs (#24, #32, #39, #42, #43, #44, #55, #56) so each is either merged or explicitly parked in its description | `git branch -r --merged main` shows only `main` |

## Non-goals

This work deliberately does not change these things.

- No change to what counts toward the proof.\
  `BUDGET_EXCEEDED` survivors
  stay undecided; speculative finds still need independent exact
  verification before they are reported (PR #44 invariants 1–7).
- No dashboard, atlas or control-panel work.\
  The dashboard keeps reading
  status objects; speculative activity stays invisible to coverage, as
  PR #44 requires.
- No new queue design here.\
  The design is PR #55; this PR only makes the
  repo small enough to implement it in reviewable pieces.

## Risks and how the sequence answers them

These are the things that could go wrong, and how each is handled.

| Risk | Answer |
|---|---|
| Untracking the ledger loses completed rows | Row 2 is gated on a sha256 match against S3 `done/`; the file stays on every disk, only git stops carrying it |
| Renaming `muse-resume/pipeline` breaks running nodes | Row 3 ships a symlink for one release and updates a drained node first; `update.sh` already holds updates that would strand in-flight work |
| A speculative run contaminates the proof | Namespace isolation plus the worker's existing `--ckpt-dir` refusals; mode is stamped on the run's records and on its job signature |
| Cleanup PRs collide with the queue refactor | Rows are ordered so seams (mode, tests, layout) land before the queue work, and each row is independently mergeable and revertible |
