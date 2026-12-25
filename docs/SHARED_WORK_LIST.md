# Shared work list

This note designs a shared list of independent items that many nodes work through together.\
It matters because today a multi-node sweep is dealt out by hand, and the stage 2 runs lost work that way.

A prototype exists: `cluster/work_list.py`, tested offline by `cluster/test_work_list.py`.\
Nothing in the job runner, `cluster/node/job_loop.py`, `cluster/ops/job.py` or `cluster/jobs.py` uses it.\
It has never touched the real table.

## What it is for

This section says what problem the list fixes.\
It matters because the design is only worth building if it fixes a real, repeated loss.

Today a program job runs on one node (`docs/JOBS.md`, "Program jobs").\
A sweep over many nodes is dealt by hand: one job per node, each pinned with `--node` and given its own shard file (`docs/T14_T15_MULTINODE_PLAN.md`, "How the work is split and checked").

What that cost in stage 2 (numbers from `docs/T14_T15_MULTINODE_PLAN.md`, "Stage 2 and the claims check"):

* The first three jobs, `certsearch-stage2-1` to `-3`, all ended `INCOMPLETE` at the 150-minute cap.\
  35 of 96 cells were finished.
* The 61 unfinished cells were dealt out again as `certsearch-stage2b-1` to `-3`.\
  One ended `INCOMPLETE` with 11 cells unfinished, and one stopped at 7 of 23 steps when its node was powered off.
* About 27 cells were never searched.
* Two jobs, `certsearch-stage1a-1` and `certsearch-fin-1`, held different copies of 10 cells, so the claims check needed `--first-wins`.

The fix is a flat list of the shards.\
Each item gets a lease, which means "this item is mine until a stated time".

Each item also gets one write-once result.\
Any node takes the next free item, so a slow node simply takes fewer.\
An item nobody finished stays visibly open instead of vanishing.

## What an item is

An item is one unit of work that does not depend on any other item.\
It matters because every rule below relies on that: two runs of one item must be harmless to every other item.

* **An item has an id and a payload.**\
  The id is 1 to 128 characters from letters, digits, `.`, `_` and `-`.\
  An example is `t14.c2.L5.m017.a1`, built from t, case, L, mask and `A_1`.

  The payload is small JSON, at most `MAX_PAYLOAD_BYTES` = 4096 bytes, saying what to run (for example the path of a shard file inside the commit).
* **An item never changes.**\
  `add_items` writes it once.\
  Adding the same id with the same payload again does nothing, and a different payload is refused (`ItemConflict`).
* **An item has one of four states,** derived from its records:

| State | What the records say | Can be claimed? |
|---|---|---|
| `open` | no `lease/<id>` record | yes |
| `leased` | lease not past its expiry plus margin | no |
| `expired` | lease past its expiry plus margin, no seal | yes, attempt + 1 |
| `done` | a `done/<id>` record, normally with a seal | never |

* **The result of an item may differ between two runs.**\
  The first stored result stands.\
  Section "Results and what an audit can see" says why that is safe.

## Records and keys

The list lives in the existing DynamoDB table `pisot-pieces`, as three kinds of record per item.\
It matters because the names fix what can be read cheaply and what nodes can write.

The partition key is `pk = [<namespace>/]pieces/wl.<list>`, where `<list>` is the list id.\
The optional `<namespace>` is the store's namespace, such as `test-runs/<run id>`.\
The sort key `sk` and the attributes are:

* `sk = item/<id>`: the item, write-once.
  * binary attribute `b` = `{"id", "payload"}` as JSON
  * written by `put_if_absent`
* `sk = lease/<id>`: the lease, updated in place by `update_item`.
  * `o` (string): owner, such as `<node>/<worker>`
  * `a` (number): attempt number, 1 at the first claim, +1 at every later claim
  * `x` (number): expiry, in milliseconds since 1970
  * `n` (string): a random nonce, used to recognise our own claim when a reply is lost
  * `f` (number): the seal, present once the item has a result
* `sk = done/<id>`: the result, write-once.
  * binary attribute `b` = the result record as JSON (see "Results and what an audit can see")
  * written by `put_if_absent`

* **Why `pieces/wl.<list>`:** the piece store maps `pieces/<cell>/<rest>` to `pk = pieces/<cell>`, `sk = <rest>`.\
  Naming a list as the cell `wl.<list>` reuses `put_if_absent`, `get_bytes`, `list_names` and the namespace rule unchanged, without editing `cluster/piece_store_dynamo.py`.\
  The cost is that lists share the `pieces/` partition namespace with cells, hence the `wl.` prefix (open question 6).
