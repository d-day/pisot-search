# Repository checks

Six checks that turn rules in [AGENTS.md](../AGENTS.md) into automated tests.\
They use only the Python standard library and git.

| Check | Command | On failure |
|---|---|---|
| **Secret scan** | `make check-secrets` | Fails the build |
| **Results ledger guard** | `make check-results` | Fails the build |
| **Survivor check** | `make check-survivors` | Fails the build |
| **Test descriptions** | `make check-test-notes` | Fails the build |
| **Fleet list** | `make check-fleet` | Fails the build |
| **Docs lint** | `make check-docs` | Warns only |

Run all six with `make check`.\
GitHub Actions runs them on every pull request and every push to `main`, alongside `make test`.

## What each one checks

This says what each check looks for, so you know why one failed.

- **Secret scan:** lines added since the base, and the text files inside every zip added or changed since then.\
  It opens zips inside zips, and archives split into `name.zip.part001`, `.part002` pieces.\
  A zip it cannot open, or one with a file over 64 MB, fails the check, because unscanned is not cleared.\
  It catches cloud keys, tokens, private keys, real-looking EC2 instance IDs, EBS snapshot and volume IDs, Oracle OCIDs, AWS account IDs in ARNs or bucket URLs, literal ntfy topics, and files such as `*.pem` or real `cluster/ops/clusters/*.env`.\
  Placeholders like `i-0123456789abcdef0` pass.
- **Results ledger guard:** `muse-resume/pipeline/q_search_results.jsonl`.\
  Every line must be exactly as `json.dumps` writes it, with no repeated task.\
  Against the base, no task may disappear and no existing survivor set may change.\
  Cells archived in `muse-resume/pipeline/ledger/` (one gzip file per cell, `cluster/ledger_archive.py`) must hold one such line for the cell their name says, may not also be in the main file, and are never changed or removed.\
  Each also needs its summary file `<cell>.compact.json` beside it (`ledger_archive.py summarize`), which the dashboard reads; `analysis/test_ledger_compact.py` checks that every summary matches its cell file.\
  **Origin:** every task added since the base (to the main file, or as a new cell file) must carry an `origin` field that a worker writes: `mode` `proof` or `test`, the run, the commit and the piece table.\
  A proof origin names its commit.\
  A test origin passes only when its run is listed, with a reason, in `checks/approved_test_origins.json`, so importing a test run's cell into the ledger is a reviewed decision.\
  A new task with no origin (an older worker wrote it) passes only when `checks/origin_exceptions.json` lists its cell with a reason, and never for an unapproved test run.\
  Tasks already in the ledger are not asked; `cluster/ledger_archive.py add` applies the same rule (`--allow-no-origin` for an older record).
- **Survivor check:** every survivor in the ledger.\
  The saved polynomial must be exactly the one its $Q$ gives, tested without the pipeline's code.\
  A row marked `"slim": ["A_coeffs_asc"]` (`ledger_archive.py add --slim`) may leave the saved polynomial out, to keep a very large cell under GitHub's 100 MB limit.\
  Without that mark, a missing polynomial fails.\
  Degree, bounds and LLL status must fit too.\
  Repeated survivors are only noted.\
  It does not show that the search found every candidate, and it does not redo the LLL step.
- **Test descriptions:** `docs/test_notes.json`, by the rules every test run's description must meet (`cluster/run_about.py`): three answers, short sentences, no code words, no text copied from another run.
- **Fleet list:** `docs/fleet.json`, the list of every node ([FLEET.md](../docs/FLEET.md)).\
  Node counts must match the plan, each cluster example file and the dashboard must match the list, and the small and big Oracle groups cannot both exist.\
  It also checks each node's disk against its smallest and largest size, and the list of frozen disks (snapshots and the like) by alias: the file may hold no cloud id.\
  On the laptop it also compares the aliases with the private `docs/disk_ids.local.json`.\
  It never contacts a cloud; `verified_on` older than 30 days only warns.\
  The file records whether a machine exists, never whether it is running; the dashboard shows that.\
  `python3 checks/check_fleet.py --refresh` (read-only, WSL) compares the file with the clouds and prints differences; it changes nothing.
- **Docs lint:** Markdown files added or changed since the base.\
  It warns about prose paragraphs over 3 sentences or 50 words.\
  It also warns about tables over 3 columns, headers over 2 words, cells over 6 words, sections opening without prose, and a `Plain English:` label.\
  It does not judge jargon, the rendered page, or screenshot currency.

## tollbooth

`checks/tollbooth.py` turns the last 30 finished `tests` runs into `tollbooth.json` for `docs/tollbooth.html`, using the same numbers as the CI time warning below.\\
`.github/workflows/tollbooth.yml` runs it after every finished `tests` run (pull request or `main`) and publishes to the `tollbooth-data` branch every time (`--min-merges 0`); see `docs/CI.md`, "tollbooth".\\
It also keeps `main-history.json` (every finished run on `main`, no logs read) up to date on every start.\\
`python3 checks/tollbooth.py --repo OWNER/NAME --dry-run --out x.json` builds the file and publishes nothing.

## The CI time warning

`checks/ci_run_time.py` times each finished `tests` run, so a slow merge wait is noticed without anyone opening the Actions page.\
`.github/workflows/ci-run-time.yml` runs it after `tests` ends, as its own workflow, so it adds no waiting to `tests`.

- **Whole-run lines:** 150 s for a pull request (`WARN_SEC`) and 300 s for a push to `main`, a nightly or a manual run (`WARN_SEC_FULL`), from the run starting to its last job finishing.\
  A full run always takes longer: it runs every tier, and the runner cap on pushes queues jobs.
