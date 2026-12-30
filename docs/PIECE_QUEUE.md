# The piece queue

Every node in a shared test run works on single pieces of a cell, not whole cells.
Fast nodes can no longer hoard the grid while others sit idle.
It is off by default, it runs in test runs only, and nothing here counts toward the proof.

## What it does

Each cell is cut into pieces (ranges of the first search levels).
Pieces and leases live in the DynamoDB table `pisot-pieces`: one lease per piece, a few minutes long.
A node that finishes early splits its long pieces so that idle cores, here or on another node, get work.

When every piece of a cell is finished, one node checks that the pieces cover the cell exactly once.
It then adds up the pieces' Q lines and survivors, writes the cell's result row, and marks the cell done.
Only that last step makes the cell final.

## Turning it on

It needs a shared test run and a job that carries the setting:

```
cluster/ops/job.py start <id> --t 12 --set PISOT_TEST_PIECE_QUEUE=dynamo ...
```

`job.py start` refuses the setting in these cases:

- **Proof job:** the queue is for test runs only.
- **Job one node does alone:** nothing to share.
- **With `PISOT_TEST_PIECE_MIRROR`:** both write the same records.
- **Tuning settings alone:** `..._LEASE_SEC` and the others mean nothing without `PISOT_TEST_PIECE_QUEUE=dynamo`.

Every node of the run must use the same setting.
The worker refuses a node that differs from the run (the first node writes the setting into `run_settings.json`).
A run cannot also use `PISOT_TEST_PIECE_MIRROR`, which writes the same records.

Any test run needs a proposal first (`docs/TEST_RUNS.md`).
Real runs have been done: the queue alone gave no useful wall-time gain, but with fan-out on one cell finished 1.6 times sooner (see [SHARING_DEAD_END.md](SHARING_DEAD_END.md)).

A piece that stops early commits the rest of its range as children.

The last child, the rest of the outermost level, is one piece that carries most of the work, so it can run alone for a long time (in the one-node run `pq-count-1` the longest chain of such pieces took 810 s of an 834 s run).

With `PISOT_TEST_PIECE_QUEUE_FANOUT=n` (off by default) the node halves that child at once, then its halves, at most `n` times in all, so other cores can start on them.
The halvings are ordinary `split` records, the same kind a timed-out piece commits.

## One table per run

The free table gives 25 read and 25 write units a second, and one queue paces itself to 20 of each.

A run keeps all its records in one table, chosen when it starts (`PISOT_PIECES_TABLE`, `PISOT_PIECES_REGION`).
The earlier mode that split one run across two tables by a hash of the key (`PISOT_TEST_PIECE_QUEUE_TABLE2`) was removed: it measured slower than one table at `cap=100` (`n7-05` to `n7-09`, see [FLOWLINE_ANALYSIS.md](FLOWLINE_ANALYSIS.md)).
The second table, `pisot-pieces-2` in `us-east-2`, still exists and is not used by any code.

## The table pool

`cluster/table_pool.py` holds the decision for using the two tables as one pool, and `cluster/table_pool_io.py` takes a table for a job on a node.\
It applies only to a job with a `table` (`job.py start --table auto`, [JOBS.md](JOBS.md)); every other job uses the node's own `PISOT_PIECES_TABLE` as before.

- **Labels:** `hot` is raised above 25 units and not yet lowered, `warm` is at 25 and not lowered last, `cold` is at 25 and lowered last.
- **Default:** a job waits for the `hot` table and reuses it before the watchdog lowers it, which saves a lowering.
- **Expedite:** an expedited job may heat the `warm` table instead, at the cost of one more lowering.
- **Held tables:** a run keeps its table for life; a table held by a proof run is never given to a test, and a second proof run waits.
- **Same inputs, same answer:** the node reads both tables (`describe_table`) and the hold file `tables/pool.json` beside the job list, calls `choose_table`, and records the answer with a conditional write.\
  For `auto` it then writes the table name into the job, so every later node of the job uses the same table.
- **Waiting:** a job that must wait stays `on`; the node says why in its report (`table_wait`) and looks again after 20 s.
- **Preview:** `job.py start ... --pick-only` prints one `piece table:` line for a job with a `table`: the table a node would take now, or the run it would wait behind.\
  It only reads; nothing is held or written.
- **Not built yet:** a higher-priority job does not take a table from a lower-priority test, and the worker does not compare tables between nodes (they get the table from the job).
- **Lowering and raising, in code:** the watchdog looks after every table in `PISOT_DDB_TABLES` (`name:region,...`); the escalate Lambda raises a table named in the request if it is in its own `PISOT_DDB_TABLES`; a node on a table other than `pisot-pieces` adds `table` to its `ddb` figures, and the relay then makes one raise decision per table.
  Nothing changes while nobody sets `PISOT_DDB_TABLES` and no job uses another table.

