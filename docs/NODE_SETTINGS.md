# Node settings inventory

> [!NOTE]
> **TL;DR:** This lists every non-test `PISOT_` setting that a node's own code reads, sorts each into one of four groups, and recommends whether it may later move to the job-list bucket (`job.py config`, [LIVE_SETTINGS.md](LIVE_SETTINGS.md)).
> 123 settings are sorted: 11 live today, 65 tuning, 16 proof path, 31 identity and secrets. One more is retired, and 46 names are internal wiring that no operator sets (170 names in all).
> 12 rows are marked **unsure**. The proof-path group needs a review by `math-fable` or ASTRA before anyone acts on it.
> Read from `origin/main` at `d6b4e425` (2027-01-01). Nothing here is implemented; it is an inventory.

## Drew's rules for the bucket

Drew has set three rules for moving settings into the bucket. Rule 2 below is a request for care, not a gate: Drew dropped the plan for a Bark or dashboard gate, and none will be built.

> [!IMPORTANT]
> These are Drew's decisions. **None of them is implemented yet.** Today only the 11 settings in `SCHEMA` (`cluster/live_settings.py`) can be changed from the bucket.

1. **Any setting may be changed through the bucket.**
2. **Proof-path settings need extra care when moved to the bucket.** No Bark or dashboard gate is planned; the advice below says where each one should live instead.
3. **Identity and secrets stay out of the bucket.**

Where a recommendation below is stricter than rule 1, it says why.

## How to read the tables

Each table row names a setting, what its code does, and a recommendation.

- **Groups:** 1 live today; 2 tuning (speed or cost only); 3 proof path (can change what is searched, excluded, counted, certified or accepted); 4 identity and secrets.
- **Read:** `boot` = read when the service starts (`run.sh` before the job loop, the job loop itself, `update.sh`, `bootstrap.sh`). `job` = read by `run.sh`, the worker or a sidecar, which start fresh for each job. `live` = asked while running.
- **Restart:** every setting edited in `node.env` needs `sudo systemctl restart pisot-node` (`node.env.example` line 4). The job loop copies its environment once, at start (`job_loop.py:1185`), so even `job` settings keep their old value until a restart.
- **What a bucket path could reach:** a `job` setting could be handed to each new job, as `AT_JOB_START` already does (`job_loop.py:809`), with no restart. A `boot` setting cannot be reached that way: the same reason `PISOT_STARTUP_BENCH` stays out today (`live_settings.py:84`).
- **Job nodes:** a job replaces `PISOT_MODE`, `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_CAPS_MODE`, `PISOT_SUB_TIMEOUT`, `PISOT_SHARD`, `PISOT_HOLD`, `PISOT_JOBS`, `PISOT_ONLY_CELLS` and two internal names (`REPLACED`, `jobs.py:630`). It also drops every `ENUM_Q_*` (`jobs.py:647`). **Every other `node.env` setting passes through into proof jobs unchanged.**

Files, by short name:

- **`cluster/node/`:** `run.sh`, `job_loop.py`, `update.sh`, `job_code.sh`, `bootstrap.sh`, `cloud_init_once.sh`, `cloud_stop.py`, `node_watch.py`, `program_job.py`.
- **`cluster/`:** `jobs.py`, `live_settings.py`, `gcp_budget_guard.py`, `cost.py`, `ledger_store.py`, `table_pool.py`, `piece_store_dynamo.py`.
- **`muse-resume/pipeline/`:** `worker.py`, `q_search.py`, `piece_worker.py`, `pisot_solver.py`, `walk_selection.py`, `qcache_reuse.py`, `reconcile.py`, `row_origin.py`, `watch_status.py`, `pisot_ntfy.py`, `unmanaged_activity.py`.

## 1. Live today

These are the 11 names in `SCHEMA` (`live_settings.py:47`). Ranges and timing are in [LIVE_SETTINGS.md](LIVE_SETTINGS.md).

| Setting | Code | When |
|---|---|---|
| `PISOT_IDLE_GRACE_SEC` | `run.sh:720`, `job_loop.py:1074` | live |
| `PISOT_JOBS_STAY_FOR_HELD_MIN` | `job_loop.py:384` | live |
| `PISOT_DISK_WARN_PCT` | `node_watch.py:140` | live |
| `PISOT_STATUS_FULL_SEC` | `watch_status.py:2188` | live |
| `PISOT_BARK_TTL_SEC` | `pisot_ntfy.py:109` | live |
| `PISOT_BUDGET_USD` | `gcp_budget_guard.py:191` | live |
| `PISOT_WORKERS` | `run.sh:234` | next job |
| `PISOT_WINDOW` | `run.sh:235` | next job |
| `PISOT_SHARE_LONG_SEC` | `worker.py:132` | next job |
| `PISOT_PIECE_QUEUE_SHARE_SEC` | `piece_worker.py:60` | next job |
| `PISOT_AWS_LIB` | `run.sh:469` | next job |

