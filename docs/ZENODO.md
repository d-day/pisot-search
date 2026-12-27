# Zenodo for large cell records

Zenodo is a free, public archive run by CERN for research data.
This page records what we learned about using it to hold the records that are too big for git.
It also says what that would cost us in flexibility.

Nothing here is built yet, and no Zenodo account exists for this project.

## Decision so far

This is what Drew decided on 2026-12-27.

- **Rule for now:** stop committing files of 50 MB or more to GitHub, no matter what.
- **Plan:** move large cell records to Zenodo later.
- **Not decided:** the licence, the author name, when to open the sandbox and the real account, and what a cell does in the meantime (see "Until Zenodo exists").

## Why we need it

A cell record is the one line a node writes for a finished cell (`done/<cell>.json` in the S3 queue).
`cluster/ledger_archive.py` stores each large one as a gzip file under `muse-resume/pipeline/ledger/t<t>/`.

GitHub refuses files over 100 MB, and it warns on files over 50 MB (GitHub's documented behaviour; not re-checked on 2026-12-27).
Every file committed also stays in the repository history for good, so every clone downloads it.

Measured on `main` at `78449aa`:

| Cell | Raw | Gzipped |
|---|---|---|
| `B_13_d1_L6` | 15.0 MB | 3.0 MB |
| `B_13_d1_L5` | 57.6 MB | 10.6 MB |
| `B_14_d1_L5` | 417.5 MB | 51.1 MB |

- **Whole archive:** `ledger/` holds 19 files, 69.7 MB gzipped.
- **Largest cell:** `B_14_d1_L5` is the first one over 50 MB gzipped, and its raw record is over 100 MB.
- **Growth:** only these three points are measured.
  How big the `t=15` and later cells get is a guess until they run.

## What Zenodo allows

All figures come from Zenodo's own help, policy and API pages, read on 2026-12-27.

| Limit | Value | Pages agree? |
|---|---|---|
| Per record | 50 GB, 100 files | yes |
| Per file | 50 GB | yes |
| Raised quota | 200 GB, 100 files | no |
| Records per account | no hard cap | yes |
| API rate | 100/min, 5000/h | one page |
| Open drafts | 1 new version at a time | one page |

- **Raised quota, help pages:** you can draw up to 150 GB more from an account allowance, by the "Manage storage" button on a draft.
- **Raised quota, policy page:** "higher quotas can be requested and granted on a case-by-case basis".
  The page that should explain the request (`help.zenodo.org/docs/deposit/manage-files/quota-increase`) returned 404 on 2026-12-27.
- **Over 200 GB:** only through a dedicated collaboration with Zenodo, not on request through support.
- **Not fair usage:** more than about 200 records, and splitting one large dataset into several records to get around the 50 GB limit.
- **Retention:** "the lifetime of the repository", which is the lifetime of CERN and at least 20 years.
  Zenodo promises nothing about files staying usable.
- **Checksums:** Zenodo stores an MD5 of each file, not a SHA-256.
- **Licence:** every public file needs one, and the metadata is CC0.
  The default for datasets is CC0.
- **Sandbox:** `sandbox.zenodo.org` needs its own account and token, can be wiped at any time, and issues test DOIs (prefix `10.5072`).

## What this means for us

Each point below follows from a limit above.

- **Bundles, not cells.**
  A record holds 100 files, and `t=14` alone has 27 cells.
  So cells must be packed into a few larger files, for example one tar per `t`.
- **Permanent and public.**
  An owner can delete a published record only within 30 days.
  After that Zenodo changes files only in "duly justified cases", such as exposed personal data.
  Publish only final data, never rows that are `BUDGET_EXCEEDED` (undecided).
- **Versions carry everything over.**
  A new version is a new record whose old files are imported, so a version's total size stays under the quota.
  Growth past 50 GB (200 GB with the raised quota) needs an arrangement with Zenodo first.
- **One writer.**
  Only one unpublished new version can exist at a time.
  So nodes keep writing to S3, and a single uploader publishes batches.
  The Zenodo token stays in `~/.config/pisot/cluster_secrets.env` and never goes on a node.
- **Git becomes an index.**
  It would hold, for each bundle, the name, size, `sha256` and Zenodo link.
  We pin the `sha256` ourselves, because Zenodo only gives MD5.
- **Checks.**
  `cluster/certify_rows.py` and `checks/check_survivors.py` read every survivor today.
  CI would have to download the bundles, or check only the index and leave the full check to a manual run.
  That needs its own design.
- **Dependency.**
  Reproducing the proof would need Zenodo to be reachable.
  Keep the S3 copy as well.
- **Speed.**
  Zenodo documents no bandwidth or timeout figure, and no resumable upload.
  A large file goes up as one `PUT`.
  Time a real upload on the sandbox, from a node, before relying on it.
- **Public name.**
  The author name and any affiliation on the record become public.
  The repository has no `LICENSE` file yet, so the licence for the data is a choice to make.

## Until Zenodo exists

A cell whose record would be 50 MB or more gzipped cannot go into `ledger/`.
Its record stays in S3 `done/`, and `cluster/certify_rows.py` will show the cell as having no ledger record.

`cluster/ledger_archive.py add --slim` already drops the second copy of each polynomial (`A_coeffs_asc`) and roughly halves a large cell.
Whether that is acceptable for a given cell is a review question, not decided here.

## Not verified

These are the points I could not settle from Zenodo's pages.
Each needs a test or a question to Zenodo support.

- Whether the raised 200 GB quota is self-service or case by case.
- Whether a published record's files can be changed for 30 days (help page) or only through support (record page).
- Upload speed from our nodes.
- Whether per-`t` records count as separate datasets or as splitting one dataset.
  Ask Zenodo support before relying on it.

## Proposed next steps

Each is its own small pull request, and each needs Drew's go.

1. **Size guard:** make `make check` fail on any new tracked file of 50 MB or more.
2. **Sandbox account:** Drew signs up at `sandbox.zenodo.org` and creates a token.
3. **Uploader:** one script that packs finished cells into bundles, uploads them to the sandbox, and writes the index.
4. **Timing:** upload a real bundle (about 400 MB) from a node through the job harness, and record the speed.
5. **Production:** after the licence and author name are chosen, the real account and the first published bundle.

## Sources

These are the Zenodo pages read on 2026-12-27.

- [Manage files](https://help.zenodo.org/docs/deposit/manage-files)
- [Manage storage quota](https://help.zenodo.org/docs/deposit/manage-quota/)
- [Manage versions](https://help.zenodo.org/docs/deposit/manage-versions/)
- [Manage records](https://help.zenodo.org/docs/deposit/manage-records/)
- [Size limitations FAQ](https://support.zenodo.org/help/en-gb/1-upload-deposit/80-what-are-the-size-limitations-of-zenodo)
- [Policies](https://about.zenodo.org/policies/)
- [Developers: REST API](https://developers.zenodo.org/)
