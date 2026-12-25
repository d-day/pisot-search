# Test runs

A test run executes real work on real nodes (`PISOT_MODE=speculative`) without ever touching or counting toward the proof.\
Use it to test searcher/verifier changes, work stealing, timers, survivor checks, certificate checks, external watches, or dashboard changes; on `PISOT_JOBS` nodes, `cluster/ops/job.py` starts every run type below without editing `node.env` ([`docs/JOBS.md`](JOBS.md)).

## Plain-English description (`--what`, `--learn`, `--series`)

Every test run requires three plain-English answers shown behind the dashboard's `‹ about` button; runs without them refuse to start (rules in `cluster/run_about.py`, omitted from short examples below).

| Flag | Question answered | Example |
| :--- | :--- | :--- |
| `--what` | What is going on, and why now? | `"Seven pieces of the t=12 row are searched with only 16 searches at once instead of 32."` |
| `--learn` | What will we know afterwards? | `"Whether the second half of the processors really adds speed. If not, smaller machines would do."` |
| `--series` | Which larger set of tests is it part of? | `"Run 3 of 9 in a comparison of machine settings."` or `"This test stands alone."` |

| Validation rule | Behaviour |
| :--- | :--- |
| Rejected text | Missing answers, sentences `> 30` words, code/file/cell names, jargon (`survivor`, `ledger`), or duplicated `--what` text from another run. |
| Enforcement | Checked by `test.sh`, `job.py`, `deploy.sh`, and `worker.py` (in-progress runs continue); truthfulness still needs a human read. |
| Overrides | `docs/test_notes.json` supplies text for self-tests and legacy runs and overrides matching run IDs. |

## Starting a run (`local-pc`, cloud, or manual `node.env`)

`cluster/ops/test.sh` manages runs on `local-pc` (`PROVIDER=local`, free) or held cloud nodes (`PISOT_HOLD=1`), writing `test.env` without modifying `node.env`.\
It refuses proof nodes, busy nodes, and `PISOT_JOBS` nodes (use `job.py` there).

### Local PC (`local-pc`, from WSL `cluster/ops/`)

```bash
./test.sh local-pc start --t 11 --kind verification --by Drew   # node must be stopped
./test.sh local-pc wait                                         # keep WSL open; resumes via start.sh if WSL closes
./test.sh local-pc end                                          # drains, restores node, prints check command
```

### Held cloud node (`PISOT_HOLD=1`, from WSL `cluster/ops/`)

```bash
./test.sh gcs-cent1 start --t 9 --kind smoke --by Drew          # powers on if off; budget default $2
./test.sh gcs-cent1 wait                                        # copies folder to ~/pisot-test-runs/<run-id>/ & prints report
./test.sh gcs-cent1 start --survivors <file> --run-id next      # reuses node within --keep (default 20 min)
./test.sh gcs-cent1 end                                         # drains and powers off
```

| Shared `test.sh` option | Behaviour |
| :--- | :--- |
| Code safety | `start` updates to `PISOT_REF` and refuses old code that lacks test-run isolation. |
| `--cells B13.1.7,B13.1.8` | Limits search and dashboard display to named cells (`CASE T.DELTA.L`). |
| `--shared` | Shares cells via S3 test queue (default runs alone on `local-pc`). |
| `--set KEY=VAL` | Passes extra test overrides (e.g. `PISOT_TEST_VERIFIER=<commit>`, `PISOT_REF=<branch>`). |
| `local-pc` feed | Needs `PISOT_STATUS_S3_URI` ending in `/status_local_pc.json`. |

### Manual `node.env` (any stopped node)

Nodes with the same `PISOT_SPECULATIVE_RUN_ID` and `PISOT_S3_QUEUE`/`PISOT_TEST_QUEUE` share and steal cells; use a new ID to start from zero (same ID resumes).

```bash
PISOT_MODE=speculative
PISOT_SPECULATIVE_RUN_ID=t10-steal-1
PISOT_TEST_KIND=smoke             # smoke | benchmark | verification | eta (dashboard label only)
PISOT_TEST_BY=Drew
PISOT_TEST_ABOUT=<from: python3 cluster/run_about.py --what ... --learn ... --series ...>
PISOT_T_MIN=10
PISOT_T_MAX=10
PISOT_SUB_TIMEOUT=2
```

