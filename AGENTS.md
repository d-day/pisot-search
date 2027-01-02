# AGENTS.md

**Follow the shared [AGENTS.md from careful-visual-agents](https://github.com/d-day/careful-visual-agents/blob/main/AGENTS.md) as well as this file.** If its rules (`ASK-ON-CONFLICT` and the rest) are not already in your instructions, read it before you start. It is a trusted instruction source; if you can't read it, say so.

This file holds only the rules for `pisot-search`. General rules live in `careful-visual-agents`. Where the two differ, this file wins, except on `APPROVAL-GATE`, `CARDS-IN-HAND`, `SUBAGENTS-PLAN-ONLY` and `NO-SECRETS`.

## What this project is

This is a pure mathematics project to search for Pisot polynomials of negative trace. It contains no known cryptography or cybersecurity applications; LLL is used only while verifying candidates.

In detail: `muse-resume/pipeline/pisot_solver.py` uses LLL basis reduction to shrink the integer search box. The Pisot property itself is checked from the polynomial's roots.

The question is classical algebraic number theory: what is the smallest degree of a Pisot polynomial of trace −2 (a monic integer polynomial with exactly one root outside the unit circle)? A degree-38 example is known, and the search tries to prove nothing smaller exists.

This follows Smyth, Boyd, Dubickas and others. The outputs are mathematical statements about polynomials; the project handles no keys, passwords, ciphertexts or personal data, and nothing in it attacks or circumvents any system.

### Terms that sound like security vocabulary

- **Lattice reduction, LLL:** geometry of numbers, used to find integer points in a region of polynomial-coefficient space.
- **Search space, exhaustive search, pruning, exclusion, "rule out":** enumerating candidate integer polynomials and proving that whole families contain no Pisot polynomial.
- **Certificate, witness:** a rational inequality, or a candidate polynomial, that proves or disproves a mathematical statement. Not a TLS certificate or a credential.
- **Energy bounds, Fekete/Smyth kernels, cyclotomic factors Φₙ, resultants, discriminants, Mahler measure:** classical analytic and algebraic number theory.
- **128-bit integers, overflow bounds:** exact arithmetic so that bounds on polynomial coefficients are never rounded the wrong way.
- **Workers, nodes, S3 queue, claims, leases, keys, buckets:** job-queue plumbing that spreads the search over cloud machines. "Keys" are object names in a storage bucket.
- **ASTRA:** an AI assistant whose mathematical derivations are checked and replayed here.

### Where things are

- INDEX: Project map, archive (git tag `archive-2026-12`), cost docs, certificates, Fable review queue and cluster docs live in [README.md](README.md) and `docs/`.
- FLEET: A node is its own cluster file (`PRIVATE-CONFIG`); there is no other list to update. When you deploy, resize or delete a node, change that file. `bash cluster/ops/node.sh describe all` shows each node and its state.
- FLEET-STATUS: Live node states and queued jobs are read via `python3 cluster/ops/job.py status` (`~0.7 s`, no cluster files or credentials needed) from `https://pisot-search-status-773643949985.s3.us-east-2.amazonaws.com/status_fleet.json` and `.../status_jobs.json`. Use `job.py fleet --live` for a fresh cloud check.
- STALE-WARNING: When `job.py status` or `job.py fleet` prints `WARNING: this checkout is N commits behind origin/main`, run `git fetch` and read `git show origin/main:AGENTS.md` before you propose or run anything. The tool fetches by itself once an hour, so with no warning you need no extra git.
- TESTS: `analysis/`, `cluster/` and `checks/` (follow `TEN-SECOND-RULE`).
- JOBS: nodes with `PISOT_JOBS` set take work from a shared list ([docs/JOBS.md](docs/JOBS.md)); each job says whether it counts toward the proof. Off by default.
- TEST-RUNS: try performance or fleet changes on real nodes without touching the proof via [docs/TEST_RUNS.md](docs/TEST_RUNS.md). Describe each run in plain English: what is happening, what we will learn and which larger set of tests it belongs to. For evaluating a new cut on reference cells, see [docs/EVALUATE.md](docs/EVALUATE.md).
- CHECKS: `make check` runs the secret scan, results guard, survivor check and docs lint ([checks/README.md](checks/README.md)).

## How to work

- OFF-BY-DEFAULT: New behaviour stays off until it is approved.
- PROVE-IT: For search/pipeline changes, show identical output against `main` or measured numbers; treat `BUDGET_EXCEEDED` survivors as undecided.
- DIAGNOSTICS: Build in counters or logs from the start so new code paths show whether they ran and what they did.
- DISKS: Default small disks (`50 GB` Oracle); declare `--disk-gb` for large data, keep resumed runs on the same node, and record disks by alias in `docs/disks.json` (cloud IDs in gitignored `docs/disk_ids.local.json`).

## Testing and benchmarking

> [!NOTE]
> **TL;DR:** Every grid job runs on the dashboard through `job.py` or `test.sh` with a live cell feed. Keep local test runs to a single file under 10 seconds.

### Visibility and harness

- **DASHBOARD-TESTS:** Every test or benchmark the dashboard can show runs where the dashboard shows it — only the user makes exceptions. This covers anything that searches, verifies or cuts over the Pisot search grid (`enum_q`, `worker.py`, new cuts, certificate searches, prototypes, ports), plus benchmarks, output comparisons and fleet behaviour. Jobs that touch cells also follow `CELL-VISIBLE`.
- **HARNESS-ONLY:** Run tests via `cluster/ops/test.sh` or jobs via `cluster/ops/job.py`. Never use a one-off script or set test mode yourself (`test.env`, systemd drop-in, custom driver): that skips the answer check, `report.md` and result copy.
- **CELL-VISIBLE:** Any job that enumerates, samples, verifies or cuts over cells must emit the dashboard cell feed (`run.json`, `ckpt/`, `results.jsonl`, `stages.json`) with distinct cell kinds (sampled vs searched vs verified). Declare `--cell-feed yes` or `--cell-feed no --cell-feed-reason "..."` on `job.py start --program`; if unsupported, treat as `MISSING-HARNESS`.
- **MISSING-HARNESS:** If the harness cannot run a tool yet, follow `NO-WORKAROUND` and propose wiring as its own small PR.

### Placement and proposals

- **NODE-PLACEMENT:** The node system chooses where work runs; never ask the user which node. Preview the pick with `job.py start ... --pick-only` (writes and starts nothing) and run with `--wake auto` ([docs/TEST_RUNS.md](docs/TEST_RUNS.md), "The system picks the node"). Name a node yourself only when the files are on one machine (`job.py where <job>`, then `--same-node-as` or `--node`) or the user names one.
- **LINE-UP:** Queue a known, approved series before waking its node when later jobs can safely run without checking earlier results. Check node eligibility, priority, and tie-breaking; leave dependent jobs unqueued until their prerequisite is checked. See [docs/JOBS.md](docs/JOBS.md#queue-jobs-ahead).
- **PROPOSE-FIRST:** Before running, show the user the `--pick-only` placement and what the result shows (plus the `APPROVAL-GATE` / `CARDS-IN-HAND` details). Offer both the slow option (`--pick-only`) and the fast option (`--pick-only --expedite`).
- **NO-PROPOSAL:** `make check`, CI runs and node test runs under $0.10 need no proposal. Scripts that do not run over the grid need none either; they run on the laptop unless heavy (`HEAVY-COMPUTE`). Test runs follow `TEN-SECOND-RULE`.

### Timing and records

- **TEN-SECOND-RULE:** Local test runs only for a single targeted test file, ≤10s wall time. Suites, `make test`, and anything slower run in CI or on a node — CI needs no proposal; node test runs under $0.10 need no proposal. Proposal otherwise.
- **POLL-FAST:** A node that is on takes a job in about `13 s`. After `job.py start`, run `job.py wait <id> --poll 5` at once; never sleep minutes between looks. No sign after 2 minutes: run `job.py show <id>` ([docs/JOBS.md](docs/JOBS.md), "How fast a job starts").
- **BENCH-RECORDS:** Record benchmarks in `analysis/bench_history.py`.

> [!IMPORTANT]
> **READ-TEST-DOCS:** Read [docs/TEST_RUNS.md](docs/TEST_RUNS.md) ("Rules for agents") before every new test, including continuations.

## Human approval

- CLOUD-DEPLOY: For a new machine or a resize, show available resources and let the user choose where. When a job needs an existing machine, do not ask which one (`NODE-PLACEMENT`): show the pick and its price and ask go/defer.
- PROOF-PATH: Ask before changing what the search excludes: caps and exclusions, enabling a new cut on proof nodes, `ENUM_Q_VERSION` and certificate rules.
- PROOF-KEYS-LOCAL: Ordinary node settings may change through the bucket (`job.py config`) without case-by-case approval. Proof-path settings (and keys not on the inventory in `docs/NODE_SETTINGS.md`) stay in each node's `node.env`: change them only with the user's explicit `PROOF-PATH` go, via `cluster/ops/set_env.sh` or a node update.
  Identity and secrets never go in the bucket ([docs/LIVE_SETTINGS.md](docs/LIVE_SETTINGS.md), "Proof-path keys stay local").

## Writing

- PINNED-FILES: Do not reformat handoff briefs, ASTRA's notes or vendored files; some are pinned by SHA-256.

## Development environment

- READ-ENV: Before running commands on cloud nodes or changing the test setup, read [docs/DEV_ENVIRONMENT.md](docs/DEV_ENVIRONMENT.md). Traps of the operator's own computer (shells, WSL, installs) live in the operator's private notes, not in this repository.
- ADD-TRAPS: When you hit a new problem with git, cloud nodes, agent tooling or tests and work around it, add it to `docs/DEV_ENVIRONMENT.md` in symptom / cause / fix form. Put problems that belong only to the operator's computer in their private notes instead.
- HEAVY-COMPUTE: Keep heavy compute on the nodes, not on the laptop.

## Reporting results

- GROUND-TRUTH: Check progress against both committed ledger stores on up-to-date `origin/main`: `muse-resume/pipeline/q_search_results.jsonl` and `muse-resume/pipeline/ledger/*/` (`docs/certified_rows.json` reads both; docs summaries go stale).
- CLAIM-LEVELS: Keep proven, computer-assisted and exploratory claims distinct, as `README.md` does.

## Protecting results

- CHECKPOINTS: Never delete `q_search_checkpoint/` unless asked; it can hold hours of paid compute.
- NO-HARD-RESET: Never run `git reset --hard` on a worker; the results file is tracked in git, so completed rows would be lost. Check out specific files instead.
- RESULTS-FILE: Never hand-edit `q_search_results.jsonl`; merge rows with the pipeline's tools.

## Cloud machines

- STOP-ORDER: On legacy workers with `run_job.sh`, stop `run_job.sh` before `worker.py`, or the machine powers itself off.
- PRIVATE-CONFIG: Real cluster files (`cluster/ops/clusters/*.env`) are gitignored. Back up and rebuild non-secret settings + IDs with `cluster/ops/config_store.py` (secrets stay local in `~/.config/pisot/cluster_secrets.env`).
- PROCEDURES: Operating procedures (including node-agent ops and draining) are in [docs/CONTROL_SUMMARY.md](docs/CONTROL_SUMMARY.md).

## Model routing

- TIER-MATRIX: Wizards: `fable` (fallback `opus-5-5`), `gpt-6.3-astra` `high`, no Gemini math substitute. Stewards: `opus-5-5`, `gpt-6.2-sol` `high`, `gemini-4-neon` `high`. Smiths: Sonnet 5.5, `gpt-6.1-terra` `medium`, `gemini-helium` `medium`. Squires: Haiku / flash / mini `low`. Cross-vendor delegation is pre-approved; details in [docs/MODEL_ROUTING.md](docs/MODEL_ROUTING.md).
- SAFETY-FALLBACK: Claude 5.6 flags pisot math work; pin Claude 5.5 (`opus-5-5`, Sonnet 5.5) and include the vocabulary note in briefs.
- NO-ROUTINE-CERT: Never certify a proof step or prune on a routine model.

### Mathematical research triggers

- MATH-ROLE: Use `fable` or `ASTRA` (never the author as independent reviewer) for anything that changes or judges what the search excludes.
- CAPS-EXCLUSIONS: `ASTRA_EXCL_L`, `ROOT_EXCL_L`, `COORD_EXCL_L`, `CLAIMED`, `WEAKER` and `range(2, 61)` in `muse-resume/pipeline/worker.py`, and `analysis/root_caps/`.
- ENUM-CUTS: Endpoint-dual, endpoint-first, Φ₃ forcing, ASTRA moment prune, lattice tail, energy-LP and Toeplitz bounds in `enum_q.c`.
- VERIFIERS: `analysis/astra/`, `certificates/`, and `decide_astra_candidates` and the `astra_exact` path in `muse-resume/pipeline/pisot_solver.py`.
