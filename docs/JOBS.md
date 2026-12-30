# Jobs

A node is on or off.\
While it is on, it takes the most important job from a shared list, does
it, and takes the next one.\
Whether work counts toward the proof is a property of the job, not
of the node.

This is off by default.\
A node takes jobs only when `PISOT_JOBS` is set in its `node.env`;
without it, the node works from `PISOT_MODE` and `PISOT_T_MIN`/`PISOT_T_MAX` as before.

## Use it

These commands list, start and manage jobs.

```
python3 cluster/ops/job.py status [--json] [--all] [--live] # fast fleet + jobs (~0.7 s, no credentials)
python3 cluster/ops/job.py fleet [--json] [--live]         # nodes, cores, cpu%, free disk, price and budget
python3 cluster/ops/job.py list
python3 cluster/ops/job.py start bench-1 --t 9 --kind benchmark --by Drew --alone
python3 cluster/ops/job.py start redo-1 --cells B13.1.7 B13.1.8 --kind verification --by Drew
python3 cluster/ops/job.py start t14 --t 14 --proof --queue s3://<bucket>/queue/t14
python3 cluster/ops/job.py start bench-1 --priority 5    # interrupts anything lower
python3 cluster/ops/job.py start bench-1 --t 9 ... --pick-only   # which node would it take? writes nothing
python3 cluster/ops/job.py start bench-1 --t 9 ... --wake auto   # queue it; the system picks and starts the node
python3 cluster/ops/job.py stop bench-1                  # its place is saved
python3 cluster/ops/job.py start bench-1                 # goes on from there
```

* **`fleet` finds its nodes in this order:**
  * the orchestrator's public HTTPS `status_fleet.json` (fresh within `5 min`, `~0.7 s`, no cluster files or credentials); skipped with `--live`;
  * the real cluster files: `PISOT_CLUSTERS_DIR`, then `cluster/ops/clusters/` beside the checkout, then `~/.config/pisot/clusters_dir`, then `~/pisot-ops-main` (live cloud state, cores, price, budget);
  * the orchestrator's `status_orchestrator.json` fallback (state, spend, parked reason; cores and `$/hr` from `docs/fleet.json`).
* **`fleet` says where its list came from.**\
  The first line is `== Fleet (source: ...; checked N s ago)`; with `--json` that line goes to stderr, so stdout stays JSON.
* **Both warn when the checkout is behind `origin/main`:** `WARNING: this checkout is N commits behind origin/main`.\
  A checkout that is behind can lack a rule in `AGENTS.md` or a command; when you see the warning, run `git fetch` and read `git show origin/main:AGENTS.md`.\
  The tool fetches `origin main` itself at most once an hour and never fails on it; `PISOT_NO_BEHIND_CHECK=1` turns the check off.
* **`status` exits `0`** when both fleet and jobs are read, **`2`** when only one is available, and **`1`** when neither is. `local-pc` is not in the orchestrator feed; check it locally.
* **A job is a test unless you say `--proof`.**\
  A proof job also has to name its queue.
* **Starting a job starts no machine,** unless you add `--wake auto` or `--wake N` (see "Wake nodes").\
  `auto` lets the system pick the node, so nobody is asked which; `N` asks for that many.\
  The command says when no node that could take the job has reported lately.
* **A new test job needs `--what`, `--learn` and `--series`,** in plain English for the dashboard
  (`docs/TEST_RUNS.md`).\
  The examples here leave them out.
* **A node asks again.**\
  `job.py start` asks for the three answers.\
  The node asks again when it reads the list, so a job file written some other way is left alone.\
  `job.py list` shows why, and `job.py wake` will not power a node for it.\
  Proof, stopped and finished jobs are not asked.
* **`--alone`** gives the whole job to one node, for benchmarks.\
  Otherwise nodes share the cells.
* **`--cells B13.1.7 B13.1.8`** searches only those cells.\
  A cell is written
  CASE T.DELTA.L: `B13.1.7` is case B, t=13, δ=1, L=7.\
  Without `--t` the cells say which lines.\
  A cell the search would skip anyway (one past the L cap) is still skipped.\
  Put the options
  after the id.
* **Cells in a proof job** limit what a node claims, and nothing else.\
  Every other cell stays
  in the proof queue as it was, for other nodes and other jobs; the job is done when its own
  cells are.\
  A cell the queue already marks done is not searched again: naming it does not
  reopen it.
* **`--disk-gb 400`** says roughly how much disk the job adds on a node (see "Disk size").\
  Nodes and `--wake` skip machines without enough free space (estimate plus 20% room).
* **`--node aws-east1`** limits a job to that node.\
  Repeat it for more nodes.
* **`--searcher`, `--verifier` and `--enum-q`** swap code or searcher switches, in test jobs only
  (`docs/TEST_RUNS.md`).
* **Trying a cut** on the reference cells has its own command: `docs/EVALUATE.md`.
* **`--survivors <file>`** makes a checker run: known survivors go to the verifier, no search.\
  Without `--t` it takes every line in the file.\
  With `--batch N` and `--code <commit id>` many nodes check the file together, `N` survivors to an item (`docs/WORK_LIST_JOBS.md`, "Survivors on many nodes").
* **`--certs`, `--recheck` and `--watch-unit`** check certificates or watch a running program (see "Certificates and watches").
* **`--budget 2`** stops a node's work on the job once that node has spent 2 dollars on it (see "Budget of a job").
* **`--workers 16`** uses 16 cores in place of the node's own number, in test jobs only.
* **`--dry-run`** checks the job and says what would happen, and writes nothing.\
  With `--wake` the job is still written, and only the start of nodes is a dry run.
* **`--set PISOT_TEST_...=value`** passes a test setting (see "Test settings").
* **`--copy-results`** makes each node send its run folder to S3 (see "Follow a job and read its results").\
  A new search or checker test job does this without being asked.
  * **Off:** `--no-copy-results`.
  * **Left off unless you ask:** a proof job, a program job, and a job with `--disk-gb` or `--big-results`.
  * **Existing jobs:** only jobs added from now on change; one already in the list keeps what it was started with.
* **`--snapshot-min MIN`** (with `--copy-results`) also sends it every `MIN` minutes while the job runs, so `job.py results` shows partial output. Off by default.
* **`--program` with `--code`** makes a program job: a program from a commit, no search (see "Program jobs").
* **`--bundle FILE.tar.gz`** gives a program job private input that must not be in this public repository (see "Bundles and Lean projects").
* **Settings are fixed once a job exists.**\
  To search something else, use a new id.\
  Priority,
  nodes, the note and the description can change.

## Follow a job and read its results

These commands replace looking at the machine itself.\
They read the job list and S3, so the node may be off by then.

```
python3 cluster/ops/job.py wait recheck-1        # progress, then the results and the report
python3 cluster/ops/job.py results recheck-1     # copy what the nodes have sent so far
```

* **`wait`** prints a line when something changes, about once a minute at most.\
  It ends when the job is done, stopped or given up by every node that could take it.
* **Its exit status** is 0 only if the job finished and no check failed.\
  A recheck or certificate check gives 0 only with a verdict that says it passed: a missing verdict gives 1.
* **A node that ran the job but has no folder yet:** a node uploads its run folder a few seconds after the job is marked done, so a copy made at once can miss it.\
  `results` and `wait` then print `<node> ran this job but nothing from it is here yet` for each such node and give 1; run `results` again after about 30 s.
* **Where results go:** each node copies its run folder to `<bucket>/queue/test-runs/<id>/results/<node>/`.\
  The commands copy that to `~/pisot-test-runs/<id>/<node>/` (or `$TEST_RUNS_DIR`) and print `report.md`.
* **What is copied:** everything but code, builds, checkpoints and packages.
* **The worker's log:** the copy also has `worker_excerpt.log`, the lines `worker.log` gained while this node ran the job (the last 4 MB at most).\
  `worker.log` itself is shared by every job on the node, so it is not copied whole.\
  The S3 call counts of a search are in it.\
  A node that restarts its job loop in the middle of a job starts the excerpt again from that point.
* **The node's journal and settings:** the copy also has `journal_excerpt.log` and `node_settings.txt`, so nothing has to be read from the node by hand after it powers off.
  The journal is the service's own (`journalctl -u pisot-node`) since the node started the job, the last 2 MB at most.\
  It shows stops, restarts and updates that `worker.log` does not.
* **What is blanked out:** the values of private settings (topics, tokens, keys, URLs, buckets).\
  So is text that names an account or a machine: ARNs, 12-digit account numbers, instance ids, IP addresses, and `s3://` or `ntfy.sh/` addresses.\
  `worker_excerpt.log` is blanked the same way.
* **The settings file:** it lists known-safe settings with their values, and every other `PISOT_` setting by name only, as `(set, not shown)`.\
  A new setting is therefore private until it is added to `SHOWN_SETTINGS` in `cluster/node/job_loop.py`.\
  A value that starts with `s3://` or `gs://` is never shown, whatever the setting is called.
