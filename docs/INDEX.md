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
- `certificates/README.md` — certificate format and checks
- `docs/FABLE_REVIEW.md` — review hub, most-linked document
- `docs/CUTS_AUDIT.md` — current map of cuts and dead ends

## Search design

These documents explain how the enumeration prunes the search space.
Reviews under `docs/reviews/` check individual cuts.

- `docs/EXCLUSION_LIBRARY.md` — exclusion entries and status
- `docs/ASTRA_RESULTS.md` — ASTRA results, including refutations
- `analysis/root_caps/README.md` — root caps, unreviewed
- `docs/reviews/` — per-cut review verdicts

## Fleet operations

These documents explain how nodes claim work and report progress.
Generated files are marked; never hand-edit them.

- `docs/JOBS.md` — job types and claiming
- `docs/FLEET.md` — generated fleet state
- `docs/ORCHESTRATOR.md` — orchestrator behaviour
- `docs/ORACLE.md` — Oracle nodes
- `docs/COST_LEDGER.md` — modelled versus billed cost
- `docs/NOTIFICATIONS.md` — notification policy
- `docs/PIECE_QUEUE.md` — piece queue
- `docs/WORK_LIST_JOBS.md` — work-list jobs

## Dashboard and tests

These documents explain what the dashboard shows and how runs are tested.
Test rows behave exactly like production rows.

- `docs/DASHBOARD.md` — dashboard meaning and labels
- `docs/TEST_RUNS.md` — test run kinds and display
- `docs/EVALUATE.md` — evaluation procedure

## Code guides

Guides sit beside the code they describe.
Nothing links to most of them yet; this index is the fix.

- `rust/certsearch/README.md` — certificate search crate
- `rust/certcheck/README.md` — exact certificate checker
- `rust/certcheck-fast/README.md` — fast checker, exact one is reference
- `checks/README.md` — repository checks, including docs lint
- `cluster/node/README.md` — node agent

## Archive

Archived documents are historical record, not current truth.
They stay at their old paths with an archive banner.
The full list, with reasons, is in `docs/archive/README.md`.
