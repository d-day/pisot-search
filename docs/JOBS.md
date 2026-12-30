# Jobs

Future home: pisot-fleet (splits with pisot-lab: test-run fault hooks and Lean bundle experiments)

When `PISOT_JOBS` is set in `node.env` (off by default), a node pulls the highest-priority job from a shared list.
Whether work counts toward the proof is a property of the job, not the node.
Without `PISOT_JOBS`, nodes use `PISOT_MODE` and `PISOT_T_MIN`/`PISOT_T_MAX`.

## Use it

These commands list, start, stop, and preview jobs.

```
python3 cluster/ops/job.py status [--json] [--all] [--live] # fast fleet + jobs (~0.7 s, no credentials)
python3 cluster/ops/job.py fleet [--json] [--live]         # nodes, cores, cpu%, free disk, price and budget
python3 cluster/ops/job.py list
python3 cluster/ops/job.py start bench-1 --t 9 --kind benchmark --by Drew --alone
python3 cluster/ops/job.py start redo-1 --cells B13.1.7 B13.1.8 --kind verification --by Drew
python3 cluster/ops/job.py start t14 --t 14 --proof --queue s3://<bucket>/queue/t14
python3 cluster/ops/job.py start bench-1 --priority 5    # interrupts anything lower
python3 cluster/ops/job.py start bench-1 --t 9 ... --pick-only   # preview pick; writes nothing
python3 cluster/ops/job.py start bench-1 --t 9 ... --wake auto   # queue; pick and start node
python3 cluster/ops/job.py stop bench-1                  # saves place
python3 cluster/ops/job.py start bench-1                 # resumes
```

- **`fleet` source order:** (1) public HTTPS `status_fleet.json` (fresh within `5 min`, `~0.7 s`, no credentials; skipped by `--live`); (2) cluster files (`PISOT_CLUSTERS_DIR`, `cluster/ops/clusters/`, `~/.config/pisot/clusters_dir`, `~/pisot-ops-main`); (3) `status_orchestrator.json` fallback (cores and `$/hr` from `docs/fleet.json`). Prints `== Fleet (source: ...; checked N s ago)` (stderr with `--json`).
- **Behind warning:** warns `WARNING: this checkout is N commits behind origin/main` (fetches once/hour; `PISOT_NO_BEHIND_CHECK=1` disables). When warned, run `git fetch` and read `git show origin/main:AGENTS.md`.
- **`status` exit codes:** `0` both read, `2` one read, `1` neither. `local-pc` is absent from the orchestrator feed; check locally.
- **Test by default:** requires `--proof` and `--queue` to count toward the proof.
- **Starting nodes:** starts no machine unless `--wake auto` (system picks) or `--wake N` is passed (see "Wake nodes"). Warns when no eligible node reported recently.
- **Test descriptions:** new test jobs require `--what`, `--learn`, and `--series` (`docs/TEST_RUNS.md`). Nodes re-check and skip jobs missing them (`job.py list` shows why; `job.py wake` refuses them). Proof, stopped, and finished jobs are exempt.
- **`--alone`:** assigns whole job to one node (benchmarks). Otherwise nodes share cells.
- **`--cells B13.1.7 B13.1.8`:** format `CASE T.DELTA.L` (options after id). Without `--t`, cells determine rows. Cells past the L cap remain skipped. In proof jobs, limits claims only; already-done cells are not reopened.
- **`--disk-gb 400`:** estimated added GB (plus 20% headroom; see "Disk size").
- **`--node aws-east1`:** restricts to named node(s); repeatable.
- **`--searcher`, `--verifier`, `--enum-q`:** code/switch overrides, test jobs only (`docs/TEST_RUNS.md`). Cuts use `docs/EVALUATE.md`.
- **`--survivors <file>`:** checks known survivors with no search. With `--batch N --code <commit id>`, nodes share `N` survivors per item (`docs/WORK_LIST_JOBS.md`).
- **`--certs`, `--recheck`, `--watch-unit`:** see "Certificates and watches".
- **`--budget 2`:** per-node dollar cap (see "Budget of a job").
- **`--workers 16`:** overrides cores (test jobs only).
- **`--dry-run`:** checks and prints without writing. With `--wake`, still writes the job and dry-runs only the wake.
- **`--set PISOT_TEST_...=value`:** test setting (see "Test settings").
- **`--copy-results` / `--no-copy-results`:** default on for new search/checker test jobs; off by default for proof, program, `--disk-gb`, and `--big-results`. Applies to new jobs only.
- **`--snapshot-min MIN`:** with `--copy-results`, uploads snapshots every `MIN` minutes (off by default).
- **`--program` with `--code`:** program job (see "Program jobs"). `--bundle FILE.tar.gz` adds private input (see "Bundles and Lean projects").
- **Immutable settings:** use a new id to change settings. Only priority, nodes, note, and description can change.

