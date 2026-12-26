# Shared work list

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

This note designs a shared list of independent items that many nodes work through together.\
It matters because today a multi-node sweep is dealt out by hand, and the stage 2 runs lost work that way.

A prototype exists: `cluster/work_list.py`, tested offline by `cluster/test_work_list.py`.\
Large results go to S3 through `cluster/work_list_s3.py`, tested by `cluster/test_work_list_s3.py`.\
Work-list jobs use it: `cluster/node/work_list_runner.py` is the runner (`docs/WORK_LIST_JOBS.md`).\
Nothing else does yet, and it has never touched the real table.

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
* **The list is complete only when its manifest says so.**\
  `add_items` writes the items one at a time and a `manifest/list` record last.\
  The manifest holds the item count and a sha256 over the sorted ids and payloads.

  Until it exists and matches the items present, `claim`, `claim_next`, `status`, `counts`, `list_open` and `audit` raise `ListIncomplete`.\
  So a program that died after 50 of 96 items cannot be mistaken for a finished 96-item list.
* **An item has one of four states,** derived from its records:

| State | What the records say | Can be claimed? |
|---|---|---|
| `open` | no `lease/<id>` record | yes |
| `leased` | lease not past its expiry plus margin | no |
| `expired` | lease past its expiry plus margin, no seal | yes, attempt + 1 |
| `done` | a `done/<id>` record, normally with a seal | never |

* **A failure count rides along.**\
  Each item also has `failures`, the number of attempts that ended `complete=False`.\
  It is separate from the attempt number, which grows at every claim (see "Lease rules").

* **A result is stored only if the program says it is complete.**\
  An item that ran out of time or was stopped early has no result; it goes back to open.\
  See "Results and what an audit can see".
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
* `sk = manifest/list`: the manifest, write-once.
  * binary attribute `b` = `{"v": 1, "n": <item count>, "sha256": "<hex>"}` as JSON
  * written by `put_if_absent`, after the last item
* `sk = lease/<id>`: the lease, updated in place by `update_item`.
  * `o` (string): owner, such as `<node>/<worker>`
  * `a` (number): attempt number, 1 at the first claim, +1 at every later claim
  * `x` (number): expiry, in milliseconds since 1970
  * `n` (string): a random nonce, used to recognise our own claim when a reply is lost
  * `f` (number): the seal, present once the item has a result
  * `fs` (number set): the attempt numbers that ended incomplete; its size is the failure count
* `sk = done/<id>`: the result, write-once.
  * binary attribute `b` = the result record as JSON (see "Results and what an audit can see")
  * a large result is not in it: the record holds a `pointer` to an S3 object (see "Large results")
  * written by `put_if_absent`

* **Why `pieces/wl.<list>`:** the piece store maps `pieces/<cell>/<rest>` to `pk = pieces/<cell>`, `sk = <rest>`.\
  Naming a list as the cell `wl.<list>` reuses `put_if_absent`, `get_bytes`, `list_names` and the namespace rule unchanged, without editing `cluster/piece_store_dynamo.py`.\
  The cost is that lists share the `pieces/` partition namespace with cells, hence the `wl.` prefix (open question 6).
* **Why three records and not one:** the item and the result are written once and never updated.\
  The lease is the only record that changes.\
  It is about 150 bytes with a namespace in the key (the fake counted 84 without one), so one write unit covers it and a scan of all leases is cheap.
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
   `add_items` takes the whole list.\
   It first reads what is present and refuses the call, before writing anything, if one id exists with a different payload or the table holds an item the call does not list.

   It then puts `item/<id>` for each missing id (`put_if_absent`), and last the manifest.\
   After a crash midway, the same call again writes the missing items and the manifest.

   With a manifest already present, any call whose items differ (extra, missing or changed) raises `ListComplete`.
2. **Claim.**\
   `claim` is one `update_item` on `lease/<id>`.\
   Its condition is `attribute_not_exists(a) OR (x < :cut AND attribute_not_exists(f))`, where `:cut` is the claimant's clock minus the margin.\
   It sets `o`, `n` and `x`, and adds 1 to `a` (`if_not_exists(a, 0) + 1`).

   Of any number of simultaneous claimants exactly one passes the condition.
3. **Renew.**\
   `renew` is one `update_item` setting `x` to now + the lease length.\
   Its condition is `o = <me> AND a = <my attempt> AND attribute_not_exists(f)`.\
   If the condition fails, the lease is lost: `renew` returns `False` and the worker must stop.
4. **Finish.**\
   The caller must say `complete=True` or `complete=False`; there is no default.\
   With `complete=True`, `finish` writes `done/<id>` with `put_if_absent`: `'written'` for the first, `'exists'` for any later one.\
   It then sets the seal `f` on the lease, so nobody claims the item again.

   With `complete=False` it writes no result, gives the lease back (expiry 0) and adds the attempt number to `fs`; the item is open again and `'incomplete'` is returned.
5. **Takeover.**\
   A claim that finds an expired, unsealed lease takes it and raises the attempt.

   Because it might have raced a finisher, it reads `done/<id>` once; if a result is there it seals the lease and returns "done" instead of running the item (`healed` counter).
6. **Release.**\
   A worker that stops cleanly calls `release`, which sets `x = 0` under the same owner and attempt condition, so the next claimant needs no wait.\
   Because a released item is claimable at once, a runner whose program keeps failing must back off itself, using `failures`.

The result record, not the seal, is the truth.\
The seal only saves other workers from claiming a finished item.\
If a finisher dies between the two writes, `status(deep=True)` still sees the result, and the next claim heals the seal.

Claiming is also safe when the reply to a claim is lost.\
Every claim writes a random nonce.