- **Suite line:** a test suite over its own 60 s warning (`checks/run_parallel.py`) is listed in the note and the run's annotations.\
  Alone it posts no note, because each note is an email.
- **Where the note goes:** a comment on the pull request, or on the commit for a push to `main`.\
  It also writes a `::warning` line and the run summary.
- **Cause line:** a checkout over 60 s, jobs starting over 45 s apart (runner queue), or one job over 90 s, in that order.
- **Never fails:** a cancelled run is skipped, and a failed post only warns.
- **Safety:** the workflow runs the copy on `main` and checks out `main`, never the pull request's code.\
  Keep it that way.
- **First use:** a `workflow_run` workflow only starts once it is on `main`, so it cannot be tried on its own pull request.\
  `python3 checks/ci_run_time.py --repo OWNER/NAME --run-id ID --dry-run` shows the note for any finished run, posting nothing.

`checks/test_ci_run_time.py` is a unit test, so `make test` runs it, not `make check`.

## How the analysis test jobs are balanced

`make test-analysis-1` to `make test-analysis-6` are the six CI jobs that share the `analysis/` tests.\
A run is only as fast as its slowest job, so each job needs about the same seconds of work.

- **Weights file:** `checks/shard_weights.json` lists the expected seconds of each test file.\
  `run_parallel.py --shard K/6 --weights checks/shard_weights.json` hands out the longest files first, each to the job with the least work so far.
- **New files:** a file with no entry counts `5` seconds (`--default-weight`).\
  It still runs in exactly one job.
- **Refresh:** download the logs of a few finished `tests` runs with `gh api --allow-escape-sequences repos/OWNER/NAME/actions/jobs/JOB_ID/logs > x.log`.\
  Then run `python3 checks/run_parallel.py --update-weights checks/shard_weights.json x.log ...`, which writes the median seconds per file.\
  A stale file only makes the jobs less even; it never skips a test.
- **Pinned weights:** `checks/shard_weights_pinned.json` holds weights set by hand, so that a refresh does not undo them.\
  `analysis/test_decouple_check.py` and `analysis.test_share_long [2/3]` are pinned at `160`, so the balancer gives each of them a job with little else.\
  They use only about `12` to `14` CPU seconds, but their wall time depends on timing: about `49` to `54` s with a job to themselves, and `83.5` s once `test_decouple_check.py` shared a job with two other heavy tests.\
  `--update-weights` keeps the pins. Check them against the `[parallel] ... suites passed in` line of each job, and change them only with a measurement of the slowest job.
- **Preview:** `--list` prints what a job would run, with the seconds it expects, and runs nothing.
- **Pieces:** a module larger than a fair share is split into pieces with `--shard-unittest` (`ANALYSIS_PIECES` in the `Makefile`).\
  A piece is `module [k/n]` and is weighed and dealt out like a file, so its pieces can land in different jobs.\
  A job can be no faster than its largest file or piece.\
  The weights of `analysis.test_walk_evidence [k/3]` are the old whole-file median divided by 3, until a refresh measures them.
- **One pool:** each job runs one pool of `TEST_JOBS` processes (CI passes `4`, the runner's cores).\
  Before, five jobs also ran a second pool beside the first, so up to 6 test processes shared 4 cores.
- **Guard:** `checks/test_shard_coverage.py` reads the real recipes and fails if the six jobs together do not run what `make test-analysis` runs, each suite once and every piece of a split module.\
  It also fails for a test file in `analysis/` or `cluster/` that no job runs and is not in `KNOWN_UNRUN`, the commented list of files that are unrun on purpose or not yet decided.\
  It needs `make`, so it is skipped on a machine without it.

## The visibility test

`checks/test_node_work_is_visible.py` keeps work on a node visible on the dashboard.\
It is a unit test, so `make test` runs it, not `make check`.

- **Jobs:** every kind of job that is on, written with no description, must be refused where the node reads the list.\
  A stopped or finished job is not asked, so `job.py stop` and `show` still work on it.
- **Runners:** the program runner and the watcher refuse a run with no description, as the search runners do.\
  A refused watch still keeps its node from powering off under the program.
- **Doors:** every script that can run a command on a node is on a list in the test.\
  A new one fails the test until it is wrapped as a job, or joins `HARNESS` with a reason in a pull request that Drew reads.
- **Open doors:** `OUTSIDE_THE_HARNESS` held the scripts the audit of 2026-12-26 found open.\
  It is empty now, and a test fails if anything is put back on it.
- **The library:** `cluster/ops/lib.sh` defines `node_ssh`, which sends any text to a node.\
  No file outside `cluster/ops/` may load it, except the two in `LIBRARY_USERS` (the orchestrator's `watchdog.py` and `check_fleet.py`), which pass only text they write themselves.\
  A new loader fails the test, and so does an entry that no longer loads it.
- **What it cannot do:** stop a person with an SSH key from typing a command.\
  The dashboard's `unmanaged activity` mark shows that case, without saying what the command is.

## Choosing the base

The checks compare your changes with an earlier commit, called the base.

- **Default:** the merge base with `origin/main`.
- **Override:** `make check BASE=<commit>`.
- **In CI:** the pull request's base commit, or the commit before a push.

## Allowing a deliberately public value

Some values must be public, such as the status bucket the dashboard reads.\
Add the SHA-256 that the secret scan prints to `checks/secret_allowlist.txt`, with a reason.\
The allowlist holds hashes, so it never repeats the value.

## Opting a document out of the lint

The lint skips historical and pinned files listed in `check_docs.py` (ASTRA notes, handoffs).\
Any other file can opt out with the line `<!-- docs-lint: off -->`.\
Use it for proofs and derivations.

## Auditing existing files

`make audit-secrets` scans every tracked file and reports matches without failing.\
Use it to find old problems the diff-based scan does not see.
