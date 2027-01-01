# Repository checks

*Future home: `pisot-lab` (primary; `check_results.py`/`check_survivors.py` → `pisot-ledger`/`pisot-check`, `check_nodes.py`/`ci_run_time.py`/`test_node_work_is_visible.py` → `pisot-fleet`)*

Six stdlib+git checks enforce [AGENTS.md](../AGENTS.md) rules.
Run all six with `make check`; GitHub Actions runs them alongside `make test` on every PR and push to `main`.

| Check | Command | Failure |
|---|---|---|
| Secret scan | `make check-secrets` | Fails build |
| Ledger guard | `make check-results` | Fails build |
| Survivor check | `make check-survivors` | Fails build |
| Test notes | `make check-test-notes` | Fails build |
| Nodes, disks | `make check-fleet` | Fails build |
| Docs lint | `make check-docs` | Warns only |

## What each check enforces

Each check targets a distinct failure mode.

- **Secret scan:** scans added diff lines and text inside added/changed zips (nested zips and `name.zip.part001`, `.part002` splits included).
  Unreadable zips or files >64 MB fail the check.
  Catches cloud keys, tokens, private keys, real-looking EC2 instance IDs, EBS snapshot/volume IDs, Oracle OCIDs, AWS account IDs in ARNs/bucket URLs, literal ntfy topics, `*.pem`, and real `cluster/ops/clusters/*.env`.
  Placeholders like `i-0123456789abcdef0` pass.
- **Ledger guard:** `muse-resume/pipeline/q_search_results.jsonl`.
  Requires canonical `json.dumps` formatting, no duplicate tasks, no removed tasks, and unchanged survivor sets vs base.
  Per-cell archives under `muse-resume/pipeline/ledger/` (`cluster/ledger_archive.py`) must hold one matching cell line, stay out of the main file, never change or vanish, and pair with `<cell>.compact.json` (`ledger_archive.py summarize`; checked by `analysis/test_ledger_compact.py`).
  **Origin:** tasks added since base need worker-written `origin` (`mode` `proof` or `test`, run, commit, piece table).
  Proof origins name their commit.
  Test origins require a reasoned entry in `checks/approved_test_origins.json`.
  Missing-origin legacy additions require a reasoned entry in `checks/origin_exceptions.json` (never for unapproved test runs); `cluster/ledger_archive.py add` enforces the same rule (`--allow-no-origin` for older records).
  Existing ledger tasks are grandfathered.
- **Survivor check:** `make check-survivors` runs the hash-pin (`checks/ledger_pin.py survivors`), not the full check: `checks/check_survivors.py` re-verifies every ledger survivor without pipeline code (saved polynomial must match its $Q$, degree, bounds, and LLL status), and the pin stands for its last clean pass over identical blobs. Refresh with the full script once, then `python3 checks/ledger_pin.py survivors --write`. The compact-summary full check (`cluster/ledger_archive.py summarize --check`, in `analysis/test_ledger_compact.py`) is pinned the same way (`compact_pin.json`).
  `"slim": ["A_coeffs_asc"]` (`ledger_archive.py add --slim`) permits omitting the saved polynomial to stay under GitHub's 100 MB limit; otherwise missing polynomials fail.
  Repeated survivors are only noted.
  Does not prove search completeness or re-run LLL.
- **Test descriptions:** validates `docs/test_notes.json` per `cluster/run_about.py` rules (three answers, short sentences, no code words, no copied text).
- **Nodes and disks:** `check_nodes.py` checks the cluster example files, the dashboard's node names and feeds, and `docs/disks.json` (disk limits, frozen disks), with no list of nodes.
  Compares aliases with private `docs/disk_ids.local.json` on the laptop.
  Offline only; `verified_on` >30 days only warns.
  Never talks to a cloud; `bash cluster/ops/node.sh describe all` (read-only, WSL) shows what each cloud says.
- **Docs lint:** checks changed Markdown files for paragraphs >3 sentences or 50 words, tables >3 columns, headers >2 words, cells >6 words, sections opening without prose, and `Plain English:` labels.
  Does not judge jargon, rendered pages, or screenshot currency.

## tollbooth

`checks/tollbooth.py` turns the last 30 finished `tests` runs into `tollbooth.json` for `docs/tollbooth.html` and updates `main-history.json` (no logs read).
`.github/workflows/tollbooth.yml` runs it after every finished `tests` run and publishes to `tollbooth-data` (`--min-merges 0`; see `docs/CI.md`).
Dry-run: `python3 checks/tollbooth.py --repo OWNER/NAME --dry-run --out x.json`.

## CI time warning

