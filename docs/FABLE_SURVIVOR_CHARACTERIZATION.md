# Fable API survivor characterization

Speculative tooling: use Claude Fable via the Anthropic Batch API to
characterize hard (`BUDGET_EXCEEDED`) vs easy (`EMPTY`) survivors and propose
better certifier parameters / sharper bounds. **Fable output is conjecture.**
Every hypothesis carries a pre-registered mechanical falsification test run
locally on a cell-level holdout; nothing here writes to the ledger, closes a
cell, or decides Pisot-or-not. Same proof/speculative separation as the
search modes.

## Harness

`analysis/fable_survivor_characterization.py`:

- Loads `muse-resume/pipeline/q_search_results.jsonl` (read-only), dedupes by
  Q (duplicates fake cluster density), builds per-survivor features
  (cell, Q stats, sign changes, `F0`, `LB`, `F0-LB`, label from `lll_status`).
- Split by cell, not row: generation = t=11/12 undecided + B13δ1L3;
  holdout = B13δ1L4 + A13/B13 δ1L2. EMPTY controls stratified from the same
  cells as undecided (~4x). Positive controls (degree-16 trace -1,
  degree-38 trace -2 Qs) included **unlabeled**.
- Builds one Batch API request per cell-group with structured-JSON output
  (`clusters` / `hypotheses` with falsification predicate / `anomalies`).
- `falsify()` mechanically scores each hypothesis predicate's precision on
  holdout against its pre-registered floor: survives / falsified / no matches.
- `SpendLedger` tracks spend from response `usage` objects (the Admin API
  reports spend, not remaining balance; remaining = granted - spent).

## Dry run (default, no key, no spend)

```bash
python3 analysis/fable_survivor_characterization.py --dry-run \
  --ledger muse-resume/pipeline/q_search_results.jsonl \
  --out fable_batch_requests.jsonl
python3 -m pytest analysis/test_fable_survivor_characterization.py
```

Prints extraction stats (dedupe/labels), generation/holdout sizes, and a cost
estimate; writes Batch payloads as JSONL for review. Nothing is sent.

## Live run (not wired in this PR)

- Credits: Claude Max $100 API credits, claimable ~7 days after subscribing
  (~2026-12-29), expire at cycle end (~2027-01-22). Verify dates/prices at
  run time (spec estimate: Fable $8/M in, $40/M out; Batch halves both;
  ~$5-8 total for ~6k survivors).
- Set `ANTHROPIC_API_KEY` in the environment only. Never commit it, never
  paste it into chat/PRs. Model override via `FABLE_MODEL`.
- `--submit` currently refuses after payload review; wiring the actual Batch
  submission + result polling is the follow-up once payloads/schema are
  confirmed and credits are claimed.

## Sequencing vs recertify

Open decision: characterize before or after manually recertifying the 22
t=12 `BUDGET_EXCEEDED` survivors. Characterize-first is cheaper and may tell
recertify where to spend budget; recertify-first turns the 22 into labeled
training data. Lean: characterize first. Also open: recover status of the 4
missing-status t=11 survivors vs sending them as their own class (harness
keeps them labeled `missing`), and where run records live (cf. speculative
mode, PR #44).

## Remaining before spending

1. Confirm per-survivor schema on current main (harness assumes `Q`, `F0`,
   `LB`, `lll_status`; exact-check timing per survivor would strengthen the
   "needed extra compute" label).
2. Sanity-check extraction counts reproduce 5 / 22 / 1,099 / 1,126 undecided
   on the current ledger before any API call.
3. Claim credits, set `ANTHROPIC_API_KEY`, wire `--submit`, confirm model id
   and Batch pricing.
