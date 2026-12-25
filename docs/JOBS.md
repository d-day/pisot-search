# Jobs

With `PISOT_JOBS` set, a node simply pulls the highest-priority job from a shared S3 list, runs it, and moves to the next.\
Whether work counts toward the proof belongs to the job, not the node; this mode is off by default (without `PISOT_JOBS`, nodes use `PISOT_MODE` and `PISOT_T_MIN`/`PISOT_T_MAX`).

## Terms

These short names appear in the job commands and lifecycle tables below.

| Term | Meaning |
| :--- | :--- |
| Proof job | Job created with `--proof` and a proof `--queue`; uses production caps/code and updates the proof ledger. |
| Test job | Default job type (no `--proof`); writes to isolated `<bucket>/queue/test-runs/<id>` and never touches proof data. |
| Program job | Test job (`--program` + `--code`) that checks out a git commit on one node and runs an arbitrary script (e.g. Rust suites). |
| Wake (`--wake`) | One-shot opt-in command that powers on eligible stopped cloud nodes (`WAKE=auto`) to run a queued job. |

## Quick commands

Run `cluster/ops/job.py` from your laptop to list, start, stop, and inspect jobs.\
New test jobs require plain-English `--what`, `--learn`, and `--series` flags for the dashboard ([`docs/TEST_RUNS.md`](TEST_RUNS.md), omitted below for brevity).

```bash
python3 cluster/ops/job.py list
python3 cluster/ops/job.py start bench-1 --t 9 --kind benchmark --by Drew --alone
python3 cluster/ops/job.py start redo-1 --cells B13.1.7 B13.1.8 --kind verification --by Drew
python3 cluster/ops/job.py start t14 --t 14 --proof --queue s3://<bucket>/queue/t14
python3 cluster/ops/job.py start bench-1 --priority 5    # interrupts lower-priority jobs
python3 cluster/ops/job.py stop bench-1                  # saves place
python3 cluster/ops/job.py start bench-1                 # resumes from saved place
```

### Options reference

Settings are fixed once a job is created (use a new ID to change work scope; priority, nodes, notes, and description can still change).

| Flag | Scope | Behaviour |
| :--- | :--- | :--- |
| `--proof --queue URI` | Proof | Marks job as proof work and names its queue; without `--proof`, job is always a test. |
| `--alone` | Any | Restricts job to one node (for benchmarks); otherwise nodes share cells. |
| `--cells C1 C2 ...` | Search | Limits work to named cells (`CASE T.DELTA.L`, e.g. `B13.1.7`; place flags after job ID). Capped cells stay skipped; in proof jobs, other cells stay untouched and already-done cells are not reopened. |
| `--node <name>` | Any | Restricts job to named node(s) (repeatable). |
| `--disk-gb N` | Any | Estimated added disk usage in GB (advisory warning only; see "Disk size"). |
| `--budget N` | Test only | Per-node spend limit up to `$30` (see "Budget of a job"). |
| `--workers N` | Test only | Overrides core count on the node. |
| `--searcher`, `--verifier`, `--enum-q` | Test only | Swaps searcher/verifier commit or `ENUM_Q_*` switches ([`docs/TEST_RUNS.md`](TEST_RUNS.md)). For cut evaluation on reference cells, use [`docs/EVALUATE.md`](EVALUATE.md). |
| `--survivors <file>` | Test only | Runs verifier on known survivors without searching (all rows if `--t` omitted). |
| `--certs`, `--recheck`, `--watch-unit` | Test only | Checks certificates or watches an external service on one `--node` (see below). |
| `--set PISOT_TEST_...=VAL` | Test only | Passes an allowed test setting (table below). |
| `--copy-results` | Search / survivors | Uploads run folder to S3 on stop/finish. |
| `--program` + `--code` | Program job | Runs a repo script from a commit on one node (see "Program jobs"). |
| `--wake N` | Any except watch | Starts up to `N` eligible stopped nodes (default starts no machine; warns if no node reported recently). |

## Follow a job and read its results

These commands read the S3 job list and uploaded results even after the node powers off.

```bash
python3 cluster/ops/job.py wait recheck-1        # prints changes (~1/min), fetches results & report
python3 cluster/ops/job.py results recheck-1     # copies whatever nodes uploaded so far
```

