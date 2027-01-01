# A17 shared Q-cache: Fable second opinion

> [!NOTE]
> **TL;DR:** The bug is real on the classic path, and the committed ledger already shows one case of it.
> "Reuse off" is sound if it gates both twins and rejects saved completions.
> For t=14 a cheaper sound option exists: keep reuse on the piece-queue path only, with three small hardenings, and turn the classic file path off.

Read from `origin/main` at `91257fe6` on 2026-12-31. Line numbers are for that commit.
No node, job, test suite or failure injection was run. Two small read-only scripts counted ledger rows.

**Independence.** `docs/FABLE_REVIEW.md` item 17 names no Fable author for the cache code, and the design's commit is co-authored by Opus 5.5.
I am independent of ASTRA's reviews. I share a vendor with the design's author.

Claim levels used below: **proven** (follows from cited lines alone), **reasoned** (read from code, not executed), **measured** (a command I ran), **guessed**.

---

## 1. My own view of the bug

### 1.1 Classic path (`worker.py` + `q_search.py`): the bug is real

- **Writer has no completeness check (proven from the lines).** `_assemble_qcache` (`q_search.py:1936-1949`) joins every `.txt` in the parts folder. It never reads the split state. If the folder is missing it returns and leaves any older file in place.
- **Reader accepts by existence (proven).** `process_one_subtask` takes the cache branch when the file exists and the state is fresh (`q_search.py:1504-1508`). It then sets `complete`, empties the queue and records `Q_count = len(lines)` (`1524-1532`).
- **The branch is open to A1 as well (proven).** The test is `(case, delta) in (('A', 1), ('B', 0))` at `q_search.py:1505` and `worker.py:1646`. A fresh A1 with an old file on disk is finished from that file.
- **A1 never removes its file (proven).** `_finish_task` calls `cleanup_qcache` only for non-A1 cells (`worker.py:1246-1249`).
- **Export can drop parts silently (proven).** `CheckpointSync.snapshot` skips a part it cannot read (`ckpt_sync.py`, the `except OSError: continue` in the parts loop, about line 203).

**Measured in the committed ledger** (`muse-resume/pipeline/q_search_results.jsonl` on `origin/main`):

| Row | `Q_count` | How |
|---|---|---|
| `A11.1.2` | 4 | own search, 3,671 s |
| `B11.0.2` | 0 | cache hit, 0.0 s |
| `A12.1.7` | 1 | cache hit, 0.025 s |

`B11.0.2` filtered an empty file while its twin produced 4 lines. `A12.1.7` is an A1 finished from a file.
This shows the pipeline failure happened. It does not show that a Pisot candidate was lost; both rows are undecided.

The same file holds 40 B0 rows marked `qcache_hit` (t=8: 13, t=9: 5, t=10: 8, t=11: 8, t=12: 5, t=13: 1). None carries a `qcache_sha256`. There are no t=14 B0 rows.

### 1.2 Failure paths, classic

| Path | Level | Note |
|---|---|---|
| Stale file accepted | proven, seen | file name has no run, pin or cut settings |
| A1 self-hit | proven, seen | `A12.1.7` |
| Parts missing at assembly | reasoned | export skip; missing folder leaves old file |
| Saved `complete` hit | proven | `q_search.py:1494-1496`, `worker.py:1643-1645` |
| One-shot partial output | reasoned, latent | `_get_Q_lines` ignores `RESUME_CURSOR`; `worker.py` never calls it |
| Same-count replacement | reasoned, outside fault | see 1.4 |
| Extra or doubled lines | reasoned, harmless | a superset stays sound; counts change |

### 1.3 Piece-queue path (`piece_worker.py`): a different and much tighter mechanism

This is the route for cells split into pieces across nodes (`worker.py:1722-1727`).

- **Reader binds content (proven).** B0 fetches the S3 blob and requires its sha256, its line count and `Q_count` to equal A1's done summary (`piece_worker.py:533-544, 945-947`). It then filters that same buffer (`1069-1107`). It never opens the local file.
- **Writer builds the blob from A1's own list (proven).** `qtext` is made in memory from `q_lines`, the list whose length is A1's `Q_count` (`piece_worker.py:1203-1218`).
- **That list is coverage-checked (reasoned).** `assemble_data` reads every leaf and partial piece of the walked tree, checks each count, rejects duplicate lines and checks totals (`piece_queue_dynamo.py:1472-1529`). `get_data` checks each blob against its recorded sha256 (`piece_store.py:1127-1180`). `_verify_assembled_tree` replays roots, splits and continuations (`piece_worker.py:280-329`).
- **Commit refuses a count mismatch (proven).** `piece_queue_dynamo.py:1304-1315`.