## Follow a job and read its results

These commands follow jobs via S3 after nodes may already be off.

```
python3 cluster/ops/job.py wait recheck-1        # progress, then results and report
python3 cluster/ops/job.py results recheck-1     # copy what nodes sent so far
```

- **`wait`:** prints on change (at most ~1/min). Exits `0` only if finished with no failed checks (rechecks/certs require a pass verdict; missing = `1`).
- **Missing folder yet:** node uploads a few seconds after marking done. If `<node> ran this job but nothing from it is here yet` appears (exit `1`), retry `results` in ~30 s.
- **Paths:** `<bucket>/queue/test-runs/<id>/results/<node>/` → `~/pisot-test-runs/<id>/<node>/` (or `$TEST_RUNS_DIR`), printing `report.md`. Copies everything except code, builds, checkpoints, and packages.
- **Logs:** includes `worker_excerpt.log` (last 4 MB gained during job, incl. S3 call counts), `journal_excerpt.log` (`journalctl -u pisot-node`, last 2 MB; requires `SupplementaryGroups=systemd-journal` from `bootstrap.sh`, else `not available`), and `node_settings.txt`.
- **Redaction:** blanks private settings (topics, tokens, keys, URLs, buckets), ARNs, 12-digit account IDs, instance IDs, IPs, `s3://`, `gs://`, and `ntfy.sh/` addresses. Settings not in `SHOWN_SETTINGS` (`cluster/node/job_loop.py`) show as `(set, not shown)`.
- **Timing & crash recovery:** uploads when job ends/stops on a node, before marking done. After a crash/power-off, uploads on next start if done, stopped, or reassigned. Failed copy warns but does not block job.
- **Snapshots (`--snapshot-min MIN`):** first at `MIN` min; 2 min timeout; never retried early; never counted as failed copy; skipped while draining; forbidden for proof jobs. Logs `snapshot N of the run folder copied to ... in S s` or `not copied to S3: why`. Report stores `snapshots: [copied, failed]` under `status.running_on`.

## How fast a job starts

Nodes poll the job list every `5 s` (since commit `1f0c0970`, previously `30 s`).
Follow with `job.py wait <id> --poll 5`; never sleep minutes between looks.

![Share of jobs a node had started, by wait, for three classes of start](assets/job_start_latency.svg)

Measured on `289` jobs (`2026-12-27` to `2026-12-29`) from `job.py start` to `status.ran_on`:

| Class | Median | 90% by |
|---|---|---|
| `already on` (105) | `13 s` | `18 s` |
| `powered off` (62) | `84 s` | `5.9 min` |
| `behind another job` (122) | `15 min` | `49 min` |

- **`already on`:** `100/105` started within `60 s` (slowest `5.1 min`).
- **`powered off`:** once on, median `11 s` (90% `28 s`, max `86 s`). Before power-on: median `61 s` (90% `5.7 min`, max `14 min`).
- **`behind another job`:** spent >`60 s` on prior jobs; none started within `60 s`.
- **Old system (`51` jobs, `2026-12-23` to `2026-12-26`, ledger-dated):** `already on` median `2.9 min` (17), `powered off` median `3.5 min` (33); cause not isolated; `11` transition jobs excluded.
- **Grace retry window:** `PISOT_IDLE_GRACE_SEC` defaults to `45` s (was `5` min until `2026-12-29`). Retries inside `45` s hit `already on`; fixes usually take longer (`powered off`, median `84 s`).
- **Look cost:** `9` objects, `0.63 s` with pinned `boto3` (~`6,500` req/h at `5 s`, <1¢). Without `boto3`, each object spawns `aws`.
- **No sign after 2 min:** run `job.py show <id>` (`status.waiting` names blockers).
- **Reproduce** ([COST_LEDGER.md](COST_LEDGER.md)):

