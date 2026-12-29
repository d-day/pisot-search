# State machines and concurrency audit

This document catalogues every explicit and implicit state machine in `pisot-search`, including its states, invariants, and transition tables.\
It also records confirmed invalid states and transitions reachable through retries, crashes, or concurrency, grouped into prioritized issues and tracked against regression tests.

## How to read this document

Each subsystem lists its state machines in plain English, followed by a compact transition table and exact code locations.\
Confirmed bugs are grouped into seven prioritized issues near the end and updated as fixes and regression tests land.

- **Scope:** operational and distributed state machines in `cluster/` and `muse-resume/pipeline/`.
- **Excluded:** mathematical pruning cuts, `enum_q.c` bounds, and certificate math rules (`PROOF-PATH`).
- **Table format:** transition tables show `From`, `Event`, and `To`; guards and side effects sit in bullets below.

---

## 1. Orchestrator, leases, and node watchdog

The orchestrator watches cloud nodes, restarts preempted workers, and publishes shared status feeds.\
An S3 conditional-write lease decides which orchestrator host is active.

### 1.1 Active and standby S3 lease

This machine ensures at most one orchestrator host writes shared status feeds or restarts cloud machines.\
State lives in `leases/orchestrator.json` on S3 (`cluster/orchestrator/lease.py`) and in memory on `Lease` and `Watchdog` (`cluster/orchestrator/watchdog.py`).

- **States:** `DISABLED_ACTIVE`, `FORCED_STANDBY`, `STANDBY`, `ACTIVE_FENCED`, `ACTIVE_EXPIRED`, `STOPPED`.
- **Invariant 1:** at most one host holds `ACTIVE_FENCED` at any time.
- **Invariant 2:** never activate without S3 conditional write support (`IfNoneMatch` and `IfMatch`).
- **Invariant 3:** every shared S3 write and cloud power action requires `is_fenced_ok() == True`.
- **Invariant 4:** graceful stop releases the lease with `expires_ts = 0` via `IfMatch`.

| From | Event | To |
| --- | --- | --- |
| `init` | `standby` or no cond-write | `FORCED_STANDBY` |
| `init` | lease enabled | `STANDBY` |
| `STANDBY` | acquire `IfNoneMatch` ok | `ACTIVE_FENCED` |
| `STANDBY` | takeover expired `IfMatch` ok | `ACTIVE_FENCED` |
| `ACTIVE_FENCED` | renew `IfMatch` ok | `ACTIVE_FENCED` |
| `ACTIVE_FENCED` | 412 or error | `STANDBY` |
| `ACTIVE_FENCED` | margin or clock jump | `ACTIVE_EXPIRED` |
| `ACTIVE_EXPIRED` | refresh succeeds | `ACTIVE_FENCED` |
| `ACTIVE_FENCED` | stop signal | `STOPPED` |

- **Guards (`lease.py`):** takeover requires `ours or now > expires_ts + 15`; fencing fails if monotonic or wall margin expires or `|wall_dt - mono_dt| > 30 s`.
- **Side effects (`watchdog.py`):** active host runs `round()`, publishes `status_orchestrator.json` and `status_fleet.json`, and releases lease on exit.

### 1.2 Watchdog node recovery and availability

Each round checks every cluster's cloud state, status feed, and parked marker before deciding whether to start a stopped node.\
In-memory counters live in `Watchdog.fails`, `Watchdog.alerted`, and `Watchdog.unstaffed` (`cluster/orchestrator/watchdog.py`).

- **Node recovery states:** `CONFIG_ERROR`, `ACTIVE_RUNNING`, `STOPPED_WATCH`, `STOPPED_PARKED`, `STOPPED_UNREADABLE`, `STOPPED_TERMINAL`, `STOPPED_GUARD`, `STOPPED_FAILING`, `STARTED_PENDING`.
- **Availability projection:** `PENDING`, `STOPPING`, `RUNNING_BUSY`, `RUNNING_GRACE`, `RUNNING_IDLE`, `RUNNING_SILENT`, `BUDGET_CAP`, `PARKED`, `STOPPED_WAKEABLE`, `STOPPED_MANUAL`, `UNKNOWN`.
- **Unstaffed tracker states:** `ABSENT`, `UNSEEN`, `STAFFED`, `WAITING`, `ALERTED`.
- **Invariant 1:** never start a node that is parked, unreadable, at `>= 95%` budget, finished, or holding a snapshot volume (`rc == 3`).
- **Invariant 2:** each alert key fires once until the condition clears, then re-arms.

| From | Event | To |
| --- | --- | --- |
| `any` | `cluster_info` missing | `CONFIG_ERROR` |
| `any` | state `running` or `pending` | `ACTIVE_RUNNING` |
| `stopped` | parked or terminal verdict | `STOPPED_PARKED` |
| `stopped` | marker or feed unreadable | `STOPPED_UNREADABLE` |
| `stopped` | `node_start` returns `3` | `STOPPED_GUARD` |
| `stopped` | `node_start` returns `0` | `STARTED_PENDING` |
| `stopped` | `node_start` fails | `STOPPED_FAILING` |
| `STAFFED` | no eligible awake node | `WAITING` |
| `WAITING` | threshold elapsed | `ALERTED` |

- **Guards (`watchdog.py`):** OCI off-guest check runs only when `stop_off_guests` is enabled and `provider == 'oci'`.
- **Side effects (`watchdog.py`):** `STARTED_PENDING` resets `fails[name] = 0`; `STOPPED_FAILING` alerts after `FAILS_BEFORE_ALERT = 3`.

### 1.3 Orchestrator CPU idle-rule risk and keepalive

The orchestrator records 1-minute CPU averages in `~/.cache/pisot/cpu_minutes.jsonl` to warn before Oracle's 7-day Always Free idle limit.\
`cluster/orchestrator/keepalive.py` provides a one-shot Oracle Monitoring check writing `~/.cache/pisot/keepalive.json`.

