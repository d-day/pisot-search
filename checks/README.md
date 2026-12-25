# Repository checks

Six automated checks enforce the repository rules from [`AGENTS.md`](../AGENTS.md).\
They use only the Python standard library and `git`.

Run all six checks with `make check`.\
GitHub Actions runs them on every pull request and every push to `main`, alongside `make test`.

| Check | Command | On failure |
| :--- | :--- | :--- |
| Secret scan | `make check-secrets` | Fails the build |
| Results ledger guard | `make check-results` | Fails the build |
| Survivor check | `make check-survivors` | Fails the build |
| Test descriptions | `make check-test-notes` | Fails the build |
| Fleet list | `make check-fleet` | Fails the build |
| Docs lint | `make check-docs` | Warns only |

## Terms

These short names appear in the check rules below.

| Term | Meaning |
| :--- | :--- |
| Base | The earlier git commit your changes are compared against. |
| ARN | Amazon Resource Name, an AWS identifier that includes a private account number. |
| OCID | Oracle Cloud Identifier, Oracle's unique ID for a cloud resource. |
| ntfy | Push-notification service used to send alerts to Drew's phone. |
| Ledger | Committed record of finished search cells and survivors (`muse-resume/pipeline/q_search_results.jsonl` and `muse-resume/pipeline/ledger/`). |

## What each one checks

This table shows what each check scans and what makes it fail.\
Use it to diagnose a red check in CI or locally.

| Check | Target | What it enforces |
| :--- | :--- | :--- |
| Secret scan | Lines added since the base | Blocks cloud keys, tokens, private keys, real-looking EC2 instance IDs, EBS snapshot and volume IDs, Oracle OCIDs, AWS account IDs in ARNs or bucket URLs, literal `ntfy` topics, and files like `*.pem` or real `cluster/ops/clusters/*.env`. Placeholders such as `i-0123456789abcdef0` pass. |
| Results ledger guard | `muse-resume/pipeline/q_search_results.jsonl` and `muse-resume/pipeline/ledger/` | Every line must match `json.dumps` with no repeated task, no dropped task, and no altered survivor set. Archived `.gz` cells (`cluster/ledger_archive.py`) must hold one matching line, stay out of the main file, and never change or disappear. |
| Survivor check | Every survivor in the ledger | Recomputes the polynomial from $Q$ independently of the pipeline and verifies degree, bounds, and LLL status. Repeated survivors are noted; this check does not prove search completeness or re-run LLL. |
| Test descriptions | `docs/test_notes.json` | Applies `cluster/run_about.py` rules: three plain-English answers, short sentences, no code words, and no text copied from another run. |
| Fleet list | `docs/fleet.json` and [`docs/FLEET.md`](../docs/FLEET.md) | Matches node counts to the plan, cluster example files, and dashboard; blocks both Oracle groups existing together; enforces disk limits and alias-only frozen disks; compares against private `docs/disk_ids.local.json` on the laptop. Never contacts a cloud; `verified_on` over 30 days only warns. |
| Docs lint | Markdown files added or changed since the base | Warns on plain prose paragraphs over 3 sentences or 50 words. |

## Choosing the base

Diff-based checks compare your branch against a base commit.\
These rules pick which commit is used.

| Context | Base commit |
| :--- | :--- |
| Default (local) | Merge base with `origin/main` |
| Manual override | `make check BASE=<commit>` |
| GitHub Actions CI | Pull request's base commit, or the commit before a push |

## Allowing a deliberately public value

Some values must stay public, such as the status bucket read by the dashboard.\
Add the SHA-256 printed by the secret scan to `checks/secret_allowlist.txt` with a short reason.\
The allowlist stores hashes only, so it never repeats the raw value.

## Opting a document out of the lint

The docs lint skips historical and pinned files listed in `checks/check_docs.py` (such as ASTRA notes and handoffs).\
Any other document can opt out by adding the HTML comment `<!-- docs-lint: off -->`.\
Use that opt-out only for connected proofs and derivations.

## Auditing existing files

The diff-based secret scan checks only newly added lines.\
Run `make audit-secrets` to scan every tracked file and report matches without failing the build.