```
python3 analysis/job_start_latency.py pull latency.json        # about 15 s; needs boto3
python3 analysis/job_start_latency.py report latency.json --svg docs/assets/job_start_latency.svg
```

## What `job.py show` and `job.py list` say about timing and code

These fields show real start times, blockers, and running commits.

- **`show`, `status.ran_on`:** real start/last note per node (`created_ts` is write time).
- **`show`, `status.running_on`:** `[done, total]`, snapshot counters, and commit.
- **`show`, `status.waiting`:** blockers and higher-priority waiting jobs (guide only).
- **`list`, nodes:** ends with `code <commit>` (12 chars; old until restart; absent from public feed).

## Certificates and watches

Same work as `test.sh --certs`, `--recheck`, and `--watch-unit`, on job nodes (`docs/TEST_RUNS.md`).

```
python3 cluster/ops/job.py start recheck-1 --recheck t14cuts2/out/root --node aws-west2 --budget 2 --what ...
python3 cluster/ops/job.py start certs-1 --certs /var/lib/pisot/data/certs-t15 --node aws-west2 --what ...
python3 cluster/ops/job.py start watch-1 --watch-unit 'p1kit-runner@*.service' --node oci-big-1 --what ...
```

- **Exactly one `--node`** (or `--same-node-as <earlier job>`), because files/units live on that machine. Always a test (no queue/cells/other code).
- **Update nodes first:** older nodes refuse these and now report unreadable jobs in `list`.
- **Watch power switch:** node stays on while the watched unit runs (even after `job.py stop`) until exit or budget cap. Watch only finite programs. `--wake` is refused for watches.

## Test settings

`--set` accepts only these settings, in test jobs only (`docs/TEST_RUNS.md`).
`PISOT_ASTRA_WALK` (proof path) is not a test setting.