So lost parts after a restore, stale local files, one-shot output and unsynchronised writers do not reach the piece-queue reader.

**Three residual gaps on this path (reasoned):**

1. `_run_piece_isolated` re-reads the part file after the filter has run on the in-memory lines (`piece_worker.py:505-510`). A1's survivors and the committed bytes can then differ.
2. `_verify_assembled_tree` returns "valid" without checking children when the tree's `enum_q_version` differs (`piece_worker.py:299-300`). The blob is still named with the current version (`529-530`).
3. A done summary left in the same proof namespace by older code is accepted if its blob still matches it (`run_namespace`, `piece_worker.py:577-590`).

### 1.4 The same-count replacement, weighed

`_saved_enum` accepts a saved search when settings and line count match (`q_search.py:774-788`).

**Reasoned, not proven:** `enum_q` walks each level in increasing `E` and stops only between nodes (`enum_q.c:2750-2767`). Its output up to a cursor is therefore a prefix of its full output for that piece. Two honest outputs of one piece with equal counts are then the same lines.

So the pipeline's own writers cannot make a same-count, different-content part under fixed settings. That failure needs an outside writer, storage corruption, or a different binary or cut setting behind the same tag.
I rank it below the stale-file and missing-part paths. It is still worth closing, because closing it costs a few lines (section 3, H1).

---

## 2. Is "reuse off, every reader gated, saved hits rejected" sound and complete?

**Sound: yes (reasoned).** With every read gated, B0 enumerates its own mode-`B0` tree. That is the reference behaviour and depends on no cache.

**Complete only with all of the following.**

### 2.1 Readers of the cache (grep over `origin/main`, checked)

| # | Place | Role |
|---|---|---|
| 1 | `q_search.py:938-944` | one-shot `_get_Q_lines` |
| 2 | `q_search.py:1504-1508` | split cache branch, both twins |
| 3 | `worker.py:1548-1555` | `_b0_cache_ready`, picks the checkpoint pull |
| 4 | `worker.py:1646-1651` | dispatches the `qcache` kind, both twins |
| 5 | `piece_worker.py:941-949` | S3 blob |
| 6 | `cluster/audit_cell.py:677` | audit only, decides nothing |

Reader 3 matters even with 2 and 4 gated: when it is true, B0's checkpoint is pulled without its body (`worker.py:1596`), so B0 would start fresh instead of resuming.

### 2.2 Places a saved hit can finish B0 without a new search

- **Saved split state.** `complete` returns at once (`q_search.py:1494-1496`) and `_pick_next_spec` goes to `finish` (`worker.py:1643-1645`). A state with `qcache_hit` or `cache_checked` must be archived and restarted, on both twins.
- **Pulled checkpoint.** `pull_if_further` can install another node's completed B0 state (`ckpt_sync.py:290-347`). The same state check covers it, if it runs after the pull (`load_or_init_split` does).
- **Filter progress.** `qcache.filter.jsonl` in the parts folder (`q_search.py:1514`) is discarded with the archived state.
- **S3 `done` marker.** `_claim` adds the cell to `done` (`worker.py:1531`).
- **Piece-queue done summary.** `get_cell_done` (`piece_worker.py:1003, 1073`) and `_reconcile_finished` (`1487-1504`).
- **Results file and ledger.** `_append_row_once` keeps an existing row and drops the new one (`piece_worker.py:454-475`); ledger rows mark cells done at startup.

The last three cannot be fixed by a code gate. They need a fresh queue path, a fresh results file and no prior t=14 B0 rows. The ledger has none (measured); the queue path is unchecked.

### 2.3 Also needed

- **Gate A1 too.** Otherwise an A1 can still be finished from an old file.
- **All nodes on the same code.** An old node reads by the old rules.

---

## 3. Agreement and disagreement with ASTRA

**Agree (with my own evidence):**

- The bug is real and the first fix was rightly rejected. Hashing a part when the parent merges it records whatever is on disk.
- Both twins must be gated. Five deciding readers. Saved completions bypass any read-time check.
- A quiet log proves nothing. Only positive binding does.
- The same-node, same-process shortcut is not worth building on the classic path (section 4, option a).
- The three piece-queue gaps (`piece_worker.py:505-510`, `299-300`, and old summaries).
- The short-chunk risk in `run_check_chunk_isolated` (`q_search.py:1729-1738`): a shortened part silently shortens a slice. This is an A1 correctness issue on the chunked classic path, separate from the cache.

