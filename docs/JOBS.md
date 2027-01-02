# Jobs

*Future home: `pisot-fleet` (splits with `pisot-lab`: test-run fault hooks and Lean bundle experiments)*

With `PISOT_JOBS` set in `node.env` (off by default), nodes pull the highest-priority job from a shared list.
Proof status belongs to the job, not the node; otherwise nodes use `PISOT_MODE`, `PISOT_T_MIN`, `PISOT_T_MAX`.

Job shapes: `search` (proof or test) and `program` (presets and scripts).

## Use it

List, start, stop, and preview jobs with `cluster/ops/job.py`.

```
python3 cluster/ops/job.py status [--json] [--all] [--live] # ~0.7 s, no creds
python3 cluster/ops/job.py fleet [--json] [--live]         # nodes, cpu%, disk, $/hr, budget
python3 cluster/ops/job.py list
python3 cluster/ops/job.py start bench-1 --t 9 --kind benchmark --by Drew --alone
python3 cluster/ops/job.py start redo-1 --cells B13.1.7 B13.1.8 --kind verification --by Drew
python3 cluster/ops/job.py start t14 --t 14 --proof --queue s3://<bucket>/queue/t14
python3 cluster/ops/job.py start bench-1 --priority 5      # interrupts lower
python3 cluster/ops/job.py start bench-1 --t 9 ... --pick-only  # preview only
python3 cluster/ops/job.py start bench-1 --t 9 ... --wake auto  # queue + wake
python3 cluster/ops/job.py stop bench-1                    # saves place
python3 cluster/ops/job.py start bench-1                   # resumes
```

- **`fleet` sources:** (1) public HTTPS `status_fleet.json` (≤`5 min`, `~0.7 s`, no creds; `--live` skips); (2) cluster files (`PISOT_CLUSTERS_DIR`, `cluster/ops/clusters/`, `~/.config/pisot/clusters_dir`, `~/pisot-ops-main`); (3) `status_orchestrator.json` (`docs/fleet.json` cores/`$/hr`). Prints `== Fleet (source: ...; checked N s ago)` (stderr with `--json`).
- **Behind warning:** `WARNING: this checkout is N commits behind origin/main` (hourly fetch; `PISOT_NO_BEHIND_CHECK=1` disables). Run `git fetch` and read `git show origin/main:AGENTS.md`.
- **`status` exits:** `0` both, `2` one, `1` neither. `local-pc` is absent from the feed.
- **Test default:** proof needs `--proof` and `--queue`. New tests need `--what`, `--learn`, `--series` (`docs/TEST_RUNS.md`); nodes skip missing ones (`list` explains, `wake` refuses). Proof, stopped, finished jobs are exempt.
- **Immutable:** new id to change settings; only priority, nodes, note, description change.

## Queue jobs ahead

Queue independent jobs before waking a node to avoid an idle shutdown between them.
Only queue work that has already been approved and can run without checking an earlier result.

For jobs restricted to the same named node, use `--node` on each and `--queue-only` to leave them waiting.
After both are queued, wake the first job with `job.py wake <first-id> --wake auto --yes`.
Each test job still needs its own cells or program, description, budget, and other required options.

Nodes choose eligible jobs by highest priority, then oldest creation time, then job ID for jobs created in the same second.
Equal-priority jobs wait their turn; higher-priority jobs can interrupt a running job.
Choose IDs that sort in the intended order if jobs could be created in the same second.
Do not queue a later job to run automatically if a result or stop rule must be checked first.

| Flag | Scope | Effect |
|---|---|---|
| `--alone` | search | One node only |
| `--cells CASE T.DELTA.L` | search | Limit claimed cells |
| `--node <name>` | all | Restrict node; repeatable |
| `--workers N` | test | Override cores |
| `--wake auto\|N` | start | Start node(s) |
| `--pick-only` | start | Preview; writes nothing |
| `--dry-run` | start | Check; writes nothing |
| `--budget USD` | test | Per-node cap |
| `--disk-gb N` | all | Added GB +20% |
| `--snapshot-min MIN` | copy | Periodic S3 snapshot |
| `--set K=V` | test | Allowlisted setting |
| `--s3-read` | program | Read-only S3 keys |
| `--bundle FILE.tar.gz` | program | Private input archive |

- **Notes:** `--cells` implies rows without `--t`; past-L-cap cells stay skipped; proof never reopens done cells. `--dry-run --wake` writes the job and dry-runs only wake. `--copy-results` / `--no-copy-results`: on by default for search/checker tests; off for proof, program, `--disk-gb`.
- **Overrides/presets:** `--searcher`, `--verifier`, `--enum-q` are test-only (`docs/TEST_RUNS.md`, `docs/EVALUATE.md`). Presets: `--certs`, `--recheck`, `--survivors` ("Certificates and rechecks"). Program: `--program`, `--code` ("Program jobs").

## Intent recipes

Front-ends emitting standard `job.py start` jobs with a cost quote, `run_about`, `--wake` approval, and dashboard feed on.

| Intent | Command | Defaults |
|---|---|---|
| Measure cut | `job.py measure-cut <id> --searcher <ref>` | `$2`, `default`, `verification` |
| Check parity | `job.py check-parity <id> --searcher <ref>` | `$1`, `--t 9`, `verification` |
| Estimate cost | `job.py estimate-cost <id> --t <14..17>` | `$2`, `eta`, `--sub-timeout 120` |