- **Node-only:** `PISOT_WORKERS` can be set per node, never fleet-wide (`NODE_ONLY`, `live_settings.py:76`).
- **Test overrides:** `PISOT_TEST_WINDOW`, `PISOT_TEST_SHARE_LONG_SEC`, `PISOT_TEST_PIECE_QUEUE_SHARE_SEC`, `PISOT_TEST_AWS_LIB` and `PISOT_TEST_FLOWLINE_ENABLED` replace the live value in a test run (`TEST_OVERRIDES`, `live_settings.py:78`).
- **Open draft:** PR `#1021` would add `PISOT_QCACHE_REUSE` as a live setting for test jobs only. It is not merged; this inventory treats `PISOT_QCACHE_REUSE` as proof path (group 3).

## 2. Tuning

These change speed, cost, visibility or start-up. None of them changes which cells are searched or what a row says, as far as the code shows.

### Search speed

All are read per `job`. Advice for each: bucket yes, per job.

| Setting | Does | Advice |
|---|---|---|
| `PISOT_FLOWLINE_ENABLED` | fills sharing defaults `run.sh:280` | Bucket, per job |
| `PISOT_SHARE_FANOUT` | shared piece fan-out `worker.py:146` | Bucket, per job |
| `PISOT_SHARE_LOW_WATER` | idle level starting sharing `worker.py:162` | Bucket, per job |
| `PISOT_DECOUPLE_CHECK` | parallel line checks `worker.py:186` | Bucket, per job |
| `PISOT_CHECK_CHUNK_LINES` | lines per check chunk `worker.py:192` | Bucket, per job |
| `PISOT_SPLIT_DEPTH` | timed-out piece split depth `q_search.py:1188` | Bucket, per job |
| `PISOT_SPLIT_BIAS_PCT` | split point, 10-90 `q_search.py:1223` | Bucket, per job |
| `PISOT_INIT_E2_GEO` | growing first E2 chunks `q_search.py:1238` | Bucket, per job |
| `PISOT_SUB_TIMEOUT` | seconds before split `run.sh:428` | Bucket, per job (**unsure**) |
| `PISOT_PIECE_QUEUE_FANOUT` | piece-queue fan-out `piece_worker.py:63` | Bucket, per job |
| `PISOT_PIECE_QUEUE_SPLIT_DEPTH` | piece-queue split depth `piece_worker.py:61` | Bucket, per job |
| `PISOT_PIECE_QUEUE_IO_WORKERS` | table I/O threads `piece_worker.py:66` | Bucket, per job |
| `PISOT_PIECE_QUEUE_BURST_SEC` | table burst window `piece_worker.py:630` | Bucket, per job |
| `PISOT_PIECE_QUEUE_LEASE_SEC` | piece lease, 60-3600 s `piece_worker.py:58` | Bucket, per job |
| `PISOT_PIECE_QUEUE_SPILL_BYTES` | size moving piece to S3 `piece_worker.py:59` | Bucket, per job |
| `PISOT_PIECE_QUEUE_PROACTIVE_SPLIT` | split before timeout `piece_worker.py:62` | Bucket, per job |
| `PISOT_PIECE_QUEUE_TABLE_UNITS` | assumed table capacity `piece_worker.py:64` | Bucket, per job |
| `PISOT_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC` | table re-read pace `piece_worker.py:65` | Bucket, per job |

- **Split settings and identity:** in piece-queue mode, split depth, split bias and `E2` chunking are part of a cell's identity (`piece_worker.py:220`). Nodes that disagree cannot share a cell, so a mixed value stops sharing rather than changing a result.
- **Why these are tuning:** a split cuts a piece into parts that cover the same tree. That is a property of the split code, which parity runs test. The setting itself does not choose what is excluded.
- **`PISOT_SUB_TIMEOUT`, unsure:** a timeout leads to a split and a resume, and the timeout doubles each round, up to 16 times the base (`worker.py:2005`). Cells that fail three times are dropped and the job ends "not finished" (exit `79`, `run.sh:986`), which is not a wrong answer. A proof job may set its own value, because `sub_timeout` is not in the fixed list at `jobs.py:339`. Whether a timeout can ever change a row needs a reviewer.
- **Piece-queue names:** the node reads the test name first, then the proof name (`_get`, `piece_worker.py:98`), so the `PISOT_TEST_PIECE_QUEUE_*` form replaces each of these in a test run.
- **Test overrides:** each setting in this table except `PISOT_FLOWLINE_ENABLED` and the last five has a `PISOT_TEST_*` twin with the same suffix (`run.sh:332` to `run.sh:426`).

