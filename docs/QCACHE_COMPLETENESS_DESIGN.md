# Shared A1B0 Q-cache: a design that can prove it is complete

> [!NOTE]
> **TL;DR:** B0 may filter the A1B0 cache only if the cache is provably the whole A1B0 output for that cell.
> Record each piece's output digest **in memory, at the moment the child returns**, in a coverage tree like the piece queue's.
> Publish only when that tree covers the root range exactly, and write the result as a self-describing file in a new namespace.
> Readers verify the file's own manifest before use; anything else is a cache miss and B0 enumerates its own tree.
> Until this ships and ASTRA approves it, turn reuse off.

Design only, no production code. Written 2026-12-31 on branch `design-qcache` from `t3/a17-qcache-complete` (`6dc0caf1`).
Line numbers refer to that head unless marked `main`.

Inputs: [A15–17 review, section 17](reviews/A15_17_astra_review.md) and [ASTRA's rejection of the first fix](reviews/A17_qcache_fix_astra.md).

> [!IMPORTANT]
> This design changes no exclusion. It decides only when B0 may **skip** its own enumeration.
> Every rejection path falls back to the standalone B0 search, which is the reference behaviour.

---

## 1. Terms

These words have a fixed meaning in this document.

- **Cell:** `(case, t, delta, L)` with trace `trace_k`. The A1/B0 pair shares `(t, L, trace_k)` and the A1B0 ceiling.
- **Spec:** a box of prefix ranges `[[lo,hi],…]` on `E_1..E_K`, optionally with a resume cursor (`q_search.py:1064–1072`).
- **Piece id (`pid`):** `_spec_tag(spec)` = first 16 hex of sha256 of the sorted JSON (`q_search.py:770–771`). It equals `piece_store.pid_of` (`cluster/piece_store.py:98–101`).
- **Piece record:** what one finished run of one spec produced. Kinds follow the piece queue: `done`, `partial` (stopped at a cursor, has output **and** children), `split` (timed out, has children, no output).
- **Coverage tree:** roots plus piece records, linked by `children`.
- **Envelope:** the new cache file format: one manifest line, then the Q lines.

## 2. The invariant

Let `E(C)` be the multiset of Q lines that `enum_q` in mode `A1B0` emits for cell `C` with no prefix restriction.

**Lemmas the design relies on** (already audited, not re-proved here):

1. **Root lemma.** Lines outside the union of the initial queue's boxes are not in `E(C)`. The initial queue is `load_or_init_split`'s list (`q_search.py:1455–1480`). A1 uses floor `q_floor = 1` (`1458`) so the range is also valid for B0. ASTRA audited this under "Root and split ranges" ([A15_17 §17](reviews/A15_17_astra_review.md#source-audit-of-the-case-choices)).
2. **Split lemma.** `_split_spec(spec)` returns two disjoint boxes whose union is `spec` (`q_search.py:1168–1199`).
3. **Continuation lemma.** For a run of `spec` that stops at cursor `c`, its output plus the boxes from `_continue_specs(spec, c)` partition `spec` (`q_search.py:1201–1244`). `fan_out_children` only applies the split lemma (`1858–1886`).
4. **Restriction lemma.** `enum_q` run on box `S` emits exactly `E(C) ∩ S`: pruning depends on the prefix, never on the range bounds.

**Invariant (cache complete).** A published cache for cell `C` is complete iff all of these hold:

- **(I1) Exact cover.** Starting from the roots `R(C)` that `_first_queue_for` recomputes (`piece_worker.py:333`), every reachable `pid` has exactly one valid record. No record is unreachable. No `pid` is reached twice.
- **(I2) Faithful children.** Each `split` record's children equal `_split_spec(spec, depth, bias)`. Each `partial` record's children equal `_continue_specs(spec, cursor, depth)` (after any recorded fan-out, replayed the same way). `depth` and `bias` come from the record.
- **(I3) Bound output.** Each `done`/`partial` record carries `n` and `sha` computed from the child's in-memory stdout lines before any file write. Its producer identity matches the cell identity (§4.1).
- **(I4) Faithful bytes.** The published body is the concatenation, in sorted `pid` order, of byte strings whose digests equal the recorded `sha`s. Its line count is `Σ n`, which also equals the split state's `Q_count`. No line appears twice.
- **(I5) Bound file.** The envelope's manifest names the cell identity and `sha256(body)`, and the reader checks both against the exact bytes it filters.

Under lemmas 1–4, (I1)+(I2) say the recorded boxes and cursor prefixes partition the root range. (I3)+(I4) say each line set is the one `enum_q` emitted for its box. So the body equals `E(C)`.

> [!TIP]
> This is the piece queue's model, reused. `ps.walk` checks (I1) (`cluster/piece_store.py:705–780`). `_verify_assembled_tree` checks (I2) (`piece_worker.py:280–329`). `assemble_data` checks (I4) (`cluster/piece_queue_dynamo.py:1470–1529`). The local split path never had this tree; it kept only a queue.

File counts and "the part files that exist" are no part of the invariant. That is why the first fix failed: it hashed whatever was on disk at merge time (`q_search.py:1956–1971`).

## 3. Writer side

Writers bind each piece's output to its box when the child returns, and publish only a proven cover.

### 3.1 Record at child return

Each run function computes the canonical text and its digest from the lines it got from `enum_q`, before writing anything:

```python
text = '\n'.join(lines) + ('\n' if lines else '')   # same bytes the part file gets
q_sha = sha256(text.encode()).hexdigest()
```

- **Where:** `process_one_subtask` (`q_search.py:1586–1590`), `run_spec_isolated` (`1643–1651`), `run_enum_only` (`1712–1718`), and `_get_Q_lines` (`967`).
- **Outcome:** `q_sha`, `Q_count`, `resume_cursor`, `producer` travel in the outcome dict to the parent. The parent records the outcome values. It never reopens the file to compute a digest.
- **Saved search reuse:** `.enum.json` gains `q_sha` (`q_search.py:1648–1650`, `1716–1718`). `_saved_enum` accepts saved lines only if their digest equals it, not only their count (`q_search.py:774–788`). This closes the same-length replacement ASTRA found in resumed pieces.
- **Producer identity per record:** `enum_q_sha256` (as `worker.py:1089` already computes), `ENUM_Q_VERSION`, `research_settings()`, `git_sha` when known.

### 3.2 Split events are recorded too

Today a timeout replaces a spec with its children in `queue` and leaves no record of why (`q_search.py:1574–1583`, `1786–1797`, `1908–1919`).
The writer adds a `split` record `{pid, spec, children:[{pid,spec}], split_depth, bias_pct}` at that point. A resumed piece gets a `partial` record with its output digest, its `cursor` and its children, including any fan-out.

`pending_atomic` keeps a spec open with no record; that is correct, since it has no output yet.

### 3.3 Merge rules

At each merge the parent checks the `pid` against the tree:

| Situation | Action |
| --- | --- |
| `pid` open | record it |
| same `pid`, same `sha` | no-op, no recount |
| same `pid`, other `sha` | conflict: cell can't publish |
| `pid` unreachable | conflict: cell can't publish |

"No recount" also fixes a counting bug found while reading: `apply_spec_outcome` ignores a failed `queue.remove` (`q_search.py:1902–1905`) and still adds survivors and `Q_count` (`1920–1923`). A repeated outcome is counted twice. *By inspection; I did not show a path that delivers a repeat.*

A conflict sets `state['cov_poison'] = reason`. It changes nothing about A1's own search or result. It only stops publication, so B0 enumerates.

### 3.4 Storage: an append-only journal, not inline state

Records go to `cov_<cell>.jsonl`, appended and fsynced before the split state that counts them is saved.

The state holds `cov_count`.
This is the same pattern and the same reason as the survivor sidecar (`q_search.py:1314–1340`, `_sidecar_read` `1348–1375`). Rewriting thousands of records inside `split_*.json` on every merge would be quadratic.

Roots are not stored; they are recomputed (§2).

On load, journal lines past `cov_count` are dropped, as for survivors. A short or torn journal makes the cell **cache-ineligible** (`cov_poison='journal_lost'`), not restarted. A1's own result does not depend on it.

### 3.5 Each path

Every code path that produces Q lines follows the same rules.

- **Classic serial (`process_one_subtask`):** record from in-memory lines (§3.1). Timeouts record `split`; cursors record `partial`.
- **Parallel workers (`run_spec_isolated` → `apply_spec_outcome`):** the child computes `q_sha`. The parent merges by §3.3. A part file replaced between the write and the merge no longer changes the record.
- **Enum-only plus chunks (`run_enum_only` → `apply_enum_outcome` → `run_check_chunk_isolated`):** the record is made at the enum merge. Each chunk carries `{tag, start, end, q_sha, n}`. The chunk reader checks the file digest and length before slicing (`q_search.py:1741–1744`). On mismatch it returns `status='part_changed'`; the parent archives the split as `part_changed` and starts the cell fresh. *This is A1 correctness, not cache: the survivors of earlier chunks of that tag are already in the sidecar, so a single requeue cannot be made exact.*
- **Continuations and fan-out:** recorded as children of the `partial` record. (I2) replays them.
- **Worker empty-queue finish (`worker.py:1636–1642`):** calls the same publisher, which checks the tree. Queue emptiness is not evidence.
- **One-shot (`_get_Q_lines`):** publishes an envelope with `coverage: "oneshot"` only if all hold: inherited `ENUM_Q_RESUME`/`ENUM_Q_MAX_SEC` were removed (`q_search.py:951–952`), exit code 0, no `RESUME_CURSOR` line, and the final summary line `nodes_total=` is present (`enum_q.c:3857`). Its tree is one root `pid` for the unrestricted spec, with no ranges. Mode must be `A1B0`.
- **Piece queue:** already satisfies (I1), (I2), (I4) at assembly. Three gaps to close:
  - `_run_piece_isolated` rereads the part after filtering (`piece_worker.py:505–510`). It must compare those bytes with the outcome's `q_sha`, or send the in-memory text.
  - `_verify_assembled_tree` skips child checks when `enum_q_version` differs (`piece_worker.py:299–300`). It must fail instead.
  - The local copy (`piece_worker.py:1321–1327`) becomes an envelope with `coverage: "piece-tree"`.

### 3.6 Publication

`publish_qcache(state)` replaces `_assemble_qcache`:

1. Refuse if `cov_poison` is set, or if the identity differs from the reader's expected identity (§4.1).
2. Rebuild the tree from the journal. Run `ps.walk` (I1) and the child replay from `_verify_assembled_tree` (I2), shared as one function.
3. For each `done`/`partial` record, read its part **once**. Check `n` and `sha` (I3). Keep those bytes.
4. Check `Σ n == state['Q_count']`, no duplicate line, and that the recorded parts exist (I4).
5. Write one envelope atomically (`_atomic_write`, `q_search.py:823–840`) at the new path (§4.2).

On refusal, it writes nothing and **unlinks nothing**. Old-format files are ignored by readers (§4.2), so they do no harm.

A concurrent valid publication is never removed; ASTRA found that the first fix could remove one (`q_search.py:2016–2027`).
Refusal logs one `qcache_refused` line with a reason, and adds to counters `qcache_published` / `qcache_refused_<reason>` in the split state and the shadow ledger (**DIAGNOSTICS**).

Zero output is proved by records with `n=0`, never by an empty or missing directory. That closes the empty-directory and no-directory cases at `q_search.py:1988–1993`.

### 3.7 Export and restore (`cluster/ckpt_sync.py`)

A restore must carry the evidence with the parts, or the cache is refused.

- **Snapshot** ships `cov_*.jsonl` up to `cov_count` with the split state and survivor sidecar (`ckpt_sync.py:156–205`). Restore allows that name (`ckpt_sync.py:300–310`).
- **Unreadable parts are not silently skipped** (`ckpt_sync.py:199–203`) if a pending chunk needs them. The snapshot then returns `None`, as it does for a short sidecar (`192–193`). Otherwise the receiving node cannot run those chunks. *Found by inspection; not reproduced.*
- **Other missing parts:** shipped anyway, with metadata `qparts_missing: N`. Publication on the receiving node refuses by step 3, so the cache is lost but never wrong.
- **Finish against export:** snapshots run on the thread that writes split files (`worker.py:1440–1446`). Part files written by pool children before their merge may be included; with no record they are never published.

### 3.8 Older workers in a mixed fleet

An old worker loads and saves the whole state, so unknown fields survive. But it appends nothing to the journal.

- **Detected:** anything it merges or splits shows up as a missing or unreachable `pid` (I1), or as `Σ n ≠ Q_count` (I4). So publication refuses.
- **No rename needed:** this covers ASTRA's mixed-version reproduction. An old worker cannot forge a record, since it does not know the format.
- **Old readers:** they read only old-format files, which new workers never write (§4.2).
- **Duration:** the pin policy (all nodes on the same commit for proof work) limits how long a mixed fleet lasts.

## 4. Reader side

Readers trust only a file that describes itself and matches the cell they compute.

### 4.1 Cell identity

Both writer and reader compute the identity from scratch:

```json
{"fmt": "qcache2", "t": 14, "L": 4, "trace_k": 2, "ceil": [n, d], "mode": "A1B0",
 "enum_q_version": 7, "research": "", "root_rule": {"init_e2_geo": false}}
```

The manifest adds `coverage` (`split-tree` | `piece-tree` | `oneshot`), `n_lines`, `body_sha256`, `tree_sha256` (hash of the sorted `(pid, kind, n, sha)` list), the producers' `enum_q_sha256` set, `host` and `created`.

### 4.2 Namespace and format

The new format lives under a name no old writer uses.

- **Path:** `q_t{t}_L{L}_c{n}_{d}_A1B0_tr{k}_v{V}.qc2` — a new suffix, so no old file can match (`q_search.py:814–818`).
- **Body:** line 1 is `#QCACHE2 ` followed by the manifest JSON. The remaining lines are exactly the old body bytes.
- **Why one file:** a single `os.replace` swaps manifest and body together. A reader that sees a manifest from one write and a body from another is impossible.

### 4.3 One loader for every reader

`load_verified_qcache(t, L, ceil, trace_k) -> (lines, manifest) | (None, reason)` reads the bytes **once**.

It checks format, identity equality, `body_sha256`, `n_lines` and coverage kind. It returns lines parsed from those same bytes. Any `OSError`, parse error or mismatch is a miss, so the race between existence check and open (`q_search.py:1516–1519`) becomes a miss, not a crash.

All current readers switch to it:

| Reader | Where |
| --- | --- |
| B0/A1 split branch | `q_search.py:1514–1544` |
| worker dispatch | `worker.py:1626–1630` |
| B0 ready check | `worker.py:1527–1534` |
| one-shot cache hit | `q_search.py:938–944` |
| piece-queue B0 | `piece_worker.py:941–946` |

The worker checks (`worker.py:1534`, `1628`) may stay cheap: manifest line only. The branch that filters always does the full check.

> [!WARNING]
> **A1 also takes the cache branch.** The condition is `(case, delta) in (('A',1),('B',0))` (`q_search.py:1517`, `worker.py:1626`). A1 cleanup leaves the cache in place on purpose (`worker.py:1224–1228`). So a rerun of A1 can take its **own result** from an old file. Recommendation: only B0 may take the branch. A1 always enumerates.

### 4.4 Saved hits and saved progress

A saved result is only as good as the file it came from.

- **Saved hits:** a B0 split that finished from the cache saves `qcache_manifest = {body_sha256, tree_sha256}` with `cache_checked`/`qcache_hit` (`q_search.py:1536–1543`). On load, a state with `qcache_hit` and no `qcache_manifest` is **unverified**. If its row is not stored yet, it is archived as `qcache_unverified` and B0 restarts standalone. That covers the saved-hit bypass at `worker.py:1622–1624` and `q_search.py:1507–1508`.
- **Saved filter progress:** this is already bound to the exact lines, since `filter_lines_resumable` adds `n_lines` and `lines_sha` to its ident (`q_search.py:722–723`). Add `body_sha256` to the ident at `1527–1528` anyway, so the binding is explicit.
- **Stale old-build files:** a file from another `ENUM_Q_VERSION`, mode, ceiling or research switch fails the identity check. An old-format file never matches the path.

### 4.5 Fallback

Every miss leads to the existing standalone path: B0 enumerates its own `B0` tree (`process_one_subtask` from `1545`; piece-queue seeding `piece_worker.py:974–977`).
Log `qcache_miss reason=…` once per cell and count it, so the dashboard shows how often reuse fails.

## 5. Migration (fail safe)

Everything made before this design loses cache reuse and keeps its own search.

- **Old-format cache files:** never read. They are removed by the existing cleanup after B0 stores (`worker.py:1226–1228`) or left to age out.
- **In-flight A1 splits with no journal:** continue normally. They are cache-ineligible (`cov_poison='no_journal'`), so their B0 enumerates. Nothing is archived.
- **In-flight B0 splits that started from an old cache:** if `cache_checked` is set or `qcache.filter.jsonl` exists with no `qcache_manifest`, archive (`qcache_unverified`) and restart standalone.
- **Remote checkpoints made by old workers:** same rules after restore.
- **Stored rows:** this design does not judge them. 41 rows in `q_search_results.jsonl` on this base carry `"qcache_hit": true` (counted with `grep -c`). I did not count the `ledger/` store, whose JSON format differs. Their audit is the separate standalone-B0 rerun plan (item 17).

## 6. Failure table

**ASTRA, A15–17 §17:**

| Failure | Stopped by |
| --- | --- |
| Missing part after restore | §3.6 step 3 |
| Truncated chunk slice | §3.5 chunk digest |
| One-shot inherits stop/resume | §3.5 one-shot rules |
| `run_case` resume by length only | related PR 6 |

**ASTRA, A17 rejection:**

| Failure | Stopped by |
| --- | --- |
| Old empty file completes B0 | §4.2 namespace |
| Saved complete hit survives | §4.4 saved hits |
| One-shot returns hit unchecked | §4.3 loader |
| Replacement before merge | §3.1 in-memory sha |
| Parallel/chunk write gap | §3.1, §3.5 |
| Resumed piece reused by count | §3.1 `.enum.json` sha |
| Repeat tag overwrites | §3.3 conflict |
| Old worker drops a record | §3.8 walk + total |
| Empty dir publishes empty | §3.6 `n=0` records |
| Refusal leaves old file | §4.2 namespace |
| Refusal unlinks valid file | §3.6 no unlink |
| Exists-then-open race | §4.3 single read |
| Piece queue rereads part | §3.5 piece queue |
| Version gap skips tree check | §3.5 piece queue |
| One-shot reorder resume | related PR 6 |

**Found while writing this (by inspection, not reproduced):**

| Failure | Stopped by |
| --- | --- |
| A1 reuses its own old cache | §4.3 warning |
| Orphan part of a later-split piece | §3.6 records only |
| Repeat outcome double-counts | §3.3 no recount |
| Restore lacks a pending-chunk part | §3.7 snapshot |
| Inline records grow quadratically | §3.4 journal |

Details for the new rows:

- **Orphan part.** `run_spec_isolated` writes the part before filtering (`q_search.py:1643–1651`). If the run pauses, then later reruns with a changed `_code_id` and times out, the spec splits. The old part stays. The old assembler would concatenate it with its children's parts, giving duplicate lines. The first fix would refuse it as `extra_part`. *Inferred path.*
- **Pending-chunk part.** `run_check_chunk_isolated` opens the part with no fallback (`q_search.py:1741–1743`). After a restore that skipped it, the chunk fails each time it runs.

## 7. Tests

The main file is `analysis/test_qcache_v2.py`, with a ~10 s local target.

It uses a stub `enum_q` (patched `_run_child` returning chosen stdout, stderr and exit code), a temporary `CKPT_DIR` and a memory-backed queue, as the current test does (`analysis/test_qcache_complete.py:1–40`).
Each test asserts **both** the published bytes and what B0 does: `cache_complete` versus standalone enumeration actually invoked.

**Writer:**

- **Complete:** serial, parallel, enum-only plus chunks, worker empty-queue finish, one-shot. Envelope body equals the old assembler's bytes, including blank and zero-line pieces.
- **Replacement:** swap a part before merge, before saved reuse, and after merge → record keeps the original `sha`, publication refuses, B0 enumerates.
- **Repeat tag:** same `sha` → no recount; other `sha` → `cov_poison`.
- **Splits and cursors:** timeout split, cursor with fan-out, `pending_atomic` round. A tampered child list fails (I2).
- **Missing record:** merge one piece without journaling → walk reports missing → refuse.
- **Old writer:** load a state, merge with the base revision's `apply_spec_outcome`, save, restore → refuse.
- **Totals:** `Σ n ≠ Q_count` → refuse. Duplicate line across pieces → refuse.
- **Zero output:** all `n=0` → empty envelope published. Empty dir with positive `Q_count` → refuse.
- **One-shot:** cursor present, summary missing, nonzero exit, inherited env → no envelope.

**Reader:**

- **Stale files:** old-format empty file, envelope for another ceiling, version, research switch or trace → miss.
- **Corrupt body:** one changed byte, one line dropped, manifest line edited → miss.
- **Disappearing file:** file vanishes between check and open → miss, no exception.
- **Saved hits:** saved `qcache_hit` without `qcache_manifest` → archived and standalone. With a manifest → finish.
- **A1:** A1 with a valid envelope present still enumerates.
- **Restore:** export with a missing part, then restore → refuse. A pending chunk with a missing part → snapshot returns `None`.
- **Piece queue:** part changed after filter → mismatch, no commit. Version-mismatched tree → hard fail.

**Mutation checks** (`analysis/test_qcache_v2_mutations.py`, run in CI, not counted toward the 10 s):
patch each of these to a no-op or `return True` in turn, and require at least one test in the main file to fail:

- the journal append in each of the four merge functions and the split/partial recorders;
- the merge conflict check and the no-recount guard;
- the walk check, child replay, per-part digest check, totals check and duplicate check;
- the reader's identity check, body digest check and saved-hit check;
- the one-shot cursor check and summary check; the A1 exclusion.

ASTRA's table of disabled checks (two of four found no failure) shows why this list is required.

## 8. Cost

The checks are cheap next to enumeration.

- **Hashing:** sha256 ran at about 600 MB/s here (112 MB in 0.18 s, Windows Python, one run). A cell's Q text is hashed about three times: at child return, at publication, and at read. For a 100 MB cell that is well under 1 s, against enumeration that takes minutes to hours. *Cell sizes are inferred, not measured for this design.*
- **State:** about 200 bytes per piece record in an append-only journal. With ~10⁴ pieces in a large cell, that is ~2 MB per cell, appended, not rewritten. Restore ships it compressed.
- **Reuse benefit:** unchanged when verification passes. B0 still skips its whole enumeration (`worker.py:1567–1568` describes this as avoiding "2x work"). The benefit is lost only on refusal, and the miss counter shows how often that happens. *I measured no B0 enumeration times for this design.*

## 9. Alternatives considered

Five options were weighed against this design.

- **A. Stop reuse.** Simplest, and safe by construction. Costs one B0 enumeration per A1/B0 pair, which is usually lighter than A1 because B0 prunes harder. **Recommended now** as the interim state (PR 1), and as the permanent answer if the measured saving is small.
- **B. Writer checks only, trusted namespace.** ASTRA says this suffices only if only verified writers can write there and files cannot change. Restores and mixed fleets break that, so it is rejected as the only defence.
- **C. Reader re-derives coverage from parts.** B0 would read the A1 journal and parts itself. That is stronger, but it couples B0 to A1's live directory, and cleanup races A1's own finish. Rejected; the envelope carries the evidence instead.
- **D. Piece queue only.** Run all A1/B0 pairs through the piece queue, which already has the tree. Reasonable long term, but it does not cover the classic worker in use now.
- **E. Hash the whole cell output per piece in `enum_q`.** Not needed; Python already holds the exact stdout.
- **F. c1: piece queue only, hardened (Fable, 2026-12-31).** Keep reuse on the piece-queue path with four fixes and turn the classic file path off: H1 producer digest in memory, H2 no publication from an unchecked tree, H3 an identity fence against old code, H4 classic readers off. H1, H2 and part of H4 match the three piece-queue gaps in section 3.5; H3 is new. Smaller than this design, but it covers only the piece queue (like D). Full text: [A17_fable_second_opinion.md](reviews/A17_fable_second_opinion.md), section 3.

**Recommendation:** A now. Then build this design (writer plus reader, with C's ideas folded into the envelope).

Re-enable reuse only after ASTRA approves and a parity run passes. If parity runs show B0 enumeration is cheap relative to filtering, stay on A.

## 10. Implementation plan

Each PR is small. Any change to node behaviour sits behind a switch that is off by default, except PR 1 (see open questions).

1. **`PISOT_QCACHE_REUSE` switch, default off.** All five readers skip the cache branch. B0 enumerates. Adds the counter `qcache_reuse_off`. No exclusion changes; B0 rows get slower, not different.
2. **Writer, record only.** In-memory `q_sha` in outcomes and `.enum.json`. Coverage journal. Split and partial records. Conflict detection sets `cov_poison` but changes no counts. Ships the journal through `ckpt_sync`. No behaviour change.
3. **Verified publisher.** `publish_qcache` with walk, replay, digests and totals. Envelope in the new namespace. No unlink on refusal. No-recount merge rule behind `PISOT_QCACHE_V2=1`.
4. **Verified reader.** The loader, used by all five readers. Saved-hit binding and migration. A1 exclusion. Reuse happens only when both `PISOT_QCACHE_REUSE=1` and `PISOT_QCACHE_V2=1`.
5. **Piece queue gaps.** In-memory digest at commit, version-gap hard fail, envelope local copy.
6. **Related A1 integrity.** Chunk digest check (`part_changed`), snapshot refusal for missing pending-chunk parts, and `run_case` resume bound to the lines' digest, trace, version and mode.
7. **Parity test run** under `job.py` with a live cell feed and `--pick-only` first. For several A1/B0 pairs (inside and outside the cube-pair gate, plus a cursor-resumed cell and a restored cell), compare B0 from the envelope with standalone B0 survivors. Include an injected missing part. This step needs a proposal and Drew's go.

**For ASTRA to review:**

- §2: whether (I1)–(I5) plus lemmas 1–4 give `body = E(C)`, especially the restriction lemma and the `partial` record (output plus children).
- PR 2–5 code against §6, with the mutation list.
- Whether one-shot coverage (single root, no ranges) equals the split root union (lemma 1).

## 11. Open questions for Drew

These decisions are Drew's.

- **Turn reuse off now?** PR 1 changes default node behaviour, but only toward the reference path. **OFF-BY-DEFAULT** reads as "new behaviour off", and here the existing behaviour is the risky one.
- **Mixed binaries:** native builds differ per node (the FP16 case changed the tree under one version). Should a cache whose pieces come from more than one `enum_q_sha256` be refused, or only recorded? This design records them and does not refuse.
- **A1 exclusion:** confirm A1 should never take the cache branch.
- **c1 or this design (deferred, Drew 2026-12-31):** reuse is off via `PISOT_QCACHE_REUSE` (#938, the interim state A). Whether to restore the saving with c1 (option F) or with this full design is decided later; neither is needed before the t=14 run.

## 12. What was not checked

This section lists the limits of this design review.

- **Not run:** no code was written or run apart from one hash timing. I ran no tests, nodes or jobs.
- **By inspection only:** the new failure rows in §6.
- **Not re-derived:** lemmas 1–4. I relied on ASTRA's audit and the existing comments.
- **Not checked:** the dashboard or cell-feed code that reads split states, which the journal sidecar may need to know about. Also the `ledger/` count of cache-hit rows.
