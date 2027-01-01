# Live settings

A few node settings can be changed from the job list's bucket, so no node has to be touched, updated or restarted.
One command writes the change, and every running node reads it within about `10 s`.
A stopped node uses it as soon as it starts.

```
python3 cluster/ops/job.py config set PISOT_IDLE_GRACE_SEC=180    # every node
python3 cluster/ops/job.py config set PISOT_IDLE_GRACE_SEC=60 --node aws-east1
python3 cluster/ops/job.py config set PISOT_WORKERS=16 --node aws-east1     # used by the next job it starts
python3 cluster/ops/job.py config clear PISOT_IDLE_GRACE_SEC       # back to each node's own value
python3 cluster/ops/job.py config show                             # what is set, and who has applied it
```

## What can be changed

Eleven settings in two groups, each with a range that is checked before anything is written.
The first five apply while the node runs; the other six apply to the next job.

### While the node runs (phase 1)

These apply within about `10 s`, even to a node that is busy with a job.

| Setting | Range | Meaning |
|---|---|---|
| `PISOT_IDLE_GRACE_SEC` | 45 to 480 | Idle wait before power-off, seconds. |
| `PISOT_JOBS_STAY_FOR_HELD_MIN` | 0 to 120 | Idle wait for held cells, minutes. |
| `PISOT_DISK_WARN_PCT` | 1 to 50 | Free-disk level that warns, percent. |
| `PISOT_STATUS_FULL_SEC` | 10 to 60 | Full status upload interval, seconds. |
| `PISOT_BARK_TTL_SEC` | 0 to 600 | Bark notice delay, seconds; 0 keeps. |

* **Whole numbers only.** `config set` checks every word first; one wrong word writes nothing.
* **When it takes effect:** the grace period at the next countdown, the disk level at the next check, the status interval at the next upload and the Bark delay at the next notice.
* **Held cells:** the wait's deadline is set when a job ends, so a change applies to the next job that ends, not to a wait under way.
* **Not mid-countdown:** a node already counting down keeps its deadline.
* **Lower than the node's own:** a live `PISOT_IDLE_GRACE_SEC` of `60` on a node whose `node.env` says `600` makes that node power off sooner than before.
* **Cost:** `PISOT_JOBS_STAY_FOR_HELD_MIN` up to `120` keeps idle nodes billing for up to two hours each. The budget cap still applies.
* **Why 45 to 480 for the grace period:** a crashed job is offered again after `30 s` plus up to one `5 s` poll, a job that gave way after `20 s` (`RETRY_WAIT_SEC`); both must fit inside the grace. The budget guard's idle backstop is `10 min` after the grace starts and must outlast it.

### When the next job starts (phase 2)

The performance knobs, and one switch (`PISOT_QCACHE_REUSE`, below). The knobs do not change which cells are searched or what is excluded; they change how fast the work runs and how it is shared.

| Setting | Range | Meaning |
|---|---|---|
| `PISOT_WORKERS` | 1 to 128 | Workers per job; one node only. |
| `PISOT_WINDOW` | 1 to 128 | Cells claimed ahead. |
| `PISOT_SHARE_LONG_SEC` | 0 to 600 | Share timer, seconds; 0 never. |
| `PISOT_PIECE_QUEUE_SHARE_SEC` | 0 to 600 | The same timer, piece queue. |
| `PISOT_AWS_LIB` | 0 or 1 | S3 inside the worker, or `aws`. |
| `PISOT_QCACHE_REUSE` | 0 or 1 | `0`: A1 and B0 never finish from the shared A1B0 Q-cache. Test jobs only. |

* **Read when a job starts.** `run.sh` and `worker.py` read these once, so the job loop hands them over with the job, as if the node's own `node.env` held them. A job already running keeps what it started with; the next job gets the new value.
* **A job's own setting wins.** A job that names its worker count (`--workers`) keeps it, and a test run's `PISOT_TEST_WINDOW`, `PISOT_TEST_SHARE_LONG_SEC`, `PISOT_TEST_PIECE_QUEUE_SHARE_SEC`, `PISOT_TEST_FLOWLINE_ENABLED` or `PISOT_TEST_AWS_LIB` replaces the live value inside `run.sh`.
* **Two share timers.** A shared proof job uses the piece queue, so `PISOT_PIECE_QUEUE_SHARE_SEC` is the one that acts there; `PISOT_SHARE_LONG_SEC` and `PISOT_WINDOW` act only on a job that does not use the piece queue.
* **`PISOT_WORKERS` is for one node.** Nodes have 2 to 32 cores, so `config set PISOT_WORKERS=16` without `--node` is refused, and a fleet file that holds it is ignored for that name. It is recorded in neither `docs/fleet.json` nor a cluster file, so `config show` is where to see it.
* **Too many workers** only slows a node down once they pass its cores, or can run it out of memory; the range stops at `128`, the same bound as the window. A low value does not shrink the load of a work-list job, whose items each get `workers // item concurrency`, at least one.
* **`PISOT_AWS_LIB=0` has a cost.** The piece queue needs `botocore` inside the worker, and without the pinned copy a node with no system one refuses to start such a job. Use `0` only to test; `1` is the default.
* **`config show` says** `read; ... used from the next job` until a job has started with the value, then `applied`. A job with its own setting never takes the live one, so that value can stay at `read`; after a `clear`, the line names what the last job started with.
* **`PISOT_QCACHE_REUSE=0` turns off a shortcut, and is for test jobs.** With `0`, A1 and B0 cells are enumerated and never finished from the shared A1B0 Q-cache (`muse-resume/pipeline/qcache_reuse.py`, `docs/reviews/twin-pair_A17_reuse_off_review.md`). Unset or `1` is today's behaviour; nothing changes until someone sets a value.
* **A proof job ignores the live value.** It runs the node's own `PISOT_QCACHE_REUSE` from `node.env`, as before, and `config show` never counts it as applied for a proof job. Turning reuse off on proof nodes stays a per-node `PROOF-PATH` decision (review section 6). `config set` still pings the phone for every change.
* **A test run's own choice wins.** `PISOT_TEST_QCACHE_REUSE` replaces the live value inside `run.sh`, which logs `PISOT_QCACHE_REUSE=<v> from PISOT_TEST_QCACHE_REUSE` at the start of the job.
* **Where the value came from,** in that job's node log: `live settings PISOT_QCACHE_REUSE=0` (the bucket), the `run.sh` line above (a test setting), or neither (`node.env`, or unset). The worker's own `qcache_reuse=off` line shows the value it ended up with.
* **Mixed nodes stop a shared test run.** A shared test run locks to the value of the first node that touches it and the others stop when theirs differs, so set it fleet-wide (no `--node`) or on every node of the run.
* **The walk engine is not here.** Changing `PISOT_ASTRA_WALK` needs the queue drained and clean local progress on every node (`docs/ASTRA_WALK_FAST.md`, "One walk per queue"), which a value each node reads at its own next job cannot give. It stays a decision in `node.env` or `set_env.sh`.