### Claims, checkpoints and stops

All are read per `job`.

| Setting | Does | Advice |
|---|---|---|
| `PISOT_CLAIM_ORDER` | cell claim order `worker.py:1113` | Bucket, per job |
| `PISOT_LAZY_CLAIM` | claim when slot frees `worker.py:1121` | Bucket, per job |
| `PISOT_HELD_POLL_SEC` | held-cell retry interval `worker.py:1487` | Bucket, per job |
| `PISOT_HELD_FULL_SEC` | held-cell full re-read `worker.py:1488` | Bucket, per job |
| `PISOT_HELD_WAIT_SEC` | wait on held cells `worker.py:1489` | Bucket, per job (**unsure**) |
| `PISOT_CKPT_SYNC` | portable checkpoint upload `worker.py:1031` | Bucket, per job (**unsure**) |
| `PISOT_CKPT_SYNC_SEC` | checkpoint upload interval `worker.py:1030` | Bucket, per job |
| `PISOT_RECERTIFY_PROCS` | recertify processes `worker.py:1244` | Bucket, per job |
| `PISOT_DRAIN_SECONDS` | save wait on stop `worker.py:835` | Bucket, per job |
| `PISOT_PATIENT_DRAIN_SECONDS` | same, planned stop `worker.py:840` | Bucket, per job |

- **`PISOT_HELD_WAIT_SEC`, unsure:** every job sets it to `60` (`jobs.py:677`), so the `node.env` value only reaches nodes without `PISOT_JOBS`. A bucket value would have to win over the job's value to matter.
- **`PISOT_CKPT_SYNC`, unsure:** a new claimant resumes a cell from the furthest uploaded copy. That is resume machinery, not a choice of what is searched, but its correctness rests on the checkpoint code.
- **Drain times:** too short, and a stop loses work since the last checkpoint; cost only.

### Dashboard and logs

All are read per `job`. They change what the dashboard shows, never a result.

| Setting | Does | Advice |
|---|---|---|
| `PISOT_STATUS_INTERVAL` | live numbers interval `watch_status.py:2183` | Bucket, per job |
| `PISOT_HISTORY_SEC` | history sample interval `watch_status.py:2199` | Bucket, per job |
| `PISOT_NOTIFY_SEC` | notice interval `watch_status.py:2202` | Bucket, per job |
| `PISOT_ACTIVE_STALE_SEC` | silent worker is stale `watch_status.py:160` | Bucket, per job |
| `PISOT_QUEUE_DONE_SEC` | queue-done check interval `watch_status.py:170` | Bucket, per job |
| `PISOT_SHADOW_LEDGER` | `0` stops timing log `worker.py:1135` | Bucket, per job |
| `PISOT_SHADOW_EGRESS` | `0` stops log upload `watch_status.py:2292` | Bucket, per job |
| `PISOT_SHADOW_EGRESS_INTERVAL` | log upload interval `watch_status.py:2231` | Bucket, per job |
| `PISOT_SHADOW_EGRESS_MAX_BYTES` | bytes per upload `watch_status.py:2236` | Bucket, per job |
| `PISOT_SERVICE_BUDGET_USD` | dashboard budget bar `watch_status.py:2499` | Bucket, per job |

- **Shadow ledger:** an event and timing log, merged by `analysis/shadow_aggregate.py`. It is not one of the two proof ledger stores (`GROUND-TRUTH` in `AGENTS.md`).

### Job loop, boot and set-up

All are read at `boot` unless marked. A bucket value could reach them only through a new path.

