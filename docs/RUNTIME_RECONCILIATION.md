# Runtime reconciliation

Workers poll the local results ledger and S3 queue every 60 seconds (remote listing in a background thread) to drop cells already finished or newly excluded elsewhere.\
Any reported lease loss returns through the claim gate with its checkpoint intact.

## Terms

These short names appear in the deployment and live-exclusion rules below.

| Term | Meaning |
| :--- | :--- |
| `PISOT_EXCLUSIONS` | Path to a local JSON file listing reviewed `[case, t, delta, L]` cells to skip live while searching. |
| `archived/` | Subdirectory inside `q_search_checkpoint/` where discarded checkpoints, survivor sidecars, and $Q$ parts move together. |
| `inactive_checkpoints` | Status-watcher field reporting locally completed or newly capped checkpoint files. |

## Deployment rules

Deploy `worker.py`, `reconcile.py`, `watch_status.py`, and `cluster/s3_queue.py` together and restart affected processes.\
Every worker needs exclusive access to its checkpoint directory, the queue prefix and results ledger must match the same search and trace, and separate providers see each other's completions only if they share a queue or merged ledger.

## Live mathematical exclusions

For trace −2 in `claimed` or `certified` mode, optionally point `PISOT_EXCLUSIONS` at a local JSON file on both the worker and `watch_status.py` (without it, workers still poll completions and use built-in caps).\
Publish only reviewed exclusions — the file is trusted input and workers do not verify proofs.

```json
{"version":1,"trace_k":2,"exclude":[]}
```

| Rule | Behaviour |
| :--- | :--- |
| Entry format | Exact `[case, t, delta, L]` tuple (e.g. `["B", 12, 1, 8]`). |
| Publishing updates | Replace atomically on each host, monotonically increasing `version` and retaining all prior entries (no built-in remote distribution). |
| Invalid data | Invalid startup file aborts startup; invalid live update, version rollback, or entry removal keeps the last accepted list and emits `caps_error`. |
| Retracting an exclusion | Stop workers, fix the JSON file, and restart with the corrected universe (built-in code changes also require restart). |

## What happens to queued and in-flight work

Reconciliation cleans up redundant work safely without losing shared caches or corrupting ledgers.

| Area | Behaviour |
| :--- | :--- |
| Queue & twins | Eligibility checked before admission and dispatch; newly excluded/completed keys drop; preclaimed `B0` waits for its `A1` twin to drain then uses its claim. |
| In-flight processes | Finish normally, then discard outputs before merging; checkpoints, survivor sidecars, and $Q$ parts move under `archived/`, while shared $Q$ cache files stay in place. |
| Shadow ledger & leases | Records `task_abandoned` and `subtask_discarded` (no completion written); conditional lease expiration falls back to normal expiry if changed. |
| Watcher lag & races | `watch_status.py` reports `inactive_checkpoints` locally (no independent S3 view); peer completions take polling + latency + drain time to clear, and rare poll-vs-finish races remain possible. |

Offline regression tests: `python analysis/test_reconcile.py`.