- **Example:** `job.py measure-cut cut-7 --searcher <sha> --enum-q ENUM_Q_X=1 --pick-only --what "..." --learn "..." --series "..."` previews pick/quote; `--wake auto` starts in `13 s` warm / `84 s` cold median.
- **Scale:** `t=8` (`104` cells, `c4-highcpu-32`) took `52` core-s in `b529d4f` (`docs/TEST_RUNS.md`); `t=11` on GCP Spot cost `$0.62` (`README.md`).
- **Quote/verdict:** ledger core-s, cheapest wakeable node, wall time, USD (`t=14..17` unmeasured). `copy=True` + `evaluate.py report --json --out verdict.json` emit `shrink_factor` (95% CI), `cells_affected`.
- **Approval:** `--pick-only` writes nothing; `--wake auto` asks unless `--yes`.

## Follow a job and read its results

Follow jobs via S3 after nodes power off.

```
python3 cluster/ops/job.py wait recheck-1        # progress, results, report
python3 cluster/ops/job.py results recheck-1     # copy uploaded output
```

- **`wait`:** prints on change (≤~1/min); exits `0` only if done with no failed checks (rechecks/certs need pass verdict; missing=`1`).
- **Upload delay:** nodes upload before marking done; on `<node> ran this job but nothing from it is here yet` (exit `1`), retry `results` in ~`30 s`. After crash/power-off, uploads on next start if done/stopped/reassigned; failure warns, never blocks.
- **Paths:** `<bucket>/queue/test-runs/<id>/results/<node>/` → `~/pisot-test-runs/<id>/<node>/` (`$TEST_RUNS_DIR`), printing `report.md`; skips code, builds, checkpoints, packages.
- **Logs:** `worker_excerpt.log` (last 4 MB gained, S3 counts), `journal_excerpt.log` (`journalctl -u pisot-node`, last 2 MB; needs `SupplementaryGroups=systemd-journal`), `node_settings.txt`. Redacts topics, tokens, keys, URLs, buckets, ARNs, 12-digit account IDs, instance IDs, IPs, `s3://`, `gs://`, `ntfy.sh/`. Outside `SHOWN_SETTINGS` (`cluster/node/job_loop.py`) shows `(set, not shown)`.
- **Snapshots (`--snapshot-min MIN`):** first at `MIN` min, `2 min` timeout, no early retry, never failed copy, skipped draining, forbidden for proof. Logs `snapshot N of the run folder copied to ... in S s` / `not copied to S3: why`; stores `snapshots: [copied, failed]` under `status.running_on`.

## How fast a job starts

Nodes poll every `5 s` (`1f0c0970`, was `30 s`).
Use `job.py wait <id> --poll 5`; never sleep minutes between looks.

![Share of jobs a node had started, by wait, for three classes of start](assets/job_start_latency.svg)

Regenerate ([COST_LEDGER.md](COST_LEDGER.md)):

```
python3 analysis/job_start_latency.py pull latency.json        # ~15 s; boto3
python3 analysis/job_start_latency.py report latency.json --svg docs/assets/job_start_latency.svg
```

`289` jobs (`2026-12-27`–`2026-12-29`), `job.py start` → `status.ran_on`:

| Class | Median | 90% by |
|---|---|---|
| `already on` (105) | `13 s` | `18 s` |
| `powered off` (62) | `84 s` | `5.9 min` |
| `behind another job` (122) | `15 min` | `49 min` |

- **Breakdown:** `already on`: `100/105` ≤`60 s` (max `5.1 min`). `powered off`: `11 s` median once on (90% `28 s`, max `86 s`); `61 s` before (90% `5.7 min`, max `14 min`). `behind another job`: >`60 s` on prior jobs; none ≤`60 s`.
- **Old (`51` jobs, `2026-12-23`–`2026-12-26`):** `already on` `2.9 min` (17), `powered off` `3.5 min` (33); `11` transition excluded.
- **Grace/cost:** `PISOT_IDLE_GRACE_SEC`=`45 s` (was `5 min` until `2026-12-29`). Poll: `9` objects, `0.63 s` with pinned `boto3` (~`6,500` req/h, <1¢); without `boto3`, spawns `aws`.
- **No sign after `2 min`:** `job.py show <id>` shows the eligible waiting nodes or the current attempt's refusals under `status.blocked`.

## What `job.py show` and `job.py list` say about timing and code

Fields reporting real start times, blockers, and running commits.

| Output | Field | Meaning |
|---|---|---|
| `show` | `status.ran_on` | Start/last note |
| `show` | `status.running_on` | Progress, snapshots, commit |
| `show` | `status.waiting` | Blockers, higher-priority |
| `list` | `code <commit>` | 12-char running SHA |

- **`created_ts`:** write time; `status.waiting` is guide only; `code <commit>` updates on restart (absent from public feed).

## Certificates and rechecks

`--certs`, `--recheck`, `--survivors` are presets over `--program` (`certcheck_run.py`, `recheck_run.py`, `check_run.py`; `copy: true`, `--cell-feed yes`; `docs/TEST_RUNS.md`).
Active legacy `v: 1` specs refused (`#818`); `stopped`/`done` remain readable in S3 history.

```
python3 cluster/ops/job.py start recheck-1 --recheck t14cuts2/out/root --node aws-west2 --budget 2 --what ...
python3 cluster/ops/job.py start certs-1 --certs /var/lib/pisot/data/certs-t15 --node aws-west2 --what ...
```

- **Rules:** prints equivalent `--program` to stderr; requires exactly one `--node` (or `--same-node-as <job>`); always a test (no queue/cells/other code); update nodes first (older nodes refuse, list unreadable).