| Setting | Does | Advice |
|---|---|---|
| `PISOT_JOBS_POLL_SEC` | job-list poll interval `job_loop.py:1195` | Bucket, boot |
| `PISOT_JOBS_CRASH_WAIT_SEC` | wait after crashed job `job_loop.py:1196` | Bucket, boot |
| `PISOT_JOBS_UPDATE_SEC` | code update interval `job_loop.py:1197` | Bucket, boot |
| `PISOT_JOBS_COPY_STOP_SEC` | result copy time at stop `job_loop.py:1198` | Bucket, boot |
| `PISOT_JOBS_SNAPSHOT_UNIT_SEC` | snapshot timing unit `job_loop.py:1199` | Bucket, boot |
| `PISOT_JOBS_READERS` | parallel job-list readers `jobs.py:710` | Bucket, boot |
| `PISOT_JOBS_CACHE_DIR` | job-list cache folder `jobs.py:716` | Bucket, boot (**unsure**) |
| `PISOT_PROGRAM_SYNC_SEC` | program output sync `program_job.py:670` | Bucket, job (**unsure**) |
| `PISOT_POST` | power-on self-test mode `run.sh:576` | Bucket, boot (**unsure**) |
| `PISOT_POST_T_MAX` | self-test last line `run.sh:537` | Bucket, boot (**unsure**) |
| `PISOT_STARTUP_BENCH` | 10 s core benchmark `run.sh:797` | Keep in `node.env` |
| `PISOT_UP_PUSH` | "up" phone message `run.sh:509` | Keep in `node.env` |
| `PISOT_UP_MARKER` | `0` stops S3 "up" marker `run.sh:492` | Keep in `node.env` |
| `PISOT_STRAY_GUARD` | guard against hand-started copy `run.sh:875`, `update.sh:103` | Bucket, job |
| `PISOT_PIN_KEEP` | pinned checkouts kept `job_code.sh:14` | Bucket, job |
| `PISOT_PIN_FETCH_WAIT` | pin fetch retry wait `job_code.sh:64` | Bucket, job |
| `PISOT_APT_TRY_SEC` | one package-install try `bootstrap.sh:17` | Keep in `node.env` |
| `PISOT_APT_TOTAL_SEC` | all package-install tries `bootstrap.sh:17` | Keep in `node.env` |
| `PISOT_CLOUD_INIT_ONCE` | cloud-init only once `cloud_init_once.sh:39` | Keep in `node.env` |

- **Boot-only keys:** `PISOT_STARTUP_BENCH`, `PISOT_UP_PUSH`, `PISOT_UP_MARKER` and the `bootstrap.sh` and `cloud_init_once.sh` keys run before the node has read S3. A live value could never reach them (`live_settings.py:84`).
- **Jobs override two:** every job sets `PISOT_POST=off` and `PISOT_STARTUP_BENCH=0` (`jobs.py:639`, `jobs.py:675`).
- **`PISOT_POST`, unsure:** the self-test does not change what is searched. It is a safety gate: a node that fails it does no work (`run.sh:828`). Turning it off removes a check, so a reviewer may prefer group 3.
- **`PISOT_JOBS_CACHE_DIR` and `PISOT_PROGRAM_SYNC_SEC`, unsure:** a folder path and a program-job timer. Neither was traced further than the line cited.

### Money and power-off

Read at `job` unless marked. These decide what a node spends and when it stops billing.

| Setting | Does | Advice |
|---|---|---|
| `PISOT_HOURLY_USD` | price for budget guard `run.sh:609` | Keep in `node.env` |
| `PISOT_POWEROFF_WHEN_DONE` | power off when done `run.sh:944` | Bucket, job |
| `PISOT_POWEROFF_WHEN_IDLE` | power off when idle `run.sh:975`, `job_loop.py:799` | Bucket, job |
| `PISOT_CLOUD_STOP` | cloud stop before power-off `run.sh:678` | Bucket, job |
| `PISOT_CLOUD_STOP_HOW` | stop, or delete `cloud_stop.py:106` | Keep out (**unsure**) |
| `PISOT_RESTORE_SPEND` | flex: restore past spend `run.sh:89` | Keep in `node.env` |
| `PISOT_RESTORE_WAIT_SEC` | restore try time `run.sh:90` | Keep in `node.env` |
| `PISOT_RESTORE_RETRY_SEC` | restore retry wait `run.sh:90` | Keep in `node.env` |

- **`PISOT_HOURLY_USD`:** a wrong low price lets the budget guard overspend. It is written by `deploy.sh` from the machine's real price, so it should stay with the machine.
- **`PISOT_CLOUD_STOP_HOW`, unsure:** `delete-with-disk` deletes the boot disk. It describes the machine, as `deploy.sh` writes it, so it sits between tuning and identity. Recommend never moving it.
- **Power-off switches:** every job sets both to `0` for its own `run.sh` (`jobs.py:640`); the job loop reads the node's own value (`job_loop.py:799`).

## 3. Proof path

These settings can change what is searched, excluded, counted, certified or accepted.

> [!CAUTION]
> This group is a judgment about what the search excludes and counts. **It must be reviewed by `math-fable` or ASTRA** (`MATH-ROLE` in `AGENTS.md`). The author of this page did not review it independently.

