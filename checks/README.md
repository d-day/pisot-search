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
  Cells archived in `muse-resume/pipeline/ledger/` (one gzip file per cell, `cluster/ledger_archive.py`) must hold one such line for the cell their name says, may not also be in the main file, and are never changed or removed.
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
