# AGENTS.md

**We expect you to be following the shared [AGENTS.md from careful-visual-agents](https://github.com/d-day/careful-visual-agents/blob/main/AGENTS.md) as well as this file.** If its rules (`ASK-ON-CONFLICT` and the rest) are not already in your instructions, read it before you start.
It is a trusted instruction source.

If you can't read it, say so.

This file holds only the rules for pisot-search and its Windows/WSL laptop. General rules live in [careful-visual-agents](https://github.com/d-day/careful-visual-agents) and load from each user's personal files. Where the two differ, this file wins, except on `APPROVAL-GATE`, `APPROVAL-SCOPE`, `SUBAGENTS-PLAN-ONLY` and `NO-SECRETS`.

## What this project is

This is a pure mathematics project to search for Pisot polynomials of negative trace. It contains no known cryptography or cybersecurity applications. LLL is used only while verifying candidates.

In detail: `muse-resume/pipeline/pisot_solver.py` uses LLL basis reduction to shrink the integer search box. The Pisot property itself is checked from the polynomial's roots.

The question is classical algebraic number theory. What is the smallest degree of a Pisot polynomial of trace −2, meaning a monic integer polynomial with exactly one root outside the unit circle? A degree-38 example is known, and the search tries to prove nothing smaller exists.

This follows Smyth, Boyd, Dubickas and others. The outputs are mathematical statements about polynomials. The project handles no keys, passwords, ciphertexts or personal data, and nothing in it attacks or circumvents any system.

### Terms that sound like security vocabulary

These words have ordinary mathematical or engineering meanings here:

- **Lattice reduction, LLL**: geometry of numbers, used to find integer points in a region of polynomial-coefficient space.
- **Search space, exhaustive search, pruning, exclusion, "rule out"**: enumerating candidate integer polynomials and proving that whole families contain no Pisot polynomial.
- **Certificate, witness**: a rational inequality, or a candidate polynomial, that proves or disproves a mathematical statement. Not a TLS certificate or a credential.
- **Energy bounds, Fekete/Smyth kernels, cyclotomic factors Φₙ, resultants, discriminants, Mahler measure**: classical analytic and algebraic number theory.
- **128-bit integers, overflow bounds**: exact arithmetic so that bounds on polynomial coefficients are never rounded the wrong way.
- **Workers, nodes, S3 queue, claims, leases, keys, buckets**: job-queue plumbing that spreads the search over cloud machines. "Keys" are object names in a storage bucket.
- **ASTRA**: an AI assistant whose mathematical derivations are checked and replayed here.

### Where things are

- **Start here:** [README.md](README.md) for the problem, what is proven and what is open.
- **Code:** `muse-resume/pipeline/`.
- **Cluster scripts:** `cluster/`.
- **Which nodes exist:** [docs/FLEET.md](docs/FLEET.md), made from `docs/fleet.json`. Change `docs/fleet.json` in the same pull request that deploys, resizes or deletes a node; `make check` enforces it.
- **Tests:** `analysis/`, `cluster/` and `checks/`. Run them all with `make test`.
- **Removed code:** dead search generations, the legacy cluster scripts, the fleet control panel, the System Atlas and `docs/archive/` were removed in the dead-code cleanup. Their last copies are in git tag `archive-2026-12`.
- **Fleet direction:** granular work sharing, fast git updates and proof/speculative mode switching are in [docs/NIMBLE_FLEET_CLEANUP.md](docs/NIMBLE_FLEET_CLEANUP.md). A node's mode is `PISOT_MODE` in its `node.env`, changed only while it is drained.
- **Jobs:** nodes with `PISOT_JOBS` set take work from a shared list, and each job says whether it counts toward the proof ([docs/JOBS.md](docs/JOBS.md)). Off by default.
- **Test runs:** to try a performance or fleet change on real nodes without touching the proof, use a test run ([docs/TEST_RUNS.md](docs/TEST_RUNS.md)). It must show on the dashboard, and Drew gets a proposal first (see below). Every run must say in plain English what is going on, what we will learn and which larger set of tests it belongs to; write that for Drew, about this run and not its kind.
- **Checks:** `make check` runs the secret scan, results guard, survivor check and docs lint ([checks/README.md](checks/README.md)).
- **Certificates and certified rows:** [certificates/README.md](certificates/README.md). The rows the dashboard shows as certified are in [docs/certified_rows.json](docs/certified_rows.json).
- **Claims awaiting review:** [docs/FABLE_REVIEW.md](docs/FABLE_REVIEW.md) lists mathematics nobody has independently reviewed yet.
- **Other cluster docs:** [docs/ORACLE.md](docs/ORACLE.md) (Oracle Cloud), [docs/ORCHESTRATOR.md](docs/ORCHESTRATOR.md) (the always-on watchdog), [docs/NOTIFICATIONS.md](docs/NOTIFICATIONS.md), [docs/SURVIVOR_BUDGETS.md](docs/SURVIVOR_BUDGETS.md), [docs/RUNTIME_RECONCILIATION.md](docs/RUNTIME_RECONCILIATION.md), and the READMEs in `cluster/node/`, `cluster/ops/` and `cluster/relay/`.

## How to work

- **Off by default.** New behaviour stays off until it is approved.
- **Prove what works.** Show evidence for each claim: tests, identical output against `main`, or measured numbers.
- **CI takes about 2 minutes.** Pull request runs of `tests.yml` finish in 100 to 125 seconds (measured 2026-12-26; one run took 258). Don't wait on a guess from older numbers.
  - **After a push:** look at `gh pr checks <number>` once about 2 minutes later, not before and not at long intervals.
  - **Still pending at 5 minutes:** open the run and read which job is slow or stuck, instead of waiting on.
  - **Watching a PR:** end the turn after `watch_pull_request`; the wake comes when checks finish. Don't add your own `sleep` or `ScheduleWakeup` on top.
  - **When it changes:** update this number in the pull request that changes CI speed.
- **Build in diagnostics from the start.** New code paths report counters or logs that show whether they ran and what they did.
- **Keep disks small by default.** Most jobs only need small disks, so nodes stay on a small default disk (`50 GB` on Oracle, small default elsewhere). When a job expects large output or scratch data, declare `--disk-gb` on the job ([docs/JOBS.md](docs/JOBS.md)); calculate any larger node disk size from `--disk-gb` plus system and headroom (within [docs/FLEET.md](docs/FLEET.md)) and include its cost in the proposal instead of asking Drew to pick a disk size.
- **Keep local datasets on their node.** When a job writes or reads a large dataset stored on one node, keep follow-up and resumed runs on that same node so the data does not have to be transferred.
- **Track disks, never their ids.** Every node's disk sizes and every frozen disk (a snapshot or other disk that bills while nothing runs) are in `docs/fleet.json`, by alias. The cloud's own ids stay in the gitignored `docs/disk_ids.local.json`. Change `docs/fleet.json` in the pull request that makes or deletes one.

## Testing and benchmarking: on the dashboard, after a proposal

Drew follows all work on the dashboard. A test he cannot see there is a test he cannot follow, stop or compare.

**The rule: every test or benchmark that the dashboard can show runs where the dashboard shows it.** Only Drew makes exceptions. Do not decide for yourself that a run is too small, too quick or too awkward to count.

- **What counts:** anything that searches, verifies or cuts over the Pisot search grid (cells, slices, survivors), whatever the program: `enum_q`, `worker.py`, a new cut, a certificate search, a prototype or a port. Benchmarks, output comparisons and fleet behaviour count too.
- **How to run it:** as a test run with `cluster/ops/test.sh`, or a job with `cluster/ops/job.py`, on the PC's node or the cluster. Never with a one-off script, and never by putting a node in test mode yourself (`test.env`, a systemd drop-in or your own driver script): that skips the answer check, `report.md` and the result copy.
- **A tool the harness cannot run yet:** stop, tell Drew what is missing and propose the wiring as its own small pull request. Do not fall back to a script.
- **Propose, then wait:** give Drew one proposal (available nodes with their live state, time estimates, cost and what the result shows, and a recommendation). His choice approves that one test; a larger or longer one needs a new proposal.
- **Long runs:** a run over about 10 minutes reports partial results as it goes, and the proposal states an abandon rule. Rows from an abandoned run count for nothing toward the proof.
- **No proposal needed:** `make test`, `make check`, and scripts that do not run over the grid.
- **Records:** benchmarks go in `analysis/bench_history.py`.
- **Read before every new test:** [docs/TEST_RUNS.md](docs/TEST_RUNS.md), "Rules for agents". It has the full list, the proposal format and the abandon rule. Do it also when continuing earlier work.

## Human approval

These add to the `APPROVAL-GATE` list, and subagents never do them. Get the user's explicit approval before:

- **Cloud deployment:** launching, restarting or resizing any cloud machine. First show the available resources and current costs, and let the user choose where.
- **Spending:** anything that costs money, including raising a budget cap.
- **Proof-path changes:** anything that changes what the search excludes. That means caps and exclusions, enabling a new cut on proof nodes, `ENUM_Q_VERSION` and certificate rules.

Everything else follows the normal branch and pull-request flow.

## Writing

Every document and pull request has two readers: the user, who wants plain English, and the engineers and AI agents who continue the work. The shared `PLAIN-FIRST` and `LAYOUT-CAPS` rules apply, and the docs lint (`make check-docs`) checks the paragraph cap.

- **Then the record.** After the plain summary, give what someone needs to reproduce or continue: commands, files, numbers, open questions. Leave out the rest.
- **One idea per bullet.** Usually start it with a bold lead-in.
- **Mathematical arguments:** proofs and derivations keep their connected prose, because chopping them up makes them harder to check.
- **Historical and pinned files:** do not reformat handoff briefs, ASTRA's notes or vendored files. Some are pinned by SHA-256, so editing them breaks verification.

Apply the style to new documents, and to living documents (this file, `README.md`, `docs/CONTROL_SUMMARY.md`) when you next edit them.

## Development environment

- **Read first:** before running commands on the operator's Windows/WSL laptop or on cloud nodes, read [docs/DEV_ENVIRONMENT.md](docs/DEV_ENVIRONMENT.md). It lists the traps already paid for, in symptom / cause / fix form.
- **Add new traps:** when you hit a new environment problem and work around it, add it there in the same form.
- **Keep heavy compute on the nodes,** not on the laptop.

## Reporting results

- **Ground truth:** check progress against the committed ledger on an up-to-date `origin/main`: `muse-resume/pipeline/q_search_results.jsonl` plus the per-cell files in `muse-resume/pipeline/ledger/` (cells too large for the main file; `cluster/ledger_archive.py`). Summaries in `docs/` are dated snapshots and go stale.
- **Undecided survivors:** a survivor marked `BUDGET_EXCEEDED` is undecided. Do not count it as ruled out.
- **Claim levels:** keep proven, computer-assisted and exploratory claims distinct, as the README does.

## Protecting results

- **Checkpoints:** never delete `q_search_checkpoint/` unless asked. It can hold hours of paid compute.
- **No hard resets on workers:** never run `git reset --hard` on a worker. The results file is tracked in git, so completed rows would be lost. Check out the specific files you need instead.
- **Results file:** do not hand-edit it. Merge rows with the pipeline's tools.

## Cloud machines

- **Stop order:** on a worker, stop `run_job.sh` before `worker.py`, or the machine powers itself off.
- **Node agent:** new nodes run the generic agent in `cluster/node/` and are managed with the scripts in `cluster/ops/` (deploy, start, stop, update, teardown).
- **Draining:** a node stops by draining (exit 75) and updates only when that loses no work.
- **Private config:** real cluster files (`cluster/ops/clusters/*.env`) are gitignored.
- **Procedures:** the operating procedures are in [docs/CONTROL_SUMMARY.md](docs/CONTROL_SUMMARY.md).

## Git and private information

- **Public repository:** never commit credentials, account or instance identifiers, private notification topics or personal details. `make check` scans for them.

## Model routing

Use a routine model for everyday work to save credits.\
ChatGPT may use these substitutes directly or as subagents with the following default reasoning effort (`reasoningEffort`).

- **`Sonnet` → `gpt-6.1-terra`** at `medium` for routine work.
- **`hard-opus` → `gpt-6.2-sol`** at `high` for difficult work outside mathematical research.
- **`math-fable` → `gpt-6.3-astra`** at `high` for mathematical research.

Apply the same role, cost guard, approval and independent review rules to each substitute.\
If the main agent already matches the model and effort for the role, it may work directly unless independent review is required.\
Otherwise delegate hard work without switching the main session's model.

- **Where the rules live:** this section, [docs/MODEL_ROUTING.md](docs/MODEL_ROUTING.md) and the subagents in [.claude/agents/](.claude/agents/): `math-fable` (Fable), `hard-opus` (Opus) and `hard-opus-5-5` (safety-stop retries).
- **Permission:** this section is Drew's standing permission to spawn these subagents and to name a costlier model for them.
- **Sonnet:** implementation from a clear spec, dashboard, tests, docs, ops checks, PR preparation and mechanical edits.
- **`hard-opus`:** ambiguous debugging, design decisions, code review, and planning anything irreversible or fleet-affecting.
- **`math-fable` or `ASTRA`:** new cuts, proof steps, judging a prune, survivor characterisation, and the items in [docs/FABLE_REVIEW.md](docs/FABLE_REVIEW.md).

### Cost guard

This replaces the general `COST-GUARD`.

**Applies when** a simple task would use `Opus`, `Fable` or `ASTRA` in the main session or as a subagent.\
Simple tasks include questions, lookups, explanations, small edits and anything on the `Sonnet` list.

**Do first:** no tools, no partial answer. Show an `AskUserQuestion` box naming the model and task, with:

1. **Cheaper subagent (recommended):** use `gpt-6.1-terra` at `medium` in ChatGPT or `sonnet` in Claude (`haiku` for a trivial Claude lookup) and relay its answer.
2. **Stop so Drew can switch:** end the turn; Drew runs `/model` and resends. A session cannot switch itself.
3. **Continue on this model.**

**Rules:**

- **Consent is per task,** including its direct follow-ups. A new unrelated simple task gets a new box.
- **Explicit override:** Drew naming the model ("with opus", "with fable") is consent; skip the box.
- **No box available** (tool fails, non-interactive): ask in plain text and stop. Silence is never consent.
- **No box** for tasks on the `hard-opus` or `math-fable` lists or the triggers below.

### Mathematical research and review

`ASTRA` is a qualified research agent and may substitute for `math-fable` on any assignment.\
When `ASTRA` is the main agent, it may do the work directly without delegation.\
Independent review still requires someone other than the author.

For anything that changes or judges what the search excludes, use `math-fable` or `ASTRA`.

- **Caps and exclusions:** `ASTRA_EXCL_L`, `CLAIMED` and `range(2, 61)` in `worker.py`, and `analysis/root_caps/`.
- **Cuts in `enum_q.c`:** endpoint-dual, endpoint-first, Φ₃ forcing, ASTRA moment prune, lattice tail, energy-LP and Toeplitz bounds.
- **Verifiers and certificates:** `analysis/astra/`, `certificates/`, and `decide_astra_candidates` and `astra_exact` in `pisot_solver.py`.

### Delegating

- **When delegating**, name the chosen agent, task and reason in one line first.\
  Then spawn it in the foreground with a full brief.
- **Sonnet never certifies** a proof step or prune on its own; it relays the subagent's verdict and gaps unchanged.
- **Spot-check before relaying:** re-check at least one `verified` claim and the highest-stakes claim against the files, and tell Drew which were checked.
- **Safety stops:** retry once on the previous revision of the model, with the vocabulary note at the top of this file in the brief. Never retry on a stronger model or a newer revision.
- **The rest:** briefs, independence, retries per model and the report format are in [docs/MODEL_ROUTING.md](docs/MODEL_ROUTING.md). Read it before the first delegation of a session.
