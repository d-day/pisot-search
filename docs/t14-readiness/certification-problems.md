# t=14 readiness: certification problems

> [!NOTE]
> **TL;DR:** The row certifier cannot tell which code wrote a row, and t=14 cell records may outgrow what git can hold. Fix both before the first proof cell lands, or the row may be uncertifiable without reruns.

Assessed 2026-12-31 against `origin/main` `5b5bf5fe`. Tracking issue: #942. Companion notes: [cut problems](cut-problems.md) and [work problems](work-problems.md).

## How a row is certified today

[cluster/certify_rows.py](../../cluster/certify_rows.py) calls a row certified when four things hold. Every universe cell has a record, duplicates agree, every survivor is EMPTY, and none is FOUND.

It reads both ledger stores: `muse-resume/pipeline/q_search_results.jsonl` and the per-cell archives in `muse-resume/pipeline/ledger/`. On 2026-12-31, t=14 had one record of 20 (`B14.1.5`).

## Rows do not say which code wrote them

A row's `origin` stamp ([row_origin.py](../../muse-resume/pipeline/row_origin.py)) records `git_sha`, mode, run and table. It does not record what decides whether the row is valid.

| Field | Recorded | Meaning |
|---|---|---|
| `git_sha` | yes, new rows | Code commit |
| `enum_q_version` | yes, new rows (#944) | Which cuts ran |
| `caps_version` | yes, new rows (#944) | Which `L` caps |
| `qcache_reuse` | yes, new rows (this PR) | `A.17` risk |
| `enum_env` | yes, new rows (Refs #942) | Other `ENUM_Q_*` settings |
| `qcache_hit` | yes | Cache replay |

- **Before these fixes:** the worker wrote `caps_version` only to the shared run record in S3, and PR #938 wrote `qcache_reuse: false` on a row only when reuse was off (a missing field meant on).
- **Consequence then:** the certifier would accept a row that mixes versions, caps or reuse settings.
- **Fix, part 1:** stamp `ENUM_Q_VERSION` and `caps_version` on every new row. This changes no search decision.
- **Fix, part 2:** done in PR #971 (issue #942 part 2). From t=14, `cluster/certify_rows.py` refuses a row if any universe cell lacks a stamp (`unstamped_cells`) or the cells disagree (`version_groups`). A certified row lists the agreed values.
- **Fix, part 3 (one switch set):** the stamps are now one list, `SEARCH_SWITCHES` in [row_origin.py](../../muse-resume/pipeline/row_origin.py): `enum_q_version`, `caps_version` and `qcache_reuse`. The worker writes all of them on every row (`qcache_reuse: true` too, not only `false`), and the certifier groups cells by the whole set. A later switch needs one edit to that list. The comment there says why each setting is in or out.
- **Fix, part 4 (fail at the start):** a proof job that reaches t=14 is refused by `job.py start`, by the node's `job_code.sh` and by the worker when its code cannot write every switch of that list, so the run fails at its start and not at certification ([switch_guard.py](../../muse-resume/pipeline/switch_guard.py)).
- **Fix, part 4 (`enum_env`):** `enum_q.c` reads about 35 `ENUM_Q_*` settings, but proof work refused only the `RESEARCH_ENV` ones, and nothing recorded the rest. The worker now writes `enum_env`, 12 hex digits of SHA-256 over every `ENUM_Q_*` value the node passes to `enum_q` (`q_search.enum_env_hash`), and the certifier groups by it with no new code. A node with none set writes `4f53cda18c2b`. Unset and empty count the same, except an empty `ENUM_Q_ENDPOINT_DUAL`, which turns that cut off. Codename spellings hash like the old names. Four logging-only settings are left out; the reason for each is in `q_search.py`.
- **Old rows:** rows without `origin` carry no `git_sha` either; t=12–13 rows in the main file have none.

## The B14.1.5 record

The only t=14 record came from test run `e1prof-b14-1`, finished 2026-12-27. Code then was before `ENUM_Q_VERSION` 2–7 and PR #696.

- **Origin:** the archived record has no `origin` stamp.
- **Survivors:** 1,782,510, all EMPTY; 76 by recheck `recheck76-b14-1`.
- **Decision (Drew, 2026-12-31):** keep the record for checking and verifying later, and rerun the cell for the proof (about 449 core-hours).
- **How:** `muse-resume/pipeline/ledger/reference_only.json` lists the file with its `line_sha256`. Every reader of the committed ledger goes through `committed_ledger.py`, which leaves it out: it is not counted, not shown as done, and does not stop a rerun.
- **Rerun record:** `ledger_archive.py add` writes it as `B_14_d1_L5.r2.json.gz`, so the kept file never changes. CI (`checks/check_results.py`) checks both.
- **Open:** `certified_rows.json` now lists 76 recheck answers for this cell that no record matches. A rerun that lists the same survivors matches them again; any it does not list must be settled by hand.

## Storage limits

GitHub warns above 50 MB and refuses files above 100 MB. [cluster/ledger_archive.py](../../cluster/ledger_archive.py) writes one gzip file per cell and never splits it.

| File | Size | Status |
|---|---|---|
| `B_14_d1_L5.json.gz` | 51.1 MB | Over warning |
| `q_search_results.jsonl` | 60 MB | Over warning |
| `L = 6` cells | unknown | May pass 100 MB |

- **Risk:** an `L = 6` cell tree is about 3× an `L = 5` cell, so its survivor list could pass 100 MB gzipped. This is inferred, not measured.
- **Repository growth:** the pack is already 154 MB; 20 large cells add several hundred MB more.
- **Open plan:** PR #589 (Zenodo and the 50 MB rule) is a draft.

### Decided 2026-12-31

Drew ruled that no more result data goes into GitHub (Git LFS included). Git keeps hashes, a manifest and the `.compact.json` summaries; the records live outside.

| Store | Protection | Holds |
|---|---|---|
| `ledger-store` S3, `us-east-2` | Object Lock, governance, 365 days | Cell file, run folder |
| `ledger-store` Oracle | Retention rule, unlocked, 365 days | Cell file |

- **Names:** the real bucket names are in the operator's private settings (`~/.config/pisot/ledger_store.env`), not in this repository.
- **Cell file:** `ledger/t14/B_14_d1_L5.json.gz` in both stores; checksums match the committed file.
- **Run folder:** the `e1prof-b14-1` results (749 MB, including the 706 MB `results.jsonl`), copied inside S3.
- **Undo:** an admin login can lift governance locks or delete the Oracle rule; node logins have no access yet.
- **Compact encoding:** deferred until after `t = 14` (#957). ASTRA rejected the first design as the certified form; see below.
- **Splitting:** not needed once records are off GitHub.
- **Long term:** one Zenodo record with a DOI per finished `t`.
- **Done (PR "ledger: read records through a store manifest"):** readers, checks and pins go through `muse-resume/pipeline/ledger/store_manifest.json`. No cell file left git.
  - **Manifest:** one entry per cell record: path, object key, byte size, `sha256` of the gzip bytes, `line_sha256`, and the stores that hold it. `B_14_d1_L5` lists both stores; the 18 `t13` files are listed with no store (not uploaded yet).
  - **Readers:** `committed_ledger.py` finds a record in git, else in a gitignored local cache, and checks `sha256` on every read. A missing or wrong record raises `StoreError`; nothing falls back.
  - **Fetch:** `cluster/ledger_store.py fetch <file>` reads the private settings, prints the size first, downloads and verifies. Without the settings it says so and exits 2.
  - **Guards:** `check_results.py` refuses to change or remove an entry (`stores` only grows) and prints which records it checked by hash only. `certify_pin.py` pins each entry's `sha256`.
  - **New records:** `ledger_archive.py add --to-store` writes the manifest and the cache, not git. The default is still git.
- **Still to do:** (1) upload the `t13` files to both stores and list them; (2) give nodes write access to the store, a credentials change Drew must approve, then make `--to-store` the default; (3) delete the committed cell files in a separate PR with Drew's go, and make `check_results.py`, `check_survivors.py` and the pins read them through the manifest when they are gone. CI then checks those records by hash only.

### Compact encoding review (ASTRA, 2026-12-31)

ASTRA reviewed whether a much smaller encoding could replace the stored cell records.

> [!WARNING]
> **Verdict: reject** as a replacement for certified records. Usable only as a derived copy kept beside the original. Reviewer `gpt-6.3-astra` (high), at `0c1d00ac`; full text on #957.

The design stored sorted `Q` vectors as zigzag-varint deltas plus xz, kept non-default survivors in a separate exceptions list, and dropped `F0`, `LB`, `lll_sec` and default `lll_nodes`.

| Objection | Level |
|---|---|
| Sorting loses survivor order | Proven |
| Original line hash breaks | Proven |
| `F0`, `LB` still read | Proven |
| Timings lost | Computed |
| Exceptions loss hidden | Proven |

- **Order:** `watch_status.py` records undecided survivors by position, and `.compact.json` summaries store those positions. Sorting reorders them; duplicates (none in this cell) would also need keeping.
- **Line hash:** `certify_rows.py` pins the SHA-256 of each archived JSON line, and `certify_pin.py` only selects `.json.gz` and `.json` files. `check_results.py` forbids changing archived records.
- **Bounds:** `check_survivors.py` needs `F0` and `LB` and checks `LB <= F0 + 1e-9`. They come from exact rationals rounded to floats, so recomputing is likely exact, but this is unverified across machines.
- **Timings:** `lll_nodes` and `lll_sec` have thousands of distinct values and feed `build_dataset.py`; no proof step reads them.
- **Hidden loss:** if the exceptions file went missing, 76 `BUDGET_EXCEEDED` survivors would read as `EMPTY` while the `Q` digest still matched.

**What passed:** the `Q` digest formula matches `certify_rows.py`; the exceptions rule kept all 12,340 non-default survivors; coefficients are below `60·5^17 < 2^46`, so the codec cannot overflow.

**To reconsider:** keep existing records byte-for-byte (or a separately approved migration with new pins); keep order and multiplicity; version and hash every part in a manifest with strict decoding; update every reader and guard in one PR; check decoded records against originals on every proof decision and summary.

## Scope that stays open after the row

These items limit what a certified t=14 row would claim. They do not stop the run, but the claim must say them.

> [!NOTE]
> The list now lives in the certifier: `SCOPE_LIMITS` in [cluster/certify_rows.py](../../cluster/certify_rows.py), copied into `scope_limits` in `docs/certified_rows.json` each time it is regenerated. Change the list there, not here. The bullets below are the reasons behind it.

- **Units only:** the closures (PR #920) cover units; non-units are undecided (issue #295).
- **Row t=13:** two cells still need reruns after the `Φ₃` fix (issue #349).
- **Older cache rows:** 41 certified rows at t=8..13 have `qcache_hit: true`; `B11.0.2` and `A12.1.7` have no recorded provenance ([FABLE_REVIEW.md](../FABLE_REVIEW.md) item 17).
- **Doubled lists:** `B12.0.5` and `B13.0.3` hold survivors twice; distinct sets look intact but were not rechecked.

## Order of work

These are code and policy changes. None needs node time.

1. **Stamp rows:** add `ENUM_Q_VERSION` and `caps_version` to every new row.
2. **Refuse mixed rows:** make `certify_rows.py` check them per row.
3. **Storage:** move readers, checks and pins to a manifest of the external store (done); then remove cell files from git (needs Drew's go).
4. **B14.1.5:** decide count or rerun.
5. **Claim text:** done (issue #942): the scope limits are written by `cluster/certify_rows.py` into `docs/certified_rows.json` (`scope_limits`).

## What this rests on

Sizes and fields come from the committed ledger on 2026-12-31. Nothing in the ledger was changed.

- **Read:** `certify_rows.py`, `row_origin.py`, `ledger_archive.py`, `check_results.py`, the `B14.1.5` record.
- **Not checked:** S3 copies of run folders, Zenodo limits.
- **Inferred:** `L = 6` record size and total repository growth.
