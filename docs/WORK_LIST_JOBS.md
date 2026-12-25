# Work-list jobs

A work-list job is a program job that many nodes do together.\
Today a program job runs on one node.

With a work list, the job has many small items.\
Every node that can take the job takes the next free item, runs the program on it, and records the answer.

This note is a design, not code.\
Nothing here is built.\
It is written so that you can say yes or no to the shape before anyone writes the runner.

The library it would use is already on `main`: `cluster/work_list.py` and `cluster/work_list_s3.py` (design: `docs/SHARED_WORK_LIST.md`).\
The runner and `job.py` do not use it yet.

## What it is for

It puts one kind of work on the nodes in one way: the job list.\
Sweeps over many cases fit it: certificates, checks of saved survivors, a test over many cells.\
A program written for one node needs almost no change: it reads one item and writes one output folder.

It does not replace the proof queue.\
Proof work keeps its own queue of cells (`cluster/s3_queue.py`).

## What you type

```
python3 cluster/ops/job.py start sweep-1 --code runs/sweep-1 --workdir rust/certsearch \
    --program "run_item.py {item} {item_out} {workers}" \
    --items items.jsonl --lease-min 15 \
    --what ... --learn ... --series ...
```

* **`--items items.jsonl`** is a file in the commit named by `--code`.\
  Each line is one item: `{"id": "case-0007", "payload": {...}}`.
* **`{item}`** becomes the path of a file holding that item's payload.\
  **`{item_out}`** becomes the folder the program writes this item's output to.
* **`--lease-min`** says how long a node may hold an item without renewing it (default 15).
* **Without `--items`,** a program job works as it does today, on one node.

## What changes in the job

A job gets three new fields: `items` (the path of the items file), `lease_s` and the existing `shared` set to true.\
Today `cluster/jobs.py` refuses a shared program job (`_check_program`: "a program job is done by one node"), so that check changes.

* **`shared: true` is allowed for a program job only together with `items`.**\
  Without items it stays refused.
* **A work-list job is still always a test:** no proof queue, no cells, no other searcher.
* **The start writes the list once.**\
  `job.py start` reads the items file from the commit and calls `add_items`.\
  No node ever adds items; two writers of different lists can make a list unusable (`docs/SHARED_WORK_LIST.md`, "How a program job would use it").
* **The list id is the job id.**\
  Items live in the table under `wl.<job id>`.
* **Nodes that cannot take it** are left alone as for any job: an older node code, a node not named in `--node`, a node that is not x86-64 is fine for test jobs.

## What a node does

The runner (`cluster/node/program_job.py`) gets a second way to run, beside the one-program way.

1. **Start:** check out the commit, install the pinned packages, open one `WorkList` for the job, and call `require_clock()`.\
   If the clock is skewed or cannot be checked, the node stops and says so.
2. **Claim:** ask `claim_next()` for an item.\
   If it returns none and nothing is leased, the job is finished for this node.
3. **Run:** write the payload to a file and start the program with `{item}` and `{item_out}`.\
   `{item_out}` is `{out}/<item id>/<attempt>/`, so two runs of one item never mix.
4. **Renew:** while the program runs, renew the lease whenever `due()` says so.\
   If `renew` returns false, or `trusted()` is false, stop the program: the item may go to another node.
5. **Finish:** when the program ends, call `finish` with `complete=True` only if the program exited 0 and its own marker (`{item_out}/result.json` with `"complete": true`) says it covered the whole item.\
   Otherwise call it with `complete=False`: the lease is given back and the item's failure count goes up.
6. **Next item,** or back off when the item failed.

The things the runner must do for the guarantees to hold are in `docs/SHARED_WORK_LIST.md`, "Runner requirements".\
This note does not repeat them; the build follows that list.

## Where things are kept

