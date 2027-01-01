# A17 reuse-off switch (PR #938): Fable review

> [!NOTE]
> **TL;DR:** Approve with conditions. Every reader of the shared A1B0 Q-cache is gated, and the default is unchanged.
> The switch does not reach a proof run by itself, nothing stops a node without it from finishing B0 from the cache, and one CI job fails.
> A t=14 proof run is sound with it only under the six conditions in section 6.

Reviewed `origin/t3/qcache-reuse-off` at `00a693ca` against `origin/main` (merge base `91257fe6`) on 2026-12-31.
I read code and tests only, not the PR description. Line numbers are for `00a693ca`.

**Independence.** The code is co-authored by Sonnet 5.5 and Opus 5.5, not by Fable. I share their vendor.
The requirement and its checklist come from my own earlier second opinion, so I am not independent of the checklist.

Claim levels: **proven** (follows from the cited lines), **reasoned** (read from code, not run), **measured** (a command I ran), **guessed**.

## 1. Verdict

| Question | Answer | Level |
|---|---|---|
| All readers gated when off? | Yes, six of six | proven |
| Default unchanged? | Yes | proven |
| Saved hit states rejected? | Split state yes; rows and markers no | proven |
| Safe on a mixed fleet? | No | reasoned |
| Reaches a proof run? | Only by hand, per node | reasoned |
| Tests catch a broken gate? | 16 of 17 removals | measured |
| CI green? | No, `analysis-6` fails | measured |

## 2. What holds

### 2.1 Every reader is gated

I searched the whole branch for `qcache`, `_qcache_path`, `_qcache_blob_name`, `get_blob`, `cache_checked` and `qcache_hit`, tests and `archive-2026-12` aside.
There are six readers, the same six as on `main`, and each is behind `qcache_reuse`.

| Reader | Line | Gate |
|---|---|---|
| One-shot `_get_Q_lines` | `q_search.py:943` | `blocked`, mode `A1B0` only |
| Split cache branch | `q_search.py:1517` | `blocked`, A1 and B0 |
| `_b0_cache_ready` | `worker.py:1555` | `enabled` |
| Dispatch of `qcache` | `worker.py:1653` | `blocked`, A1 and B0 |
| S3 blob fast path | `piece_worker.py:946` | `blocked` |
| Audit `read_local_q` | `audit_cell.py:680` | `blocked` |

The writers still write: `_assemble_qcache` (`q_search.py:1946`), the S3 blob (`piece_worker.py:1043`) and the local copy (`piece_worker.py:1329`).

### 2.2 A1 never takes the cache branch when off (proven)

Both tests on `(case, delta) in (('A', 1), ('B', 0))` end in `not qcache_reuse.blocked(...)` (`q_search.py:1515-1517`, `worker.py:1649-1653`).
`blocked` returns true for every cell when the setting is off (`qcache_reuse.py:26-34`). The one-shot read is closed for mode `A1B0`, which is A1's mode (`q_search.py:846-848`).

### 2.3 Saved split state (proven)

`load_or_init_split` sets aside a state with `qcache_hit` or `cache_checked` and starts the cell fresh (`q_search.py:1413-1436`).
It runs after the checkpoint pull (`worker.py:1599`, then `1607`), so a completed hit pulled from another node is also set aside.
The archive moves the state, the survivor file and the parts folder, so `qcache.filter.jsonl` goes with them.

A filter that only paused leaves no flag in the state (`q_search.py:1528-1533`). That state is fresh, so the cell enumerates; the leftover progress file is read only by the gated branch.

### 2.4 The default is unchanged (proven)

With the setting unset or `1`, `enabled()` is true, `blocked()` returns false before any print, and `row_fields()` is `{}` (`qcache_reuse.py:17-38`).
Each changed condition then reduces to the old one, `distrust` is false, and no row gains a key.

### 2.5 B0 no longer waiting cannot change results (reasoned)

