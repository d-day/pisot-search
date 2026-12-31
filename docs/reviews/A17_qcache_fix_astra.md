# A17 review of the shared Q-cache

**TL;DR — Reject.** B0 can still finish without seeing every candidate.\
Waiting until the `t=14` run ends does not make this safe to merge.

I reviewed `3ddbad2b` against `dc5ba464` on 2026-12-31.\
Line numbers refer to the reviewed head unless marked otherwise.

> [!CAUTION]
> I reproduced three false completions with synthetic lines.\
> These show a pipeline failure.\
> They do not establish that a real candidate was lost or that any recorded result is wrong.

## Acceptance rule

B0 may skip its own search only when the exact file it filters contains every line from the shared A1B0 search for that cell.\
If coverage is uncertain, keep B0 queued for independent enumeration.

- **Piece** means one part of the search, including any work before a timed stop.
- **Cursor** tells the next piece where to continue.
- **Manifest** means the split state's `qparts` list of filenames, counts and content hashes.
- **Digest** means a hash used to check that the lines have not changed.

## High — an old file still completes B0

An empty file left by the previous assembler is enough to skip all of B0.\
Both revisions use version `7` and the same filename.

**Reproduction.** Put an empty file at the shared path before starting B0 with pending work.\
The real cache branch returned `cache_complete`, counted zero lines and cleared the queue without invoking enumeration.