If the reply is lost, or the condition fails after botocore resent the call (`RetryAttempts` above 0 in the error), the claimant reads the lease back and counts the claim as won when owner and nonce are both its own.

The same read-back guards `finish` and `add_items`: an `'exists'` whose stored bytes equal ours is `'written'`.\
Without it, a claim that landed and lost its reply would look like "held by someone else" and the item would sit idle for a lease length.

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
* **The owner's clock is behind:** it writes expiry from its own clock, so others see a lease that ends early.\
  Behind by more than 660 seconds, others can take the item between two renewals.\
  Behind by more than 960 seconds, the lease is already expired when it is written, and any claimant takes it at once, so that owner never keeps an item.
* **A claimant's clock is far ahead:** the same numbers apply from the other side.\
  Ahead by more than 960 seconds, it takes every lease it looks at.

With the defaults, an owner whose renewals fail stops by itself 600 seconds after its last confirmed renewal.\
`trusted()` turns false then, as `cluster/s3_queue.py` does at two thirds of the lease.\
A claimant may not take the item before 960 seconds after that renewal, on its own clock.

So if the two clocks differ by less than about 360 seconds, the old owner has already stopped when the new one starts.\
Whether the nodes' clocks are that close is assumed, not measured (open question 8).

Neither kind of wrong clock gives a wrong result.\
Results are write-once and audited, so the damage is duplicated work, items that bounce between nodes, or an item that a node cannot hold.\
A node with a clock off by minutes could waste a whole run this way.

The guard in the next section turns a bad clock into a loud stop.

**The owner's own timers take the older of two ages.**\
`due()` and `trusted()` measure the age of the last confirmed renewal on the monotonic clock (`time.monotonic`, which ignores clock steps) and on the wall clock, and use the larger.

The expiry written to the table stays wall time, since other nodes must compare it.

A step back of the wall clock cannot extend trust, because the monotonic age still counts.\
A suspended virtual machine can stop the monotonic clock, but the wall clock jumps over the suspend, so the owner sees the age and stops.

A step forward of the wall clock makes the owner stop early, which costs a little work and nothing else.

The monotonic clock is not guaranteed to count through a suspend, so it is not the only one used.\
The tests `MonotonicTimers` cover a step back, a step forward and a suspend.

### The clock-skew guard

The guard compares the node's clock with DynamoDB's and stops the node when they differ too much.\
It matters because a bad clock otherwise shows up only as wasted work, hours later.\
It was decided on 2026-12-25 (open question 9: yes).

**Where the samples come from.**\
Every DynamoDB reply carries an HTTP `Date` header, in RFC 1123 form (`Fri, 25 Dec 2026 13:47:01 GMT`), with a resolution of one second.\
The library reads it from `ResponseMetadata.HTTPHeaders.date` on every call it already makes: claim, renew, finish, scan, read.

A thin wrapper around the store's client (`_Tap`) hands each response to every `WorkList` that uses the store.\
Only calls that return a response are sampled (not `can_paginate` or `get_paginator`).

Nothing else about the calls changes, and no extra call is made, except one read in `check_clock()` and the refresh described under "When the samples are old".

**How the estimate is formed.**\
The node writes down its own clock when it sends a call and when the reply arrives.\
The header says the server's clock read `D` (rounded down) when it wrote the reply, so it really read something from `D` up to `D + 1`.

The moment it wrote the reply lies somewhere between the send and the arrival.

Call the offset the node's clock minus the server's, so a positive offset means the node is ahead.\
Then the offset lies in this interval:

```
[ sent - (D + 1) ,  received - D ]
```

* **The estimate** is the middle of the interval.
* **The error bound** is half its width: (call duration + 1 second) / 2.\
  A call that took 4 seconds gives a bound of 2.5 seconds, and the bound of a single sample is never smaller than 0.5 seconds.\
Folding several samples (next bullet) can narrow it below that.
* **Several samples** are folded together: the newest, and older ones that agree with it (their intervals overlap), by taking the overlap.\
  The overlap is narrower than any single sample, if the offset did not change.\
  A sample that disagrees stops the folding, so after a clock is fixed the newest sample alone counts.
* **Window:** the last 16 samples are kept, and a sample older than 300 seconds (monotonic clock) is not used.
* **The bound is not the whole error.**\
  It assumes the server's `Date` is true and that the offset stayed constant between the samples used.\
  A sample taken while the node's clock was being stepped is dropped if the clock ran backwards during the call, and otherwise trusted.

**What the guard does.**\
It acts only when the estimate is certainly over the limit: `|estimate| - bound > limit`, where the limit defaults to 30 seconds (`skew_limit_s`).\
So the measurement's own error never causes a refusal.

A node 31.4 seconds ahead is refused on a quick call (bound 0.5), but not on a call that took 4 seconds (bound 2.5), where the guard cannot be sure; the next quick call settles it.

| Operation | If the clock is off | Why |
|---|---|---|
| `claim`, `try_claim`, `claim_next`, `iter_claim` | raises `ClockSkew`, writes nothing | a bad clock would write wrong expiries |
| `renew` | returns `False`, writes nothing | the owner must stop |
| `trusted()` | returns `False` | the owner stops without a call |
| `release` | allowed | gives the item back |
| `finish` | allowed, records the estimate | results are write-once and audited |

* **Why an error and not "nothing to claim":** a worker that gets `None` from `claim_next` reads it as "the list is finished" and leaves quietly.\
  `ClockSkew` (a `RuntimeError`) cannot be mistaken for that, so the existing API style of raising for refusals (`ListIncomplete`) is kept.
* **Why `renew` returns `False` and does not raise:** the worker's loop already stops on `False`.\
  The lease is not lost in the table, so `lease.lost` stays `False` and `lease.skewed` is set; the lease runs out by itself or is released.