- **`PISOT_TEST_CERTCHECK_MODE`** (`--certs`): `fast`, `exact`, or `both`.
- **`PISOT_TEST_RECHECK_SHA256`** (`--recheck`): required folder hash.
- **`PISOT_TEST_FOREIGN_GAP` / `PISOT_TEST_FOREIGN_WAIT`** (`--watch-unit`): seconds without unit to end / wait to start.
- **`PISOT_TEST_LEASE_TTL`** (searches): claim lease seconds without heartbeat.
- **`PISOT_TEST_CRASH_AFTER_SEC`** (searches): seconds until one crash (`1`–`3600`).
- **`PISOT_TEST_FAIL_CELL`** (searches): one cell (e.g. `B12.1.4`) that fails.
- **`PISOT_TEST_UPDATE_UNDER_JOB_SEC`** (searches): seconds into pinned job until update (`1`–`3600`).
- **`PISOT_TEST_AWS_LIB`** (searches): `1` pinned library; `0` `aws` CLI.
- **`PISOT_TEST_WINDOW`** (searches): round-robin window (`1`–`128`).
- **`PISOT_TEST_STARTUP_BENCH`** (searches): `1` run; `0` skip.
- **`PISOT_TEST_SHARE_LONG_SEC`** (searches): seconds before idle cores split a piece (`0`–`600`; `0` off).
- **`PISOT_TEST_SHARE_FANOUT`** (searches): in-memory fan-out splits (`0`–`16`).
- **`PISOT_TEST_SHARE_LOW_WATER`** (searches): low-water trigger (`0`–`128`).
- **`PISOT_TEST_DECOUPLE_CHECK`** (searches): `1` decoupled parallel check; `0` off.
- **`PISOT_TEST_CHECK_CHUNK_LINES`** (searches): chunk lines (`1`–`100000`).
- **`PISOT_TEST_SPLIT_BIAS_PCT`** (searches): split percentage (`10`–`90`).
- **`PISOT_TEST_INIT_E2_GEO`** (searches): `1` geometric `E2`; `0` uniform.
- **`PISOT_TEST_FLOWLINE_ENABLED`** (searches): `1` Flowline defaults; `0` off.
- **`PISOT_TEST_CLAIM_ORDER`** (searches): `list`, `longest`, `balanced`, or `random`.
- **`PISOT_TEST_SPLIT_DEPTH`** (searches): split depth (`0`–`99`).
- **`PISOT_TEST_LAZY_CLAIM`** (searches): `1` lazy claiming; `0` off.
- **`PISOT_TEST_PIECE_MIRROR`** (searches): `dynamo` or `0`.
- **`PISOT_TEST_PIECE_MIRROR_DRAIN_SEC`** (searches): drain seconds (`1`–`7200`).
- **`PISOT_TEST_PIECE_QUEUE`** (searches): `dynamo` or `0` ([PIECE_QUEUE.md](PIECE_QUEUE.md)).
- **`PISOT_TEST_PIECE_QUEUE_LEASE_SEC`** (searches): lease seconds (`60`–`3600`).
- **`PISOT_TEST_PIECE_QUEUE_SPILL_BYTES`** (searches): S3 spill threshold (`0`–`350000`).
- **`PISOT_TEST_PIECE_QUEUE_SHARE_SEC`** (searches): seconds before split (`0`–`600`).
- **`PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH`** (searches): split depth (`0`–`99`).
- **`PISOT_TEST_PIECE_QUEUE_BURST_SEC`** (searches): token bank seconds (`1`–`300`, default `2`).
- **`PISOT_TEST_PIECE_QUEUE_PROACTIVE_SPLIT`** (searches): `1` split new cell first; `0` off.
- **`PISOT_TEST_PIECE_QUEUE_FANOUT`** (searches): halve range children (`0`–`16`; `0` off).
- **`PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC`** (searches): paced table re-read (`0`–`30`, default `5`; `0` = every 30 s).
- **`PISOT_TEST_PIECE_QUEUE_TABLE_UNITS`** (searches): RCU/WCU per table (`1`–`200`, default `25`; paced to 80%; raise table capacity first).
- **`PISOT_TEST_PIECE_QUEUE_IO_WORKERS`** (searches): I/O threads (`1`–`16`).
- **`PISOT_TEST_PIECE_MIRROR_WRITERS`** (searches): mirror writer threads (`1`–`16`).
- **`PISOT_TEST_SURVIVORS_TIER`** (`--survivors`): `easy`, `hard`, or `all` (default; needs `.csv.gz`).
- **`PISOT_TEST_SURVIVORS_PART`** (`--survivors`): e.g. `1/4`.
- **`PISOT_TEST_BB` / `PISOT_TEST_BB_THREADS`** (`--survivors`): `python` or `c` / threads per survivor.
- **`PISOT_TEST_PROGRAM_AWS_KEY`** (`--program`): `1` passes only node's S3 key (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`) for Oracle/Google nodes; `0` default (AWS uses instance role).
- **`PISOT_TEST_WALK`** (`--survivors`): `python` or `fast` ([ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md)).
- **`PISOT_TEST_WALK_TRACE` / `PISOT_TEST_FIRST_HIT` / `PISOT_TEST_PROFILE`** (`--survivors`): `0` or `1`.
- **`PISOT_TEST_MAX_NODES` / `PISOT_TEST_LATE_CAP` / `PISOT_TEST_WALK_CAP_A` / `PISOT_TEST_WALK_CAP_B`** (`--survivors`): LLL budget / long cap / short caps A, B.

## Budget of a job

Optional per-node limit (`--budget`), test jobs only, max `$30`.

- **Measured:** node time at hourly price × 1.35 safety margin (estimate).
- **At limit:** saves place, leaves job alone (`list` shows why). Shared across 3 nodes = up to 3× budget.
- **Renewal:** survives restarts; reset by `start <id>` after stop or `start <id> --retry`. Unpriced machines (e.g. local PC) are unlimited.

## Wake nodes

Without `--wake`, starting a job never starts a machine.
`--wake` asks before starting (`--yes` skips); nothing runs in the background.

```
python3 cluster/ops/job.py start bench-1 --t 9 ... --wake 2       # queue, then start up to 2
python3 cluster/ops/job.py wake bench-1 --dry-run                 # preview wake
python3 cluster/ops/job.py wake bench-1 --wake auto               # system picks
python3 cluster/ops/evaluate.py run cut-7 ... --wake 1
```

### `--wake auto`: the system picks the node

Uses an already-up idle node first (not running another job, no `unmanaged` CPU <5 min old, no other `on` job waiting for it; pinned jobs `--node`/`--alone`/`--same-node-as` ignore busy checks).
Otherwise picks the cheapest eligible stopped node (1 machine).