`checks/ci_run_time.py` runs via `.github/workflows/ci-run-time.yml` after `tests` ends so it adds no wait.
Unit test: `checks/test_ci_run_time.py` (runs in `make test`, not `make check`).

- **Thresholds:** `WARN_SEC` 200 s (PR), `WARN_SEC_FULL` 320 s (`main` push, nightly, manual).
- **Data file (off by default):** `--limits-url URL` reads `{"pr": s, "full": s}` from a public `status_ci_limits.json` object (the status bucket; its `status_` prefix is what makes it public). Each value must be 60 to 1800 s; a missing file or a refused value falls back to the constants above and says so. `--warn-sec` still wins. `ci-run-time.yml` does not pass the flag yet, so nothing changes until it does.
- **Suite line:** suites >60 s (`checks/run_parallel.py`) are listed in the note and annotations; alone they post no note.
- **Output:** PR or `main` commit comment, `::warning` line, and run summary.
- **Cause order:** checkout >60 s, job-start gap >45 s (runner queue), or single job >90 s.
- **Never fails:** skips cancelled runs; failed posts only warn.
- **Safety:** always runs and checks out `main`, never PR code. Keep it that way.
- **Testing:** `workflow_run` only fires from `main`; preview with `python3 checks/ci_run_time.py --repo OWNER/NAME --run-id ID --dry-run`.

## Analysis test sharding

`make test-analysis-1` to `make test-analysis-6` balance `analysis/` tests across 6 CI jobs (`run_parallel.py --shard K/6 --weights checks/shard_weights.json`, longest-first greedy; `--list` previews).

- **Defaults:** unlisted files weigh `5` s (`--default-weight`) and still run once.
- **Refresh:** automatic after each successful `tests` run on `main`: `.github/workflows/shard-weights.yml` runs `checks/update_shard_weights.py` on that run's log and opens a pull request only when the file moves (one weight at most 2x per refresh, unmentioned suites keep their weight). By hand: download logs via `gh api --allow-escape-sequences repos/OWNER/NAME/actions/jobs/JOB_ID/logs > x.log`, then run `python3 checks/run_parallel.py --update-weights checks/shard_weights.json x.log ...` (writes median seconds).
- **Pins:** `checks/shard_weights_pinned.json` preserves manual weights across refreshes.
  `analysis/test_decouple_check.py` and `analysis.test_share_long [2/3]` are pinned at `160` (~12–14 CPU s, ~49–54 s solo vs 83.5 s shared).
  Change pins only after measuring the slowest job (`[parallel] ... suites passed in`).
- **Pieces:** `--shard-unittest` (`ANALYSIS_PIECES` in `Makefile`) splits large modules into `module [k/n]` pieces; `analysis.test_walk_evidence [k/3]` uses the old whole-file median / 3 until refreshed.
- **Pool:** one pool of `TEST_JOBS` processes per job (CI passes `4`, matching runner cores).
- **Guard:** `checks/test_shard_coverage.py` verifies the 6 jobs match `make test-analysis` with every piece once and catches unlisted `analysis/` or `cluster/` tests outside `KNOWN_UNRUN`.
  Skipped when `make` is absent.

## Node visibility test

`checks/test_node_work_is_visible.py` (runs in `make test`) keeps node work visible on the dashboard.

- **Jobs:** active jobs without descriptions must be refused on read; stopped/finished jobs still allow `job.py stop` and `show`.
- **Runners:** program runner and watcher refuse undescribed runs; a refused watch still prevents power-off under the program.
- **Doors:** every script that runs commands on a node must be wrapped as a job or listed in `HARNESS` with a PR-reviewed reason.
- **Open doors:** `OUTSIDE_THE_HARNESS` (from the 2026-12-26 audit) must stay empty.
- **Library:** only `cluster/ops/` and `LIBRARY_USERS` (orchestrator `watchdog.py`) may source `cluster/ops/lib.sh` (`node_ssh`); stale entries fail too.
- **Limit:** cannot stop direct SSH typing; the dashboard flags that as `unmanaged activity`.

## Base, allowlist, opt-out, and audit

Common flags and files used across the checks.

- **Base:** defaults to merge base with `origin/main`; override with `make check BASE=<commit>` (CI uses PR base or pre-push commit).
- **Allowlist:** add SHA-256 hashes (never raw values) of intentionally public strings to `checks/secret_allowlist.txt` with a reason.
- **Docs opt-out:** `check_docs.py` skips paths in its `EXEMPT` list (ASTRA notes, handoffs) or files containing `<!-- docs-lint: off -->` (use for proofs/derivations).
- **Full audit:** `make audit-secrets` scans all tracked files without failing.