- **CPU risk states:** `None` (`< 90%` 24 h coverage), `ok`, `watch`, `low`, `idle`.
- **Keepalive verdicts:** `no_data` (exit `5`), `short` (exit `0`), `enough` (exit `0`).
- **Invariant:** only minutes with `>= 45` one-second readings enter `cpu_minutes.jsonl`, and compaction uses atomic `.tmp` replacement.

| From | Event | To |
| --- | --- | --- |
| `None` | 24 h coverage reached | `ok` |
| `ok` | share over drops | `watch` |
| `watch` | 24 h p95 `< 20%` | `low` |
| `low` | 7 d verdict below | `idle` |
| `any` | CPU recovers | `ok` |

- **Side effects (`watchdog.py`):** `check_cpu_risk()` clears stale `('cpu-risk', level)` alerts whenever `risk` changes.

---

## 2. DynamoDB capacity scaling and Cloudflare relay

Worker nodes pulse telemetry through a Cloudflare Durable Object (`cluster/relay/src/index.js`).\
Capacity rises via `cluster/relay/src/autoraise.js` and `cluster/orchestrator/ddb_escalate.py`, and lowers via `cluster/orchestrator/ddb_idle_watchdog.py`.

### 2.1 DynamoDB capacity escalation and idle lowering

The table `pisot-pieces` scales symmetrically across `[25, 100, 200, 300, 400, 500]` RCU and WCU.\
Raising and lowering are split between the relay or dashboard updater and a 10-minute EventBridge AWS Lambda.

- **Table states:** `ACTIVE(cap)`, `UPDATING`, `PAY_PER_REQUEST`, `DECREASE_COOLDOWN`.
- **Auto-raise states:** `off`, `no_nodes`, `inflight`, `backoff`, `settling`, `adopting`, `below`, `at_max`, `raise`.
- **Invariant 1:** escalation strictly raises live table capacity and never exceeds `500`.
- **Invariant 2:** idle lowering respects AWS's 4 decreases per UTC day plus 1-hour cooldown and never undoes a recent raise.
- **Invariant 3:** auto-raise waits for `SETTLE_MS` (`45 s`) and fleet adoption (`REMEMBER_MS`, `120 s`) before raising again.

| From | Event | To |
| --- | --- | --- |
| `below` | demand or paced high | `inflight` |
| `inflight` | updater returns `200` | `settling` |
| `inflight` | updater fails | `backoff` |
| `settling` | `45 s` elapsed | `adopting` |
| `adopting` | all nodes report cap | `below` |
| `backoff` | `30 s` elapsed | `below` |
| `ACTIVE(>25)` | `20 m` idle tick | `UPDATING` |
| `UPDATING` | DynamoDB finishes | `ACTIVE(25)` |

- **Guards (`autoraise.js`, `ddb_escalate.py`, `ddb_idle_watchdog.py`):** `pickRung` picks the smallest rung `>= demand / util`; idle lowering skips when `TableStatus != 'ACTIVE'`, CloudWatch max `> 5.0`, or within cooldown.
- **Side effects:** `ddb_idle_watchdog.py` publishes `status_ddb.json` to S3 after each tick.

### 2.2 Relay WebSocket sessions and stats flush

The single Durable Object (`fleet`) fans out 1 Hz node pulses to read-only dashboard viewers and flushes per-day counters to DO storage.\
Attachments (`{role, feed}`) survive WebSocket hibernation while in-memory maps do not.

- **Feed states:** `DISCONNECTED`, `CONNECTED`.
- **Stats states:** `ACCUMULATING` (`< 60 s`), `FLUSHING`.
- **Invariant:** viewers are read-only and capped at `MAX_VIEWERS` (`100`); `pulse.feed` always equals the authenticated feed.

| From | Event | To |
| --- | --- | --- |
| `DISCONNECTED` | node connects | `CONNECTED` |
| `CONNECTED` | newer feed connects | `CONNECTED` |
| `ACCUMULATING` | `60 s` or `/stats` | `FLUSHING` |
| `FLUSHING` | `storage.put` completes | `ACCUMULATING` |

- **Side effects (`cluster/relay/src/index.js`):** reconnect closes the prior socket with code `4000`; `flush()` merges deltas into `stats:YYYY-MM-DD`.

---

## 3. Cluster job queue, job loop, and node runner

Nodes with `PISOT_JOBS` set pull work from an S3 job directory via `cluster/node/job_loop.py` and run each job inside `cluster/node/run.sh`.\
Operators queue, stop, release, and wake nodes with `cluster/ops/job.py` and `cluster/ops/wake.py`.

### 3.1 Cluster job spec and exclusive ownership

Shared S3 specs live under `<PISOT_JOBS>/spec/<id>.json` and exclusive claims live under `claims/<id>.json` (`cluster/jobs.py`).\
Node heartbeats live under `nodes/<node>.json` and data location hints under `where/<id>@<node>.json`.

- **Spec states:** `absent`, `on(started_ts)`, `stopped(started_ts)`, `done`, `bad`.
- **Exclusive claim states (`shared = False`):** `unowned`, `owned(node)`.
- **Invariant 1:** `done` is terminal and `FIXED` fields never change after creation.
- **Invariant 2:** `store.finish(id, started_ts)` only transitions `on -> done` when `started_ts` matches.
- **Invariant 3:** at most one node executes an exclusive (`shared = False`) job at a time.

| From | Event | To |
| --- | --- | --- |
| `absent` | `job.py start` | `on(now)` |
| `on(T1)` | `job.py start --retry` | `on(T2)` |
| `on(T1)` | `job.py stop` | `stopped(T1)` |
| `stopped(T1)` | `job.py start` | `on(T2)` |
| `on(T1)` | `job_loop.mark_done` | `done` |
| `unowned` | `store.claim` `IfNoneMatch` | `owned(node)` |
| `owned(node)` | `job.py release` | `unowned` |