| Setting | Does | Advice |
|---|---|---|
| `PISOT_MODE` | proof or test namespace `run.sh:107`, `run.sh:219` | Job decides; keep out |
| `PISOT_T_MIN` | lowest trace line `run.sh:427` | Job decides; keep out |
| `PISOT_T_MAX` | highest trace line `run.sh:427` | Job decides; keep out |
| `PISOT_CAPS_MODE` | `L` caps table `run.sh:427`, `worker.py:969` | Job decides; keep out |
| `PISOT_EXCLUSIONS` | extra cells skipped `worker.py:1034`, `worker.py:1069` | Keep out; close gap |
| `PISOT_QCACHE_REUSE` | A1/B0 cache replay `qcache_reuse.py:27` | `node.env`; never per job |
| `PISOT_ONLY_CELLS` | claim only these cells `run.sh:458` | Job decides; keep out |
| `PISOT_SHARD` | cell slice, no queue `run.sh:454` | Job decides; keep out |
| `PISOT_REF` | base code branch `update.sh:26` | Keep out (**unsure**) |
| `PISOT_AUTO_UPDATE` | update code `update.sh:49` | Keep out |
| `PISOT_ALLOW_ARM_PROOF` | proof on non-x86 `run.sh:123` | Keep out |
| `PISOT_ASTRA_WALK` | proof survivor walk `run.sh:298` | Keep out; drain first |
| `PISOT_ASTRA_CAP` | walk cap, default 2000 `pisot_solver.py:172` | Bucket, proof path (**unsure**) |
| `PISOT_INLINE_LLL_NODES` | inline check budget `q_search.py:333` | Bucket, proof path, per job |
| `PISOT_RECERTIFY` | `0` stops re-checks `worker.py:1238` | Bucket, proof path (**unsure**) |
| `PISOT_PIECE_QUEUE` | cells from shared pieces `run.sh:286`, `piece_worker.py:177` | Bucket, proof path (**unsure**) |

All are read per `job`, except `PISOT_REF` and `PISOT_AUTO_UPDATE`. Those two are read at `boot` and again at each update check by the job loop (`job_loop.py:1043`). Each needs a restart when edited in `node.env`.

### What each one touches, and what refuses a mismatch

For each setting: the proof-path rule in `AGENTS.md` it touches, and whether the node refuses a bad value today.

- **`PISOT_MODE`:**
  - **Rule:** `PROOF-PATH`; it decides whether rows can count.
  - **Refusal:** an unknown value stops the node (`run.sh:219`). A node with `PISOT_JOBS` is forced to `proof` before the job loop (`run.sh:108`), and each job sets its own (`jobs.py:681`, `jobs.py:690`). The worker's `--test-run` keeps test output out of proof state (`run.sh:431`).
- **`PISOT_T_MIN`, `PISOT_T_MAX`:**
  - **Rule:** `PROOF-PATH` (the range).
  - **Refusal:** replaced by every job (`jobs.py:673`). A node without `PISOT_JOBS` takes any value. The range goes into the node's "done" mark (`run.sh:222`), so a new range is not mistaken for a finished one.
- **`PISOT_CAPS_MODE`:**
  - **Rule:** `CAPS-EXCLUSIONS` (`CLAIMED`).
  - **Refusal:** a proof job must use `certified` (`jobs.py:339`). A node without `PISOT_JOBS` accepts all five modes, including `large`, which `worker.py:18` calls "unverified". The caps in force are hashed into every row as `caps_version` (`row_origin.py:70`).
- **`PISOT_EXCLUSIONS`:**
  - **Rule:** `CAPS-EXCLUSIONS`.
  - **What it does:** a JSON file of cell keys (`reconcile.py:68`), re-read while the node runs. The worker skips those cells with the label `capped` (`worker.py:1069`) and writes no row for them.
  - **Refusal:** **none.** It is accepted in proof mode with `certified` or `claimed` caps. It passes into proof jobs, because `REPLACED` does not include it (`jobs.py:630`). It is not recorded in rows (`row_origin.py:86`).
  - **Cannot certify a row:** the certifier builds its own cell list and does not read this file (`cluster/certify_rows.py:109-110`, `cluster/certify_rows.py:183-184`). A skipped cell has no row, so the row stays uncertified.
  - **Can end a proof job early:** the worker skips the cells (`worker.py:1034`) and can then exit `0` with cells unsearched. `run.sh` logs "job finished" and may announce "FLEET DONE" (`cluster/node/run.sh:929-942`), and the job list marks the job `done` (`cluster/node/job_loop.py:990-999`). The cells stay pending in the queue, so the mark is wrong. Resolved by `math-fable` review (checked at `d6b4e425`).
  - **Also read by the watcher:** `watch_status.py:152` reads it with no proof-mode guard. The worker's read (`worker.py:1034`) is guarded by caps mode and trace line.