## Test settings

Allowlisted `--set` settings for test jobs (`docs/TEST_RUNS.md`); `PISOT_ASTRA_WALK` is never accepted.

| Setting | Scope | Values |
|---|---|---|
| `PISOT_TEST_CERTCHECK_MODE` | certs | `fast`/`exact`/`both` |
| `PISOT_TEST_RECHECK_SHA256` | recheck | Folder hash |
| `PISOT_TEST_LEASE_TTL` | search | Lease s |
| `PISOT_TEST_CRASH_AFTER_SEC` | search | `1`–`3600` s |
| `PISOT_TEST_FAIL_CELL` | search | Cell (`B12.1.4`) |
| `PISOT_TEST_UPDATE_UNDER_JOB_SEC` | search | `1`–`3600` s |
| `PISOT_TEST_AWS_LIB` | search | `1`/`0` |
| `PISOT_TEST_WINDOW` | search | `1`–`128` |
| `PISOT_TEST_STARTUP_BENCH` | search | `1`/`0` |
| `PISOT_TEST_SHARE_LONG_SEC` | search | `0`–`600` s |
| `PISOT_TEST_SHARE_FANOUT` | search | `0`–`16` |
| `PISOT_TEST_SHARE_LOW_WATER` | search | `0`–`128` |
| `PISOT_TEST_DECOUPLE_CHECK` | search | `1`/`0` |
| `PISOT_TEST_CHECK_CHUNK_LINES` | search | `1`–`100000` |
| `PISOT_TEST_SPLIT_BIAS_PCT` | search | `10`–`90`% |
| `PISOT_TEST_INIT_E2_GEO` | search | `1`/`0` |
| `PISOT_TEST_FLOWLINE_ENABLED` | search | `1`/`0` |
| `PISOT_TEST_CLAIM_ORDER` | search | `list`/`longest`/`balanced`/`random` |
| `PISOT_TEST_SPLIT_DEPTH` | search | `0`–`99` |
| `PISOT_TEST_LAZY_CLAIM` | search | `1`/`0` |
| `PISOT_TEST_QCACHE_REUSE` | search | `0` = A1 and B0 never use the shared A1B0 Q-cache in place of enumerating; `1` or unset = as before |
| `PISOT_TEST_PIECE_QUEUE` | search | `dynamo`/`0` |
| `PISOT_TEST_PIECE_QUEUE_LEASE_SEC` | search | `60`–`3600` s |
| `PISOT_TEST_PIECE_QUEUE_SPILL_BYTES` | search | `0`–`350000` B |
| `PISOT_TEST_PIECE_QUEUE_SHARE_SEC` | search | `0`–`600` s |
| `PISOT_TEST_PIECE_QUEUE_SPLIT_DEPTH` | search | `0`–`99` |
| `PISOT_TEST_PIECE_QUEUE_BURST_SEC` | search | `1`–`300` s (`2`) |
| `PISOT_TEST_PIECE_QUEUE_PROACTIVE_SPLIT` | search | `1`/`0` |
| `PISOT_TEST_PIECE_QUEUE_FANOUT` | search | `0`–`16` |
| `PISOT_TEST_PIECE_QUEUE_TABLE_REFRESH_PACED_SEC` | search | `0`–`30` s (`5`) |
| `PISOT_TEST_PIECE_QUEUE_TABLE_UNITS` | search | `1`–`700` (`25`) |
| `PISOT_TEST_PIECE_QUEUE_IO_WORKERS` | search | `1`–`16` |
| `PISOT_TEST_SURVIVORS_TIER` | survivors | `easy`/`hard`/`all` |
| `PISOT_TEST_SURVIVORS_PART` | survivors | Slice (`1/4`) |
| `PISOT_TEST_BB` | survivors | `python`/`c` |
| `PISOT_TEST_BB_THREADS` | survivors | Threads |
| `PISOT_TEST_WALK` | survivors | `python`/`fast` |
| `PISOT_TEST_WALK_TRACE` | survivors | `0`/`1` |
| `PISOT_TEST_FIRST_HIT` | survivors | `0`/`1` |
| `PISOT_TEST_PROFILE` | survivors | `0`/`1` |
| `PISOT_TEST_MAX_NODES` | survivors | LLL budget |
| `PISOT_TEST_LATE_CAP` | survivors | Long cap |
| `PISOT_TEST_WALK_CAP_A` | survivors | Short cap A |
| `PISOT_TEST_WALK_CAP_B` | survivors | Short cap B |

- **Notes:** `certs`/`recheck`/`survivors` also accept `--program`. Piece queue: [PIECE_QUEUE.md](PIECE_QUEUE.md) (`TABLE_UNITS` paces to 80%, raise capacity first; `TABLE_REFRESH_PACED_SEC=0` re-reads every `30 s`). `SURVIVORS_TIER` needs `.csv.gz`. `PISOT_TEST_WALK=fast`: [ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md). `--s3-read` (`PISOT_JOB_S3_READ=1`) passes `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`/`AWS_DEFAULT_REGION` on Oracle/Google (AWS uses role); `PISOT_TEST_PROGRAM_AWS_KEY` removed (`#818`).

## Budget of a job

Per-node `--budget` cap (test only, max `$30`).
Tests default `$2` (`0` defers to node cap); proof defaults `0`.

