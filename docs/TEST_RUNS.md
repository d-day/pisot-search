# Test runs

*Future home: `pisot-fleet` (splits with `pisot-lab`: benchmark history, survivor checks, and readiness findings)*

A test run does real work on real nodes and counts toward nothing (`speculative` mode of `cluster/node/run.sh`; there is no third mode).\
Use one to test a changed enumerator or verifier, work stealing, the subtask timer, or the dashboard.\
On job nodes (`PISOT_JOBS`), use `cluster/ops/job.py start <id> --t 9` instead of editing `node.env` (`docs/JOBS.md`).

## Rules for agents: on the dashboard, after a proposal

`AGENTS.md` holds the short version; this section is the full text.\
**Every test or benchmark the dashboard can show runs where the dashboard shows it.**\
Only Drew makes exceptions, and he will say why; never decide a run is too small, quick, or awkward to count.

### What the dashboard can show

Anything that searches, verifies, or cuts over the Pisot search grid (cells, slices, or survivors), regardless of program (`enum_q`, `worker.py`, a new cut, certificate search, prototype, or port):

- **Covered work:** searches and reruns, output parity/speed comparisons, benchmarks and ETA measurements, fleet behaviour (stealing, splitting, timers, draining, updates), cuts and certificates, and survivor checks (`test.sh <node> start --survivors <file>`).
- **Harness only:** run via `cluster/ops/test.sh` or `cluster/ops/job.py` on `local-pc` or cluster nodes (see `docs/FLEET.md` / `job.py status`), never one-off shell scripts, manual `test.env`, systemd drop-ins, or custom drivers (those skip answer checks, `report.md`, and result copies).
- **Missing harness:** if the harness cannot run a tool yet, stop, tell Drew what is missing, and propose wiring as its own small PR; do not fall back to a script.
- **Side-door guard:** `checks/test_node_work_is_visible.py` enforces `OUTSIDE_THE_HARNESS = {}` and fails on new scripts using `ssh`, `scp`, `rsync`, `node_ssh`, `gcloud compute ssh`, or `--user-data`; hand-typed commands show only as `unmanaged activity`.
- **Poll fast:** run `job.py wait <id> --poll 5` straight after `start` (median `13 s` warm, `84 s` cold; over 2 min, run `job.py show <id>`); full figures in `docs/JOBS.md`, "How fast a job starts".
- **Re-read before every new test** (including continuations); an old driver script never justifies skipping the harness.
- **No description, no run:** nodes refuse any active test job lacking `--what`, `--learn`, and `--series` (including program jobs and jobs merely named `post-...`); only the node's own power-on self-test (`post-...` with no program/job) is exempt.
- **Grace before power-off:** nodes honour `PISOT_IDLE_GRACE_SEC` (default `45 s`; canonical commitment in `cluster/node/README.md`, "Running out of work", and guard in `cluster/ops/README.md`, "The grace period guard").\
  `test.sh start` warns if `node.env` overrides it (`--keep` applies only during the run); pass `--skip-grace` only at a budget cap or abandon rule and record it in the report.
- **Collect before off:** collect journal, `worker.log`, `post.log`, run folder, and settings during grace (`--copy-results` copies run folder, journal, and settings automatically; collect `post.log` and non-copied runs by hand); never reboot a node to read leftover files.
- **Stops and restarts:** stop with `test.sh <node> end` and resume with `test.sh <node> start --run-id <same>`.

### Before you start: propose, then wait