- **`PISOT_QCACHE_REUSE`:**
  - **Rule:** `ENUM-CUTS`. This is twin-pair (A1B0 cache, review A17, PR `#938`).
  - **Where it lives:** it stays in `node.env` (matches rule `PROOF-KEYS-LOCAL` in PR `#1022`). Change it per queue or per row, **never per job**: a change in the middle of a row gives rows with mixed stamps, and such a row cannot certify at `t >= 14`. The certifier checks that reuse agrees across a row, not that it is off (`cluster/certify_rows.py:269-277`).
  - **Refusal:** on by default. Its value is written into every row (`worker.py:345`). With it off, the worker checks every cell already done and stops if one was built with reuse on (`worker.py:566`). It is part of the piece-queue cell identity (`piece_worker.py:239`). Test runs refuse nodes that disagree (`worker.py:640`). It passes into proof jobs from `node.env`.
- **`PISOT_ONLY_CELLS`:**
  - **Rule:** `PROOF-PATH`, narrowly. It changes what this node claims, not what the proof excludes. Other cells stay pending (`run.sh:455`).
  - **Refusal:** bad characters stop the node (`run.sh:459`). It gets its own "done" mark (`run.sh:230`), and "fleet done" is never announced with it (`run.sh:938`).
- **`PISOT_SHARD`:**
  - **Rule:** `PROOF-PATH` (which cells this node does, with no queue).
  - **Refusal:** replaced by every job. Ignored when `PISOT_S3_QUEUE` is set (`run.sh:453`).
- **`PISOT_REF`, `PISOT_AUTO_UPDATE`:**
  - **Rule:** which code runs, and so every cut. [LIVE_SETTINGS.md](LIVE_SETTINGS.md) keeps them out because a bucket write would run code on every node.
  - **Unsure:** pinned jobs run their own commit (`job_code.sh`; every job is pinned). `PISOT_REF` still moves the base checkout that runs `run.sh` and the job loop. How much of a pinned job runs from the base checkout was not traced.
- **`PISOT_ALLOW_ARM_PROOF`:**
  - **Rule:** `ENUM-CUTS`. `enum_q`'s `long double` bounds differ on Arm.
  - **Refusal:** proof work on non-x86 stops unless this is `1` (`run.sh:123`). The check runs again for each job. It is a fact about the hardware, so it should stay with the machine.
- **`PISOT_ASTRA_WALK`:**
  - **Rule:** `VERIFIERS` (deadlift).
  - **Refusal:** proof work defaults to `fast` (`run.sh:298`). Test runs refuse it (`walk_selection.py:97`). It is kept out of the live list on purpose (`live_settings.py:71`): switching needs the queue drained first ([ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md)). Each survivor records its own walk (`row_origin.py:82`).
- **`PISOT_ASTRA_CAP`:**
  - **Rule:** `VERIFIERS`.
  - **What it does:** caps the inline walk per survivor. The cap is written into each walk record (`walk_selection.py:360`).
  - **Refusal:** none; it passes into proof jobs.
  - **Unsure:** a change should only move survivors between "decided inline" and `BUDGET_EXCEEDED`, never decide one wrongly. A reviewer should confirm.
- **`PISOT_INLINE_LLL_NODES`:**
  - **Rule:** `VERIFIERS`.
  - **What it does:** survivors over this budget are stored `BUDGET_EXCEEDED`, which means undecided (`q_search.py:330`).
  - **Refusal:** part of the piece-queue cell identity (`piece_worker.py:238`). Not checked in whole-cell mode. It passes into proof jobs.
- **`PISOT_RECERTIFY`, unsure:**
  - **Rule:** `VERIFIERS`, if anything. It could be tuning, because the row is unchanged (`worker.py:1238`); it is kept in the proof-path group until a reviewer says otherwise.
  - **What it does:** with `0`, undecided survivors are not handed to `recertify.py` in the background. The results row is unchanged either way (`worker.py:1237`). It changes how many survivors are settled, not what a row says.
- **`PISOT_PIECE_QUEUE`, unsure:**
  - **Rule:** `PROOF-PATH`, if a cell put together from pieces done by several nodes counts as a change to what is counted.
  - **Refusal:** shared proof jobs turn it on by default (`jobs.py:684`, `setdefault`, so a `node.env` value of `0` wins). Pieces must match the cell identity (`piece_worker.py:220`), and each result is bound to it (`piece_worker.py:245`).

> [!WARNING]
> **Gap for the reviewer:** a proof job cannot carry settings (`jobs.py:339`). But seven settings still reach proof jobs from each node's own `node.env`: `PISOT_EXCLUSIONS`, `PISOT_QCACHE_REUSE`, `PISOT_ASTRA_WALK`, `PISOT_ASTRA_CAP`, `PISOT_INLINE_LLL_NODES`, `PISOT_RECERTIFY` and `PISOT_PIECE_QUEUE`. So two nodes in one proof job can differ. The same is true of two non-`PISOT_` names that this inventory does not cover: `STAGE1_ASTRA` (`pisot_solver.py:322`) and `STAGE2_INLINE_LLL` (`worker.py:1180`). `ENUM_Q_*` names are dropped from proof jobs (`jobs.py:647`).