* **Nodes that cannot read the journal:** the unit needs `SupplementaryGroups=systemd-journal`, which `bootstrap.sh` installs.\
  A node set up earlier writes `not available` in the file until its unit file is replaced once, as root. Nothing else is held up.
* **When:** each time the job ends or stops on a node, and before the job is marked done.
* **After a crash:** a node that lost power or crashed before the job ended copies the folder at its next start, if the job is then done, stopped or no longer its own.\
  A job still on for that node runs again and copies when it ends.
* **For which jobs:** certificate checks, rechecks and watches always, because their results are on one machine's disk.\
  New searches and checker runs send theirs unless started with `--no-copy-results` (or with `--disk-gb` or `--big-results`, which leave it off).\
  A program job copies its own output, and `results` fetches that.
* **A copy that fails** does not hold up the job.\
  `list` and `wait` say so, and the folder stays on the node.
* **Snapshots while it runs:** a job started with `--snapshot-min MIN` is copied every `MIN` minutes, the first time `MIN` minutes after it starts.\
  A snapshot gives up after 2 minutes, is not retried before the next one, and is never counted as a failed copy: only the copy at the end of the job is.\
  Nothing is copied while the node is draining. Proof jobs cannot use it.
* **Counters:** the node log says `snapshot N of the run folder copied to ... in S s` or `not copied to S3: why`.\
  The node report holds `snapshots` as `[copied, failed]`, and `job.py show` prints it under `status.running_on`.
* **What a snapshot holds:** the same files as the final copy.\
  A search that writes its rows only when a piece ends shows nothing new until then, so a snapshot is as fresh as the job's own output.

## How fast a job starts

The job system answers quickly when a node is free.\
Follow a job with `job.py wait <id> --poll 5`, and never sleep for minutes between looks.

Nodes read the job list every `5 s`, so a look more often than that finds nothing new.\
A slow start has a cause that `job.py show` names, so look there instead of waiting.

![Share of jobs a node had started, by wait, for three classes of start](assets/job_start_latency.svg)

The wait is the time from `job.py start` to the node's own note that it started the job (`status.ran_on`).\
It is measured on `289` jobs created `2026-12-27` to `2026-12-29`, mostly benchmark and sweep tests.\
Each job is in the class that explains its wait.

This is the system since commit `1f0c0970`, where a node reads the list every `5 s` instead of every `30 s`.\
The chart's dashed line is the older system.

| Class | Median | 90% by |
|---|---|---|
| `already on` (105 jobs) | `13 s` | `18 s` |
| `powered off` (62 jobs) | `84 s` | `5.9 min` |
| `behind another job` (122 jobs) | `15 min` | `49 min` |

* **`already on`:** a node in its grace period or idle takes the job within seconds.\
  `100` of `105` jobs started within `60 s`, and the slowest took `5.1 min`.
* **`powered off`:** the wait is mostly the time until someone powers the node on.
  * **Once it is on:** the node starts the job in a median `11 s`, 90% within `28 s`, the slowest `86 s`.
  * **Before power-on:** from the job being written the median is `61 s`, 90% within `5.7 min`, the longest `14 min`.
  * **Why so long:** `--wake` was asked late, or an approval question was waiting.
* **`behind another job`:** the node spent more than `60 s` on other jobs first.\
  None of these started within `60 s`, and the median was `15 min`.\
  Most were a batch of jobs written together for the same node.
* **The older system** (`51` jobs created `2026-12-23` to `2026-12-26`, start read from the cost ledger):
  * `already on` had a median `2.9 min` (`17` jobs), against `13 s` now.
  * `powered off` had a median `3.5 min` (`33` jobs), against `84 s` now.
  * **Cause not isolated:** the old poll interval alone would add at most `30 s`, not minutes, so other changes in that time count too.
  * **Small sample:** a rough comparison, not a measured effect.
  * **Left out:** `11` jobs created from `2026-12-26` to the start of the first `where` note, because the code their node ran is unknown.
* **After a failed run the node stays on** for the grace period (`PISOT_IDLE_GRACE_SEC`, default `45` seconds; it was `5` minutes until `2026-12-29`).\
  Start the job again inside that time and it lands on the same node, with a median start of `13 s`.\
  A fix usually takes longer, so expect the `powered off` class: a median `84 s`, and a go/defer question about the power-on.
* **What the requester sees, from the code and not measured here:** a node reads the job list every `5 s`.\
  It reports at once when it refuses a job or gives it up, and `job.py list` and `wait` show that.\
  Progress shows at most once a minute.

What to do:

1. **Check the job before it starts:** `job.py start ... --dry-run` finds a wrong setting at once and writes nothing.
2. **Follow it from the start:** run `job.py wait <id> --poll 5` straight after `start`; its first line is the earliest sign.
   * **Cost of a look:** it reads `9` objects (the job, the node list and `7` node reports), `0.63 s` with the pinned `boto3` Python.
   * **Cost of polling:** at `5 s` that is about `6,500` requests an hour, under a cent.
   * **Use a Python with `boto3`:** without it, each object is one `aws` command, and a look takes far longer than `5 s`.
3. **No sign after 2 minutes:** run `job.py show <id>`; `status.waiting` says what each node is busy with and which jobs come first.\
   If the answer is "another job", the wait is the length of that job, so do not poll harder.
4. **Retry inside the grace period:** when a run fails on a node, only a start again within `45 s` lands on the node that is still on.
   A fix takes longer than that, so plan on a power-on.

Reproduce the figures with read access to the bucket:

```
python3 analysis/job_start_latency.py pull latency.json        # about 15 s; needs boto3
python3 analysis/job_start_latency.py report latency.json --svg docs/assets/job_start_latency.svg
```

* **How a job is classed:** from the cost ledger of the node that started it ([COST_LEDGER.md](COST_LEDGER.md)).\
  More than `60 s` on other jobs during the wait is `behind another job`; otherwise no ledger record on the creation second means `powered off`.
* **Where the start time comes from:** the node's `where` note, which begins on `2026-12-27`.\
  Older jobs use the first ledger record that names the job; on the jobs that have both it is a median `0 s` and a 90th percentile `1 s` later.
* **Which system a job belongs to:** a job with a `where` note ran on code with the `5 s` poll, so it is the new system.\
  A ledger-dated job created before `1f0c0970` is the old one, and the rest are left out.
* **What it cannot see:** a node with no ledger records, a job started again after a stop (left out), and why a power-on was late.
* **Rerun it** when the job loop, the grace period or the wake rules change.

## What `job.py show` and `job.py list` say about timing and code

These fields tell you when a job really started, what it waits behind and which code a node runs.

* **`show`, `status.ran_on`:** each node's own note of when it first started the job and when it last noted it.\
  This is the real start. `created_ts` is only when the job was written.
* **`show`, `status.running_on`:** for each node working on it now, its progress `[done, total]`, its snapshot counters and its commit.
* **`show`, `status.waiting`:** for a job no node is working on, what each node it may use is busy with, and the waiting jobs that come before it in priority order.\
  It is a guide only: a job for other nodes, or a node that has not reported for 15 minutes, can change the order.
* **`list`, nodes:** each line ends with `code <commit>`, the first 12 characters of the commit the node's job loop runs.\
  A node that has not restarted since an update still shows the old one. The orchestrator's public status feed does not carry it yet.

## Certificates and watches

These jobs do on a job node what `test.sh --certs`, `--recheck` and `--watch-unit` do on a held one.\
The work is the same program with the same settings, and `docs/TEST_RUNS.md` describes each.

```
python3 cluster/ops/job.py start recheck-1 --recheck t14cuts2/out/root --node aws-west2 --budget 2 --what ...
python3 cluster/ops/job.py start certs-1 --certs /var/lib/pisot/data/certs-t15 --node aws-west2 --what ...
python3 cluster/ops/job.py start watch-1 --watch-unit 'p1kit-runner@*.service' --node oci-big-1 --what ...
```

* **`--node` is needed,** exactly once: the files, or the program, are on that machine.\
  It is the machine where you staged them, so nobody has to be asked; a follow-up can say `--same-node-as <earlier job>` instead.
* **Staging the files** is a separate step, as before (`docs/TEST_RUNS.md`).
* **Always a test:** these jobs name no queue, no cells and no other code, and count toward nothing.
* **Update the nodes first.**\
  A node on older code refuses such a job and goes on with the others.\
  Only its own log says so: `list` shows the job as waiting.\
  From this version on, a node also reports the jobs it cannot read, and `list` shows them.
* **A watch and the power switch:** a node with no job normally powers itself off.\
  It stays on while a program it was asked to watch is still running, also after `job.py stop`.\
  It then runs until that program ends or the node's budget cap is reached.\
  So watch a program that ends, not a permanent service.
* **A watch starts no machine:** `--wake` is refused for it.

## Test settings

`--set` takes the settings below, in test jobs only.\
Any other name is refused, so a job cannot change where test work is kept.

