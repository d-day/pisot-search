# CI tiers (Turnstile)

Small patches should not wait for every test suite.\\
CI classifies the changed paths first, then runs only the tiers those paths can break.

## Which tier runs when

This is what `checks/classify_paths.py` does with each changed path.\\
A pull request runs the union of the tiers its paths ask for.

| Changed path | Adds | Why |
|---|---|---|
| Prose no test reads | none | `docs_only` |
| Dashboard page files, alone | `pages` | see below |
| Other `docs/*.html`, `.json`, `.js` | `analysis` `fleet` `cluster` | tests read them |
| `analysis/` | `analysis` | |
| `analysis/dashboard_page.js` | `analysis` `fleet` | `test_test_runs.py` reads it |
| `checks/` | `analysis` `cluster` | `checks/test_*.py` run in `cluster-rest-2` |
| `cluster/` | `cluster` `fleet` `analysis` | about 30 analysis tests mention it |
| `rust/` | `rust` `analysis` | `test_certsearch_suite.py` imports it; `rust` is 3 shards (`certcheck`, `certsearch`, `fast`) |
| `certificates/` | `rust` | |
| `muse-resume/`, `*.c`, `*.h` | `enum` `analysis` `fleet` `cluster` | fleet tests run the real `worker.py` |
| Other `*.py` | `analysis` | |
| Workflow, `Makefile`, `run_parallel.py`, `classify_paths.py`, `requirements*.txt` | all | `full` |
| Push to `main`, nightly, manual run | all | `full` |

A path outside this table adds no tier, so only the `checks` fast gate covers it.

## What counts as docs only

A file is docs only when no test reads it.\\
That is every `*.md` except those in `READ_BY_TESTS` (`checks/classify_paths.py`).\\
Pictures and archives under `docs/` count too.

- **Read by a test:** `AGENTS.md`, `docs/FABLE_REVIEW.md`, `docs/CUTS_AND_EXCLUSIONS.md`, `docs/COST_ACCOUNTING.md`, `docs/JOBS.md`, and a few more.
  These run `analysis`, `fleet` and `cluster`.
- **Pages and data:** `docs/dashboard.html`, `docs/fleet.json` and the other `.html`, `.json` and `.js` files under `docs/` are never docs only.
- **Renames:** the diff lists both the old and the new path, so code renamed into `docs/` is code.
- **New mentions:** `checks/test_classify_paths.py` fails when a test names a documentation file that is in neither `READ_BY_TESTS` nor `MENTIONED_ONLY`.

The diff is three-dot (`BASE...HEAD`), so only the pull request's own changes count, not what `main` gained since.

The `checks` fast gate runs on every pull request and starts at once, without waiting for the classifier.\\
It is the byte-compile of the Python trees, the secret scan, the test-notes check, and docs lint.\\
The results guard and survivor check join them when the pull request touches the ledger or the code that reads it.

- **Ledger paths:** `muse-resume/pipeline/q_search_results.jsonl`, `muse-resume/pipeline/ledger/`, `muse-resume/pipeline/evidence.py`.
- **Check code:** `checks/check_results.py`, `checks/check_survivors.py`, `checks/gitdiff.py`, `checks/ledger_pin.py` and its two pin files, the `Makefile` and `.github/workflows/tests.yml`.
- **Always:** pushes to `main`, the nightly run and manual runs check the whole ledger.
- **Skipped:** a pull request elsewhere does not re-check ledger data it did not change.

## The pages tier

A change to the dashboard page should not wait for the whole suite.\\
The `pages` tier runs `make test-pages` instead of `analysis`, `fleet` and `cluster` when every changed path is one of these (docs-only prose may come along):

- **Page files:** `docs/dashboard.html`, `docs/dashboard_sim.js`, `docs/exclusion_library.html`, `docs/intro.html`, `docs/tollbooth.html`, `analysis/dashboard_page.js`.
- **Page tests:** `analysis/test_dashboard_*.py`, `analysis/test_exclusion_library.py`, `analysis/test_watch_speed.py`.

`make test-pages` runs every test that reads those files:\\

- **Page tests:** the ones above.
- **Node checks:** `checks/test_nodes.py` and `checks/test_fleet.py`.
- **Run pages:** the 20 page-drawing tests of `analysis/test_test_runs.py` (`PAGES_RUN_TESTS` in the `Makefile`).

`checks/test_classify_paths.py` fails when another test starts reading a page file, or when a new page-drawing test is not in the list.\\
`docs/fleet.json`, `docs/disks.json`, `docs/certified_rows.json` and `docs/exclusion_library.json` are not page files: cluster and frontier tests read them too.\\
A full run never uses the `pages` tier; `analysis`, `fleet` and `cluster` cover it.

## Nightly-only analysis tests

Two analysis files run only on the nightly schedule: `analysis/test_cube_pair_consts_a.py` (~156 s) and `analysis/test_cube_pair_fp16_eval.py` (~106 s).
They were the longest pole of every full run, and the exact constants and FP16 builds they check change rarely.

- **Shards:** the six `analysis-*` jobs skip both files (`ANALYSIS_NIGHTLY` in the `Makefile`).
- **Nightly:** the `analysis-nightly` job runs `make test-analysis-nightly` on the schedule event only, both files in parallel.
- **By hand:** `make test-analysis` still runs them, and `make test-analysis-nightly` runs just the pair.
- **Guard:** `checks/test_shard_coverage.py` fails if either file re-enters a shard or leaves the nightly recipe.

## What blocks a merge

The single `turnstile` summary check is required in branch protection on `main`.\\
It passes when every tier that ran passed, and skipped tiers count as passing.\\
It fails when any tier that ran failed or was cancelled.

