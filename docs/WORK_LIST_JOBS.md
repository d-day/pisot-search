# Work-list jobs

A work-list job is a program job that many nodes do together.\
Today an ordinary program job runs on one node.

With a work list, the job has many small items.\
Every node that takes the job takes the next free item, runs the program on it, and records the answer.

The code is built and tested on a fake table.\
It has not run on a real node yet: that needs a test run with its own proposal and your OK.

The library it uses is `cluster/work_list.py` and `cluster/work_list_s3.py` (design: `docs/SHARED_WORK_LIST.md`).\
The claim loop is `cluster/node/work_list_runner.py`; `cluster/node/program_job.py` calls it.

## What it is for

It puts one kind of work on the nodes in one way: the job list.\
Sweeps over many cases fit it: certificates, checks of saved survivors, a test over many cells.\
A program written for one node needs almost no change: it reads one item and writes one output folder.

It does not replace the proof queue.\
Proof work keeps its own queue of cells (`cluster/s3_queue.py`).

## What you type

```
python3 cluster/ops/job.py start sweep-1 --code <commit id> --workdir rust/certsearch \
    --program "run_item.py {item} {item_out} {workers}" \
    --items items.jsonl --lease-min 15 \
    --what ... --learn ... --series ...
```

* **`--items items.jsonl`** is a file in the commit named by `--code`, found from `--workdir`: with `--workdir rust/certsearch` it is `rust/certsearch/items.jsonl`.\
  `job.py start` looks for it, and for the program, in the commit when this clone has the commit, and refuses a name that is not there.\
  Each line is one item: `{"id": "case-0007", "payload": {...}}`.\
  The first version takes at most 2000 items, each payload at most 4096 bytes.
* **`{item}`** becomes the path of a file holding that item's payload.\
  **`{item_out}`** becomes the folder the program writes this item's output to: `{out}/<item id>/<attempt>/`.
* **`--code`** is a full commit id (40 hex digits), not a branch.\
  Every node must run the same code, and a branch can move while the job runs.
* **`--lease-min`** says how long a node may hold an item without renewing it: 10 to 60 minutes, default 15.\
  It is stored as `lease_s`, 600 to 3600 seconds.\
  The least is 10 minutes, because some waits do not renew the lease.\
  A stop waits up to 3 minutes for the program, and a copy of the log takes up to 2.
* **`--item-concurrency N`** (1 to 64, default 1) lets one node claim and run `N` items at once, useful for single-threaded scripts.\
  `{workers}` and `PISOT_WORKERS` are divided as `max(1, cores // N)` per item.\
  Keep the fleet-wide completion rate under ~0.5 items/s so the shared DynamoDB table stays within its 25 write units/s budget (~34 write units per item).
* **`--split-depth N`** (0 to 4, default 0 = never) lets an item's program split itself into child items, up to `N` levels deep.\
  See "Splitting an item" below.\
  Off by default: without it a list reads and writes exactly what it did before.
* **`--big-results s3`** sends a result over 50 KB to S3 and keeps a pointer in the table.\
  Without it a result must fit a table record (under 400 KB); a bigger one fails its item.\
  Off by default.\
  See "Big results" below.
* **Without `--items`,** a program job works as it does today, on one node.

## What changes in the job

A job gets two new fields: `items` (the path of the items file) and `lease_s`.\
`shared` is true for a work-list job and false for any other program job; `cluster/jobs.py` refuses the other combinations.

* **A work-list job is still always a test:** no proof queue, no cells, no other searcher.
* **The list id is the job id.**\
  Items live in the table under `wl.<job id>`.
* **Every node writes the list when it starts the job.**\
  `add_items` is idempotent: an identical list is not written twice, so many nodes may call it.\
  A different list under the same job id is refused (exit status 2), so a changed items file needs a new job id.
* **Older nodes** do not read the new fields and refuse the job as they refuse any newer program job.

## What a node does