* **Why `finish` is never refused:** refusing would throw away finished work.\
  The record carries `skew` (`estimate_s`, `bound_s`, `samples`, or `null` when unknown), and `audit()` shows it per item, so an auditor can see which results came from a node with a doubtful clock.
* **Recovery:** when the clock is fixed, the next sample disagrees with the old ones, the estimate follows it, and claims work again.

**When the samples are old.**\
A node that made no call for 300 seconds has no fresh sample, for example a worker that waits after a `ClockSkew` before it asks again.

That must not pass it, so a guarded call (`claim`, `try_claim`, `claim_next`, `iter_claim`, `renew`, `trusted()`) first takes a fresh sample with `check_clock()` and then decides.\
Each such refresh counts `skew_stale`.

* **A refresh costs one read of the manifest** (about 1 read unit), and happens at most once per 300 seconds of idleness.\
  A refresh that brings no sample is not repeated within 5 seconds.
* **`claim_next` checks again** after the scan and before each claim, because the scan's own reads bring fresh samples and a skewed verdict may only appear then.\
  A node whose clock stepped between two calls is stopped before it writes.
* **`trusted()` makes a call in this one case.**\
  If that call cannot be answered, `trusted()` falls back to the lease timers and does not raise; `renew` would fail the same way.
* **Found by review:** before this rule, a node an hour fast took over a live lease right after a 301-second wait, and only its next call was refused.\
  The test `StaleSamples` reproduces that and checks the lease is unchanged.

**When the clock cannot be told.**\
A node that has never had a usable sample (no `Date` header, for example behind a proxy that removes it, or a header that does not parse) cannot be judged.

It is allowed, as without the guard, and each guarded operation counts `skew_unknown`.\
Each bad header counts `skew_bad_samples`.

This differs from "stale": a stale node had samples once and is asked again; a node with no header at all makes no extra calls.\
A node whose refresh brings no header counts both `skew_stale` and `skew_unknown`.

`check_clock()` makes one cheap read (the manifest) purely to take a sample and returns `skew_state()`: `status` is `ok`, `skewed` or `unknown`, with `estimate_s`, `bound_s`, `samples`, `used`, `age_s` and `limit_s`.

The runner must call `require_clock()` once at start, before the first claim (see "Runner requirements").

It takes the same sample and returns the state when it is `ok`.\
It raises `ClockSkew` when the state is `skewed`, and also when it is `unknown`.\
The user decided on 2026-12-25 that the start fails closed (open question 11).

A step of the wall clock (an NTP step, a resume from suspend) moves the wall clock against the monotonic one.
A sample taken before a step of more than 2 seconds is not used, so the state is `unknown` and the next guarded call asks again.


* Only one refresh runs at a time; a second thread waits for its answer instead of passing as `unknown`.
* A refresh that gets no answer (a read that times out) is not counted as tried: the next call asks again at once.
* Only a refresh whose own reply had no `Date` header at all arms the 5 second rate limit; after one that brought a sample, or one spoiled by a step of the clock, the next call asks again at once.
  A reply without a header on another thread, or a call that timed out there, does not count.
* Threads that waited for a refresh which then got no answer fail at once, instead of repeating the failing read one after another.
  They fail with the same kind of error: `DynamoPermanent` if the refresh was refused (access denied), otherwise `S3Transient`.
* `trusted()` never waits behind another thread's refresh; it answers from the samples it has.
* Known limit: a step of the clock that lands inside the refresh read itself leaves that one call `unknown`, so it is allowed; the next call asks again.
* A sample whose call saw a step of the wall clock is thrown away (`skew_bad_samples`).

Only the start is fail-closed: a node that has had samples and later gets none is still counted and allowed (`skew_unknown`), after the refresh described above.

The counters are `skew_refusals`, `skew_stale`, `skew_unknown` and `skew_bad_samples`.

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

**Attempts and failures are different counts.**\
The attempt number grows at every claim, including after a clean `release` or a stop, so it cannot tell a crashing item from a busy fleet.\
A cap on attempts would fail items that never crashed.

So the attempt stays only a fencing token, and failures are counted apart in the set `fs`, by `finish(complete=False)` and `release(failed=True)`.\
A crash that never reaches `finish` is not counted; only the runner knows an exit status.

## Results and what an audit can see

A result is the one stored answer for an item.\
It matters because the proof rests on knowing exactly which run produced which answer.

* **The result is write-once.**\
  The first `put_if_absent` of `done/<id>` wins, and nothing can replace or delete it.\
  So a result must never be written for an item that was only partly searched: it would win forever.
* **The caller says whether the result is complete.**\
  `finish(..., complete=True)` only when the program ended normally and says it covered the whole item.\
  A run that hit its time cap, was stopped, or exited 0 with a partial answer passes `complete=False`, and nothing is stored.
* **For sweep items the two runs may differ.**\
  The downstream claims check re-checks every certificate.\
  So whichever result is stored gets checked.

  A lost or never-finished item has no result and shows as a gap (open, leased or expired in `status()`, and in `audit()['gaps']`), never as a false exclusion.\
  An item that was never added is caught by the manifest, which fixes the item count before any claim.

  A duplicated item changes nothing but the `finish_exists` counter and the `superseded` flag.

* **The result record holds:**
  * `v` (record version, 1), `list`, `item`
  * `owner` and `attempt`: who produced it, and which claim
  * `complete`: always `true` in a record written by this library
  * `finished_ms`: the finisher's clock
  * `program`: caller's dict, meant for the program commit, the binary's sha256 and the `CERTSEARCH_*` switches

  * `result`: any JSON, small