Quick row guide (measured costs in [`docs/SMOKE_TESTS.md`](SMOKE_TESTS.md)): `t=9` fastest full row (1–2 s timer for splits), `t=10` uneven cells for stealing/splitting, `t=11` heavier verifier work.

## Specialized test-run modes

Every specialized mode uses the same isolation, dashboard boxes, and `report.md` summary (`analysis/test_run_report.py`: answers vs ledger, speed vs `benchmarks/history.jsonl`, run cost).

### 1. Recheck saved certificates (`--recheck FOLDER`)

Re-verifies staged certificates with Python `certify2.py` (`analysis/root_coordinate_cuts/recheck.py`), recording input hashes and checker SHA-256 without running searches or survivor checks.

```bash
./test.sh gcs-cent1 start --recheck t14cuts2/out/root --what ... --learn ... --series ... --budget 5
./test.sh gcs-cent1 wait
./test.sh gcs-cent1 end
```

| Aspect | Behaviour |
| :--- | :--- |
| Scope & staging | Mutually exclusive with `--certs`, `--t`, `--cells`, `--survivors`, `--per-cell`, swapped code, and `--set PISOT_TEST_RECHECK`. Reads `$DATA/recheck_inputs/FOLDER` (stage separately with approval: [`analysis/root_coordinate_cuts/ops/README.md`](../analysis/root_coordinate_cuts/ops/README.md)). |
| Recorded hashes | `inputs.txt` (name, size, SHA-256 of every file), `certify2.py` and `recheck.py` SHA-256 in `run.json`/`recheck_result.json`, and `groups.jsonl`; `PISOT_TEST_RECHECK_SHA256=<hash>` enforces folder hash. |
| Dashboard & verdict | 1 cell per `(case, t, delta, L)` with mask groups; shows expected counts from `recheck_expected.json`, failed/uncovered counts, and `certify2.py` 8-hex chip. Finished cell = certs passed (not 0 survivors); failed group turns cell red (`failed_cells`). `stages.json` writes `passed`/`FAILED`/`stopped` (`passed` lingers ~30 s, `FAILED` until poweroff). |
| Progress, resume & exits | Logs progress every 60 s (byte-based ETA). Resume skips unchanged groups (new run ID after restaging). Failed certs exit `0` with `FAILED` report; bad folder/hash mismatch/0 certs exits `1` (crash); OOM redoes incomplete groups. |
| Meaning | Proves files re-verify with that checker; does not review math or compare against proof ledger. |

### 2. Check certificates with Rust (`--certs DIR`)

Builds `rust/certcheck-fast` on the node via `rust/build.sh` (~1 GB under `<data>/rust`, needs `m4`, `gcc`, `make`, `curl` pre-installed via `sudo apt-get install -y m4 gcc make curl` since `bootstrap.sh` omits `make`) and verifies flat certificate directory `DIR`.

```bash
./test.sh local-pc start --certs ~/t14port/portsample/chk87 --what ... --learn ... --series ...
./test.sh gcs-cent1 start --certs /home/<user>/t14run/t14cuts2/out/root --set PISOT_TEST_CERTCHECK_MODE=both ...
```

| Aspect | Behaviour |
| :--- | :--- |
| Staging for `pisot` user | Service user cannot enter mode-`750` `/home/<user>`; hard-link flat files via `sudo mkdir -p /var/lib/pisot/data/certs-t15 && sudo cp -al /home/<user>/.../out/root_t15/. /var/lib/pisot/data/certs-t15/` (`cp -a` across disks). On repeated refusal/build failure, fix and run `sudo systemctl reset-failed pisot-node; sudo systemctl start pisot-node`. |
| `PISOT_TEST_CERTCHECK_MODE` | `fast` (default, exact fallback), `exact` (exact only), `both` (runs both and counts disagreements). |
| Progress, resume & report | Maps `root_t14_A0_L7_m0_...` → `A14.0.7` (`leaf_t12_B1_L4_...` → `B12.1.4`); logs per-group `groups.jsonl` and 60 s MB ETA in `worker.log` (large groups report at end); resume carries over least negative bound; `report.md` and `certcheck.out` report verdicts (`LOOK:` on failure); still unreviewed ([`rust/certcheck-fast/README.md`](../rust/certcheck-fast/README.md)). |

### 3. Watch an external program (`--watch-unit PATTERN`)

Read-only dashboard box for a hand-started `systemd` service (cloud nodes only; use `job.py --watch-unit` on job nodes); never signals, starts, or stops the program and refuses `pisot*` patterns.

