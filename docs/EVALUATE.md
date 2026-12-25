# Evaluating a cut

`cluster/ops/evaluate.py` tests a candidate pruning cut on a fixed set of reference cells whose answers already sit in the committed ledger.\
Only the candidate runs; the ledger serves as the baseline.

## Terms

These short names appear in the evaluation commands and report fields below.

| Term | Meaning |
| :--- | :--- |
| Reference set | Fixed list of 6 `t=11` cells in `analysis/reference_cells.json` (~17,000 ledger seconds total). |
| Twin cell | A `B δ=0` cell paired with its `A δ=1` cache source at the same `(t, L)`. |
| Ledger seconds | Historical `elapsed` seconds recorded in the committed ledger (not a direct wall-time forecast on current hardware). |

## Use it

Run `evaluate.py run` to enqueue the test job, then `evaluate.py report` to compare finished results and cost from S3.

```bash
python3 cluster/ops/evaluate.py run cut-7 --searcher <commit> [--enum-q ENUM_Q_NAME=value] \
    --what "..." --learn "..." --series "..."
# start nodes with cluster/ops/start.sh, or let the job wait for them
python3 cluster/ops/evaluate.py report cut-7 --ledger s3://<bucket>/cost
```

| Subcommand / flag | Behaviour |
| :--- | :--- |
| `run` | Adds a shared test job ([`docs/JOBS.md`](JOBS.md)) over the reference cells without starting any machine. |
| `report` | Reads finished cells directly from the job's S3 queue without copying files from a node. |
| `--searcher` (required) | Pins the commit so every participating node runs the exact same searcher build. |
| `--what`, `--learn`, `--series` (required) | Plain-English dashboard description required for every test job ([`docs/TEST_RUNS.md`](TEST_RUNS.md)). |

## What the report checks

The report verifies answer parity, compares search size, and sums job cost.\
Exit codes: `0` = all cells finished and matched; `1` = answer mismatch; `2` = answers matched so far but cells remain unfinished.

| Report section | What it checks |
| :--- | :--- |
| 1. Cells finished | Lists finished vs unfinished reference cells (cells skipped by a cap stay unfinished). |
| 2. Answers | Compares against the ledger using `analysis/check_test_run.py` rules (`EMPTY` vs `FOUND`, or missing/extra live survivors triggers exit `1`). |
| 3. Search size | Compares total candidate nodes vs ledger nodes over cells where neither side used a cache (lists excluded cached cells; smaller is better). |
| 4. Cost | Sums modelled dollars from the cost ledger ([`docs/COST_LEDGER.md`](COST_LEDGER.md)) labelled with this job (excludes draining, grace, and searcher builds; notes if `--ledger` omitted). |

## The reference set

`analysis/reference_cells.json` holds six `t=11`, `L=5..8` cells (~17,000 ledger seconds), rebuilt by `evaluate.py pick` and verified by unit test.

| Design rule | Detail |
| :--- | :--- |
| Why 6 cells | A `B δ=0` cell reads its `A δ=1` twin's cache; only pairs with a short twin are included, leaving `A11.1.5` + `B11.0.5` (the survivor-comparison cell) plus four `A δ=0` cells. |
| Fixed range | Locked to `t=11..13`, `L=5..8` regardless of future ledger growth so evaluations stay comparable over time. |
| Runtime | Actual wall time on current nodes has not been measured yet; time one run before relying on it. |

## Limits

Keep these boundaries in mind when interpreting a clean evaluation report.

| Limit | Detail |
| :--- | :--- |
| Not a mathematical proof | Matching answers only show no known polynomial was lost on these 6 cells; soundness requires mathematical review. |
| Small cells only | Heavy `δ=1` cells dominating `t=13` are absent; test those separately with `job.py --cells`. |
| Nodes ≠ wall time | Comparing wall time requires running the baseline as its own job on the same machine. |
| Read errors & retries | An S3 read failure looks unfinished; a cell run twice reports only its last answer. |
| Cost visibility | Cost appears only when nodes run with `PISOT_COST_LEDGER` enabled. |
