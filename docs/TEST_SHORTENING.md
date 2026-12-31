# Test shortening

This loop makes slow tests faster without making them weaker.
After each successful `tests` run on `main`, it asks a model (Fable by default) to shorten a few slow test files.
It accepts an answer only if mechanical checks show that the shortened file still catches what the original caught.

## How one batch runs

Each batch is one run of `.github/workflows/shorten-tests.yml`, in five jobs.
Each job holds only the permissions it needs.

1. **`select`:** ranks test files by recorded CI seconds (`checks/shard_weights.json`).
   It looks at the `n` slowest files not yet in the ledger and ranks them by how easy they look to shorten.
   "Easy" means sleeps, polling loops, oversized inputs, duplicated assertions and repeated fixtures, counted from the source.
   The reason is printed and copied into each pull request.
2. **`profile`:** a free pre-check, with no model and no token.
   It runs each candidate in ranked order, timing every test and the seconds spent in `time.sleep`.
   It keeps the first `m` files whose sleeping plus computing seconds could meet the acceptance bar.
   The rest are recorded as `skipped` at no cost; see "The pre-check" below.
3. **`propose`:** exchanges the run's GitHub OIDC token for an Anthropic access token, then sends one request per file.
   It never runs what the model returns.
   - **Batch:** by default all requests go in one Message Batch, at half price; see "Model switches" below.
   - **Prompt:** the slowest tests in full, every other test as a one-line stub, and at most `30,000` characters of imported code.
   - **Answer:** small find-and-replace edits, with room for `64,000` output tokens; each edit's old text must occur exactly once in the real file.
4. **`gate`:** runs the model's file with no token, no secrets and read-only access.
5. **`open-prs`:** opens one pull request per accepted file, and one ledger-only pull request for the rest and the skipped files.
   It then starts `tests` on each branch by hand, because a pull request opened by a workflow starts no checks itself.

Only `profile` and `gate` check out the whole repository, because the tests they run may read proof data as CI does.
The other jobs leave out `q_search_results.jsonl`, `ledger/` and `analysis/survivor_stats/data/` (about `145 MB` of `177 MB`), and never download them.

A batch does not start while an earlier `shorten/*` pull request is open, because that batch's spend is not on `main` yet.
Every job checks out the latest `main`, not the commit whose `tests` run started the batch, so it always reads the current ledger and code.

## Batch size

Two numbers in `checks/shorten_ledger.json` set how big each batch is.
Change them in a pull request.

- `top_n`: how many of the slowest unprocessed files to look at, `10` to start.
- `pick_m`: how many files that pass the pre-check to send to the model, `1`: one file per batch, so each result is seen before the next spend.

## The pre-check

The pre-check decides, for free, whether a file is worth a model call.
Its rule rests on what the first real batch showed: two files whose time was mostly child processes saved `1.1%` and `6.9%`.

- **Cuttable seconds:** time in `time.sleep` in the test process, plus that process's own computing.
- **Waiting:** everything else, mostly child processes, the network and the disk; treated as not cuttable.
- **Passes:** when its cuttable seconds alone reach the bar, the larger of `min_saved_s` and `min_saving` of its runtime.
- **Blind spot:** sleeps inside child processes count as waiting, so a file that could be cut by shortening a child's timeout is skipped.
- **Off switch:** set `precheck` to `false` in the ledger; `select`'s first `m` files then go straight to the model.

## Model switches

Three settings in `checks/shorten_ledger.json` choose how calls are made.
Change them in a pull request.

| Setting | Values | Default |
|---|---|---|
| `model` | Fable or Opus | `claude-fable-5-2` |
| `effort` | `high`, `medium` | `high` |
| `batch` | `true`, `false` | `true` |

- **`model`:** `claude-fable-5-2` (`8` / `40` USD per million tokens in / out) or `claude-opus-5-6` (`4` / `20`).
- **`effort`:** `medium` thinks less, so it costs less output, and it has not been measured on this loop.
- **`batch`:** the Message Batches API halves every token's price and usually answers within an hour; the job gives up after `5` hours.
  The batch id is saved in `proposals/batch.txt` first, so a run that gives up can still be collected.
- **Unknown values:** any other value stops `propose` before it calls anything.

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

All spend goes through the Anthropic service account, whichever model is set.

- **Gate line:** `approved_usd` in `checks/shorten_ledger.json`, `5.0` to start.
  A call is made only if spend so far plus that call's worst case stays under it, so the line is never passed.
  Drew approves more by raising it in a pull request.
- **Hard cap:** `30` USD in `checks/shorten_tests.py` (`HARD_CAP_USD`).
  Before each call, the script adds that call's worst case and refuses if the total would pass the cap.
- **Provider cap:** set a `30` USD spend limit on the Anthropic workspace, as a backstop.
- **Prices:** the list prices in `PRICES` in `checks/shorten_tests.py`, halved for batched requests.
  The repository variables `FABLE_USD_PER_MTOK_IN` and `FABLE_USD_PER_MTOK_OUT` override Fable's prices only.
  Both models always think, and thinking is billed as output, so it counts toward the cap.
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
- **Never re-attacked:** a file in the ledger, accepted, rejected or skipped by the pre-check.

## Phone notices

The loop sends Bark notices when the `PISOT_BARK_KEY` secret is set, and nothing when it is not.
Every notice has the title `shorten-tests` and default priority, so they all stack in one group, `node:shorten-tests`.
They are never auto-deleted, because they are the record of spend.

| Notice | When | Icon |
|---|---|---|
| batch sent | money committed | hourglass |
| approval line | budget stop | dollar |
| result | each run's end | tada or clipboard |
| loop halted | halt rule fired | stop |
| tune proposed | tune PR opened | arrows |
| run failed | any job failed | x |

- **Batch sent:** `propose` after it submits a Message Batch; results usually follow within an hour.
- **Approval line reached:** spend plus the next file's worst case would pass `approved_usd`; the run stays green.
- **Result:** one per run from `open-prs`: files shortened, the first rejection's reason, or files the pre-check skipped.
- **Repeats:** the approval-line and run-failed notices use fixed ids, so a repeat replaces the earlier notice instead of adding one.
- **Never sent from:** `profile` and `gate`, which run test and model code and get no secrets.

## Setup

These repository secrets must exist.
They are secrets, not variables, because the repository and its Actions logs are public, and only secrets are masked in logs.

- `ANTHROPIC_FEDERATION_RULE_ID`
- `ANTHROPIC_ORGANIZATION_ID`
- `ANTHROPIC_SERVICE_ACCOUNT_ID`
- `ANTHROPIC_WORKSPACE_ID`
- `REPO_OWNER_ID`, the numeric GitHub owner ID that `propose` checks before it asks for a token
- `PISOT_BARK_KEY`, optional: the Bark device key for phone notices

## Run by hand

These commands run one step locally.
`propose` needs `ANTHROPIC_ACCESS_TOKEN` in the environment.

```
python3 checks/shorten_tests.py select  --out sel.json
python3 checks/shorten_tests.py profile --selection sel.json --out profile
python3 checks/shorten_tests.py propose --files analysis/test_x.py --out proposals --profile profile/profile.json
python3 checks/shorten_tests.py gate    --file analysis/test_x.py --new proposals/analysis__test_x.py.py --out r.json
```

Tests: `python3 -m unittest discover -s checks -p test_shorten_tests.py`.