- **Grace counts as off:** `grace_until` (`GRACE 0:32 left`) is judged as stopped (asks go/defer; skipped if queued jobs await it; `stay_up` stays `up`; <`90 s` past deadline or `powering_off` skipped). Race: node polls every `5 s`, may still power off in last seconds (re-run `job.py wake <id>`).
- **Output & approval:** prints `placement: ...`. With no one to ask, prints `not started: no one to ask here` and `job.py wake <id> --wake auto --yes`.
- **`--pick-only`:** previews pick on `start` without queueing (`docs/TEST_RUNS.md`).
- **`--wake N`:** up to 2 nodes (1 for `--alone`).
- **`--prefer fastest`:** picks most `vcpus` in `docs/fleet.json` (cheaper tie-break).
- **`--expedite`:** stored in job; implies `--prefer fastest`; allows heating second DynamoDB table (`docs/PIECE_QUEUE.md`, "The table pool").
- **`--table auto|NAME`:** stored in job, immutable; `auto` picks from pool and writes name. Older nodes refuse unknown fields.
- **Parallel cloud reads:** `start --wake` overlaps cloud reads with job list write (nothing starts until job is written; `PISOT_WAKE_PARALLEL=0` disables).

Eligibility checks (unreadable = no):

- **Opted in:** `WAKE=auto` in cluster file (local PC never woken).
- **Not parked by a person:** self-parked markers (out of work, idle, job done) are fine; human, budget cap, crash loop, or failed self-test keep it off (`start.sh` clears).
- **Powers off when idle:** reported by node; held/unreported nodes skipped.
- **Budget:** spend <95% of `min(hard_cap, pacing_cap_usd)` (Oracle: $90 hard, $30 pacing; missing pacing cap defaults to $30). Fleet total cap refuses >$200, warns >$160 (nodes' total since deploy).
- **Self-tests:** `PISOT_POST` defaults to `off`. Proof jobs require `post_passed` or a completed `post-*` self-test job.
- **Note:** parked markers do not stop AWS; persistent Spot stop behavior should be checked once.

### `--same-code` and `--expect-commit`: all nodes on one commit

Both checks are off by default.

- **`job.py start ... --same-code`:** refuses if eligible nodes (or all reporting in last 15 min) run more than one commit. Prints commits/nodes and `Nothing was added`. Cannot see stopped nodes.
- **`cluster/ops/start.sh <cluster> --expect-commit=SHA|main`:** checks booted commit (`START_EXPECT_COMMIT` sets without flag). Prints `code matches`, warns `CODE MISMATCH` (exit `3`, node stays on), or `UNCHECKED`.

## Program jobs

Runs a program from a git commit on one node and copies `{out}` to S3.
Update nodes first (`cluster/ops/update.sh`).

```
python3 cluster/ops/job.py start roots-1 --code runs/roots-1 --workdir analysis/t14 \
    --program "gen/drive.py data/windows.json {out}/root {workers}" \
    --cell-feed no --cell-feed-reason "It builds certificates from a list and visits no cells." \
    --pip numpy==2.5.5 scipy==1.18.1 --what ... --learn ... --series ...
aws s3 sync s3://<bucket>/queue/test-runs/roots-1/out ./roots-1
```

- **Code from git:** push to `runs/<id>` (never merge or force-push). First start pins commit in `program.json`. `job.py start` validates program/items against commit if fetched. Example building Rust: `rust/certsearch/suite.py`.
- **`--program`:** `.py` or `.sh` path from `--workdir` + args. Placeholders: `{out}`, `{workers}`, `{pylib}`, `{code}`.
- **`--cell-feed yes|no` (required, `CELL-VISIBLE`):** `yes` checks program/imports write `stages.json` and `split_` checkpoints; `no` requires `--cell-feed-reason` (20–160 chars). Warns if `no` looks like cell work. Checked at start only.
- **`--pip`:** pinned `name==version` packages only (no transitive deps); default Python has `mpmath` and `sympy`.
- **Output:** `{out}` synced every 5 min + end to `<bucket>/queue/test-runs/<id>/out/` with `program.log` and `program.json`. Past 100,000 files, sync stops. Write atomically (temp name + rename). Never deletes from S3.
- **Stop/resume/crash:** `job.py stop` sends `SIGTERM`, waits 3 min, kills, copies output; `job.py start` resumes with `PISOT_RESUME=1`. After `release`, another node pulls output and resumes. Reclaim gives 30 s (+ remainder of systemd's 75 s). Process group is killed on exit (except `kill -9`).
- **Exits:** `0` done; `3` (check failed) or `4` (incomplete) upload and set `GIVEN UP` without retry (`start <id> --retry` resumes); other exits retry 3× then `GIVEN UP`. Missing program refused immediately.
- **Trust:** runs as node's user (AWS role available on AWS; `--set PISOT_TEST_PROGRAM_AWS_KEY=1` passes S3 key on Oracle/Google). Restricted to repo pushers (bundles widen this). Always a test.
- **Budget & dashboard:** counts as busy (`test:<id>`). Cap gives up to 5 min to upload. Optional cell feed in run folder above `{out}`: `run.json` (`"work": "program"`, `cells`), `ckpt/split_<case>_<t>_<delta>_<L>.json`, `results.jsonl`, `stages.json` (`result`: `running`, `passed`, `FAILED`, `INCOMPLETE`, `stopped`).

## Bundles and Lean projects

Private `.tar.gz` input for a program job (not in git).
**Security note:** bundle scripts run as the node's user (with AWS instance role on AWS), so write access to `queue/test-runs/` in the bucket grants code execution on nodes.

```
tar -czf kit.tar.gz lean tools
python3 cluster/ops/job.py start p1-b18 --pick-only --program "run_lean_bundle.sh {bundle}/lean {out} {workers} P1Kit.Cover" \
    --code runs/p1-b18 --workdir analysis --bundle kit.tar.gz --disk-gb 30 --what ... --learn ... --series ...
```

- **Flow:** `start` hashes/uploads to `<bucket>/queue/test-runs/<id>/in/<sha256>.tgz` before writing job (`--dry-run`/`--pick-only` upload nothing). Node verifies SHA-256 and unpacks to `bundle/` once per hash; passes `{bundle}` and `PISOT_BUNDLE`.
- **Limits:** ≤500 MB `.tar.gz`, ≤4 GB unpacked, ≤200,000 files; plain files/dirs only (no traversal, links, devices); hash mismatch refused (no retry). Never copied out; `program.json` records hash. Immutable. Update nodes first.

### Lean projects

`analysis/run_lean_bundle.sh PROJECT_DIR OUT WORKERS [TARGET ...]` runs `lake build --log-level=error` (installs pinned x86-64 `elan` if missing; fails on Arm without Lean; Mathlib cache failure fails job).

- **Memory/disk:** no memory limit check yet; compare `job.py fleet` first and pass `--disk-gb`.
- **Output:** `build.log`, `progress.log`, `result.json`, `toolchain.log`, `cache.log` (`.lake` stays local). Optional `PROJECT_DIR/job_check.sh` runs with `OUT`.
- **Exit codes:** `0` done; `3` Lean/check error (`GIVEN UP`); `4` incomplete (`GIVEN UP`); `1` download/kill (retry 3×).
- **Tests:** `python3 -m unittest analysis.test_run_lean_bundle -v` and `cluster.node.test_jobs`. Not yet run on a real node.

## Work-list jobs

Program job split across nodes via DynamoDB (`docs/WORK_LIST_JOBS.md`).

```
python3 cluster/ops/job.py start sweep-1 --code <commit id> --workdir rust/certsearch \
    --program "run_item.py {item} {item_out} {workers}" --items items.jsonl --lease-min 15 \
    --what ... --learn ... --series ...
```

- **Contract:** `{item}` and `{item_out}`; writes `{item_out}/result.json` (`"complete": true`). `--code` is a full 40-digit commit id (local refs resolved/validated).
- **Failures & output:** item failing 3× is skipped (nodes exit `78`, `GIVEN UP`; use new id to rerun). Copies to `<node>/` with `work_list_summary.json` before recording completion. Not yet run on a real node.

## Pinned code

Runs a test job on a fixed 40-digit commit via `cluster/node/job_code.sh` (off by default; `--pin none` keeps default).

- **Refused at launch:** unknown commit, not reachable on `origin`, missing `cluster/node/job_code.sh` (oldest allowed), `HEAD`, proof jobs (`PROOF-PATH`), watches. With `--pin`, `--searcher`/`--verifier`/`--code` resolve to full IDs. Immutable. Leave out `--same-code`.
- **Node:** git worktree in `$DATA/code/<commit>` (shallow fetch 3×, `PISOT_PIN_FETCH_WAIT` default `15` s, never writes `FETCH_HEAD`). Copies `enum_q` if `enum_q.c` and `cluster/build_linux.sh` match (`.enum_q.sha`), else builds (~35 s). Runs pinned `cluster/node/run.sh` with `PISOT_SRC`. Keeps newest `PISOT_PIN_KEEP` (default `3`, ~176 MB each; unlinks `q_search_checkpoint` first).
- **Loop stays on node code:** `job_loop.py`, `cluster/jobs.py`, `update.sh`, idle `run.sh`.
- **Stop/fail:** stop during prep exits `75`; fetch/build failure exits `1` (retries). Logs `[pin] ready pin=... checkout=made|reused fetched=yes|no enum_q=copied|built|none sec=N keep=N`.
- **Caveats:** newer test settings ignored silently by older pinned `run.sh`. Older nodes refuse `pin` as `unknown field(s)`.

### What real runs showed

First pinned test runs (`2026-12-29`–`2026-12-30`; do not count toward proof): `run.json` `git_sha` held; oldest allowed `794f93de` worked; `t=11` on `oci-s3-ad1` survived kill, stop, and node update (`checkout=reused`, all 34 cells done); `enum_q=built` took 14–18 s, `enum_q=copied` 4 s. Power-off (e.g. Spot reclaim) not tested.

## Disk size

Nodes skip jobs whose `--disk-gb` estimate plus 20% headroom exceeds free disk (`skipped_disk` in `list`/`wait`).
Resuming nodes credit prior growth (`jobs_disk_growth.json`).

- **`--wake`:** skips nodes too small or without disk reports.
- **Records:** free GB in 5 GB steps; max growth per job kept locally (last 30 in report, last 100 in `jobs_ran.json`), polled every 10 s.
- **Sizing:** keep nodes small (`50 GB` on Oracle); compute larger disks from `--disk-gb` + system/headroom (`docs/FLEET.md`, "Disk sizes"). Cloud disk changes need approval (`AGENTS.md`).

## Local datasets and node affinity

Single-node (`"shared": false`) jobs keep their owner in `claims/<job id>.json` (`wake` honors it).

- **Follow-ups:** `job.py start follow-up --same-node-as earlier-job ...` pins to owner/runner (waits if unstarted).
- **Locate data:** `python3 cluster/ops/job.py where <job id>` (`--json`) reads `where/<job id>@<node>.json` (`speculative/<job id>`, `gb`, `first_ts`, `last_ts`, `running`/`ended`, `exists`), falling back to claim/reports/`--node`. Exits `1` if unknown. Does not know proof jobs, manual files, or later deletions.

## What a node does

Loop while on: (1) start/update (`PISOT_POST` defaults to `off`), (2) pick highest priority then oldest every `5 s` (`PISOT_JOBS_POLL_SEC`), (3) preempt for stop/higher priority (equal waits), (4) check updates between jobs (≤every 10 min), (5) grace (`PISOT_IDLE_GRACE_SEC`, default `45` s) then power off.

- **All cells done:** marks job done.
- **Other nodes hold remaining cells:** runs other jobs; returns when freed.
- **Manual copy running (exit `77`):** not a crash; retries after `20 s` (`RETRY_WAIT_SEC`, <45 s grace).
- **Cells set aside (exit `79`):** `GIVEN UP` (not done); `start <id> --retry` reruns.
- **Program exit `3`/`4`:** `GIVEN UP` (not done); `start <id> --retry` resumes.
- **3 consecutive crashes:** `GIVEN UP`; `start <id> --retry` clears.
- **Refused settings / job budget spent:** leaves alone (`--retry` renews budget).
- **Node budget cap:** powers off.
- **Unreadable S3:** running job continues. `PISOT_HOLD=1` stops work. Non-x86-64 runs tests only (`docs/ORACLE.md`).

### Held cells

`PISOT_JOBS_STAY_FOR_HELD_MIN` in `node.env` (default `0`, cap `120`; `35` covers 30-min lease) keeps a node idle instead of powering off after a held exit until cells free, job stops, or minutes pass.
Cost: hourly price for up to that duration.
Set with `cluster/ops/set_env.sh <cluster> PISOT_JOBS_STAY_FOR_HELD_MIN=35`.

### Fault settings

Test-only hooks (bad value or untriggered hook exits `2` for the first two; third verifies via `code <old> -> <new>` in `worker.log`):

- **Crash (`PISOT_TEST_CRASH_AFTER_SEC`):** kills worker + children once per node (marker in run folder); claims held for `PISOT_TEST_LEASE_TTL`. No report; notice max once/30 min.
- **Failing cell (`PISOT_TEST_FAIL_CELL`):** fails all pieces of one cell; drops after 3 errors, exits `79`. Incompatible with piece queue.
- **Update under a job (`PISOT_TEST_UPDATE_UNDER_JOB_SEC`):** pinned jobs only; runs plain `update.sh` (stray guard off; `ENUM_Q_VERSION` hold stays; never `--force`); use `120`+ s; marker `update_under_job_done.<job>`. Wait for `update.sh` (~90 s). Logs `fault hook:`.

### Switching on the held-cells settings

One rollout turns on node wait and orchestrator alert (each step needs `CLOUD-DEPLOY` approval per machine).
No real held exit has tested this yet.

| Setting | Where | Value |
|---|---|---|
| `PISOT_JOBS_STAY_FOR_HELD_MIN` | `node.env` | `35` |
| `ORCH_ALERT_UNSTAFFED_MIN` | `orchestrator.env` | `10` |
| `ORCH_JOBS_URI` | `orchestrator.env` | job list URI |

1. `cluster/ops/update.sh <cluster>` on each job node.
2. `cluster/ops/set_env.sh <cluster> PISOT_JOBS_STAY_FOR_HELD_MIN=35` (also add to private `clusters/<cluster>.env`).
3. Add `ORCH_ALERT_UNSTAFFED_MIN=10` (and `ORCH_JOBS_URI`, `NTFY_TOPIC`) to `~/.config/pisot/orchestrator.env`.
4. `sudo systemctl restart pisot-orchestrator`. Undo: set `0` and delete orchestrator line.

## What keeps tests out of the proof

Test isolation is enforced at multiple layers:

- **Places:** `<bucket>/queue/test-runs/<id>` and `$DATA/speculative/<id>/` (only proof jobs name proof queues).
- **Proof jobs:** certified caps, current searcher/verifier, no `ENUM_Q_*` switches.
- **Double-checked:** in `job.py` and node (`check` in `cluster/jobs.py`), plus `worker.py`.

## Set up a node

Enable job pulling on a node:

1. Add `PISOT_JOBS=s3://<bucket>/queue/jobs` to `node.env` and `echo 's3://<bucket>/queue/jobs' > ~/.config/pisot/jobs_uri` locally.
2. Grant get/put/delete/list on `queue/jobs/*`, `queue/test-runs/*`, and each proof queue (`queue/*` covers this).
3. Restart service. `PISOT_MODE`, `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_CAPS_MODE`, and `PISOT_TEST_*` are ignored; budget/price/notices/feed/relay still apply.

## How it is built

Core files and tests:

- **`cluster/jobs.py`:** job format, safety checks, S3 list.
- **`cluster/node/job_loop.py`:** node loop (spawns `run.sh` per job).
- **`cluster/ops/job.py`:** CLI; reads 8 at a time (`PISOT_JOBS_READERS`), ETag-caches in `PISOT_JOBS_CACHE_DIR` (default `~/.cache/pisot`, `off` disables).
- **Tests:** `python3 -m unittest cluster.node.test_jobs -v`.

## Limits

Known gaps in the job system:

- **Budget:** per node only (no whole-job cap).
- **Dashboard:** shows individual jobs, no list view.
- **`--alone`:** progress on one disk (`release` restarts from 0, except program jobs).
- **Finished jobs:** hidden unless `--all`.
- **Whole-node commit:** use `test.sh --set PISOT_REF=<branch>` on a held node (or `--pin` for a job).

## What is left before jobs are the only way

Migration steps (each its own PR/decision):

1. Put every node on `PISOT_JOBS` while stopped and verify S3 access (especially `gcs-cent1`: check credentials on node).
2. Move `deploy.sh`, `oci_burst.sh`, and `release.sh` off `PISOT_HOLD`.
3. Make `test.sh` a front for `job.py`.
4. Remove test settings file, `PISOT_MODE`, and manual `PISOT_HOLD` (held = no job + `PISOT_POWEROFF_WHEN_IDLE=0`).