| Aspect | Behaviour |
| :--- | :--- |
| `wait` exit status | `0` only if finished with no failed checks (rechecks/cert checks require an explicit pass verdict; missing verdict = `1`). |
| Upload path & local copy | Nodes upload to `<bucket>/queue/test-runs/<id>/results/<node>/`; `wait`/`results` copy to `~/pisot-test-runs/<id>/<node>/` (or `$TEST_RUNS_DIR`) and print `report.md`. |
| What uploads & when | Everything except code, builds, checkpoints, and packages on stop/end and before done. Always on for `--certs`, `--recheck`, `--watch-unit`, and `--program`; opt-in via `--copy-results` for searches/survivors. |
| Upload failures | Never block job completion; `list`/`wait` warn and files stay on the node. |

## Certificates and watches

These job types mirror `test.sh --certs`, `--recheck`, and `--watch-unit` on job-list nodes ([`docs/TEST_RUNS.md`](TEST_RUNS.md)).

```bash
python3 cluster/ops/job.py start recheck-1 --recheck t14cuts2/out/root --node aws-west2 --budget 2 --what ...
python3 cluster/ops/job.py start certs-1 --certs /var/lib/pisot/data/certs-t15 --node aws-west2 --what ...
python3 cluster/ops/job.py start watch-1 --watch-unit 'p1kit-runner@*.service' --node oci-big-1 --what ...
```

| Rule | Detail |
| :--- | :--- |
| Single `--node` | Required exactly once (files or external unit live on that machine); staging files stays a separate step. |
| Always a test | No queue, cells, or swapped code; never counts toward proof. |
| Node version | Update nodes first; older nodes refuse and report unreadable jobs in `list`. |
| Watch poweroff & `--wake` | Node stays on while the watched unit runs (even after `job.py stop`) until unit ends or node budget cap hits, so only watch finite programs; `--wake` is refused for watches. |

## Allowed `--set` test settings

Any setting outside this table is rejected so jobs cannot alter test storage paths (meanings in [`docs/TEST_RUNS.md`](TEST_RUNS.md)).

| Setting | Job type | Value |
| :--- | :--- | :--- |
| `PISOT_TEST_CERTCHECK_MODE` | `--certs` | `fast`, `exact`, or `both` |
| `PISOT_TEST_RECHECK_SHA256` | `--recheck` | Expected folder SHA-256 |
| `PISOT_TEST_FOREIGN_GAP` | `--watch-unit` | Missing-program seconds that end the watch |
| `PISOT_TEST_FOREIGN_WAIT` | `--watch-unit` | Seconds to wait for program start |
| `PISOT_TEST_LEASE_TTL` | Searches | Lease timeout in seconds |
| `PISOT_TEST_AWS_LIB` | Searches | `1` = pinned `boto3`; `0` = `aws` CLI |
| `PISOT_TEST_BB` | `--survivors` | `python` or `c` |
| `PISOT_TEST_BB_THREADS` | `--survivors` | Threads per survivor |
| `PISOT_TEST_FIRST_HIT` | `--survivors` | `0` or `1` |
| `PISOT_TEST_MAX_NODES` | `--survivors` | LLL node budget |
| `PISOT_TEST_LATE_CAP` | `--survivors` | Long-walk cap |
| `PISOT_TEST_WALK_CAP_A` | `--survivors` | Short-walk cap in case `A` |
| `PISOT_TEST_WALK_CAP_B` | `--survivors` | Short-walk cap in case `B` |

## Budget of a job

`--budget` sets a per-node spending limit (max `$30`, test jobs only) below the node's own cap.

| Rule | Behaviour |
| :--- | :--- |
| Accounting | Node runtime × `PISOT_HOURLY_USD` × `1.35` (budget-guard estimate, not billed); zero-price nodes (`local-pc`) are unrestricted. |
| Scope | Per node (3 nodes sharing a `$2` job can spend `$6` total). |
| At limit | Checkpoints active searches, leaves job alone (`list` shows reason), and picks next job. |
| Renewal | Node restart does not reset spend; `start <id>` (after stop) or `start <id> --retry` renews budget (and allows changing `--budget`). |

## Wake nodes