- **Guards (`cluster/jobs.py`, `cluster/ops/job.py`):** spec updates use `IfMatch=etag`; proof jobs reject test settings.
- **Side effects:** bumping `started_ts` resets per-node `given_up` and per-job spend windows.

### 3.2 Node job loop scheduler

`cluster/node/job_loop.py` supervises one child `run.sh` process at a time, switching jobs on priority changes or idling to poweroff.\
Per-node history persists in `$DATA/jobs_*.json`.

- **Loop states:** `no_child`, `idle_poweroff`, `idle_hold`, `running_job(J)`, `leaving_child`, `stopping`, `restarting`, `exited(0|75|2)`.
- **Per-job states:** `eligible`, `backoff`, `held`, `disk_skipped`, `post_skipped`, `given_up`.
- **Invariant 1:** at most one `run.sh` child runs at once.
- **Invariant 2:** transient S3 read failures never stop a running job.
- **Invariant 3:** `copy_results()` completes before `mark_done()`.

| From | Event | To |
| --- | --- | --- |
| `no_child` | `best()` + code updated | `restarting` |
| `no_child` | `best()` eligible | `running_job(J)` |
| `no_child` | no eligible job | `idle_poweroff` |
| `idle_poweroff` | eligible job appears | `leaving_child` |
| `running_job(J)` | `reason_to_leave()` | `leaving_child` |
| `running_job(J)` | child exits `0` | `no_child` |
| `running_job(J)` | child exits `2`, `78`, `79` | `no_child` |
| `running_job(J)` | child exits `76` or `77` | `no_child` |
| `any` | stop signal | `stopping` |
| `stopping` | child exits | `exited(75)` |

- **Side effects (`job_loop.py`):** exits `2`, `78`, `79`, or `3` crashes call `give_up(J)`; exit `76` sets `stay_until` and `held[J]`; exit `0` calls `mark_done(J)`.

### 3.3 Node runner, wind-down, program job, and self-update

`cluster/node/run.sh` validates config, runs optional self-test, starts sidecars, guards against strays, and runs the worker.\
`cluster/node/wind_down.py` delays poweroff during the idle grace period, `program_job.py` runs custom commands, `foreign_watch.py` observes external units, and `update.sh` performs detached git updates.

- **Runner states:** `validate`, `self_test`, `exec_job_loop`, `sidecars_up`, `hold_loop`, `job_idle`, `stray_guard`, `worker_running`, `draining`, `grace_period`, `powering_off`.
- **Wind-down states:** `check_gate`, `staying_paused`, `counting_down`, `EXIT_GRACE_OVER(0)`, `EXIT_BUDGET_CAP(3)`, `interrupted`.
- **Program job states:** `validate`, `prepare`, `pin_commit_s3`, `single_running`, `list_running`, `halting`, `final_upload`, `exit(0|1|2|75|78)`.
- **Foreign watch states:** `validate`, `waiting`, `running`, `between`, `ended(0)`, `never(0)`, `stopped(75)`, `refused(2)`.
- **Update states:** `check_enabled`, `skip_once`, `fetch`, `up_to_date`, `held`, `checked_out`, `build_enum_q`, `updated`, `rolled_back`.
- **Invariant 1:** speculative jobs never touch proof queues, checkpoints, or ledgers.
- **Invariant 2:** `$JOB_DONE` is written only on exit `0` and never on `75`, `76`, `78`, `79`, or crashes.
- **Invariant 3:** budget cap (`budget_hit`) cuts short grace periods and powers off immediately.

| From | Event | To |
| --- | --- | --- |
| `validate` | invalid config | `exit(2)` |
| `sidecars_up` | `ALREADY_DONE == 1` | `grace_period` |
| `stray_guard` | stray found (job) | `exit(77)` |
| `worker_running` | `TERM`, `INT`, `USR1` | `draining` |
| `worker_running` | exit `0` | `grace_period` |
| `worker_running` | exit `75` + `budget_hit` | `powering_off` |
| `worker_running` | exit `75` (drain) | `exit(75)` |
| `counting_down` | `stay_up` appears | `staying_paused` |
| `counting_down` | `budget_hit` appears | `EXIT_BUDGET_CAP(3)` |
| `checked_out` | `build_linux.sh` fails | `rolled_back` |

- **Supporting sidecars:** `cluster/node/node_watch.py` (`armed -> warned` for spot; `normal <-> alerted` for disk hysteresis) and `cluster/node/cloud_stop.py` (`oci_imds -> oci_auth -> oci_softstop`).
- **Wake placement (`cluster/ops/wake.py`):** `judge()` classifies each cluster as `skip`, `up`, or `start`, then `plan()` enforces `WAKE_MAX` and the `$200` `FLEET_HARD` cap.

---

## 4. S3 cell queue, worker, checkpoints, and watcher

Proof runs and cell-level test runs coordinate through `cluster/s3_queue.py`, `cluster/ckpt_sync.py`, and `muse-resume/pipeline/worker.py`.\
Telemetry and shadow ledgers publish through `muse-resume/pipeline/watch_status.py`.

### 4.1 S3 cell queue and lease heartbeat

Each cell has at most one `claims/<cell>.json` object and one terminal `done/<cell>.json` object (`cluster/s3_queue.py`).\
A background daemon thread renews owned leases every `min(300, lease_ttl / 3)` seconds.

- **States:** `UNCLAIMED`, `OWNED_FRESH`, `OWNED_RETRYING`, `LEASE_LOST`, `LEASED_OTHER`, `EXPIRED_RELEASED`, `DONE`.
- **Invariant 1:** two nodes cannot both win the same claim or stale takeover (`IfNoneMatch` and `IfMatch`).
- **Invariant 2:** `mark_done` never drops ownership unless `done/<cell>.json` landed.
- **Invariant 3:** heartbeat stops trusting a lease after `2/3 * lease_ttl` without confirmation.

