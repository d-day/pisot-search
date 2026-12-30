# Runtime reconciliation

*Future home: `pisot-fleet` (primary; `PISOT_EXCLUSIONS` tuple format spans `pisot-spec`)*

Workers refresh completed tasks from the local ledger and S3 queue every 60 s (remote listing runs on a background thread); a reported lease loss returns to the claim gate with its checkpoint intact.

Deploy `worker.py`, `reconcile.py`, `watch_status.py`, and `cluster/s3_queue.py` together and restart affected processes.
Each worker needs exclusive access to its checkpoint dir, and the queue prefix and ledger must match the same search and trace.
Separate providers only see each other's completions via a shared queue or merged ledger.

## Live mathematical exclusions

For trace −2 in claimed or certified mode, optionally set `PISOT_EXCLUSIONS` on both the worker and status watcher.
Without it, workers still poll completions and use built-in caps.

```json
{"version":1,"trace_k":2,"exclude":[]}
```

- **Entries:** exact `[case, t, delta, L]` tuples (e.g. `["B", 12, 1, 8]`).
- **Trust:** trusted input, not proven by the worker; publish only reviewed exclusions.
- **Updates:** replace atomically per host, bump integer `version`, keep all prior entries (no remote distribution).
- **Errors:** invalid startup data aborts startup; invalid update/rollback/removal keeps the last accepted list and emits `caps_error`.
- **Retractions:** stop workers, fix the file, restart; built-in code changes also require restart.

## Effect on queued and running work

How exclusion or completion updates affect work in flight.

- **Admission/dispatch:** checks cached eligibility; newly excluded or completed keys leave the queue. Eligible preclaimed B0 waits for its A1 twin to drain, then uses its own claim.
- **In-flight processes:** finish, discard results before merging, and move checkpoints, survivor sidecars, and Q parts to the checkpoint dir's `archived/` tree (shared Q cache stays).
- **Shadow ledger:** records `task_abandoned` and `subtask_discarded` (no completion written). Conditional lease expiry falls back to normal expiry if the object changed.
- **Watcher:** reports locally completed/capped files as `inactive_checkpoints` (no independent S3 view; peer completions lag by poll interval + latency + drain time).
- **Races:** polling reduces duplicate work but is not transactional.

Test offline with `python analysis/test_reconcile.py`.
