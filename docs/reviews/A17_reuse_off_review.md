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