### Switching the pool on

These steps are outside the repository and each needs Drew's go (`CLOUD-DEPLOY`).

1. **Watchdog:** `PISOT_POOL_TABLES=pisot-pieces:us-east-1,pisot-pieces-2:us-east-2 cluster/orchestrator/deploy_ddb_watchdog.sh` (adds the second table to its role and settings).
2. **Escalate Lambda:** deploy the code (`deploy_ddb_escalate.sh`), set `PISOT_DDB_TABLES` to the same list, and let its role `DescribeTable` and `UpdateTable` the second table.
3. **Relay:** `wrangler deploy` in `cluster/relay/`; its tests are `cd cluster/relay && node --test` (CI does not run them).
4. **Nodes:** update them to this code, then check each can `DescribeTable` both tables.
5. **First job:** a small test with `--table auto`, proposed first (`docs/TEST_RUNS.md`).
- **Node access:** a node needs `dynamodb:DescribeTable` on both tables. If it cannot read them, an `auto` job waits and says so; a job named for a table does not need it.

## What the dashboard shows

Each node writes `pieces.json` in its run folder every 10 s, from its local view of the table (no extra reads).
The status feed carries the sums as `test_run.pieces`, and the run's box shows them as a chip.

- **Example:** `pieces 20/40 done in 2 open cells · 6 leased · 14 open · 2/12 cores idle on 3 nodes`
- **Which view:** the newest node's
- **When it goes:** after 2 minutes without a write

## What keeps it safe

These rules stop a crash, a slow table or a lost lease from losing, doubling or hanging work.

- **Write once.** A piece's result and a cell's summary are written once and never replaced.
- **Counts are checked twice.** A piece is refused at commit if its Q or survivor lines do not number what it reported; the cell is refused at assembly if the pieces' files do not add up.
- **Coverage is proved.** `piece_store.walk()` must find every piece reached exactly once, with no orphans, before a cell is assembled.
- **Finish is repeatable.** The results row is written once per file, then the S3 marker, then `done/cell.json`; a crash between steps repeats the step, and a restarted node finishes any cell its results file calls done but the table still shows open.
- **Nothing waits for ever.** A lease won but never started lapses from the local view after two lease lengths; a commit, an assembly or a table outage that lasts 15 minutes ends the run with exit code 1 (the clock stops only when the work moves on, never because failures were far apart); a quick restart keeps retrying the cell the dead run left unfinished, for at most 15 minutes.
- **A B0 that cannot be filtered is searched.** After 3 failures of the filter itself, B0 is searched the usual way, piece by piece; a marker or table failure after the filter does not count.
- **A torn last line is cut off.** A results file that ends in half a row loses that half row before the next row is added; a whole row missing only its line break gets the break.
- **A cell's B0 qcache is tied to A1.** B0 is filtered from A1's saved Q lines only if the blob's hash and line count are the ones A1's summary recorded.

## The table budget

The table is free only up to 25 read and 25 write units per second for the whole fleet.
Every call a node makes is paced to its share of 80% of that, divided by the live nodes (`BudgetedClient`).
A pacing wait shows as `paced_sec` in the summary line.

- **Pieces are cheap.** A piece whose packed data is up to `PISOT_TEST_PIECE_QUEUE_SPILL_BYTES` (3,000) stays in its record; bigger files go to S3 behind a pointer.
- **Scans are cached.** A node reads a cell's pieces and leases about every 8 seconds, using the cheaper eventually consistent read, and learns its own changes at once.
- **Idle demand is shared.** Each busy node answers its share of the idle cores, at most 8 splits at a time.
- **Renewals and heartbeats never wait.** A second thread renews leases and sends the heartbeat, and its calls skip the pacing wait, so a long assembly cannot make a node look dead.

## What it needs