| From | Event | To |
| --- | --- | --- |
| `UNCLAIMED` | `try_claim` `IfNoneMatch` | `OWNED_FRESH` |
| `EXPIRED_RELEASED` | `try_claim` `IfMatch` | `OWNED_FRESH` |
| `OWNED_FRESH` | renew `IfMatch` ok | `OWNED_FRESH` |
| `OWNED_FRESH` | transient error `< 2/3 TTL` | `OWNED_RETRYING` |
| `OWNED_RETRYING` | timeout or mismatch | `LEASE_LOST` |
| `OWNED_FRESH` | `release()` `IfMatch` | `EXPIRED_RELEASED` |
| `OWNED_FRESH` | `mark_done()` ok | `DONE` |

- **Side effects (`s3_queue.py`):** `release()` writes `ts = 0, session = None` using `IfMatch=etag` so it never deletes a successor's claim.

### 4.2 Worker cell dispatch, checkpoints, and drain

`muse-resume/pipeline/worker.py` maintains an active window of cells, reconciles remote completions (`reconcile.py`), syncs checkpoints (`ckpt_sync.py`), and drains on signals.\
`merge_results.py` merges sharded result ledgers using `evidence.reconcile`.

- **Cell states:** `SKIPPED`, `PENDING`, `PRECLAIMED`, `HELD_ELSEWHERE`, `ACTIVE`, `DRAINING`, `QUARANTINED`, `DONE`.
- **Process states:** `INIT`, `PIECE_QUEUE`, `RUNNING`, `IDLE_HELD_WAIT`, `DRAINING_SIGNAL`, `DRAIN_ABANDONED`, `EXITED(0|2|75|76|79)`.
- **Checkpoint remote states:** `NO_REMOTE`, `ANSWERS_ONLY`, `SYNCED_COMPATIBLE`, `INCOMPATIBLE`, `CORRUPT`.
- **Invariant 1:** `B0` waits while its `A1` twin is pending, active, draining, or held elsewhere.
- **Invariant 2:** `kept` survivor evidence (`FOUND` and `UNRESOLVED`) is monotonically unioned across checkpoint pushes and pulls.
- **Invariant 3:** clean stop pushes checkpoints before releasing leases.

| From | Event | To |
| --- | --- | --- |
| `PENDING` | claim fails | `HELD_ELSEWHERE` |
| `PENDING` | claim + pull ok | `ACTIVE` |
| `ACTIVE` | `3` subtask errors | `QUARANTINED` |
| `ACTIVE` | `capped`, `done`, `lease_lost` | `DRAINING` |
| `DRAINING` | in-flight empties | `PENDING` or retired |
| `ACTIVE` | complete + no in-flight | `DONE` |
| `RUNNING` | stop signal | `DRAINING_SIGNAL` |
| `DRAINING_SIGNAL` | deadline reached | `DRAIN_ABANDONED` |
| `IDLE_HELD_WAIT` | `held_wait_sec` elapsed | `EXITED(76)` |

- **Watcher sub-machines (`watch_status.py`, `unmanaged_activity.py`):** `LedgerIndex` (incremental JSONL reader), `ActionFeed` (shadow tailer), `ShadowEgress` (generational S3 chunk uploader), `Publisher` (latest-wins status upload), `PulseSender` (WebSocket relay client with backoff), and `Meter` (`unknown`/`none`/`busy` hysteresis).

---

## 5. DynamoDB piece queue, piece worker, and mirror

Granular multi-node sharing splits each cell into immutable write-once pieces stored in DynamoDB (`cluster/piece_store_dynamo.py`, `cluster/piece_queue_dynamo.py`) and driven by `muse-resume/pipeline/piece_worker.py`.\
Optional dual-table sharding runs through `cluster/piece_table_split.py`, and shadow test runs mirror via `muse-resume/pipeline/piece_mirror.py`.

### 5.1 Write-once piece store and piece lease lifecycle

Every piece `pid` in a cell has write-once `roots.json` / `open/<pid>.json` / `out/<pid>.json` records and a mutable `lease/<pid>` item.\
Large piece payloads spill to S3 (`v3` pointer) while small payloads inline (`v2`) or store separate data items (`v1`).

- **Piece states:** `uncreated`, `open`, `leased_active`, `leased_expired`, `committed_unsealed`, `fanout_split`, `sealed_done`.
- **Invariant 1:** every `partial` or `split` parent's children partition its remaining work and exist in `open/` before `lease/<pid>` is sealed (`f` set).
- **Invariant 2:** `attempt` strictly increases on every claim; sealed leases (`f` exists) can never be claimed or renewed.
- **Invariant 3:** `Q_count` and `survivors` match exact gzipped line counts and unpack `<= MAX_UNPACKED` (`8 MiB`).

| From | Event | To |
| --- | --- | --- |
| `uncreated` | `seed_cell` or publish | `open` |
| `open` | `try_claim_piece` ok | `leased_active` |
| `leased_expired` | takeover claim (`a > 1`) | `leased_active` |
| `leased_active` | `renew()` ok | `leased_active` |
| `leased_active` | `release()` (`x = 0`) | `leased_expired` |
| `leased_active` | `commit_out` write-once | `committed_unsealed` |
| `committed_unsealed` | publish children + `_seal` | `sealed_done` |
| `leased_active` | takeover finds `out/` | `sealed_done` |

- **Guards (`piece_queue_dynamo.py`):** claim checks `attribute_not_exists(#a) OR (#x < :cut AND attribute_not_exists(#f))`; renew and release require matching owner, attempt, and unsealed lease.

### 5.2 Cell assembly, B0 qcache fast path, and worker drain

Once all pieces of a cell are sealed, one worker claims `lease/__assemble__`, verifies the complete tree, writes `results.jsonl`, writes `done/cell.json`, and marks `_run/cell/<cell> = done`.\
`LeaseKeeper` renews leases and publishes fleet heartbeats under `BudgetedClient.urgent()`.