* **Why three records and not one:** the item and the result are written once and never updated.\
  The lease is the only record that changes, and it stays under 100 bytes, so one write unit covers it and a scan of all leases is cheap.
* **Nothing is ever deleted.**\
  The node role has no `DeleteItem` permission, so a finished list stays in the table until someone removes its namespace.\
  A lease is given back by setting its expiry to 0 (`release`), never by deleting it.

## The item lifecycle

This section follows one item from creation to its result.\
It matters because each step is one conditional write, and every race is decided by the table, not by a node.

```
add_items          claim                  finish
  open  ---------> leased ---------------> done
    ^                |  lease expires + margin
    |                v
    +---- takeover: claim again, attempt + 1
```

1. **Add.**\
   `add_items` puts `item/<id>` for every id not yet present (`put_if_absent`).\
   It first reads the list and refuses the whole call, before writing anything, if one id exists with a different payload.
2. **Claim.**\
   `claim` is one `update_item` on `lease/<id>`.\
   Its condition is `attribute_not_exists(a) OR (x < :cut AND attribute_not_exists(f))`, where `:cut` is the claimant's clock minus the margin.\
   It sets `o`, `n` and `x`, and adds 1 to `a` (`if_not_exists(a, 0) + 1`).\
   Of any number of simultaneous claimants exactly one passes the condition.
3. **Renew.**\
   `renew` is one `update_item` setting `x` to now + the lease length.\
   Its condition is `o = <me> AND a = <my attempt> AND attribute_not_exists(f)`.\
   If the condition fails, the lease is lost: `renew` returns `False` and the worker must stop.
4. **Finish.**\
   `finish` writes `done/<id>` with `put_if_absent`: `'written'` for the first, `'exists'` for any later one.\
   It then sets the seal `f` on the lease, so nobody claims the item again.
5. **Takeover.**\
   A claim that finds an expired, unsealed lease takes it and raises the attempt.\
   Because it might have raced a finisher, it reads `done/<id>` once; if a result is there it seals the lease and returns "done" instead of running the item (`healed` counter).
6. **Release.**\
   A worker that stops cleanly calls `release`, which sets `x = 0` under the same owner and attempt condition, so the next claimant needs no wait.

The result record, not the seal, is the truth.\
The seal only saves other workers from claiming a finished item.\
If a finisher dies between the two writes, `status(deep=True)` still sees the result, and the next claim heals the seal.

## Lease rules, clock skew and double ownership

A lease says how long an item is reserved, and clock skew is the difference between two nodes' clocks.\
It matters because DynamoDB gives a condition no clock of its own, so the nodes must judge expiry themselves, and the design must stay correct when they are wrong.

### How expiry is judged

* **Decision:** a lease may be taken when `expiry < claimant's clock - margin`.\
  The clock is the claimant's own (`time.time()`); the margin `skew_s` defaults to 60 seconds.
* **Why not the server's time:** the older S3 queue (`cluster/s3_queue.py`) compared the object's `LastModified`, a time set by S3.\
  A DynamoDB condition cannot read the service's time, so that trick does not carry over.\
  `docs/GRANULAR_WORK_DESIGN.md` section 3.8 still lists "leases compare `LastModified`"; that row cannot be done on DynamoDB, and this decision replaces it.
* **Why not the table's TTL feature:** it deletes items lazily, up to a long delay, and a result must never be deleted.
* **Defaults (assumed, not tuned):** lease 900 seconds (15 minutes), renewed every 300 seconds, margin 60 seconds.

### What a wrong clock can do

* **A claimant's clock is fast:** it may take an item before the owner's lease is really over.\
  The cost is duplicate work, nothing else.
* **A claimant's clock is slow:** it waits longer than needed.\
  The cost is delay.
* **The owner's clock is wrong:** it computes its own expiry from its own clock, but it judges "still mine" only from the table's answer to `renew`.\
  A wrong clock there only changes how soon it asks.

With the defaults, an owner whose renewals fail stops by itself 600 seconds after its last confirmed renewal.\
`trusted()` turns false then, as `cluster/s3_queue.py` does at two thirds of the lease.\
A claimant may not take the item before 960 seconds after that renewal, on its own clock.

So if the two clocks differ by less than about 360 seconds, the old owner has already stopped when the new one starts.\
Whether the nodes' clocks are that close is assumed, not measured (open question 8).

### When two nodes both think they own an item