`_b0_waits` and `_b0_waits_pq` only decide when B0 starts (`worker.py:1506`, `1566`, `1899`; `piece_worker.py:762`, `935`).
B0 then runs its own mode-`B0` tree, the path `main` already takes when A1 finished elsewhere or the filter failed three times.
A1 and B0 share no state file: the split state, survivors, parts and kept evidence are named by case and delta.

I did not re-prove that the standalone B0 tree is sound. That is the reference behaviour and is outside this change.

## 3. Gaps, ranked

### G1. CI fails: `analysis/test_walk_selection.py` (measured)

- **Scenario:** `gh pr checks 938` shows `analysis (analysis-6)` failed. Six tests fail with `ModuleNotFoundError: No module named 'qcache_reuse'`.
- **Cause:** the test copies a fixed list of pipeline files (`analysis/test_walk_selection.py:176`). `q_search.py` now imports `qcache_reuse` (`q_search.py:27`), which is not on the list.
- **Fix:** add `qcache_reuse.py` to that list. This mends the fixture; it weakens no check.

### G2. Nothing stops a node without the switch (reasoned)

- **Scenario, piece queue:** node X runs with reuse on (no line in its `node.env`, or a mistyped name). A1 finishes. X reaches B0 before any off node has seeded it, filters the blob and writes `done/cell.json` with `qcache_hit: true`.
  Off nodes read the cell as done (`piece_worker.py:786-790`, `1003-1009`). B0 was never enumerated.
- **Scenario, classic:** X claims B0, takes the local file and writes the S3 done marker. Off nodes add the cell to `done` (`worker.py:950`, `1531-1533`).
- **Cause:** the setting is not in `_cell_identity` (`piece_worker.py:220-234`) and not in the run record of `check_shared_run_env` (`worker.py:544-566`), which is test-only anyway (`worker.py:943`).
- **Fix, small:** when off, treat a done summary or done marker of an A1 or B0 cell that says `qcache_hit: true` as a hard stop, not as done.
- **Fix, better:** write the switch once to the queue, as `check_shared_run_env` does for `ENUM_Q_*`, for proof runs too, and refuse a node that differs.

### G3. The switch does not travel with a proof job (reasoned)

- **Scenario:** a proof job carries no settings (`jobs.py:678-687`). `PISOT_TEST_QCACHE_REUSE` is ignored in proof mode (`run.sh:397`, pinned by `test_run.sh:479-480`).
  The only route is `PISOT_QCACHE_REUSE=0` in each node's `node.env`, which `child_env` keeps (`jobs.py:626-637`). A node added later, or one whose `node.env` is rebuilt, runs with reuse on and says nothing.
- **No sign in the log:** `qcache_reuse_off` prints only when a cache exists (`qcache_reuse.py:31-33`). There is no line at start. `set_env.sh` has no `code_file` entry for the name, so older code is not noticed (`cluster/ops/set_env.sh:31-36`).
- **Fix:** print the switch state once at worker start and put it in the shadow ledger; add the name to `set_env.sh` (`code_file` and a `0|1` value check); document the proof steps in `docs/JOBS.md`. G2's queue record closes the rest.
- **Not checked:** whether `node.env` survives an Oracle preemptible rebuild.

### G4. Rows and markers written earlier still finish a cell (proven)

No code gate covers these, on or off:

- **Results file and ledger:** every row marks its cell done at start (`worker.py:859-862`).
- **S3 done markers:** `remote_done` and `_claim` (`worker.py:950`, `1531-1533`).
- **Piece table:** `done` cells and `get_cell_done` (`piece_worker.py:786-790`, `1003-1009`).
- **`_append_row_once`:** keeps an older row for the cell and drops the new one (`piece_worker.py:454-475`).

A fresh queue path closes the S3 markers and the piece table, because the proof namespace is `proof/<queue path>` (`piece_worker.py:577-590`). A fresh results file closes the other two.
**Measured:** neither committed ledger store holds a t=14 A1 or B0 row at this branch (`q_search_results.jsonl`, `ledger/t13`, `ledger/t14`).

