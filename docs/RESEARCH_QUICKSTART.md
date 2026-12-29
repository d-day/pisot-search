# Researcher quickstart

This page helps an incoming mathematical researcher or AI agent inspect the codebase and run computational tasks on the cluster.\
It points to the live entry points and the exact job commands, so you do not have to read the full operational history first.

Every grid test, benchmark, or sweep runs through `cluster/ops/job.py` or `cluster/ops/evaluate.py` after a proposal to Drew (`docs/TEST_RUNS.md`).\
Local unit tests and single-inequality checks need no proposal.

## Where the mathematics lives

These are the live files for the search, its cuts, and its verifiers.\
Dated summaries in `docs/` can lag behind the ledger, so read the files below as ground truth.

| Area | Path | Role |
|---|---|---|
| Search engine | `muse-resume/pipeline/enum_q.c` | C derivative-chain search |
| Search driver | `muse-resume/pipeline/q_search.py` | Split queue and filters |
| Worker and caps | `muse-resume/pipeline/worker.py` | Caps tables and queue loop |
| Survivor solver | `muse-resume/pipeline/pisot_solver.py` | Exact walk and LLL |
| Astra verifiers | `analysis/astra/` | Exact checks and witness gates |
| Root caps | `analysis/root_caps/` | Exact `A_1` root-bound caps |
| Root-coord cuts | `analysis/root_coordinate_cuts/` | Python certificate search |
| Rust tools | `rust/certsearch/` | Fast certificate sweep |

* **Live proof frontier:** `muse-resume/pipeline/q_search_results.jsonl`, `muse-resume/pipeline/ledger/`, `docs/certified_rows.json`, and `docs/exclusion_library.json`.
* **Active cuts and review status:** [`CUTS_AND_EXCLUSIONS.md`](CUTS_AND_EXCLUSIONS.md) and [`FABLE_REVIEW.md`](FABLE_REVIEW.md).
* **Live machines and budgets:** [`FLEET.md`](FLEET.md) (generated from `docs/fleet.json`).
* **Git, test and cloud-node traps:** [`DEV_ENVIRONMENT.md`](DEV_ENVIRONMENT.md).

## Fast local checks (no proposal needed)

Run these locally in WSL before proposing any cluster run.\
They confirm that a new cut or checker loses no known polynomial.

```bash
# Build enum_q and run self-tests
bash cluster/build_linux.sh

# Trace -1 parity gate (420/420 exact parity; recovers P_1)
python3 muse-resume/pipeline/bench_trace1.py

# Exact verifier self-test
python3 muse-resume/pipeline/pisot_solver.py --self-test

# Exact certificate and root-cap checks
python3 analysis/astra/verify.py
python3 analysis/root_caps/check_caps.py witnesses

# Full repo unit tests and checks
make test
make check
```

## Choose the right cluster command

Pick the job kind that matches your experiment.\
Every test job stays quarantined from the proof queue (`docs/JOBS.md`).

| Goal | Command | Nodes |
|---|---|---|
| Test an `enum_q.c` cut | `evaluate.py run` | Shared |
| Search specific cells | `job.py start --cells` | Shared or `--alone` |
| Run a custom script | `job.py start --program` | One node |
| Fan out many items | `job.py start --items` | Many nodes |
| Re-test survivors | `job.py start --survivors` | One node |
| Check certificates | `job.py start --certs` or `--recheck` | One node |

### 1. Test a candidate cut in `enum_q.c`

Commit your change on a branch and push it, then run the reference cells against the committed ledger (`docs/EVALUATE.md`).

```bash
python3 cluster/ops/evaluate.py run cut-exp-1 --searcher <commit-sha> \
    --enum-q ENUM_Q_MY_CUT=1 \
    --what "Testing a tighter coefficient bound on six known rows to measure node reduction." \
    --learn "Whether the new bound lowers searched nodes while keeping identical answers." \
    --series "This test stands alone as a first check of the new bound."
python3 cluster/ops/job.py wait cut-exp-1
python3 cluster/ops/evaluate.py report cut-exp-1 --ledger s3://<bucket>/cost
```

* **For `B1` or larger cells:** use `job.py start <id> --cells B11.1.5,B12.1.6 --searcher <commit-sha> --copy-results ...` because `analysis/reference_cells.json` covers small `t=11` cells.

### 2. Run a custom Python or Rust script on one node

Push your script to a throwaway `runs/<id>` branch (never merged) and run a program job (`docs/JOBS.md`, "Program jobs").