This can happen when a worker is frozen or cut off, its lease expires, a second node takes over, and the first wakes up.\
The rules then are:

* **The first owner's renewal fails.**\
  Its condition names attempt 1, the table holds attempt 2, so `renew` returns `False` and the worker is told to stop.\
  The attempt number is the fencing token: a number that tells the table which holder is current.
* **Both may still finish.**\
  `finish` does not check the lease.\
  The first `put_if_absent` wins and the second gets `'exists'`.
* **The record says who won.**\
  A result written by attempt 1 while the lease is at attempt 2 shows as `superseded` in `audit()`.\
  It is still a valid result, because the item is deterministic or re-checked (next section).
* **The loser throws its work away.**\
  Files kept elsewhere are named by item and attempt, so two runs never overwrite each other.

## Results and what an audit can see

A result is the one stored answer for an item.\
It matters because the proof rests on knowing exactly which run produced which answer.

* **The result is write-once.**\
  The first `put_if_absent` of `done/<id>` wins, and nothing can replace or delete it.
* **For sweep items the two runs may differ.**\
  The downstream claims check re-checks every certificate.\
  So whichever result is stored gets checked.

  A lost or never-finished item has no result and shows as a gap (open, leased or expired in `status()`), never as a false exclusion.\
  A duplicated item changes nothing but the `finish_exists` counter and the `superseded` flag.
* **The result record holds:**
  * `v` (record version, 1), `list`, `item`
  * `owner` and `attempt`: who produced it, and which claim
  * `finished_ms`: the finisher's clock
  * `program`: caller's dict, meant for the program commit, the binary's sha256 and the `CERTSEARCH_*` switches
  * `result`: any JSON, small
* **Bigger results (design only, not built).**\
  The record would carry a pointer instead: `{"file": {"uri": "s3://<bucket>/<path>", "bytes": N, "sha256": "<hex>"}}`.\
  The file is named by item and attempt, and the auditor checks its size and sha256 before trusting it.\
  A record over the item limit (400 KB) raises `ItemTooLarge` before anything is written.
* **`audit()` reports,** for each finished item: owner, attempt, the last attempt seen on the lease, `superseded`, `program` and whether the lease is sealed.\
  It reads every result body, so it costs about the total result size divided by 4 KB in read units.
* **`status(deep=True)`** also lists the `done/` records, which finds a result whose seal is missing.\
  It reads the bodies too (DynamoDB charges for the item read, not the part projected).

## Write cost in write units

DynamoDB charges one write unit per 1 KB written, rounded up.\
It charges one read unit per 4 KB read strongly consistent.