**Fix:** when off, refuse to start if the results file or ledger holds an A1 or B0 row in the job's range with `qcache_hit: true`.

### G5. One-shot path: own-mode files and the old checkpoint (reasoned, latent)

- **Scenario:** `_assemble_qcache` also writes a file in the cell's own mode, for example `_B0_` (`q_search.py:1957-1959`). It has the same missing-parts weakness. `_finish_task` removes the `A1B0` file for B0, never the `_B0_` one (`worker.py:1247-1250`).
  A later one-shot `run_case` on B0 reads that file with reuse off (`q_search.py:943`); the test file pins this on purpose (`test_qcache_reuse_off.py:147-152`).
- **Reach:** `worker.py` never calls `run_case`; only the `q_search.py` command line and `bench_trace1.py` do. So this is outside a worker run and outside the stated requirement, which names the shared `A1B0` cache.
- **Fix:** when off, read no qcache file of any mode in `_get_Q_lines`, or stop `_assemble_qcache` writing own-mode files.

### G6. Test gap: A1 at the worker's dispatch (measured)

Limiting the gate at `worker.py:1653` to B0 passes all 18 tests. The dispatch test uses B0 only.
The child's own gate (`q_search.py:1517`) still stops A1, so this is a missing test, not a hole. **Fix:** run the dispatch test for A1 too.

### G7. Small points (reasoned)

- **Leftover files:** with B0 no longer waiting, B0 can finish before A1; A1's file is then never removed. A later reuse-on run on the same disk would take it. This is `main`'s stale-file fault, now easier to reach.
- **Stray setting in tests:** `run.sh` does not clear a `PISOT_QCACHE_REUSE` left in `node.env` for a test run that does not name the test setting. Nodes of one test run can then differ; the rows show it.
- **Audit:** `audit_cell.py` reads the switch from the auditor's own shell, not from the run. It decides nothing, but it has no rule that fails a reused row.

## 4. Tests

`analysis/test_qcache_reuse_off.py` has 18 tests: one or more per reader, the saved state, the rows and the unset default. Each off case has an on case beside it.

I removed gates one at a time in a scratch copy (WSL `~/tmp/rev938`, never the worktree) and ran the file each time.

| Removal | Result |
|---|---|
| One-shot gate | caught |
| Saved-state distrust (whole, or either flag) | caught, 3 of 3 |
| Split branch gate (whole, or A1 only) | caught, 2 of 2 |
| `_b0_waits`, `_b0_cache_ready` | caught, 2 of 2 |
| Dispatch gate, whole | caught |
| Dispatch gate, A1 only | **missed** (G6) |
| `_b0_waits_pq`, S3 fast path | caught, 2 of 2 |
| Audit gate | caught |
| A typo value turns reuse on | caught |
| Row field dropped (3 places) | caught, 3 of 3 |

No test covers G2, G3 or G4, because no code covers them.

## 5. Commands run

```bash
# WSL, 18 tests OK, 6.2 s wall
python3 -m unittest analysis.test_qcache_reuse_off
# WSL scratch copy: 17 gate removals, 16 caught, baseline and restored runs OK
python3 mut.py ~/tmp/rev938
# Windows
gh pr checks 938                                   # analysis-6 and turnstile fail
gh run view 52947553064 --job 163928960657 --log-failed
git merge-tree --write-tree origin/main HEAD       # merges cleanly with 77a867b6
```

A short Python count over both ledger stores gave the measured line in G4.

## 6. Conditions for a t=14 proof run

All six must hold. If one fails, the run's A1 and B0 rows stay undecided for this defect.

