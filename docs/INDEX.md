# Documentation index

This page is the map of the project's documents.
It says what each group is for, and which documents are current.
Archived documents stay in place, bannered, so old links keep working.

## Start here

New readers start with the public story, then the working entry point.
Agent rules live beside them.

- `README.md` — public story and headline claims
- `docs/RESEARCH_QUICKSTART.md` — working entry point
- `AGENTS.md` — rules for coding agents
- `docs/MODEL_ROUTING.md` — which model does which work
- `docs/DEV_ENVIRONMENT.md` — local setup

## Proof and claims

These documents state what is proven, and with what scope.
Scope matters: units, non-units, and `L = 1` are different claims.

- `docs/Pisot-family-conjecture.md` — family, conjecture, scope notes
- `docs/Pisot-prime-family-proof.md` — a Pisot polynomial for every member of the prime recurrence
- `docs/trace-minus-1-proof/README.md` — independent replication of the degree-16 lower bound
- `analysis/degree16-extension/README.md` — degree-16 extension of the `D(1) = 16` proof
- `certificates/README.md` — certificate format and checks
- `docs/FABLE_REVIEW.md` — review hub: mathematics awaiting independent review
- `docs/CUTS_AUDIT.md` — current map of cuts and dead ends
- `docs/CUTS_AND_EXCLUSIONS.md` — cuts and exclusions the production search uses
- `muse-resume/handoff_verify/herglotz/verdict.md` — Herglotz verdict, cited for the k≥29 disproof
- `muse-resume/handoff_verify2/caps/REPORT.md` — caps report; §4 proves the parity rule
- `muse-resume/handoff_verify2/nonunit/REPORT.md` — non-unit branch report, awaiting review

## Search design

These documents explain how the enumeration prunes the search space.
Reviews under `docs/reviews/` check individual cuts.

- `docs/EXCLUSION_LIBRARY.md` — exclusion entries and status
- `docs/ASTRA_RESULTS.md` — ASTRA results, including refutations
- `docs/ASTRA-Round-2.md` — ASTRA round 2
- `docs/ASTRA-branches.md` — whole-branch exclusions
- `docs/ASTRA-early.md` — excluding a branch from its first coefficient
- `docs/ASTRA-tree.md` — branching on the endpoint
- `docs/FABLE_OPTIMIZATION_RESULTS.md` — proofs of the Toeplitz and energy-LP cuts (`enum_q.c`), awaiting review
- `docs/SURVIVOR_BUDGETS.md` — survivor budgets; §5 is the soundness argument for `astra_candidates`
- `docs/CLAUDE_PRUNING_PROPOSALS.md` — pruning proposals and dead ends, awaiting review
- `analysis/survivor_stats/FABLE_ANALYSIS.md` — survivor analysis, awaiting review
- `analysis/root_caps/README.md` — root caps, unreviewed
- `analysis/root_coordinate_cuts/README.md` — root-coordinate certificates for `t = 14` to `17`
- `docs/reviews/` — per-cut review verdicts

## Fleet operations

These documents explain how nodes claim work and report progress.
Generated files are marked; never hand-edit them.

- `docs/CONTROL_SUMMARY.md` — operating procedures; carries a 2026-12-20 snapshot note
- `docs/NIMBLE_FLEET_CLEANUP.md` — fleet direction: granular sharing, fast git updates, `PISOT_MODE` switching
- `docs/JOBS.md` — job types and claiming
- `docs/FLEET.md` — generated fleet state
- `docs/ORCHESTRATOR.md` — orchestrator behaviour
- `docs/ORACLE.md` — Oracle nodes
- `docs/NOTIFICATIONS.md` — notification policy
- `docs/PIECE_QUEUE.md` — piece queue
- `docs/WORK_LIST_JOBS.md` — work-list jobs
- `docs/SHARED_WORK_LIST.md` — rulebook for the shared work list (`cluster/work_list.py`)
- `docs/CLAIM_ORDER.md` — which cells a node takes first
- `docs/RUNTIME_RECONCILIATION.md` — runtime reconciliation
- `docs/T14_T15_MULTINODE_PLAN.md` — `t = 14`, `t = 15` plan; open work remains
- `analysis/root_coordinate_cuts/ops/README.md` — staging a certificate recheck
- `analysis/root_coordinate_cuts/ops/jobs.md` — recipes for the Rust certificate engine

## Costs

These documents explain what the dashboard shows as cost, and how it relates to the bill.
Modelled spend and billed spend are different numbers.

- `docs/COST_LEDGER.md` — per-minute cost ledger
- `docs/COST_ACCOUNTING.md` — modelled spend is not the bill
- `docs/BILLED_COST.md` — billed cost on the dashboard

## Dashboard and tests

These documents explain what the dashboard shows and how runs are tested.
Test rows are drawn like production rows but never count toward the proof (`docs/TEST_RUNS.md`).

- `docs/DASHBOARD.md` — dashboard meaning and labels
- `docs/TEST_RUNS.md` — test run kinds and display
- `docs/EVALUATE.md` — evaluation procedure
- `docs/SMOKE_TESTS.md` — smoke-test tiers

## Code guides

Guides sit beside the code they describe.
Some are also linked from other documents; this index gathers them in one place.

- `rust/README.md` — Rust tools
- `rust/certsearch/README.md` — certificate search crate
- `rust/certcheck/README.md` — exact certificate checker
- `rust/certcheck-fast/README.md` — fast checker, exact one is reference
- `checks/README.md` — repository checks, including docs lint
- `cluster/node/README.md` — node agent
- `cluster/ops/README.md` — cluster scripts
- `cluster/relay/README.md` — pulse relay

## Not yet mapped

Some current documents are not listed here yet.
They include audits, measurements and research notes under `docs/` and `analysis/`.
Absence from this page does not mean a document is archived; only the archive list says that.

## Archive

Archived documents are historical record, not current truth.
They stay at their old paths with an archive banner.
The full list, with reasons, is in `docs/ARCHIVED_DOCS.md`.