## 4. Identity and secrets

Recommendation for every row: **never in the bucket** (Drew's rule 3). These are read at `boot` or per `job`; it does not matter, because none should move.

### Names, addresses and switches

These say who the node is, where it reads and writes, and whether it works at all.

| Setting | Does | Kind |
|---|---|---|
| `PISOT_NODE_NAME` | node name `run.sh:30` | Identity |
| `PISOT_MACHINE_TYPE` | machine shape `run.sh:604` | Identity |
| `PISOT_REPO_URL` | not read on node (`deploy.sh`) | Code location |
| `PISOT_SPECULATIVE_RUN_ID` | test run name `run.sh:129` | Name |
| `PISOT_SHARD_ID` | shadow upload name `watch_status.py:2227` | Name |
| `PISOT_JOBS` | job-list address `run.sh:106` | Bucket location |
| `PISOT_S3_QUEUE` | proof queue address `run.sh:453` | Bucket location |
| `PISOT_STATUS_S3_URI` | status feed object `run.sh:594` | Bucket location |
| `PISOT_STATUS_GCS_URI` | status feed, Google `run.sh:595` | Bucket location |
| `PISOT_COST_LEDGER` | cost ledger address `run.sh:617` | Bucket location |
| `PISOT_PULSE_URL` | live-numbers relay `watch_status.py:2193` | Address |
| `PISOT_PIECES_TABLE` | piece table name `piece_store_dynamo.py:167` | Address |
| `PISOT_PIECES_REGION` | piece table region `piece_store_dynamo.py:168` | Address |
| `PISOT_POOL_TABLES` | table pool list `table_pool.py:29` | Address |
| `PISOT_BARK_SERVER` | Bark server `pisot_ntfy.py:7` | Address |
| `PISOT_BARK_REGISTRY_URI` | Bark notice log `pisot_ntfy.py:171` | Address |
| `PISOT_HOLD` | `1`: no worker `run.sh:839` | Hold switch |
| `PISOT_LIVE_SETTINGS` | `0`: ignore bucket `live_settings.py:178` | Hold switch |

- **`PISOT_S3_QUEUE`:** also proof-relevant: it decides which queue's done marks this node writes. A proof job names its own queue (`jobs.py:681`).
- **`PISOT_SPECULATIVE_RUN_ID`:** test runs only; a job sets it (`jobs.py:690`).
- **`PISOT_LIVE_SETTINGS`:** putting the switch that ignores the bucket into the bucket would defeat it.

### Secrets

These three are secrets.

| Setting | Does | Kind |
|---|---|---|
| `PISOT_NTFY_TOPIC` | ntfy topic `run.sh:55` | Secret |
| `PISOT_BARK_KEY` | Bark device key `run.sh:55` | Secret |
| `PISOT_PULSE_TOKEN` | relay token `watch_status.py:2195` | Secret |

- **Already enforced:** `config_store.py` never stores these three (`LOCAL_SECRET_KEYS`). It keeps the bucket and relay addresses in private files only (`PRIVATE_ID_KEYS`). `program_job.py:70` strips all three from a program's environment.

### Paths on the node

These are folders and files on the node's own disk.

| Setting | Does | Kind |
|---|---|---|
| `PISOT_DATA` | data folder `run.sh:28` | Path |
| `PISOT_SRC` | code folder `run.sh:27` | Path |
| `PISOT_CKPT` | protected checkpoint folder `update.sh:29` | Path |
| `PISOT_LEDGER_CACHE` | ledger record cache `ledger_store.py:12` | Path |
| `PISOT_BARK_LOG` | Bark send log `run.sh:53` | Path |
| `PISOT_RECERT_RESULTS` | recertify output `run.sh:32` | Path |
| `PISOT_SHADOW_LEDGER_PATH` | shadow log file `run.sh:36` | Path |
| `PISOT_ACTION_FEED_STATE` | action counter state `watch_status.py:758` | Path |
| `PISOT_DISK_PATH` | measured disk `watch_status.py:2380` | Path |
| `PISOT_HARNESS_CGROUP` | service cgroup `unmanaged_activity.py:94` | Path |

- **Why paths stay out:** a wrong path can point the node at the wrong checkpoints or results. `run.sh` sets most of them from `PISOT_DATA`.

## Retired

One setting is still backed up but no longer read.

- **`PISOT_IDLE_GRACE_MIN`:** no longer read. `run.sh:72` only logs that it is ignored. `config_store.py` still backs it up because old `node.env` files carry it.

## Not sorted: internal wiring

Node code reads these names, but no operator sets them. `run.sh`, the job loop or the program runner set them for a child process.

- **Set by `run.sh`, the job loop or `jobs.py`:** `PISOT_RUN_MODE`, `PISOT_JOB_ID`, `PISOT_JOB_IDLE`, `PISOT_JOB_IDLE_WHY`, `PISOT_JOB_STARTED`, `PISOT_JOB_S3_READ`, `PISOT_CLAIM_NODES`, `PISOT_BARK_SENDER`, `PISOT_AWS_LIB_DIR`.
- **Test values copied in by `run.sh`:** `PISOT_WALK_ENGINE` (from `PISOT_TEST_WALK`), `PISOT_CRASH_AFTER_SEC` and `PISOT_FAIL_CELL`. `run.sh:110` and `run.sh:112` clear any copy in `node.env`.
- **Program jobs:** `PISOT_BUNDLE`, `PISOT_CODE`, `PISOT_OUT`, `PISOT_RUN_DIR`, `PISOT_RUN_ID`, `PISOT_PYLIB`, `PISOT_ITEM_ID`, `PISOT_ITEM_ATTEMPT`, `PISOT_RESUME`. `PISOT_RELAY_TOKEN` is only stripped from a program's environment (`program_job.py:70`).
- **Unit-test hooks:** `PISOT_PROC_ROOT`, `PISOT_STRAY_POLL`, `PISOT_DMI_DIR`, `PISOT_CLOUD_DIR`, `PISOT_NODE_ENV_FILE`, `PISOT_LEDGER_STORE_ENV`, `PISOT_AWS_BIN`.
- **Ops or laptop only:** `PISOT_FLEX_DAY_USD`, `PISOT_FLEX_TOTAL_USD`, `PISOT_FLEX_MAX_NODES`, `PISOT_FLEX_MAX_BIG`, `PISOT_FLEX_BIG_VCPUS`, `PISOT_FLEX_AUTO_START`, `PISOT_FLEX_LOCK`, `PISOT_GCP_BILLING_TABLE`, `PISOT_GCP_PROJECT`, `PISOT_OCI_TENANCY`, `PISOT_OCI_PROFILE`, `PISOT_OPS_DIR`, `PISOT_CLUSTERS_DIR`, `PISOT_TAKES_JOBS`.
- **Not settings:** `PISOT_FOUND` is a word in a printed summary (`pisot_solver.py:1047`). `PISOT_RUST_HOME` and `PISOT_RECHECK_STAGE_DIR` belong to analysis runners.

The "ops or laptop only" and "unit-test hooks" lists were sorted from where each name is read. They were not traced line by line.

## Where code and docs disagree

The code and its docs disagree in five places. This page follows the code.

1. **`PISOT_SHARE_LONG_SEC` "off by default":** `node.env.example` says so. But shared proof jobs set `PISOT_FLOWLINE_ENABLED=1` (`jobs.py:683`), and `run.sh:281` then sets sharing to `5` s. So a shared proof job shares long pieces by default.
2. **`PISOT_POST` default:** the comment at `run.sh:521` says the self-test is `fast` for proof nodes. The code defaults to `off` (`run.sh:576`). `node.env.example` agrees with the code.
3. **`PISOT_REPO_URL`:** `node.env.example` lists it as a node setting, but no code on the node reads it. Only `cluster/ops/deploy.sh` uses it, when it first clones the code. Changing it in `node.env` does nothing.
4. **`PISOT_EXCLUSIONS` in proof mode:** `row_origin.py:86` says it "only says which cells a run leaves to others". In proof mode the worker skips those cells under the same label as a real cap (`worker.py:1069`). See the warning in group 3.
5. **`PISOT_EXCLUSIONS` in `CUTS_AUDIT.md`:** `docs/CUTS_AUDIT.md:117` says it "filters cells only during test runs". The code applies it in proof mode too (`worker.py:1034`). Listed only; that file is not changed here.

## How this was made

The list came from the code, not from the example files.

- **Source:** every `PISOT_` name in non-test files under `cluster/` (except `cluster/ops/`, `cluster/orchestrator/` and `cluster/relay/`) and under `muse-resume/` and `analysis/`, at `origin/main` `d6b4e425`. That gave 165 names. Five more piece-queue names are built from a prefix (`piece_worker.py:55`) and were added by hand.
- **Cross-checks:** `cluster/ops/config_store.py` key lists, `cluster/node/node.env.example` and `cluster/ops/clusters/oci-prod.env.example`.
- **Why more than 70:** the estimate counted the keys in `node.env.example`. The node's code also reads piece-queue, dashboard, job-loop and set-up names that the example file does not list.
- **Not checked:** the `PISOT_TEST_*` names (except which live key each replaces), non-`PISOT_` names beyond the two in the warning, and the ops, orchestrator and relay code.