1. **CI green** after the G1 fix, on a branch merged with current `main`.
2. **One code, one setting:** every node runs the merged code, pinned, with `PISOT_QCACHE_REUSE=0` in its `node.env`, read back on each node before the job starts and again for any node that joins or is rebuilt later.
3. **Fresh paths:** a new queue path (so a new `proof/<path>` namespace and no done markers), a new results file, and a checkpoint folder with no `q_*_A1B0_*.txt` and no saved state for t=14.
4. **No earlier rows:** no t=14 A1 or B0 row in `q_search_results.jsonl` or `ledger/t14/` on the `main` the job is pinned to. True today; check again at start.
5. **Acceptance check on the rows:** every t=14 A1 and B0 row has `qcache_hit: false` and `qcache_reuse: false`. A row that fails either makes its cell undecided, to be rerun alone.
   This check is what catches G2 and G3 after the fact; without the G2 fix it is required, not optional.
6. **Approval:** using the switch on proof nodes changes what B0 may skip, so it needs Drew's go under `PROOF-PATH`.

With the G2 and G3 fixes merged, condition 2 becomes a check the code makes itself, and condition 5 becomes a second line.

## 7. Not checked

- The full test suites, and the merged tree with `main` `77a867b6`. I ran one file.
- A real node: that `node.env` reaches the worker of a pinned proof job. Read from `run.sh:25` and `jobs.py:632-637`, not run.
- Whether `node.env` survives a preemptible rebuild.
- That the standalone B0 tree and mode-`B0` pruning are sound, and the union argument of item 17.
- The `turnstile` CI failure (3 s; I took it to be the approval gate, a guess).
- Whether any tool outside the repository rejects the new `qcache_reuse` row key. No strict key list was found by search in `checks/`, `cluster/certify_rows.py` or `cluster/audit_cell.py`.
- The cost of B0's own search at t=14.
- The other review of this PR in the `review-938` worktree; I did not read it.

## 8. Verdict block

- **Claim:** with `PISOT_QCACHE_REUSE` off, no A1 or B0 cell is completed from the shared A1B0 cache or from a saved hit, and the default is unchanged.
- **Verdict:** holds for one process on fresh paths; **gap found** for a fleet.
- **Gaps:** G1 (CI red), G2 (a node without the switch), G3 (proof delivery and no start line), G4 (earlier rows and markers).
- **Left unchecked:** section 7.

## 9. Re-check, 2026-12-31 (head `8fce55d8`)

> [!NOTE]
> **TL;DR:** G1, G5 and G6 are closed. G2 is closed for nodes that are running when a reused cell finishes, but not for cells already finished when a node starts (new gap N1). Defaults are unchanged.

I read the production diff `00a693ca..8fce55d8` in full, not any summary. I wrote the round-1 review, not the code, so I am independent of the fixes.

### 9.1 Verdict per gap

| Gap | Verdict | Level |
|---|---|---|
| G1 | Closed | measured (CI: 16 pass, 0 fail) |
| G2 | Partly closed; see N1, N2 | reasoned from code |
| G5 | Closed for A1 and B0 one-shot reads | measured (R9) |
| G6 | Closed | measured (R12) |

- **G1:** `analysis/test_walk_selection.py:176` now copies `qcache_reuse.py`.
- **G5:** `muse-resume/pipeline/q_search.py:944` gates both `A1B0` and `B0`. The legacy same-count `ckpt_*.json` resume is still ungated (low, as before).
- **G2, piece queue:** `_cell_identity` (`piece_worker.py:~241`) adds `qcache_reuse: False` only when off, so a reuse-on or old-code node cannot seed or join the same cell (`seed_cell` raises on mismatch, `cluster/piece_queue_dynamo.py:634-646`). `_refuse_reused_done` (`piece_worker.py:775-793`) stops the run on a done summary with `qcache_hit` or without `qcache_reuse: false`.
- **G2, test runs:** `check_shared_run_env` (`worker.py:~565`, `~597-603`) records the setting and refuses a mismatch. It runs for test runs only.

### 9.2 Defaults

Unchanged, byte for byte (proven by reading). Every new field is `row_fields()`, which is `{}` when reuse is on; `announce` prints nothing; the new run-record comparison is false when both sides are on. Identity, run record, done summary and `run_start` event are therefore identical.