- **Cell states:** `unseeded`, `b0_waiting`, `b0_filtering`, `seeded_open`, `assembly_leased`, `pending_finish`, `run_cell_done`, `blocked`.
- **Worker states:** `init`, `reconciling`, `running`, `draining`, `shutdown`, `exit(0|75|1)`.
- **Mirror states (`piece_mirror.py`):** `on`, `disabled`, `closing`, `closed`; per-cell `unseen -> fresh_recorded -> roots_pending -> roots_ok | cell_off`; AIMD `Concurrency.limit in [1..top]`.
- **Invariant 1:** a cell completes either via `B0` qcache filtering or via a seeded piece tree, never both.
- **Invariant 2:** local `.txt` Q files remain on disk until `commit_piece` lands.
- **Invariant 3:** `LeaseKeeper` renewals bypass bulk read token debt via `urgent()`.

| From | Event | To |
| --- | --- | --- |
| `unseeded` | `B0` matches `A1` qcache | `b0_filtering` |
| `unseeded` | `seed_cell` ok | `seeded_open` |
| `seeded_open` | `unsealed == 0` | `assembly_leased` |
| `assembly_leased` | `walk()` missing leaves | `seeded_open` |
| `assembly_leased` | `5` hard failures | `blocked` |
| `assembly_leased` | verified + row written | `pending_finish` |
| `pending_finish` | `finish_assemble` ok | `run_cell_done` |
| `running` | stop signal | `draining` |
| `draining` | empty or deadline | `shutdown` |

- **Split table (`cluster/piece_table_split.py`):** `SplitClient` routes keyed ops by `crc32(pk + \0 + sk) & 1` and fans `query()` across both tables.

---

## 6. Shared work lists, verification runners, and node helpers

Multi-node program jobs use `cluster/work_list.py`, `cluster/work_list_s3.py`, and `cluster/node/work_list_runner.py`.\
Verification runs use `check_run.py`, `certcheck_run.py`, and `recheck_run.py`; operational helpers include `fable_observatory.py`, `gcp_budget_guard.py`, `snapshot_volume.py`, `snapshot_mount.py`, and `cloud_init_once.sh`.

### 6.1 Shared work list, S3 results, and ListRunner

`WorkList` publishes an immutable `manifest/list` plus `item/*` records in DynamoDB, coordinates at-least-once leases with optional splits, and stores large results write-once in S3 (`S3Results`).\
`ListRunner` drives `1..N` worker threads per node until the list finishes, stops, or hits a fatal error.

- **Manifest states:** `Empty`, `Partial`, `Complete`, `Corrupt`.
- **Item states:** `open`, `leased`, `expired`, `unsealed_done`, `done`.
- **Clock skew states:** `Disabled`, `Unknown`, `Ok`, `Skewed`.
- **Runner terminal states:** `done`, `incomplete`, `stopped`, `failed`.
- **Invariant 1:** `manifest/list` is written strictly after all `item/*` records; no claim runs unless `_verified` holds.
- **Invariant 2:** `S3Results` verifies size and SHA-256 before `done/<id>.pointer` is written.
- **Invariant 3:** every worker thread outcome is accounted for; crashes never return `done`.

| From | Event | To |
| --- | --- | --- |
| `Empty` | `add_items` completes | `Complete` |
| `open` | `try_claim` ok | `leased` |
| `leased` | `renew()` ok | `leased` |
| `leased` | `release(failed)` | `expired` |
| `leased` | `finish(complete)` | `done` |
| `unsealed_done` | takeover heals | `done` |
| `Running` | all settled, none skipped | `done` |
| `Running` | capped items remain | `incomplete` |
| `Running` | fatal or clock skew | `failed` |

- **Per-item execution (`ListRunner._work`):** `Claimed -> Spawning -> RunningChild -> ReadingResult -> SavingOutput -> Finishing -> Done | Failed | Dropped`.

### 6.2 Check, certcheck, and recheck runners

All three runners stream progress into `stages.json` and per-cell `ckpt/split_*.json` files for dashboard display and clean resume on exit `75`.\
Each runner validates inputs before starting work.

- **States (`check_run.py`):** `Validating -> Resuming -> RunningPool -> Stopping -> Done(0) | Stopped(75)`.
- **States (`certcheck_run.py`):** `Validating -> Building -> Resuming -> StreamingChild -> Stopping -> Done(0) | Stopped(75) | Failed(2)`.
- **States (`recheck_run.py`):** `Validating -> ClearingStale -> Hashing -> Resuming -> RunningPool -> Done(0) | Stopped(75) | PoolBroken(1)`.
- **Invariant 1:** resumed groups in `recheck_run.py` are reused only when `checker`, `recheck`, and file SHA-256 stamps all match.
- **Invariant 2:** `SIGTERM` exits `75` and never writes a misleading `FAILED` or `passed` verdict.

| From | Event | To |
| --- | --- | --- |
| `Resuming` | pending items exist | `RunningPool` |
| `RunningPool` | pool crashes | `PoolBroken(1)` |
| `RunningPool` | stop signal | `Stopping` |
| `Stopping` | grace over | `Stopped(75)` |
| `RunningPool` | queue drained | `Done(0)` |

- **Cell closure:** failed cells in `recheck_run.py` are added to `failed_cells` and never appended to `results.jsonl`.

### 6.3 Fable observatory, budget guard, snapshots, and cloud-init

These standalone helpers enforce spend caps, safe disk attachment, and boot optimizations.\
Each relies on local state files or cloud metadata.