An S3 location for big pieces (the run's shared S3 queue) and the in-process AWS library.
Without them the worker refuses to start, because pieces written whole into the table would not fit the free table.

## What to look at in a run

The worker prints `piece queue summary: {...}` at the end, and the shadow ledger carries the same counters in `run_end`.

- `pieces_claimed`, `pieces_stolen`, `pieces_healed`: work taken, taken over from a dead owner, finished for a dead owner.
- `pieces_refused`: pieces that failed a count or size check (should be 0).
- `throttled`, `paced_sec`, `units_read`, `units_written`: how close the run came to the table's limit.
- `quarantined`, `blocked_cells`: pieces given up after 3 errors, cells that could not be assembled (both end the run with exit code 1).
- `commits_left_at_drain`: finished pieces a stopping node had not committed when it left; they are searched again (`0` when it did not stop).
- `claims_cut_short`, `seals_failed`: bad moments the node rode out; a table or S3 outage of 15 minutes ends the run with exit code 1.
- `dispatch_<name>_sec` and `dispatch_<name>_n`: seconds and calls of the single dispatch thread, for `claim`, `commit`, `assemble`, `refresh`, `seed`, `nap` and `wait`.
  The names do not overlap, except that `assembly_try`, `assembly_data` and `assembly_finish` are parts of `assemble`.
  `wait` is the thread idle while every core is busy, so a large `wait` is healthy; `claim` includes any pacing wait.
- `fanout_splits`, `fanout_partials`: halvings made and partial pieces that got them; present only with `PISOT_TEST_PIECE_QUEUE_FANOUT` on.
- `table_units`: the `PISOT_TEST_PIECE_QUEUE_TABLE_UNITS` setting, present only when it is not `25`.
- `table_refresh_paced_sec`, `table_fast_checks`: the `PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC` setting (default `5`) and how many table re-reads it made on the short interval; present only when it is above `0`.
- `io_workers`, `commits_pipelined`: concurrent I/O worker threads and pipelined piece commits; present only when `PISOT_TEST_PIECE_QUEUE_IO_WORKERS` is above `1`.

The shadow ledger also carries notes with the same detail per piece and cell:

- `subtask_attempt`, one per finished piece: `attempt_wall_sec`, `phases` (`enum_sec`, `qparts_sec`, `filter_sec`, with `lll_sec` and `amgm_sec` inside the filter), `collect_wait_sec` (the result waiting for the dispatch thread), `commit_sec`, and `children` (up to 12 piece ids; the first is the resume child, the last is the rest of the outermost level).
- `cell_assembled`, one per cell: `try_sec`, `data_sec`, `finish_sec`, `leaves`, `splits`.
- `pieces_fanned`, one per partial piece that was fanned out: `splits` made and the running `total`.

To find what bounds a run:

- **Follow the chain.** Follow `children` from each piece to the next and add `attempt_wall_sec` along the longest path.
- **Compare with wall time.** A chain close to the run's wall time means the run is chain-bound, as `pq-count-1` was (810 s of 834 s).
- **Mind the gaps.** A split piece writes no `subtask_attempt`, so a fanned-out chain has gaps; measure it per node, as `pq-fan-4` was.

Exit codes: `0` done, `75` drained, `1` the run cannot finish by itself (see the `ERROR:` line).

### Research counters

`enum_q` counts how often its optional cuts (rules that skip parts of the search) fire, and these counts show whether a switch under test did anything.
They are measurement only: they are in no piece id, identity or digest, and no result depends on them.

Which counters are kept depends on the run:

- **Research run:** all of them, while a research switch has a non-default value (`ENUM_Q_CUBE_PAIR`, `ENUM_Q_CUBE_PAIR_PROBE`, `ENUM_Q_CUBE_PAIR_PROBE_A`, `ENUM_Q_CUBE_PAIR_A` or `ENUM_Q_TP_FAST`).
- **Other runs, default proof runs included:** only the cube-pair cut's fault counters (`cpc_cert_fail`, `cpc_ovf`, `cpc_ovf_nodes`, `cpc_fp_unsupported`), and only when one is above zero. A clean run's records and rows do not change.
- **Clean default rows:** they have no `cpc_mode` or `cpc_cuts`, so they cannot by themselves show that the cut was used.

Each finished piece carries its counts in its record, and the cell's row in `results.jsonl` carries the sums as `research_counters`.
The row's `stderr` text repeats them after `research:`.

The classic worker (no piece queue) keeps them too: each `subtask_attempt` in its shadow ledger carries that attempt's counts.

The cell's split state and checkpoint carry the sums, so a stopped run's counts can still be read, and the row carries them as above.\
Before 2026-12-28 it dropped them (`cp-probe-1` lost its counts that way).

- **Resumed from older progress:** a cell that had searched nodes before counting began gets `research_uncounted_nodes`, and its sums fall short by that much.

- `cube_pair_mode`: the `ENUM_Q_CUBE_PAIR` value the cut ran with (the largest over the pieces, not a sum).
- `cube_pair_cuts`, `cube_pair_<n>`: cube-pair hits in all, and at depth `n`.
- `cp_probe_mode`, `cp_probe_m2`: set by `ENUM_Q_CUBE_PAIR_PROBE=1`; the bank's `M` used by tier 2 (both the largest over the pieces).
- `cp_probe_hits<T>`, `cp_probe_hits<T>_<n>`: prefixes tier `T` (`0`, `1` or `2`) of the probe would cut, in all and at depth `n`.
- `cp_probe_shadow<T>`, `cp_probe_shadow<T>_<n>`: nodes searched below a prefix tier `T` would have cut, so the nodes that tier would save.
- `cpa_mode`: set by `ENUM_Q_CUBE_PAIR_PROBE_A=1`, the probe for the `A1B0` and `A0` trees (the largest over the pieces).
- `cpa_hits_<bit>`, `cpa_hits_<bit>_<n>`: prefixes where that bit is first cleared, in all and at depth `n`. The bits are `a1f0`, `a1f1`, `b0f0`, `b0f1` in `A1B0` and `a0f0`, `a0f1` in `A0`.
- `cpa_kill`, `cpa_kill_<n>`: prefixes where every bit of the tree is first clear, so the prefixes that cut would skip.
- `cpa_shadow`, `cpa_shadow_<n>`: nodes searched below such a prefix (the prefix's own node included), so the nodes that cut would save.
- `cpa_dead_a1`, `cpa_dead_b0`, and `_<n>`: `A1B0` prefixes where both bits of one polynomial are first clear while the other polynomial keeps a bit.
- `cpc_mode`: set when the real cut in the `A1B0` tree (`ENUM_Q_CUBE_PAIR_A`, on by default since `ENUM_Q_VERSION = 5`) had its gate hold for some slice (the largest over the pieces).
- `cpc_cuts`, `cpc_cuts_<n>`: prefixes that cut pruned, in all and at depth `n`, per attempt; nodes below them are not counted. Pieces that enter the same killed prefix again each count it.
- `cpc_cert_fail`: `E_1` slices where the cut's start-up check (`cpc_cert`) failed, so the cut stayed off there; per attempt. Anything but `0` means the constants disagreed with the second route, or the platform or floating-point setup is not the one the error budget assumes ([`analysis/cube-pair/ERROR_BUDGET_A.md`](../analysis/cube-pair/ERROR_BUDGET_A.md)).
- `cpc_ovf`: `E_1` slices where the overflow-checked moments (`vb_prepare_checked`) found an overflow and switched the cut off; per attempt. It should always be `0`.
- `cpc_ovf_nodes`: nodes where the checked moments found an overflow, the first included; per attempt. A `cpc_cert_fail`, `cpc_ovf`, `cpc_ovf_nodes` or `cpc_fp_unsupported` above `0` is a failure to investigate (`q_search.cube_pair_cut_faults`): node counts differ and a resumed piece can switch the cut back on. These four are kept above zero even without a research switch, and the answer check reports them.
- `cpc_fp_unsupported`: the `cpc_cert_fail` slices where the build itself was the reason: `CPC_FP_OK` is `0` because the compiler or its floating-point setup is not supported; per attempt. The log then also has a `CPC_FP_UNSUPPORTED` line with the compiler version and formats. Rows made before this counter existed do not have it.
- `ep_fast_accept`, `ep_fast_fallback`: endpoint projections set up by the short method, and those that needed the full one.
- `tail_nodes`, `tail_prunes`, `ep_prunes`, `lat_prunes`, `lat_quad`: work and hits of the tail, endpoint and lattice cuts.
- `leaf_cert_calls`, `leaf_cert_none`, `leaf_cert_overturned`: certified bounds asked for at the last level, those that gave no bound, and rejections the certified bound took back.
- `pieces_counted`, `pieces_searched`: pieces that carried counts, and all searched pieces; if the first is smaller, the sums fall short.

Three things to know when reading them:

- **A missing name is not a zero.** `enum_q` leaves out `cube_pair_*` where the cut never applies (it needs a `B1` cell with `t` from `13` to `17` and `L` from `4` to `7`), `cp_probe_*` where the probe never applies (`B1`, `t` from `13` to `17`, `L` at least `4`), `cpa_*` where its probe never applies (`A1B0` or `A0`, `t` from `13` to `17`, no S-mode), `cpc_*` where the `A1B0` cut's gate never holds (`A1B0`, `t = 13` and `16` with `L` from `4` to `8`, `t = 14` and `15` with `L` from `4` to `7`), and `ep_fast_*` when both are `0`.
  An `A0` cell prints no `a1`, `b0` or `cpa_dead_*` names, and per-depth names appear only where nonzero.
- **No counter shows `ENUM_Q_TP_FAST` at work.** Despite the name, `ep_fast_*` belongs to the endpoint cut and counts the same with that switch off; compare `tail_prunes`, `nodes_total` and time with a run without it.
- **Some work is not counted.** A piece that timed out leaves no counts, and a `B0` cell filtered from the `A1` qcache has none because nothing was searched.

## Symmetric capacity & live pacing

`pisot-pieces` uses **one symmetric capacity number** (the same value for both read and write units): default **`25`** (free tier), escalated **`100`**, and hard system-wide maximum **`200`**.

- **Workers follow the real table:** `DynamoPieceQueue.read_table_units()` calls read-only `describe_table` at startup and every `30 s` inside `LeaseKeeper.tick()`, pacing `BudgetedClient` to the table's actual provisioned capacity (capped at `500`; falls back to `TABLE_UNITS` if `describe_table` fails or the table is on-demand).
- **Faster re-read while paced (on by default):** a node that is waiting for the table budget re-reads the table every `5 s` (and for `10 s` after it last waited) instead of every `30 s`. `PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC=0` turns it off.\
  It was added after `late-join-7`: 76% of the waiting came in the 27–30 s between the relay raising the table and the first node noticing.
  The range is `0` (off) to `30`; running nodes need an update before they know the setting.
- **Telemetry on the 10 s heartbeat & `pieces.json`:** nodes publish `ddb: {actual, max: 200, wanted_s, paced_s, sdk_retried}`, which `watch_status.py` forwards on the 1 s pulse feed.
- **Dashboard pill (`#ddbCap`):** sits in the heatmap header of `docs/dashboard.html` and shows `<demand> of <cap>` (`25` calm blue, `100` yellow, `200` red with flame). When `cap < 200` and `wanted_s > cap`, `paced_s >= 2`, or `sdk_retried > 0`, it highlights (`! ↑`) and calls the relay's authenticated `POST /ddb/escalate` endpoint (see `cluster/relay/README.md`).
- **One pill per table:** `#ddbCap` (table `pisot-pieces`, label `1 ·`) and `#ddbCap2` (`pisot-pieces-2`, label `2 ·`). Each sums only the nodes whose feed names that table (`ddb.table`; none means `pisot-pieces`) and reads its own watchdog file (`status_ddb.json`, `status_ddb_pisot-pieces-2.json`). Both are always shown; a table nothing reports yet reads `1 · no data` or `2 · no data` in grey, the same for both. A click on it asks the relay to raise `pisot-pieces-2`, not the first table.
- **Key PRs merged:** `#585`, `#590`, `#595`, `#596`, `#603`, `#604`, `#608`, `#610`, `#612`, `#613`, `#617`, `#618`, `#619`, `#626`, `#627`.

## Proof-path status

`PISOT_PIECE_QUEUE=dynamo` and `PISOT_FLOWLINE_ENABLED=1` are now enabled by default for shared proof jobs (opt out with `PISOT_PIECE_QUEUE=0` / `PISOT_FLOWLINE_ENABLED=0`).

- **`PISOT_TEST_*` stays test-only:** `PISOT_TEST_PIECE_QUEUE=dynamo` is still refused without `--test-run`.
- **Where a proof run keeps its records:** under `proof/<the queue's path>` (`run_namespace` in `muse-resume/pipeline/piece_worker.py`), for example `proof/queue/t12-13`. All proof nodes on one queue meet there, and two queues never mix. A test run keeps `test-runs/<run id>`.
- **Fixed in this change:** a proof job has no run id, so its namespace used to be `test-runs/`, which the table store refuses. Building the queue raised a `ValueError` before any search started. A queue with no path, or a name the table cannot use, now stops with a plain message.
- **Not yet exercised end to end:** the evidence below comes from test runs. Nothing has run a shared proof job through this path on a scratch queue, and `cluster/audit_cell.py` still reads only `test-runs/` namespaces.
- **`astrawalk` stays test-only:** `PISOT_WALK_ENGINE` is unaffected by this change.
- **Evidence:** Fable 5.2 soundness review cleared (`#617`, `#618`), `pq-crashover-1` passed, and 6-node `t13-flow-6n-2` passed `check_test_run.py` + `audit_cell.py` (`8/8` cells, `18,696` pieces, `0` failures with `--blob-uri s3://<bucket>`, `8.0 s` finish spread, `1` retry in `1,227` heartbeats).
- **Rare duplicate-row note:** if a node dies permanently *after* writing a cell's final row before clearing its lease, another node may write a second row, which `checks/check_results.py` flags.