### 9.3 Is the fatal stop safe?

- **No false stop on an all-off run:** the done summary has one writer (`piece_worker.py:~1057`, `~1078`), and it adds the field when off. `PieceQueueFatal` is caught only by the outer handler (`~2103`), so it is not swallowed.
- **Unreadable summary:** a non-dict summary stops the run. An `S3Transient` or a missing summary returns without a check, and the cell is still accepted in that refresh (N2).
- **Old-code node finishes B0 first:** a running reuse-off node stops at its next refresh. A node that starts later does not (N1).

### 9.4 New gaps

**N1 (medium): cells already done at start are never checked.**

- **Where:** `_refuse_reused_done` runs only for cells in `key_by_cell`, built from `pending` (`piece_worker.py:~703`, `807-815`). `pending` excludes every cell already in `done` (`worker.py:1036`), and `done` includes S3 done markers (`worker.py:950`) and results or ledger rows (`worker.py:859-862`).
- **Scenario:** an old-code or reuse-on node finishes B0 from the cache and writes its marker and row. A reuse-off node starts, or restarts after the fatal stop. It sees B0 as done and never reads the summary.
- **Effect:** the stop is an alarm for nodes running at that moment, not a fence. The identity fence still blocks the piece-queue route when the old node uses the same queue; the classic route and earlier runs are not blocked.
- **Fix:** with reuse off, at start, check each in-range A1 and B0 cell that is already done (row and done summary) for `qcache_hit: false` and `qcache_reuse: false`; stop otherwise. This also covers the classic path and G4.

**N2 (low): four acceptance points skip or defer the check.**

- **Where:** transient or missing summary in `_refuse_reused_done` (`:781-786`) still falls through to `done.add` (`:811-815`); `already_done` at assembly (`:1293-1299`); another node's finish in `_record_finished_cell` (`:1033-1039`); `already_done` at seeding.
- **Effect:** the cell is re-checked only at the next rate-limited refresh, and the run can end first.
- **Fix:** do not add the cell while the check is outstanding, and run the check at those points or once before exit.

### 9.5 Old-code nodes on the classic proof path

I agree only in part. Node setup can cover it, but nothing in code does: the classic path has no identity and no run record on proof runs, and it accepts rows and done markers unchecked. Setup alone is acceptable only together with the row acceptance check below.

### 9.6 Tests

`analysis/test_qcache_reuse_off.py` has 32 tests (1.5 s in WSL). I removed 13 new gates one at a time in a scratch copy; all 13 were caught.

| Removal | Caught |
|---|---|
| R1 identity field; R2 refresh call; R3-R5 summary rules | yes |
| R6 summary field; R7-R8 run record; R9 one-shot gate | yes |
| R10 start line; R11 `run_start` field; R12 dispatch gate; R13 A1 skipped | yes |

No test covers N1 or N2, because the behaviour is absent.

### 9.7 Conditions still open for t=14

1. **Setting on every node (G3):** `PISOT_QCACHE_REUSE=0` in each node's `/etc/pisot/node.env`, confirmed by the `qcache_reuse=off` start line and `run_start` event on every node. A proof job does not carry the setting.
2. **Pinned code:** every node on a commit that contains `8fce55d8`; no old-code node may write to the t=14 queue, results or markers.
3. **Fresh paths (G4):** new queue prefix, results and checkpoint paths, or N1's start check in place.
4. **Row acceptance check:** every t=14 A1 and B0 row has `qcache_hit: false` and `qcache_reuse: false` before it counts.
5. **N1 fixed or covered** by conditions 3 and 4 together.
6. **Drew's `PROOF-PATH` approval.**

### 9.8 Not checked

- Merge with `origin/main` `098e4e6b` (round 1 checked `77a867b6`).
- What the job loop does after the worker exits on `PieceQueueFatal` (restart would hit N1).
- Whether `node.env` survives a preemptible rebuild.
- No node, queue or S3 run; all evidence is code reading and local unit tests.