* **Bigger results go to S3 (see "Large results").**\
  The record then holds `pointer` and `result` is `null`.\
  Without a results store, a record over the item limit (400 KB) raises `ItemTooLarge` before anything is written.
* **`audit()` returns `rows`, `gaps` and `reasons`.**\
  Each row is a finished item: owner, attempt, the last attempt seen on the lease, `superseded`, `complete`, `program`, `pointer` and whether the lease is sealed.

  `gaps` lists every item that is not a finished answer: no result at all, a result whose `complete` is not `true` (a record written by other code), or a pointer whose S3 object fails its check.\
  `reasons` says why, per id.

  It reads every result body, so it costs about the total result size divided by 4 KB in read units.
* **`status(deep=True)`** also lists the `done/` records, which finds a result whose seal is missing.\
  It reads the bodies too (DynamoDB charges for the item read, not the part projected).

## Large results

A result over about 50 KB goes to S3, and the done record holds a pointer to it.\
It matters because a DynamoDB item holds at most 400 KB and every KB written costs a write unit on a table the whole fleet shares.\
The code is `S3Results` in `cluster/work_list_s3.py`.

The user decided on 2026-12-25 that this is how large results are kept (open question 5).

### What goes where

* **Up to the threshold:** the result stays inline in the record, as before, and S3 is not called.\
  The threshold is a constructor argument, `threshold`, default 50,000 bytes of JSON text.
* **A larger JSON result:** its JSON text goes to S3, the record has `result` `null` and a `pointer`.
* **A `bytes` or a file result** (an `os.PathLike`): always goes to S3, whatever its size, with the `content_type` given to `finish` (default `application/octet-stream`).
* **A `WorkList` without a results store:** large JSON stays inline up to the 400 KB item limit, and a `bytes` or file result is refused with `ValueError` before anything is written.

The pointer is a JSON object with six fields:

| Field | Holds |
|---|---|
| `s3_uri` | where the object is |
| `sha256` | hash of its bytes, hex |
| `size` | its length in bytes |
| `attempt` | the lease attempt that made it |
| `owner` | the owner that made it |
| `content_type` | `application/json` or what the caller gave |

### Where the objects live

* **The location is never in the code.**\
  It is the constructor argument of `S3Results` (`s3://<bucket>/<prefix>`), or the environment variable `WORKLIST_RESULTS_URI` through `S3Results.from_env()`.
* **The key** is `<prefix>/wl.<list>/<item>/a<attempt>-<first 16 hex of the sha256>`.\
  So two attempts never share a key, and a repeat of the same upload meets its own object.
* **The client is injectable.**\
  Without one, `make_client()` builds a boto3 client.\
  It needs a botocore that knows `IfNoneMatch` and `ChecksumSHA256` on `put_object`, or it raises `ResultStoreError`.\
  There is no fallback to the `aws` command.
* **On the nodes** the stock apt botocore predates S3 conditional writes (see the header of `cluster/piece_store_dynamo.py`).\
  The repo pins a newer library in `cluster/node/aws_lib.txt` (`boto3` 1.45.3, `botocore` 1.45.8), installed by `cluster/node/aws_lib.py` when `node.env` has `PISOT_AWS_LIB=1`.\
  `run.sh` then sets `PISOT_AWS_LIB_DIR`, and importing `cluster/s3_queue.py` (which `piece_store.py`, and so `work_list_s3.py`, already does) puts that folder first on the path.

### Order of a write

`finish(..., complete=True)` does these steps, in this order:

1. **Measure.**\
   Bytes are hashed in chunks of 1 MiB; a file is read in chunks and never loaded whole.\
   Above `max_put_bytes` (default 5 GiB, S3's limit for one request) it raises `ResultTooLarge` before anything is sent.\
   Multipart upload is not built.
2. **Upload** with one `put_object` and `IfNoneMatch='*'`, so an existing object is never replaced.\
   The call carries `ChecksumSHA256`, so S3 itself rejects bytes that do not match the hash (a file that changed after it was measured).
3. **Check the size** with `head_object`; it must equal the size sent.
4. **Write the done record** with `put_if_absent`, carrying the pointer.

If step 1, 2 or 3 fails, no record is written and the error is raised.\
The record is the truth, so an object nobody points to changes nothing.

### When something goes wrong

| Case | What happens | Record |
|---|---|---|
| upload refused (access, bad hash) | `ResultStoreError` | none |
| throttled or 5xx until tries run out | `S3Transient` | none; call `finish` again |
| reply lost, object landed | read back: size and sha256 equal | written |
| `412` on our own key | the same read-back | written |
| other bytes at our key | `ResultStoreError` | none |
| size from `head_object` differs | `ResultStoreError` | none |
| record write fails after the upload | the error is raised, the object stays | none |
| another finisher won | `finish` returns `'exists'` | theirs stands |

* **The read-back** is a `head_object` for the size, then a streamed `get_object` that compares the sha256.\
  A throttled reply (`503 SlowDown`) is not read back, because nothing landed.
* **An orphan** is an object no record points to: from a finisher that lost the race, or a record write that failed and was never repeated.\
  It is harmless, and `pointer_orphaned` counts the race losers.

  Nothing here deletes anything, because the node role has no delete right on this prefix.\
  (It does have one under `queue/`, so the prefix is the choice.)\
  A person with the right can list `<prefix>/wl.<list>/` and remove what no pointer names (that tool is not built).
* **A repeated `finish`** after a failed record write uploads the same bytes to the same key, gets `412`, reads it back, and goes on.\
  That costs one extra read of the object.

### Reading and checking

* **`fetch_result(item)`** returns the result: the stored value when inline, the object when a pointer.\
  It reads the object in chunks and compares the size and the sha256 with the pointer.\
  A mismatch raises `ResultCorrupt`; a read that fails raises `S3Transient` (undecided, not corrupt).\
  JSON content comes back parsed, anything else as `bytes`.
* **`verify_results()`** checks every pointer in the list without keeping the bytes, and returns `{'checked': n, 'problems': {item: reason}}`.\
  `audit()` runs the same check, and a bad pointer becomes a gap with a reason.\
  `audit(verify_pointers=False)` skips the S3 reads.\
  `verify_pointers` has no default: every caller of `audit()` must choose, and `audit()` without it raises `TypeError`.
* **What each choice of `verify_pointers` costs:**
  * `False`: DynamoDB reads only (about the total record size divided by 4 KB in read units), no S3 calls, seconds.\
    Pointers are listed but not checked, so a missing or damaged object is not found.
  * `True`, and `verify_results()`: one streamed `get_object` per pointer, so the S3 bytes read equal the total size of all large results, and the time grows with those bytes (not measured).\
    For the stage 2 shape, about 36 GB over 96 items, one call reads 36 GB.
  * **Transfer charges** apply when the reader is outside the bucket's region or in another provider (a Google or Oracle node reading AWS S3): the data-transfer-out price per GB (not looked up).\
    From a node in the table's region the data stays in the region.
  * **Where to run it:** on a node in the table's region, never on the user's laptop, because of the slow uplink and the cost of pulling gigabytes over it.\
    Run it once per result set at the claims step, not in a loop.
* **The reasons are:**\
  `object missing`, `missing or no permission to tell (403)`, `N bytes found, M recorded`, `more than the N bytes recorded`, `sha256 differs from the pointer`, `unreadable (...)`, `malformed pointer`, `address is outside this results store` and `points to S3 but this WorkList has no results store`.
* **A 403 is not "missing".**\
  Real S3 answers 403, not 404, for a key that is not there when the role may not list the bucket (`s3:ListBucket`).\
  So a 403 on a read is reported as `missing or no permission to tell (403)`: still a gap, never a pass, but the reason does not claim more than is known.

  It is not retried.\
  A 403 while checking the size right after an upload, or while reading back after a lost reply, raises `ResultStoreError`.

* **A pointer is only followed inside the store's own prefix.**\
  A record changed to name another bucket, or a path with `..`, is refused without a read.
* **The claims step must call `verify_results()` (or `audit()`) before it trusts a pointer.**\
  The library cannot make it.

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
| renew | 11 | every 5 min for 60 min |
| result | 20 | a 20,000-byte result in a record of about 20.3 KB |
| seal | 1 | once |
| total | 34 | per item |

The list also has one manifest record, 1 write unit.

* Lease traffic (claim and renewals) is 12 of the 34 units.\
  The result is 20 of them, so its size is what matters.
* A claim that loses still costs at least 1 write unit.\
  This is ASSUMED from how AWS describes conditional writes; it was not measured on this table.
* A losing duplicate `finish` costs about as many units as the winner's record, plus 1 for the seal.\
  DynamoDB charges a failed conditional write for the item it checked (ASSUMED, at least 1 unit), so a second 20 KB result costs about 21 units for nothing.\
  The fake counts this too (`test_a_losing_duplicate_finish_costs_about_the_winners_size`).
* A lease record is about 150 bytes with a namespace in the key, so every claim, renewal and seal is 1 write unit.\
  A scan of 96 lease records is about 14 KB, so about 4 read units.

### A worked example

Assumptions, all labelled and none measured:

* A1: 96 items.
* A2: 5 nodes with 32 workers each, so 160 workers, and all 96 items run at the same time.
* A3: each item runs 60 minutes on one worker.
* A4: lease 15 minutes, renewed every 5 minutes, which gives 11 renewals in the hour.
* A5: result record about 20.3 KB (20 units), payload under 0.2 KB.

**This example is for small results only.**\
Stage 2 produced about 36 GB over six jobs (`docs/T14_T15_MULTINODE_PLAN.md`), far beyond an item of at most 400 KB.\
For certificate sweeps the real path is results kept in S3 with a pointer in the record; see "Cost of a large result".

Results:

* Whole run: 96 × 34 + 1 = 3,265 write units over about one hour.
* Average rate: 3,265 / 3,600 s = about 0.91 write units per second, 3.6% of 25.
* Lease traffic alone: 96 × 12 = 1,152 per hour, about 0.32 per second, 1.3% of 25.
* Heartbeat every 1 minute instead of 5, lease traffic only: about 96 × 60 = 5,760 per hour, about 1.6 per second.

The average is small; the bursts are not.

* **Start, simulated on the fake (not measured on the real table):** 160 workers start together on 96 open items, all holding the same stale scan.\
  The first version of `claim_next` tried every candidate before it looked again, and the simulation gave 6,200 to 6,900 lost claims, about 4.5 minutes of the whole table.

  It now looks again after 3 lost claims in a row: 244 to 316 lost claims over 30 runs, about 370 to 410 write units in the burst including the 96 wins, 15 to 16 seconds of the whole table.

  The burst also reads about 165 to 195 read units, 7 to 8 seconds of the table's reads, if the 160 workers share one `WorkList` per node.

  If every worker has its own `WorkList`, each one reads the manifest and the item list once, and the burst reads about 640 to 670 read units, 26 seconds of the table's reads (also simulated on the fake).

  The test `Burst` fails if lost claims reach 600.
* **End, if all 96 results land within a minute:** 96 × 21 = 2,016 write units, 81 seconds of the whole table in 60 seconds.

  The table will throttle some of these.
* **What a throttled `finish` does:** the store retries 5 times with jittered backoff, about 3 seconds in total, then `finish` raises `S3Transient`.\
  The library does not wait longer.\
  The runner must keep the result and call `finish` again for minutes (see "Runner requirements"), or the work is lost.

  A second `finish` after the first one landed returns `written` and counts `finish_resent`.
  The stored record is compared with the new one without `finished_ms` and `skew`.
  It must be this worker's, for this attempt, with the same result, program and pointer.
* **Bigger results:** at 200 KB each, 96 results cost 19,200 write units, about 13 minutes of the whole table.

  Above 50 KB a pointer to S3 is used instead (see "Large results"; the limit is a decision, not a measured optimum).
* **Reads:** one scan of the lease records is about 4 read units for 96 items.\
  The item list and manifest are read once per node, about 5 read units.\
  If 160 workers each re-scan every 60 seconds while idle, that is about 10 read units per second (40% of 25), so idle workers should share one scan per node, or wait several minutes.
* **The table is shared:** the piece mirror of test runs and the latency probe write to the same table, so their load adds to this.
* **With a pointer instead of a 20 KB result:** the record is about 0.5 KB, 1 write unit, so an item costs 1 + 1 + 11 + 1 + 1 = 15 write units.\
  96 items cost 1,441 write units in the hour, about 0.4 per second.\
  That is the realistic case for certificate sweeps; the next section counts what it adds on the S3 side.

### Cost of a large result

A large result costs one write unit in DynamoDB, whatever its size, plus requests and bytes on S3.\
The record counts were measured on the fake; the S3 counts are hand arithmetic and ASSUMED.

* **The done record with a pointer** was 521 bytes in the fake (a 40-character commit and a 64-character binary hash in `program`), so 1 write unit.\
  An inline 20 KB result needs 20.
* **S3 requests for one result at `finish`:** 1 `put_object` and 1 `head_object`.\
  If the reply is lost, add 1 `head_object` and 1 `get_object` (the read-back), and the repeat of a throttled call adds its own `put_object`.
* **S3 requests for one check:** 1 streamed `get_object` per pointer, reading the whole object.
* **For 96 items:** 96 `put_object` and 96 `head_object` at the end, and 96 `get_object` for each `verify_results()` or `audit()`.\
  The S3 price per request was not looked up, so no money figure is given.
* **Bytes:** each result is sent once and read once per check.\
  At the 36 GB of stage 2, one check reads 36 GB, so run it on a node, never over the laptop's slow link.
* **Against inline:** 96 results of 200 KB cost 19,200 write units inline and 96 as pointers.

## Failure cases

This table lists what goes wrong and what the list does about it.\
It matters because each row says what it costs and who has to act.

| Case | What happens | Effect |
|---|---|---|
| worker dies mid-item | lease expires, next claim takes over | up to 16 min lost |
| node powered off | same | same |
| two claim at once | one wins, one gets "held" | 1 write unit lost |
| claimant clock fast | may take over early | duplicate work only |
| claimant clock slow | takes over late | delay only |
| clock off by over 30 s | claims refused, `renew` stops owner | loud stop, `skew_refusals` |
| clock off, idle past 300 s | fresh sample taken first, counts `skew_stale` | refused as before the wait |
| clock off, header missing | guard cannot tell, counts `skew_unknown` | allowed, as without the guard |
| claim landed, reply lost | nonce read back, counted once | 1 extra read |
| same, after botocore retry | condition fails; nonce read back | 1 extra read |
| `finish` landed, reply lost | read back, same bytes = written | 1 extra read |
| throttled | jittered retry, then `S3Transient` | runner must retry |
| `renew` unanswerable | `S3Transient`; stop at 2/3 lease unconfirmed | item may be taken |
| stale owner finishes first | result accepted, `superseded` in audit | none, re-checked |
| program ends partly done | `finish(complete=False)`: no result, item reopens | failure count +1 |
| seal write fails, transient | result stands, next claim heals | 1 attempt number used |
| seal write refused | `DynamoPermanent` raised | result is written; fix access |
| `add_items` dies midway | no manifest: claim and status refuse | run `add_items` again |
| list has extra or changed items | `ListComplete` or `ListIncomplete` | nothing wrong is claimed |
| two nodes add different lists | list id becomes unusable | new list id needed |
| result over 400 KB, no store | `ItemTooLarge`, nothing written | give the list an `S3Results` |
| S3 upload refused | `ResultStoreError`, no record | fix access |
| S3 throttled for good | `S3Transient`, no record | runner calls `finish` again |
| record fails after upload | error raised, object stays | repeat meets own object |
| another finisher won | `exists`, our object orphaned | harmless, never deleted |
| pointed-to object gone or changed | gap with a reason in `audit()` | claims step stops |
| S3 answers 403 for a read | gap, reason says it cannot tell | grant `s3:ListBucket` |
| payload over 4 KB | `PayloadTooLarge`, nothing written | none |
| access denied, no table | `DynamoPermanent` at once | job fails loudly |
| item that always fails | failure count grows | no cap built (question 2) |

"Access denied" is raised, never read as "everything is held", the mistake `S3WorkQueue.verify_access` guards against.

## How a program job would use it

This section describes, without building, how a program job would use the list.\
It matters because the library alone changes nothing; the runner has to drive it.

* **An `--items` file:** one JSON line per item, `{"id": ..., "payload": {...}}`, committed in the `runs/<id>` branch beside the program.\
  `job.py start` would read it and pass the list id (the job id) to the nodes.\
  `job.py start` must be the only one that calls `add_items`.

  Two nodes adding different item sets to one list id can leave it unusable: if node B writes a manifest for 95 items while node A is writing its 96th, A gets `ListComplete`, and every node gets `ListIncomplete` from then on.

  Nothing wrong is ever claimed, but nodes cannot delete, so the list id is lost and a new one is needed.

* **The job spec** would gain the items file, the lease length and a "shared" setting.\
  Today program jobs are `"shared": false`; whether `cluster/jobs.py` can accept a shared program job was not checked.
* **The claim loop** would sit in the runner, not in the program:
  * at job start, call `add_items` with the whole list (safe to repeat on every node)
  * ask `claim_next()` for an item
  * write its payload to a file and run the program with `{item}` and `{item_out}` in the command

  * renew the lease from a runner thread while the program process is alive
  * when the program ends, call `finish` with `complete=True` or `complete=False` (see below)
  * stop when `claim_next()` returns nothing and `counts()` shows nothing is leased
* **Why in the runner:** a program that hangs cannot keep its own lease alive, and a program written for one node needs no change beyond reading `{item}`.
* **Stops:** the budget guard and `job.py stop` would call `release` for every held lease before the node powers off.
* **Output:** each item writes under `{out}/<item id>/<attempt>/`.\
  The existing 5-minute copy to S3 then never mixes two runs of one item.
* **Dashboard:** `counts()` gives open, leased, expired and done for the list; per-item rows come from `status()`.
* **Files that would change:** `cluster/ops/job.py`, `cluster/jobs.py`, `cluster/node/job_loop.py` and `docs/JOBS.md`.\
  None is touched by this prototype.

### Runner requirements

These are what the runner would have to do for the guarantees above to hold.\
They matter because the library cannot see the program, only what the runner tells it.

* **Pass `complete=True` only when the program really covered the whole item.**\
  That means exit status 0 and the program's own marker, for example `{item_out}/result.json` with `"complete": true`.\
  A sweep that hits its time cap ends `INCOMPLETE` with exit status 4 (`docs/T14_T15_MULTINODE_PLAN.md`), and a killed program may still exit 0 with a partial file.

  Both pass `complete=False`.\
  The library cannot check this; a wrong `True` is stored forever.

* **Keep the result and retry `finish` when it raises `S3Transient`.**\
  That includes a throttled S3 upload.\
  A result that is a file stays on disk until `finish` returns.\
  The library gives up after about 3 seconds of throttling.\
  The runner keeps the result on local disk and retries for minutes, with a pause, until it gets `'written'` or `'exists'`.
* **Treat `DynamoPermanent`, `ResultStoreError` and `ResultTooLarge` as a stop,** not as something to retry.\
  `DynamoPermanent` is a kind of `S3Transient` in the code (`cluster/piece_store_dynamo.py`).\
  So catch `DynamoPermanent` first, or ask `work_list.retryable(exc)`; a plain `except S3Transient` would retry "access denied" for ever.
* **Handle an error from `claim_next`, `try_claim` and `renew` that `work_list.retryable(exc)` accepts as a short outage,** not as a fatal error.\
  After one failed clock refresh, every thread that waited for it raises the same kind of error at once.\
  The runner pauses a few seconds, asks again, and keeps the program running as long as `trusted()` allows.

  An error that `retryable` refuses (access denied raises `DynamoPermanent`) is a stop, as above.
* **Give every `WorkList` of a job the same results store,** or large results stay inline and `bytes` or file results are refused.
* **Call `verify_results()` in the claims step before trusting any pointer.**\
  Run it on a node: it reads every large result once.

* **Back off after `complete=False`.**\
  The item is claimable again at once, so a program that fails immediately would be claimed again by the same worker in a loop.\
  The runner reads `failures` from `status()` and waits longer as it grows.
* **Renew from the runner,** whenever `due()` says so, and stop the program when `trusted()` is false or `renew` returns `False`.
* **Release every held lease on a stop,** with `release(lease)`.
* **Call `require_clock()` once at start, before the first claim.**\
  It raises `ClockSkew` on `skewed` (stop and tell the user the estimate) and on `unknown` (no usable `Date` header; stop and say so).
* **Handle `ClockSkew`:** stop claiming, release held leases, report the estimate from `skew_state()`.\
  Do not retry in a tight loop; wait for the clock to be fixed.\
  A retry after a long wait is checked again with a fresh sample, so it is refused again if the clock is still wrong.
* **Treat `renew` returning `False` as "stop"** whether `lease.lost` or `lease.skewed` is set.
* **Check on a node, before first use, that large results can work there.**\
  The node needs `PISOT_AWS_LIB=1` in `node.env` and a restart, and the `aws library:` line in the start log must show the folder, not "not available".\
  Then `make_client()` must return a client on that node.

  Without the pinned library it raises `ResultStoreError` ("upgrade botocore") at once, and the job must stop and say so, not carry on without large results.

  This was not checked on any node: the build was offline.
* **Use one `WorkList` per node,** shared by all its workers.

  Each object reads the manifest and the item list once to check them.\
  With one per worker, the 160-worker start burst reads about 640 to 670 read units instead of about 165 to 195 (simulated on the fake).
* **Handle `ListIncomplete`:** wait and ask again for a short while (another node may still be adding the list), then fail loudly.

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

This section lists what the list leaves out on purpose.\
It matters because each omission is a place where the real job needs something else.

* **No splitting inside an item.**\
  An item runs whole; Plan B's split at the resume cursor is not here.
* **No `enum_q` coverage tree.**\
  The list is complete when the manifest matches and every id has a result; there is no proof about children.
* **No multipart upload and no downloads to a file.**\
  One `put_object` holds at most 5 GiB by default, and `fetch_result` keeps the bytes in memory.
* **No removal of orphan objects.**\
  Nothing deletes anything; a person with the right does it later.
* **No cap on failures and no priorities.**\
  The failure count is kept (the set `fs`), but nothing acts on it.
* **No heartbeat thread, no job-runner change, no new job type.**
* **No cleanup.**\
  Items stay; cleanup is by namespace, by someone with delete rights.

## Measured and assumed

This section separates what was checked from what was guessed.\
It matters because the numbers above would otherwise read as facts.

Measured by this work (on the fake, not on the real table):

* The library passes the offline tests in `cluster/test_work_list.py` on an in-memory fake, and each of 64 deliberate breakages of `cluster/work_list.py` makes at least one test fail (40 earlier, 14 for the skew guard, 7 for the stale-sample rule, 2 for `audit()`, 1 for the tap).
* The large-result code passes `cluster/test_work_list_s3.py` against an in-memory fake S3, and each of 22 deliberate breakages of it (record before upload, no sha256 or size check, key reused across attempts, large bodies inline, upload error swallowed and others) makes at least one test fail.
* The fake S3 has no delete call, and a test fails if either module names one, shells out, or holds a `s3://<name>` literal.
* The fake's own unit counts match the table in "Cost of one item" for small records.
* The start burst figures in "A worked example" come from a simulation on the fake with 160 threads.

* The skew guard's arithmetic is tested against a fake server clock that is a known number of seconds away, including the error bound at the limit.

Nothing new is measured on the real table, the real network or the real nodes.

Assumed:

* the real DynamoDB reply carries a `Date` header in `ResponseMetadata.HTTPHeaders.date`, in RFC 1123 form, within a second of the server's clock (botocore's usual shape; the fake builds it, the real client was not run)
* the server's clock is true
* the real S3 accepts `put_object` with `IfNoneMatch='*'` and `ChecksumSHA256` together, answers `412 PreconditionFailed` for an existing key and `400 BadDigest` for bytes that do not match; `piece_store.py` already relies on the `412`, the `BadDigest` is from the S3 documentation and was not run
* a real `head_object` on a missing key gives code `404`, a real `get_object` gives `NoSuchKey`, and the body has `read(n)` and `close()`
* the node role may put, head and get under the results prefix (not checked; it may need a grant, question 12)