The table `pisot-pieces` allows 25 write units and 25 read units per second for the whole fleet, so 25 write units is about 25 KB of records per second.\
Whether that is enough for large records is not settled (issue #312; `docs/GRANULAR_WORK_DESIGN.md` section 3.0.1).

### Cost of one item

All figures are ASSUMED sizes with hand arithmetic; the fake counted the same numbers for small records.

| Step | Write units | When |
|---|---|---|
| add the item | 1 | once, under 1 KB |
| claim | 1 | once, +1 per takeover |
| renew | 12 | every 5 min for 60 min |
| result | 20 | a 20,000-byte result in a record of about 20.3 KB |
| seal | 1 | once |
| total | 35 | per item |

* Lease traffic (claim and renewals) is 13 of the 35 units.\
  The result is 20 of them, so its size is what matters.
* A claim that loses still costs at least 1 write unit.\
  This is ASSUMED from how AWS describes conditional writes; it was not measured on this table.

### A worked example

Assumptions, all labelled and none measured:

* A1: 96 items.
* A2: 5 nodes with 32 workers each, so 160 workers, and all 96 items run at the same time.
* A3: each item runs 60 minutes on one worker.
* A4: lease 15 minutes, renewed every 5 minutes.
* A5: result record about 20.3 KB (20 units), payload under 0.2 KB.

Results:

* Whole run: 96 × 35 = 3,360 write units over about one hour.
* Average rate: 3,360 / 3,600 s = about 0.93 write units per second, 3.7% of 25.
* Lease traffic alone: 96 × 13 = 1,248 per hour, about 0.35 per second, 1.4% of 25.
* Heartbeat every 1 minute instead of 5: 96 × 61 = 5,856 per hour, about 1.6 per second.

The average is small; the bursts are not.

* **Start (assumed 300 lost claims plus 96 wins):** about 400 write units in the first seconds, 16 seconds of the whole table.\
  Randomised scan starts exist to keep this down.
* **End, if all 96 results land within a minute:** 96 × 21 = 2,016 write units, 81 seconds of the whole table in 60 seconds.\
  The table will throttle some of these.
* **What a throttled `finish` does:** the store retries 5 times with jittered backoff, about 3 seconds in total, then raises `S3Transient`.\
  A real program must catch that and retry `finish` for minutes, keeping its local result, or the result is lost.
* **Bigger results:** at 200 KB each, 96 results cost 19,200 write units, about 13 minutes of the whole table.\
  Above roughly 50 KB (a guess, not a measured limit) a pointer to S3 is the better record.
* **Reads:** one scan of the lease records is 2 to 3 read units for 96 items, and the item list is read once per node for about 4 read units.\
  If 160 workers each re-scan every 60 seconds while idle, that is about 8 read units per second (a third of 25), so idle workers should share one scan per node, or wait several minutes.
* **The table is shared:** the piece mirror of test runs and the latency probe write to the same table, so their load adds to this.

## Failure cases

This table lists what goes wrong and what the list does about it.\
It matters because each row names a test or says it has none.

| Case | What happens | Effect |
|---|---|---|
| worker dies mid-item | lease expires, next claim takes over | up to 16 min lost |
| node powered off | same | same |
| two claim at once | one wins, one gets "held" | 1 write unit lost |
| claimant clock fast | may take over early | duplicate work only |
| claimant clock slow | takes over late | delay only |
| reply to a claim lost | nonce read back, claim counted once | 1 extra read |
| reply to `finish` lost | read back, same bytes = written | 1 extra read |
| throttled | jittered retry, then `S3Transient` | caller backs off |
| `renew` unanswerable | `S3Transient`; stop at 2/3 lease unconfirmed | item may be taken |
| stale owner finishes first | result accepted, `superseded` in audit | none, re-checked |
| seal write fails | result stands, next claim heals | 1 attempt number used |
| result over 400 KB | `ItemTooLarge`, nothing written | caller uses a pointer |
| payload over 4 KB | `PayloadTooLarge`, nothing written | none |
| id added with new payload | `ItemConflict`, nothing written | none |
| access denied, no table | `DynamoPermanent` at once | job fails loudly |
| item that always crashes | attempt number grows forever | not handled (question 2) |

"Access denied" is raised, never read as "everything is held", the mistake `S3WorkQueue.verify_access` guards against.

## How a program job would use it

This section describes, without building, how a program job would use the list.\
It matters because the library alone changes nothing; the runner has to drive it.

* **An `--items` file:** one JSON line per item, `{"id": ..., "payload": {...}}`, committed in the `runs/<id>` branch beside the program.\
  `job.py start` would read it and pass the list id (the job id) to the nodes.
* **The job spec** would gain the items file, the lease length and a "shared" setting.\
  Today program jobs are `"shared": false`; whether `cluster/jobs.py` can accept a shared program job was not checked.
* **The claim loop** would sit in the runner, not in the program:
  * at job start, call `add_items` (safe to repeat on every node)
  * ask `claim_next()` for an item
  * write its payload to a file and run the program with `{item}` and `{item_out}` in the command
  * renew the lease from a runner thread while the program process is alive
  * on exit status 0, read `{item_out}/result.json` and call `finish`; on failure call `release`
  * stop when `claim_next()` returns nothing and `counts()` shows nothing is leased
* **Why in the runner:** a program that hangs cannot keep its own lease alive, and a program written for one node needs no change beyond reading `{item}`.
* **Stops:** the budget guard and `job.py stop` would call `release` for every held lease before the node powers off.
* **Output:** each item writes under `{out}/<item id>/<attempt>/`.\
  The existing 5-minute copy to S3 then never mixes two runs of one item.
* **Dashboard:** `counts()` gives open, leased, expired and done for the list; per-item rows come from `status()`.
* **Files that would change:** `cluster/ops/job.py`, `cluster/jobs.py`, `cluster/node/job_loop.py` and `docs/JOBS.md`.\
  None is touched by this prototype.

## What carries over, and what is new

The list stands on the piece store and keeps what the older S3 queue already got right.\
It matters because reused code is code that already has tests and a field record.

Reused from `cluster/piece_store_dynamo.py` (imported, not copied):

* the table, region, `namespace` rule and key mapping (`_key`, `_pk`)
* `put_if_absent` with its four outcomes, `get_bytes`, `list_names`
* `classify_dynamo_error`, `DynamoPermanent`, `ItemTooLarge`
* the retry delay (`delay`, `_sleep`), `counters` and `pushback()`
* the in-memory `FakeDynamo` of `cluster/test_piece_store_dynamo.py`, subclassed

Kept from `cluster/s3_queue.py` (`S3WorkQueue`):

* a lease expires if not renewed, and only the owner renews it
* renewal every third of the lease
* a worker stops when renewal is unconfirmed for two thirds of the lease
* a takeover is conditional, so two stealers cannot both win

Changed from `cluster/s3_queue.py`:

* nothing is deleted: `mark_done` there deletes the claim, here a seal is written
* the attempt number is a fencing token; there only a session id was compared
* the claim, the done check and the result are decided by conditions, not by a HEAD request before a PUT
* expiry uses the claimant's clock plus a margin, not `LastModified`
* a result record names owner and attempt, so an audit can see a stale winner

New: `update_item` with a condition, the lease and seal records, `claim_next` with a random start, `status`, `audit`.

## What it deliberately does not do

* **No splitting inside an item.**\
  An item runs whole; Plan B's split at the resume cursor is not here.
* **No `enum_q` coverage tree.**\
  The list is complete when every id has a result; there is no proof about children.
* **No S3 data files.**\
  Results are small inline records; a pointer is described, not built.
* **No retry limit and no priorities.**\
  The attempt number is recorded but nothing acts on it.
* **No heartbeat thread, no job-runner change, no new job type.**
* **No cleanup.**\
  Items stay; cleanup is by namespace, by someone with delete rights.

## Measured and assumed

This section separates what was checked from what was guessed.\
It matters because the numbers above would otherwise read as facts.

Measured by this work:

* The library passes 63 offline tests on an in-memory fake, and 22 deliberate breakages of `cluster/work_list.py` each make at least one test fail.
* The fake's own unit counts match the table in "Cost of one item" for small records.

Nothing new is measured on the real table, the real network or the real nodes.

Assumed:

* the fake behaves like DynamoDB for the expression forms used (a small evaluator written for exactly them, not the real service)
* a failed conditional write costs at least 1 write unit
* item sizes, durations, lease and heartbeat lengths, worker counts and burst shapes in the example
* node clocks within a few minutes of each other
* 25 write units per second is the real limit under load (issue #312 is open)

## Open questions

Each question has my recommendation first.

1. **Lease 15 minutes, renewal every 5, margin 60 seconds?**\
   Recommended: yes for the first run; they are constructor arguments.
2. **Limit on attempts (an item that always crashes)?**\
   Recommended: a limit of 5, after which `status()` shows the item as `failed`; not built.
3. **Who writes the list?**\
   Recommended: `job.py start` from the committed `--items` file.
4. **Claim loop in the runner or in the program?**\
   Recommended: in the runner (section "How a program job would use it").
5. **Where do results over about 50 KB go, and who checks the sha256?**\
   Recommended: S3 under the job's output, checked by the claims step.
6. **Keep `pieces/wl.<list>` as the key, or add a `worklist/` prefix?**\
   Recommended: keep `wl.` now; a prefix needs a one-line change in `split_name`, which this prototype does not touch.
7. **Run a sustained write test on the real table before first use?**\
   Recommended: yes, at the 96-item scale, after you approve it (it slows every other user of the table).
8. **May I check the nodes' clocks (read-only, for example `chronyc tracking`)?**\
   Recommended: yes, before first use.
9. **Add a manifest record (item count and sha256 of the list)?**\
   Recommended: yes, so an audit can say "the list had 96 items".
10. **How often may an idle worker re-scan?**\
    Recommended: one scan per node, every 60 seconds.

## How this relates to Plan B

Plan B is the larger design in `docs/GRANULAR_WORK_DESIGN.md`: cells split into pieces at the resume cursor, shared by all nodes.\
This list is its flat, simple cousin.

* **Same:** records in `pisot-pieces`, write-once results, a lease with heartbeat, duplicates harmless because the first commit wins (sections 3.0 and 3.0.1).
* **Different:** Plan B's pieces form a tree with split records and a coverage proof, and its pieces are created while running.\
  Here the items are fixed at the start and complete when each has a result.
* **Reusable:** Plan B's piece claims, once moved to DynamoDB, need a conditional replacement of a lease; `try_claim`, `renew` and the attempt number show one way.\
  Its section 3.8 clock row would need the decision made here.
* **Same limit:** both spend the one table's 25 write units, so issue #312 matters to both.

Nothing in `docs/GRANULAR_WORK_DESIGN.md` was changed.