- **Fable observatory (`fable_observatory.py`):** budget `off | ok | paced | stopped`; per-cell `unwritten | stale_facts | stale_prompt | fresh | orphaned`.
- **Budget guard (`gcp_budget_guard.py`):** spend `NORMAL -> WARN_50 -> WARN_80 -> CAPPED_SHUTDOWN`; idle `DISABLED | BUSY_OR_STAY -> IDLE_COUNTING -> IDLE_POWEROFF`.
- **Snapshot volume (`snapshot_volume.py`):** `absent -> creating -> available -> attaching -> in-use -> detaching -> available -> deleted`.
- **Snapshot mount (`snapshot_mount.py`):** `Unmounted <-> Mounted(ro,noload)`.
- **Cloud-init (`cloud_init_once.sh`):** `Enabled` (no marker) `<->` `Disabled` (`/etc/cloud/cloud-init.disabled`).

| From | Event | To |
| --- | --- | --- |
| `NORMAL` | spend `>= 95%` | `CAPPED_SHUTDOWN` |
| `BUSY_OR_STAY` | idle & no `stay_up` | `IDLE_COUNTING` |
| `IDLE_COUNTING` | `idle_kill_min` elapsed | `IDLE_POWEROFF` |
| `available` | `attach` on running VM | `in-use` |
| `in-use` | `detach` + delete | `deleted` |
| `Unmounted` | `mount` spare ext4 | `Mounted` |

- **Invariants:** snapshot copies of root disks must never attach to a `stopped` instance; Fable spend in `fable_ledger.jsonl` must match saved `fable_dossiers.json`; budget guard must never exit `0` if poweroff fails.

---

## 7. Prioritized issues and confirmed bugs

Every bug below was confirmed directly in source code with a concrete reachable trace under retries, crashes, or concurrency.\
Related bugs are grouped into seven prioritized issues and updated as fixes and regression tests land.

### Issue 1 (P0 Critical): Orchestrator lease split-brain, CLI crash, and unfenced actions

`S3LeaseBackend` crashes on its default CLI path and has a `get-object` / `head-object` TOCTOU race, while `Watchdog` performs unfenced S3 publishes and cloud actions after demotion.\
Several smaller watchdog state bugs also suppress alerts or block valid restarts.

| Bug | Severity | Status |
| --- | --- | --- |
| `SM-BUG-01` | Critical | Fixed |
| `SM-BUG-02` | High | Fixed |
| `SM-BUG-03` | Medium | Fixed |

- **`SM-BUG-01` (`lease.py`):** fixed CLI `get()` to use one atomic `get-object <tmp> --query ETag` call and wrap timeouts/parse errors in `LeaseError`; tested in `cluster/orchestrator/test_lease.py`.
- **`SM-BUG-02` (`watchdog.py`):** gated `idle()` republishes and every `round()` cluster check on `_can_act()`; tested in `cluster/orchestrator/test_watchdog.py`.
- **`SM-BUG-03` (`watchdog.py`, `lease.py`):** added `SIGTERM` graceful lease release, active-only pulsing, dedicated `marker_error` flag, alert key discards, `RUNNING_SILENT` priority, and cleared `lease_owner` on demotion/standby; tested in `test_lease.py` and `test_watchdog.py`.

### Issue 2 (P0 Critical): Work-list runner silent success and S3 result false-fatal errors

A multi-slot crash in `ListRunner` exits `0` as `done`, and a single `put_object` timeout on a role without `s3:ListBucket` kills the node with `ResultStoreError`.\
Capped items with unsealed `done/` records and multi-slot finish races also corrupt job verdicts.

| Bug | Severity | Status |
| --- | --- | --- |
| `SM-BUG-04` | Critical | Fixed |
| `SM-BUG-05` | High | Fixed |
| `SM-BUG-06` | High | Fixed |
| `SM-BUG-07` | Medium | Fixed |
| `SM-BUG-08` | Medium | Fixed |

- **`SM-BUG-04` (`work_list_runner.py`):** wrapped `worker(idx)` in `try/except`, set `self.fatal`, and treated any `None` outcome as `'failed'`; tested in `cluster/node/test_work_list_runner.py`.
- **`SM-BUG-05` (`work_list_s3.py`):** passed `outcome` into `_readback()` so 403 on `head_object` after an ambiguous `unknown` put retries instead of raising `ResultStoreError`; tested in `cluster/test_work_list_s3.py`.
- **`SM-BUG-06` (`work_list_runner.py`):** checked `status(deep=True)` and healed unsealed capped items before returning `'incomplete'`, and stopped stale `outcomes` from overriding empty `self.skipped`; tested in `test_work_list_runner.py`.
- **`SM-BUG-07` (`work_list_runner.py`):** passed `failed=not complete` to `_give_back()` when a failing finish loses trust/skew; tested in `test_work_list_runner.py`.
- **`SM-BUG-08` (`work_list.py`):** verified `_base_items(refresh=True)` against `want` in `add_items()`, and added `#x > :zero` to `renew()`; tested in `cluster/test_work_list.py`.

### Issue 3 (P0 Critical): S3 cell queue, worker completion, checkpoint corruption, and watcher races

An uncaught `s3q.mark_done` failure after local ledger append strands leases and leaves S3 unmarked, while in-place checkpoint tarball overwrites cause `bad_blob` corruption.\
Forked pool workers also ignore `SIGTERM`, quarantined cells keep renewing leases, and `s3_queue` / `watch_status` misclassify transient failures.

| Bug | Severity | Status |
| --- | --- | --- |
| `SM-BUG-09` | Critical | Fixed |
| `SM-BUG-10` | Critical | Partial |
| `SM-BUG-11` | High | Fixed |
| `SM-BUG-12` | High | Fixed |
| `SM-BUG-13` | High | Fixed |
| `SM-BUG-14` | Medium | Fixed |