### 9.9 Verdict block

- **Claim:** with reuse off, no A1 or B0 cell is completed from the shared cache or from saved state that records a hit.
- **Verdict:** gap found (N1 medium, N2 low). Readers are all gated; acceptance of other nodes' finished cells is not.
- **Unchecked:** section 9.8.

## 10. Second re-check, 2026-12-31 (head `a56f58d7`)

> [!NOTE]
> **TL;DR:** N1 and N2 are closed. Every point that counts an A1 or B0 cell as done now checks its records first. Three low items and two test gaps remain; none lets a reused cell be counted silently by a reuse-off node that did not enumerate it.

I read the production diff `8fce55d8..a56f58d7` in full, not any summary. I did not write the code.

### 10.1 Verdict per question

| Item | Verdict | Level |
|---|---|---|
| N1 (done at start) | Closed | reasoned from code; 8 removals caught |
| N2 (acceptance points) | Closed | reasoned from code; 6 removals caught |
| Fatal stop, hold and retry | Sound; two liveness notes | reasoned from code |
| `PieceQueueFatal` re-raise | Correct; one other block swallows it (N4) | measured (S12) and read |
| Defaults | Unchanged | proven by reading |
| Fixture edits | None weakens a test | read |
| `start_done` hand-off | Untested; low | measured (S14 missed) |

### 10.2 N1: sources checked at start

- **Classic start:** `done` is `ledger.read()` plus `remote_done(s3q)` (`worker.py:890`, `:978`). Every in-range A1 and B0 cell found done goes to `_check_done_at_start` (`worker.py:544-560`, `:1086-1091`). A failed or unreadable record ends the run before any work.
- **Records read:** all rows of the cell in the results file, its committed ledger file, and its S3 done marker (`qcache_reuse.py`, `verify_done_cells`). A cell with no record is refused.
- **Piece table:** a cell done only in the piece table is still pending, so `_refresh_done_cells` checks it (`piece_worker.py:842-849`). Cells done at start have their summaries read by `_check_start_summaries` (`:802-827`).
- **Split state and own rows:** a row this node builds is checked before it is written (`worker.py:1247-1248`, `piece_worker.py:~1067-1075`).
- **No source missed** that I can find. Cells outside this worker's range, shard or `--only-cells` are not checked, and are not counted either.

### 10.3 N2: acceptance points

All six `done.add` sites in `piece_worker.py` (`:849`, `:1082`, `:1128`, `:1152`, `:1167`, `:1349`) follow `_accept` or the own-row check. In `worker.py`, `_claim` (`:1636-1638`), `_reconcile` after `Poll.update` (`:1420-1433`) and `_finish_task` (`:1247-1248`) all check first. `_seed_next_cell` checks but counts nothing there.

### 10.4 Is stopping sound?

- **Fatal rather than redo:** sound. The old row and marker cannot be replaced, so a second search would leave the bad record in place.
- **No false stop on an all-off run:** rows carry the field (`q_search.py:1996-1997`, `:1054`), markers are the row, and the summary adds it. A read failure at start does stop the run; that is fail-closed, and a restart clears it.
- **Hold and retry:** a held cell stays out of `done` and stays pending, so the run cannot end while it is unchecked. It can wait without limit (N5).

### 10.5 New items

**N3 (low): own row passes, another node's marker is never read.**

- **Where:** `_reuse_vet(..., own_row=r)` adds the cell to `reuse_ok` before the row is stored (`worker.py:~1398-1407`). `mark_done` then accepts an existing marker silently (`cluster/s3_queue.py:696-700`).
- **Scenario:** a reuse-off node loses its lease on B0; an old-code node finishes B0 from the cache and writes the marker; the reuse-off node finishes its own search before it notices.
- **Effect:** this node did enumerate the cell and writes a correct row. The S3 marker holds the other node's cache-hit row, unchecked. The row acceptance check (10.7) catches it.
- **Fix:** add the cell to `reuse_ok` only after `mark_done`, and read the marker back when it already existed.

