# AGENTS.md

## What this project is

This is a pure mathematics project to search for Pisot polynomials of negative trace. It contains no known cryptography or cybersecurity applications. The LLL is just used to verify if a found root is Pisot or not.

In detail: while verifying candidates, `muse-resume/pipeline/pisot_solver.py` uses LLL basis reduction to shrink the integer search box. The Pisot property itself is checked from the polynomial's roots.

Start with [README.md](README.md) for the problem, what is proven and what is open. Code is in `muse-resume/pipeline/`, cluster scripts in `cluster/`, tests in `analysis/` and `cluster/control/`.

## Development environment

Before running commands on the operator's Windows/WSL laptop or on cloud nodes, read [docs/DEV_ENVIRONMENT.md](docs/DEV_ENVIRONMENT.md). It lists traps already paid for: which shell has `aws`, Python and git, quoting through `wsl.exe`, worktrees that WSL git cannot read, and reading cloud timestamps. When you hit a new environment problem and work around it, add it there in the same symptom / cause / fix form.

## Reporting results

- Check progress against `muse-resume/pipeline/q_search_results.jsonl` on an up-to-date `origin/main`. Summaries in `docs/` are dated snapshots and go stale.
- A survivor marked `BUDGET_EXCEEDED` is undecided. Do not count it as ruled out.
- Keep proven, computer-assisted, and exploratory claims distinct, as the README does.

## Protecting results

- Never delete `q_search_checkpoint/` unless asked. It can hold hours of paid compute.
- Never run `git reset --hard` on a worker. The results file is tracked in git, so completed rows would be lost. Check out the specific files you need instead.
- Do not hand-edit the results file. Merge rows with the pipeline's tools.

## Cloud machines

- Before launching or restarting anything, show the available resources and their current costs, and let the user choose where to deploy.
- On a worker, stop `run_job.sh` before `worker.py`, or the machine powers itself off.
- New nodes run the generic agent in `cluster/node/` and are managed with the scripts in `cluster/ops/` (deploy, start, stop, update, teardown). A node stops by draining (exit 75) and updates only when that loses no work. Real cluster files (`cluster/ops/clusters/*.env`) are gitignored.
- The operating procedures are in [docs/CONTROL_SUMMARY.md](docs/CONTROL_SUMMARY.md).

## Git

- This repository is public. Never commit credentials, account or instance identifiers, or private notification topics.
- Make changes on a branch and open a pull request. Do not push to `main` directly.