| Setting | For | Value |
|---|---|---|
| `PISOT_TEST_CERTCHECK_MODE` | `--certs` | `fast`, `exact` or `both` |
| `PISOT_TEST_RECHECK_SHA256` | `--recheck` | the hash the folder must have |
| `PISOT_TEST_FOREIGN_GAP` | `--watch-unit` | seconds without the program that end the watch |
| `PISOT_TEST_FOREIGN_WAIT` | `--watch-unit` | seconds to wait for it to start |
| `PISOT_TEST_LEASE_TTL` | searches | seconds a claim lasts without a sign of life |
| `PISOT_TEST_CRASH_AFTER_SEC` | searches | seconds until one crash, 1 to 3600 |
| `PISOT_TEST_FAIL_CELL` | searches | one cell, such as `B12.1.4`, that fails |
| `PISOT_TEST_UPDATE_UNDER_JOB_SEC` | searches | seconds into a pinned job until the node updates, 1 to 3600 |
| `PISOT_TEST_AWS_LIB` | searches | `1`: queue calls use the pinned library; `0`: the `aws` command |
| `PISOT_TEST_WINDOW` | searches | worker round-robin window size, 1 to 128 |
| `PISOT_TEST_STARTUP_BENCH` | searches | `1`: run the startup benchmark; `0`: skip it |
| `PISOT_TEST_SHARE_LONG_SEC` | searches | seconds a piece must have run before idle cores of the same node split it, 0 to 600; `0`: off |
| `PISOT_TEST_SHARE_FANOUT` | searches | in-memory fan-out splits, 0 to 16 |
| `PISOT_TEST_SHARE_LOW_WATER` | searches | low-water queue trigger, 0 to 128 |
| `PISOT_TEST_DECOUPLE_CHECK` | searches | `1`: decoupled parallel check; `0`: off |
| `PISOT_TEST_CHECK_CHUNK_LINES` | searches | lines per chunk, 1 to 100000 |
| `PISOT_TEST_SPLIT_BIAS_PCT` | searches | range split percentage, 10 to 90 |
| `PISOT_TEST_INIT_E2_GEO` | searches | `1`: geometric `E2` chunks; `0`: uniform |
| `PISOT_TEST_FLOWLINE_ENABLED` | searches | `1`: enable Flowline defaults; `0`: off |
| `PISOT_TEST_CLAIM_ORDER` | searches | `list`, `longest`, `balanced` or `random` |
| `PISOT_TEST_SPLIT_DEPTH` | searches | split depth, 0 to 99 |
| `PISOT_TEST_LAZY_CLAIM` | searches | `1`: lazy cell claiming; `0`: off |
| `PISOT_TEST_PIECE_MIRROR` | searches | `dynamo`: copy each piece outcome to DynamoDB; `0`: off |
| `PISOT_TEST_PIECE_MIRROR_DRAIN_SEC` | searches | seconds the end waits for the mirror's writer, 1 to 7200 |
| `PISOT_TEST_PIECE_MIRROR_WRITERS` | searches | writer threads for the mirror, 1 to 16 |
| `PISOT_TEST_PIECE_QUEUE` | searches | `dynamo`: every node shares single pieces through DynamoDB; `0`: off ([PIECE_QUEUE.md](PIECE_QUEUE.md)) |
| `PISOT_TEST_PIECE_QUEUE_LEASE_SEC` | searches | seconds a piece lease lasts, 60 to 3600 |
| `PISOT_TEST_PIECE_QUEUE_SPILL_BYTES` | searches | pieces with more packed data than this keep it in S3, 0 to 350000 |
| `PISOT_TEST_PIECE_QUEUE_SHARE_SEC` | searches | seconds a piece must have run before it can be split for an idle core, 0 to 600 |
| `PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH` | searches | how deep pieces split, 0 to 99 |
| `PISOT_TEST_PIECE_QUEUE_BURST_SEC` | searches | DynamoDB client burst token bank in seconds, 1 to 300 (default 2) |
| `PISOT_TEST_PIECE_QUEUE_PROACTIVE_SPLIT` | searches | `1`: split a new cell before searching it; `0`: off |
| `PISOT_TEST_PIECE_QUEUE_FANOUT` | searches | after a piece stops early, halve its range children this many times in all, 0 to 16; `0`: off (default) |
| `PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC` | searches | seconds between table re-reads on a node that is waiting for the table budget, 0 to 30; default `5`; `0`: off, every node re-reads every 30 s. Running nodes need an update to know it |
| `PISOT_TEST_PIECE_QUEUE_TABLE_UNITS` | searches | read and write units a second each table is provisioned for, 1 to 200; the queue paces itself to 80% of it, shared by the nodes. Default `25`, the free table. Raise the tables' capacity first: above it, calls are throttled |
| `PISOT_TEST_PIECE_QUEUE_IO_WORKERS` | searches | queue I/O threads, 1 to 16 |
| `PISOT_TEST_SURVIVORS_TIER` | `--survivors` | `easy`, `hard` or `all` (default) |
| `PISOT_TEST_SURVIVORS_PART` | `--survivors` | one part, such as `1/4` |
| `PISOT_TEST_BB` | `--survivors` | `python` or `c` |
| `PISOT_TEST_BB_THREADS` | `--survivors` | threads per survivor |
| `PISOT_TEST_PROGRAM_AWS_KEY` | `--program` | `1`: hand the program the node's own S3 key (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`); `0` (default): keys stay out. Only an Oracle or Google node has such a key in its settings; an AWS node reaches S3 through its instance role and needs nothing. Oracle, Google and notice secrets stay out either way. Use it when the program runs `aws s3` itself |
| `PISOT_TEST_WALK` | `--survivors` | `python` or `fast` ([ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md)) |
| `PISOT_TEST_WALK_TRACE` | `--survivors` | `0` or `1` |
| `PISOT_TEST_FIRST_HIT` | `--survivors` | `0` or `1` |
| `PISOT_TEST_PROFILE` | `--survivors` | `0` or `1` |
| `PISOT_TEST_MAX_NODES` | `--survivors` | the LLL budget |
| `PISOT_TEST_LATE_CAP` | `--survivors` | the long walk's cap |
| `PISOT_TEST_WALK_CAP_A` | `--survivors` | the short walk's cap in case A |
| `PISOT_TEST_WALK_CAP_B` | `--survivors` | the short walk's cap in case B |

`docs/TEST_RUNS.md` says what each one does.\
`PISOT_TEST_SURVIVORS_TIER` needs a `.csv.gz` survivor file.\
The proof path's own walk setting, `PISOT_ASTRA_WALK`, is not a test setting, so no job can carry it.

## Budget of a job

A job can have its own spending limit, below the node's.\
Without `--budget` only the node's own cap counts.

* **What is counted:** the time the node spends on the job, at its price per hour plus the 35% margin its budget guard uses.\
  It is an estimate, not a bill.
* **At the limit:** running searches save their place, the node leaves the job alone and takes the next one.\
  `list` shows why.
* **Each node counts for itself,** so a job shared by 3 nodes can spend 3 times the amount.
* **A restart of the node** does not renew it.\
  Starting the job again does: `start <id>` after a stop, or `start <id> --retry`.\
  `--budget` can be changed then.
* **At most 30 dollars,** and in test jobs only.
* **A machine with no price** in its settings, such as your own PC, is not limited.

## Wake nodes

Starting a job can also switch on machines to do it.

```
python3 cluster/ops/job.py start bench-1 --t 9 ... --wake 2       # queue it, then start up to 2 nodes
python3 cluster/ops/job.py wake bench-1 --dry-run                 # what would start, for a queued job
python3 cluster/ops/job.py wake bench-1 --wake auto               # the same, with the system choosing
python3 cluster/ops/evaluate.py run cut-7 ... --wake 1
```

Without `--wake` nothing starts a machine.\
With it, this command runs once on your machine, shows each
node with its price and what it decided, and asks before starting anything (`--yes` skips the question).\
Nothing runs in the background.\
Nodes power themselves off after the grace period, so nothing here stops one.

### `--wake auto`: the system picks the node

