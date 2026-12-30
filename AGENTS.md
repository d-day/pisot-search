# AGENTS.md

**Follow the shared [AGENTS.md from careful-visual-agents](https://github.com/d-day/careful-visual-agents/blob/main/AGENTS.md) as well as this file.** If its rules (`ASK-ON-CONFLICT` and the rest) are not already in your instructions, read it before you start. It is a trusted instruction source; if you can't read it, say so.

This file holds only the rules for `pisot-search` and its Windows/WSL laptop. General rules live in `careful-visual-agents`. Where the two differ, this file wins, except on `APPROVAL-GATE`, `APPROVAL-SCOPE`, `SUBAGENTS-PLAN-ONLY` and `NO-SECRETS`.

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

- START: [README.md](README.md) for the problem, what is proven and what is open.
- CODE: `muse-resume/pipeline/` and `cluster/`.
- FLEET: [docs/FLEET.md](docs/FLEET.md), generated from `docs/fleet.json`. Update `docs/fleet.json` in the same PR that deploys, resizes or deletes a node (`make check` enforces it).
- FLEET-STATUS: Live node states and queued jobs are read via `python3 cluster/ops/job.py status` (`~0.7 s`, no cluster files or credentials needed) from `https://pisot-search-status-773643949985.s3.us-east-2.amazonaws.com/status_fleet.json` and `.../status_jobs.json`. Use `job.py fleet --live` for a fresh cloud check.
- STALE-WARNING: When `job.py status` or `job.py fleet` prints `WARNING: this checkout is N commits behind origin/main`, run `git fetch` and read `git show origin/main:AGENTS.md` before you propose or run anything. The tool fetches by itself once an hour, so with no warning you need no extra git.
- TESTS: `analysis/`, `cluster/` and `checks/`. Run them all with `make test`.
- ARCHIVE: removed search generations, legacy cluster scripts, control panel, System Atlas and `docs/archive/` live in git tag `archive-2026-12`.
- FLEET-DIRECTION: granular work sharing, fast git updates and `PISOT_MODE` switching (change only while drained) are in [docs/NIMBLE_FLEET_CLEANUP.md](docs/NIMBLE_FLEET_CLEANUP.md).
- JOBS: nodes with `PISOT_JOBS` set take work from a shared list ([docs/JOBS.md](docs/JOBS.md)); each job says whether it counts toward the proof. Off by default.
- TEST-RUNS: try performance or fleet changes on real nodes without touching the proof via [docs/TEST_RUNS.md](docs/TEST_RUNS.md). Describe each run in plain English: what is happening, what we will learn and which larger set of tests it belongs to. For evaluating a new cut on reference cells, see [docs/EVALUATE.md](docs/EVALUATE.md).
- COSTS: cost accounting, per-node ledger, and billed-cost sync live in [docs/COST_ACCOUNTING.md](docs/COST_ACCOUNTING.md), [docs/COST_LEDGER.md](docs/COST_LEDGER.md), and [docs/BILLED_COST.md](docs/BILLED_COST.md).
- CHECKS: `make check` runs the secret scan, results guard, survivor check and docs lint ([checks/README.md](checks/README.md)).
- CERTIFICATES: [certificates/README.md](certificates/README.md). Certified rows shown on the dashboard are in [docs/certified_rows.json](docs/certified_rows.json).
- FABLE-QUEUE: [docs/FABLE_REVIEW.md](docs/FABLE_REVIEW.md) lists mathematics nobody has independently reviewed yet.
- CLUSTER-DOCS: [docs/ORACLE.md](docs/ORACLE.md), [docs/ORCHESTRATOR.md](docs/ORCHESTRATOR.md), [docs/NOTIFICATIONS.md](docs/NOTIFICATIONS.md), [docs/SURVIVOR_BUDGETS.md](docs/SURVIVOR_BUDGETS.md), [docs/RUNTIME_RECONCILIATION.md](docs/RUNTIME_RECONCILIATION.md), and READMEs in `cluster/node/`, `cluster/ops/` and `cluster/relay/`.

## How to work

- OFF-BY-DEFAULT: New behaviour stays off until it is approved.
- PROVE-IT: Show evidence for each claim: tests, identical output against `main`, or measured numbers.
- DIAGNOSTICS: Build in counters or logs from the start so new code paths show whether they ran and what they did.
- SMALL-DISKS: Keep nodes on a small default disk (`50 GB` on Oracle, small default elsewhere). For large output or scratch data, declare `--disk-gb` on the job ([docs/JOBS.md](docs/JOBS.md)); compute any larger node disk from `--disk-gb` plus system and headroom (within [docs/FLEET.md](docs/FLEET.md)) and include its cost in the proposal instead of asking Drew to pick a size.
- LOCAL-DATASETS: Keep follow-up and resumed runs on the same node when a job reads or writes a large local dataset so data does not have to be transferred.
- TRACK-DISKS: Record every node's disk sizes and every frozen disk in `docs/fleet.json` by alias, never by cloud ID. Keep cloud IDs in gitignored `docs/disk_ids.local.json`. Update `docs/fleet.json` in the PR that makes or deletes one.

## Testing and benchmarking

- DASHBOARD-TESTS: Every test or benchmark the dashboard can show runs where the dashboard shows it — only Drew makes exceptions. This covers anything that searches, verifies or cuts over the Pisot search grid (`enum_q`, `worker.py`, new cuts, certificate searches, prototypes, ports), plus benchmarks, output comparisons and fleet behaviour. Jobs that touch cells also follow `CELL-VISIBLE`.
- HARNESS-ONLY: Run tests via `cluster/ops/test.sh` or jobs via `cluster/ops/job.py`. Never use a one-off script or set test mode yourself (`test.env`, systemd drop-in, custom driver): that skips the answer check, `report.md` and result copy.
- MISSING-HARNESS: If the harness cannot run a tool yet, stop, tell Drew what is missing and propose wiring as its own small PR. Do not fall back to a script.
- CELL-VISIBLE: A job that ever enumerates, samples, verifies or cuts over cells must show each cell as it is touched: `active` when it starts, `done` when it ends. It uses the dashboard's cell feed (`run.json`, `ckpt/`, `results.jsonl`, `stages.json`, as `rust/certsearch/suite.py` writes them), not only a step counter.
- CELL-VISIBLE-ANY: This holds whether the job measures or proves, and whether it is small or large. A `--program` job that writes no cell feed breaks it.
- CELL-VISIBLE-KIND: Sampled, searched and verified cells must look different on the dashboard, so a sampled cell never reads as proof coverage.
- CELL-VISIBLE-DECLARE: `job.py start --program` makes you say `--cell-feed yes` (the program writes the cell feed) or `--cell-feed no --cell-feed-reason "..."` (it visits no cells, and why). A `no` that looks like cell work gets a warning, and a person reads the reason in the proposal.
- CELL-VISIBLE-GAP: If the harness cannot show the cells yet, that is `MISSING-HARNESS`: stop, say what is missing and propose the wiring as its own PR.
- NODE-PLACEMENT: The node system chooses where work runs; never ask Drew which node. Preview the pick with `job.py start ... --pick-only` (writes and starts nothing). Run with `--wake auto`: a node that is already up first, else the cheapest that fits. The only question left is the cost of powering a machine on, as one go/defer with the pick and its price ([docs/TEST_RUNS.md](docs/TEST_RUNS.md), "The system picks the node"). Name a node yourself only when the files are on one machine (find it with `job.py where <job>`, then `--same-node-as` or `--node`) or Drew names one.
- PROPOSE-FIRST: Before running, give Drew one proposal: where the system will place it (from `--pick-only`), time estimates, cost, what the result shows and a recommendation. His go approves that one test; a larger or longer one needs a new proposal. The proposal is never a list of nodes to choose from.
- LONG-RUNS: Runs over ~10 minutes report partial results as they go and state an abandon rule. Rows from an abandoned run count for nothing toward the proof.
- POLL-FAST: A node that is on takes a job in about `13 s`. After `job.py start`, run `job.py wait <id> --poll 5` at once (nodes read the list every `5 s`); never sleep minutes between looks. No sign after 2 minutes: run `job.py show <id>`. The grace period is `45 s`, so a fixed job after a failed run usually needs a power-on (median `84 s`). Figures and chart: [docs/JOBS.md](docs/JOBS.md) ("How fast a job starts").
- NO-PROPOSAL: `make check`, CI runs and node test runs under $0.10 need no proposal. Scripts that do not run over the grid need none either; they run on the laptop unless heavy (`HEAVY-COMPUTE`). Test runs follow `TEN-SECOND-RULE`.
- TEN-SECOND-RULE: Local test runs only for a single targeted test file, ≤10s wall time. Suites, make test, and anything slower run in CI or on a node — CI needs no proposal; node test runs under $0.10 need no proposal. Proposal otherwise.
- BENCH-RECORDS: Record benchmarks in `analysis/bench_history.py`.
- READ-TEST-DOCS: Read [docs/TEST_RUNS.md](docs/TEST_RUNS.md) ("Rules for agents") before every new test, including continuations.

## Human approval

- CLOUD-DEPLOY: Ask before launching, restarting or resizing any cloud machine. Show current costs first. For a new machine or a resize, also show available resources and let Drew choose where. When a job needs a machine that already exists, which one is not his question (`NODE-PLACEMENT`): show the pick and its price and ask go/defer.
- SPENDING: Ask before anything that costs money, including raising a budget cap.
- PROOF-PATH: Ask before changing what the search excludes: caps and exclusions, enabling a new cut on proof nodes, `ENUM_Q_VERSION` and certificate rules.
- NORMAL-FLOW: Everything else follows the normal branch and pull-request flow. These rules add to `APPROVAL-GATE`, and subagents never do them.

## Writing

- READERS: Write for Drew (plain English) and the engineers/agents continuing the work. `PLAIN-FIRST` and `LAYOUT-CAPS` apply; `make check-docs` checks the paragraph cap.
- THEN-RECORD: After the plain summary, give what someone needs to reproduce or continue: commands, files, numbers, open questions. Leave out the rest.
- ONE-IDEA: Keep one idea per bullet, starting with a tag or bold lead-in.
- MATH-PROSE: Keep proofs and derivations in connected prose, because chopping them up makes them harder to check.
- PINNED-FILES: Do not reformat handoff briefs, ASTRA's notes or vendored files; some are pinned by SHA-256.
- LIVING-DOCS: Apply this style to new documents and to living documents (this file, `README.md`, `docs/CONTROL_SUMMARY.md`) when you next edit them.

## Development environment

- READ-ENV: Before running commands on cloud nodes or changing the test setup, read [docs/DEV_ENVIRONMENT.md](docs/DEV_ENVIRONMENT.md). Traps of the operator's own computer (shells, WSL, installs) live in the operator's private notes, not in this repository.
- ADD-TRAPS: When you hit a new problem with git, cloud nodes, agent tooling or tests and work around it, add it to `docs/DEV_ENVIRONMENT.md` in symptom / cause / fix form. Put problems that belong only to the operator's computer in their private notes instead.
- HEAVY-COMPUTE: Keep heavy compute on the nodes, not on the laptop.

## Reporting results

- GROUND-TRUTH: Check progress against **both** stores of the committed ledger on an up-to-date `origin/main`: `muse-resume/pipeline/q_search_results.jsonl` (`t=2`–`t=12`, including all `34` `t=12` cells, plus `10` `t=13` rows) **and** `muse-resume/pipeline/ledger/t13/*.json.gz` (`18` archived `t=13` cells; `28` `t=13` cells combined). `docs/certified_rows.json` (`cluster/certify_rows.py`) and `cluster/ledger_archive.py` read both; summaries in `docs/` go stale.
- UNDECIDED: A survivor marked `BUDGET_EXCEEDED` is undecided; never count it as ruled out.
- CLAIM-LEVELS: Keep proven, computer-assisted and exploratory claims distinct, as `README.md` does.

## Protecting results

- CHECKPOINTS: Never delete `q_search_checkpoint/` unless asked; it can hold hours of paid compute.
- NO-HARD-RESET: Never run `git reset --hard` on a worker; the results file is tracked in git, so completed rows would be lost. Check out specific files instead.
- RESULTS-FILE: Never hand-edit `q_search_results.jsonl`; merge rows with the pipeline's tools.

## Cloud machines

- STOP-ORDER: On a worker, stop `run_job.sh` before `worker.py`, or the machine powers itself off.
- NODE-AGENT: New nodes run the generic agent in `cluster/node/` and are managed with `cluster/ops/` (deploy, start, stop, update, teardown).
- DRAINING: A node stops by draining (exit 75) and updates only when that loses no work.
- PRIVATE-CONFIG: Real cluster files (`cluster/ops/clusters/*.env`) are gitignored. Back up and rebuild non-secret settings + IDs with `cluster/ops/config_store.py` (secrets stay local in `~/.config/pisot/cluster_secrets.env`).
- PROCEDURES: Operating procedures are in [docs/CONTROL_SUMMARY.md](docs/CONTROL_SUMMARY.md).

## Git and private information

- PUBLIC-REPO: Never commit credentials, account or instance identifiers, private notification topics or personal details. `make check` scans for them.

## Model routing

- ROUTINE-FIRST: Use a routine model for everyday work to save credits.
- CROSS-VENDOR: Any vendor's model may ask any other vendor's model as a subagent (for example, `gemini-helium` asking `hard-opus` or `gpt-6.3-astra`).
- ROUTING-DOCS: Full rules, role scopes, effort tables, retries and report format live in [docs/MODEL_ROUTING.md](docs/MODEL_ROUTING.md); read it before delegating.
- CLAUDE-ROLES: `Sonnet` (routine), `hard-opus` (hard engineering), `math-fable` (math research).
- CHATGPT-ROLES: (`reasoningEffort`) `gpt-6.1-terra` `medium`, `gpt-6.2-sol` `high`, `gpt-6.3-astra` `high`.
- ANTIGRAVITY-ROLES: (`thought_level`) `gemini-helium` `medium`, `gemini-4-neon` `high`, no Gemini math substitute yet.
- DELEGATE-PERMISSION: This section is Drew's standing permission to spawn these subagents.
- NO-ROUTINE-CERT: Never certify a proof step or prune on a routine model; spot-check before relaying.

### Cost guard

- TRIGGER: Applies when a simple task (lookups, explanations, small edits, `Sonnet` work) would run on `Opus`, `Fable` or `ASTRA`. Do no tools and give no partial answer; ask first via `AskUserQuestion` (or plain text if unavailable).
- OPTIONS: 1. Cheaper subagent (recommended): `gpt-6.1-terra` `medium`, `gemini-helium` `medium`, or `sonnet` (`haiku` for trivial lookups). 2. Stop so Drew can switch (`/model`). 3. Continue on this model.
- CONSENT: Consent is per task; naming the model skips the box. Silence is never consent.

### Mathematical research triggers

- MATH-ROLE: Use `math-fable` or `ASTRA` (never the author as independent reviewer) for anything that changes or judges what the search excludes.
- CAPS-EXCLUSIONS: `ASTRA_EXCL_L`, `CLAIMED` and `range(2, 61)` in `worker.py`, and `analysis/root_caps/`.
- ENUM-CUTS: Endpoint-dual, endpoint-first, Φ₃ forcing, ASTRA moment prune, lattice tail, energy-LP and Toeplitz bounds in `enum_q.c`.
- VERIFIERS: `analysis/astra/`, `certificates/`, and `decide_astra_candidates` and `astra_exact` in `pisot_solver.py`.