| What | Where |
|---|---|
| items, leases, results | table `pisot-pieces`, under `wl.<job id>` |
| program output | `queue/test-runs/<id>/out/<item>/<attempt>/` in S3 |
| big results (over about 50 KB) | an S3 prefix, with a pointer in the table |

* **Program output** uses the copy that program jobs already have: every 5 minutes and once at the end.
* **Big results** need a place the nodes may write without delete rights.\
  That is the Q12 decision: you chose on 2026-12-25 to wait with the AWS change until the runner exists.\
  The first version can therefore keep results small enough to stay in the table, and refuse a result that does not fit.
* **The table is shared by the whole fleet** at 25 write units per second.\
  The soak run measured about 24 to 25 units per second sustained (issue #312).

  One item costs about 34 write units over its life, by hand arithmetic, not measured on a real run.\
  So 100 items cost about 3,400 units, a few minutes of the table at the limit.

## Stop, start, and a node that dies

* **`job.py stop`:** every node running an item releases its lease (`release`), then stops.\
  The items stay open for the next start.
* **`job.py start` again:** the list is already there; nodes carry on.\
  Items with a result are never claimed again.
* **A node that dies or is reclaimed:** its leases run out after `--lease-min`, and another node takes the items.\
  An item run twice writes a result once; the first result stands (write-once).
* **A program that crashes on an item** gives the item back with a failure count.\
  After 3 failures in a row the item is skipped and the job ends `INCOMPLETE`, not stuck.

## Done, and what you see

* **Done:** every item has a result.\
  `job.py list` shows the job as done.
* **While running:** `job.py list` and `job.py show` show items open, held, done and failed, from `counts()`.
* **The dashboard** shows the job as a test run, with the numbers above.\
  Its grid stays empty unless the program fills it, as for any program job (`docs/JOBS.md`).
* **Cost:** time is labelled `test:<id>` in the cost ledger, as for any program job.

## Checks before the first real use

* **The table:** the node role already has the table policy (`pisot-pieces-table`, no delete).
* **The library on the node:** the work list needs a recent botocore on the node (`PISOT_AWS_LIB=1`, `docs/SHARED_WORK_LIST.md`).\
  Not checked on any node yet.
* **The clock:** `require_clock()` runs at start.\
  The soak run showed an AWS node about 2 microseconds off its time source.\
  Other node types were not measured.
* **A one-node test first,** as a program job through `job.py`, with its own proposal (node, time, cost) for your OK.\
  Then two nodes, to see an item taken over.

## What is not in this note

* **Making jobs the only way to run work** (removing `PISOT_MODE`, the test settings file, `PISOT_HOLD`, and turning `test.sh` into a front for `job.py`).\
  The steps are in `docs/JOBS.md`, "What is left before jobs are the only way".\
  They change real nodes and are separate pull requests, each with its own approval.
* **Big results in S3,** until the Q12 decision is taken up again.
* **Several items at once on one node.**\
  The first version runs one item at a time per node, with the program using all cores (`{workers}`), as program jobs do today.

## Questions for you

Each has a recommendation.

1. **One item at a time per node?**\
   Recommended: yes.\
   It keeps the first version simple and the program uses the node's cores.
2. **Results kept small in the first version?**\
   Recommended: yes.\
   A result that does not fit in a table record is refused with a clear message.\
   Big results wait for the S3 permission.
3. **Who decides an item is complete?**\
   Recommended: the program, through `result.json` with `"complete": true`, plus exit status 0.
4. **Failure cap per item?**\
   Recommended: 3 failures, then the item is skipped and the job ends `INCOMPLETE`.
5. **Lease length?**\
   Recommended: 15 minutes, renewed every 5.

## Order of work

1. This note, reviewed.
2. `cluster/jobs.py` and `job.py start --items` (the spec and the one-time `add_items`), with tests, no node.
3. The runner's claim loop in `program_job.py`, tested on the fake table.
4. A one-node test, then a two-node test, each as a program job with its own proposal.
