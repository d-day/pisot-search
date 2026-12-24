# Runtime reconciliation

Workers refresh completed tasks from the local results ledger and, when configured, the S3 queue every 60 seconds.\
Remote listing runs in a background thread.\
A reported lease loss goes back through the claim gate with its checkpoint intact.

Deploy worker.py, reconcile.py, watch_status.py and cluster/s3_queue.py together and restart the affected processes.\
Each worker needs exclusive access to its checkpoint directory.\
The queue prefix and results ledger must describe the same search and trace.\
Separate providers only see each other's completions if they share the queue or a merged ledger.

## Live mathematical exclusions

New results can remove work while the search is running.

For trace −2 in claimed or certified mode, optionally set PISOT_EXCLUSIONS to a local JSON file.\
Set the same path on the status watcher when monitoring that search.\
Without this file the worker still polls for completions and uses its built-in caps.

Start with an empty list.

```json
{"version":1,"trace_k":2,"exclude":[]}
```

Each entry is an exact [case, t, delta, L] tuple, for example ["B", 12, 1, 8].\
Publish only reviewed exclusions.\
This file is trusted input and the worker does not prove them.\
Publish via atomic replacement on each host, increasing the integer version and retaining all previous entries.\
No remote distribution is implied.

Invalid startup data stops startup.\
An invalid update, rollback or removal during a run leaves the last accepted list in place and emits caps_error.\
To retract an erroneous exclusion, stop the workers, correct the file and restart with the corrected universe.\
Built-in code changes also require restart.

## What happens to work

This says what happens to work already queued or running when that occurs.

- The worker checks cached eligibility before admission and dispatch.\
  Newly excluded or completed keys leave the queue.\
  An eligible preclaimed B0 waits for its A1 twin to drain and then uses its own claim.
- In-flight processes finish.\
  Their results are discarded before normal merging.\
  Checkpoints, survivor sidecars and Q parts move together under the existing checkpoint directory's archived/ tree.\
  Shared Q cache files stay in place.
- A worker records task_abandoned and subtask_discarded in its shadow ledger when enabled.\
  It writes no completion for an abandoned key.\
  Conditional lease expiration falls back to normal expiry if the object changed.
- The watcher reports locally completed and capped files as inactive_checkpoints.\
  It has no independent S3 view.\
  A peer's completion can take a polling interval plus remote latency and drain time to disappear.
- Polling reduces duplicate work but does not make result publication transactional.\
  There can still be a race between a poll and a peer finishing.

Run python analysis/test_reconcile.py for offline regression tests.