Nobody has to say which node.\
`--wake auto` uses a node that is already up, has no other job on it and can take the job, and powers nothing on.\
A node that is up but busy is never picked, because new work would disturb the old.\
Busy means its last report names another job, or its own status feed (under 5 minutes old) shows `unmanaged` CPU use: a program someone started by hand, which the job list cannot see.\
A node that is starting, or up with no job, counts as busy when another job that is on is waiting for it: no node has taken that job, the node may run it, and it has not given it up, skipped it for disk or refused it.\
A job pinned to the node by `--node`, `--alone` or `--same-node-as` ignores both checks.\
If there is none, it picks the cheapest stopped node that passes every check below, and one machine only.\
A job pinned to a node (`--node`, an `--alone` job's owner, `--same-node-as`) still counts that node as up, since it can run nowhere else.

* **Grace counts as off:** a node out of work and waiting to power itself off (its report carries `grace_until`, shown as `GRACE 0:32 left`) is judged like a stopped node.\
  It is never `already up`, so the placement says `picked X (..., in its grace period, counted as off)` and the go/defer question applies.\
  It is not skipped as busy or outside-busy, and its budget, cost and order are those of a stopped node.\
  It is still skipped for `about to start work for N queued job(s)`: a started node is protected by `pending`, a node in grace is not, so two jobs placed close together would land on one node.\
  A node whose grace is paused by a `stay_up` file is not going off, so it stays `up`.\
  A node less than `90 s` past its deadline (or whose feed says `powering_off`) is skipped as `powering off`: starting it does nothing, so run `job.py wake <id>` again once it is off.
* **The race:** the job is in the list before the start step, and a node reads the list every `5 s`, so a node with more than that left takes it and does not power off.\
  A node in its last seconds can still power off first.\
  The orchestrator's unstaffed alert only covers a job a node was already seen running, and it is off by default, so no alert is the net here: run `job.py wake <id>` again.
* **It says what it chose:** one line, `placement: ...`, after the table of nodes.
* **The one question is about money,** and only when a machine must be powered on.\
  With no one to ask (an agent, a script) it prints `not started: no one to ask here` and the command that approves the pick, `job.py wake <id> --wake auto --yes`.
* **`--pick-only`** on `start` shows the pick and writes nothing: the job is not queued, so no node can take it before it is approved.\
  It is the preview for a proposal (`docs/TEST_RUNS.md`).
* **`--wake N`** still asks for N nodes, up to 2.
* **`--prefer fastest`** is a hint for a clearly one-off test, where waiting costs more than the dollars.\
  It starts the stopped node with the most cores (`vcpus` in `docs/fleet.json`; cheaper first on a tie, unknown cores last) instead of the cheapest.\
  A node that is already up is still used first, and every check below and the budget caps apply unchanged.\
  The default stays `cheapest`; `start`, `wake` and `evaluate.py run` take the flag, and the printed approve command repeats it.
* **`--expedite`** is stored in the job (`expedite`) and also means `--prefer fastest`.\
  It is for a job that uses the DynamoDB piece queue and may not wait for the hot table: it may heat the second table (docs/PIECE_QUEUE.md, "The table pool").\
  The pool reads it when it picks a table for an `auto` job.
* **`--table auto|NAME`** is stored in the job (`table`) and cannot change once the job exists.\
  Left out, the node's own `PISOT_PIECES_TABLE` applies, as before.\
  With a name, nodes use that table and write the hold; with `auto`, the first node to take the job picks one by the rule in docs/PIECE_QUEUE.md ("The table pool") and writes the name into the job.\
  Both fields are written only when used, so an older node refuses a job that has them (unknown field): update nodes before using them.

`job.py start --wake` does the slow cloud reads in the background while it reads the job list and writes the job.\
The reads are the cluster files, machine state, parked markers and status feeds.

Nothing is decided or started from them until the job is in the list, so a node can never wake before its job exists.\
Which nodes start, and every check below, are unchanged; only the waiting overlaps.

It prints `wake: cloud facts took ...` and `wake: start asked for in ...` so you can see what overlapped.\
`PISOT_WAKE_PARALLEL=0` goes back to one step after the other.

A node is started only if all of these hold.\
Anything unreadable means no.

* **Opted in:** its cluster file has `WAKE=auto`.\
  This PC's own node is never started.
* **Not parked by a person:** a marker the node wrote itself for "out of work", "idle" or "job done" is fine.\
  A person's marker, a budget cap, a crash loop and a failed self-test keep it off.\
  `start.sh` clears a marker.
* **Powers off when idle:** its last report to the job list says so.\
  A held node, or one that has never reported,
  is skipped: start it once with `start.sh` so it reports.
* **Budget:** its feed can be read, the budget is set, and what it has spent is under 95% of its cap.\
  The cap is the smaller of the node's hard cap (its own budget) and its pacing cap.\
  The pacing cap is `pacing_cap_usd` on the node in `docs/fleet.json`; an Oracle node has a hard cap of $90 and a pacing cap of $30.\
  A node with no readable pacing cap is paced at $30, never left unpaced.\
  A start puts at risk what is left under the cap, or the job's per-node limit (`--budget`) if that is smaller.

Limits: at most 2 nodes per command, 1 for an `--alone` job.\
Nodes already on or starting count toward the number.\
The cheapest node goes first (the fastest with `--prefer fastest`).\
The command refuses if the fleet's modelled spend plus the starting nodes' remaining
budgets would pass $200, and warns past $160 ($200 is Amazon's total, the smaller of the two clouds). That spend is the nodes' own total since deploy, not the working total.

* **A node stays on** if its `node.env` was changed after its last report (for example it was held), or it has a
  `stay_up` file.\
  It then runs until its budget cap.
* **A job queued while a node powers off** finds it counted as up.\
  Run `job.py wake <id>` again.
* **Self-tests run as jobs.**\
  `PISOT_POST` defaults to `off` so wakes start fast.\
  Before running a proof job, a node requires either a local `post_passed` marker or a completed non-proof self-test job (`kind` or `id` starting with `post-`).
* **Parked markers do not stop AWS.**\
  Only a watchdog reads them.\
  Whether AWS restarts a persistent Spot request
  after a stop from inside the node or from the API is documented as "no"; check it once before relying on it.

### `--same-code` and `--expect-commit`: all nodes on one commit

A node on other code than the cell's `roots.json` has every piece refused at commit, so it does nothing and looks idle.\
Two checks catch it before a test starts; both are off by default.

* **`job.py start ... --same-code`:** reads the node reports and refuses to write the job if the nodes it may use run more than one commit.
  * **Which nodes:** the `--node` list, or every node that reported in the last 15 minutes.
  * **What it prints:** the commits and the nodes on each, and "Nothing was added".
  * **What it cannot see:** a node that is off. It says so when no node reported a commit, or the reports could not be read.
* **`cluster/ops/start.sh <cluster> --expect-commit=SHA|main`:** after the node's "up" signal, compares the commit the node booted on.
  * **`main`:** the head of `origin/main`, read with `git ls-remote`. `START_EXPECT_COMMIT` sets it without the flag.
  * **Match:** prints `code matches`. A longer or shorter sha of the same commit counts.
  * **Mismatch:** warns `CODE MISMATCH`, names `update.sh`, and exits `3`. The node stays on, so nothing is stopped for you.
  * **Unreadable:** prints `UNCHECKED` and carries on.

## Program jobs

A program job runs a program from a commit of this repository on one node, and copies
what it writes to S3.\
It is for work that is not a search: computing certificates, checking
survivors with a new script, sweeps over a list of cases.

```
python3 cluster/ops/job.py start roots-1 --code runs/roots-1 --workdir analysis/t14 \
    --program "gen/drive.py data/windows.json {out}/root {workers}" \
    --cell-feed no --cell-feed-reason "It builds certificates from a list and visits no cells." \
    --pip numpy==2.5.5 scipy==1.18.1 --what ... --learn ... --series ...
aws s3 sync s3://<bucket>/queue/test-runs/roots-1/out ./roots-1     # the results
```

* **An example that builds Rust:** `rust/certsearch/suite.py` builds two crates with `rust/build.sh`, runs
  the gate and a benchmark, and writes one row per step to `{out}/rows.jsonl`
  (`rust/certsearch/README.md`, "Running it under the harness").
* **Update the nodes first.**\
  A node whose code is older than program jobs refuses them.\
  Run
  `cluster/ops/update.sh` (or restart the nodes) before the first program job.
* **The code comes from git.**\
  Push the program and its data to a branch first, for example
  `runs/<id>`, and never merge it.\
  Only people who can push to the repository can make nodes run
  code.\
  The first start fixes the commit and records it in S3 in `program.json`, so a branch that
  moves later does not change the job, even when another node takes it over.\
  Never force-push a
  `runs/` branch: a job whose commit can no longer be fetched fails and is given up.
* **A refused job says why** in `job.py list`, under the node: "its settings were refused: commit ... has no ...".\
  The reason is the program's last `refused:` line in the node's `worker.log`, with private values removed.
* **`job.py start` checks the files** the job names, the program and (for a work list) the items file, against the commit, when this clone has the commit.\
  It says so when it does not have it (`git fetch` first).
* **`--program`** is the program, a `.py` or `.sh` path from `--workdir`, then its arguments, in
  one quoted string.\
  On the node `{out}` becomes the output folder, `{workers}` the number of
  cores, `{pylib}` the package folder and `{code}` the top of the commit.
* **`--cell-feed yes` or `--cell-feed no`** is required on a new program job (`CELL-VISIBLE` in `AGENTS.md`).\
  `yes` says the program writes the dashboard cell feed: `job.py start` refuses it unless the program, or a module it imports, writes `stages.json` and the per-cell `split_` checkpoints.\
  `no` says it visits no cells, and `--cell-feed-reason` gives the reason in one plain sentence of 20 to 160 characters. The reason goes into the job's note.
* **A `no` that looks like cell work gets a warning,** when the program, its arguments or the job's `--t` or `--cells` mention `enum_q`, a range of `t`, the Sounding or a per-cell results file.\
  It does not block: a person reads the reason. Nothing is declared for you, including a `--survivors --batch` job.
* **The check runs when the job starts, not when it ends.** The feed is written on the node and is not copied back with the program's output, so a finished run cannot be checked for it.
* **`--pip`** installs packages for this job only.\
  Pin every one as `name==version`, dependencies
  too: nothing else is pulled in.\
  Without it the program has the node's own Python, with
  mpmath and sympy.
* **Output:** everything under `{out}` is copied to `<bucket>/queue/test-runs/<id>/out/` with
  `aws s3 sync`, in the background every 5 minutes and once more at the end.\
  `program.log` (the
  program's output) and `program.json` (commit, node, starts, last exit status) go next to it.\
  `job.py show <id>` prints the address.\
  Past 100,000 files the folder is no longer copied and
  stays on the node.\
  A failed copy is logged and tried again at the next one.\
  A copy only sends
  a file again when its size changed or it is newer than the copy in S3, so write each file
  under a temporary name and rename it when it is complete.\
  Files are never deleted from S3.
* **Stop and start again:** `job.py stop` sends the program SIGTERM, waits up to 3 minutes, then
  kills it, and copies the output.\
  `job.py start` runs it again with `PISOT_RESUME=1`, on the same
  node.\
  After `job.py release` another node may take it: it fetches the output so far from S3,
  as does a node that gets a job back after another node ran it.\
  A
  program should skip the work it finds done in `{out}`, or it starts from the beginning.
* **A machine stop** (a Spot reclaim, a shutdown) gives the program 30 seconds and the copy only
  what is left of systemd's 75.\
  Output written since the last copy may be lost, so a program
  should write finished pieces to `{out}` as it goes.
* **Nothing is left behind:** when the program ends, or the job is stopped, anything still
  running in its process group is ended too, so a retry never runs beside an old copy.\
  The one
  exception is the job's own runner being killed outright (out of memory, `kill -9`).
* **Failures:** a program that exits with anything but 0, 3 or 4 is tried again, and left alone after 3
  failures in a row, as for any job.\
  A program missing from the commit is refused at once.
* **Exit 3 and 4:** these mean the program ran to its end without a pass: 3 a check failed, 4 the result
  is incomplete (the exit statuses of `rust/certsearch` and the claims check).\
  Trying again would change nothing, so the job is run once, its output is uploaded, and it is left alone
  at once.\
  It is not marked done, and `list` shows `GIVEN UP`.\
  `start <id> --retry` runs it again, and it resumes from the output it kept.\
  A program that uses 3 or 4 for something a retry could fix should use another status.
* **Trust, not a wall:** cloud keys and notice tokens are left out of the program's environment,
  but the program runs as the node's own user.\
  A program that reads S3 itself on an Oracle or Google node needs `--set PISOT_TEST_PROGRAM_AWS_KEY=1`,
  which hands it the node's S3 key and nothing else; the job's own output upload never needs it.\
  It can read that user's files, including the
  node's settings, and on AWS it can use the machine's own access to S3.\
  What keeps nodes safe is
  that only people who can push to the repository can name a program (a bundle widens this: see "Bundles and Lean projects").\
  It is always a test: no
  proof queue, no cells, no other searcher, one node.
* **Budget guard:** a node running a program job counts as busy.\
  At the cap the program is told
  to stop, and the node waits up to 5 minutes for the output to be copied before it powers off.
* **Cost and dashboard:** its time is labelled `test:<id>` in the cost ledger.
  * After the job ends its live box is gone; the "Recent jobs" strip ([DASHBOARD.md](DASHBOARD.md)) still shows what it was for.
  * The dashboard shows it as a test run.\
    By itself it has no cells, so its grid stays empty.
  * The `about` button shows the `--what`, `--learn` and `--series` text.\
    The runner writes it, with
    the commit, to `run.json` when the program starts.
  * A program can fill the grid and the box itself, by writing the files of a certificate check
    into the folder above `{out}` (the run folder, which holds `program.json`):
    - `run.json`: add `"work": "program"` and the `cells` it works on, as `[case, t, delta, L]`.
    - `ckpt/split_<case>_<t>_<delta>_<L>.json`: a cell that has started and is not finished.
    - `results.jsonl`: one row, with `case`, `t`, `delta` and `L`, for a finished cell.
    - `stages.json`: `work`, `total`, `done`, `failed`, `failed_cells` (as `B|14|1|7`), `cells`,
      `cells_done`, `now`, `now_sec`, `sec`, `eta_sec` and `result` (running, passed, FAILED, INCOMPLETE, stopped).\
      INCOMPLETE means work was left undone, for example cells a time limit did not reach; the page shows it in red.
    - The sweep suite adds more fields, such as `undecided`, `recheck` and `checkers` (`rust/certsearch/README.md`, "The sweep run").
  * `rust/certsearch/suite.py` does this.\
    A program that writes none of it still shows its
    description, with an empty grid.\
    Read `program.log` in S3 (`job.py show` prints the address).

## Bundles and Lean projects

A bundle is a private input to a program job: a `.tar.gz` that is not in the repository.\
It exists because a program job's code comes from this public repository.\
Some work, such as a private Lean proof, cannot be published.

The program itself stays public and holds nothing private.

```
tar -czf kit.tar.gz lean tools                         # on your machine: the files the job needs
python3 cluster/ops/job.py start p1-b18 --pick-only --program "run_lean_bundle.sh {bundle}/lean {out} {workers} P1Kit.Cover" \
    --code runs/p1-b18 --workdir analysis --bundle kit.tar.gz --disk-gb 30 --what ... --learn ... --series ...
```

* **What `start` does:** it hashes the file and uploads it to `<bucket>/queue/test-runs/<id>/in/<sha256>.tgz`, then writes the job.\
  The upload comes first, so no node can see a job whose input is missing.\
  `--dry-run` and `--pick-only` upload nothing.
* **What the node does:** the node's own runner downloads it with the node's access, which the program never gets.\
  It checks the SHA-256 and unpacks it to `bundle/` in the run folder, once per hash.\
  A restart on the same node reuses the folder, so a build goes on from where it stopped.
* **What the program gets:** `{bundle}` in its arguments, and `PISOT_BUNDLE` in its environment.\
  `{bundle}` without `--bundle` is refused when the job is written.
* **Limits:**
  * at most 500 MB as a `.tar.gz`, 4 GB unpacked and 200,000 files;
  * only plain files and folders: a path outside the folder, a link or a device is refused;
  * a hash that does not match is refused.
* **A refused bundle is not tried again,** because trying again would change nothing.\
  `job.py start` applies the same checks before it writes the job.
* **Never copied out:** the unpacked bundle and the download are left out of every copy of the run folder.\
  `program.json` records the hash, so a result says which bundle made it.
* **Fixed once the job exists:** a different bundle needs a new id.
* **This widens who can run code on a node.**
  * A program job's code used to come only from commits that people who can push to the repository can make.
  * Now the bundle's own scripts (`job_check.sh`, Lake files) run as the node's user too.
  * Anyone who can write the job list and `queue/test-runs/` in the bucket can therefore make a node run their code.
  * That user can use the machine's own S3 access on AWS, as "Program jobs" already says.
  * So treat write access to that bucket as the right to run code on the nodes.
* **Bucket access:** whoever starts the job needs write access to `queue/test-runs/*`, as for any job.\
  Treat the bucket as private: the bundle is only as private as it is.
* **Update the nodes first.**\
  A node on older code does not know the field and refuses the job.

### Lean projects

`analysis/run_lean_bundle.sh PROJECT_DIR OUT WORKERS [TARGET ...]` builds a Lean project from a bundle with `lake build --log-level=error`.

* **Lean:** if the node has no `lake`, the script installs `elan` from a pinned release and checks its SHA-256 first.
  * The pinned installer is for x86-64, so on an Arm node without Lean the job fails at once: choose an x86-64 node.
  * `lake` then fetches the Lean version named in `lean-toolchain`.
  * The Mathlib cache is fetched when the project depends on Mathlib.
  * Building Mathlib from source takes hours, so a failed cache download fails the job.
* **Memory and disk:** there is no memory field yet, so nothing stops a job that needs more memory than a node has.\
  Compare the largest step with the node's memory in `job.py fleet` before you start, and say `--disk-gb` for the build output.
* **Output:** `OUT` gets `build.log` (Lake's own output at its error level, with its step lines), `progress.log` (a line a minute), `result.json`, `toolchain.log` and `cache.log`.\
  The build products stay in `PROJECT_DIR/.lake`, which is not copied.
* **The proof's own checks** go in the bundle as `PROJECT_DIR/job_check.sh`, which runs after a good build with `OUT` as its argument.\
  The script itself checks nothing about any particular proof.
* **Exit statuses,** as in "Program jobs":

| Status | Meaning | The job |
|---|---|---|
| `0` | built, and the check passed | done |
| `3` | Lean error, or check said `3` | `GIVEN UP` |
| `4` | the check said incomplete | `GIVEN UP` |
| `1` | a download failed, or a kill | tried again, 3 times |

* **Tests:** `python3 -m unittest analysis.test_run_lean_bundle -v` (a stand-in `lake`) and the bundle tests in `cluster.node.test_jobs`.
* **Not run on a node yet.**\
  The first real run is a test run with its own proposal, as for any work-list job.

## Work-list jobs

A work-list job is a program job that many nodes do together, one item at a time.\
The items are lines of a file in the commit, and the nodes share them through the DynamoDB table.

```
python3 cluster/ops/job.py start sweep-1 --code <commit id> --workdir rust/certsearch \
    --program "run_item.py {item} {item_out} {workers}" --items items.jsonl --lease-min 15 \
    --what ... --learn ... --series ...
```

* **The program** runs once per item, with `{item}` (a file holding the payload) and `{item_out}` (its output folder).\
  It writes `{item_out}/result.json` with `"complete": true` when it covered the whole item.
* **`--code` is a full commit id,** so every node runs the same code.\
  When `--code` is a local branch or commit present in this checkout, `job.py start` resolves it to its 40-digit commit id and validates `--workdir`, `--program` and `--items` locally before writing the job.
* **An item that fails 3 times** is skipped.\
  The nodes then end with status 78 and the job shows as `GIVEN UP`.\
  `--retry` does not reset those items: use a new id for them.\
  Each node copies its output to its own folder `<node>/`, with `work_list_summary.json` in it.\
  A complete item's folder is copied before its result is recorded, so a lost node cannot leave a finished item with no files.
* **Not run on a node yet.**\
  The first real run needs a test run with its own proposal.
* **Everything else** (leases, stopping, a node that dies, what is kept where) is in `docs/WORK_LIST_JOBS.md`.

## Pinned code

A pinned job runs on one fixed commit of the code.\
An update of the node's own code cannot reach it, even if it stops and starts again.\
Without a pin, a job runs on whatever code its node has when it starts.

* **Off by default:** a job is pinned only if it carries `pin`. `job.py start --pin COMMIT` sets it; leaving `--pin` out, or `--pin none`, keeps today's behaviour.
* **The field:** `pin` is a full 40-digit commit id, never a branch or a short id.
  * **The flag:** `--pin` takes a commit, a short id or a branch, and the job stores the full id. A branch name means the copy on `origin`, not a local branch of the same name.
  * **Refused at launch:** a commit this clone does not know, one that no known `origin` branch contains (a node could not fetch it), one with no `cluster/node/job_code.sh` (see "Oldest code" below), and `HEAD`. This reads the last fetch or push; it does not prove the branch is still on the server.
  * **Other commits in the job:** with `--pin`, `--searcher`, `--verifier` and `--code` are stored as full ids too, with the same checks, because a branch name moves between two starts.
  * **Fixed:** a job keeps its pin. Starting it again with the same commit (spelled any way) is fine. A different commit, `--pin none` on a pinned job, or a pin on a job made without one needs a new job id.
  * **`--same-code`** compares the nodes' own commits, which a pinned job does not use. Leave it out.
  * **Test jobs only:** a proof job with a `pin` is refused, because an old commit could bring back old caps or a withdrawn cut. Allowing it needs approval (`PROOF-PATH` in `AGENTS.md`).
  * **Not a watch:** a watch runs no code of its own, so it is refused a `pin` too.
* **What a node does:** `cluster/node/job_code.sh` makes a git worktree (a second checkout of the same repository) of the commit in `$DATA/code/<commit>`.
  * **Fetch:** a node has a shallow clone, so it fetches the commit by its id first when it lacks it. The commit must be reachable from a branch on `origin`.
    It tries three times, `PISOT_PIN_FETCH_WAIT` seconds apart (default `15`), and never writes `FETCH_HEAD`, which `update.sh` reads right after its own fetch.
  * **Oldest code:** a commit with no `cluster/node/job_code.sh` is refused (exit `2`). Code from before test jobs ignores `PISOT_MODE` and would do the job as proof work.
  * **Build:** `enum_q` is copied from the node's own binary when `enum_q.c` and `cluster/build_linux.sh` are the same in both commits and the node marked its binary as built from its source (`.enum_q.sha`). Otherwise `build_linux.sh` of the pinned commit builds it, about `35 s`.
  * **Start:** it then runs that checkout's `cluster/node/run.sh` with `PISOT_SRC` set to it, so the worker, `enum_q`, the budget guard and the report all come from the pin.
  * **Reuse:** a checkout is reused by every later start of any job with the same pin. It counts as made only when `.pin_ready` exists, written last.
* **What stays on the node's own code:** `job_loop.py`, `cluster/jobs.py` and `update.sh`, which keep the node taking jobs, and the idle `run.sh`.
* **Disk:** a checkout is about `176 MB`. The newest `PISOT_PIN_KEEP` (default `3`) are kept, and the one about to run always is; older ones are removed, with the run's link to `q_search_checkpoint` unlinked first so no checkpoint is touched.
* **A stop while preparing:** the fetch or build ends at once, the job loop gets exit `75`, and nothing is marked ready. A failed fetch or build exits `1`, so the job loop retries it like any crash.
* **Log:** one line, `[pin] ready pin=... checkout=made|reused fetched=yes|no enum_q=copied|built|none sec=N keep=N`.\
  Every `[pin]` line goes to the node journal and is appended to `worker.log`, so `worker_excerpt.log` in the result copy has it.
* **Settings newer than the pin:** the node reads the job with its own newer code, so a test setting that the pinned `run.sh` does not know is ignored without a message. Pin to code that has it.
* **Nodes on older code** refuse a job that carries `pin` as `unknown field(s)`, and `job.py list` shows it. Update them first. A job without a pin is stored as before and every node still reads it.

### What real runs showed

These are the first pinned runs on real nodes, on 2026-12-29 and 2026-12-30.\
They are test runs, so none of them counts toward the proof.

* **Pin held:** in every pinned run, `run.json` `git_sha` was the pinned commit, and the answers matched the saved results.
* **Older code:** a job pinned to `794f93de`, the oldest commit that can be pinned, ran from that commit on a node whose own code was newer.
* **Crash, stop and update:** a `t=11` job on `oci-s3-ad1` had its worker killed once, was stopped, and was started again after the node updated.\
  It finished all 34 cells on the pinned commit, and the log shows `checkout=reused`.
* **Build and copy:** a pin whose search program differs from the node's own was fetched by commit id and built (`enum_q=built`, 14 to 18 s).\
  A pin whose search program matched was copied (`enum_q=copied`, 4 s).
* **Update at a job start:** two nodes moved to newer code between two jobs, and one of them stayed up.\
  The pinned job that ran next kept its own commit.
* **Not tested yet:** a machine power-off such as a Spot reclaim. `job.py interrupt` is the way to test it ("Interrupting a machine").
* **Update under a running job:** a node updates by itself only when it has no job.\
  `PISOT_TEST_UPDATE_UNDER_JOB_SEC` makes it happen on purpose ("Fault settings").

### Interrupting a machine

`job.py interrupt` stops or resets the Spot machine that runs a pinned test job, then brings it back.\
A Spot machine is a cheap cloud machine that the provider may take away at any time.

This tests what no other test reaches.\
It loses a whole machine in the middle of a job, then checks that the job goes on from its pinned code.

* **Off by default:** nothing happens unless you add `--yes`. Without it the command only prints what it would do.
* **Google Cloud only:** other providers are refused until their own wiring exists.
* **Two ways:**
  * `--how notice`: `gcloud compute instances stop`, a shutdown request like the notice before a reclaim. The node saves its place and gives its cells back. The machine stays stopped, so the command starts it.
  * `--how abrupt`: `gcloud compute instances reset`, a power cut. Nothing is saved. The restarted node has a new session and must wait for its own old lease to run out before it takes its cells back.
* **Not used:** `gcloud compute instances simulate-maintenance-event`. Google's guide does not say what it does to a Spot machine, so its result would prove nothing here.
* **Refused unless all of these hold:** the message names every reason that fails.
  * **Job:** it is on, is a `search` test job, has `--pin`, has `--copy-results`, and is not a proof job.
  * **Machine:** exactly one node reports the job, and `docs/fleet.json` marks it `spot`, `gcp`, and a node that takes jobs.
  * **Lease:** for `abrupt`, the job sets `PISOT_TEST_LEASE_TTL` to `600` or less (the default lease is `1800` seconds, too long to wait for).
  * **Boot:** the command can read the node's last boot id from `queue/up/<node>.json`, and that file is named after the node. Without it a restart cannot be told from no restart.
  * **Running:** the machine is running now. A machine that is already off is refused, with nothing touched, so no machine is started for a test that cannot happen.
* **What it does:** it reads the boot id, runs the cloud command, starts the machine if it stays stopped, and waits for a new boot id.\
  Starting a stopped machine costs money, and the preview says so for both ways.\
  It gives up after `600` seconds. It never stops the job or repairs the machine by itself; it names what to check.
* **The record:** it saves `<job>-interrupt.json` next to the results folder (the job, node, way, pin, time of the cut and old boot id).\
  It saves a `planned` copy before the cloud command, and refuses to touch the machine if that fails.\
  It saves again after the command succeeds, and once more on the new boot id.
* **Failed save:** a save that fails after the cut only warns, so the machine is still waited for and started.
* **One cut per job:** a job that has a finished record is refused another cut. A second cut would overwrite the first record.
* **Needs the record:** `--check` needs this file, so run it on the same computer.\
  Without the file, or with a `planned` one, or one made for another pin, `--check` stops with exit code `2` rather than pass a run that was never interrupted.
* **Check afterwards:** `job.py interrupt <job> --how <how> --check` copies the results and checks the run folder.
  * **Cut:** the node's `shadow_ledger.jsonl` has a worker run (a `run_id`) that began before the time of the cut and another that began after it.\
    A resumed worker writes events under a new `run_id` but no new `run_start`, so runs are counted by their first event. Two runs that both began before the cut mean the worker restarted, not the machine.
  * **Restart:** the node's `worker_excerpt.log` shows `[pin] ready pin=` with the pinned commit.
  * **Code:** every `run_start` that exists has the pinned `git_sha` and no changed tracked files, and `run.json` `git_sha` is the pin.
  * **Answers:** `analysis/check_test_run.py` passes (without `--strict`).
  * **Counts:** it always prints how many cells were compared with the ledger and how many finished without a ledger row.
  * **Notes:** every `note:` line from the checker is printed.\
    Any note means the answers are not fully confirmed, and the check does not pass.\
    An example is a survivor the ledger lists that this run lacks.
  * **Nothing compared:** if no cell was compared, the answers were not checked, and the check does not pass.
  * **Not checked:** for `abrupt`, that a cell was taken back only after its old lease ran out. The copied files do not show it; look in `worker.log` on the node.
* **Notice:** the machine stop sends the usual node `stop` notice, because the notice list has no kind for an interruption.\
  It is sent only after the cloud command succeeds.
* **Not proven by this test:**
  * **Notice length:** `notice` may differ from a real reclaim. The node service waits up to `75` seconds to stop, and a real notice may be shorter.
  * **Google behavior:** Google's guide does not say what `reset`, or `stop` on a machine that is already stopped, does to a Spot machine.
  * **Clocks:** the cut time comes from this computer and the starts from the node's clock, so a large clock gap can mislead.
  * **Other cases:** a node that joins the job later, a `--alone` job (it has no shared queue, so the lease text does not fit), Spot capacity coming back after a real reclaim, another node taking over cells, proof-mode runs, and AWS.

## Disk size

A job can outgrow a node's disk, and a full disk loses work.\
So a job can say roughly how much room it needs, and nodes skip jobs that do not fit.

* **The estimate:** `--disk-gb N` is the GB the job adds on a node, such as its output, checkpoints and scratch files.\
  It leaves out the system and the code.\
  It can be corrected later with `start <id> --disk-gb N`.\
  Without it, nobody has said (`0`), and no node checks disk space for the job.
* **Enforcement on nodes:** a node skips any job whose estimate plus 20% room exceeds its free disk space, and reports `skipped_disk` so `job.py list` and `job.py wait` say why.\
  A node resuming a job it already ran credits the GB it already wrote for that job (`jobs_disk_growth.json`), so its own data does not lock it out.\
  Lowering `--disk-gb` or freeing space lets the node take the job without `--retry`.
* **Enforcement in `--wake`:** `job.py wake` and `start --wake` skip nodes whose last report shows too little free space (or no disk report at all) for a `--disk-gb` job.\
  A running node that is too small does not count toward the requested node count.
* **What nodes record:** every report to the job list has the data disk's total and free GB (free in steps of 5 GB) and, for each recent job, the most the disk grew while that node ran it.\
  The growth is kept on the node's disk (`jobs_disk_growth.json` in its data folder), so a restart keeps it.\
  It is a rough figure: the disk is looked at every 10 seconds, and other files written meanwhile are counted too.
* **Where you see it:** `job.py list` shows `disk: about 400 GB, grew 310 GB on aws-east1` for a job, each node's free space, and any job a node skipped for disk space.\
  Use the grown figure to correct the next estimate.
* **Sizing a node:** most jobs only need a small disk, so nodes stay on a small default (`50 GB` on Oracle) unless a job declares a larger `--disk-gb`.\
  When a larger disk is needed, calculate the size from `--disk-gb` plus the system and room, within the limits in `docs/FLEET.md` ("Disk sizes"), instead of asking the user to pick a size.\
  Changing a cloud disk size still follows the normal cloud-change approval (`AGENTS.md`).

## Local datasets and node affinity

Some datasets are too large to copy between machines.\
A job that resumes or reads a large local dataset stays on the node that holds it.

* **Resuming a single-node job:** any `"shared": false` job (`--alone`, `--program`, `--survivors`, `--certs`, `--recheck`, `--watch-unit`) keeps its owner in `claims/<job id>.json`.\
  `job.py wake` honours that claim and wakes only the owning node, never a cheaper machine that could not take it.
* **Follow-up jobs (`--same-node-as`):** `job.py start follow-up --same-node-as earlier-job ...` pins a new job to whichever node owns or ran `earlier-job`.\
  If `earlier-job` already ran on one node, `job.py start` fills `--node` automatically (including for `--certs` and `--recheck`).\
  If `earlier-job` has not run yet, nodes and `job.py wake` wait until it claims a node, then run the follow-up only there.
* **What nodes remember:** each node records recent job IDs it has started in `jobs_ran.json` and reports them as `ran_jobs`, so `--same-node-as` also works after shared jobs.\
  That list keeps only the last 100, and the report's disk growth only the last 30, so it is not the long-term record.
* **Where a job's data lives:** `python3 cluster/ops/job.py where <job id>` names the node or nodes, the size, the folder under the node's data folder, and whether that machine is running or stopped.\
  It exits `1` when nothing is known. `--json` gives the same as a list.
* **Where that comes from:** a node writes one small note, `where/<job id>@<node>.json` in the job list, when it starts a job and again when it stops working on it.\
  It holds the folder (`speculative/<job id>`), the most the disk grew (`gb`), the first and last time (`first_ts`, `last_ts`), `running` or `ended`, and `exists`.\
  Notes are never deleted and do not grow the node reports.\
  A job that ran before this version has no note.\
  `where` and `--same-node-as` then fall back to the owner claim, the reports and the job's own `--node`.
* **What it does not know:** proof jobs (their work is in the proof queue), files nobody put there through a job, and whether the folder was deleted later.\
  A node says `exists` as of its last note, and the fleet feed says whether the machine still exists.

## What a node does

This is the loop each machine follows while it is on.

1. **Start:** it updates its code (`PISOT_POST` defaults to `off`).
2. **Choose:** highest priority first, then oldest.\
   It looks at the list every 5 s (`PISOT_JOBS_POLL_SEC`).
3. **Switch:** if its job is stopped, or a job of higher priority appears, running searches save
   their place and the node moves on.\
   Equal priority waits its turn.
4. **Between jobs:** it looks for new code, at most every 10 minutes, by the rules of `update.sh`.
5. **No job left:** the usual grace period (`PISOT_IDLE_GRACE_SEC`, default 45) and notice, then it powers off.\
   A new job in that time
   is taken at once.

| A job ends because | The node |
|---|---|
| every cell is done | marks the job done |
| other nodes hold the remaining cells | does other jobs; comes back when a cell is finished or freed |
| a copy of the run was started by hand on this machine (exit 77) | starts nothing for it; not a crash; offers the job again after 20 s (`RETRY_WAIT_SEC`, kept under the 45 s grace period) |
| cells were set aside after errors (exit 79) | leaves it alone, not done, not a crash; `list` shows `GIVEN UP`; `start <id> --retry` runs it again |
| a program job's program exited 3 or 4 (not a pass) | leaves it alone at once, not done; `list` shows `GIVEN UP`; `start <id> --retry` runs it again |
| it crashed 3 times in a row | leaves it alone; `list` shows `GIVEN UP`; `start <id> --retry` clears that |
| its settings are refused | leaves it alone |
| its own budget is spent on this node | leaves it alone; `start <id> --retry` renews the budget |
| the node's budget cap is reached | powers off |

If S3 cannot be read, a running job goes on.\
`PISOT_HOLD=1` still means no work at all.\
A node that is not x86-64 runs test jobs and leaves proof jobs alone (`docs/ORACLE.md`).

### Held cells

A node that leaves a job because others hold its last cells powers off after its grace period.\
A crashed node's cells stay held up to 30 minutes, so nobody may be awake for them.\
Nothing is lost: an unfinished cell is undecided, never counted as done.

- **Setting:** `PISOT_JOBS_STAY_FOR_HELD_MIN` in `node.env`, in minutes.\
  It is off (0) by default and capped at 120; 35 covers the 30-minute lease.
- **What it does:** after such an exit the node stays on, idle, until a held cell is finished or freed, the job is no longer `on`, or the minutes pass.\
  Then the usual grace period and power-off follow.
- **Cost:** the node's hourly price for up to that long, and only after such an exit.
- **Reaching a node:** it needs the code from this change (a node update) and the line in `node.env`.\
  `cluster/ops/set_env.sh <cluster> PISOT_JOBS_STAY_FOR_HELD_MIN=35` writes the line and restarts the node's service; it warns when the node's code is too old to read it.

### Fault settings

Three test settings make something happen on purpose, so a run can show what the fleet does about it.\
They are off unless a test job carries them.

The worker refuses the first two anywhere else, and the third is read by the node's job loop.

For the first two, a bad value, or a fault that never happened, ends the worker with status `2`, so a fault that did not happen cannot look like a pass.

The third has no such stop: a run counts only if its `worker.log` shows `code <old> -> <new>` with two different commits.

- **Crash:** `PISOT_TEST_CRASH_AFTER_SEC` kills the worker once, with no clean exit, and takes the search processes below it too.\
  Its claims stay held until the lease ends, `PISOT_TEST_LEASE_TTL`.\
  A marker file in the run folder stops a second crash, so the restarted worker finishes the job.
- **Once per node:** the marker is local, so on a job several nodes work, each crashes once.\
  A new crash needs a new job id.
- **Failing cell:** `PISOT_TEST_FAIL_CELL` fails every piece of one cell, which must be one the job searches.\
  After three errors the worker drops the cell and ends with status `79`: the job is not done and says so.\
  It does nothing with the piece queue, and a job that asks for both is refused.
- **Update under a job:** `PISOT_TEST_UPDATE_UNDER_JOB_SEC` moves the node's own code to the newest, once, that many seconds after the job started.
  - **Pinned only:** the job must carry `--pin`, so it runs from its own checkout and the update changes nothing under it.\
    A job that is not pinned is refused, because its code would change under it.
  - **Holds stay:** the node runs a plain `update.sh` with only the stray guard off, because that guard holds an update for the job's own search.\
    A changed `ENUM_Q_VERSION` with tasks in flight, edited files and a failed fetch keep the node on its code.
  - **Never `--force`:** it would skip the `ENUM_Q_VERSION` hold and could make later proof work start again from scratch.
- **When it can show anything:** the node must have something newer to update to, so `main` has to move after the node last updated.\
  A node updates when its service starts and, at most every 10 minutes, before it takes a job.\
  The time counts from the start of the job, which includes fetching and building the pinned checkout (about 35 s), so use `120` or more.
- **After the update:** the job loop starts again with the new code when the job ends, as after any update.\
  The loop waits for `update.sh` to end, up to about 90 s for the fetch plus a build, so do not stop the job in that time.
- **Once per job id:** a marker file `update_under_job_done.<job>` in the node's data folder keeps a stopped and resumed job from doing it twice.\
  A new update needs a new job id.\
  The marker is local, so on a job several nodes work, each node updates once.\
  A node on older code refuses the job, because it does not know the setting.
- **What shows:** the worker log has one `fault hook:` line for each fault, and the run report says `failed` after status `79`.\
  The update has its own line: `fault hook: update under <job>: ... code <old> -> <new>`.\
  A job that finished before the time says `update under <job> never ran`.\
  A crash writes no report of its own, and its worker-crashed notice is sent at most once in 30 minutes.
- **Held cells:** a worker already leaves held cells after about a minute in a job, so no setting is needed for that.
- **Why they exist:** the held-cells wait and status `79` could only be tested against fakes before.

### Switching on the held-cells settings

One rollout turns on the node wait and the orchestrator alert together.\
Merging this page changes nothing on a node or on the orchestrator.

| Setting | Where | Value |
|---|---|---|
| `PISOT_JOBS_STAY_FOR_HELD_MIN` | `node.env` of each job node | `35` |
| `ORCH_ALERT_UNSTAFFED_MIN` | `orchestrator.env` | `10` |
| `ORCH_JOBS_URI` | `orchestrator.env` | the job list's address |

1. **Code:** `cluster/ops/update.sh <cluster>` on each job node, so it has the held-cells code.\
   A stopped node updates at its next start.
2. **Node line:** `cluster/ops/set_env.sh <cluster> PISOT_JOBS_STAY_FOR_HELD_MIN=35` (the script, `cluster/ops/README.md`).\
   Add the same line to the private `clusters/<cluster>.env`, or a redeploy drops it.
3. **Orchestrator lines:** add `ORCH_ALERT_UNSTAFFED_MIN=10` to `~/.config/pisot/orchestrator.env` on the orchestrator.\
   `ORCH_JOBS_URI` is already there while `status_jobs.json` is being published; add it if not, and `NTFY_TOPIC` must be set for a phone alert.
4. **Restart:** `sudo systemctl restart pisot-orchestrator`; its start-up pulls the newest code.

- **Approval:** each update, each `set_env.sh` run and the orchestrator restart is a `CLOUD-DEPLOY` go, asked per machine.
- **Cost:** only after a held exit, at most the node's hourly price for 35 minutes: from about $0.08 (`oci-s3-ad1`) to about $0.37 (`aws-east1`).
- **Proof of it working:** none yet.\
  The tests cover both, but no real held exit has run, so the first one is the real test.
- **Undo:** `set_env.sh <cluster> PISOT_JOBS_STAY_FOR_HELD_MIN=0`, and delete the orchestrator line.

## What keeps tests out of the proof

Test work is kept apart from real results in several ways.

* **Places:** a test job's cells are in `<bucket>/queue/test-runs/<id>`, its files in
  `$DATA/speculative/<id>/`. Only a proof job can name a proof queue.
* **Proof jobs are plain:** certified caps, today's searcher and verifier, no `ENUM_Q_*` switches.
* **Checked twice:** by the command that writes the job and by the node that reads it
  (`check` in `cluster/jobs.py`).\
  `worker.py` still makes its own checks after that.

## Set up a node

These steps let a machine take jobs from the list.

1. **Address:** put the list next to the queues, and the same line on your own machine:

   ```
   PISOT_JOBS=s3://<bucket>/queue/jobs                          # node.env
   echo 's3://<bucket>/queue/jobs' > ~/.config/pisot/jobs_uri   # your machine
   ```

2. **Permission:** the node needs get, put, delete and list on `queue/jobs/*`, on
   `queue/test-runs/*` and on each proof queue it may be given.\
   A role that covers `queue/*`
   has this.\
   An access key limited to one proof queue does not.
3. **Restart** the node's service.

`PISOT_MODE`, `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_CAPS_MODE` and the `PISOT_TEST_*` lines are then
ignored.\
The budget, price, notices, feed and relay lines still count.\
To go back, remove
`PISOT_JOBS` and restart.

## How it is built

These are the files that do the work.

* **`cluster/jobs.py`:** the job format, the safety checks and the list in S3.
* **`cluster/node/job_loop.py`:** the node's loop.\
  `run.sh` hands over to it, and it starts
  `run.sh` again once per job, so jobs share all of today's code for the feed, budget, notices
  and draining.
* **`cluster/ops/job.py`:** the commands.\
  It reads job specs and node reports 8 at a time (`PISOT_JOBS_READERS`) and keeps the specs it read, by ETag, in a cache file, so the next run reads only what changed.\
  `PISOT_JOBS_CACHE_DIR` sets the cache folder (default `~/.cache/pisot`) and `off` turns the cache off.\
  Nodes keep their copy in memory only.
* **Tests:** `python3 -m unittest cluster.node.test_jobs -v`.

## Limits

These are the things jobs do not handle.

* **Budget:** a job's own budget is counted per node, and there is none for the job as a whole.
* **Dashboard:** it shows a job as the test or proof work it is, but has no view of the list.
* **`--alone` jobs** keep their progress on one node's disk.\
  `release` lets another node start
  such a job from zero.\
  A program job is the exception: after `release`, the next node fetches
  the output copied so far and carries on with the same commit.
* **Finished jobs** stay in the list, hidden unless you pass `--all`.
* **One commit for a whole node:** a job can swap the searcher or the verifier, but not all of the node's code.\
  `test.sh --set PISOT_REF=<branch>` does that on a held node.

## What is left before jobs are the only way

A node can still be told what to do in three ways: its own settings, a test run's settings, or the job list.\
The aim is to keep only the job list.\
Jobs now cover the kinds of work the other two can start, and nothing has been removed yet.

These steps come next, in this order.\
Each is its own pull request or its own decision.

1. **Put every node on the list.**\
   Set `PISOT_JOBS` on each node while it is stopped, and check that it can reach S3.\
   `docs/fleet.json` once said `gcs-cent1` has no S3 access.\
   Its cluster file sets `PISOT_JOBS`, the work queue and the status feed, and the job list shows it reporting and taking `certsearch-stage2b-3` (read on 2026-12-25).\
   Whether its S3 credentials work from the node was not tested, so check that one first.
2. **Move the scripts that need the older ways.**\
   `deploy.sh`, `oci_burst.sh` and `release.sh` use `PISOT_HOLD`.
3. **Make `test.sh` a short front for `job.py`,** so its commands keep working.
4. **Remove the rest:** the test settings file, `PISOT_MODE` and `PISOT_HOLD` as things a person sets.\
   A held node is then a node with no job and `PISOT_POWEROFF_WHEN_IDLE=0`.

The checks that keep tests out of the proof stay as they are: in `job.py`, in the node and in `worker.py`.
