# Test shortening

This loop makes slow tests faster without making them weaker.
After each successful `tests` run on `main`, it asks Fable to shorten a few slow test files.
It accepts an answer only if mechanical checks show that the shortened file still catches what the original caught.

## How one batch runs

Each batch is one run of `.github/workflows/shorten-tests.yml`, in four jobs.
Each job holds only the permissions it needs.

1. **`select`:** ranks test files by recorded CI seconds (`checks/shard_weights.json`).
   It looks at the `n` slowest files not yet in the ledger and picks the `m` easiest to shorten.
   "Easiest" means sleeps, polling loops, oversized inputs, duplicated assertions and repeated fixtures, counted from the source.
   The reason is printed and copied into each pull request.
2. **`propose`:** exchanges the run's GitHub OIDC token for an Anthropic access token, then makes one `claude-fable-5-2` call per file.
   Fable answers with small find-and-replace edits, not the whole file; each edit's old text must occur exactly once.
   At most `100,000` characters of imported code go into one prompt, and the call is streamed with room for `64,000` output tokens.
   It never runs what the model returns.
3. **`gate`:** runs the model's file with no token, no secrets and read-only access.
4. **`open-prs`:** opens one pull request per accepted file, and one ledger-only pull request for the rest.
   It then starts `tests` on each branch by hand, because a pull request opened by a workflow starts no checks itself.

Only `gate` checks out the whole repository, because the test being shortened may read proof data as CI does.
The other jobs leave out `q_search_results.jsonl`, `ledger/` and `analysis/survivor_stats/data/` (about `145 MB` of `177 MB`), and never download them.

A batch does not start while an earlier `shorten/*` pull request is open, because that batch's spend is not on `main` yet.

## Batch size

Two numbers in `checks/shorten_ledger.json` set how big each batch is.
Change them in a pull request.

- `top_n`: how many of the slowest unprocessed files to look at, `10` to start.
- `pick_m`: how many of those to send to Fable, `2` to start.

## Self-tuning

Every few batches, Fable reviews how the loop is doing and proposes new settings.
It proposes through a pull request, so nothing changes until Drew merges it.

- **When:** once `tune_every_files` (`6`) more files are in the ledger since the last tune; that run tunes instead of shortening.
- **What it may change:** `top_n` (`2`-`50`), `pick_m` (`1`-`5`, never above `top_n`), `min_saving` (`0.10`-`0.90`) and `min_saved_s` (`1`-`120`).
- **Never tunable:** `approved_usd`, the `30` USD hard cap, the stop rule and the gate checks.
- **Invalid proposals:** an unknown key, a missing key or an out-of-range value rejects the whole proposal; only its cost is recorded.
- **Cost:** each tune is one Fable call, counted in the same budget (`tunes` in the ledger).
- **Off switch:** set `tune_enabled` to `false` in the ledger.

## The gate

The gate is the set of checks an answer must pass before it becomes a pull request.
Any failure discards the answer and records why.

- **Inventory:** no test function removed, and no assertion kind (`assertEqual`, `assert`, `assertRaises` and the rest) fewer in any function.
- **Tests pass:** the shortened file passes on the runner.
- **Measured seconds:** best of 2 runs before and best of 2 after, on the same runner.
  An answer must save at least `25%` and at least `5` measured seconds (`min_saving`, `min_saved_s` in the ledger).
- **Mutation sample:** a mutant is a deliberately broken copy of the code the test imports (a flipped comparison, `+` for `-`, a constant plus one, `return None`).
  Mutants the original test does not catch are skipped.
  The shortened test must fail on every mutant the original catches, with at least `2` such mutants.

## Money

All spend comes from the Fable API credits through the Anthropic service account.

- **Gate line:** `approved_usd` in `checks/shorten_ledger.json`, `5.0` to start.
  A call is made only if spend so far plus that call's worst case stays under it, so the line is never passed.
  Drew approves more by raising it in a pull request.
- **Hard cap:** `30` USD in `checks/shorten_tests.py` (`HARD_CAP_USD`).
  Before each call, the script adds that call's worst case and refuses if the total would pass the cap.
- **Provider cap:** set a `30` USD spend limit on the Anthropic workspace, as a backstop.
- **Prices:** `8` USD per million input tokens and `40` per million output tokens, the `claude-fable-5-2` list price in `checks/shorten_tests.py`.
  The repository variables `FABLE_USD_PER_MTOK_IN` and `FABLE_USD_PER_MTOK_OUT` override them.
  Fable always thinks, and thinking is billed as output, so it counts toward the cap.
- **Cut-off answers:** an answer stopped by the output limit is recorded in `void_calls` and counted as spend.
  The file stays eligible; the second cut-off records it as rejected.
- **Stop rule:** a batch in which no file saves `10%` sets `halted` in the ledger, and later runs stop.
  This is separate from the `25%` acceptance bar.

Each pull request states its tokens in, tokens out and dollars, plus the running total.

## Scope

This says which test files the loop may touch.

- **Never deleted:** this loop never deletes a test.
  Deletions are the separate list in issue #823.
- **Out of scope:** files that pin a hash (64 hex digits in the file) and files in `checks/shorten_excluded.json`.
- **Never re-attacked:** a file in the ledger, accepted or rejected.

## Setup

These repository secrets must exist.
They are secrets, not variables, because the repository and its Actions logs are public, and only secrets are masked in logs.

- `ANTHROPIC_FEDERATION_RULE_ID`
- `ANTHROPIC_ORGANIZATION_ID`
- `ANTHROPIC_SERVICE_ACCOUNT_ID`
- `ANTHROPIC_WORKSPACE_ID`
- `REPO_OWNER_ID`, the numeric GitHub owner ID that `propose` checks before it asks for a token

## Run by hand

These commands run one step locally.
`propose` needs `ANTHROPIC_ACCESS_TOKEN` in the environment.

```
python3 checks/shorten_tests.py select  --out sel.json
python3 checks/shorten_tests.py propose --files analysis/test_x.py --out proposals
python3 checks/shorten_tests.py gate    --file analysis/test_x.py --new proposals/analysis__test_x.py.py --out r.json
```

Tests: `python3 -m unittest discover -s checks -p test_shorten_tests.py`.