**Disagree, in degree:**

- **"High — a replacement can become the expected piece."** The reproduction replaced a file by hand. Under honest pipeline writers the prefix argument in 1.4 rules it out. I would rate it medium and fix it cheaply. ASTRA does say the replacement "may come from outside the instrumented code", so this is a difference of ranking only.
- **Recommendation for t=14.** ASTRA turns off all five readers, including the piece-queue blob. ASTRA's own text says that reader "checks the bytes it actually filters" and has "stronger protection". I think it can stay on once its three gaps are closed. ASTRA did not weigh that option; its narrow guard was designed for the classic path.

**Add to ASTRA:**

- The committed ledger already contains the failure (`B11.0.2`, `A12.1.7`). This is recorded in `docs/FABLE_REVIEW.md` item 17 and I re-measured it.
- `make_identity` keeps extra keys (`piece_store.py:167-195`) and every commit is checked against the cell's identity. That gives a cheap fence against old code (H3 below).

**On the design** (`origin/t3/qcache-design:docs/QCACHE_COMPLETENESS_DESIGN.md`): I agree with its invariant and with its section 3.5 statement that the piece queue "already satisfies (I1), (I2), (I4) at assembly" with three gaps. Its plan puts those gaps in PR 5, after four larger PRs. For t=14 they can ship first, alone.

---

## 4. Faster fixes

### Option (a): hand A1's in-memory output to B0 in the same process