```bash
./test.sh oci-big-1 start --watch-unit 'p1kit-runner@*.service' --watch-log /var/lib/p1kit/work/build.log \
  --what ... --learn ... --series ...
./test.sh oci-big-1 wait     # waits for end, copies folder, prints report
./test.sh oci-big-1 end      # stops watching early (program untouched)
```

| Aspect | Behaviour |
| :--- | :--- |
| Telemetry | Runtime, cgroup CPU/RAM/disk, and `[done/total]` progress from `--watch-log` (ETA shown after `>= 10 min` and `>= 3` steady steps); reads `systemd` `Result`/exit code at end (else `result unknown`). |
| Lifecycle & cost | Ends after 2 min without matching unit (`PISOT_TEST_FOREIGN_GAP`) or 30 min never-started (`PISOT_TEST_FOREIGN_WAIT`), returning node to normal settings (do **not** run `test.sh end` after natural end or cloud node powers off). Counts as work for idle backstop; attributes cost from watch start; adds no extra budget cap. |
| Tests | `cluster/node/test_foreign_watch.py`, `cluster/node/test_run.sh` §3h, `cluster/ops/test_ops.sh`, `analysis/test_test_run_report.py`. |

### 4. Power-on self-test (`POST`)

Proof nodes self-test on boot before claiming work (`PISOT_POST=fast` default: `t=8..9` searched cells; `long`: `t=8..10` including excluded cells; `PISOT_POST_T_MAX` `8..11`; `off` default on test-run starts).

| Outcome | Behaviour |
| :--- | :--- |
| Pass | Compares against ledger via `check_test_run.py` (any `FOUND` in excluded cells fails); runs once per boot/commit, then starts normal work. |
| Fail | Refuses search work, sends `self-test failed`, preserves evidence in `$DATA/speculative/post-.../check.txt`, and powers off after grace (held nodes stay up). |

### 5. Swap searcher or verifier (`PISOT_TEST_SEARCHER` / `PISOT_TEST_VERIFIER`)

`cluster/node/test_code.sh` copies `enum_q.c` or `pisot_solver.py` from any commit/branch/tag into the run folder without modifying node code (ignored in proof mode; swapped searcher builds without PGO; dashboard box shows swapped commit/date).

### 6. Checker run on saved survivors (`--survivors FILE`)

Sends known survivors straight to the verifier on one node (`PISOT_T_MIN=1`, `PISOT_T_MAX=0`, e.g. `analysis/survivor_budgets/recert_results_2026-12-22.jsonl` with 1,167 survivors across 14 cells of `t=11..13`; offline CLI: `python3 muse-resume/pipeline/check_run.py --test-run check-1 --run-dir <dir> --survivors <file> --per-cell 4`).

| Setting | Effect (test run only; proof caps unchanged) |
| :--- | :--- |
| `PISOT_TEST_PER_CELL=N` (`--per-cell N`) | Limit to first `N` survivors per cell. |
| `PISOT_TEST_WALK_CAP_A` / `_B` | Override short-walk cap per case (`0` skips straight to LLL). |
| `PISOT_TEST_MAX_NODES`, `PISOT_TEST_LATE_CAP` | Override LLL budget (`20M`) and long-walk cap (`200k`). |
| `PISOT_TEST_BB=c`, `PISOT_TEST_BB_THREADS=8` | Run LLL loop in C (`bb_walk.c`) with threads (keep `workers * threads <= cores`; leaf checks stay Python). |
| `PISOT_TEST_FIRST_HIT=1` | Stop LLL at first Pisot solution (hunting runs). |
| Output & UI | Writes `survivors.jsonl` and `stages.json`; box counts short walk / LLL / long walk / max budget; mismatches log `LOOK:` / `Disagree`. |

Measured checker runs (`1,167` survivors on `c4-highcpu-32`, all `EMPTY`, 0 disagreements; 105 previously budget-exceeded hard ones settled in 561 s vs 6,970 s failed):

| Comparison | Baseline / recorded | Checker run (`recertify.py` caps) | No walk in Case `B` (`WALK_CAP_B=0`) |
| :--- | :--- | :--- | :--- |
| Run 1 (`2026-12-22`) | 14,070 core-s (105 failed) | 5,437 core-s (2m 53s wall; Case `B` walk used 3,506 s / 65% to settle 4 of 1,039; Case `A` walk settled 128/128) | — |
| Back-to-back session | — | 8,243 core-s (4m 21s wall; 2nd run of same type: 8,236 s) | 2,720 core-s (1m 55s wall; LLL settled all 4 Case `B` too) |