Before Turnstile, every pull request ran 18 jobs: 12 Python shards, 5 Rust shards, and `checks`.\\
A docs-only pull request now runs `changes`, `checks`, and `turnstile`.

The `ci-run-time` workflow still warns in three cases:

- **Pull request run:** over 2:30.
- **Push to `main` or nightly run:** over 5:00.
- **Test suite:** over 60 s.

## tollbooth

The 🚧 button on the dashboard opens `docs/tollbooth.html`.

It shows the last 30 runs and the warning lines, and has two lines you can drag to see how many notes you would get.

The `tollbooth` workflow (`checks/tollbooth.py`) starts after every finished `tests` run, on a pull request or on `main`. A run that was cancelled by a newer push is skipped.

It writes the data to the `tollbooth-data` branch, every time (`--min-merges 0`). The script default waits for 10 merged pull requests; the workflow turns that off.

It is its own workflow, so it adds no waiting to `tests`.

- **Limits:** the two run lines are `WARN_SEC` (200 s, pull requests) and `WARN_SEC_FULL` (320 s, pushes, nightly and manual runs) in `checks/ci_run_time.py`. The page draws the numbers the file states; dragging a line changes nothing in CI.
- **Stack by tier:** the header button recolours each bar by tier (`analysis`, `cluster`, `rust` and so on), plus waiting for a runner and idle gaps. The file's `tiers` field holds the seconds. Where tiers ran together, each second is shared equally. Rows without `tiers` are fetched again on the next write.
- **All of main:** the second tab plots every finished run on `main`, one dot per run, from `main-history.json` on the same branch.\\
  It costs one list call per update and reads no logs. It is about 33 bytes a run (17 KB for the first 541 runs), so roughly 1 MB a year.
- **History updates:** every start of the workflow adds new runs to `main-history.json`, in the same commit as the 30-run file.
- **Manual run:** `gh workflow run tollbooth.yml` writes the file now; `-f force=true` is no longer needed.
- **Rights:** `contents: write` is for the `tollbooth-data` branch only. It holds one file and no code.

## Caching

Each job that needs packages gets them from `.github/actions/python-deps`.

- **Python packages:** the installed environment (`.venv`) is cached, keyed on `cluster/requirements.txt` and the exact Python version.\\
  A cache hit skips `pip install`.
- **Rust:** toolchains, cargo registry, and build targets are cached as before.
  GMP/MPFR/MPC (built from C source by `gmp-mpfr-sys`, ~65 s cold) are cached separately under `~/.cache/gmp-mpfr-sys`, keyed on `rust/*/Cargo.lock`; a hit loads the prebuilt libraries instead of recompiling them.
- **`enum_q`:** the built binary is cached, keyed on the hash of `enum_q.c` and this workflow.\\
  A cache hit skips the compile; the solver self-test still runs.
- **Classifier checkout:** it fetches every commit but no file contents, and checks out only `checks/`.\\
  The three-dot diff needs the commit graph for the merge base, not the files.

## Timeouts

Every job has a `timeout-minutes`, so a hung step stops the job instead of holding the run for 20 minutes.\\
One `actions/checkout` hung for 22 minutes in a run of #656; without a limit nothing stopped it.

- **Rule:** about 3 times the longest job seen over the last 45 runs, rounded up to whole minutes, and never under 5 minutes.
- **Rust:** 8 minutes, from a cold build with no caches at all (133 s for the longest shard).
- **`checks`:** 10 minutes, because the ledger checks grow with every archived cell.
- **Values:** `changes` 5, `checks` 10, `pages` 6, `analysis` 8, `fleet` 5, `cluster` 5, `enum` 5, `rust` 8, `turnstile` 5.

## Flaky tests

A test that fails once and passes on rerun is flaky, not fixed.\\
Rerun the failed job once to unblock, then file an issue naming the test and the run.\\
Do not add automatic retries to a tier: a silent retry hides real breakage.\\
A test that flakes twice gets quarantined by name in the `Makefile` skip list, with the issue linked in a comment, until someone fixes it.

## Runner pressure

GitHub Free allows 20 jobs at once, and one full run is 19 jobs.

- **Why:** a push to `main` runs every tier, so it competes with open pull requests for runners.
- **Cap:** on pushes, `max-parallel` limits `analysis` to 4 jobs and `fleet`, `cluster` and `rust` to 2 each. That is at most 12 jobs at once, so about 8 slots stay free.
- **History:** the first caps (2 and 1) made pushes to `main` take 217–276 s instead of 95–140 s, because jobs waited their turn. The same jobs took the same time. Estimated with these caps: about 136 s.
- **Not capped:** pull requests, the nightly run and manual runs; every test still runs.
- **Hung fetch:** `GIT_HTTP_LOW_SPEED_LIMIT` and `GIT_HTTP_LOW_SPEED_TIME` only act on a transfer that has started and then slows down.\\
  They did not stop three `actions/checkout` hangs in `#693`, `#707` and `#708`: the log stopped after "Setting up auth" and the job waited until its timeout.
- **Checkout retry:** every checkout in `.github/workflows/tests.yml` runs with `timeout-minutes: 1` (2 for the full-history `changes` and `checks` jobs) and `continue-on-error: true`.\\
  If it did not succeed, `rm -rf .git` and a second checkout (2 minutes) run. A normal checkout takes a few seconds.
- **Why that:** one hung fetch once held a job for 11 minutes.

## Full runs

Pushes to `main` run every tier, so cross-tier breakage lands on `main` visibly, not silently.\\
The nightly schedule (03:17 UTC) and manual dispatch also run everything.\\
If a nightly run fails, treat it as a `main` failure: fix or revert before merging more.

## Applying Turnstile

The tiered workflow is installed at `.github/workflows/tests.yml`.\\
`main` branch protection requires the `turnstile` check.