- **Measured:** node time × `$/hr` × `1.35` margin (3 nodes = ≤`3×`). Unpriced (`local-pc`) unlimited.
- **Limit/reset:** saves place, leaves alone (`list` explains). Survives restart; reset by `start <id>` after stop or `--retry`.
- **Attempt record:** `job.py show` includes the exit, progress, guarded spend and ordinary estimated spend when known. Run-folder copies include `attempts/<started_ts>.json`; a listed checkpoint directory stays on its node.
- **Comparisons:** when a compatible `--same-node-as` run folder is available, the report uses it as the baseline and shows wall time and total core time for matched completed cells.

## Wake nodes

Without `--wake`, `job.py start` starts nothing.
`--wake` asks first (`--yes` skips); nothing runs in background.

```
python3 cluster/ops/job.py start bench-1 --t 9 ... --wake 2   # start up to 2
python3 cluster/ops/job.py wake bench-1 --dry-run             # preview
python3 cluster/ops/job.py wake bench-1 --wake auto           # system picks
python3 cluster/ops/evaluate.py run cut-7 ... --wake 1
```

### A job no node can take

Nothing starts a node for a waiting job by itself: `wake auto` in the fleet table only means a node may be started.

- **`start` refuses:** without `--wake`, a job that no node on now may take is refused, and nothing is added or changed. Add `--wake auto`, or `--queue-only` to leave it waiting on purpose.
- **On now:** a report under `15 min` old with a job, or an idle node that stays up. An idle node that powers off counts only until its `grace_until`, or `grace_sec` + `30 s` after its report.
- **`wait` gives up:** after `5 min` with no such node on, `job.py wait` stops with exit `1`. The job stays on.
- **No placement:** a requested wake or preview exits `2` when it has neither an eligible running node nor a pick. A fresh retry ignores give-up reports from earlier attempts. An intentional `--queue-only` start stays queued.
- **Why:** `intr-g-4` (`2026-12-30`) was started without `--wake` 3.5 min after `gcs-cent1` powered off. The fresh report made `start` list it, and nothing ran for 2 h.

### `--wake auto`: the system picks the node

Up idle node first (no job, no `unmanaged` CPU <`5 min`, no waiting `on` job; pinned `--node`/`--alone`/`--same-node-as` ignore busy checks), else cheapest eligible stopped node (1).

- **Grace=off:** `grace_until` (`GRACE 0:32 left`) judged stopped (asks go/defer; skips if queued jobs await, `stay_up`, <`90 s` past deadline, or `powering_off`). Race with `5 s` poll: re-run `job.py wake <id>`.
- **Output/flags:** prints `placement: ...` (unattended: `not started: no one to ask here` + `job.py wake <id> --wake auto --yes`). `--pick-only` previews (`docs/TEST_RUNS.md`). `--wake N`: ≤2 (1 for `--alone`). `--prefer fastest`: max cores (from the cluster files). `--expedite`: implies `--prefer fastest`, heats 2nd DynamoDB table (`docs/PIECE_QUEUE.md`, "The table pool"). `--table auto|NAME`: immutable (`auto` writes name; older nodes refuse). `PISOT_WAKE_PARALLEL=0` disables parallel cloud reads.

Eligibility (unreadable = no):

- **Opt-in/idle:** `WAKE=auto` (`local-pc` never); reports idle power-off (held/unreported skipped).
- **Parked:** self-parked (out of work, idle, done) ok; human, budget cap, crash loop, failed self-test block (`start.sh` clears). Parked markers do not stop AWS (verify persistent Spot stop once).
- **Budget:** spent <`95%` of the node's own budget (`PISOT_BUDGET_USD` in its cluster file); unset = no start. Fleet (all clouds together) refuses >`$450`, warns >`$360`; no cloud's own limit is checked.
- **Self-test:** `PISOT_POST` defaults `off`; proof needs `post_passed` or done `post-*` job.

### `--same-code` and `--expect-commit`: all nodes on one commit

Both off by default.

- **`--same-code`:** refuses if eligible (or ≤`15 min` reporting) nodes run >1 commit (`Nothing was added`); ignores stopped nodes.
- **`start.sh <cluster> --expect-commit=SHA|main`:** (`START_EXPECT_COMMIT`) prints `code matches`, `CODE MISMATCH` (exit `3`, stays on), or `UNCHECKED`.

## Program jobs

Runs a git-commit program on one node; syncs `{out}` to S3 (`cluster/ops/update.sh` nodes first).

```
python3 cluster/ops/job.py start roots-1 --code runs/roots-1 --workdir analysis/t14 \
    --program "gen/drive.py data/windows.json {out}/root {workers}" \
    --cell-feed no --cell-feed-reason "It builds certificates from a list and visits no cells." \
    --pip numpy==2.5.5 scipy==1.18.1 --what ... --learn ... --series ...
aws s3 sync s3://<bucket>/queue/test-runs/roots-1/out ./roots-1
```