- **Soundness:** sound, if reuse is dropped after any split, retry, pause or restore.
- **Failure cases:** the worker uses a process pool, so "same process" needs an explicit hand-off through the parent.
- **Reuse kept:** about none at t=14. Every large cell splits, and a split ends eligibility. On the piece queue the pieces are on several nodes, so no one process ever holds A1's output before assembly.
- **Size:** 100-180 lines, 2-3 files (ASTRA's estimate; I agree).
- **Verdict:** rejected. It costs more than "reuse off" and saves almost nothing.

### Option (b): one enumeration, two outputs

Each piece filters its lines for A1 and for B0 while it holds them in memory, and commits both survivor sets. B0's row is assembled from the same coverage walk as A1's.

- **Soundness:** the strongest. B0 no longer depends on any cache; it has the same coverage proof as A1.
- **Failure cases:** piece record format gains a data file, so validators, `audit_cell.py` and old nodes are all affected. Filter progress and kept evidence are keyed by case and need a second key.
- **Reuse kept:** all of it, and the B0 filter spreads across nodes.
- **Size (guessed):** 200-350 lines, 4-5 files, a record version bump, new audit rules. Several days with review.
- **Verdict:** the right long-term shape for the piece queue; too large for t=14.

### Option (c): bind the cache to a digest taken at enumeration time

**(c1) On the piece queue: three hardenings. This is my recommendation.**

- **H1, producer digest.** In `run_spec_isolated` (and `run_enum_only`), hash the Q text in memory right after `_run_enum_q` returns. Return it as `q_sha256` and store it in `.enum.json`. `_saved_enum` refuses a saved search whose file does not match it, or that has none. `_run_piece_isolated` refuses to hand over bytes whose sha256 differs. About 20 lines in `q_search.py`, 6 in `piece_worker.py`.
- **H2, no publication from an unchecked tree.** When the tree's identity differs from the current one, publish no blob and no local copy. About 5 lines at `piece_worker.py:1207-1213`.
- **H3, reader fence.** Add one key to `_cell_identity` (for example `q_bind=1`). The B0 reader also requires A1's summary `identity_sha256` to equal the sha256 of the current identity of the twin. Older summaries and older trees then fail the test and B0 enumerates. About 10 lines.
- **H4, classic path off.** Hard-gate readers 1-4 for both twins and archive any saved state with `qcache_hit` or `cache_checked`. Stop writing the local copy at `piece_worker.py:1321-1326`, or keep it for audit only. About 25 lines in `q_search.py` and `worker.py`.

*Soundness argument (reasoned, conditional).* Let `E(C)` be the full `A1B0` output of cell `C`.
B0's row is the filter of the blob's lines. The blob's sha256 equals the one in A1's summary, so the lines are A1's `q_lines`.
`q_lines` is the join of the Q data of every leaf and partial piece in the walked tree, each matching its record's sha256.
With H1 each record's sha256 is that of the text `enum_q` returned to the child, before any file was reopened.
The walk and `_verify_assembled_tree` show the pieces are the roots of `load_or_init_split` refined by `_split_spec` and `_continue_specs`, which partition the root range.
With H3 the tree was built under the current identity, so those checks did run.
Hence `q_lines = E(C)`, given that each `enum_q` run is correct for its piece and cursor. B0 then loses no candidate, by the union argument of item 17.
This is the design's invariant, reached with the piece queue's existing records.

*Failure cases.* Any mismatch (no blob, sha256, count, identity, missing marker) makes `qcache_matches_a1` false and B0 is seeded for its own search (`piece_worker.py:976-978`). A filter failure retries three times, then falls back (`81, 950-960`). Paused pieces saved by old code are searched again once.

*Reuse kept.* All of it. Splitting across nodes does not matter, because the binding is per piece and the reader is per cell.

*Size (guessed).* 60-70 production lines in 3 files, plus one test file of about 120 lines. About half a day to build, plus review by ASTRA.

**(c2) On the classic path: a multiset digest in the split state.**

Each child returns the count and the sum, modulo 2^256, of the sha256 of each of its lines. The merge adds both to the state in the same statement that adds `Q_count`. The worker keeps A1's final pair in memory and gives it to B0; B0 recomputes it over the file and falls back on a mismatch or a missing pair.

- **Soundness:** the file equals, as a multiset, the lines A1 merged. B0 then inherits A1's coverage and nothing weaker. It survives splits, retries and restores, because the pair travels in the split state.
- **Failure cases:** a restart between A1's finish and B0's start loses reuse for that cell. Old states have no pair and get no reuse. The chunked path adds the pair at the enum merge, not per chunk.
- **Reuse kept:** nearly all on one node.
- **Size (guessed):** 60-100 lines, 2 files. About a day with tests.
- **Verdict:** only worth building if t=14 must run classic. It gives A1-relative completeness without the design's coverage tree, so the design remains the better end state there.

### Option (d): "reuse off" everywhere

- **Soundness:** sound (section 2).
- **Size:** 40-80 lines (ASTRA's estimate), about the same as (c1).
- **Cost:** every B0 cell pays its own search. Not measured for t=14.

---

## 5. Recommendation for t=14

**Run t=14 on the piece queue with (c1): H1, H2, H3 and H4.**

Short argument: B0 filters only a blob whose digest A1's summary names; A1 made that blob from the same coverage-checked, digest-bound piece outputs it counted; H1 moves each digest to the moment `enum_q` returned; H3 keeps out trees and summaries from other code; H4 removes the path where the real failures happened. Anything that fails a test falls back to B0's own search.

**Conditions. If any fails, use option (d) instead.**

1. The t=14 run uses the piece queue on every node (`PISOT_PIECE_QUEUE`), all on the same pinned code.
2. The union argument of `docs/FABLE_REVIEW.md` item 17 is accepted, including for the `A1B0` cut that is on at t=14. Item 17 is "not reviewed" on `main`; ASTRA's A15-17 review has a conditional proof I did not re-check.
3. The queue path and results file are fresh.
4. ASTRA reviews the H1-H4 patch. This touches what B0 may skip, so it needs Drew's approval under `PROOF-PATH`.

**After the run, no B0 recheck is needed for this defect:** every reused B0 row carries `qcache_sha256`, and `audit_cell.py:281-331` already checks it against the twin's summary.

---

## 6. Not checked

- Whether the t=14 run is configured for the piece queue, and its queue path.
- The prefix property of `enum_q` output, beyond reading the loop at `enum_q.c:2750-2767`.
- The union argument (item 17) and the `A1B0` alive-mask logic in `enum_q.c`.
- `piece_store.walk()` and `try_assemble` line by line; I read their contracts and `assemble_data`.
- That commits by a node with a different identity are refused (taken from the module docstring, `piece_queue_dynamo.py:30`).
- Time saved by reuse at t=14. Standalone B0 prunes harder than `A1B0`, so the saving is less than one A1 cell's cost per pair.
- No test, reproduction or failure injection was run. Size and time estimates are guesses.
- The 40 older B0 cache-hit rows (t=8 to 13) are outside this question and stay undecided for this defect.