`--wake N` or `job.py wake` runs once on your laptop, displays each eligible node and price, and asks before starting (unless `--yes`).\
Nodes power themselves off after their idle grace period; nothing runs in the background.

```bash
python3 cluster/ops/job.py start bench-1 --t 9 ... --wake 2       # queue + start up to 2 nodes
python3 cluster/ops/job.py wake bench-1 --dry-run                 # preview what would start
python3 cluster/ops/evaluate.py run cut-7 ... --wake 1
```

| Eligibility & safety rule | Requirement (anything unreadable = no) |
| :--- | :--- |
| Opt-in | Cluster file has `WAKE=auto` (`local-pc` never woken). |
| Park status | Self-parked (`out of work`, `idle`, `job done`) is OK; human park, budget cap, crash loop, or failed self-test blocks wake (`start.sh` clears markers). |
| Idle poweroff | Last job-list report confirms node powers off when idle (held or never-reported nodes skipped; start once with `start.sh`). |
| Node budget | Feed readable, `< 95%` used, and cap set to `<= $30`. |
| Fleet & count caps | Max `2` nodes per command (`1` for `--alone`, counting already-up/starting nodes), cheapest first; warns past `$160` and refuses past `$200` (modelled deploy-since total + starting budgets, AWS limit). |
| Caveats | Post-report `node.env` edits or `stay_up` keep a node up until its cap; powering-off nodes still count as up (rerun `wake`); every wake pays for a self-test (unmeasured cost); parked markers are read only by watchdogs, not AWS. |

## Program jobs

Program jobs run a `.py` or `.sh` script from a git commit on one node and sync `{out}` to S3 (for example `rust/certsearch/suite.py`; see [`rust/certsearch/README.md`](../rust/certsearch/README.md)).

```bash
python3 cluster/ops/job.py start roots-1 --code runs/roots-1 --workdir analysis/t14 \
    --program "gen/drive.py data/windows.json {out}/root {workers}" \
    --pip numpy==2.5.5 scipy==1.18.1 --what ... --learn ... --series ...
aws s3 sync s3://<bucket>/queue/test-runs/roots-1/out ./roots-1
```

| Aspect | Behaviour |
| :--- | :--- |
| Prerequisites & git pinning | Update nodes first. Push code to an unmerged `runs/<id>` branch (never force-push); first start pins the commit in `program.json`. |
| Command & packages | `--program` path relative to `--workdir`; placeholders `{out}`, `{workers}`, `{pylib}`, `{code}`. `--pip` requires exact `name==version` pins (dependencies too); default has `mpmath`/`sympy`. |
| Output sync | `aws s3 sync` to `<bucket>/queue/test-runs/<id>/out/` every 5 min and on end (plus `program.log`, `program.json`; `job.py show <id>` prints URL). Never deletes in S3; write atomically via temp+rename; stops syncing past 100,000 files. |
| Stop, resume & preemption | `job.py stop` sends `SIGTERM` (3 min wait), kills process group, syncs. `job.py start` resumes with `PISOT_RESUME=1`; `job.py release` lets another node pull S3 `{out}` and continue (program must skip done work). Spot/shutdown gives 30 s + remaining `systemd` 75 s; write partials early. |
| Failures, trust & budget | Non-zero exit retries up to 3× then `GIVEN UP` (missing script fails immediately). Cloud keys/tokens stripped from env, but runs as node user (security rests on repo push access; always a test). Budget cap waits up to 5 min for sync before poweroff. |
| Cost & dashboard | Logged as `test:<id>`; shows `--what`/`--learn`/`--series` in `about`. Programs can populate grid/box (like `suite.py`) by writing `run.json` (`"work": "program"`, `cells`), `ckpt/split_*.json`, `results.jsonl`, and `stages.json` into the parent run folder. |

## Disk size

Jobs can declare `--disk-gb N` (added GB for output, checkpoints, scratch — excluding OS/code) to warn before overflowing a node's disk.\
Size nodes at deploy time from largest planned `--disk-gb` + system + headroom ([`docs/FLEET.md`](FLEET.md), "Disk sizes"); enlarging a cloud disk needs Drew's approval.