- **Code/args:** `runs/<id>` (no merge/force-push); first start pins `program.json` (example: `rust/certsearch/suite.py`). `.py`/`.sh` under `--workdir`. Placeholders `{out}`, `{workers}`, `{pylib}`, `{code}`, `{bundle}`, `{run_dir}`, `{run_id}`, `{data}` → `PISOT_OUT`, `PISOT_WORKERS`, `PISOT_PYLIB`, `PISOT_CODE`, `PISOT_BUNDLE`, `PISOT_RUN_DIR`, `PISOT_RUN_ID`, `PISOT_DATA`.
- **`--cell-feed yes|no` (`CELL-VISIBLE`):** `yes` checks `stages.json` + `split_`; `no` needs `--cell-feed-reason` (20–160 chars, warns if cell-like). Checked at start.
- **`--pip`/output:** pinned `name==version` (no transitive deps; default has `mpmath`, `sympy`). `{out}` syncs every `5 min` + end to `<bucket>/queue/test-runs/<id>/out/` (`program.log`, `program.json`); stops >`100,000` files; write atomically; never deletes S3.
- **Stop/resume/exits:** `stop`: `SIGTERM`, `3 min`, kill, copy; `start` sets `PISOT_RESUME=1`; `release` resumes elsewhere; reclaim `30 s` (+ systemd `75 s`). Exits `0` for done, `3` for a failed check, `4` for an incomplete result and `64` for invalid inputs. The last three require a new attempt or `--retry`. Other failures get up to three attempts.
- **Trust/budget:** node user (AWS role on AWS; `--s3-read` Oracle/Google; `PISOT_TEST_PROGRAM_AWS_KEY` removed `#818`). Repo pushers only (bundles widen). Always test; busy `test:<id>`; cap gives ≤`5 min` upload.
- **`DashboardFeed` (`cluster/job_helpers.py`):** used by `analysis/cube-pair/replay_job.py` above `{out}`: `run.json` (`"work": "program"`, `cells`), `ckpt/split_<case>_<t>_<delta>_<L>.json`, `results.jsonl`, `stages.json` (`running`/`passed`/`FAILED`/`INCOMPLETE`/`stopped`). No double-counting; failed cell needs `"ok": false` + `failed_cells` (red). Restarts keep finished rows, append 1 row on rerun. `sampled=True` tags `"sampled": true` (dots, `CELL-VISIBLE-KIND`).

Program jobs run from a Git export. Put a manifest next to the entry point to declare files it needs, for example `gen/drive.py.inputs.json`. Each key is a path from the repository root. Values are a lowercase SHA-256 digest or an empty string for a presence check.

```json
{"analysis/t14/data/windows.json": ""}
```

`job.py start --pick-only` checks these files in the export when the pinned commit is in the local clone. The worker repeats the manifest check before executing the program. Fetch the program commit locally to run the preflight before requesting a wake.

## Bundles and Lean projects

Private `.tar.gz` input (not in git).
Bundle scripts run as node user (with AWS role on AWS): `queue/test-runs/` write access grants node code execution.

```
tar -czf kit.tar.gz lean tools
python3 cluster/ops/job.py start p1-b18 --pick-only --program "run_lean_bundle.sh {bundle}/lean {out} {workers} P1Kit.Cover" \
    --code runs/p1-b18 --workdir analysis --bundle kit.tar.gz --disk-gb 30 --what ... --learn ... --series ...
```

- **Flow/limits:** uploads to `<bucket>/queue/test-runs/<id>/in/<sha256>.tgz` (`--dry-run`/`--pick-only` skip). Node checks SHA-256, unpacks to `bundle/`, sets `{bundle}`/`PISOT_BUNDLE`. Limits: ≤`500 MB` `.tar.gz`, ≤`4 GB` unpacked, ≤`200,000` files; plain files/dirs only. Hash mismatch refused (no retry). Immutable; not copied out; hash in `program.json`; update nodes first.

### Lean projects

`analysis/run_lean_bundle.sh PROJECT_DIR OUT WORKERS [TARGET ...]` runs `lake build --log-level=error` (installs pinned x86-64 `elan`; fails on Arm without Lean; cache fail fails job).

- **Output/tests:** no memory check yet (`job.py fleet`, `--disk-gb`). Writes `build.log`, `progress.log`, `result.json`, `toolchain.log`, `cache.log` (`.lake` local); optional `PROJECT_DIR/job_check.sh` gets `OUT`. Exits: `0` done, `3`/`4` `GIVEN UP`, `1` retry `3×`. Tests: `python3 -m unittest analysis.test_run_lean_bundle -v`, `cluster.node.test_jobs`. Not yet run on real node.

## Pinned code

Runs a job on a fixed 40-digit commit via `cluster/node/job_code.sh`.
Every new job is pinned.