`Run.run_list` in `cluster/node/program_job.py` runs the loop after the commit is checked out and the packages are installed.

1. **Start:** read the items file, open one `WorkList` for the job, write the list, and call `require_clock()`.\
   If the clock is skewed or cannot be checked, the node stops with status 1 and says so.
2. **Claim:** read the status of all items and take a free one that has failed fewer than 3 times, in random order.\
   When every item has a result or has failed 3 times, the list is settled and the node is finished.
3. **Run:** write the payload to a file and start the program with `{item}` and `{item_out}`.\
   The program also finds `PISOT_ITEM_ID`, `PISOT_ITEM_ATTEMPT` and `PISOT_ITEM_OUT`.\
   With `--split-depth` it also finds `PISOT_ITEM_SPLIT_LEFT`: how many more times this item may be split.
4. **Renew:** while the program runs, renew the lease whenever `due()` says so.\
   If `renew` says the lease is lost, or `trusted()` is false, the program is stopped and nothing is recorded: the item may go to another node.\
5. **When the program ends,** the same check is made once more, so a node whose lease ran out in that moment records nothing.\
   Whatever the program started in its process group is ended with it, so nothing runs on into the next item.\
   A program that starts a new session (`setsid`) is not reached.
6. **Save:** when the program says the item is complete, its output folder is copied to S3 first.
   * A result is recorded only after that copy worked, so a node that is lost cannot leave an item that counts as done and has no files.
   * The copy is tried again for up to 10 minutes, and the lease is renewed meanwhile.
   * The periodic copy is ended first and the folder is copied with `aws s3 cp --recursive`, so an older background copy cannot land on top of the finished files.
   * If it cannot be made, nothing is recorded and the item is run again; it is not a failure of the item.
   * If `aws` copies what it can but leaves files out (a broken link, a pipe, an unreadable file; exit status 2), that is a failure of the item: it is counted, and after 3 the item is skipped.
   * One try waits up to 2 minutes.\
     A machine shutdown ends the node after 75 seconds, so a copy cut off then leaves the lease to run out by itself.
   * After 3 items in a row whose output could not be copied, the node stops with status 1: it cannot do this job.
   * A failed attempt is not copied before it is reported; its folder goes with the periodic copy.
7. **Finish:** `complete=True` only if the program exited 0 and `{item_out}/result.json` says `"complete": true`.\
   Otherwise `complete=False`: the lease is given back and the failure count goes up.\
   The result is the contents of `result.json`; it must fit in a table record, unless the job has `--big-results s3`.\
   A `"split"` list in `result.json` makes the item a split (next section).
8. **A result that cannot be recorded at once** is kept and sent again, and the lease is renewed meanwhile.
   * It is kept for up to 10 minutes.
   * If the table stays silent, the lease can no longer be trusted after two thirds of its length (about 10 minutes of a 15-minute lease), and the result is dropped then.
   * If the lease turns out to be lost, the result is dropped.
   * If a stop comes first, the lease is given back.
   * A dropped result means the item is run again, by this or another node.
   * A result too big for a record counts as a failure of that item.
9. **Next item,** after a pause that grows with the failures of the item just run.

The rules the loop follows are the "Runner requirements" in `docs/SHARED_WORK_LIST.md`.\
In short: access denied ends the node's work and is never retried, and a short outage is asked again.

## How it ends

| Status | Meaning |
|---|---|
| 0 | every item has a result |
| 78 | some items failed 3 times and were skipped; the job is left alone |
| 75 | stopped on request; held items were given back |
| 1 | the clock or the table failed, access was denied, the program could not be started, or the output of 3 items in a row could not be copied; the job loop tries again, then gives up |
| 2 | refused: no items file, a bad file, or a different list under this job id |

* **Settled** means every item has a result, or has failed 3 times and is skipped.\
  The node writes `{out}/work_list_summary.json` with the status, the counts and the skipped items.