| Mechanism | Detail |
| :--- | :--- |
| Start warning | Compares `--disk-gb N` + 20% headroom against each eligible reporting node's free space and names tight or older non-reporting nodes (advisory only; does not refuse yet). |
| Growth tracking | Nodes report total/free GB (5 GB steps) and peak per-job growth (`jobs_disk_growth.json`, polled every 10 s; includes concurrent writes); `job.py list` prints e.g. `disk: about 400 GB, grew 310 GB on aws-east1`. |
| Future work | Refusing undersized nodes and `--wake` filtering wait until estimates are validated against observed growth. |

## Node loop and exit handling

Nodes run this loop while powered on (if S3 is unreachable, an active job continues; `PISOT_HOLD=1` blocks all work; non-x86-64 nodes skip proof jobs per [`docs/ORACLE.md`](ORACLE.md)):

1. **Boot:** self-update and run power-on self-test.
2. **Select:** poll job list every 30 s; pick highest priority, then oldest.
3. **Preempt/switch:** if current job stops or a higher-priority job appears, drain cleanly and switch (equal priority waits).
4. **Update check:** between jobs, check `update.sh` at most every 10 minutes.
5. **Idle:** enter grace period and notify, then power off (new jobs claimed immediately during grace).

| Job exit condition | Node action |
| :--- | :--- |
| All cells done | Marks job done. |
| Remaining cells leased elsewhere | Takes other jobs; returns when cells free up. |
| Hand-started copy found (exit `77`) | Starts nothing; not a crash; retries after 1 min. |
| 3 consecutive crashes | Marks `GIVEN UP` (`start <id> --retry` clears). |
| Settings rejected | Leaves job alone. |
| Job budget spent on node | Leaves job alone (`start <id> --retry` renews). |
| Node budget cap hit | Powers off. |

## Isolation, setup, and implementation

Test jobs write cells to `<bucket>/queue/test-runs/<id>` and disk state to `$DATA/speculative/<id>/`; proof jobs must use certified caps, production code, and zero `ENUM_Q_*` switches, enforced in `cluster/jobs.py` (`check`), on the node, and in `worker.py`.

### Enabling a node

1. **Configure URI:** add `PISOT_JOBS=s3://<bucket>/queue/jobs` to `node.env` and `echo 's3://<bucket>/queue/jobs' > ~/.config/pisot/jobs_uri` on the laptop.
2. **Verify IAM permissions:** node needs `get`/`put`/`delete`/`list` on `queue/jobs/*`, `queue/test-runs/*`, and target proof queues (`queue/*` covers all).
3. **Restart service:** `PISOT_MODE`, `PISOT_T_MIN`/`MAX`, `PISOT_CAPS_MODE`, and `PISOT_TEST_*` are ignored while `PISOT_JOBS` is set (remove `PISOT_JOBS` and restart to revert).

| Code / limit | Detail |
| :--- | :--- |
| Implementation | `cluster/jobs.py` (schema & S3 list), `cluster/node/job_loop.py` (invokes `run.sh` per job), `cluster/ops/job.py` (CLI); tests: `python3 -m unittest cluster.node.test_jobs -v`. |
| Known limits | Job budget is per-node (no whole-job cap); dashboard has no job-list view; `--alone` jobs keep progress on one disk (`release` restarts from zero except program jobs); finished jobs stay hidden without `--all`; swapping all node code still uses `test.sh --set PISOT_REF=<branch>` on a held node. |

## Path to jobs-only operation

Four sequential PRs/steps remain before removing legacy `PISOT_MODE` and `test.env` controls (preserving all proof-isolation checks):

1. **Enable `PISOT_JOBS` on all nodes:** set while stopped and verify S3 access (check `gcs-cent1` first: `docs/fleet.json` says no S3 access while `docs/T14_T15_MULTINODE_PLAN.md` says it took jobs).
2. **Migrate remaining ops scripts:** move `cluster/ops/readiness.py` off `test.sh --shared`, and migrate `deploy.sh`, `oci_burst.sh`, and `release.sh` off `PISOT_HOLD`.
3. **Make `test.sh` a thin wrapper around `job.py`:** keep existing commands working.
4. **Retire legacy controls:** remove `test.env`, `PISOT_MODE`, and manual `PISOT_HOLD` (a held node becomes an idle node with `PISOT_POWEROFF_WHEN_IDLE=0`).
