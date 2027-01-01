# B0 cache recheck: what is proven and what is open

> [!NOTE]
> **TL;DR:** 36 of the 38 certified B0 cells that copied their answer from the A1 cache were searched again with the cache off. All 36 matched the committed answers. Two cells, `B13.0.7` and `B13.0.8`, are not rechecked, so review item 17 (A.17) stays open for them.

Date: 2027-01-01. Status: record, no code change.

## Why this exists

B0 may filter A1's shared Q-cache instead of enumerating its own tree (`qcache_hit` true in the row). Review item 17 asks whether a cache built by the old code could have dropped a candidate. The switch `PISOT_QCACHE_REUSE=0` (#938) makes A1 and B0 enumerate their own trees. Test jobs use `PISOT_TEST_QCACHE_REUSE=0`.

## What was run

| Job | Rows | Cells |
|---|---|---|
| `b0-recheck-1` | `t≤11` | 29 |
| `b0-recheck-2` | `t=12,13` | 7 |

- **Code:** both ran cache off, at enumerator version 7.
- **`b0-recheck-2` cells:** `A12.1.7`, `B12.0.2`, `B12.0.3`, `B12.0.4`, `B12.0.5`, `B12.0.7`, `B13.0.3`, pinned at `main` `40f4f4af`.
- **Piece queue:** not used. Each node took whole cells. `PISOT_TEST_PIECE_QUEUE` was not set.
- **Results:** stored in the locked bucket under `queue/test-runs/<job>/results`. They are test rows, not proof rows.

## What ASTRA concluded (independent review, 2027-01-01)

- **Strict check:** `check_test_run.py --strict` passed both runs. 36 of 36 cells matched the ledger. 7,314 distinct survivors were compared, including every survivor verdict.
- **Recommended wording:** "Independent cache-off enumeration reproduced the complete distinct survivor set and every survivor verdict in all 36 rechecked cells. No candidate loss attributable to cache reuse was observed."
- **Not shown:** equality of raw Q lists, or correctness in cells that were not rechecked.
- **Lower counts:** 25 of 36 new `Q_count` values fell and 11 stayed equal. A1 enumerates the combined tree and standalone B0 prunes tighter. `B12.0.5` and `B13.0.3` also carried extra historical entries, probably from an old race between dispatch and the cache filter. The current dispatcher blocks that.
- **Counting:** 38 certified cache hits at `t≥8` were found, against 41 stated in `certification-problems.md`. ASTRA counted 43 hits overall, and 5 of them (`B8.0.10`–`14`) are above the certified cap.

## What is still open

| Cell | A1 cost | Old B0 row |
|---|---|---|
| `B13.0.7` | about 1.48M core-s | 140 s, cache copy |
| `B13.0.8` | about 1.28M core-s | 0.09 s, cache copy |

- **Why equal counts are not enough:** the old assembler joined cache files without checking that every expected piece was present. Equal counts cannot tell a complete cache from one where duplicates replaced missing lines.
- **Survivor-only rechecks:** they cannot find a candidate that is missing from the saved list.
- **Decision:** ASTRA recommends a full standalone B0 search of both cells. Ledger certification stays valid under the current bookkeeping rules. Unqualified closure of A.17 waits for these two.

## Estimate for the two cells

- **Basis (measured):** standalone B0 time against the old A1 twin time on four cells.

| Cell | B0 now | A1 then |
|---|---|---|
| `B12.0.2` | 7 s | 38 s |
| `B12.0.3` | 184 s | 1,954 s |
| `B12.0.4` | 1,887 s | 23,913 s |
| `B12.0.5` | 8,042 s | 30,689 s |

- **Ratio:** 0.08 to 0.26 of the A1 time. Applied to the two A1 twins, that gives about 220,000 to 715,000 core-s, or roughly 61 to 200 core-hours.
- **Wall time and price (not measured):** about 6 hours and about $10 on four nodes, or about 24 hours and about $7.50 on one. This is a guess from the earlier quote (`--pick-only`).
- **Risk:** the ratio is not reliable. `B12.0.7` took 26,156 s of B0 time where its A1 twin took about 0 s. A B0 tree can be larger than its A1 twin.
- **Cheaper partial check:** none is known. A check of the cache producer (re-running both A1 twins) would cost about 767 core-hours, 4 to 13 times more.

## Before a `t=14` proof run

- **Node settings:** set `PISOT_QCACHE_REUSE=0` on every existing node disk, and in cluster files used to rebuild nodes.
- **Approvals:** `PROOF-PATH` and `CLOUD-DEPLOY` from Drew.
- **Every worker on the same reviewed build** (pinned).
- **Acceptance:** every A1/B0 row, stored marker and piece summary shows literal `qcache_hit: false` and `qcache_reuse: false`. Check proof origin, commit, enumerator version (now 8), caps version and live exclusions. Keep `B14.1.5` reference-only.
- **Keep test rows out of the ledger.** The certifier compares raw counts across duplicate records.

## Other risks ASTRA named

- **Mixed workers:** an old worker finishing last can leave a marker the new code accepts by existence. Read the stored marker at acceptance.
- **Version stamps:** the certifier checks version agreement from `t=14` but not the cache flags.
- **Checkpoints:** one-shot checkpoints still identify progress by list length. Keep that path outside proof work.
- **Decoupled checks:** can accept a truncated slice as complete. Neither saved run showed check-chunk events.

## What was not checked

- ASTRA used local harness copies checked against `origin/main` `6d15858bc5d1`. It did not authenticate them against the locked bucket, inspect live node disks or check dashboard feeds.
- The cost figures above are estimates.
- Related drafts: #936 (cache design, option F), #942 thread (version stamps and `B14.1.5`).