## Where it lives and who wins

The settings sit in two small objects in the bucket, and each node keeps a local copy of what applies.

* **Objects:** `queue/jobs/live/fleet.json` for every node, and `queue/jobs/live/node-<name>.json` for one node.
* **Order:** a node's file wins over the fleet's, and either wins over the node's own `node.env` and any flag.
* **Privacy:** the path is under `queue/`, which the bucket refuses to anonymous readers (the `status_*.json` objects are public). The values are plain numbers, never secrets.
* **Local copy:** `$DATA/live_settings.json`, written by the job loop every `10 s`. It holds the values that apply, where each came from, anything refused and the ETags read.
* **Who reads it:** `run.sh` (`live_get`), `job_loop.py` (also for the job-start settings), `watch_status.py`, `node_watch.py` and `pisot_ntfy.py`, through `cluster/live_settings.py`.
* **Writes:** `config set` and `config clear` read the object, change it and write it back only if nobody else changed it meanwhile. `clear` leaves an empty file rather than deleting it.
* **A broken object:** one that is not valid JSON makes both commands fail; remove it by hand (`aws s3 rm`) and set again.

## Safe by design

Nothing happens unless a valid object exists, and several things switch it off.

* **Nothing set, nothing changes.** With no object, an older node, or no file, every node uses its own value.
* **A value out of range is left out,** with a log line `live setting ...: refused`; the other values in the file still apply.
* **S3 unreadable:** the last file stays for `15 min`, then the node's own values apply again.
* **Test runs:** a node under `test.sh` (its overlay `PISOT_TEST_OVERLAY` is set) never uses live settings, so a test keeps the grace `test.sh` gave it. Test jobs started with `job.py` do use them (except the walk engine).
* **Opt-out:** `PISOT_LIVE_SETTINGS=0` in `node.env` turns it off for one node; `config show` then says `waiting` for it for good.
* **A phone notice** (`settings changed`) goes out on every `config set` and `config clear`, like other changes from outside the node.
* **A mistyped `--node`** is refused unless the node has reported; `--force` allows a node that has not started yet.

## What is not here, on purpose

Some settings stay out of reach, because a wrong value costs money, runs code or changes the proof.

* **Money:** budgets and caps (`PISOT_BUDGET_USD`), power-off switches, `PISOT_CLOUD_STOP`.
* **Code:** `PISOT_REPO_URL`, `PISOT_REF`, the test searcher and verifier. Write access to the bucket would then run code on every node.
* **What the search excludes:** `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_CAPS_MODE` and the rest of the proof path (`PROOF-PATH` in `AGENTS.md`).
* **Secrets and identity:** notice topics, keys, tokens, node name, machine type.
* **Boot-time settings** (`PISOT_STARTUP_BENCH`, `PISOT_UP_PUSH`): they are read before the job loop has read S3, so a live value could never reach them.
* **The rest of the performance family:** `PISOT_SHARE_FANOUT`, `PISOT_SHARE_LOW_WATER`, `PISOT_DECOUPLE_CHECK`, `PISOT_INIT_E2_GEO`, `PISOT_FLOWLINE_ENABLED` and the other piece-queue settings. They stay in `node.env` (or a test run's `PISOT_TEST_*` choice) until someone has measured them as live knobs.
* **The walk engine:** `PISOT_ASTRA_WALK`, for the reason in the phase 2 list above.

## Checking and fixing

Start with `config show`, then look at the node.

* **Who has it:** `job.py config show` compares what each node's last report says it applies with what it should. `old code` means the node has not updated yet.
* **On a node:** `python3 /opt/pisot/src/cluster/live_settings.py show`, and `journalctl -u pisot-node | grep 'live setting'` (a line for each change and each refusal).
* **A node that ignores it:** it has no `PISOT_JOBS`, an older commit, a test overlay, `PISOT_LIVE_SETTINGS=0`, or its local file is over `15 min` old.
* **Tests:** `python3 -m unittest cluster.test_live_settings -v`.

## Adding a setting

Four steps, and the last is a rule.

1. Add it to `SCHEMA` in `cluster/live_settings.py` with a range (`int`, `flag` or `choice`).
2. Make the code that uses it call `live_settings.get(NAME)` or `effective(NAME, default)` when it needs the value, not once at start-up. A setting a child process reads once at start goes in `AT_JOB_START` instead, and the job loop hands it over.
3. Add a test that the value follows the live file, and a row to the table above.
4. A setting that touches money, code or the proof path needs approval first (`AGENTS.md`).