* **Status 78** is what the job loop already reads as "the program ended without a pass": it leaves the job alone at once, `list` shows `GIVEN UP`, and `wait` does not call it complete.\
  The log says `INCOMPLETE` and names the skipped items.
* **`--retry` starts the nodes again,** which is right after a crash or an outage.\
  It does not reset the failures of items: an item that failed 3 times stays skipped, and the nodes end with 78 again at once.\
  Start a new job id with the items that were skipped.
* **Access denied** ends the node's work with status 1 and is never retried; the job loop counts it as a crash and gives up after 3.
* **A node that finds nothing free** because others hold the rest waits and asks again.\
  A held item whose node died becomes free when its lease runs out.
* **`job.py stop`:** a node running an item stops the program, gives the lease back, and exits with 75.\
  A stop that comes while the table does not answer also ends with 75.\
  `job.py start` again: the list is already there and nodes carry on; items with a result are never claimed again.
* **A node that dies or is reclaimed:** its leases run out after `--lease-min`, and another node takes the items.\
  An item run twice records one result; the first result stands.

## Where things are kept

| What | Where |
|---|---|
| items, leases, results | table `pisot-pieces`, under `wl.<job id>` |
| program output | `queue/test-runs/<id>/out/<node>/<item>/<attempt>/` in S3 |
| summary of a node's end | `queue/test-runs/<id>/out/<node>/work_list_summary.json` |
| canonical winning results | `queue/test-runs/<id>/out/<node>/winning_results.jsonl` |
| log and start record | `queue/test-runs/<id>/<node>.program.log` and `<node>.program.json` |
| child items of splits | table `pisot-pieces`, under `wl.<job id>`, `child/<id>` |
| large results | `queue/test-runs/<id>/list_results/` in S3, only with `--big-results s3` |

* **Program output** uses the copy that program jobs already have: every 5 minutes and once at the end.\
  A complete item's folder is also copied at once, before its result is recorded (step 6).
* **Which attempt counts** is told by the table, not by S3.\
  Several attempts of one item can each leave a `result.json` that says complete; the record under `wl.<job id>` names the owner and attempt whose result stands.
* **Each node has its own folder and file names,** and fetches nothing from the others.\
  With one shared folder a node that started later would put its older copies of a file back over a finished one.
* **Results stay small** unless the job has `--big-results s3` (see "Big results").\
  A result that does not fit a record is then a failure of its item, with a clear log line.
