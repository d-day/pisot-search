# AGENTS.md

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
- **Tests:** `analysis/` and `cluster/control/`. Run them all with `make test`.
- **Fleet direction:** granular work sharing, fast git updates and proof/speculative mode switching are in [docs/NIMBLE_FLEET_CLEANUP.md](docs/NIMBLE_FLEET_CLEANUP.md). A node's mode is `PISOT_MODE` in its `node.env`, changed only while it is drained.
- **Jobs:** nodes with `PISOT_JOBS` set take work from a shared list, and each job says whether it counts toward the proof ([docs/JOBS.md](docs/JOBS.md)). Off by default.
- **Test runs:** to try a performance or fleet change on real nodes without touching the proof, use a test run ([docs/TEST_RUNS.md](docs/TEST_RUNS.md)). Offer Drew remote or local first (see below). Every run must say in plain English what is going on, what we will learn and which larger set of tests it belongs to; write that for Drew, about this run and not its kind.
- **Checks:** `make check` runs the secret scan, results guard, survivor check and docs lint ([checks/README.md](checks/README.md)).
- **Certificates and certified rows:** [certificates/README.md](certificates/README.md). The rows the dashboard shows as certified are in [docs/certified_rows.json](docs/certified_rows.json).
- **Claims awaiting review:** [docs/FABLE_REVIEW.md](docs/FABLE_REVIEW.md) lists mathematics nobody has independently reviewed yet.
- **Other cluster docs:** [docs/NOTIFICATIONS.md](docs/NOTIFICATIONS.md), [docs/SURVIVOR_BUDGETS.md](docs/SURVIVOR_BUDGETS.md), [docs/RUNTIME_RECONCILIATION.md](docs/RUNTIME_RECONCILIATION.md), and the READMEs in `cluster/node/`, `cluster/ops/` and `cluster/relay/`.

## How to work

- **Follow the approved plan.** If the plan stops fitting, say so and propose a change instead of improvising.
- **Keep changes small and safe.** One purpose per pull request, and new behaviour off by default until it is approved.
- **Prove what works.** Show evidence for each claim: tests, identical output against `main`, or measured numbers. Say what was not tested.
- **Build in diagnostics from the start.** New code paths report counters or logs that show whether they ran and what they did.
- **Turn requirements into automated checks** where possible, so a rule is enforced by a test instead of by memory.
- **Keep only instructions that help.** When a rule in this file prevents or causes a problem, note it in the pull request. Remove rules that nobody needs.

## Testing and benchmarking: remote or local

Real cluster nodes are available for tests and benchmarks, and Drew watches them on the dashboard. Results count toward nothing, so a test cannot harm the proof.

**Always offer Drew the choice of remote or local before you start a test or benchmark.** Do this even when local looks good enough. In the question, give for each option the expected time, the cost and what it can show, and say which you recommend.

| | Local (laptop or your own machine) | Remote (cluster nodes) |
|---|---|---|
| Good for | correctness, small A/B timings | real speed on many cores, stealing, splitting, timers, the dashboard |
| Limits | shared cores make timings noisy | costs money; a stopped node takes about a minute to come up |
| How | `make test`, `docs/SMOKE_TESTS.md` tiers, `worker.py --test-run` | `cluster/ops/test.sh <node> start\|wait\|end`: [docs/TEST_RUNS.md](docs/TEST_RUNS.md) |

Exceptions, where there is nothing to choose:

- **Must be remote:** work that only exists on the cluster, such as node boot, deploy, spot interruption or several nodes sharing a queue. Say so, then get approval as below.
- **Always local:** unit tests, `make test` and `make check`. Just run them.
- **Already answered:** Drew named the place in the request.

Record benchmarks in the history file (`analysis/bench_history.py`), so later versions have something to be compared with. A test run can also swap in another commit's searcher or verifier.

Choosing remote is approval for that one test, on the nodes and at the cost you showed.

## Human approval

Get the user's explicit approval before:

- **Cloud deployment:** launching, restarting or resizing any cloud machine. First show the available resources and current costs, and let the user choose where.
- **Spending:** anything that costs money, including raising a budget cap.
- **Proof-path changes:** anything that changes what the search excludes. That means caps and exclusions, enabling a new cut on proof nodes, `ENUM_Q_VERSION` and certificate rules.

Everything else follows the normal branch and pull-request flow.

## Writing

Every document and pull request has two readers: the user, who wants plain English, and the engineers and AI agents who continue the work.

- **Plain summary first.** Open with what changed and why, in plain English.
- **Then the record.** Give what someone needs to reproduce or continue: commands, files, numbers, open questions. Leave out the rest.
- **Paragraph cap.** At most 3 sentences or about 50 words per paragraph.
- **Lists for 3 or more items.** Use a bulleted or numbered list for steps, options, parameters or caveats.
- **One idea per bullet.** Usually start it with a bold lead-in.
- **Subheadings.** Separate distinct topics with `##` or `###` headings.

Exceptions:

- **Mathematical arguments:** proofs and derivations keep their connected prose, because chopping them up makes them harder to check.
- **Historical and pinned files:** do not reformat `docs/archive/`, handoff briefs, ASTRA's notes or vendored files. Some are pinned by SHA-256, so editing them breaks verification.

Apply the style to new documents, and to living documents (this file, `README.md`, `docs/CONTROL_SUMMARY.md`) when you next edit them.

## Development environment

- **Read first:** before running commands on the operator's Windows/WSL laptop or on cloud nodes, read [docs/DEV_ENVIRONMENT.md](docs/DEV_ENVIRONMENT.md).
- **What it covers:** traps already paid for: which shell has `aws`, Python and git, quoting through `wsl.exe`, worktrees that WSL git cannot read, and reading cloud timestamps.
- **Add new traps:** when you hit a new environment problem and work around it, add it there in the same symptom / cause / fix form.

## Reporting results

- **Ground truth:** check progress against `muse-resume/pipeline/q_search_results.jsonl` on an up-to-date `origin/main`. Summaries in `docs/` are dated snapshots and go stale.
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

- **Public repository:** never commit credentials, account or instance identifiers, private notification topics or personal details.
- **Branches:** make changes on a branch and open a pull request. Do not push to `main` directly.