- **Default:** without `--pin`, `origin/main` as this clone last fetched it; `job.py start` prints the commit.
- **Test jobs:** `--pin <commit|branch>` names other code; `--pin none` (the node's own code) is allowed only here, in speculative mode.
- **Proof jobs:** `origin/main` only; any other `--pin`, or `none`, is refused (`PROOF-PATH`).
- **Proof from `t = 14`:** the pinned checkout writes the cell records (its `run.sh` starts its own worker), so `job.py start` refuses a proof job that reaches `t >= 14` when the pin's `row_origin.py` lacks a `SEARCH_SWITCHES` name that `cluster/certify_rows.py` requires; so does a node's `job_code.sh` (exit `2`, `[pin] refused:` in `job.py list`) and the worker itself. Fix: `git fetch origin`, leave out `--pin`, update the nodes. Test jobs and `t <= 13` are not checked (`muse-resume/pipeline/switch_guard.py`, #942).
- **Proof results:** kept in the node's data folder, outside the checkout, so dropping a checkout loses nothing.
- **Restart:** starting an existing job again keeps its pin.
- **Node tests:** `PISOT_TEST_PIN_REPO` makes `job.py` look pins up in another clone, as `cluster/node/test_jobs.py` does; it is printed each time.

- **Refused:** unknown commit, not on `origin`, missing `job_code.sh`, `HEAD`, a proof job not on `origin/main`, watches. Resolves `--searcher`/`--verifier`/`--code` to full IDs; immutable; omit `--same-code`.
- **Node:** `$DATA/code/<commit>` worktree (shallow fetch `3×`, `PISOT_PIN_FETCH_WAIT`=`15 s`, no `FETCH_HEAD`). Copies `enum_q` if `enum_q.c`/`build_linux.sh` match (`.enum_q.sha`), else builds (~`35 s`). Runs pinned `cluster/node/run.sh` (`PISOT_SRC`). Keeps `PISOT_PIN_KEEP`=`3` (~`176 MB` each; unlinks `q_search_checkpoint` first).
- **Node code stays:** `job_loop.py`, `cluster/jobs.py`, `update.sh`, idle `run.sh`.
- **Stop/fail:** prep stop exits `75`; fetch/build fail exits `1` (retries). Logs `[pin] ready pin=... checkout=made|reused fetched=yes|no enum_q=copied|built|none sec=N keep=N`. Older `run.sh` silently ignores new settings; older nodes refuse `pin` (`unknown field(s)`).

### What real runs showed

First runs (`2026-12-29`–`2026-12-30`, non-proof): `run.json` `git_sha` held; oldest `794f93de` worked; `t=11` on `oci-s3-ad1` survived kill/stop/update (`checkout=reused`, 34 cells done); `enum_q=built` `14`–`18 s`, `copied` `4 s`.

### Interrupting a machine

`job.py interrupt` stops/resets the GCP Spot machine running a pinned test job, then restores it.
Needs `--yes`; GCP only; `simulate-maintenance-event` unused (Spot behavior undocumented).

| Way | Command | Behavior |
|---|---|---|
| `--how notice` | `gcloud compute instances stop` | Graceful stop; restarts |
| `--how abrupt` | `gcloud compute instances reset` | Power cut; waits lease |

- **Requires all:** `on`, `search` test, `--pin`, `--copy-results`, non-proof; 1 node marked `spot`, `gcp`, job node with a cluster file on this computer; `abrupt`: `PISOT_TEST_LEASE_TTL<=600` (default `1800`); boot id in `queue/up/<node>.json`; running now.
- **Run/record:** reads boot id, cuts, starts if stopped (costs money; preview warns), waits `600 s` for new boot id. Never stops job/repairs node. Saves `<job>-interrupt.json` next to results (`planned` before cut—refuses if save fails; updated after cut/new boot; post-cut fail warns). One finished cut/job. Sends node `stop` notice after cloud command.
- **Check (`job.py interrupt <job> --how <how> --check [--baseline <job>]`):** same host (needs finished matching-pin record; else exit `2`). Copies results; requires: (1) `shadow_ledger.jsonl` `run_id` starting before and after cut (by first event); (2) `worker_excerpt.log` `[pin] ready pin=`; (3) every `run_start` + `run.json` has pinned `git_sha`, clean tracked files; (4) `analysis/check_test_run.py` passes (no `--strict`), 0 `note:` lines (unless `--baseline <job>` names a finished, uncut job of the same cells and pin with identical checker notes; any difference or unqualified baseline gives `NOT CONFIRMED`), >0 cells compared. Prints compared/ledger-missing counts.
- **Lease wait (`abrupt`):** every cell claimed and unfinished at the cut must be taken back by a `task_claim` steal whose `prev_age_sec` exceeds `lease_ttl`, from another session, of a lease not released.\
  Runs from before claim logging lack these fields and print `NOT CHECKED`.\
  A cell that finished as the power went (answer in `results.jsonl`, `task_finish` lost, no claim after the cut) is named in the row and not failed: a worker claims every cell before it runs it.
- **Claim logging:** `cluster/s3_queue.py` reports what a claim found of the old lease; `worker.py` writes it on each `task_claim` steal (`prev_host`, `prev_age_sec`, `prev_released`, `prev_same_session`, `lease_ttl`), and a `task_held` event once per holder when a cell is still leased elsewhere.
- **Real runs:** `intr-g-1` (`notice`) and `intr-g-3` (`abrupt`) resumed and pass `--check --baseline intr-base-1` (`docs/TEST_RUNS.md`, "Losing the machine mid-job").
- **Not checked/proven:** notice vs `75 s` stop; GCP `reset`/`stop` Spot semantics; clock skew; joining nodes; `--alone`; Spot capacity; takeover; proof mode; AWS.

## Memory

`--memory-gb N` says how much memory the job needs (default `0`: none stated). A node with less, or one that does not report its memory, skips the job (`skipped_disk`, reason "memory is X GB, the job needs N GB") and `job.py start` lists it under the nodes that cannot take it.

- **Node memory:** read from `/proc/meminfo` and rounded UP to a multiple of 4 GB, because a "64 GB" machine reads about 62.
- **Old code:** an old node or orchestrator does not know the field. `jobs.check` refuses a job with an unknown field, so an old node lists it as `refused` and never wrongly takes it. A job that states no memory is stored without the field, so old readers still read it.

## Flex nodes

A flex Oracle node has no fixed size: the system makes a machine for it when a job needs one, inside money limits.

> [!NOTE]
> **TL;DR:** a `NODE_SHAPE=flex` Oracle node with `WAKE=auto` and state `none`/`terminated` can be created by `--wake auto` through `node.sh acquire`, inside money limits. Nothing is created without a go, unless the automatic setting is on.

- **Pick and question:** `--pick-only` and the go/defer question show the shapes and sizes it may be made at and the HIGHEST hourly price. A node that is already up comes first. Only `none` and `terminated` mean "no machine" (the state is read with `node_state_checked` from `lib.sh`; if that function is missing it is `unknown`, so no flex node starts).
- **First start:** a flex node with no machine and no report in the job list is a first start (nothing can be held on it), but only when the job list itself was read. A report that says it is held still refuses.
- **Unclear machines:** every flex cluster whose state is not `none`/`terminated` counts (`stopped` too: a flex node is a preemptible Oracle machine, which cannot be stopped, so `stopped` means its guest powered off while Oracle may still bill it) for the node, size and money limits (`terminating` counts). A stopped flex machine is never started or released by `wake`: it is skipped with a note to run `node.sh release <cluster>` first. A flex cluster whose state is `unknown` or empty, or whose cluster file could not be read, refuses ALL flex starts and is named. The state is read for every flex cluster, whatever its `WAKE`. A run limited to some names still counts every flex cluster.
- **Limits** (env, all on the computer that starts the node): `PISOT_FLEX_DAY_USD` `80`, `PISOT_FLEX_TOTAL_USD` `250`, `PISOT_FLEX_MAX_NODES` `6`, `PISOT_FLEX_MAX_BIG` `2` nodes at `PISOT_FLEX_BIG_VCPUS` `64` vCPU or more. A broken value falls back to the default; `0` means none may start.
- **What is counted:** spend so far plus what the running flex nodes and this start could still spend before the day ends (UTC), each at its highest price, up to its node cap room (`node_cap` minus what it has spent): the job's `--budget` does not shrink it, because the machine may take other jobs afterwards. The fleet-wide check still uses the job's limit. Unreadable spend refuses. Today's spend comes from the cost ledger when one is set, else the lifetime total (stricter). The fleet limits and job `--budget` still apply.
- **Simultaneous starts:** one lock on this computer; the facts of EVERY flex cluster are read again under it, and only `acquire` starts a flex node. Flex nodes in one run start one after another (fixed nodes still start together). A lock held by another process refuses with a message that says so. Two computers are not serialised: the overshoot is at most one start's exposure per extra computer. Limits only gate starts; running nodes are never stopped by them.
- **Exit codes of `acquire`:** `0` started; `3` Oracle had no capacity: the next eligible node is tried, and if none is left the job stays queued, said plainly; `4` Oracle refuses ALL new machines (account limit): the placement ends, no other flex node is tried, the job stays queued; anything else (`1`, a timeout) is unsure, a machine may exist even if the cloud still says none: no further flex node is started in that run, and the node is not tried again. `acquire` is passed `--max-hourly` with the price the limits were checked on.
- **Account limit wait:** while any flex status file (`status_flex_<cluster>.json`) has `state` = `account_limit` and `updated_ts` under 60 minutes old, no flex node is created. An `account_limit` attempt alone (a larger size refused, a smaller one accepted) starts no wait. A missing or unreadable file does not block; running and fixed nodes are unaffected.
- **A node left running past midnight:** nothing stops a running flex node. The limits only gate starts, so a node started late on one day and left running can pass both the day and the total limit. Its worst case is its own hard budget (`PISOT_BUDGET_USD`, for example $50 per Oracle node, so up to $300 for six nodes), not `$80` or `$250`. Check `job.py fleet --live` for flex nodes that outlive their job.
- **Automatic launch:** `PISOT_FLEX_AUTO_START=1` (default OFF) lets `--wake auto` create a flex node without asking, only when every node to start is a flex node. It never lifts a limit.
- **Kept disks:** `job.py disks <cluster>` lists a flex node's kept disks as `safe` / `not safe` / `unknown` with evidence. Report only; it deletes nothing. `safe` needs the shared store itself to show, for each job on record, a data note that says `ended` and results in S3 newer than the run's start; the job's settings and the node's latest report are not enough (a replacement machine reports under the same name). A job running now, an unreadable store, or a proof/queue job gives `unknown`; an uncopied run gives `not safe`.

## Disk size

Skips jobs where `--disk-gb` + 20% exceeds free disk (`skipped_disk`), crediting prior growth (`jobs_disk_growth.json`).

- **Wake/records:** `--wake` skips too-small/unreported nodes. Free GB in `5 GB` steps; growth kept locally (`30` report, `100` `jobs_ran.json`), polled `10 s`.
- **Sizing:** keep small (`50 GB` Oracle); size from `--disk-gb` + system/headroom (limits per cloud: `docs/disks.json`); cloud changes need approval (`AGENTS.md`).

## Local datasets and node affinity

Single-node (`"shared": false`) jobs store owner in `claims/<job id>.json` (`wake` honors).

- **Follow-up:** `job.py start follow-up --same-node-as earlier-job ...` (waits if unstarted).
- **Locate:** `python3 cluster/ops/job.py where <job id>` (`--json`) reads `where/<job id>@<node>.json` (`speculative/<job id>`, `gb`, `first_ts`, `last_ts`, `running`/`ended`, `exists`), fallback claim/reports/`--node`; exit `1` if unknown. Excludes proof, manual files, deletions.

## What a node does

Loop: (1) start/update (`PISOT_POST`=`off`), (2) pick highest priority then oldest every `5 s` (`PISOT_JOBS_POLL_SEC`), (3) preempt for stop/higher priority (equal waits), (4) updates between jobs (≤`10 min`), (5) grace (`PISOT_IDLE_GRACE_SEC`=`45 s`) then power off.

| Event | Result | Recovery |
|---|---|---|
| All cells done | Marks done | None |
| Others hold cells | Runs other jobs | Returns when freed |
| Exit `77` (copy) | Not crash | Retry `20 s` |
| Exit `79` (set aside) | `GIVEN UP` | `start <id> --retry` |
| Program `3`/`4` | `GIVEN UP` | `start <id> --retry` |
| 3 crashes in row | `GIVEN UP` | `start <id> --retry` |
| Refused / job budget | Leaves alone | `--retry` renews |
| Node budget cap | Powers off | Approval needed |

- **Other:** unreadable S3 continues running job; `PISOT_HOLD=1` stops; non-x86-64 tests only (`docs/ORACLE.md`).

### Held cells

`PISOT_JOBS_STAY_FOR_HELD_MIN` in `node.env` (default `0`, cap `120`; `35` covers 30-min lease) stays idle at hourly price after held exit until cells free, stop, or timeout.
Set: `cluster/ops/set_env.sh <cluster> PISOT_JOBS_STAY_FOR_HELD_MIN=35`.

### Fault settings

Test hooks; bad/untriggered exits `2` for first two.

- **Crash (`PISOT_TEST_CRASH_AFTER_SEC`):** kills worker + children once/node (marker in run folder); holds claims `PISOT_TEST_LEASE_TTL`; no report; notice ≤1/`30 min`.
- **Fail cell (`PISOT_TEST_FAIL_CELL`):** fails all pieces; drops after 3 errors, exit `79`. No piece queue.
- **Update under job (`PISOT_TEST_UPDATE_UNDER_JOB_SEC`):** pinned only; plain `update.sh` (stray guard off, `ENUM_Q_VERSION` hold stays, never `--force`); `120`+ s; marker `update_under_job_done.<job>`; ~`90 s`; logs `fault hook:`, `code <old> -> <new>` in `worker.log`.

### Switching on the held-cells settings

Enables node wait + orchestrator alert (`CLOUD-DEPLOY` approval per machine; untested live).

| Setting | Where | Value |
|---|---|---|
| `PISOT_JOBS_STAY_FOR_HELD_MIN` | `node.env` | `35` |
| `ORCH_ALERT_UNSTAFFED_MIN` | `orchestrator.env` | `10` |
| `ORCH_JOBS_URI` | `orchestrator.env` | job list URI |

1. `cluster/ops/update.sh <cluster>` on job nodes.
2. `cluster/ops/set_env.sh <cluster> PISOT_JOBS_STAY_FOR_HELD_MIN=35` (+ private `clusters/<cluster>.env`).
3. Add `ORCH_ALERT_UNSTAFFED_MIN=10`, `ORCH_JOBS_URI`, `NTFY_TOPIC` to `~/.config/pisot/orchestrator.env`.
4. `sudo systemctl restart pisot-orchestrator`. Undo: `0` and delete orchestrator line.

## What keeps tests out of the proof

Three isolation layers keep tests out of the proof.

- **Storage:** `<bucket>/queue/test-runs/<id>`, `$DATA/speculative/<id>/`.
- **Proof:** certified caps, current searcher/verifier, no `ENUM_Q_*`.
- **Double-check:** `job.py`, node (`check` in `cluster/jobs.py`), `worker.py`.

## Set up a node

Enable job pulling in three steps.

1. `PISOT_JOBS=s3://<bucket>/queue/jobs` in `node.env` and `~/.config/pisot/jobs_uri`.
2. Grant get/put/delete/list on `queue/jobs/*`, `queue/test-runs/*`, proof queues (`queue/*`).
3. Restart. `PISOT_MODE`, `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_CAPS_MODE`, `PISOT_TEST_*` ignored; budget/price/notices/feed/relay apply.

## How it is built

Core files and tests live in `cluster/`.

- **`cluster/jobs.py`:** format, safety checks, S3 list.
- **`cluster/node/job_loop.py`:** node loop (spawns `run.sh`).
- **`cluster/ops/job.py`:** CLI; `8` readers (`PISOT_JOBS_READERS`); ETag cache `PISOT_JOBS_CACHE_DIR` (`~/.cache/pisot`, `off` disables).
- **Tests:** `python3 -m unittest cluster.node.test_jobs -v`.

## Limits

Known gaps in the job system.

- **Budget:** per node only.
- **Dashboard:** individual jobs, no list view.
- **`--alone`:** one-disk progress (`release` restarts from 0, except program).
- **Finished:** hidden unless `--all`.
- **Whole-node commit:** `test.sh --set PISOT_REF=<branch>` on held node (`--pin` per job).

## What is left before jobs are the only way

Migration steps (each its own PR/decision).

- **Done (`#818`):** single job type (`search`/`program`), presets over `--program`, active legacy `certs`/`recheck`/`survivors` specs and `PISOT_TEST_PROGRAM_AWS_KEY` removed, cloud `test.sh` forwards to `job.py`.
1. Put all nodes on `PISOT_JOBS` while stopped; verify S3 (`gcs-cent1` creds).
2. Move `deploy.sh`, `oci_burst.sh`, and `release.sh` off `PISOT_HOLD` (Step 1 done: new `PISOT_JOBS` nodes default to `PISOT_HOLD=0`; `run.sh` still honors `PISOT_HOLD=1` until existing held nodes are cleared).
3. Remove `local-pc` `test.env`, `PISOT_MODE`, manual `PISOT_HOLD` (held = no job + `PISOT_POWEROFF_WHEN_IDLE=0`).