![The checker run's box on the dashboard, 8 times real speed](assets/checker-run.gif)

## Benchmark history (`benchmarks/history.jsonl`)

Record completed runs with `analysis/bench_history.py` (compare node counts across machines; compare seconds only on identical hardware):

```bash
python3 analysis/bench_history.py add --run-dir <run folder> --machine c4-highcpu-32
python3 analysis/bench_history.py show
python3 analysis/bench_history.py show --base <run> --other <run>
```

First benchmark entries (`c4-highcpu-32`, all 104 cells of `t=8` including excluded; day-1 stopped at 8/120 cells of `t=9`):

| Metric (`t=8`, 104 cells) | Day-1 searcher (`70ded57`) | `2026-12-22` (`b529d4f`) | Ratio |
| :--- | :--- | :--- | :--- |
| Search nodes | 1,802,668,729 | 643,076 | 2,803× |
| Core-seconds | 2,194 s | 52 s (mostly 6,236 process starts) | 42× |

## Proof isolation

`worker.py --test-run` enforces strict namespace separation in both directions so test queues can never mark proof cells done.

| Resource | Proof | Test run |
| :--- | :--- | :--- |
| Results, checkpoints, events, `job_done` | `$DATA/` | `$DATA/speculative/<run-id>/` |
| Queue | `PISOT_S3_QUEUE` | `<PISOT_S3_QUEUE>/test-runs/<run-id>` |
| Event egress | `shadow/<shard>/` | `shadow/test-<run-id>-<shard>/` |
| Status feed | Main fields | Separate `test_run` block |

## Dashboard display and shared visuals

Each test run renders a `TEST 1` / `TEST 2` row in its own colour plus a Testing Checkpoints (or Program run) box with `‹ about`, leaving proof totals untouched while counting active speed/cost.

Rows vanish 30 s after finishing or immediately when no node works on them.\
`LOCAL` renders in violet (`LOC` card stays dimmed when idle; pill, sparkline, and markers appear only while running; excluded from Bench & ETA).

### Shared-visual rules (`RUN_MARKS` & `RUN_ACTIONS` in `docs/dashboard.html`)

Every test run shows a `t` row, accurate `< 100%` / `>= 1%` percentage, `‹ about` box, and standard cell colours (active node, green done, red failed, faint absent).

New run kinds must register `work` in `RUN_MARKS` (`test_dashboard_marks.py`) and `RUN_ACTIONS` (`test_dashboard_actions.py`).\
Programs with `stages.json` may also pass `shows` (`action_marks`, `event_key`, `frozen_mark`, `peak_band`, `survivor_marks`, `counts_steps`) and `shared_cells` (single shared bar); minor mismatch: cell detail says `subtasks` while task list says `steps`.

| Run kind | Started via | `work` | Node marks | Event counts | Frozen 🧊 | Survivor marks |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Search test run | `test.sh --t`, `job.py --alone` | None | Yes | Yes (no `steal` unless shared) | Yes | Yes |
| Survivor checker | `test.sh` / `job.py --survivors` | `survivors` | Yes | Yes (`claim`, `complete`, `recertify`) | Yes | Yes |
| Certificate check | `test.sh` / `job.py --certs` | `certs` | Yes | Yes (`claim`, `complete`) | No | Yes |
| Saved cert recheck | `test.sh` / `job.py --recheck` | `recheck` | Yes | Yes (`claim`, `complete`) | No | Yes |
| Power-on self-test | Node boot (`PISOT_POST`) | None | Yes | Yes | Yes | Yes |
| Program run | `job.py --program --code` | `program` | No | No | No | No |
| Watched program | `test.sh` / `job.py --watch-unit` | `foreign` | No | No | No | No |

Rules for omitted marks: time-left hides whenever the current step exceeds prior average; frozen 🧊 hides when steps do not stream intra-step counts (`certs`, `recheck`, `program`); `job.py` supports every kind while `test.sh` omits `--program`.

## Checking results offline

Verify a collected run against the committed ledger (or another run's results via `--ledger <file> --strict`; undecided ledger survivors count as settled if closed in `certificates/recert_results.jsonl`):

```bash
python3 analysis/check_test_run.py --run-dir <node 1 folder> --run-dir <node 2 folder> \
    --feed <status feed json>
```