**N4 (low): one retry path swallows the fatal error.**

- **Where:** the pending-finish retry in `_try_assemble_cells` (`piece_worker.py:1452-1461`) catches `Exception`, so a `PieceQueueFatal` from `_record_finished_cell` becomes a soft failure retried about every 10 s.
- **Effect:** nothing is counted (the raise comes before `done.add`), but the run does not stop. Reaching it needs a second finisher on the same piece table, which the identity fence prevents.
- **Fix:** re-raise `PieceQueueFatal` there as in `_apply_assemble_result`.

**N5 (low, liveness): an unreadable record can be waited on without limit.**

- **Where:** after start, a marker that never decodes is `S3Transient` (`cluster/s3_queue.py:283-284`) and is held for retry every 10 s (`worker.py:1420-1433`). A piece summary that stays missing is asked again without the outage clock (`piece_worker.py:788-793`).
- **Effect:** the node idles; no cell is counted.
- **Fix:** a limit, after which the wait becomes fatal.

**Notes, not gaps:**

- **Ledger file tail:** `archive_fields` reads only the last 1 MiB. The flags sit after `survivors` in the row (`q_search.py:1989-1997`), so they are normally found. If a later field ever exceeds 1 MiB the cell is refused (fail-closed). Not measured on a real file.
- **Marker size:** `get_done` downloads the whole row of each checked cell. Not measured.

### 10.6 Tests

`analysis/test_qcache_reuse_off.py` has 64 tests (4.1 s in WSL). I removed 18 gates one at a time in a scratch copy; 14 were caught.

| Removal | Result |
|---|---|
| S1, S3-S8, S10-S13, S15, S16, S18 | caught |
| S2 claim answer `done` unchecked | missed; the next `_reconcile` would still check |
| S9 seeding check | missed; nothing is counted there |
| S14 `start_done` hand-off | missed |
| S17 held cell left in `done` | missed; a real gate with no test |

- **S14, does it matter?** Little. Rows, ledger files and markers are checked in `worker.py` whatever happens. Only the piece summaries of cells done at start depend on the hand-off, and one finish writes row, marker and summary under one setting. One test would pin it.
- **S17:** add a test that a cell with an unreadable marker is not in `done` after `_reconcile`.
- **Fixtures:** `analysis/test_reconcile.py` only gains a fake `get_done`, a `claim_done` option, a real split-state path and `**row_fields()` in mock rows (`{}` by default). No assertion was removed.

### 10.7 Still open for t=14

1. **Setting on every node (G3):** `PISOT_QCACHE_REUSE=0` in each node's `node.env`, confirmed by the `qcache_reuse=off` start line and the `qcache_reuse start check` line on every node.
2. **Pinned code:** every node on a commit that contains `a56f58d7`. Reuse-off nodes now stop when they meet an old node's work, but the old node keeps running and nobody checks what it finishes last.
3. **Row acceptance check:** every t=14 A1 and B0 row and marker has `qcache_hit: false` and `qcache_reuse: false` before it counts. This is the only cover for item 2 and for N3.
4. **Drew's `PROOF-PATH` approval.**

Fresh paths (old condition 3, G4) are no longer required for soundness: the start check refuses earlier records. A fresh path is still the practical way to avoid that stop.

### 10.8 Not checked

- Merge with current `origin/main`.
- What the job loop does after exit 1 from a fatal stop.
- Whether `_reuse_fatal` can hang in the process pool's exit after its children are killed.
- Whether `node.env` survives a preemptible rebuild.
- No node, queue or S3 run; evidence is code reading, local unit tests and CI (16 pass, 2 skipping, 0 fail at `a56f58d7`).

### 10.9 Verdict block

- **Claim:** with reuse off, a node counts no A1 or B0 cell as done unless every record of it says it was enumerated with reuse off.
- **Verdict:** holds, with low items N3, N4 and N5 and two test gaps (S14, S17).
- **Unchecked:** section 10.8.