**Evidence.** [`q_search.py:33,814–818,1516–1544`](../../muse-resume/pipeline/q_search.py#L1516) accepts the file by existence.\
[`worker.py:1528–1534,1618–1630,1819–1825`](../../muse-resume/pipeline/worker.py#L1618) dispatches that branch.\
The one-shot helper also returns hits before running its new checks at `q_search.py:938–964`.

A1 cleanup deliberately leaves the cache behind at `worker.py:1224–1228`.\
A saved complete state bypasses assembly at `worker.py:1622–1624` and `q_search.py:1507–1508`.\
An old completed B0 cache hit can therefore survive a restart even if the file is later removed.

**Repair.** Give validated caches a distinct format or namespace and reject unverified hits, including saved cache completions.\
Bind the cell, settings, coverage, count and digest to the published file.\
Verify the same bytes B0 filters and treat missing or invalid evidence as a cache miss.

## High — a replacement can become the expected piece

The parent hashes whatever is on disk when it merges a result.\
The worker only sent the expected line count.

**Reproduction.** Two pieces produced different single lines.\
After the second write and before its merge, I replaced the second file with a copy of the first.\
A final empty piece triggered publication.

The file contained `1 2 3` twice and omitted `4 5 6`.\
B0 returned `cache_complete` with two lines and an empty queue.\
The reported total was correct.

**Evidence.** [`q_search.py:1956–1971`](../../muse-resume/pipeline/q_search.py#L1956) computes the digest by reopening the path and overwrites any previous entry for that tag.\
Lines `1993–2013` compare the file to that later observation.

- **Serial.** Lines `1587–1591` have the original lines but pass only their count.
- **Parallel.** Lines `1645–1650,1665–1677,1923–1924` separate the write from the parent merge.
- **Chunked.** Lines `1714–1729,1800–1808` have the same gap before checks are dispatched.
- **Resumed.** Lines `774–788` accept a saved piece by settings and count. A same-length replacement can be reused with the original cursor.

**Repair.** Hash the original lines in memory and carry the digest through the outcome and saved metadata.\
Validate saved bytes before reuse and reject conflicting repeat tags.\
Keep the final comparison against those original digests.

## High — mixed versions can publish an incomplete restore

A missing manifest is refused, but an older worker can preserve a newer manifest without adding its own completed piece.

**Reproduction.** The new worker merged one line.\
The base revision loaded the split, merged a second line and saved the first record unchanged.\
I simulated a failed read of the second part during export.

The current worker restored the archive and finished an empty third piece.\
The split counted two lines, but the cache contained one.\
B0 accepted that one line and cleared its queue.

**Evidence.** [`cluster/ckpt_sync.py:119–128,156–205,290–347`](../../cluster/ckpt_sync.py#L156) checks compatibility and archive integrity but skips unreadable parts.\
Both revisions load and save the whole state dictionary, including unknown fields.

See `q_search.py:1417–1438,1495–1498,1923–1924` and the base revision at `1406–1427,1483–1486,1909–1913`.\
The assembler at `1986–2015` compares two incomplete sets that agree.

**Repair.** Check that the recorded pieces account for every finished range and continuation.\
At completion, also require the sum of recorded counts to equal `Q_count`.\
Isolate incompatible writers or refuse reuse whenever their participation cannot be ruled out.

## Publication, refusal and concurrent access

I found three writers of the local shared file.\
Only the piece worker also publishes the compressed object.

### What the code establishes

**Conditional guarantee.** Assume every expected piece is recorded once from its original output, and the pieces cover the cell. The assembler checks the exact filename set and each count and digest, then concatenates the same in-memory lines it checked. Subject to digest integrity, a later change to a part cannot alter that output. This argument depends on the assumptions violated above.

- **One-shot.** [`q_search.py:945–969`](../../muse-resume/pipeline/q_search.py#L945) clears both inherited controls and rejects the exit-zero cursor emitted at [`enum_q.c:3910–3916`](../../muse-resume/pipeline/enum_q.c#L3910). The ordinary B0 one-shot mode is `B0`. An explicit override can select `A1B0` at `987–990`.
- **Split.** Serial, enumeration-only, final chunk and combined completion call the assembler at `1605,1823,1850,1946`. The worker's empty-queue finish passes state at `worker.py:1636–1642`. Continuations are queued at `q_search.py:1598–1601,1809–1819,1927–1942`.
- **Complete input.** The old loop at base `q_search.py:1936–1949` and the new loop at `1951–1953,1993–2028` sort filenames, drop blank lines and add exactly one final newline for nonempty output. One-shot and piece formatting also remain unchanged. A complete legacy split without records intentionally loses cache reuse.
- **Two writers.** [`q_search.py:823–840`](../../muse-resume/pipeline/q_search.py#L823) uses unique temporary files and atomic replacement. Two valid writers leave one whole file. A reader with an open file can finish reading the older generation. Atomic replacement alone says nothing about its coverage.
- **Export during finish.** [`worker.py:1443–1466`](../../muse-resume/pipeline/worker.py#L1443) snapshots before background upload. Cleanup at `q_search.py:2071–2076` can remove parts. With current records, a missing recorded part or extra file refuses assembly. The all-current control reproduced that refusal.

### What refusal leaves behind

Refusal cannot revoke a file B0 already opened.\
The existence check and open are also separate, so removal between them can raise an error instead of triggering immediate fallback.

At `q_search.py:1988–1993` an empty manifest with no directory returns quietly and leaves an old file.\
With an existing empty directory it publishes an empty file even if the split counts lines.

At `2016–2027` removal errors are swallowed.\
A late refusal can also remove a concurrent valid publication, costing a fresh search.\
Directory listing errors or invalid text during recording can interrupt processing before cleanup at `1965–1970,1993`.

**Repair.** Use a single validated read for each hit and handle unreadable or missing files as misses.\
Avoid unconditionally unlinking another writer's generation.\
Distinguish proven zero output from absent records.

**Is a read check necessary?** Yes, with the current shared paths and resumable state.\
Even a new writer can publish bad input, so checking only its file hash cannot repair these failures.

Once writers enforce coverage, a clean namespace limited to those writers and atomic, immutable files would suffice under a trusted-storage assumption.\
Without that guarantee, validate at consumption as well.

### Piece queue

The distributed reader checks the bytes it actually filters.\
It has stronger protection against accidental replacement after publication.

**Coverage.** [`cluster/piece_queue_dynamo.py:1437–1464,1491–1529`](../../cluster/piece_queue_dynamo.py#L1437) requires tree coverage, reads the recorded blobs, checks counts and rejects duplicate lines.\
[`cluster/piece_store.py:1127–1180`](../../cluster/piece_store.py#L1127) checks stored bytes against their digests.

**Writers.** [`piece_worker.py:1195–1213,1321–1328`](../../muse-resume/pipeline/piece_worker.py#L1195) checks the tree and builds both forms from the same lines.\
The local copy precedes the final lease check at `1004–1016`.\
Lines `1037–1047` upload the compressed object before publishing the summary.

**Reader.** Lines `533–544,941–975,1093–1107` compare the fetched blob's hash and line count with A1's summary, then filter that blob.\
A missing or mismatched blob falls through to seeding B0.\
A racing upload cannot silently substitute different bytes under the old digest.

**Residual risk, by inspection.** Lines `505–510` reopen a mutable piece after filtering.\
A replacement with the same count and different unique lines can pass the check at `cluster/piece_queue_dynamo.py:1304–1315` and acquire a valid storage digest.\
Verify the producer digest before commit or return the original bytes.

**Upgrade risk, by inspection.** On restart, `piece_worker.py:1491–1504` can assemble an open cell.\
At `280–329`, matching roots with a different enumeration version bypass child validation.\
The new blob name uses the current version at `529–530`.

An old tree with matching roots but different exclusions could then be labeled current.\
Reject incompatible producer identities before either write.\
I did not establish that such a tree exists in a live queue.

## Related resume risks

Two earlier concerns affect checking the lines even when the final cache is complete.\
They are separate from the three reproduced publication and reuse failures.

- **Changed order.** At `q_search.py:994–1002,1047–1052`, a one-shot restart can skip a new first line after equal-length reordering. Bind progress to trace, version, mode and ordered content as the split filter does for content at `722–728`.
- **Short chunk.** At `q_search.py:1741–1744,1837–1850`, a shortened slice can retire the whole check. Verify its expected length and source digest before retiring it or requeue the source.

## Computer-assisted checks

I ran `python3 -m unittest analysis.test_qcache_complete` in WSL.\
All 18 tests passed in 0.041 seconds of reported test time.

On Windows, `python -` ran the review helper's `cache()` assertions and compared actual file bytes from both revisions.\
All four comparisons matched across split and one-shot writes with mixed nonempty and blank input, then with empty input.

The tests at [`analysis/test_qcache_complete.py:88–182,185–224,250–276`](../../analysis/test_qcache_complete.py#L88) cover complete output, damage after recording, serial completion and a simulated child.\
I also changed one function at a time in memory and reran that file.

| Disabled check | Failures |
| --- | ---: |
| Cursor refusal | 1 |
| Digest comparison | 2 |
| `apply_spec_outcome` recording | 0 |
| `apply_enum_outcome` recording | 0 |

[`analysis/astra/a15_17_review_check.py:49–81`](../../analysis/astra/a15_17_review_check.py#L49) now asserts refusal but only comments on B0's fallback.\
The independent probe used real merge functions, `CheckpointSync.snapshot`, `pull_if_further`, a memory-backed queue and a stub filter.

**Add regression cases** that assert both the published bytes and what B0 actually does.

- **Upgrade.** Seed an old empty file and an old completed hit. Repeat with a mixed-version export missing the old worker's contribution.
- **Replacement.** Substitute an equal-count piece before recording, before saved reuse and after recording. Include conflicting repeat tags and a unique wrong line in the piece queue.
- **Completion.** Exercise both parallel merges, a resumed piece, the last check chunk and the worker's empty-queue finish.
- **Races.** Interleave two writers, refusal, export and cleanup. Include failed removal, an empty directory with positive totals and disappearance between lookup and open.
- **Fallback.** Assert the standalone `B0` mode actually runs on a miss. Compare complete output with the base bytes, including blank and zero-line pieces.

## Merge decision

Hold the merge after `t=14` until the writers bind original output to complete coverage and readers reject unverified files and saved hits.\
Rerun the failure cases before relying on the change.

**Measured scope.** Only local synthetic tests ran.\
No live race, cloud store, production checkpoint, real grid search, performance comparison or `t=14` result was tested.\
This review makes no new mathematical exclusion claim.