- **`SM-BUG-09` (`worker.py`):** moved `s3q.mark_done()` (with `_wait_for_uploads` and bounded per-cell backoff retries) before local `results_path` append; leaves stop signals unblocked and quarantines cleanly after `min(600, lease_ttl / 2)` s if S3 stays unreachable.
- **`SM-BUG-10` (`ckpt_sync.py`, `s3_queue.py`):** added conditional `IfMatch`/`IfNoneMatch` CAS on `ckpt/<task>.json` via `read_blob_with_etag()` (`cluster/test_ckpt_sync.py`); content-addressed tarball keys (`ckpt/<task>/<sha256>.tar.gz` with dual-write) remain deferred for the next PR because overwriting on `bad_blob` violates `test_an_owner_behind_the_copy_hands_its_answer_to_the_next_one`.
- **`SM-BUG-11` (`worker.py`):** released S3 leases in `_quarantine_task()` and when a quarantined cell's last in-flight subtask finishes.
- **`SM-BUG-12` (`worker.py`, `gcp_budget_guard.py`):** reset `SIGTERM`, `SIGINT`, and `SIGUSR1` to `SIG_DFL` in `_pool_init()` so unexpected child death raises `BrokenProcessPool` immediately, while `gcp_budget_guard.py` signals only top-level worker PIDs so budget-cap stops drain cleanly; `_kill_pool_children()` re-scans descendants before `SIGKILL`.
- **`SM-BUG-13` (`s3_queue.py`):** separated transient, auth, decode, and read errors from confirmed absent (`404`/`NoSuchKey`) in `_head`, `_put`, and `_get_json_with_etag` (including CLI ETag with no body); raised `S3Transient` on CLI `_list_keys` errors; hardened `release_all()`; checked session before deleting `claims/` in `mark_done()`; tested in `cluster/test_s3_queue.py`.
- **`SM-BUG-14` (`watch_status.py`):** fixed `PulseSender` backoff with a monotonic deadline loop, kept `ShadowEgress._sync_once` state atomic until save, caught `TimeoutExpired` in `upload_s3`/`upload_gcs`, and deferred `prev_valid` update until alert delivery returns truthy (`pisot_ntfy.send`).

### Issue 4 (P1 High): DynamoDB capacity downgrade, premature idle lowering, and relay state loss

`ddb_escalate.py` trusts caller-supplied `current` without `describe_table`, allowing downgrades during concurrent raises.\
`ddb_idle_watchdog.py` ignores `LastIncreaseDateTime`, and Cloudflare `Relay` drops `auto.state` on hibernation and runs `postUpdater` without `ctx.waitUntil()`.

| Bug | Severity | Status |
| --- | --- | --- |
| `SM-BUG-15` | High | Fixed |
| `SM-BUG-16` | High | Fixed |
| `SM-BUG-17` | High | Fixed |

- **`SM-BUG-15` (`ddb_escalate.py`):** queried `describe_table` to enforce `TableStatus == 'ACTIVE'` and `target > max(current, live_rcu, live_wcu)`, and mapped `ResourceInUseException`/`ValidationException` to `EscalationError`; tested in `cluster/orchestrator/test_ddb_escalate.py`.
- **`SM-BUG-16` (`ddb_idle_watchdog.py`):** added a `LastIncreaseDateTime` grace window (`recently_raised`) and clean `ResourceInUseException` skip; tested in `cluster/orchestrator/test_ddb_idle_watchdog.py`.
- **`SM-BUG-17` (`relay/src/index.js`):** tracked `postUpdater` with `ctx.waitUntil()`, persisted `auto:state` in DO storage across hibernation, and notified the DO on manual `/ddb/escalate`; tested in `cluster/relay/test/relay_autoraise.test.mjs`.

### Issue 5 (P1 High): DynamoDB piece queue lease resurrection, thread races, and drain gaps

`LeaseKeeper.tick()` can resurrect a released lease in DynamoDB, and `_first_queue_for()` races on global `q_search.CKPT_DIR`.\
B0 qcache seeding, drain deadlines, `SplitClient.urgent()`, and `PieceMirror` unpack caps also have confirmed state bugs.

| Bug | Severity | Status |
| --- | --- | --- |
| `SM-BUG-18` | High | Fixed |
| `SM-BUG-19` | High | Fixed |
| `SM-BUG-20` | High | Fixed |
| `SM-BUG-21` | High | Fixed |
| `SM-BUG-22` | Medium | Fixed |
| `SM-BUG-23` | Medium | Fixed |

- **`SM-BUG-18` (`piece_queue_dynamo.py`):** added `#x > :zero` to `renew()`'s `ConditionExpression` so late renewals cannot resurrect released leases; tested in `cluster/test_piece_queue_dynamo.py`.
- **`SM-BUG-19` (`piece_worker.py`):** serialized `_first_queue_for()` under reentrant `_GEO_LOCK` so `asm_ex` and main thread never corrupt `q_search.CKPT_DIR` or `PISOT_INIT_E2_GEO`.
- **`SM-BUG-20` (`piece_queue_dynamo.py`):** checked `get_cell_done(cell)` at the start of `seed_cell()` to return `'already_done'` without creating `roots.json`; tested in `test_piece_queue_dynamo.py`.
- **`SM-BUG-21` (`piece_worker.py`, `piece_queue_dynamo.py`):** enforced `_drain_over()` on commit/assembly drain loops, reaped finished commits in `finally:`, guarded `max_subtasks` with `not pending_finish`, re-raised `DynamoPermanent` before `except S3Transient`, preserved `sealed=True` in `scan()` (`test_piece_queue_dynamo.py`), and preserved `elapsed`/`stats` on spill fallback.
- **`SM-BUG-22` (`piece_table_split.py`):** propagated `BudgetedClient.urgent()` into `_qpool` worker threads in `SplitClient.query()`; tested in `test_piece_queue_dynamo.py`.
- **`SM-BUG-23` (`piece_mirror.py`):** treated unpack-cap `ValueError` during `v2` inline commit as a `v1` fallback instead of disabling the mirror.

### Issue 6 (P1 High): Job runner signal traps, stale job markers, upload drops, and wake placement

