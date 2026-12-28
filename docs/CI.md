# CI tiers (Turnstile)

Small patches should not wait for every test suite.\\
CI classifies the changed paths first, then runs only the tiers those paths can break.

## Which tier runs when

| Change | Tiers that run |
|---|---|
| Docs only (`*.md`, `docs/`) | `checks` fast gate only |
| `analysis/` or `checks/` | `checks` + `analysis` (6 shards) |
| `cluster/` | `checks` + `cluster` (3 shards) + `fleet` (3 shards) |
| `rust/` or `certificates/` | `checks` + `rust` (5 shards) |
| `muse-resume/`, `*.c`, `*.h` | `checks` + `enum` build/self-test + `analysis` |
| Workflow, `Makefile`, test runner, requirements | Everything |
| Push to `main`, nightly, manual run | Everything |

The `checks` fast gate runs on every pull request.\\
It is the secret scan, results guard, survivor check, test-notes check, and docs lint.\\
Non-docs changes also byte-compile the Python trees there, so syntax errors fail in seconds.

## What blocks a merge

Require the single `turnstile` summary check in branch protection.\\
It passes when every tier that ran passed, and skipped tiers count as passing.\\
It fails when any tier that ran failed or was cancelled.

Before Turnstile, every pull request ran 18 jobs: 12 Python shards, 5 Rust shards, and `checks`.\\
A docs-only pull request now runs `changes`, `checks`, and `turnstile`.\\
The `ci-run-time` workflow still warns when a whole run passes 2:00 or a suite passes 60 s.

## Caching

- Pip downloads are cached by `setup-python` against `cluster/requirements.txt`.
- Rust toolchains, cargo registry, and build targets are cached as before.
- The built `enum_q` binary is cached, keyed on the hash of `enum_q.c` and this workflow.\\
  A cache hit skips the compile; the solver self-test still runs.

## Flaky tests

A test that fails once and passes on rerun is flaky, not fixed.\\
Rerun the failed job once to unblock, then file an issue naming the test and the run.\\
Do not add automatic retries to a tier: a silent retry hides real breakage.\\
A test that flakes twice gets quarantined by name in the `Makefile` skip list, with the issue linked in a comment, until someone fixes it.

## Full runs

Pushes to `main` run every tier, so cross-tier breakage lands on `main` visibly, not silently.\\
The nightly schedule (03:17 UTC) and manual dispatch also run everything.\\
If a nightly run fails, treat it as a `main` failure: fix or revert before merging more.

## Applying Turnstile

The tiered workflow is proposed at `docs/ci/turnstile-tests.yml`.\\
The GitHub App that opened this PR lacks the `workflows` permission, so it cannot write `.github/workflows/` itself.\\
To apply: move that file over `.github/workflows/tests.yml`, delete the copy under `docs/ci/`, and push.\\
Then require the `turnstile` check in branch protection.