* **The table is shared by the whole fleet** at 25 write units per second.\
  The soak run measured about 24 to 25 units per second sustained (issue #312).

  One item costs about 34 write units over its life, by hand arithmetic, not measured on a real run.\
  So 100 items cost about 3,400 units, a few minutes of the table at the limit.

## What you see

* **`job.py wait` and the dashboard:** `work_list_runner.py` writes `stages.json` with fleet-wide `done` and `total` item counts, skipped count, active item, elapsed time, and ETA.\
  The dashboard shows those counts in the program-run box, and `job.py wait` prints `done/total` progress as items finish.
* **`job.py results`:** copies each node's output folder, including `work_list_summary.json` and `winning_results.jsonl` (the canonical winning attempt per item read from the table when the list settles).
* **Cost:** time is labelled `test:<id>` in the cost ledger.

## Survivors on many nodes

A checker run (`--survivors`) normally runs on one node.\
With `--batch N` the survivors of the file are cut into items of `N`, and every node takes items from the shared list.

```
python3 cluster/ops/job.py start surv-1 --survivors analysis/survivor_budgets/hard_survivors_2026-12-22.jsonl \
    --batch 25 --code <commit id> --set PISOT_TEST_BB=c --what ... --learn ... --series ...
```

* **It is an ordinary work-list job:** the program is `muse-resume/pipeline/check_item.py`, and the list is made by `check_item.py make-items` on every node (`--items-from`).\
  No job kind is new, and nothing is uploaded.
* **The file must be in the commit** named by `--code`, which must be a full commit id.\
  Every node cuts the same file the same way; an item records how many survivors the file had and a SHA-256 of them, and a node whose file differs fails the item and checks nothing.\
  The file must be a plain path of the repository; `--batch` is 1 to 500.
* **The verifier is the same:** `check_item.py` uses the functions of `check_run.py`, and the settings `PISOT_TEST_BB`, `_BB_THREADS`, `_FIRST_HIT`, `_MAX_NODES`, `_LATE_CAP`, `_WALK_CAP_A` and `_WALK_CAP_B` work as there.\
  `--t` and `--per-cell` narrow the survivors, as for a checker run.
* **One item is a batch:** its survivors are checked by a pool of `{workers}` processes, and `{item_out}` gets `survivors.jsonl` (one line per survivor with its answer and stage seconds) and `result.json`.
* **What the result says:**
  * `complete` is true only when every survivor of the batch got an answer.\
    A survivor whose check raised an error has none: the item is not complete and is run again, and after 3 tries it is skipped (status 78).
  * `empty` and `found` count the settled survivors.\
    `found` is what to look at first; the first 20 are named in `result.json` and all are in `survivors.jsonl`.
  * **`open` counts survivors that ran out of budget.**\
    They are undecided, not ruled out, and an item with `open` above 0 is still `complete`.
  * `agree` and `disagree` compare with the answer the file already had.
* **Adding it up:** each node that reaches the end writes `winning_results.jsonl` with one line per item of the whole list, so every such node has the same lines.\
  Use the file of one node, or drop repeats by `id`; adding the files of all nodes counts each survivor once per node.
  * The counts (`empty`, `found`, `open`, `errors`, `checked`) are under `result` in each line.
  * Check that `checked` adds up to the file's survivors.\
    An item that kept failing is skipped (status 78) and has no line, so a missing item is a batch with no answers; `errors` alone will not show it.
  * There is no summary tool yet.
* **Balance:** items are cut by count, and survivors differ a lot in cost.\
  A few hard survivors in one item can keep one node busy while the others are idle; use a small `--batch` for the hard file.
* **Size:** a list has at most 2000 items, so `--batch` must be at least the number of survivors divided by 2000.\
  The file of 1,167 survivors with `--batch 25` makes 47 items.
* **Not shown:** the dashboard draws the item counts of a program job, not the cells of a checker run.
* **Nothing about the proof changes:** it is a program job, never proof work.

## Lists made by a script

`--items-from "script.py args"` is the general form: a script of the commit, run on every node, prints the items.

* **Why:** a list that is too big or too changeable to commit can be made from data that is in the commit.
* **The same list everywhere:** each node runs the script itself, so it must print the same lines every time.\
  A node whose list differs from the one already in the table is refused (status 2).
* **The script** is a `.py` file of the commit, started in the work folder with the node's Python; it has 10 minutes and may print up to 16 MB.\
  The usual limits of a list apply (2000 items, 4096 bytes each).
* **Instead of `--items`,** not with it.\
  A job made with it is stored with `items_gen` and sets `PISOT_TEST_ITEMS=@generated` and `PISOT_TEST_ITEMS_GEN` on the node.

## Rechecking on many nodes

A recheck (`--recheck`) checks a folder of saved certificates one group at a time.\
A group (`t`, case, `L`, mask) is self-contained, so many nodes can share the folder.\
It takes two ordinary jobs: staging on the node that holds the folder, then a work-list job.

```
# 1. on the node that holds the folder: group it into the job's output folder (the node uploads it)
python3 cluster/ops/job.py start stage-1 --node <node> --code <commit id> --workdir muse-resume/pipeline \
    --disk-gb <folder size plus headroom> \
    --program 'recheck_item.py stage /var/lib/pisot/data/recheck_inputs/<folder> {out}' --what ... --learn ... --series ...

# 2. when stage-1 is done and its upload is complete: one item per group, on the nodes that can read S3
python3 cluster/ops/job.py start recheck-1 --code <commit id> --workdir muse-resume/pipeline \
    --item-concurrency <cores of the smallest node> --disk-gb <room for that many groups> \
    --program 'recheck_item.py {item} {item_out} {workers}' \
    --items-from 'recheck_item.py make-items --stage stage-1 --expect-sha256 <64 hex digits>' --what ... --learn ... --series ...

# 3. when recheck-1 is done: add the items up, from the manifest and one node's winning_results.jsonl
aws s3 cp <stage-1 output folder>/manifest.json ./manifest.json
python3 muse-resume/pipeline/recheck_item.py summarise --manifest ./manifest.json --results winning_results.jsonl
```

* **Staging groups the folder once.**\
  `recheck_item.py stage` groups the files as `recheck.plan` does, and writes `manifest.json` and one folder `groups/gNNNNN/` per group: its files (hard links, so no second copy on the disk), its claims file, and `group.json` with the size and SHA-256 of each file.\
  Claims without certificate files, a file that belongs to no cell, or a file that changes while it is staged, refuse the staging.
* **Each item is one group.**\
  The node fetches the group with `aws s3 cp` from the staging job's output folder, next to its own (`PISOT_TEST_UPLOAD`), trying each file 5 times.\
  It checks every size and SHA-256, runs `recheck.run` (the function a single-node recheck uses) and removes the files.
* **The fetched files stay out of the upload.**\
  They go next to the item file, not into `{item_out}`, which the node copies to S3.
* **A group whose certificates fail fails its item.**\
  The item exits with status 3 and keeps its answer in `result.json` and the log (`GROUP FAILED ...`).\
  The runner retries it, skips it after 3 tries (so a failed group is checked 3 times), and the job ends `INCOMPLETE`.\
  To find the failed groups, search the job log for `GROUP FAILED`: the summary only lists them as missing.\
  A work-list job writes `passed` whenever every item settled, so a failed group must not settle: that is the only way the dashboard cannot show `passed` for a failed recheck.
* **The same list on every node.**\
  Every node reads the same `manifest.json`, and `--expect-sha256` refuses a folder whose `inputs_sha256` is not the one named.\
  Use the `inputs_sha256` an earlier single-node recheck of the folder printed: the digest is computed in the same way.
* **The summary** uses `recheck_run.verdict`, the function a single-node recheck uses.\
  It passes only if every group has a complete answer that matches the manifest (digest, key, cell).\
  All the answers must come from one `certify2.py` and one `recheck.py`.\
  Use one node's `winning_results.jsonl`: every node that finishes writes the whole list.\
  A group with no answer (a failed or skipped item) is listed as missing, and two different results for one item are listed as `conflicting`.
* **The nodes must be able to read S3.**\
  A program does not get the `AWS_*` variables of its node, so only nodes with an instance role can fetch.
  * An Oracle or GCP node whose key is in its `node.env` fails in `make-items` (after about 200 s of tries) and gives the job up.
  * Keep such nodes out of the job with `--node`, or wait until it is decided how they get the files.
* **Not for `--big-results s3`.**\
  The summary does not follow pointers to results kept in S3, so those groups would count as missing.\
  The answer keeps only the table lines the window report reads, which keeps it small.
* **Cost:** the folder is stored once in S3 (under the staging job's `test-runs` folder), and each node downloads the groups it takes.\
  Between clouds that download is paid by the byte, so ask for a cost estimate before a large folder (36 GB in stage 2).\
  Staging needs room for the grouped copy if the disk cannot hard-link, which is why the command names `--disk-gb`.
* **Check the upload** of `stage-1` before step 2: a copy that fails does not fail the job, and the items of a partial copy fail instead.
* **Not here:** the Rust checker (`--certs`) has its own item program on the same staged groups: see "Certificates on many nodes".\
  Nothing here counts toward the proof, and the staging job and `recheck-1` are always tests.

## Certificates on many nodes

`--certs` gives a folder of certificates to the Rust checker (`rust/certcheck-fast`) on one node.\
This lets many nodes share the folder, as a recheck does.

The folder is staged once, and each item checks one group.\
It is two ordinary jobs with no new flag, and nothing in it counts toward the proof.

```
# 1. on the node that holds the folder: group it into the job's output folder (the node uploads it)
python3 cluster/ops/job.py start stage-2 --node <node> --code <commit id> --workdir muse-resume/pipeline \
    --disk-gb <folder size plus headroom> \
    --program 'certcheck_item.py stage /var/lib/pisot/data/<folder> {out}' --what ... --learn ... --series ...

# 2. when stage-2 is done and its upload is complete: one item per group, on the nodes that can read S3
python3 cluster/ops/job.py start certs-1 --code <commit id> --workdir muse-resume/pipeline \
    --item-concurrency <cores divided by the threads one group needs> --disk-gb <room for that many groups> \
    --program 'certcheck_item.py {item} {item_out} {workers}' \
    --items-from 'certcheck_item.py make-items --stage stage-2 --expect-sha256 <64 hex digits> --mode fast' \
    --what ... --learn ... --series ...

# 3. when certs-1 is done: add the items up, from the manifest and one node's winning_results.jsonl
aws s3 cp <stage-2 output folder>/manifest.json ./manifest.json
python3 muse-resume/pipeline/certcheck_item.py summarise --manifest ./manifest.json --results winning_results.jsonl
```

* **The staged copy is the one a recheck makes.**\
  `certcheck_item.py stage` runs `recheck_item.py stage`, so the groups are those of `recheck.plan`.\
  A group is `cell T CASE L MASK`, or `file NAME` for a leaf file.
* **Staging also checks the Rust grouping.**\
  It checks that the Rust checker would make the same groups from the folder, and removes `manifest.json` again if it would not.\
  The two differ for a hidden `.jsonl` file (the plan skips it, the checker reads it) and for a claim whose `t` is written `14.0`.
* **Each item runs the checker on a folder of one group.**\
  It fetches the group like a recheck item (`aws s3 cp`, 5 tries a file, every size and SHA-256 checked, files kept outside `{item_out}`).\
  Then it runs `certcheck-fast FOLDER {workers}` on that folder, which holds the group's files and its claims file and nothing else.
* **Why a folder and not `certcheck-fast --files`:** `--files` makes one group named `files` and gives it no claims (`main.rs`), so the claims would go unchecked.\
  Directory mode finds the claims file of the group by what is in it, as the folder run does.
* **The answer is read like the folder run reads it.**\
  The counts come from the `CERTCHECK_GROUP` line (what `certcheck_run.py` records), and must agree with the printed summary line.\
  The checker must have listed exactly the one group the item names (`CERTCHECK_GROUPS`); any other group, no group line or no clear `RESULT:` line is a crash.
* **Why this gives the folder's verdict:** a group's result does not depend on the other groups.\
  The only value shared between groups in `main.rs` is the least bound so far.\
  It only decides which fast-path records are recomputed exactly for the printed `worst`, never pass or fail.
* **`worst` and the tables:** `worst` in the summary is the largest over the items.\
  The `level 2` and table lines are not added up, and `certcheck_run.py` does not keep them either.
* **A group that fails fails its item.**\
  A failed certificate, an uncovered claim, an unusable record or claims without certificate files make the item exit 3.\
  Its answer is kept in `result.json`, and `GROUP FAILED ...` is in the log.
* **The job then ends `INCOMPLETE`, never `passed`,** as for a recheck: the runner retries the item and skips it after 3 tries.
* **Anything else exits 1 with `"complete": false`:** a crash, a checker that cannot be built or started, a file that does not match the staged copy, or output that does not fit the group.
* **The binary is built once per node.**\
  The first item builds it with `rust/build.sh certcheck-fast` from the job's commit.\
  It goes into `<data>/certcheck_bin/certcheck-<16 hex digits>/`, where `<data>` is `PISOT_DATA`; the Rust toolchain goes under `<data>/rust`.
* **Items side by side wait for that one build** (a lock file).\
  It is made under a temporary name and renamed into place, and `--selftest` must pass first.
* **A binary is reused only if** the SHA-256 written next to it is its own, and the hash of the crate sources and `rust/build.sh` is this commit's.
* **The build tools** `m4`, `gcc`, `make` and `curl` must be on the node, as for `--certs`; the item says which are missing and fails.\
  An item that fails for this reason is skipped after 3 tries, so install the tools before the job starts.
* **The mode** is an argument of `make-items` (`--mode fast|exact|both`, default `fast`), not `--set`: a job can only carry `PISOT_TEST_CERTCHECK_MODE` if it is a `--certs` job.\
  Every item of the list has the same mode, and the summary refuses a mix.
* **The summary** uses `certcheck_run.Run.totals()`, the class a folder run keeps its numbers with, and its words: `passed` or `FAILED`.\
  `incomplete` is added for a run with groups missing.
* **It passes only if** every group has a complete answer that matches the manifest (digest, key, cell, group name), no group failed, and all answers come from one binary (`checker_sha256`), one source hash (`recheck_sha256`) and one mode.\
  A group with no answer is listed as missing; two different results for one item are listed as `conflicting`.
* **What differs from a folder run in the totals:** `bytes` includes each group's claims file, and `sec` adds the items' own times.\
  Both are only for display.
* **The nodes must be able to read S3,** and the cost note, `--big-results s3` limit and "check the upload" advice of the recheck section hold here too.\
  A program does not get the `AWS_*` variables of its node, so nodes with no instance role cannot fetch the groups.\
  Between clouds the download is paid by the byte: ask for a cost estimate (and Drew's go) before a large folder.
* **Threads and memory:** `{workers}` is the cores of the node divided by `--item-concurrency`, and each item gives that many threads to the checker.\
  The checker reads a whole group into memory.\
  The size of the largest group of a real folder has not been measured, so start with a low concurrency.
* **Not checked:**
  * a real run on real nodes, and the build on a node with no toolchain (`rust/build.sh` installs the pinned Rust the first time);
  * the memory of the largest real group, and the speed-up over the folder run;
  * the real checker on a whole real folder: it was run only on a tiny folder of a few records of the committed sample (`analysis/root_coordinate_cuts/certs/sample_t14_L8.tgz`) and four groups, once as a folder and once item by item, with the same counts;
  * a claims file whose last line has no newline: `recheck.plan` joins its lines into the next file's first claim, so the staged claims file can differ from the folder (this is in the recheck staging too);
  * `--mode both` on real certificates (the disagreement count is added up, and does not change the verdict, as in a folder run).

## Splitting an item

This is for an item that turns out to be too big for one run.\
Its program can hand the rest of the work to the whole fleet instead of finishing it alone.

* **How:** the program writes `{"complete": true, "split": [{"id": "a", "payload": {...}}, ...]}` to `result.json` and exits 0.\
  Any other keys are kept as the item's own result.
* **The children** are the items `<item>.<id>` (for example `case-0007.a`).\
  Every node sees them on its next look at the list and takes them like any item.
* **The parent is done** once it is sealed; its work is covered by the children.\
  Nodes learn of the children from the seal, in the same read that shows the parent done, so no node can see the parent done and its children missing.\
  The list is settled only when every child, and any children of those, has a result or is skipped.
* **One record, no half split:** the children are listed inside the parent's own write-once result.\
  The child records are written after it, and the parent is sealed last, with the ids of its children on the seal.\
  A node lost in between leaves the parent unsealed, and the next claim of it writes the missing children and seals it.
* **A result that was there first stands:** if another node recorded the item's result before this split, the split is dropped and only the children named by the record that stands are written.
* **Limits** (a split over a limit is refused and counts as a failure of the item):
  * at most 64 children, with payloads of at most 4096 bytes each and 120 KB together;
  * at most `--split-depth` levels, and about 2000 items in all, children included (the count is checked when a split is made, so splits made at the same moment can pass it by a few);
  * a child id is `<item>.<id>`, with `<id>` of 1 to 32 letters, digits, `_` or `-`.
* **Without `--split-depth`,** a `"split"` list in `result.json` counts as a failure of the item, with a log line that says why.\
  `"split": null` is no split in either mode: the result is stored as it is.
* **Reading the results:** the parent's record has a `split` list and the children have their own records.\
  `winning_results.jsonl` holds one line per item, children included; `job.py` consumers must add up the children, not the parent.\
  The audit gives each split item a `split` field with the ids of its children, and lists an item as a gap while its children are missing.
* **Nothing about the search changes:** this is for program jobs, which never count toward the proof.

## Big results

A result over about 50 KB does not fit a table record.\
With `--big-results s3` the bytes go to S3 first, are checked for size and SHA-256, and only then is the record written with a pointer.

* **Where:** `queue/test-runs/<id>/list_results/`, in the same job folder the nodes already copy their output to.\
  Each object is written once (conditional put), under a key that holds the item, the attempt and the hash.
* **No new AWS permission is used,** but this is not the agreed design.\
  The agreed design (`docs/SHARED_WORK_LIST.md`, question 12) is a prefix of its own, `work-results/`, where the node role may put, get and list but not delete.\
  The node identities can already delete under `queue/*`, so this location cannot be made delete-proof.\
  Nothing here deletes anything.
* **The AWS change you deferred on 2026-12-25 is now due:** it was to come "once the runner is wired in", and this wires it in.\
  Until it is approved and the location moves, treat `--big-results s3` as untried.
* **Not tried on a real node.**\
  It needs `boto3` with conditional puts on the node (an older `botocore` ends the node with status 1 and says so), and the node role must be allowed to write to that folder; neither has been checked.
* **No deletes:** an object left by a lost race is harmless and stays.
* **A node that S3 refuses** stops with status 1, like access denied on the table.

## Checks before the first real use

* **The table:** the node role already has the table policy (`pisot-pieces-table`, no delete).
* **The library on the node:** the work list needs a recent botocore on the node (`PISOT_AWS_LIB=1`, the default).\
  Not checked on any node yet.
* **The clock:** `require_clock()` runs at start.\
  The soak run showed an AWS node about 2 microseconds off its time source.\
  Other node types were not measured.
* **A one-node test first,** as a program job through `job.py`, with its own proposal (node, time, cost) for your OK.\
  Then two nodes, to see an item taken over.

## What is not built

* **Big results on a real node:** the code is there (off by default) but is untested against the node role.
* **A split chosen by the runner:** only the program decides to split; nothing splits an item because it is slow.
* **Counts of open, held and done items in `job.py list`.**
* **Making jobs the only way to run work** (removing `PISOT_MODE`, the test settings file, `PISOT_HOLD`, and turning `test.sh` into a front for `job.py`).\
  The steps are in `docs/JOBS.md`, "What is left before jobs are the only way".\
  They change real nodes and are separate pull requests, each with its own approval.

## Choices made

These were open questions in the design.\
Each took the recommended answer; say so if you want one changed.

1. **One item at a time per node:** by default; `--item-concurrency` raises it.
2. **Results kept small:** by default; `--big-results s3` is the exception.
3. **The program decides an item is complete,** through `result.json` with `"complete": true`, plus exit status 0.
4. **Failure cap per item:** 3, then the item is skipped and the nodes end with status 78.
5. **Lease length:** 15 minutes by default.\
   The loop renews when a third of it has passed.
6. **The list is written by each node at start,** not once by `job.py start`: `job.py` runs on the laptop, which has no table client, and `add_items` is safe to repeat.
7. **An incomplete list ends with status 78,** not 0 (the independent review of the first version asked for it).
8. **`--code` is a full commit id,** so no node can pick up a different commit when a branch moves.
9. **One output folder per node,** found from the review of the first version.