`run.sh` clears signal traps before stopping sidecars or powering off, `program_job.py` ignores failed final uploads, and stale `job_done` markers skip restarted jobs.\
`update.sh`, `wake.py`, `job_loop.py`, and `strays.py` also reach invalid states under crashes or retries.

| Bug | Severity | Status |
| --- | --- | --- |
| `SM-BUG-24` | High | Fixed |
| `SM-BUG-25` | High | Open |
| `SM-BUG-26` | High | Fixed |
| `SM-BUG-27` | High | Fixed |
| `SM-BUG-28` | High | Fixed |
| `SM-BUG-29` | Medium | Fixed |

- **`SM-BUG-24` (`run.sh`, `job_loop.py`):** masked signals past the poweroff point of no return, kept a sidecar-cleanup trap after worker exit, wrote `park_self "budget cap"` on `wind_down.py` exit `3`, and stopped counting preempted signal kills (`asked=True, rc < 0`) as crashes (`cluster/node/test_jobs.py`).
- **`SM-BUG-25` (`program_job.py:640-648, 768-783`):** `up.finish() > 0` upload failures still return `0` and mark jobs `done` while leaving files on node disk; kept open because `test_a_program_job_whose_uploads_fail_still_ends_cleanly` asserts this behavior and changing it needs an explicit contract decision.
- **`SM-BUG-26` (`run.sh`):** included `PISOT_JOB_ID` and `PISOT_JOB_STARTED` in `SIG` so stale `job_done` markers never skip new or restarted jobs.
- **`SM-BUG-27` (`update.sh`):** checked missing `enum_q`, leftover `enum_q.prev`, and `.enum_q.sha` before exiting early on `OLD == NEW`.
- **`SM-BUG-28` (`wake.py`):** checked `given_up`/`refused` on all nodes and parked markers on running nodes before returning `'up'`; tested in `cluster/ops/test_wake.py`.
- **`SM-BUG-29` (`job_loop.py`, `strays.py`, `job.py`):** left jobs whose spec disappeared (not merely refused by an older node), called `report()` before `EXIT_STOPPED` (`test_jobs.py`), matched `--run-dir` in `strays.py` (`cluster/node/test_strays.py`), and warned on `job.py release` when a fresh node report still shows the job running.

### Issue 7 (P1/P2 High & Medium): Verification runners, Fable observatory, budget guard, and snapshots

`certcheck_run.py` and `recheck_run.py` can overwrite failed verdicts on resume or mishandle `SIGTERM`, and `fable_observatory.py` risks double-billing on crash.\
`gcp_budget_guard.py`, `snapshot_volume.py`, `snapshot_mount.py`, and `cloud_init_once.sh` also have confirmed safety gaps.

| Bug | Severity | Status |
| --- | --- | --- |
| `SM-BUG-30` | High | Fixed |
| `SM-BUG-31` | High | Fixed |
| `SM-BUG-32` | High | Fixed |
| `SM-BUG-33` | High | Fixed |
| `SM-BUG-34` | Medium | Fixed |

- **`SM-BUG-30` (`certcheck_run.py`):** closed done cells on resume, only skipped child re-run if prior `stages.json` passed without orphans, returned `EXIT_STOPPED` when signaled before `CERTCHECK_GROUPS`, and treated negative signal `rc` after last group as `stopped`.
- **`SM-BUG-31` (`recheck_run.py`, `check_run.py`):** invalidated stale `results.jsonl` (`self.finished`) entries in `recheck_run.py` when hashes change, installed signals before hashing, cleared `run.stage` on stop in `check_run.py`, and handled `BrokenExecutor`.
- **`SM-BUG-32` (`fable_observatory.py`):** saved `fable_dossiers.json` after each cell with PID-unique temp files and bounded `worst_case_usd()` with `cache_write`; tested in `cluster/orchestrator/test_fable_observatory.py`.
- **`SM-BUG-33` (`gcp_budget_guard.py`):** switched spend and idle timers to `time.monotonic()` and kept retrying if `sudo poweroff` returns non-zero; tested in `cluster/test_gcp_budget_guard.py`.
- **`SM-BUG-34` (`snapshot_volume.py`, `snapshot_mount.py`, `cloud_init_once.sh`):** re-checked EC2 `running` state before `attach-volume` (deleting volume on race) and waited for `attaching` before `detach-volume` (`cluster/ops/test_snapshot_volume.py`); added `flock` around `snapshot_mount.py`; fixed `cloud_init_once.sh` `--undo` exit status and `node.env` parsing.

---

## Rollout status (2026-12-29)

All fixes from PR `#703` (`6e560f4c`) are merged and deployed to the live control plane.\
No secrets, account IDs, or private hostnames are recorded here.

- **IAM (`pisot-ddb-escalate-role`):** inline policy `pisot-ddb-update-only` updated to allow `dynamodb:DescribeTable` and `dynamodb:UpdateTable` on `pisot-pieces` (documented in PR `#737`).
- **`pisot-ddb-escalate` Lambda (`us-east-1`):** redeployed from `main` (`6e560f4c`), `Active` / `Successful` (`Version=1`, `2026-12-29T08:32:25Z`).
- **`pisot-ddb-idle-watchdog` Lambda (`us-east-1`):** redeployed from `main` (`6e560f4c`), `Active` / `Successful` (`Version=1`, `2026-12-29T08:32:31Z`).
- **Cloudflare relay (`pisot-relay`):** deployed with `wrangler 4.177.0` (`Version ID: 70c109ea-bdb6-4860-b330-8c16ae136054`, `16.91 KiB`).
- **Orchestrator (`oci-free-micro`):** restarted `active` at `2026-12-29T08:33:53Z` on `bfcc8de`, which includes `#703`.
- **Remaining follow-ups:** `SM-BUG-10` (content-addressed checkpoint tarball keys) and `SM-BUG-25` (program-job failed upload tracking in `not_copied` / `program.json`).