Give Drew one proposal and wait for his go; never ask him which node ([below](#the-system-picks-the-node)).\
Each proposal has four parts:

1. **Where it will run:** run `job.py start ... --pick-only` (writes/starts nothing) and quote its `placement:` line with node state, cores, and cost/hour.\
   Read live state via `python3 cluster/ops/job.py status` and quote its source and age (e.g. "orchestrator feed, checked 87 s ago") — never from memory, `docs/FLEET.md`, or an old ops clone.
2. **Time estimates:** expected wall time and basis (measured run, benchmark history, or explicit guess).
3. **Cost and what it shows:** dollar cost (including power-on if needed) and what the result can and cannot prove.
4. **Recommendation:** go or defer and why; offer an alternative only if it tests something different, not just another machine.

Drew's go approves that one test at the shown pick and cost; larger/longer tests need a new proposal.\
If the pick changes before launch or a run grows past its estimate, notify Drew before continuing.

### The system picks the node

Never ask Drew which node; the job system knows which nodes are up, wakeable, and cheapest.

- **`--wake auto`:** `job.py start <id> ... --wake auto` uses an already-up, idle node first (skipping busy nodes), else starts the cheapest fitting node after one cost confirmation (`job.py wake <id> --wake auto --yes` after Drew's go when non-interactive prints `not started: no one to ask here`).
- **Eligibility:** `WAKE=auto`, not parked, enough disk for `--disk-gb`, within budget (`docs/JOBS.md`, "Wake nodes"); `local-pc` and the orchestrator are never auto-picked.
- **`--prefer fastest`:** add to `--pick-only` and `--wake auto` only for a single throwaway test where wait matters more than price; quote cores and cost; leave off for repeated, long, or proof-adjacent runs.
- **Multi-node:** `--wake 2` only when proposed and approved (`auto` is 1 node).
- **Node-bound work:** `--certs`, `--recheck`, and follow-ups run where their files live; find the machine with `job.py where <earlier job>` and pass `--same-node-as <earlier job>` (or `--node` for manually staged files).
- **Other entrypoints:** `test.sh` takes a named node (`local-pc` or held nodes); `evaluate.py run ... --wake auto` uses the same picker; if Drew names a node, pass `--node`.

### What needs no proposal

Only non-grid checks skip the proposal.
Skipping the proposal does not move heavy compute onto the laptop: `HEAVY-COMPUTE` in `AGENTS.md` wins.

- **`make test`:** no proposal, but run it in CI or as a program job on a node (`cluster/ops/job.py`), never on the laptop.\
  A full run there took about 50 minutes, froze WSL and failed two timing tests (`docs/DEV_ENVIRONMENT.md`).
- **`make check` and single quick test files:** may run locally, including unit tests that build and run `enum_q` for a few seconds.
- **Non-grid scripts:** e.g. a Python script checking one inequality; any script applying a cut or check across cells or survivors is a test run.
- **Benchmarks:** record finished benchmarks in `analysis/bench_history.py`.

### Long runs: partial results and an abandon rule

Any run expected to exceed ~10 minutes (`600 s`) must emit partial results and declare an abandon rule.

- **Software requirements:** flush one result line per finished unit (cell/slice/batch) to the existing route (`test.sh wait` and dashboard); log status every ~60 s (units done/total, elapsed, ETA, diagnostic counters); emit first partial within ~2% of expected time (demonstrated on small input in PR); preserve emitted rows on stop and resume with the same `--run-id`.
- **Execution requirements:** state checkpoint times (e.g. 5% and 25%), metrics to read, and stop condition in the proposal (e.g. projected total > 1.5x estimate, rate below floor, uniform results, or projected cost over budget); report one-line status at each checkpoint; stop runs you started (`test.sh <node> end`) when met and report to Drew; never stop runs you did not start; ask Drew before overriding an approved rule.
- **Partial is not proof:** rows from an abandoned run count for nothing toward the proof; never count unfinished cells as ruled out.

### See how far a running search has got

Piece heartbeats are off by default and test-job only; switch them on to monitor rate for abandon rules:

```
python3 cluster/ops/job.py start <id> --cells B14.1.5 ... --enum-q ENUM_Q_HEARTBEAT_SEC=60
```

Each running piece logs to `worker.log` every ~60 s:

```
HEARTBEAT B14.1.5 piece=3f0c9a1be27d4c55 t=14 L=5 elapsed=60.0 nodes=9120332 nps=152005 level=9 E=61,1502,20417,171210,935518,3410022
```

- **Fields:** `piece` (id), `elapsed` (s), `nodes` (visited), `nps` (nodes/s since last line), `level` (current coeff), `E` (up to 6 leading coeffs). One line = one core; sum latest `nps` for node speed.
- **Interval & logs:** pick an interval below `--sub-timeout` (default `120`; piece stops ~10 s early, so `60` reports once, `200` never). Lines appear in `worker_excerpt.log` (last 4 MB, so use `>= 60` on long runs); add `--copy-results --snapshot-min 10` to read live.
- **Validation & parity:** worker prints `enum_q heartbeat: ...` on start; all nodes in a run must share the value (resumes require the same value; older `--searcher` ignores it); lines never enter saved results (`analysis/test_enum_heartbeat.py`).

## Say what the test is for

Every test run requires three plain-English answers shown behind the dashboard's `‹ about` button; missing or invalid text blocks start.

| Option | Answers |
|---|---|
| `--what` | What is running, and why now? |
| `--learn` | What will we know afterwards? |
| `--series` | Which test series, or standalone? |

- **Rules (`cluster/run_about.py`):** describe what differs in this run and what each outcome means; refused for missing answers, sentences > 30 words, code names, file names, cell codes, jargon ("survivor", "ledger"), or reusing another run's `--what`.
- **Enforcement:** checked by `test.sh`, `job.py`, `deploy.sh`, and again by the worker; `docs/test_notes.json` overrides text for self-tests and legacy runs.
- **Shortened examples below:** commands in later sections omit `--what`, `--learn`, and `--series` for brevity.

## Running with `test.sh` (PC, cloud, and manual `node.env`)

Use `cluster/ops/test.sh` on `local-pc` (`test.env`). On cloud nodes, `test.sh` forwards `start`/`wait`/`end` directly to `cluster/ops/job.py` (`#818`).

```
# Local PC (PROVIDER=local, must be stopped; free)
./test.sh local-pc start --t 11 --kind verification --by Drew
./test.sh local-pc wait
./test.sh local-pc end

# Held cloud node (PISOT_HOLD=1; powers on if off)
./test.sh gcs-cent1 start --t 9 --kind smoke --by Drew
./test.sh gcs-cent1 wait
./test.sh gcs-cent1 start --survivors <file> --run-id next   # within --keep min, no reboot
./test.sh gcs-cent1 end
```

- **Local PC:** writes `~/.pisot/test.env` without editing `~/.pisot/node.env`; updates to `PISOT_REF` first (refuses code too old for test runs); uses no S3 queue unless `--shared`; keep `wait` open so WSL does not idle-shutdown (`start.sh local-pc` resumes); dashboard requires `PISOT_STATUS_S3_URI` ending in `/status_local_pc.json`.
- **Cloud node:** `test.sh` forwards to `job.py` (`start`, `wait --run-id <id>`, `end --run-id <id>`); `--budget` defaults to `$2` (`--budget 0` keeps only the node's cap); `--keep` is ignored (jobs use `PISOT_IDLE_GRACE_SEC`, default `45 s`); `job.py wait` copies results to `~/pisot-test-runs/<job id>/` and prints `report.md`.
- **Cell subset:** `--cells B13.1.7,B13.1.8` (`CASE T.DELTA.L`) searches only those cells (works on PC, cloud, and `job.py`).
- **Manual `node.env` (while stopped):** set `PISOT_MODE=speculative`, `PISOT_SPECULATIVE_RUN_ID=<id>`, `PISOT_TEST_KIND` (`smoke`/`benchmark`/`verification`/`eta`), `PISOT_TEST_BY`, `PISOT_TEST_ABOUT` (from `python3 cluster/run_about.py --what ... --learn ... --series ...`), `PISOT_T_MIN`, `PISOT_T_MAX`, `PISOT_SUB_TIMEOUT`.\
  Same run id shares/steals via `PISOT_S3_QUEUE` or `PISOT_TEST_QUEUE` and resumes; new run id starts fresh.\
  Line guide: `t=9` (fastest; 1–2 s timer shows splits), `t=10` (uneven cells, stealing/splitting), `t=11` (harder verifier); measured costs in `docs/SMOKE_TESTS.md`.

## Recheck saved certificates (`--recheck`)

Runs the exact Python checker (`analysis/root_coordinate_cuts/recheck.py` + `certify2.py`) on staged certificate files; counts toward nothing.

```
./test.sh gcs-cent1 start --recheck t14cuts2/out/root --what ... --learn ... --series ... --budget 5
./test.sh gcs-cent1 wait
./test.sh gcs-cent1 end
```

- **Mutually exclusive:** `--recheck FOLDER` sets `PISOT_TEST_RECHECK` (ignored in proof mode); cannot combine with `--certs`, `--t`, `--cells`, `--survivors`, `--per-cell`, swapped code, or `--set PISOT_TEST_RECHECK`. On job nodes: `job.py start <id> --recheck FOLDER --node <node>`.
- **Staging:** `FOLDER` is relative to `$DATA/recheck_inputs/` on the node; stage first (separate approved step; see `analysis/root_coordinate_cuts/ops/README.md`, "Staging a folder for a recheck run").
- **Recorded hashes & progress:** writes `inputs.txt`, `certify2.py` sha256, `recheck.py` sha256 (in `run.json` and `recheck_result.json`), and `groups.jsonl`; `PISOT_TEST_RECHECK_SHA256=<hash>` refuses mismatches; logs progress every 60 s to `worker.log`.
- **Verdict & meaning:** `recheck_run.py` writes `result` (`passed`, `FAILED`, `stopped`) to `stages.json`; failed cells get no result row and draw red (`failed_cells`).\
  **A pass means saved certificates re-verified and covered their claims; it does NOT mean the search cell has no survivors (`dead_pisots`/`valid_pisots` stay 0) and does NOT review the checker or math.**\
  `report.md` checks counts against `analysis/root_coordinate_cuts/certs/recheck_expected.json` when present.
- **Resume & exit codes:** resuming skips finished groups only if file + checker sha256 match (use a new run id after restaging). Failed certificate exits `0` (verdict in `report.md`); refusal (bad folder, empty, missing certs, hash mismatch) exits `1`; zero checked certificates never passes.

## Power-on self-test (POST)

Proof nodes self-test on boot before search work (`PISOT_POST`: `fast` default, `long`, or `off`; test runs default `off`).

| `PISOT_POST` | Covers |
|---|---|
| `fast` | t=8-9 search cells |
| `long` | t=8-10 including excluded |

- **Behaviour:** `PISOT_POST_T_MAX` (`8`–`11`) overrides upper line; runs once per boot/code version; `check_test_run.py` checks answers against ledger (in excluded cells, any `FOUND` fails).
- **Outcomes:** pass proceeds to normal work; fail skips search, sends `self-test failed`, powers off after grace, and leaves evidence in `$DATA/speculative/post-.../` (`check.txt`). Held nodes (`PISOT_HOLD=1`) run POST and stay up regardless.

## Swapping searcher/verifier and checker runs

Test runs can swap `enum_q.c` or `pisot_solver.py` from any commit, or feed saved survivors directly to the verifier.

### Try another searcher or verifier

Set `PISOT_TEST_SEARCHER=<sha|branch|tag>` or `PISOT_TEST_VERIFIER=<sha|branch|tag>`.\
`cluster/node/test_code.sh` swaps only that file in the run folder (node code untouched; proof runs ignore both; swapped `enum_q` builds without PGO, costing slight speed; rest of pipeline stays current).

### Try the checker on known survivors

Skips search and feeds saved survivors to the verifier (runs on one node regardless of `PISOT_TEST_SHARED`; resumes on same id):

```
python3 muse-resume/pipeline/check_run.py --test-run check-1 --run-dir <folder>/check-1 \
    --survivors analysis/survivor_budgets/recert_results_2026-12-22.jsonl --per-cell 4
```

- **Datasets:**
  - `analysis/survivor_budgets/recert_results_2026-12-22.jsonl`: `1,167` hard survivors across 14 cells of t=11–13.
  - `analysis/survivor_budgets/easy_sample_2026-12-26.jsonl`: `2,472` easy EMPTY survivors (up to 100/cell, 35 cells of t=12–13, with `cell_total`; `make_easy_sample.py --check`).
  - `analysis/survivor_stats/data/survivors.csv.gz`: all `510,855` certified-line survivors (`.csv.gz` selects CSV reader); filter with `PISOT_TEST_SURVIVORS_TIER=easy` (`509,688` tier-0 rows) or `hard` (`1,167`; refused on `.jsonl`), and `PISOT_TEST_SURVIVORS_PART=1/4` (`127,422` rows each, applied after tier, before `--t` and `--per-cell`).
  - `analysis/survivor_budgets/walk_controls_2026-12-27.jsonl`: `202` known-answer controls (200 planted + deg-16 trace −1 + deg-38 trace −2; `k` sets trace −`k`; `201` expected `FOUND`, deg-38 compared only; `PISOT_TEST_LATE_CAP=30000` cuts deg-38 from ~15 min to ~2 min; triggers expected "valid Pisot" dashboard banner and phone alert; `make_walk_controls.py --check`).
- **Key settings (`--set`):** `PISOT_TEST_PER_CELL`, `PISOT_TEST_WALK_CAP_A`/`B` (`0` skips short walk), `PISOT_TEST_MAX_NODES` (default `20,000,000`), `PISOT_TEST_LATE_CAP` (default `200,000`), `PISOT_TEST_BB=c` + `PISOT_TEST_BB_THREADS=8` (`bb_walk.c`, keep workers*threads <= cores), `PISOT_TEST_WALK=fast` (`analysis/astra/verify_fast.py`, `analysis/test_astra_walk_fast.py` — **not approved for proof work**, see [ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md); proof uses `PISOT_ASTRA_WALK`), `PISOT_TEST_WALK_TRACE=1` (`candidates_sha256`), `PISOT_TEST_FIRST_HIT=1`, `PISOT_TEST_PROFILE=1` (writes `profile/report.txt`, `total.pstats`; timings not a benchmark).
- **Comparison & manifests:** generate manifests independently with `python3 analysis/survivor_budgets/make_walk_manifests.py --out <folder>` (~15 MB each, uncommitted), then compare via `python3 analysis/astra/compare_walk_runs.py <ref> <fast> --manifest <folder>/easy_1of4.jsonl` (exits 0 only on exact match; fails if a control misses `FOUND` or an EMPTY row returns `FOUND`).
- **Outputs & reference measurements:** writes `survivors.jsonl` and `stages.json`; disagreements show as `Disagree` / `LOOK:`.
  - Baseline (`c4-highcpu-32`, 2026-12-22, 1,167 survivors): all `EMPTY` including all `105` previously over-budget (`5,437` core-s / `2 min 53 s` wall vs `14,070` core-s prior; second run `8,236` core-s / `4 min 21 s`; compare seconds only within one session).
  - `PISOT_TEST_WALK_CAP_B=0` back-to-back on same node: `2,720` core-s / `1 min 55 s` vs `8,243` core-s / `4 min 21 s`, all `1,167` `EMPTY` (proof caps unchanged).

## Check a folder of certificates (`--certs`)

Runs the Rust checker (`rust/certcheck-fast`, built on-node from the run's commit via `rust/build.sh`) over root-coordinate certificates (`analysis/root_coordinate_cuts`, PR #184).

```
./test.sh local-pc start --certs ~/t14port/portsample/chk87 --what ... --learn ... --series ...
./test.sh gcs-cent1 start --certs /home/<user>/t14run/t14cuts2/out/root --set PISOT_TEST_CERTCHECK_MODE=both ...
```

- **Permissions & flat layout:** folder lives on the node's disk and must be readable by `pisot` (cannot enter mode-750 `/home/<user>`). Stage flat via hard links on same disk (`cp -a` across disks):

  ```
  sudo mkdir -p /var/lib/pisot/data/certs-t15
  sudo cp -al /home/<user>/t14run/t14cuts2/out/root_t15/. /var/lib/pisot/data/certs-t15/
  ./test.sh <cluster> start --certs /var/lib/pisot/data/certs-t15 ...
  ```

- **Build & recovery:** first build installs pinned Rust + GMP (~1 GB under `<data>/rust`, few minutes) and needs `m4`, `gcc`, `make`, `curl` (`sudo apt-get install -y m4 gcc make curl` on pre-bootstrap nodes). If systemd hits retry limit after a refusal/build failure, fix and run `sudo systemctl reset-failed pisot-node; sudo systemctl start pisot-node`.
- **Modes (`PISOT_TEST_CERTCHECK_MODE`):** `fast` (default, falls back to exact), `exact` (exact only), `both` (parity check counting disagreements).
- **Progress, resume, and proof status:** checks one `(t, case, L, mask)` group at a time (`groups.jsonl` + ~1/min `worker.log` lines); resumes unfinished groups carrying least negative bound; `certcheck.out` + `report.md` record verdict (`LOOK:` on failures). **Not a proof run; certificates remain unreviewed (`rust/certcheck-fast/README.md`).**

## Benchmark history and isolation

Record and compare benchmarks with `analysis/bench_history.py` (`benchmarks/history.jsonl`):

```
python3 analysis/bench_history.py add --run-dir <run folder> --machine c4-highcpu-32
python3 analysis/bench_history.py show
python3 analysis/bench_history.py show --base <run> --other <run>
```

- **Reference (`t=8`, 104 cells, `c4-highcpu-32`):** day-1 `70ded57` (`1,802,668,729` nodes, `2,194` core-s) vs `b529d4f` (`643,076` nodes, `52` core-s; `2,803x` nodes, `42x` time). Compare nodes across machines; compare seconds only on identical hardware.
- **Proof isolation:** `worker.py --test-run` refuses non-test paths/queues, and proof mode refuses test queues:

| Store | Proof | Test run |
|---|---|---|
| Local data | `$DATA/` | `$DATA/speculative/<id>/` |
| Queue | `PISOT_S3_QUEUE` | `.../test-runs/<id>` |
| Event egress | `shadow/<shard>/` | `shadow/test-<id>-<shard>/` |
| Status feed | normal fields | `test_run` block |

- **Result verification:** `python3 analysis/check_test_run.py --run-dir <dir1> --run-dir <dir2> --feed <feed.json>` verifies completeness, ledger match (counting `certificates/recert_results.jsonl` settlements), and feed match; pass `--ledger <prev> --strict` to compare enumerators.

## What the dashboard shows

Test runs appear as `TEST 1` / `TEST 2` rows with a Testing Checkpoints box (or Program run box for `--program`) and never alter proof totals (speed/cost/active include them).

Rows clear 30 s after finishing or immediately when idle/stopped/offline.\
`local-pc` renders as `LOCAL` (violet); its `LOC` card stays dimmed when idle and is excluded from Bench & ETA.

### The shared visuals

Every test run shows a `TEST` grid row, fractional row percentage (`>= 1%` while running, `< 100%` until done), a metadata box (`‹ about`), standard cell colors (node color = active, green = done, red = failed, faint = absent), and zero effect on proof totals.

- **Conditional marks (`RUN_MARKS` in `docs/dashboard.html`, checked by `analysis/test_dashboard_marks.py`):**
  - **Node marks & event counts:** only for multi-node/search/check runs (not `--program`); event lists declared in `RUN_ACTIONS` (`analysis/test_dashboard_actions.py`); `steal` only on shared queues; non-zero counts always show.
  - **Cell progress:** only when measured per cell; whole-folder/shared work declares `shared_cells` in `stages.json` (one task row, never duplicated bars).
  - **Frozen mark (🧊):** only when counts move inside a step (omitted for `program`, `certs`, `recheck`).
  - **Time left:** shown only while credible (hidden once current step exceeds prior average).
  - **Overrides:** runs whose `stages.json` is forwarded (`survivors`, `certs`, `recheck`, `program`) may set `shows` booleans (`action_marks`, `event_key`, `frozen_mark`, `peak_band`, `survivor_marks`, `counts_steps`). Any new omission must be documented here.
  - **Known gap:** program run cell detail under the grid still says `subtasks` where the task list says `steps`.

### The kinds of run

Every kind of run, its `work` value in `run.json`, and its `RUN_MARKS` dashboard flags (`job.py` starts all kinds; `test.sh` has no `--program`):

| Kind | `work` | Dashboard marks |
|---|---|---|
| Search test | none | node, events, frozen, survivors |
| Checker run | `survivors` | node, events, frozen, survivors |
| Certificate check | `certs` | node, events, survivors |
| Recheck | `recheck` | node, events, survivors |
| Power-on self-test | none | node, events, frozen, survivors |
| Program run | `program` | none |

- **Start commands:** search (`test.sh --t`, `job.py --alone`), checker (`--survivors`), certs (`--certs`), recheck (`--recheck`), POST (node boot `PISOT_POST`), program (`job.py --program --code`).
- **Frozen mark:** omitted for `certs`, `recheck`, and `program`.

## What was shown about stops and crashes

Five readiness runs (`ready-2` to `ready-6`, reports in WSL `~/pisot-test-runs/ready-N/report.md`, last driver commit `13d4228`, unmerged `job.py` driver on `origin/readiness-update`) tested failure recovery on `t=12` (26 cells) across 3 nodes with a 30-minute lease.

Each run injected preemption (+10 min), crash (+20 min), and clean stop (+30 min).

| Run | Done | Takeover |
|---|---|---|
| `ready-2` | 17 of 26 | 5/5, 27.7 min |
| `ready-3` | 17 of 26 | 4/4, 27.4 min |
| `ready-4` | 18 of 26 | 4/4, 27.1 min |
| `ready-5` | 11 of 26 | 5/5, 28.9 min |
| `ready-6` | 12 of 26 | 5/5, 27.9 min |

- **Verified:** preemptions drained in `0.2`–`26.1 s` (`0.0` core-s lost, resumed in `6.5`–`8.1 min`); clean stops drained in `0.3`–`1.9 s` (`0.0` core-s lost, resumed in `3.6`–`4.6 min`); zero duplicate completions; `ready-5` (11 cells) and `ready-6` (12 cells) matched ledger (`ready-2..4` had 0 compared; all 5 ended `FAILED` with 8–15 cells unfinished, reason unrecorded).
- **The lease trap:** idle nodes power off after `PISOT_IDLE_GRACE_SEC` (`45 s`), while a crashed node's cells stay locked up to 30 min; `cluster/jobs.py` sets `PISOT_HELD_WAIT_SEC=60` so nodes leave after 1 min (stranded cells stay undone, never counted done).\
  Fix (off by default): `PISOT_JOBS_STAY_FOR_HELD_MIN` (`docs/JOBS.md`, "Held cells").
- **Testing lessons:** `t=10` finishes in 2.5 min (too fast to test takeover); size runs from measurements, not ledger core-hours (~4x too high); use built-in fault injection (`docs/JOBS.md`, "Fault settings"; unused fault exits `2`); AWS Spot poweroff takes ~6 min to confirm and immediate restart hits `IncorrectSpotRequestState` (`node_start` retries via `SPOT_RETRY_SEC`).\
  Not tested: crash losing recent disk writes, lease optimality, or throughput.

### Losing the machine mid-job (`2026-12-30`)

These runs cut the power to the machine running a pinned test job, to see whether the job picks up where it left off and still gives the right answers.
Each used `job.py interrupt` (`docs/JOBS.md`, "Interrupting a machine") on `gcs-cent1`, the only Google Spot node.

All runs searched the same 34 `t=11` cells on pin `6c44a9d`, with `PISOT_TEST_LEASE_TTL=300` and `--copy-results`.
A lease is how long a lost node's claim on a cell keeps other workers away.

| Run | Cut | Result |
|---|---|---|
| `intr-g-1` | `notice` | PASS |
| `intr-g-2` | `abrupt` | void |
| `intr-g-3` | `abrupt` | PASS |
| `intr-base-1` | none | reference |

- **`intr-g-1`:** a normal shutdown request.\
  Back on a new boot after `117 s`; the worker drained in `0.18 s`; resumed on the pin and finished all 34 cells.\
  The node powered off once more with 4 cells still leased, and a second power-on finished the job (cause unknown; the journal was unreadable).
- **`intr-g-2`:** void.\
  The cut landed `5 s` after the job had finished; `--check` correctly failed ("a worker run after the cut").
- **`intr-g-3`:** a power cut (`gcloud compute instances reset`) at 10 of 34 cells.\
  Back on a new boot after `49 s`; a new worker started `74 s` after the cut with `done=14`, and finished all 34 cells.
- **`intr-base-1`:** the clean reference: the same cells and pin with no cut.\
  It ran on `oci-s3-ad1` and `oci-e5-ad1` (`31 min 45 s`, about `$0.07`), and `check_test_run.py` passed on all 34 cells.
- **Answers:** `check_test_run.py` passed on all 34 cells in every finished run.\
  All runs print the same 4 notes: `B11 d1 L2`–`L5` have 2, 326, 1119 and 326 dead (`EMPTY`) candidates the ledger lists and the test does not.\
  Both cut runs pass `--check --baseline intr-base-1` in full, so the cut did not cause the notes.
- **Lease wait, by hand:** of 5 cells `intr-g-3` had claimed but not finished, 2 were taken back about `305 s` and `325 s` after the first claim, which fits the `300 s` lease.\
  The other 3 show no new claim event in the copied ledger, which is unexplained.\
  `--check` does not test this.
- **Cost:** about `$0.10` per cut run.
- **Not shown:** a real Spot reclaim, Spot capacity coming back, AWS, and proof jobs.

## Open decisions

These two items require Drew's decision before implementation.

1. **Case B short walk in proof checker:** disabling it (`ASTRA_CAP_B` in `recertify.py`) cut checker time to a third with identical answers, but changes the proof path and needs Drew + Fable review.
2. **`test.sh` vs job list:** cloud `test.sh` now forwards to `job.py` (`#818`); decide whether `local-pc` also converges onto `job.py`.
