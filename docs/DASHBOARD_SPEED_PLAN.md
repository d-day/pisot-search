# Dashboard speed plan

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

## Goal

Make the dashboard **as fast as possible, as informative as possible, and as
granular as possible**, without ever showing a label, percentage, or event
that is not backed by something a cluster actually emitted.

Owner of the implementation details: **Opus**.\
This document is the brief and
the acceptance contract; Opus figures out the implementation, including
making sure every event that can happen does happen, and that existing plus
new tests verify it.

## Measured baseline (2026-12-21)

This is how fast the dashboard updated before the changes.

- Browser polls every 10s by default (`POLL_MS`, minimum 3s).
- Watcher publishes every 30s (`watch_status.py -i 30` in
  `cluster/node/run.sh`), and the loop sleeps *after* each tick, so the real
  period is interval + tick + upload (~32s observed).
- Each tick reparses the whole results ledger: 58MB / 483 rows, ~1.9s median
  parse, ~1.8s median `collect_state()` tick.
- Cross-node done visibility is cached for 300s (`PISOT_QUEUE_DONE_SEC`).
- Action events (claim/steal/split/timeout/qcache/waiting/release/complete/
  recertify/fault) are emitted to the shadow ledger and published via
  `action_feed`, but only as fast as the watcher tick.

## Required work

These are the changes the plan asks for.

### 1. Incremental parsing (watcher)

- Parse the results ledger incrementally: cache by file identity + offset,
  parse only appended complete lines, hold a partial final line until it
  completes, and handle truncation/rotation/replacement by reparsing.
- Cache checkpoint files by mtime/size; reparse only changed checkpoints.
- Keep every derived aggregate identical to a full reparse.\
  A test must prove
  incremental state equals full-parse state on a ledger that grows, including
  a torn final line.
- Target: tick cost in tens of milliseconds on the current ledger, measured
  and reported in the PR (median of at least 5 ticks, before/after).

### 2. Publish and poll cadence

- Watcher publishes every **1s** in proof and test mode alike (S3 PUT cost at
  1/s/node is ~$0.43/day/node; not a constraint). The loop must schedule from
  tick start, not sleep-after-tick, so the period is 1s, not 1s + tick.
- Dashboard polls every **1s** by default.\
  `?ms=` may still override, with a
  floor no higher than 1000ms.
- Queue-done listing keeps its own cache but drops from 300s to at most 30s,
  and must not block the 1s tick (refresh it off the hot path or accept the
  stale set for that tick).
- Staleness labels must stay honest at the new cadence: a feed is stale when
  it has missed a small number of expected publishes, not after a fixed
  30s-era threshold.

### 3. Granularity

- Active-task progress should update at checkpoint granularity every tick:
  subtasks done/total, nodes, survivors, pending LLL, state
  (running/waiting/frozen), and age of the checkpoint itself.
- Action events appear within ~1s of emission: pop in instantly, hold, fade
  out, return to an empty slot.\
  Slots stay empty when nothing unusual is
  happening; no steady running icon.
- Event counts and the emoji key stay; counts must never be invented or
  double-counted across watcher restarts.

### 4. Heartbeat

- A ping-ring heartbeat in the dashboard header: a dot with a ring that
  expands once per actual feed publish/poll cycle.\
  No "poll" label and no
  numeric counter beside it.
- The beat is driven by real publishes, never a free-running animation: if
  a feed stalls, its ring stalls and then stops, and the existing stale
  label takes over.\
  A test must verify the ring only beats on a fresh feed
  timestamp.

### 5. Event completeness (Opus to audit)

Every dashboard action must be backed by an event clusters actually emit, and
every emittable event must reach the dashboard:

- Enumerate every shadow-ledger record type the worker can emit (grep the
  emit sites; do not trust this list) and map each one to a dashboard action
  or to an explicit "not an action" decision with a reason.
- Current taxonomy: claim, steal, split, timeout, qcache, waiting, release,
  complete, recertify, fault.\
  Claim vs steal must remain distinguished at the
  atomic S3 lease takeover; a live lease can never be stolen.
- If the audit finds an emittable state with no event (or an event with no
  emit site), fix the emission, not just the dashboard.
- Run-mode contract stays: only proof feeds certify; test/speculative feeds
  render on duplicate test rows.

### 6. Tests

- All existing suites pass:
  `analysis/test_dashboard_actions.py`, `analysis/test_dashboard_labels.py`,
  `analysis/test_certify_rows.py`, `analysis/test_shadow_egress.py`,
  `analysis/test_quickfix.py`, `cluster/test_s3_queue.py`.
- New tests must verify:
  - incremental ledger parsing equals full parsing (growth, torn line,
    truncation/replacement);
  - checkpoint cache invalidation on mtime/size change;
  - publish scheduling period is the configured interval, not interval+tick;
  - every emit site maps to a dashboard action or an explicit non-action,
    and every dashboard action has at least one emit site (contract test
    over the worker source, so a new event type fails CI until mapped);
  - action events are counted once across watcher restart at 1s cadence;
  - dashboard poll default/floor and stale threshold match the new cadence.
- If CI workflow files still cannot be pushed by the Muse GitHub App, list
  the exact commands and results in the PR body (see PR #68).

## UI decisions already made (veto, don't re-ask)

These choices about the screen are settled.

- 1s publish and 1s poll in proof and test mode; no separate slower proof
  cadence.
- Empty action slots when nothing unusual is happening; transient emoji
  only, never a last-action marker.
- Certified/undecided greens come from committed evidence with live-feed
  precedence (PR #70); speed work must not regress that.
- No fraction counter on the active row; percentages never round to 100%
  before done equals total.
- Peak-cost band stays L=4-7 unless Drew says otherwise.
- Heartbeat is the ping ring (option C), without a poll label or counter.

## Out of scope

The plan deliberately leaves these out.

- Deploying to shards or restarting nodes.\
  Merging is not deployment; the
  PR body must state what still needs to reach each shard (single-file
  checkout, never `git reset --hard` on a running shard).
- Changing search mathematics, caps, or certificate rules.
