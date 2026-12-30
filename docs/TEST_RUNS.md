# Test runs

*Future home: `pisot-fleet` (splits with `pisot-lab` and `pisot-check`)*

A test run does real work on real nodes and counts toward nothing (`speculative` mode of `cluster/node/run.sh`).
Use one to measure a cut, check parity, benchmark speed, verify certificates, or test fleet recovery.
On job nodes (`PISOT_JOBS`), use `cluster/ops/job.py` instead of editing `node.env` ([JOBS.md](JOBS.md)).

## Why run tests on the cluster and CI

*Future home: `pisot-fleet`*

The cluster runs test jobs in parallel with automatic verification, live progress, and pre-launch cost quotes.
Pushing a pull request runs the full test suite in parallel CI instead of freezing your laptop.

| Intent | Command | Typical run |
|---|---|---|
| Measure cut | `job.py measure-cut` | `$2`, `verification` |
| Proof parity | `job.py check-parity` | `$1`, `--t 9` |
| Estimate cost | `job.py estimate-cost` | `$2`, `eta` |
| Run one file | `python3 -m unittest` | Local, seconds |
| Full suite | Push PR (`tests.yml`) | `2–3 min` CI |
| Check failure | `job.py show` / `results` | Logs, `report.md` |

- **Recipe flags:** add `<id> --searcher <ref> --pick-only` for `measure-cut` and `check-parity`, or `<id> --t <14..17> --pick-only` for `estimate-cost`; follow any live job with `job.py wait <id> --poll 5` (`13 s` warm start).
  Full defaults and flags live in [JOBS.md](JOBS.md#intent-recipes).
- **Local vs cluster:** run a single unit test (`python3 -m unittest <module> -v`), `make check`, or quick `make test-math` locally in seconds; push a PR for full `make test` (`~2–3 min` parallel CI vs ~`50 min` laptop freeze).
- **Payoff over local runs:** parallel cores and shards, automatic ledger comparison, `report.md` and `verdict.json` artifacts, live dashboard progress, and zero laptop freezes.
- **Worked timings:** `13 s` warm or `84 s` cold start; `t=8` (`104` cells) in `52` core-s on `c4-highcpu-32`; `t=11` on GCP Spot for `$0.62`; `t=11` interrupt test `~$0.10`; `45 s` idle grace `~$0.005`.
- **Budget safety:** test jobs default to a `$2` per-node cap (`$1` for parity), and `--pick-only` previews node, cores, wall time, and USD before spending anything.
- **Refusal rule:** whenever a local run is refused (grid work or full `make test`), hand back the exact `job.py` command or PR CI step instead of a bare refusal.

## Rules for agents: on the dashboard, after a proposal

*Future home: `pisot-fleet`*

Every test or benchmark the dashboard can show must run through the job harness so nothing runs blind.
Only Drew makes exceptions; never decide a run is too small, quick, or awkward to count.

### What the dashboard can show

This covers any work that searches, verifies, or cuts over the Pisot search grid (cells, slices, or survivors), regardless of program (`enum_q`, `worker.py`, a new cut, certificate search, prototype, or port).
Every rule below exists to keep results verifiable, visible, and bounded in cost.

- **Covered work:** searches, reruns, parity and speed comparisons, benchmarks, ETA runs, fleet behaviour, cuts, certificates, and survivor checks (`--survivors`).
- **Harness only:** run via `cluster/ops/job.py` (or `cluster/ops/test.sh` on `local-pc`).
  Reason: one-off scripts, manual `test.env`, and custom drivers skip answer checks, `report.md`, and result copies; payoff: reproducible artifacts and automatic ledger checks.
- **Missing harness:** stop, tell Drew what is missing, and propose wiring as its own small PR.
  Reason: side-door scripts hide work from the dashboard; payoff: future runs reuse one tested path.
- **Side-door guard:** `checks/test_node_work_is_visible.py` enforces `OUTSIDE_THE_HARNESS = {}` and rejects new scripts using `ssh`, `scp`, `rsync`, `node_ssh`, `gcloud compute ssh`, or `--user-data`.
  Reason: hand-typed commands show only as `unmanaged activity`; payoff: the dashboard accounts for every core-second.
- **Poll fast:** run `job.py wait <id> --poll 5` right after `start` (if silent past `2 min`, run `job.py show <id>`).
  Reason: nodes poll every `5 s`; payoff: see start latency and blockers immediately ([JOBS.md](JOBS.md#how-fast-a-job-starts)).
- **Re-read first:** re-read this section before every new test, including continuations.
  Reason: old driver scripts drift; payoff: you catch current harness rules before spending money.
- **No description, no run:** nodes refuse any active test job missing `--what`, `--learn`, and `--series` (only the node's own boot self-test is exempt).
  Reason: unnamed runs waste review time; payoff: every dashboard row explains itself behind `‹ about`.
- **Grace before power-off:** nodes honour `PISOT_IDLE_GRACE_SEC` (default `45 s`) so logs and artifacts copy before shutdown; pass `--skip-grace` only at a budget cap or abandon rule and record it ([NOTIFICATIONS.md](NOTIFICATIONS.md#out-of-work-the-grace-period)).
- **Collect before off:** `--copy-results` copies the run folder, journal, and settings automatically; collect `post.log` and non-copied runs during grace, and never reboot a node to read leftovers.
- **Stops and restarts:** stop with `job.py stop <id>` (or `test.sh local-pc end`) and resume with the same id ([CONTROL_SUMMARY.md](CONTROL_SUMMARY.md#3-standard-operating-procedures-sops)).

### Before you start: propose, then wait

Give Drew one short proposal before launching a cloud test and wait for his go.
Never ask him which node to use ([below](#the-system-picks-the-node)).

1. **Where it will run:** run `job.py start ... --pick-only` (writes nothing) and quote its `placement:` line with node state, cores, and cost/hour.
   Check live state via `python3 cluster/ops/job.py status` and quote its source and age — never from memory or `docs/FLEET.md`.
2. **Time estimates:** expected wall time and its basis (measured run, benchmark history, or explicit guess).
3. **Cost and what it shows:** dollar cost (including power-on) and what the result can and cannot prove.
4. **Recommendation:** go or defer and why; offer an alternative only if it tests something different.

Drew's go approves that one test at the shown pick and cost; larger or longer runs need a new proposal.
If the pick changes before launch or a run grows past its estimate, notify Drew before continuing.

### The system picks the node

The job system already knows which nodes are up, wakeable, and cheapest, so agents never ask Drew to choose a machine.
Use `--pick-only` to preview and `--wake auto` to launch.

- **`--wake auto`:** uses an already-up idle node first, else starts the cheapest fitting stopped node after one cost confirmation (`job.py wake <id> --wake auto --yes` after Drew's go in non-interactive shells).
- **Eligibility:** wake rules, `WAKE=auto`, parked state, disk headroom, and budget limits live in [JOBS.md](JOBS.md#wake-nodes); `local-pc` and the orchestrator are never auto-picked.
- **`--prefer fastest`:** add only for a single throwaway test where wait beats price; quote cores and cost.
- **Multi-node:** `--wake 2` only when proposed and approved (`auto` picks 1 node).
- **Arm nodes:** non-x86-64 Oracle Arm machines run tests only, never proof work ([ORACLE.md](ORACLE.md#arm-and-the-proof)).
- **Node-bound work:** `--certs`, `--recheck`, and follow-ups stay with their files; find the host with `job.py where <earlier job>` and pass `--same-node-as <earlier job>` (or `--node` for manually staged files).
- **Other entrypoints:** `test.sh` handles `local-pc`; `evaluate.py run ... --wake auto` uses the same picker; if Drew names a node, pass `--node`.

### What needs no proposal

Only non-grid checks skip the proposal, because they spend no cluster budget and never touch the search grid.
Skipping the proposal does not move heavy compute onto the laptop.

- **`make test`:** no proposal needed, but run it in PR CI (`tests.yml`) or as a `--program` job on a node — never on the laptop.
- **`make check` and single quick test files:** run locally in seconds, including unit tests that build and run `enum_q` briefly.
- **Non-grid scripts:** e.g. checking one inequality in Python; anything sweeping cells or survivors is a test run.
- **Benchmarks:** record finished runs in `analysis/bench_history.py`.
- **Ledger hash-pin in CI:** CI runs `make check-certify-pin` (`checks/certify_pin.py`) in under `1 s` by comparing git index blob SHAs against `checks/certify_pin.json`, instead of re-running the `70–112 s` `cluster/certify_rows.py --check`.
  If a ledger blob changes, run `python3 cluster/certify_rows.py --check` once and `python3 checks/certify_pin.py --write`.
- **Fable test-shortening loop:** `.github/workflows/shorten-tests.yml` runs after green `main` CI, picks `1` slow file per batch (`pick_m: 1`), and gates edits on a free pre-check plus mutation and assertion-inventory checks so tests never weaken (`$20` approved in `checks/shorten_ledger.json`, `$30` hard cap, Bark notices; see [TEST_SHORTENING.md](TEST_SHORTENING.md)).

### Long runs: partial results and an abandon rule

Any run expected to exceed ~`10 min` (`600 s`) must emit partial results and declare an abandon rule.
This prevents silent multi-hour stalls from burning budget.

- **Software requirements:** flush one line per finished unit; log status every ~`60 s` (done/total, elapsed, ETA, counters); emit the first partial within ~`2%` of expected time; preserve emitted rows across stop and resume.
- **Execution requirements:** state checkpoint times (e.g. `5%` and `25%`), metrics, and stop conditions in the proposal; report one-line status at each checkpoint; stop runs you started when met and never stop runs you did not start.
- **Partial is not proof:** rows from an abandoned run count for nothing toward the proof; never count unfinished cells as ruled out.

### See how far a running search has got

Piece heartbeats are off by default and test-job only.
Turn them on to monitor search speed for abandon rules:

```
python3 cluster/ops/job.py start <id> --cells B14.1.5 ... --enum-q ENUM_Q_HEARTBEAT_SEC=60
```

Each running piece logs to `worker.log` on that interval:

```
HEARTBEAT B14.1.5 piece=3f0c9a1be27d4c55 t=14 L=5 elapsed=60.0 nodes=9120332 nps=152005 level=9 E=61,1502,20417,171210,935518,3410022
```

- **Fields:** `piece` (id), `elapsed` (s), `nodes` (visited), `nps` (nodes/s since last line), `level` (current coeff), `E` (up to 6 leading coeffs); sum latest `nps` across cores for node speed.
- **Interval & logs:** keep the interval below `--sub-timeout` (default `120 s`; piece stops ~`10 s` early).
  Lines land in `worker_excerpt.log` (last `4 MB`, so use `>= 60` on long runs); add `--copy-results --snapshot-min 10` to read live.
- **Validation & parity:** all nodes in a run must share the value; older `--searcher` ignores it; heartbeat lines never enter saved results (`analysis/test_enum_heartbeat.py`).

## Say what the test is for

*Future home: `pisot-fleet`*

Every test run requires three plain-English answers shown behind the dashboard's `‹ about` button.
Missing or invalid text blocks start so every run remains understandable later.

| Option | Answers |
|---|---|
| `--what` | What runs, why now? |
| `--learn` | What will we know? |
| `--series` | Which series, or standalone? |

- **Rules (`cluster/run_about.py`):** describe what differs and what each outcome means; refused for missing answers, sentences over `30` words, code names, file names, cell codes, jargon (`survivor`, `ledger`), or reusing another run's `--what`.
- **Enforcement:** checked by `test.sh`, `job.py`, `deploy.sh`, and again by the worker; `docs/test_notes.json` overrides text for self-tests and legacy runs.
- **Examples below:** later commands omit `--what`, `--learn`, and `--series` for brevity.

## Running jobs and `test.sh`

*Future home: `pisot-fleet`*

The job system (`#818`) uses one parameterized model with two shapes: `search` and `program`.
`--certs`, `--recheck`, and `--survivors` are presets over `--program`; cloud `test.sh` forwards directly to `job.py`, leaving `local-pc` as the remaining `test.sh` / `test.env` path.

```
# Local PC (PROVIDER=local, must be stopped; free)
./test.sh local-pc start --t 11 --kind verification --by Drew
./test.sh local-pc wait
./test.sh local-pc end

# Cloud job (preferred; pin optional)
python3 cluster/ops/job.py start cut-1 --t 11 --pin <commit|branch> --wake auto
python3 cluster/ops/job.py wait cut-1 --poll 5
```

- **Pinned code (`--pin`):** `job.py start --pin <commit|branch>` pins a test job to a fixed 40-char commit on `origin` via `cluster/node/job_code.sh`.
  It is currently opt-in (defaults to `''`, the node's own code); `--pin none` explicitly keeps the node's own code on test jobs (proof jobs refuse `--pin`).
  See [JOBS.md](JOBS.md#pinned-code) for worktree and fetch details.
- **Local PC:** writes `~/.pisot/test.env` without editing `~/.pisot/node.env`; updates to `PISOT_REF` first; uses no S3 queue unless `--shared`; keep `wait` open so WSL stays awake; dashboard needs `PISOT_STATUS_S3_URI` ending in `/status_local_pc.json`.
- **Cloud `test.sh` forwarding:** forwards `start`, `wait --run-id <id>`, and `end --run-id <id>` to `job.py`; `--budget` defaults to `$2` (`0` keeps only node cap); `--keep` is ignored (jobs use `PISOT_IDLE_GRACE_SEC`).
- **Cell subset & line guide:** `--cells B13.1.7,B13.1.8` restricts cells; `t=9` is fastest (`1–2 s` splits), `t=10` shows stealing/splitting, and `t=11` exercises harder verification ([SMOKE_TESTS.md](SMOKE_TESTS.md)).
- **Program jobs & feeds:** custom scripts run with `--program` and `DashboardFeed` ([JOBS.md](JOBS.md#program-jobs)); full `--set` allowlist lives in [JOBS.md](JOBS.md#test-settings).

## Recheck saved certificates (`--recheck`)

*Future home: `pisot-check`*

This preset runs the exact Python checker (`analysis/root_coordinate_cuts/recheck.py` + `certify2.py`) on staged certificate files.
It counts toward nothing, but confirms saved certificates still verify cleanly.

```
python3 cluster/ops/job.py start recheck-1 --recheck t14cuts2/out/root --node <node> --budget 5
python3 cluster/ops/job.py wait recheck-1 --poll 5
```

- **Mutually exclusive:** sets `PISOT_TEST_RECHECK` (ignored in proof mode); cannot combine with `--certs`, `--t`, `--cells`, `--survivors`, `--per-cell`, swapped code, or `--set PISOT_TEST_RECHECK`.
- **Staging:** `FOLDER` is relative to `$DATA/recheck_inputs/` on the node; stage first as a separate approved step (`analysis/root_coordinate_cuts/ops/README.md`).
- **Recorded hashes & progress:** writes `inputs.txt`, `certify2.py` sha256, `recheck.py` sha256 (in `run.json` and `recheck_result.json`), and `groups.jsonl`; `PISOT_TEST_RECHECK_SHA256=<hash>` refuses mismatches; logs progress every `60 s`.
- **Verdict & meaning:** `recheck_run.py` writes `passed`, `FAILED`, or `stopped` to `stages.json`; failed cells get no result row and draw red (`failed_cells`).
  **A pass means saved certificates re-verified and covered their claims; it does NOT mean the search cell has no survivors (`dead_pisots`/`valid_pisots` stay `0`) and does NOT review the checker or math.**
  `report.md` checks counts against `analysis/root_coordinate_cuts/certs/recheck_expected.json` when present.
- **Resume & exit codes:** resuming skips finished groups only if file and checker sha256 match.
  A failed certificate exits `0` (verdict in `report.md`); refusal (bad folder, empty, missing certs, hash mismatch) exits `1`; zero checked certificates never passes.

## Power-on self-test (POST)

*Future home: `pisot-fleet`*

Proof nodes run a quick self-test on boot before accepting search work.
It catches broken builds or bad answers before a machine spends time on real cells.

| `PISOT_POST` | Covers |
|---|---|
| `fast` | `t=8–9` search cells |
| `long` | `t=8–10` plus excluded |

- **Behaviour:** `fast` is default on proof nodes (`off` on test runs); `PISOT_POST_T_MAX` (`8–11`) overrides the upper line; runs once per boot or code version; `check_test_run.py` checks answers against the ledger (any `FOUND` in excluded cells fails).
- **Outcomes:** pass starts normal work; fail skips search, sends `self-test failed`, powers off after grace, and leaves evidence in `$DATA/speculative/post-.../` (`check.txt`).
  Held nodes (`PISOT_HOLD=1`) run POST and stay up regardless.

## Swapping searcher/verifier and checker runs

*Future home: `pisot-engine` (splits with `pisot-lab` and `pisot-check`)*

Test runs can swap `enum_q.c` or `pisot_solver.py` from another commit, or feed saved survivors straight into the verifier.
This isolates one change at a time without touching node code or proof paths.

### Try another searcher or verifier

Set `PISOT_TEST_SEARCHER=<sha|branch|tag>` or `PISOT_TEST_VERIFIER=<sha|branch|tag>` (or `--searcher` / `--verifier` on `job.py`).
`cluster/node/test_code.sh` swaps only that file in the run folder; proof runs ignore both; swapped `enum_q` builds without PGO, costing slight speed.

### Try the checker on known survivors

Skips search and feeds saved survivors to the verifier on one node, resuming on the same id:

```
python3 muse-resume/pipeline/check_run.py --test-run check-1 --run-dir <folder>/check-1 \
    --survivors analysis/survivor_budgets/recert_results_2026-12-22.jsonl --per-cell 4
```

- **Datasets:**
  - `analysis/survivor_budgets/recert_results_2026-12-22.jsonl`: `1,167` hard survivors across `14` cells of `t=11–13`.
  - `analysis/survivor_budgets/easy_sample_2026-12-26.jsonl`: `2,472` easy `EMPTY` survivors (up to `100`/cell, `35` cells of `t=12–13`, with `cell_total`; `make_easy_sample.py --check`).
  - `analysis/survivor_stats/data/survivors.csv.gz`: all `510,855` certified-line survivors; filter with `PISOT_TEST_SURVIVORS_TIER=easy` (`509,688` tier-0) or `hard` (`1,167`; refused on `.jsonl`), and `PISOT_TEST_SURVIVORS_PART=1/4` (`127,422` rows each).
  - `analysis/survivor_budgets/walk_controls_2026-12-27.jsonl`: `202` controls (`200` planted + deg-16 trace `−1` + deg-38 trace `−2`; `201` expected `FOUND`, deg-38 compared only; `PISOT_TEST_LATE_CAP=30000` cuts deg-38 from ~`15 min` to ~`2 min`; triggers expected "valid Pisot" alert; `make_walk_controls.py --check`).
- **Key settings (`--set`):** `PISOT_TEST_WALK=fast` is not approved for proof ([ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md)); `PISOT_TEST_LATE_CAP` caps long walks (default `200,000`); `PISOT_TEST_PROFILE=1` writes `profile/report.txt` (not a benchmark).
  Full `--set` allowlist (including `PISOT_TEST_BB`, `PISOT_TEST_WALK_CAP_A`/`B`, and `PISOT_TEST_MAX_NODES`) lives in [JOBS.md](JOBS.md#test-settings).
- **Comparison & manifests:** build manifests with `python3 analysis/survivor_budgets/make_walk_manifests.py --out <folder>`, then run `python3 analysis/astra/compare_walk_runs.py <ref> <fast> --manifest <folder>/easy_1of4.jsonl` (exits `0` only on exact match).
- **Outputs & reference (`c4-highcpu-32`, `2026-12-22`, `1,167` survivors):** writes `survivors.jsonl` and `stages.json`; disagreements mark `Disagree` / `LOOK:`.
  All `1,167` returned `EMPTY` including all `105` previously over-budget (`5,437` core-s / `2 min 53 s` vs `14,070` prior; second run `8,236` core-s / `4 min 21 s`); `PISOT_TEST_WALK_CAP_B=0` back-to-back took `2,720` core-s / `1 min 55 s` vs `8,243` core-s / `4 min 21 s`.

## Check a folder of certificates (`--certs`)

*Future home: `pisot-check`*

This preset runs the Rust checker (`rust/certcheck-fast`, built on-node from the run's commit via `rust/build.sh`) over root-coordinate certificates.
It checks speed and parity without changing proof status.

```
python3 cluster/ops/job.py start certs-1 --certs /var/lib/pisot/data/certs-t15 --node <node> --set PISOT_TEST_CERTCHECK_MODE=both
```

- **Permissions & flat layout:** folder must be readable by `pisot` (cannot enter mode-750 `/home/<user>`).
  Stage flat via hard links on the same disk (`cp -a` across disks):

  ```
  sudo mkdir -p /var/lib/pisot/data/certs-t15
  sudo cp -al /home/<user>/t14run/t14cuts2/out/root_t15/. /var/lib/pisot/data/certs-t15/
  ```

- **Build & recovery:** first build installs pinned Rust + GMP (~`1 GB` under `<data>/rust`, needs `m4`, `gcc`, `make`, `curl`).
  If systemd hits its retry limit after a build failure, fix and run `sudo systemctl reset-failed pisot-node; sudo systemctl start pisot-node`.
- **Modes (`PISOT_TEST_CERTCHECK_MODE`):** `fast` (default, falls back to exact), `exact` (exact only), `both` (parity check counting disagreements).
- **Progress, resume, and status:** checks one `(t, case, L, mask)` group at a time (`groups.jsonl` + ~`1/min` `worker.log` lines); resumes unfinished groups; `certcheck.out` + `report.md` record verdict (`LOOK:` on failures).
  **Not a proof run; certificates remain unreviewed (`rust/certcheck-fast/README.md`).**

## Benchmark history and isolation

*Future home: `pisot-ledger` (splits with `pisot-lab` and `pisot-spec`)*

Benchmarks compare new code against recorded baselines without ever mixing test data into proof stores.
Every test run stays strictly isolated in its own folders, queues, and status blocks.

```
python3 analysis/bench_history.py add --run-dir <run folder> --machine c4-highcpu-32
python3 analysis/bench_history.py show
python3 analysis/bench_history.py show --base <run> --other <run>
```

- **Reference (`t=8`, `104` cells, `c4-highcpu-32`):** day-1 `70ded57` (`1,802,668,729` nodes, `2,194` core-s) vs `b529d4f` (`643,076` nodes, `52` core-s; `2,803x` nodes, `42x` time).
  Compare nodes across machines; compare seconds only on identical hardware.
- **Result verification:** `python3 analysis/check_test_run.py --run-dir <dir1> --run-dir <dir2> --feed <feed.json>` checks completeness, ledger match (counting `certificates/recert_results.jsonl`), and feed match; add `--ledger <prev> --strict` to compare enumerators.

| Store | Proof | Test run |
|---|---|---|
| Local data | `$DATA/` | `$DATA/speculative/<id>/` |
| Queue | `PISOT_S3_QUEUE` | `.../test-runs/<id>` |
| Event egress | `shadow/<shard>/` | `shadow/test-<id>-<shard>/` |
| Status feed | normal fields | `test_run` block |

## What the dashboard shows

*Future home: `pisot-fleet`*

Test runs appear as `TEST 1` / `TEST 2` rows with a Testing Checkpoints box (or Program run box for `--program`) and never alter proof totals.
Rows clear `30 s` after finishing; `local-pc` renders as `LOCAL` (violet) and stays excluded from Bench & ETA.

### The shared visuals

Every test run shows a `TEST` grid row, fractional percentage (`>= 1%` running, `< 100%` until done), `‹ about` metadata box, and standard cell colors (node color = active, green = done, red = failed, faint = absent).
Conditional marks are declared in `RUN_MARKS` (`docs/dashboard.html`) and checked by `analysis/test_dashboard_marks.py`.

- **Node marks & event counts:** only for multi-node, search, or check runs (not `--program`); event lists live in `RUN_ACTIONS` (`analysis/test_dashboard_actions.py`); `steal` only on shared queues.
- **Cell progress:** only when measured per cell; shared work declares `shared_cells` in `stages.json` (one task row).
- **Frozen mark (🧊) & time left:** frozen appears only when counts move inside a step; ETA hides once the current step exceeds its prior average.
- **Overrides & known gap:** forwarded `stages.json` runs may set `shows` booleans (`action_marks`, `event_key`, `frozen_mark`, `peak_band`, `survivor_marks`, `counts_steps`).
  Program run cell detail under the grid still says `subtasks` where the task list says `steps`.

### The kinds of run

Each run kind sets a `work` value in `run.json` that picks its dashboard marks.
`job.py` starts every kind; `test.sh` has no `--program`.

| Kind | `work` | Marks |
|---|---|---|
| Search test | none | node, events, frozen, survivors |
| Checker run | `survivors` | node, events, frozen, survivors |
| Cert check | `certs` | node, events, survivors |
| Recheck | `recheck` | node, events, survivors |
| Self-test | none | node, events, frozen, survivors |
| Program run | `program` | none |

- **Start commands:** search (`job.py --alone`, `test.sh --t`), checker (`--survivors`), certs (`--certs`), recheck (`--recheck`), POST (boot `PISOT_POST`), program (`job.py --program --code`).
- **Frozen mark:** omitted for `certs`, `recheck`, and `program`.

## What was shown about stops and crashes

*Future home: `pisot-lab`*

Readiness and machine-loss runs test whether interrupted jobs recover cleanly with matching answers.
These findings guide lease sizes, fault hooks, and the held-cells setting.

Five readiness runs (`ready-2` to `ready-6`, reports in WSL `~/pisot-test-runs/ready-N/report.md`, driver `13d4228`) tested recovery on `t=12` (`26` cells, `3` nodes, `30 min` lease).
Each injected preemption (`+10 min`), crash (`+20 min`), and clean stop (`+30 min`).

| Run | Done | Takeover |
|---|---|---|
| `ready-2` | `17` of `26` | `5/5`, `27.7 min` |
| `ready-3` | `17` of `26` | `4/4`, `27.4 min` |
| `ready-4` | `18` of `26` | `4/4`, `27.1 min` |
| `ready-5` | `11` of `26` | `5/5`, `28.9 min` |
| `ready-6` | `12` of `26` | `5/5`, `27.9 min` |

- **Verified:** preemptions drained in `0.2–26.1 s` (`0.0` core-s lost, resumed in `6.5–8.1 min`); clean stops drained in `0.3–1.9 s` (`0.0` core-s lost, resumed in `3.6–4.6 min`); zero duplicate completions.
  `ready-5` (`11` cells) and `ready-6` (`12` cells) matched the ledger (`ready-2..4` compared `0`; all `5` ended `FAILED` with `8–15` unfinished).
- **The lease trap:** idle nodes leave after `45 s`, while crashed claims stay locked up to `30 min`; `PISOT_HELD_WAIT_SEC=60` exits after `1 min`.
  The opt-in fix is `PISOT_JOBS_STAY_FOR_HELD_MIN` ([JOBS.md](JOBS.md#held-cells)).
- **Testing lessons:** `t=10` finishes too fast (`2.5 min`); size runs from measurements, not ledger core-hours (~`4x` too high); use built-in fault hooks ([JOBS.md](JOBS.md#fault-settings)).
  AWS Spot poweroff takes ~`6 min` to confirm and immediate restart hits `IncorrectSpotRequestState` (`SPOT_RETRY_SEC`).
  Not tested: crash losing recent disk writes, lease optimality, or throughput.

### Losing the machine mid-job (`2026-12-30`)

These runs cut power to the GCP Spot machine (`gcs-cent1`) running a pinned test job, to verify recovery and answers.
Each used `job.py interrupt` ([JOBS.md](JOBS.md#interrupting-a-machine)) on `34` `t=11` cells, pin `6c44a9d`, `PISOT_TEST_LEASE_TTL=300`, and `--copy-results`.

| Run | Cut | Result |
|---|---|---|
| `intr-g-1` | `notice` | PASS |
| `intr-g-2` | `abrupt` | void |
| `intr-g-3` | `abrupt` | PASS |
| `intr-base-1` | none | reference |

- **`intr-g-1`:** normal shutdown; back in `117 s`; worker drained in `0.18 s`; resumed and finished all `34` cells.
  Powered off once more with `4` cells leased, and a second power-on finished (cause unknown; journal unreadable).
- **`intr-g-2`:** void; cut landed `5 s` after the job finished (`--check` correctly failed).
- **`intr-g-3`:** power cut (`gcloud compute instances reset`) at `10` of `34` cells; back in `49 s`; worker resumed `74 s` after cut with `done=14`, finished all `34`.
- **`intr-base-1`:** uncut reference on `oci-s3-ad1` and `oci-e5-ad1` (`31 min 45 s`, ~`$0.07`); passed on all `34` cells.
- **Answers:** `check_test_run.py` passed on all `34` cells in every finished run; both cut runs pass `--check --baseline intr-base-1` with identical notes (`B11 d1 L2–L5`: `2`, `326`, `1119`, `326` dead `EMPTY` candidates).
- **Lease wait:** `2` of `5` claimed cells in `intr-g-3` were reclaimed at ~`305 s` and `325 s` (fits `300 s` lease); the other `3` showed no new claim event (unexplained; `--check` does not test this).
- **Cost & gaps:** ~`$0.10` per cut run.
  Not shown: real Spot reclaim, Spot capacity return, AWS, and proof jobs.

## Open decisions

*Future home: `pisot-spec` (splits with `pisot-fleet`)*

Two open choices need Drew's decision before changing the proof path or removing the last `test.sh` wrapper.

1. **Case B short walk in proof checker:** disabling it (`ASTRA_CAP_B` in `recertify.py`) cut checker time to a third with identical answers, but changes the proof path and needs Drew + Fable review.
2. **`test.sh` vs job list:** cloud `test.sh` now forwards to `job.py` (`#818`); decide whether `local-pc` also converges onto `job.py`.
