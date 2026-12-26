# Granular Work: Split-at-Cursor and Shared Pieces

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

Status: Part A is implemented, in a different shape than designed. Part B has its record layer built and measured; running work through it is still a design.
Written 2026-12-21 from the t=12..13 run; this note was added afterwards.

## Update: what is on `main`

* **Part A (sections 2.1 to 2.3) is done.**
  PR #58 (merged 2026-12-21) added `_continue_specs` and prefix depth up to E6 in `muse-resume/pipeline/q_search.py`.
  Its tests are in `analysis/test_split_deep.py`.
  The "zero `split` attempts" count in section 1 is from before that PR.
* **It differs from sections 2.2 and 2.4.**
  `main` fixes E1 to E_D at the cursor, where D is the smaller of the cursor length and the depth (`PISOT_SPLIT_DEPTH`, default 6).
  It then queues one resume piece at that prefix, plus one range piece per level for the siblings after the cursor.
  It does this on every resume.
  There is no "keep cores fed" rule and no `PISOT_SPLIT_AFTER_RESUMES`.
* **Section 2.6 is PR #261.**
  It adds the `split_at_cursor` shadow ledger event: parent hash, cursor length, split depth and child hashes.
* **Part B: the record layer is built, running work through it is not.**
  `cluster/piece_store.py` (#263) reads and writes piece records safely.
  `cluster/piece_store_dynamo.py` (#268) does the same in DynamoDB.
  The test-run mirror and `cluster/audit_cell.py` (#266, #301) copy and check the records.
  The mirror runs in test runs only; no search reads these records yet.
* **The records live in DynamoDB, not S3.**
  They are items in the table `pisot-pieces` (`us-east-1`), called inside Python over one open connection.
  The `aws` command line is never used for records: on the nodes it started a program per call, about 9.7 s per piece.
  Large data files may still go to S3 later; that is the one place the command line would be acceptable.
* **Measured on a real run** (a laptop far from the table, two small cells, `piece-mirror-3` and `piece-mirror-4`):
  the mirror cost the search under 0.1 s in total;
  one writer took 0.54 s per record and finished about 80 s after the search;
  four writers with one write per piece took about 0.19 s of writer time per record and kept up with the search.
* **Measured on a node in the table's region** (`aws-east1`, job `dynamo-latency-1`, PR #307):
  3.9 ms per write and 2.8 ms per read, with no throttling in 180 writes.
  The laptop in Egypt needs about 190 ms per record, so most of that cost looks like distance (inferred, not separately measured).
* **The table allows 25 write units per second for the whole fleet** (the always-free size), and no test has shown that this is enough.
  A write unit pays for 1 KB of one item, so that is about 25 KB of records per second, not 25 pieces per second.
  The probe's 253 to 418 writes per second were short bursts on an idle table, not a sustained rate.
  Section 3.0.1 says what is and is not known.
  Sections 3.2, 3.3 and 3.7 below were written for S3 and are read with the notes in section 3.0.
* **Sections 3 and 4 otherwise still describe the plan as written.**
  Re-check them against the current queue, leases and claim order before building.

## 1. Problem

Work is shared between nodes one **cell** (case, t, δ, L) at a time. Inside
a cell the worker already breaks the search into hundreds of **pieces**
(specs: ranges on E1, E2, E3). Two things stop that finer grain from
helping:

1. **Pieces never leave the node.** A cell's piece queue lives in its local
   checkpoint (`q_search_checkpoint/split_*.json`). The S3 queue only knows
   whole cells. Stealing only happens when a lease expires (30 min with no
   heartbeat), so a working node never gives anything up. On 2026-12-21
   gcs-cent1 sat idle while 14 t=13 cells were split across three AWS nodes.
   The run's end is set by whichever node drew the most expensive cells.
   The estimate was east1 at 10-15 h and the others at 5-9 h, then idle.
2. **Hard pieces became serial.** When a piece hits the time limit
   (`ENUM_Q_MAX_SEC`, about 110 s), enum_q prints a `RESUME_CURSOR` and the
   worker re-queues the *same* piece with that cursor. A piece that has a
   cursor is never split again (`_split_spec` is skipped when
   `_spec_resume(spec)` is set). Tonight's shadow ledgers record about 3,000
   `resumed` attempts and **zero** `split` attempts. A hard piece is
   therefore one core grinding 110 s at a time. Near the end of a cell,
   cores go idle once fewer hard pieces remain than workers. It also makes
   "done/total pieces" overstate progress: in the last hour east1's B13 δ1 L7
   made 217 attempts and finished none.

The size of a piece cannot be known in advance. That is fine: the standard
fix is to split a piece **when it proves big**, which the code already does
for pieces without a cursor. Part A applies the same idea to pieces with a
cursor. Part B lets any node run any open piece.

Do A first. It is small, it helps on a single node at once, and it turns
"resume" into an ordinary split, which makes Part B simpler.

---

## 2. Part A: Split at the resume cursor

### 2.1 What the cursor means (from enum_q.c)

- Every level of the depth-first search walks E ascending (`for E=E_start;
  E<=Emax; E++`; E1 has its own loop with the same rule).
- On timeout at depth n, enum_q records `resume_out = (E_1 .. E_n)`. The
  node at `E_n` has **not** been processed yet: the time check runs before
  `E_[n]=E`.
- On resume, each level k ≤ n starts at `c_k`. Levels above the deepest
  continue inside the prefix. The deepest level starts *at* `c_n`, inclusive.

So the work left in a piece with cursor c = (c1..cn) is exactly:

- for each level k < n: siblings `E_k > c_k` under prefix (c1..c_{k-1}), and
- at level n: `E_n ≥ c_n` under prefix (c1..c_{n-1}).

These sets are disjoint and are taken in that order.

### 2.2 The split

A spec can pin or limit E1, E2, E3. For a resumed piece with ranges
`[lo1,hi1],[lo2,hi2],[lo3,hi3]` and cursor c of length n, replace it with up
to four disjoint pieces:

| piece | E1 | E2 | E3 | resume |
|---|---|---|---|---|
| P1 | `[c1+1, hi1]` | `[lo2,hi2]` | `[lo3,hi3]` | none |
| P2 (n≥2) | `[c1,c1]` | `[c2+1, hi2]` | `[lo3,hi3]` | none |
| P3 (n≥3) | `[c1,c1]` | `[c2,c2]` | `[c3+1, hi3]` | none |
| P4 | prefix pinned to c1..c_min(n,3) | | | original cursor if n>3 |

For n ≤ 3 the deepest pinned level is inclusive and no cursor is needed:
the whole subtree at `c_n` is unprocessed. Drop any piece whose range is
empty. Use `_emax` where a bound is open (`hi=None`), as `_split_spec` does.

P1-P3 are plain range pieces. If they time out later, `_split_spec` halves
them as usual. P4 is the rest of the subtree under a single fixed
(E1, E2, E3) prefix.

### 2.3 Going deeper than E3

P4 can still be large. Splitting it again needs ranges on E4 and beyond.
Extend the spec to an optional `prefix` (values pinned for levels 1..m),
plus a range at level m+1. enum_q needs per-level `elo/ehi` beyond 3. That
is a small, contained C change (the resume path already handles up to 60
levels). Phase A2; A1 works without it.

### 2.4 When to split

Splitting on every timeout adds overhead: more queue entries, and the
prefix walk repeats on each re-entry. Policy:

- **Keep cores fed.** If the number of runnable pieces on the node (across
  its active cells) is below `workers`, split the next piece that times out.
- **Cap serial chains.** Otherwise, split a piece on its 3rd consecutive
  resume (`PISOT_SPLIT_AFTER_RESUMES`, default 3).
- Never split pieces in `pending_atomic` (true atomics); keep the existing
  doubled-timeout retry.

### 2.5 Correctness

- **Coverage:** P1..P4 partition the remainder defined in 2.1. Nothing is
  lost or counted twice, provided spec ranges at levels 1..3 are the same
  `E_[1..3]` levels the DFS uses. **Verify** that enum_q's `elo[k]/ehi[k]`
  for k=2,3 apply at DFS depth k.
- **Results:** the Q set and survivors are unions over leaves, so a split
  cannot change them. Node counts can differ by a few prefix re-entries.
  Do not use node counts as a parity check.
- **Parity test (must pass before merge):** pick 3-4 finished cells with
  heavy resume chains (e.g. t=12 A1 L5, B1 L6). Run each (a) as today, and
  (b) with split-at-cursor forced on every timeout and on a deliberately
  short `ENUM_Q_MAX_SEC`. Q sets (sorted lines, sha256) and survivor sets
  must be identical. Do the same with `analysis/cube-pair/bench/parity.py`'s
  approach.
- **Checkpoint compatibility:** old checkpoints hold resume specs; they keep
  working and get split the next time they time out. No enum version bump
  is needed for A1. A2's spec format needs a version-tolerant reader.

### 2.6 Measurement

Add a `split_at_cursor` event to the shadow ledger (parent hash, children
hashes, cursor depth). Success means: `resumed` chains longer than 3 become
rare, and idle cores near the end of a cell drop to about zero.

Estimated size: about a day of work plus the parity run.

---

## 3. Part B: Shared pieces through S3 (stored in DynamoDB)

This part lets any node run any open piece of any active cell.
It matters because the run's end is then set by the largest piece, not the largest cell.

### 3.0 What changed since this was written: DynamoDB, not S3

This section explains how to read the S3 words below.
The design is the same; only where the records live changed.

* **An "S3 object" is now a table item.**
  `pieces/<cell>/<rest>` is the item with `pk = pieces/<cell>` and `sk = <rest>`.
  For a test run the `pk` is prefixed with `test-runs/<run id>/`, so runs with different ids never meet.
* **`If-None-Match: *` is now a conditional put** (`attribute_not_exists(pk)`).
  Exactly one writer wins, and the loser reads the winner back.
* **A finished piece is one item.**
  Its small data files are inside the record (record version 2, base64, each checked by sha256, size and line count).
  A record over 400 KiB falls back to separate data items, and a data file too big for one item is marked `data_skipped` so the audit says "could not check".
  Version 1 records (data in separate items) stay valid.
* **Nodes cannot delete items.**
  Records are write-once, so a test run's items stay in the table.
* **Request volume is bounded by the table, not by price.**
  The table allows 25 write units per second for the whole fleet, shared by every node.
  A write unit pays for 1 KB of one item, so a record with 30 KB of data costs 30 units (section 3.0.1).
  The writers slow down when the table pushes back.

### 3.0.1 Are 25 write units per second enough?

This section says what we know about the table's limit and what we do not.
It matters because a throttled table slows the mirror today and would slow the search itself once the search runs through it.
The open question is issue #312.

**Known**
* The table `pisot-pieces` is set to 25 write units and 25 read units, the always-free amount.
* A finished piece is one write.
* DynamoDB charges one write unit for each 1 KB of the item written, rounded up.
  A record with 30 KB of inline data costs 30 units, and one at the 400 KiB limit costs about 400.
* So 25 units per second is about 25 KB of records per second.
  It is not 25 pieces per second unless every record is under 1 KB.
* Every node and every test run shares the one table.
* From a node next to the table a write of a 1 KB item takes about 4 ms.

**Measured, but not a sustained rate**
* A probe of 60 writes finished in 0.24 s on one writer (253 per second) and 0.14 s on eight (418 per second).
* An idle table may spend saved-up capacity, for a short time, above its set rate.
* The probe wrote 1 KB items only, and the laptop test wrote small records (its whole run folder is 256 KB), so neither tried a large record.
* So these numbers show the code is fast, not that the table can carry that rate.

**Not known**
* The real piece rate of t=14 and t=15 cells on cloud nodes.
* How many nodes write at once.
* How big a finished-piece record is for t=13 and t=14 pieces (their data files are compressed lists of Q lines and survivors).
* How long the table keeps giving more than 25 write units per second under a steady load.

**A rough ceiling, not a measurement**
* Pieces per second is at most about cores divided by piece timeout, if most pieces run to the timeout.
* 5 nodes of 32 cores with a 120 s timeout: about 1.3 per second.
* The same with a 20 s timeout: about 8 per second.
* Pieces that finish early are shorter and more numerous, and roots records add writes, so the real rate can be higher.
* The laptop test, with a 20 s timeout on small cells, made about 4.5 pieces per second.

**What a throttled table does**
* The mirror (test runs only): its writers slow down, then its queue fills, then records are dropped and counted.
  The search stays correct, and the audit reports the cell as incomplete.
* Running the search through the table (not built): the table would sit on the critical path, so throttling would slow the search itself.

**How to settle it, in a later test**
* Read the piece rate per node from the records of the t=13 runs and earlier test runs.
* Run a sustained write test, for example `cluster/dynamo_latency.py --n 500`, on one node and then on several.
  It drains the saved-up capacity and slows every other user of the table while it runs.
* Then choose: keep 25 write units, raise them (it costs money), or batch writes.

### 3.1 Goal

Any node with an idle core can run any open piece of any active cell.
The run's end is then set by the largest single *piece*, not the largest
cell. With Part A, pieces stay small.

### 3.2 S3 layout (under the existing queue prefix)

```
cells/claims/<cell>.json        coordinator lease (today's cell claim)
cells/done/<cell>.json          finished cell record (today's done/)
pieces/<cell>/open/<pid>.json   spec of a runnable piece
pieces/<cell>/claims/<pid>.json piece lease {host, session, ts}
pieces/<cell>/out/<pid>.json    piece outcome -- the single commit record
pieces/<cell>/data/<pid>/q.txt.gz         Q lines (for A1->B0 qcache)
pieces/<cell>/data/<pid>/surv.jsonl.gz    survivors with LLL status
qcache/<t>_<L>_<mode>.txt.gz    assembled A1/B0 cache
```

`pid` is the spec's content hash (sha256 of the sorted JSON, 16 hex). It is
already used to name Q part files, so names are deterministic and duplicate
runs collide safely.

### 3.3 One commit object per piece

A piece ends with exactly one `out/<pid>.json`, written with
`If-None-Match: *`. It is one of:

- `{"kind":"done", "nodes":..., "Q_count":..., "surv":..., "files":[...] , "sha256":{...}}`.
  The data files are uploaded first; `out` is written last and names their
  hashes.
- `{"kind":"split", "children":[pid...], "cursor":..., "reason":"timeout|resume_cap|feed_cores"}`.
  Children are written to `open/` *after* the `out` commit. A crash between
  the two is repaired by the coordinator, which re-creates missing children
  from the split record.

If two nodes run the same piece after a lease expiry, the first commit wins
and the loser discards its result. enum_q is deterministic, so either
result is correct.

### 3.4 Roles

- **Coordinator** (holds the cell lease; the same heartbeat as today):
  - publishes the cell's initial pieces (the `load_or_init_split` queue),
  - repairs half-finished splits,
  - assembles the cell when every leaf is done,
  - runs recertification of undecided survivors,
  - writes `cells/done`.
  If it dies, its lease expires and any node can take the coordinator role.
  No piece work is lost.
- **Workers** (every node): fill idle cores with pieces. Order:
  1. pieces of cells this node coordinates (locality: Q parts are local),
  2. open pieces of other cells, choosing the cell with the most remaining
     open pieces,
  3. claim a new cell and become its coordinator.

  The cell window shrinks to something small (2-3 cells per node), because
  pieces, not cells, now spread the load.

Piece leases are short (TTL 10 min, heartbeat every 2 min) because attempts
are about 110 s. Cell leases keep the 30 min TTL.

### 3.5 Assembly and the coverage proof

The coordinator walks the piece tree from the initial root set. Each node
must have an `out` record: `split` leads to its children; `done` is a leaf.
The cell is complete only if every path ends in `done`. It then:

1. downloads leaf data, merges Q lines and survivors (the same union as
   `_assemble_qcache` and `_append_survivors` do locally),
2. checks each file against the sha256 in its `out` record,
3. writes `cells/done/<cell>.json` with the usual result row, plus
   `coverage: {roots_sha256, leaves, splits, nodes_total}`,
4. for A1 cells, uploads the assembled qcache so the B0 twin can run on any
   node. Today B0 is reserved on the A1 node only for locality.

Add `cluster/audit_cell.py`. It re-derives coverage from the S3 records
independently and recomputes the Q-set hash. Run it on every finished cell
before results count toward the proof.

### 3.6 Migrating cells in flight

A cell with a local checkpoint can switch at a clean stop. The coordinator:

- uploads its finished work as one synthetic leaf: the aggregate Q parts and
  survivors, recorded as `done` for a `prior` pseudo-piece,
- publishes the remaining queue (including resume specs) as open pieces.

The root set is then `{prior} ∪ remaining`. Feature flag
`PISOT_PIECE_QUEUE=1`; with it off, today's path is unchanged.

### 3.7 Cost and request volume

Each piece attempt costs about 5 S3 requests (claim, heartbeats, out, data
puts). With about 32 attempts per node every 110 s, that is roughly 5,000
requests per node-hour: under $0.05/h at S3 PUT prices. Data is modest. The
largest finished t=13 cell (B13 δ1 L5) had 194k Q lines and 185k survivors,
a few MB gzipped. Idle nodes list `open/` prefixes only when they have idle
cores, at most every 30 s.

### 3.8 Failure cases

| case | handling |
|---|---|
| node preempted mid-piece | piece lease expires; another node re-runs the attempt (≤110 s lost) |
| duplicate run after expiry | `If-None-Match` on `out`; loser discards |
| crash between split commit and child publish | coordinator recreates children from the split record |
| corrupt or partial data upload | sha256 mismatch at assembly; re-run that leaf |
| coordinator lost | cell lease expires; next node resumes assembly from S3 state |
| clock skew | leases compare S3 object `LastModified`, not the node clock (change from today) |

### 3.9 Testing

- Unit: extend `cluster/test_s3_queue.py`'s fake client to the piece layout.
  Cover the commit races, split repair and assembly coverage.
- Parity: one small finished cell (t=10 or t=11) run on 1 node vs 3 nodes
  sharing pieces. Q set and survivors must be identical, and `audit_cell.py`
  must pass.
- Chaos: kill a worker mid-piece and kill the coordinator mid-assembly.
  Confirm completion with identical results.
- Dashboard: show per-cell open/claimed/done piece counts and a node-based
  progress estimate instead of done/total pieces.

Estimated size: several days to a week, mostly testing.

---

## 4. Expected effect on the t=12..13 tail (2026-12-21 numbers)

| setup | remaining wall time (est.) |
|---|---|
| today (cell-level, no rebalancing) | 10-15 h, set by east1 |
| Part A only | same total; fewer idle cores at each cell's tail |
| Part A + B, 4 nodes | about 5-8 h (total work ÷ fleet rate) |

The estimate scales t=12 per-cell costs by the measured t=13/t=12 ratio
(6-9.5×), against a ledger-measured rate of 14.6-16.0B nodes/h per node.
The gain grows with t: at t=14+ single cells will be several times larger,
and cell-level scheduling will leave most of the fleet idle at the tail.