```bash
git push origin HEAD:runs/exp-1
python3 cluster/ops/job.py start exp-1 --code runs/exp-1 --workdir analysis/my_exp \
    --program "drive.py {out} {workers}" --pip numpy==2.5.5 scipy==1.18.1 \
    --budget 2 \
    --what "Running a new certificate search script across one row to measure exclusion coverage." \
    --learn "How many remaining windows the new inequality closes and how long each takes." \
    --series "This test stands alone as an initial single-node run."
python3 cluster/ops/job.py wait exp-1
```

* **Placeholders:** `{out}` is the synced output folder, `{workers}` is the core count, `{pylib}` is the installed `--pip` folder, and `{code}` is the commit root.
* **Resuming:** write finished pieces under temporary names and rename atomically into `{out}`; check `PISOT_RESUME=1` on restart.
* **Exit codes:** `0` marks the job done; `3` (check failed) and `4` (incomplete) upload output and stop retries immediately.

### 3. Fan out a sweep across multiple nodes (work-list job)

Put one JSON object per line in an `items.jsonl` file inside the commit: `{"id": "case-0001", "payload": {...}}` (`docs/WORK_LIST_JOBS.md`).

```bash
SHA=$(git rev-parse HEAD)
python3 cluster/ops/job.py start sweep-exp-1 --code "$SHA" --workdir analysis/my_exp \
    --program "run_item.py {item} {item_out} {workers}" --items items.jsonl --lease-min 15 \
    --budget 3 \
    --what "Splitting a new exclusion sweep into independent items shared across active cloud machines." \
    --learn "Which cases close cleanly under the new inequality and how fast they finish." \
    --series "This test stands alone as a multi-node sweep."
```

* **Full commit SHA required:** `--code` must be 40 hex digits for `--items` jobs so every node runs the same code.
* **Item contract:** exit `0` and write `{item_out}/result.json` with `"complete": true`; keep payloads under 4096 bytes and item counts at or under 2000.
* **Use all cores:** each node runs one item at a time, so use `{workers}` inside your item script.

## Passing the `--what`, `--learn`, and `--series` check

Every test job is checked by `cluster/run_about.py` so the dashboard shows plain English.\
A run fails immediately if any rule below is violated.

* **Lengths:** `what` and `learn` must be 60 to 420 characters; `series` must be 30 to 320 characters.
* **Sentences:** single line, start with a capital letter or digit, end with `.`, `?`, or `!`, at most 30 words per sentence.
* **No code tokens:** no underscores, no `--flags`, no filenames (`.py`, `.c`, `.json`), no commit hashes, no cell codes (`B13 d1`, `L=7`), and no symbols like `` ` ``, `$`, `{`, `}`.
* **Banned jargon words:** `survivor`, `enum`, `enumerator`, `enumerate`, `subtask`, `lll`, `ledger`, `shard`, `cursor`, `delta`, `cap`, `nps`, `drain`, `verifier`, `timer`, `regression`, `e2e`, `config`, `param`, `repro`.
* **Unique `what`:** cannot duplicate another run's `--what` text.

Check your wording locally before submitting:

```bash
python3 cluster/run_about.py --what "..." --learn "..." --series "..."
```

## Common pitfalls to avoid

These details have surprised agents on their first cluster run.

* **`--dry-run` with `--wake` still writes the job.**\
  Test your command with `--dry-run` alone first; add `--wake` only after Drew approves the proposal.
* **Never hand-edit `node.env` or write `test.env` yourself.**\
  Always queue work through `job.py` or `evaluate.py` so reports, answer checks, and dashboard cards work.
* **Check live fleet state before proposing.**\
  Read `python3 cluster/ops/job.py status` and `docs/FLEET.md` rather than relying on older handoff notes.
* **The queue answers fast: look after a minute, not after a quarter of an hour.**\
  A job whose node is up should show as running within 30 to 60 seconds, and a node that has to be powered on should be up within about a minute.\
  If a job still says `waiting` after 2 minutes, something is wrong, so stop waiting and find out why.
  * **Read the last lines of the start command first.**\
    `not started: no one to ask here` means nothing was started.\
    Run the command it prints, for example `job.py wake <id> --wake auto --yes`.
  * **Then run `job.py show <id>`.**\
    `waiting` with no node named means no node has taken the job.
  * **Do not leave a watcher polling every minute for half an hour.**\
    Check the start once after a minute, then wait for the result.
* **Do not count `BUDGET_EXCEEDED` or partial runs as exclusions.**\
  Unfinished work is undecided until an exact checker verifies complete coverage.
