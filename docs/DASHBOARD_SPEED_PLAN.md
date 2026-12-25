# Dashboard speed plan

This brief defines the acceptance contract for making the live dashboard as fast, informative, and granular as possible without inventing any unbacked label, percentage, or event.\
Implementation owner: Opus (responsible for ensuring every emittable event actually fires and is verified by automated tests).

## Terms

These short names appear across the baseline metrics and acceptance requirements below.

| Term | Meaning |
| :--- | :--- |
| Watcher (`watch_status.py`) | Node sidecar that collects state and publishes JSON status feeds. |
| Shadow ledger | Append-only event stream emitted by `worker.py` (`claim`, `steal`, `split`, etc.) that drives `action_feed`. |
| Ping-ring heartbeat | Header dot whose expanding ring pulses once per real feed publish/poll cycle. |
| Torn line | Incomplete final line in `q_search_results.jsonl` while a writer is mid-flush. |

## Measured baseline (`2026-12-21`)

These measurements establish how fast the dashboard updated before the speed work.

| Component | Baseline behaviour |
| :--- | :--- |
| Browser poll | Every 10 s default (`POLL_MS`, minimum 3 s). |
| Watcher publish | Every 30 s (`watch_status.py -i 30` in `cluster/node/run.sh`); sleep-after-tick made real period `~32 s` (interval + tick + upload). |
| Ledger parse per tick | Full reparse of 58 MB / 483 rows (`~1.9 s` median parse, `~1.8 s` median `collect_state()`). |
| Cross-node done cache | Cached 300 s (`PISOT_QUEUE_DONE_SEC`). |
| Action events | Emitted for `claim`, `steal`, `split`, `timeout`, `qcache`, `waiting`, `release`, `complete`, `recertify`, `fault`, but gated by 30 s watcher ticks. |

## Required work

Six areas define the full delivery contract for this change.

### 1. Incremental parsing (watcher)

Parsing must drop from ~1.9 s to tens of milliseconds without changing any derived aggregate.

| Requirement | Acceptance rule |
| :--- | :--- |
| Ledger cache | Cache by file identity + byte offset; parse only appended complete lines; hold any partial final line until complete; reparse on truncation, rotation, or replacement. |
| Checkpoint cache | Cache checkpoint files by `mtime` and size; reparse only changed files. |
| Parity | Every derived aggregate matches full reparse identically, proven by a test on a growing ledger with a torn final line. |
| Measurement | Report median of `>= 5` ticks before/after in the PR (target: tens of ms). |

### 2. Publish and poll cadence

Both proof and test modes run at 1 s cadence, scheduled from tick start rather than sleep-after-tick.

| Requirement | Acceptance rule |
| :--- | :--- |
| Watcher publish | Every `1 s` in proof and test modes (`~$0.43/day/node` S3 PUTs, acceptable); scheduled from tick start so period is `1 s`, not `1 s + tick`. |
| Dashboard poll | Every `1 s` default; `?ms=` override allowed with floor `<= 1000 ms`. |
| Queue-done cache | Cut from 300 s to `<= 30 s`; must never block the 1 s tick (refresh off hot path or tolerate stale set for that tick). |
| Staleness | Trigger after missing a small number of expected publishes, not a fixed 30 s-era threshold. |

### 3. Granularity

Every tick should expose checkpoint-level progress and near-instant transient action alerts.

| Requirement | Acceptance rule |
| :--- | :--- |
| Active task detail | Update subtasks done/total, nodes, survivors, pending LLL, state (`running`/`waiting`/`frozen`), and checkpoint age every tick. |
| Action events | Appear within `~1 s` of emission: pop in, hold, fade out, return to empty slot (no steady running icon). |
| Event counters | Preserve counters and emoji key; never invent or double-count events across watcher restarts. |

### 4. Heartbeat

The header shows a ping-ring heartbeat (dot + expanding ring) with no `poll` label and no numeric counter.\
The ring beats strictly on fresh feed timestamps (verified by a test): if a feed stalls, the ring stops and the stale label takes over.

### 5. Event completeness (Opus audit)

Every dashboard action must correspond to a real emit site, and every emittable event must be mapped explicitly.

| Requirement | Acceptance rule |
| :--- | :--- |
| Full emit audit | Grep every shadow-ledger emit site in `worker.py` and map each to a dashboard action or explicit "not an action" with a reason. |
| Taxonomy & lease integrity | Cover `claim`, `steal`, `split`, `timeout`, `qcache`, `waiting`, `release`, `complete`, `recertify`, `fault`; distinguish `claim` vs `steal` at atomic S3 takeover (live leases are never stolen). |
| Fix gaps at source | If an emittable state lacks an emit site (or vice versa), fix emission rather than patching only UI. |
| Run-mode contract | Only proof feeds certify rows; test/speculative feeds render on duplicate test rows. |

### 6. Tests

All existing suites plus six new contract tests must pass.\
If the Muse GitHub App still cannot push CI workflow files, list exact test commands and outputs in the PR body (as in `PR #68`).

| Suite | Coverage |
| :--- | :--- |
| Existing suites | `analysis/test_dashboard_actions.py`, `analysis/test_dashboard_labels.py`, `analysis/test_certify_rows.py`, `analysis/test_shadow_egress.py`, `analysis/test_quickfix.py`, `cluster/test_s3_queue.py`. |
| New: incremental parse | Incremental state equals full reparse across appends, torn final lines, truncation, and replacement. |
| New: checkpoint cache | Invalidates accurately on `mtime` or size change. |
| New: tick scheduler | Publish period equals configured interval, not interval + tick. |
| New: emit contract | Every worker emit site maps to a dashboard action or non-action, and every dashboard action has `>= 1` emit site (CI fails on unmapped additions). |
| New: restart dedup | Action events count once across watcher restart at 1 s cadence. |
| New: poll & stale | Default poll, `?ms=` floor, and stale thresholds match 1 s cadence. |

## Settled UI decisions (do not re-ask)

These design choices are final and must be preserved.

| Decision | Fixed rule |
| :--- | :--- |
| Cadence | `1 s` publish and `1 s` poll in both proof and test modes. |
| Action slots | Empty when idle; transient emoji only (no persistent last-action marker). |
| Certification colours | Committed evidence with live-feed precedence (`PR #70`) must not regress. |
| Active row labels | No fraction counter; percentages never round to `100%` before `done == total`. |
| Peak-cost band | Stays `L = 4..7` unless Drew says otherwise. |
| Heartbeat style | Ping ring (option C), with no poll label or counter. |

## Out of scope

This plan excludes node deployment and mathematical changes.

| Excluded area | Rule |
| :--- | :--- |
| Deployment / restarts | Merging is not deployment; PR body must state what files must reach each shard (single-file checkout, never `git reset --hard` on a running shard). |
| Search math | No changes to search mathematics, caps, or certificate rules. |