* the fake behaves like DynamoDB for the expression forms used (a small evaluator written for exactly them, not the real service)
* the real botocore client reports `RetryAttempts` in the error response of a resent call, as `DynamoPieceStore._note_sdk_retries` reads it; the fake raises such an error, the real client was not run
* a failed conditional write costs at least 1 write unit
* item sizes, durations, lease and heartbeat lengths, worker counts and burst shapes in the example
* node clocks within a few minutes of each other
* 25 write units per second is the real limit under load (issue #312 is open)

## Open questions

Each question has my recommendation first.

1. **Lease 15 minutes, renewal every 5, margin 60 seconds?**\
   Recommended: yes for the first run; they are constructor arguments.
2. **Cap on failures for an item that always fails?**\
   The attempt number cannot be the cap, because it also grows when a worker is merely stopped.\
   The library now counts failures apart (`failures`, the set `fs`); the cap is not built.\
   Recommended: a cap of 5 failures, after which `status()` would show the item as `failed`.
3. **Who writes the list?**\
   Recommended: `job.py start` from the committed `--items` file.
4. **Claim loop in the runner or in the program?**\
   Recommended: in the runner (section "How a program job would use it").
5. **Where do results over about 50 KB go, and who checks the sha256?**\
   Decided by the user on 2026-12-25: S3, with a sha256 and size check.\
   Built in this branch (section "Large results"); the claims step must call `verify_results()`.
6. **Keep `pieces/wl.<list>` as the key, or add a `worklist/` prefix?**\
   Recommended: keep `wl.` now; a prefix needs a one-line change in `split_name`, which this prototype does not touch.
7. **Run a sustained write test on the real table before first use?**\
   Recommended: yes, at the 96-item scale, after you approve it (it slows every other user of the table).
8. **May I check the nodes' clocks (read-only, for example `chronyc tracking`)?**\
   Recommended: yes, before first use.
9. **Build the clock-skew guard?**\
   Decided by the user on 2026-12-25: yes.\
   Built in this branch (section "The clock-skew guard").
10. **How often may an idle worker re-scan?**\
    Recommended: one scan per node, every 60 seconds.
11. **What should a node do when `check_clock()` says `unknown`?**\
    Decided by the user on 2026-12-25: fail closed at start.\
    Built as `require_clock()`; the runner calls it before the first claim.\
    Later in a run, a node that had samples and now gets none is refreshed, and if the refresh brings no header it is counted and allowed.

12. **Which S3 prefix holds the results, and may the node role write there?**\
    Recommended: a prefix of its own, `work-results/`, with `s3:PutObject`, `s3:GetObject` (needed for `head_object` too) and `s3:ListBucket` on that prefix, and no delete.\
    Without `s3:ListBucket`, S3 answers 403 for a missing key, and the audit cannot tell missing from not allowed.\
    Put the job or run namespace in the prefix you pass (for example `work-results/<job>/<run id>`), so two runs never share keys; the list id and item id are already in the key.\
    Decided by the user on 2026-12-25: agreed as the design (put, get and list on one results prefix, no delete).\
    No AWS change has been made; the IAM change needs its own approval.\
    Finding of 2026-12-25: the node identities (role `pisot-s3-status-role`, users `pisot-gcs-queue` and `pisot-oci-node`) already may put, get, list and delete under `queue/*`, so a prefix under `queue/` works without an AWS change but cannot be made delete-proof.\
    The user chose on 2026-12-25 to defer the AWS change until the runner is wired in; then a new inline policy for `work-results/*` (put, get, list, no delete) comes as its own approval card.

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
