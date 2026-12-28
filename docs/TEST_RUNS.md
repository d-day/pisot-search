# Test runs

A test run does real work on real nodes and counts toward nothing.\
Use one to try a
changed enumerator or verifier, work stealing, the subtask timer, or the dashboard.

It is the `speculative` mode of `cluster/node/run.sh`.\
There is no third mode.

On nodes that take jobs, `cluster/ops/job.py start <id> --t 9` does all of this without touching
`node.env` (`docs/JOBS.md`).

## Rules for agents: on the dashboard, after a proposal

`AGENTS.md` keeps the short version of these rules; this section is the full text.

Drew follows all work on the dashboard. A test he cannot see there is a test he cannot follow, stop or compare.

**The rule: every test or benchmark that the dashboard can show runs where the dashboard shows it.** Only Drew makes exceptions, and he will say why. Do not decide for yourself that a run is too small, too quick or too awkward to count.

### What the dashboard can show

Anything that searches, verifies or cuts over the Pisot search grid: its cells, slices or survivors. Which program does it does not matter: `enum_q`, `worker.py`, a new cut, a certificate search, a prototype in a scratch folder, or a port to another language. That covers:

- **Searches and reruns:** any `enum_q` or `worker.py` run, including a rerun of a few slices to check a fix.
- **Comparisons:** output parity between two builds, and node-count or speed comparisons.
- **Benchmarks and timing:** anything that measures nodes per second, wall time or an ETA.
- **Fleet behaviour:** stealing, splitting, timers, draining and updates.
- **Cuts and certificates:** trying a new cut, exclusion or certificate search across cells.
- **Survivor sets:** any check over a set of survivors. Use the checker run, `test.sh <node> start --survivors <file>` (["Try the checker on known survivors"](#try-the-checker-on-known-survivors)).

Run these as a test run (this page) or a job ([JOBS.md](JOBS.md)), on the PC's own node or on cluster nodes. Do not run them with one-off scripts in a shell.

- **The five dashboard nodes:** `local-pc`, `aws-east1`, `aws-east2`, `aws-west2` and `gcs-cent1`.
- **A tool the harness cannot run yet:** wiring it into the test run comes first, as its own small pull request. Stop, tell Drew what is missing and propose the wiring; do not fall back to a script.
- **Pictures for the repository:** the dashboard is also where the project's screenshots and GIFs come from. Record notable runs into `docs/assets/`, as `checker-run.gif` was.
- **Start every test run with `cluster/ops/test.sh`** (jobs: `cluster/ops/job.py`). Never put a node in test mode yourself, by writing its `test.env` or a systemd drop-in or by running your own driver script. A node in test mode does show on the dashboard, but that route skips the harness's answer check, `report.md` and result copy.
- **Re-read this section before every new test,** also when continuing earlier work. A driver script left over from an earlier run is not a reason to skip the harness.
- **No description, no run:** a node refuses every test job that is on and lacks `--what`, `--learn` and `--series`, whatever it runs.\
  That covers program jobs and watches, and a job that only calls itself `post-...`.\
  The node's own power-on self-test is the one run without a description: a run named `post-...` with no program and no job.\
  The rule reaches a node when it updates its code.
- **Wrap it before you start it:** `--watch-unit PATTERN` follows a program that already runs as a systemd unit.\
  A command typed into a shell is not one, so it cannot be wrapped that way, and no one-off wrapper exists yet.\
  Propose one before running anything by hand: a hand-typed command shows only as `unmanaged activity`, with no words.\
  `job.py start <id> --watch-unit PATTERN --node <node> --what ... --learn ... --series ...` gives a running unit its box.
- **Side doors that are still open:** The scripts in `analysis/root_coordinate_cuts/ops/` run commands on a node over plain SSH.\
  Do not use them for new work.\
  `checks/test_node_work_is_visible.py` lists them.\
  It fails for a new script that uses `ssh`, `scp`, `rsync`, `node_ssh`, `gcloud compute ssh` or `--user-data`.\
  A person typing on a node is outside what it can stop.
- **Grace before power-off:** a node stays up for `PISOT_IDLE_GRACE_MIN` minutes (default 5) after it runs out of work, test or not. `test.sh start` warns when a node's own `node.env` sets a different value, because a run's `--keep` applies only while it runs and the `node.env` value is what the node falls back to.\
  This is a firm commitment ([`cluster/node/README.md`](../cluster/node/README.md), "Running out of work").\
  `--keep` and `PISOT_IDLE_GRACE_MIN` already do this and stay at 5 or more.\
  Past readiness runs set it to 30–40 for that run, because a crashed node's lease lasts 30 minutes ("What was shown about stops and crashes").
- **The tools enforce it:** `stop.sh`, `teardown.sh` and `test.sh <node> end` refuse a node in its grace period.\
  `--skip-grace` overrides that, only at a budget cap or an abandon rule, and the report says so.
- **Collect before off:** copy the node's data in that time: journal, `worker.log`, `post.log`, the run folder and its settings.\
  A job with `--copy-results` copies the run folder with the node's journal and settings ([JOBS.md](JOBS.md)); any other run, and `post.log`, is collected by hand.\
  Never reboot a node to read what a run left behind.
- **Stops and restarts:** stop with `test.sh <node> end`, then `test.sh <node> start` again with the same `--run-id`: the run resumes where it stopped. Repeat for several stops.

### Before you start: propose, then wait

Give Drew one proposal and wait for his go.\
The system picks the node, so he is never asked which one ([below](#the-system-picks-the-node)).\
The proposal has four parts:

1. **Where it will run.** Add `--pick-only` to the job's own command (`job.py start ... --pick-only`).\
   It writes and starts nothing, and prints each node's verdict and one `placement:` line.\
   Quote that line with the node's state, cores and cost per hour. Read it now; do not list from memory.\
   Read node state with `python3 cluster/ops/job.py status` (the orchestrator's feed) and quote its source and age, for example "orchestrator feed, checked 87 s ago".\
   Never take node state from memory, from `docs/FLEET.md`, or from `job.py fleet` in an old ops clone: `status` prints its source and age, and an old checkout may not have it.
2. **Time estimates.** The expected wall time and what the estimate is based on (a measured run, the benchmark history, or a guess, said as such).
3. **Cost and what it shows.** The cost in dollars, which includes powering a machine on if the pick needs it, and what the result can and cannot show.
4. **A recommendation.** Say whether to go and why, from the three parts above. Offer another way to do the test only if it shows something different, not merely because it runs elsewhere.

Drew's go approves that one test, on the pick and at the cost you showed. A larger or longer test needs a new proposal.

If the pick changes before you start, for example because a node went away, say so before running.\
If a run grows past its estimate, say so when you notice. Do not let a five-minute check turn into hours unannounced.

### The system picks the node

Never ask Drew which node.\
The job system already knows which nodes are up, which may be started, and what each costs.

- **Run it with `--wake auto`:** `job.py start <id> ... --wake auto`.\
  A node that is already up, has no other job on it and can take the job is used, and nothing is powered on.\
  A node that is up but busy with another job is skipped.\
  If none is, the cheapest node that fits is started, after one yes about the cost.
- **With no one to ask,** the command prints `not started: no one to ask here` and the command that approves the pick.\
  Run that after Drew's go: `job.py wake <id> --wake auto --yes`.
- **Which nodes fit:** the rules in `docs/JOBS.md`, "Wake nodes": opted in with `WAKE=auto`, not parked, enough disk for `--disk-gb`, within budget.\
  The PC's own node and the orchestrator's machine are never picked.
- **More than one node:** `--wake 2` only when the proposal said so and Drew approved the cost.\
  `auto` is one node.
- **Work tied to one machine:** `--certs`, `--recheck` and `--watch-unit` run where their files or program are, and a follow-up runs where the earlier job ran.\
  Find the machine with `job.py where <earlier job>`: it says which node holds that job's data and whether it is running.\
  Then pass `--same-node-as <earlier job>`, or `--node` for files you staged yourself.\
  That is not a question for Drew.
- **`test.sh` takes a node by name:** it is for the PC's own node and held nodes, where the node is already settled.\
  When no node is named, use `job.py`.
- **`evaluate.py run ... --wake auto`** works the same way.
- **A node Drew names** is used as named. Use `--node` for it.

### What runs locally without a proposal

These run locally without a proposal:

- **Unit tests and repository checks:** `make test` and `make check`. That includes the tests inside `make test` that build `enum_q` and run it for a few seconds.
- **Work that does not run over the grid:** for example a Python script that checks one inequality. A script that applies a cut or a check across cells or survivors does run over the grid, so it is a test run.

### Records

Record benchmarks in the history file (`analysis/bench_history.py`), so later versions have something to be compared with. A test run can also swap in another commit's searcher or verifier.

### Long runs: partial results and an abandon rule

Anything that may run longer than about 10 minutes (600 s) shows partial results while it runs. That lets an agent look at the run and stop one that will not pay off, instead of waiting for the end.

**When building the software:**

- **Emit as you go.** Append one line per finished unit (cell, slice or batch) to the results file and flush it. Never hold results until the whole run finishes.
- **Report progress.** About every 60 s, write one status line: units done and total, elapsed time, an ETA from the rate so far, and the diagnostic counters.
- **First result early.** The first partial result must arrive within about 2% of the expected time. Show it on a small input in the pull request.
- **Keep what was emitted.** Stopping must not lose emitted rows. A run with the same `--run-id` resumes where it stopped.
- **Use the existing route.** Write rows where `test.sh wait` and the dashboard already read them (see the sections below). Do not invent a second log format.

**When running it:**

- **State the abandon rule in the proposal.** For a run expected to take longer than 10 minutes, add to the proposal the checkpoint times (for example at 5% and 25% of the estimate), what you will read, and the condition that means stop.
- **Example conditions:** projected total over 1.5 times the estimate, a rate below a stated floor, the first units all returning the same result, or projected cost over the budget. Drew's go approves the rule with the test.
- **Read the partials at each checkpoint.** Say in one line what you saw: units done, rate, new ETA against the estimate. Do not wait for the end.
- **Stop when the condition is met.** End the run you started (`test.sh <node> end`), keep its partial results, and tell Drew what the rule saw. Do not stop runs you did not start.
- **Any other change needs Drew.** Stopping for a reason outside the approved rule, or continuing past a met condition, is his call. Ask.
- **Partial is not proof.** Rows from an abandoned run count for nothing toward the proof. Do not count unfinished cells as ruled out.

### See how far a running search has got

A search piece normally says nothing until it ends.\
With a progress line switched on, each running `enum_q` reports its speed and place while it works, so a rule such as "stop below 2M nodes per second" can be checked.

It is off by default, and only a test job can ask for it:

```
python3 cluster/ops/job.py start <id> --cells B14.1.5 ... --enum-q ENUM_Q_HEARTBEAT_SEC=60
```

Each running piece then adds a line like this to `worker.log` about every 60 seconds:

```
HEARTBEAT B14.1.5 piece=3f0c9a1be27d4c55 t=14 L=5 elapsed=60.0 nodes=9120332 nps=152005 level=9 E=61,1502,20417,171210,935518,3410022
```

| Field | Meaning |
|---|---|
| `piece` | the piece's id |
| `elapsed` | seconds since it started |
| `nodes` | nodes visited so far |
| `nps` | nodes/s since its last line |
| `level` | the coefficient being tried now |
| `E` | up to 6 first coefficients there |

* **One line is one core.**\
  For the speed of the whole node, add up the latest `nps` of the pieces now running.
* **Pick an interval below the piece timer.**\
  A piece stops about 10 seconds before `--sub-timeout` (120 by default), so with 60 it reports once, and with 200 never.
* **Where to read it:** `worker_excerpt.log` in the job's results carries these lines ([JOBS.md](JOBS.md), "Follow a job and read its results").\
  That copy keeps the last 4 MB, so use 60 or more on long runs.
* **To read it while the job runs,** start the job with `--copy-results --snapshot-min 10` as well.\
  Each snapshot brings a fresh `worker_excerpt.log`.
* **Did it take?**\
  The worker prints `enum_q heartbeat: ...` when it starts, or says that it ignored the value.
* **It is part of the run's settings.**\
  Every node of the run must have the same value, and a stopped run resumes only with the value it began with.
* **An older `--searcher`** does not know the setting and stays silent.
* **The search is the same.**\
  The lines never reach the saved results; `analysis/test_enum_heartbeat.py` compares runs with and without them.

## Say what the test is for

Every test run needs three answers in plain English.\
The dashboard shows them behind the run's
`‹ about` button, and a run without them does not start.

| Option | Answers | Example |
|---|---|---|
| `--what` | What is going on, and why now? | "Seven pieces of the t=12 row are searched with only 16 searches at once instead of 32." |
| `--learn` | What will we know afterwards? | "Whether the second half of the processors really adds speed.<br>If not, smaller machines would do." |
| `--series` | Which larger set of tests is it part of? | "Run 3 of 9 in a comparison of machine settings." or "This test stands alone." |

* **Write about this run,** not about its kind: name the one thing that differs from the run
  before it, and what each outcome would mean.
* **Refused:** a missing answer, sentences over 30 words, names from the code, file names, cell
  codes, jargon such as "survivor" or "ledger", and the `--what` text of another run.\
  The message
  says what to write instead.\
  The rules are in `cluster/run_about.py`.
* **Checked twice:** by `test.sh`, `job.py` and `deploy.sh`, and again by the worker for a run
  started in another way.\
  A run that already began goes on.
* **What it cannot check:** whether the text is true or useful.\
  Read it once as Drew would.
* **Corrections:** `docs/test_notes.json` holds the texts of the self-tests and of runs from before
  this rule.\
  An entry there under a run's id replaces the run's own text.

The commands below leave the three options out to stay short.

## On your own PC

`cluster/ops/test.sh` starts and ends a run on this machine's node (`PROVIDER=local`).\
It
costs nothing and starts no cloud machine.\
In WSL, from `cluster/ops/`:

```
./test.sh local-pc start --t 11 --kind verification --by Drew   # the node must be stopped
./test.sh local-pc wait                                         # progress, until it is complete
./test.sh local-pc end                                          # drain if needed, put the node back
```

* **Settings:** the run's settings come from the cluster file plus the options, in
  `~/.pisot/test.env`.\
  They override `~/.pisot/node.env`, which is not edited, until `end`
  removes them.\
  `start.sh local-pc` before `end` resumes the run.
* **Code:** `start` first updates the node to `PISOT_REF`.\
  It refuses if the code is still too
  old to know test runs, because such code would do the cells as proof work.
* **Alone:** the node uses no S3 queue unless you add `--shared`.
* **Only some cells:** `--cells B13.1.7,B13.1.8` instead of `--t` (or with it) searches just
  those.\
  `B13.1.7` is case B, t=13, δ=1, L=7.\
  The dashboard then shows only these cells.\
  It works the same on a cloud node, and in jobs (`docs/JOBS.md`).
* **Keep `wait` open:** WSL shuts down, and stops the node with it, when nothing in it is open.\
  Nothing is lost; `start.sh local-pc` resumes.
* **Dashboard:** the cluster file needs `PISOT_STATUS_S3_URI` ending in `/status_local_pc.json`.

`end` prints the command that checks the results.

## On a cloud node

The same kind of test can run on a rented machine.

The same script runs a test on a held cloud node (`PISOT_HOLD=1`), from WSL:

```
./test.sh gcs-cent1 start --t 9 --kind smoke --by Drew       # powers it on if it is off
./test.sh gcs-cent1 wait                                     # progress, then copies the results and prints the report
./test.sh gcs-cent1 start --survivors <file> --run-id next   # within --keep minutes: the same node, no boot
./test.sh gcs-cent1 end                                      # drain if needed, power off (not in its grace period)
```

* **Stays on:** after a run the node waits `--keep` minutes (default 20) for the next test.\
  Then it drops the test settings and powers itself off, so its next start is a normal one.
* **Budget:** `--budget` (default $2) is what one run may spend. The node's budget guard stops
  it there.
* **Settings:** they go in `/var/lib/pisot/data/test.env`, on top of `node.env`, which is not
  edited.\
  `--set` adds others, such as `PISOT_TEST_VERIFIER=<commit>` or `PISOT_REF=<branch>`.
* **Refused:** a node doing its normal work, a proof node that would start work as it powers
  on, or a node whose test is still running.
* **Job nodes:** a node with `PISOT_JOBS` takes its work from the job list instead
  (`docs/JOBS.md`), so `test.sh` refuses it.\
  Use `cluster/ops/job.py` there: it starts every kind of run on this page, and `job.py wait` copies the results.
* **Results:** `wait` copies the run's folder to `~/pisot-test-runs/<run id>/`.

## Recheck saved certificates

A recheck run takes a folder of saved certificates and verifies them again with the exact checker
(`analysis/root_coordinate_cuts/recheck.py`).\
It runs no search and no verifier on survivors, and it
counts toward nothing.\
Use it where a result rests on certificate files that live outside git.

```
./test.sh gcs-cent1 start --recheck t14cuts2/out/root --what ... --learn ... --series ... --budget 5
./test.sh gcs-cent1 wait
./test.sh gcs-cent1 end
```

* **`--recheck` or `--certs`:** `--certs DIR` runs the Rust checker on any folder on the node.\
  `--recheck FOLDER` runs the Python checker `certify2.py`, the one the t=14 results came from, on a staged folder, and records its sha256.\
  Pick one; they cannot be combined.
* **Off unless asked:** `--recheck FOLDER` sets `PISOT_TEST_RECHECK`.\
  It cannot be combined with
  `--t`, `--cells`, `--survivors`, `--per-cell`, a swapped searcher or verifier, or `--set PISOT_TEST_RECHECK`.\
  A node in proof mode ignores it.\
  On a node that takes jobs, use `job.py start <id> --recheck FOLDER --node <node>` (`docs/JOBS.md`).
* **Where the files are:** FOLDER is relative to `$DATA/recheck_inputs/` on the node. `test.sh` does not
  copy anything there.\
  Staging is a separate step that you approve and that costs data transfer: see
  `analysis/root_coordinate_cuts/ops/README.md`, "Staging a folder for a recheck run".
* **What it records:** `inputs.txt` (name, size and sha256 of every input file), the sha256 of the
  `certify2.py` that ran (it uses only the standard library, so that covers the arithmetic), the sha256 of
  `recheck.py` (the grouping and the reading of the checker's output), and `groups.jsonl` (one line per
  finished group).\
  The hashes are in `run.json` and `recheck_result.json`.\
  `PISOT_TEST_RECHECK_SHA256=<hash>` (with `--set`) refuses a folder
  whose combined hash differs.
* **Dashboard:** one cell per (case, t, delta, L).\
  Its pieces are the groups of the checker, usually the
  eight masks.\
  The box has its own totals: groups, certificates (with the count of an earlier exact check of
  the same folder, if `recheck_expected.json` has one), failed, claims, and a verdict, plus chips for "exact
  recheck" and the first eight hex digits of the checker's sha256.\
  **A finished cell means its saved
  certificates passed and its claims were covered; it does not mean the search cell has no survivors.**\
  `dead_pisots` and `valid_pisots` stay 0.
* **The verdict:** `recheck_run.py` writes `result` (`passed`, `FAILED` or `stopped`) into `stages.json` when
  it ends, from the same answer as `recheck_result.json`.\
  The page never works it out from counts.\
  A
  passed run stays on the page for about 30 s and a FAILED one until the node powers off, so the lasting
  verdict is in `report.md`.\
  `stopped` is rarely seen, because a stopped run is taken off the page.
* **A failed cell is never shown as done:** a cell with a failed group gets no result row, and is drawn red
  (`failed_cells` in `stages.json`).\
  `report.md` and `recheck_result.json` say what failed, and `check_test_run.py` reports a problem unless
  the recheck passed.
* **Progress:** `worker.log` gets a line every 60 s with groups done, certificates checked and an estimate of the
  time left (from input bytes, so it is rough).
* **Stop and resume:** `test.sh <node> end`, then `start` again with the same `--run-id`.\
  A group that was
  running is checked again.\
  A finished group is skipped only if the sha256 of each of its files and the
  checker are unchanged.\
  After restaging a folder use a new run id: the same id can say "job done earlier".
* **A failed certificate is an answer, not a crash:** the run exits 0 and `report.md` says it did not pass.\
  A refusal (bad folder, no files, claims without certificate files, hash mismatch) exits 1, which `run.sh`
  treats like any worker crash.\
  If a worker process dies (out of memory, say), nothing is recorded for the
  groups it held, and the restart redoes them.\
  A folder in which no certificate was checked does not pass.
* **Report:** certificates, claims, groups, closed and open windows, the two hashes, and the verdict of the
  checker.\
  If `analysis/root_coordinate_cuts/certs/recheck_expected.json` has counts for the folder, they must
  match.\
  For a folder with no earlier exact answer the report says so and does not claim a match.
* **What a pass shows:** that the saved files re-verify with that checker.\
  It does not review the checker
  or the mathematics, and `check_test_run.py` does not compare a recheck run with the ledger.

## Report

Every test run ends with `report.md` in its folder (`analysis/test_run_report.py`): what
ran, whether the answers are right, how fast it went and what it cost.\
`test.sh wait`
prints it.

* **Answers:** a search run against the committed ledger, a checker run against the answers
  known before.
* **Speed:** compared with the latest run of the same work in `benchmarks/history.jsonl`, on
  the cells both finished.
* **Cost:** the node's spend from the start of the run, while it worked.

## On any other node

Set these in `node.env` while the node is stopped, then start it:

```
PISOT_MODE=speculative
PISOT_SPECULATIVE_RUN_ID=t10-steal-1
PISOT_TEST_KIND=smoke
PISOT_TEST_BY=Drew
PISOT_TEST_ABOUT=<printed by python3 cluster/run_about.py --what ... --learn ... --series ...>
PISOT_T_MIN=10
PISOT_T_MAX=10
PISOT_SUB_TIMEOUT=2
```

Nodes with the same run id share the cells, claim them and steal from each other as in the
real search.\
They need the same `PISOT_S3_QUEUE`, or the same `PISOT_TEST_QUEUE`.

`PISOT_TEST_KIND` (`smoke`, `benchmark`, `verification`, `eta`) and `PISOT_TEST_BY` only
label the run on the dashboard.

Runs with different ids are separate, so several can go at once on different nodes, also
on the same t.\
A node works on one run at a time.

To run again from zero, use a new run id.\
The same id resumes.

| Line | Good for |
|---|---|
| t=9 | the fastest full line; use a 1-2 s timer to see splits |
| t=10 | uneven cells, so stealing and splitting happen |
| t=11 | harder verifier work |

`docs/SMOKE_TESTS.md` has the measured cost of each.

## Watch a program the harness did not start

Sometimes a node is running something nobody started through the harness, such as a Lean build.\
A watch-only run puts it on the dashboard as a test box, so it can be followed, and it touches nothing.\
It starts, signals and stops nothing: it only reads.

```
./test.sh oci-big-1 start --watch-unit 'p1kit-runner@*.service' --watch-log /var/lib/p1kit/work/build.log \
  --what ... --learn ... --series ...
./test.sh oci-big-1 wait     # until the program has ended; copies the folder and prints the report
./test.sh oci-big-1 end      # stop watching early; the program is not touched
```

* **How the program is found:** by the name of its systemd unit, for example `p1kit-runner@*.service`.\
  Never by a process number, so a program that restarts under a new instance name is still the same watch.\
  A pattern that could match the node's own `pisot*` units is refused.
* **What the box shows:** time running, CPU, memory, disk, and progress when `--watch-log` names a log that prints `[done/total]`.\
  The CPU, memory and disk are the unit's own counters from its cgroup.\
  The estimate of time left appears only after at least 10 minutes and 3 steps at a steady pace.
* **What it does not know:** whether the program succeeded.\
  When the unit ends, the result is systemd's own `Result` and exit status if it still has them.\
  Otherwise the box says "result unknown".
* **How it ends:** the program has no matching unit running for 2 minutes (`--set PISOT_TEST_FOREIGN_GAP=SECONDS`), so a pause between steps does not end it.\
  If nothing matching ever starts within 30 minutes (`PISOT_TEST_FOREIGN_WAIT`), the watch ends as "never started".\
  Then the node goes back to its own settings and stays on.
* **Power and money:** the watch never powers the node off, and adds no budget cap of its own.\
  The node's own cap and settings stand.\
  The idle-poweroff backstop counts `foreign_watch.py` as work, so a watched node is not powered off for being idle.
* **Where the cost goes:** the node's cost is labelled with the watch's test run from the moment it starts.\
  Cost before the watch began is not attributed to it.
* **After a natural end:** do not run `test.sh ... end`.\
  The node has already returned to its own settings, and `end` with no run set up powers a cloud node off.
* **Cloud nodes only.**\
  On a node that takes jobs (`PISOT_JOBS`), use `job.py start <id> --watch-unit PATTERN --node <node>` (`docs/JOBS.md`).\
  It cannot be combined with `--t`, `--cells`, `--survivors`, `--certs`, `--recheck`, `--workers` or `--shared`.
* **Counts toward nothing:** the report says what the machine counted, and nothing about whether the program's answer is right.
* **Tests:** `cluster/node/test_foreign_watch.py` (the watcher, with a fake systemctl), `cluster/node/test_run.sh` section 3h (how `run.sh` starts and ends it), `cluster/ops/test_ops.sh` (the `test.sh` options), and `analysis/test_test_run_report.py` (the report).

## Power-on self-test (POST)

A proof node tests itself when it powers on, before it does any search work.\
`PISOT_POST` in
`node.env` picks the test; the default is `fast`.\
`off` skips it, which is also the default for a
node started for a test run.

| `PISOT_POST` | Covers |
|---|---|
| `fast` | t=8-9, the cells the search covers |
| `long` | t=8-10, every cell, the excluded ones too |

* `PISOT_POST_T_MAX` (8 to 11) stops either one at another line.
* It is a test run on that node alone, so it shows on the dashboard as a "Fast self-test" or
  "Long self-test" with its own row and box.
* When it finishes, `check_test_run.py` compares its answers with the committed ledger.\
  In
  excluded cells, which mostly have no ledger row, a FOUND survivor fails the test.
* **Pass:** the node goes on to its normal work.\
  The test runs once per boot and code version.
* **Fail:** the node does no search work, sends `self-test failed` and powers off after the
  grace period.\
  The evidence stays in `$DATA/speculative/post-.../`, with the check in `check.txt`.
* A held node (`PISOT_HOLD=1`) runs the test too, and stays up whatever the result.

## Try another searcher or verifier

A test run can use the searcher (`enum_q.c`) or the verifier (`pisot_solver.py`) from any
commit, for example an old one to measure progress or a new one from a branch:

```
PISOT_TEST_SEARCHER=<full commit sha, branch or tag>
PISOT_TEST_VERIFIER=<full commit sha, branch or tag>
```

* `cluster/node/test_code.sh` copies the code into the run's folder and swaps the file there.\
  The node's own code is not touched, and proof runs ignore both settings.
* The dashboard box shows the date and commit of what was swapped.
* The rest is today's code: how work is cut into pieces, the filters after the searcher, and
  the checks.\
  So this measures the swapped part, not the whole old program.
* A swapped searcher is built without the profiling step, which costs it a little speed.

## Try the checker on known survivors

A checker run skips the search and gives saved survivors straight to the verifier:

```
PISOT_MODE=speculative
PISOT_SPECULATIVE_RUN_ID=check-1
PISOT_TEST_SURVIVORS=analysis/survivor_budgets/recert_results_2026-12-22.jsonl
PISOT_TEST_VERIFIER=<commit, to try another verifier>
PISOT_T_MIN=1
PISOT_T_MAX=0
```

* That file has 1,167 survivors in 14 cells of t=11-13, with the answers known so far.
* `analysis/survivor_budgets/easy_sample_2026-12-26.jsonl` has easy ones: 2,472 that the search's own
  check settled as EMPTY, up to 100 random per cell, from 35 cells of t=12-13.\
  Each line has `cell_total`, the easy survivors in its cell, so a time per cell can be scaled up.\
  `make_easy_sample.py` in that folder rebuilds it, and `--check` says whether it still matches.
* `PISOT_TEST_PER_CELL=4` takes only the first four of each cell.
* `PISOT_TEST_WALK_CAP_A` and `PISOT_TEST_WALK_CAP_B` change the short walk's cap for that
  case; 0 skips the walk, so LLL goes first.\
  The proof's own caps are not changed.
* `PISOT_TEST_MAX_NODES` sets the LLL budget (default 20,000,000 nodes) and
  `PISOT_TEST_LATE_CAP` the long walk's cap (default 200,000), for that test run only.
* With `test.sh`: `--survivors <file>`, `--per-cell 4`, `--set PISOT_TEST_WALK_CAP_B=0`.
* It runs on one node, whatever `PISOT_TEST_SHARED` says.\
  A stopped run resumes with the same id.
* `PISOT_TEST_BB=c` runs LLL's search loop in C (`bb_walk.c`) instead of Python, and
  `PISOT_TEST_BB_THREADS=8` gives each survivor that many threads.\
  Keep workers times threads
  at or under the core count.\
  One thread repeats the Python loop exactly, and a finished walk on
  several threads visits the same nodes.\
  The leaf checks stay in Python.
* `PISOT_TEST_WALK=fast` runs Astra's walk in `analysis/astra/verify_fast.py` instead of `verify.py`.
  * **Same answers:** it uses whole numbers instead of fractions, and each determinant reuses the parent prefix's work.
  * **Tests:** `analysis/test_astra_walk_fast.py` compares the two.
  * **Counters:** each survivor's line then has `walk`: calls, fallbacks to `verify.py`, prefixes and seconds.
  * **Not approved for proof work:** two independent reviews found it equal to `verify.py` for ordinary inputs, with conditions; see [ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md) for the input contract, evidence and what must happen first.
  * **Not the proof setting:** proof work has its own, `PISOT_ASTRA_WALK`, which a test run never gets.
* `PISOT_TEST_WALK_TRACE=1` adds `walk_trace` to each survivor's line, with either walk.
  * **Entries:** one per walk call, short walk first.
  * **Contents:** the cap, the return values, `complete`, the number of candidates and `candidates_sha256`, or the exception.
  * **Order counts:** the hash is over the candidate list in order.
  * **Compare:** `analysis/astra/compare_walk_runs.py <run> <run>` exits 0 only when nothing differs.
* `PISOT_TEST_FIRST_HIT=1` stops LLL at a survivor's first Pisot solution, for hunting runs.\
  The answer is still FOUND or not; the list of solutions may be incomplete.
* `PISOT_TEST_PROFILE=1` profiles the short and long walk with `cProfile` and writes `profile/`
  (`report.txt`, `total.pstats`, one `.pstats` per cell).\
  The seconds are inflated, so read the shares; the run is slower and its timings do not count as a benchmark.
* The box shows how many survivors each stage settled: short walk, LLL, long walk. "Over budget"
  counts those that used up the LLL budget.\
  A verifier without these stages shows one, "Check".
* The grid shows only cells that have survivors.\
  The others are drawn faint, not excluded.
* A result that differs from the known answer shows as "Disagree", and as `LOOK:` in
  `worker.log`.\
  The run goes on.

`survivors.jsonl` in the run's folder has the answer and the seconds per stage of every
survivor; `stages.json` has the totals.\
To run it without a node:

```
python3 muse-resume/pipeline/check_run.py --test-run check-1 --run-dir <folder>/check-1 \
    --survivors analysis/survivor_budgets/recert_results_2026-12-22.jsonl --per-cell 4
```

### The whole population, in parts

`analysis/survivor_stats/data/survivors.csv.gz` has every survivor of the certified lines: 510,855 rows.\
A checker run can read it directly and take only some of its rows.\
Without the settings below a run checks every row of its file, as before.

* **File:** `--survivors analysis/survivor_stats/data/survivors.csv.gz`.\
  The ending `.csv.gz` selects the reader; any other file is read as JSON lines.
* **Easy or hard:** `--set PISOT_TEST_SURVIVORS_TIER=easy` takes the 509,688 rows the search's own check settled (tier 0).\
  `hard` takes the other 1,167, which are the survivors of `recert_results_2026-12-22.jsonl`.\
  A `.jsonl` file has no tiers, so the setting is refused with one.
* **One part:** `--set PISOT_TEST_SURVIVORS_PART=1/4` takes rows 1, 5, 9 and so on, in file order.\
  Rows are counted after the easy or hard choice, and before `--t` and `--per-cell`.\
  The four easy parts have 127,422 rows each, share none, and together are all easy rows.

### Known-answer controls

A run over survivors only ever answers EMPTY, so it cannot show that a walk keeps a real Pisot polynomial.\
`analysis/survivor_budgets/walk_controls_2026-12-27.jsonl` has 202 rows made from real ones.

* **Rows:** 200 small planted polynomials, the degree-16 one of trace −1, and the degree-38 one of trace −2.
* **Own trace:** a line's `k` means trace −`k`, in place of the search's −2.\
  Any survivor file may use it, and `compare_walk_runs.py` counts it as part of the key.
* **Expected answers:** FOUND for 201 of them.\
  The degree-38 row has no expected answer: its walk stops at the cap, so it is only compared.
* **Time:** the degree-38 row's long walk takes about a quarter of an hour with `verify.py`.\
  `--set PISOT_TEST_LATE_CAP=30000` keeps a long walk in the comparison and cuts that to about 2 minutes.
* **Checked by:** `compare_walk_runs.py` fails when a line contradicts its expected answer on either side.\
  A control that should be FOUND but is not, or a known-EMPTY row that is FOUND, stops the comparison.\
  A known-EMPTY row that stays undecided does not.
* **Alarms:** the dashboard shows its "reported a valid Pisot" banner for this run, and phone alerts say "test run: valid Pisot".\
  Both are expected here.
* **Rebuild:** `make_walk_controls.py` in that folder makes the file, and `--check` says whether it still matches.

### Check that nothing was left out

`compare_walk_runs.py` compares two runs, and `--manifest` gives it the list of rows both must have.

```
python3 analysis/survivor_budgets/make_walk_manifests.py --out <folder>
python3 analysis/astra/compare_walk_runs.py <reference run folder> <fast run folder> --manifest <folder>/easy_1of4.jsonl
```

* **Independent:** the script reads the `.csv.gz` itself, not through the reader the run uses.
* **Checked first:** it writes nothing unless the parts are disjoint, are exactly the easy rows, and add up to the population with the hard ones.
* **Not committed:** each easy list is about 15 MB and always comes out the same, so make them when needed.

### First checker run

All 1,167 survivors on one `c4-highcpu-32` node, with the verifier on main on December 22.\
Every one
came back EMPTY, and the 1,062 with a known answer got it again.\
The 105 that ran out of LLL budget
before are settled too, as in Fable's `candidates_hard_2026-12-22.jsonl`.

| Same 1,167 survivors | Earlier checks (recorded) | Checker run |
|---|---|---|
| Seconds, all cores | 14,070 | 5,437 |
| The 105 hard ones | 6,970, none settled | 561, all settled |
| Wall time | | 2 min 53 s |

The short walk settled all 128 case A survivors, and only 4 of the 1,039 case B ones.\
In case B it used
3,506 s, 65% of the run.

A second run on the same machine type took 4 min 21 s and 8,236 s, with the same answers.\
Compare
seconds only within one run.

![The checker run's box on the dashboard, 8 times real speed](assets/checker-run.gif)

### Without the short walk in case B

Two runs back to back on one node: the caps above, then no short walk in case B
(`PISOT_TEST_WALK_CAP_B=0`).\
Both settled all 1,167 EMPTY with no disagreement.\
LLL also settled
the 4 case B survivors the walk used to settle.

| Same node, same session | Caps as in recertify.py | No walk in case B |
|---|---|---|
| Seconds, all cores | 8,243 | 2,720 |
| Wall time | 4 min 21 s | 1 min 55 s |

The proof's caps are unchanged; changing them is a separate decision.

## Check a folder of certificates

A certificate-check run gives a folder of root-coordinate certificates
(`analysis/root_coordinate_cuts`, PR #184) to the Rust checker in `rust/certcheck-fast`, built
on the node from the run's commit:

```
./test.sh local-pc start --certs ~/t14port/portsample/chk87 --what ... --learn ... --series ...
./test.sh gcs-cent1 start --certs /home/<user>/t14run/t14cuts2/out/root --set PISOT_TEST_CERTCHECK_MODE=both ...
```

* **The folder** is on the node's own disk: an absolute path or `~/...`.\
  The certificates are
  not in the repository; the full set is still on the nodes that made them.
* **The folder must be readable by the node's service user.**\
  The run is not started by you but by the service user `pisot`, which cannot enter your home folder (`/home/<user>` is mode 750).\
  A folder there is refused, and the message says which folder the service user may not enter.\
  Stage it first, as a user with `sudo`, before `test.sh start`:

  ```
  sudo mkdir -p /var/lib/pisot/data/certs-t15
  sudo cp -al /home/<user>/t14run/t14cuts2/out/root_t15/. /var/lib/pisot/data/certs-t15/
  ./test.sh <cluster> start --certs /var/lib/pisot/data/certs-t15 ...
  ```

  `cp -al` makes hard links, so it copies no data; it needs both folders on the same disk (else use `cp -a`).\
  The checker reads one flat folder, so copy the files of each folder into it, not the folders.
* **The checker** is built by `rust/build.sh` the first time: it installs Rust (pinned) and
  builds GMP, about 1 GB under `<data>/rust` and a few minutes.\
  Later runs reuse the build.
* **The build tools** `m4`, `gcc`, `make` and `curl` must be on the node before the run.\
  Install them once as a user with `sudo`: `sudo apt-get install -y m4 gcc make curl`.\
  The service user has no `sudo` on the cloud nodes, so the build cannot add them.\
  A failed build names the missing programs in the run's log.\
  `cluster/node/bootstrap.sh` installs `gcc`, `m4`, `make` and `curl` on newly deployed nodes; older nodes may still need `make` installed once.
* **A refused run is tried again by the service.**\
  The run exits when it refuses a folder or fails to build, and systemd starts it again until it gives up ("start request repeated too quickly").\
  Fix the cause, then reset it: `sudo systemctl reset-failed pisot-node; sudo systemctl start pisot-node`.
* **`PISOT_TEST_CERTCHECK_MODE`:** `fast` (default) is the fast checker, which hands every record it
  cannot decide to the exact one; `exact` turns the fast path off (the exact verdicts alone), for
  speed comparisons; `both` runs both on every record and counts disagreements, a parity check at the
  exact checker's speed.
* **Cells:** the checker works one group (t, case, L, mask) at a time.\
  A group belongs to the
  cell (case, t, delta, L): `root_t14_A0_L7_m0_...` is cell `A14.0.7`, `leaf_t12_B1_L4_...` is
  `B12.1.4`.\
  A cell turns green when all its groups are checked, or red if one of them failed.\
  Cells with no certificates are drawn faint, not excluded.
* **Dashboard:** the run's box shows groups and megabytes done, certificates checked and failed,
  claims and uncovered claims, the least negative bound so far and the verdict.\
  Failed and
  uncovered counts turn red.
* **Progress:** one line per finished group in `groups.jsonl`, and in `worker.log` a line about
  every minute with groups, cells and megabytes done and an ETA from the megabytes so far.\
  A
  group is reported when it is finished, so one very large group shows nothing until its end.
* **Stops:** a stopped run resumes with the groups it had not finished; the least negative bound
  of the finished groups is carried on, so the final one is the same as in one go.
* **Answers:** `report.md` says how many certificates and claims passed, the least negative
  proved bound, the checker's verdict and, with `both`, the disagreements.\
  A failed group shows
  as `LOOK:` in `worker.log`; the checker's own report is `certcheck.out`.
* **Not a proof run:** like every test run it counts toward nothing, and the certificates are
  still unreviewed (see `rust/certcheck-fast/README.md`).

## Benchmark history

`benchmarks/history.jsonl` has one line per benchmark: versions, processor, wall time, and the
search nodes and seconds of every cell.\
Add a run after collecting its folder:

```
python3 analysis/bench_history.py add --run-dir <run folder> --machine c4-highcpu-32
python3 analysis/bench_history.py show
python3 analysis/bench_history.py show --base <run> --other <run>
```

The last form compares only cells both runs finished, so a run stopped early still counts.\
Compare nodes across machines; compare seconds only on the same machine type.

First entries, both on one `c4-highcpu-32` node, every cell of t=8 including excluded ones:

| t=8, 104 cells | Day-1 searcher (`70ded57`) | December 22 (`b529d4f`) | Ratio |
|---|---|---|---|
| Search nodes | 1,802,668,729 | 643,076 | 2,803x |
| Seconds, all cores | 2,194 | 52 | 42x |

Most of the 52 s is starting the searcher 6,236 times.\
The day-1 run was stopped with 8 of 120
cells of t=9 finished.

### Why a cell took as long as it did

A cell's wall time is the longest chain of its pieces that had to run one after another, not the core count.\
`analysis/piece_chain.py` reads the shadow ledgers that `job.py wait` copies to `~/pisot-test-runs/<job>/<node>/`.

```
python3 analysis/piece_chain.py phases ~/pisot-test-runs/<job> B,12,1,4
python3 analysis/piece_chain.py replay ~/pisot-test-runs/<job>/<node> B,12,1,4 32
```

* **`phases`:** core-seconds spent searching, checking survivors, waiting for the dispatch thread and committing, busy processes per 30 s, the pieces that ended the run, and how long stopped pieces held their children.
* **`replay`:** the longest chain of dependent pieces from a plain worker's ledger, and a model of the cell with children published at search stop and with the check cut into jobs.
* **A model, not a measurement:** the pieces and their seconds stay fixed, and only when work becomes available changes.
* **Plain worker only:** `replay` needs `split_at_cursor` events, which piece-queue ledgers do not have.
* **Tests:** `python3 -m unittest analysis.test_piece_chain -v`.

## What keeps it apart from the proof

| | Proof | Test run |
|---|---|---|
| Results, checkpoints, events, `job_done` | `$DATA/` | `$DATA/speculative/<run id>/` |
| Queue | `PISOT_S3_QUEUE` | `<PISOT_S3_QUEUE>/test-runs/<run id>` |
| Event egress | `shadow/<shard>/` | `shadow/test-<run id>-<shard>/` |
| Status feed | the usual fields | a separate `test_run` block |

`worker.py --test-run` refuses any results file, checkpoint folder or queue that is not named
after the run.\
Without `--test-run` it refuses a test queue, whose done markers would make
the proof skip cells.

## What the dashboard shows

A `TEST 1` row under the normal one, for each t of the run.\
A second run at the same time is
`TEST 2`, in its own color.

Each run also has a Testing Checkpoints box, with what kind of test it is, its rows again,
the cells it is working on and its own event counts.\
Point at `‹ about` left of
the kind (or tap it) to read what is going on, what we will learn and what larger set of tests it
belongs to.\
The text opens left of the page, or below the button in a narrow window.\
Production
Checkpoints and the counts under the heatmap are proof work only.

A program run (`docs/JOBS.md`) has a Program run box instead:

* **Boxes:** steps done, the step now, the time and a status.\
  The time box gives "about N s left" from the average of the steps done, and nothing once the step now has run longer than that average.
* **Grid:** the whole t row (L=2 to 15) like any test run, with only its own cells lit, and a count of cells done.
* **Left out:** node action marks, the peak band, survivor marks, event counts and the frozen mark (🧊).\
  They belong to a search.\
  A program run has long steps and no count that moves inside one, so an unchanged count says nothing about it.
* **Shared progress:** a program whose steps work on all its cells together, as the `fin` suite does, names those cells in `stages.json` as `shared_cells`.\
  The grid lights them as before, and the task list shows one row for them, not one identical bar each.

A row is drawn by the same code, so colors, exclusions,
undecided spots and % work the same way.

* The cells come from the list the worker wrote to `run.json`.\
  Excluded cells are the ones the
  run really leaves out.
* A cell has the color of the node working on it, and turns green when any node finishes it.
* Normal rows and proof totals do not change.\
  Speed, cost and active cells include the test,
  because the node really is busy.
* The row goes away 30 s after the last cell finishes, or as soon as no node is working on
  the run (failed, stopped, offline).

### The shared visuals

This section says what every test run shows on the dashboard, and when a run may leave a mark out.\
It exists so that a new kind of run looks like the others, and so that a mark is left out for a reason, not by habit.

Every run shows these, whatever it tests:

* **A row for each t:** its own cells on the grid, in its color with its `TEST` tag, drawn by the same code as the proof's rows.
* **A row percentage:** finished cells plus the fraction done of each cell still running, as a share of the cells in the row, by the same rule as the proof's rows.\
  It stays under 100% until every cell is finished, and shows at least 1% while any cell runs, so a row that is all under way does not read 0%.
* **A box:** what kind of test it is, what it is for (`‹ about`), who started it and when it began.
* **Cell colors:** active in the color of the node working on it, done in green, failed in red, and faint where the run has no cell.
* **Nothing counted as proof:** its totals stay out of the proof's.

Some marks depend on how the work is run.\
Each one has a rule.

* **Node action marks (the "work pills"):** the small marks beside a t row that show what each node is doing, such as a claim, a steal or a split.\
  Every row has one mark for each node on the dashboard (a node whose provider box is switched off leaves its mark out), always in the same order.\
  A mark is lit only for a node that is working for that row's own run, so a run on one node lights one mark and the others stand dimmed.\
  A tick box, "only working nodes' marks", draws just the lit ones.\
  A program job (`docs/JOBS.md`) runs on one node by definition, so it shows none.
* **Event counts:** the counts of those events under the box.\
  They follow the action marks: no marks, no counts.\
  A box lists only the actions its run can emit, so a zero means "none happened", never "none can".\
  A search run lists all of them, except `steal` unless it works from a shared queue.\
  A survivor check lists claim, complete and recertify.\
  A certificate check and a recheck list claim and complete.\
  A count that is not zero is always shown.\
  A new kind of run says its list in `RUN_ACTIONS` in `docs/dashboard.html`; `analysis/test_dashboard_actions.py` checks it against the run's emit sites.
* **Progress of a cell:** its bar, its percentage and its `n/m` count.\
  A run shows one only for a cell whose progress it measures.\
  Work that covers all the cells at once, such as an exact re-check of a whole folder, has one progress: it is drawn once, as one row in the task list.\
  The cells stay lit on the grid.\
  A program says so by listing those cells as `shared_cells` in `stages.json`.\
  The same bar repeated on every cell counts as a bar the run does not measure, and must not be drawn.
* **Survivor and pisot marks:** shown only by a run that searches or checks survivors.
* **Frozen mark (🧊):** shown only for a task whose count moves inside a step, so that an unchanged count means stuck.\
  A program run has long steps and no such count, so it shows none; its box has the step timer instead.\
  A certificate check and a recheck show none either: they report a group only when it ends, so one large group looks the same as a stuck one.\
  Whether a certificate check is alive is told by the feed's dot and by the line about every minute in its `worker.log`.
* **Time left:** an estimate is shown only while it can be believed.\
  A run that has no estimate says nothing, for example once the step now has run longer than the average of the steps done.\
  A figure that is already wrong is worse than none.

A kind of run may leave out another shared mark only if this section says so, with the reason.\
A new omission changes this section, so say so in the pull request.

The rules are one table in the page, `RUN_MARKS` in `docs/dashboard.html`, with a line for each kind of run (the `work` it writes into `run.json`).\
A new kind of run adds its line there.\
`python3 analysis/test_dashboard_marks.py` fails until it has one, because a kind with no line would be drawn as a search.\
A run whose `work` is not in the table, such as a search run or a power-on self-test, is drawn as a search.\
A run can also say it itself: a program that writes `stages.json` adds `shows`, true or false for each of `action_marks`, `event_key`, `frozen_mark`, `peak_band`, `survivor_marks` and `counts_steps`.\
It overrides the table for that run, and the page ignores any other key.\
Only kinds whose `stages.json` the watcher passes on can say it: a checker run, a certificate check, a recheck and a program.

Where the page does not follow these rules yet:

* **Wording in a program run's cell detail:** the line under the grid counts `subtasks`, where the task list says `steps`.

### The kinds of run

This table lists every kind of run, how it is started and which marks the dashboard draws for it.\
It is here so that you can see at a glance which kinds differ, and so that a new kind has a row to add.\
The marks are the ones in "The shared visuals" above; the page takes them from `RUN_MARKS`, and a run can also say them itself (`shows`).

| Kind | Started with | `work` in `run.json` | Node marks | Event counts | Frozen mark | Survivor marks |
|---|---|---|---|---|---|---|
| Search test run (smoke, benchmark, verification, ETA sample) | `test.sh ... start --t ...`, `job.py start ... --alone` | none | yes | yes | yes | yes |
| Checker run on known survivors | `test.sh ... --survivors`, `job.py start ... --survivors` | `survivors` | yes | yes | yes | yes |
| Certificate check | `test.sh ... --certs`, `job.py start ... --certs` | `certs` | yes | yes | no | yes |
| Recheck of saved certificates | `test.sh ... --recheck`, `job.py start ... --recheck` | `recheck` | yes | yes | no | yes |
| Power-on self-test (POST) | the node itself, at power-on (`PISOT_POST`) | none | yes | yes | yes | yes |
| Program run (gate, bench, parity, fin) | `job.py start ... --program ... --code ...` | `program` | no | no | no | no |
| Watched program (started outside the harness) | `test.sh ... --watch-unit ...`, `job.py start ... --watch-unit ...` | `foreign` | no | no | no | no |

* **Node marks:** the marks for the nodes, beside each row of the grid.
* **Event counts:** the claim, steal and split counts under the run's box.
* **Frozen mark:** 🧊 on a task whose count has not moved.
* **Survivor marks:** the survivor and pisot marks on a task row.
* **A kind with no `work`** is drawn as a search.\
  A new kind should write its own `work`, so that it gets its own row here and in `RUN_MARKS`.
* **`job.py` starts every kind.**\
  `test.sh` has no `--program`.

### The local PC

The local node is drawn as `LOCAL`, in violet, with its own card, sparkline and event marker.

* Its card, the `LOC` column, always stands and is dimmed while the PC is idle.\
  Its pill,
  sparkline and marker appear only while a run is going on it.\
  When the run is stopped, or 30 s
  after it finishes, the rest of the page looks as if the PC did not exist.
* A test run on it alone has its row, `TEST` tag and box in the same violet.
* Its speed counts in Combined Speed.\
  It is left out of Bench & ETA, which projects the rented
  machines.

## Check the results

This confirms that a test run's answers are right.

```
python3 analysis/check_test_run.py --run-dir <node 1 folder> --run-dir <node 2 folder> \
    --feed <status feed json>
```

It checks that every cell was done, that the answers match the committed ledger, and that the
feed showed the same thing.\
A survivor the ledger left undecided counts as settled if a later
recheck in `certificates/recert_results.jsonl` settled it.\
To compare a changed enumerator with an earlier run, pass that
run's results as `--ledger` with `--strict`.

## What was shown about stops and crashes

Five readiness runs (`ready-2` to `ready-6`) put three nodes on one shared t=12 test job and broke them on purpose.\
The script that drove them is removed.\
The reports are in `~/pisot-test-runs/ready-N/report.md` on the laptop (WSL).

The plan: preempt one node at 10 minutes and bring it back 5 minutes later, and crash another at 20.\
Then give the first node a clean stop at 30 and resume it 2 minutes later, with a 30-minute lease.

| Run | Done | Takeover |
|---|---|---|
| `ready-2` | 17 of 26 | 5 of 5, 27.7 min |
| `ready-3` | 17 of 26 | 4 of 4, 27.4 min |
| `ready-4` | 18 of 26 | 4 of 4, 27.1 min |
| `ready-5` | 11 of 26 | 5 of 5, 28.9 min |
| `ready-6` | 12 of 26 | 5 of 5, 27.9 min |

- **Done:** cells with a result, of the 26 in the job.
- **Takeover:** the cells the crashed node held, claimed again by another node, and how long after the crash the last one was.

- **Preemption:** each drained in 0.2 to 26.1 s with 0.0 core-seconds lost, and was working again after 6.5 to 8.1 minutes.
- **Clean stop:** four runs recorded a drain of 0.3 to 1.9 s with 0.0 core-seconds lost, and the node worked again after 4.5 to 4.6 minutes.\
  `ready-5` has no drain figures (it worked again after 3.6 minutes).
- **Duplicates:** no cell was finished by more than one node.
- **Why all five say FAILED:** 8 to 15 of the 26 cells had no result when each run ended.\
  No report lists a wrong answer, or a cell lost after the crash.\
  The reports do not record why the runs ended with cells unfinished.
- **Answers:** only `ready-5` (11 cells) and `ready-6` (12 cells) compared their finished cells with the ledger; the first three say "0 compared".

What to keep from the attempts:

- **The lease trap:** a node out of work powers off after the grace (`PISOT_IDLE_GRACE_MIN`, default 5 minutes), but a crashed node's cells stay locked for the lease, up to 30 minutes.\
  Survivors can be off before those cells are free, so the readiness runs set the grace to 30 to 40 minutes.
- **The same trap for jobs from the job list:** `cluster/jobs.py` gives every search job, proof ones too, `PISOT_HELD_WAIT_SEC=60`, so the worker leaves after a minute.\
  Found by reading the code on 2026-12-27, not run end to end.\
  Stranded cells stay undone; none is counted as done.
- **The fix, off by default:** `PISOT_JOBS_STAY_FOR_HELD_MIN` keeps such a node up while held cells may free up (`docs/JOBS.md`, "Held cells").
- **A crash test must hold cells:** `t=10` finished in 2.5 minutes on three nodes, before the crash, so the takeover was never tested.
- **A crash on purpose:** a job can now kill its worker once and fail one cell (`docs/JOBS.md`, "Fault settings"); a fault that never happens ends the run with status `2`.
- **Size the work from a measurement,** not the ledger: ledger core-hours ran about four times too high on current code.
- **AWS spot:** a cloud power-off takes about 6 minutes to confirm, and starting a node right after a stop fails with `IncorrectSpotRequestState`, so `node_start` retries (`SPOT_RETRY_SEC`).
- **Not shown:** a crash that loses recent writes (the crash was a disk sync, then power off), that 30 minutes is a good lease, or any speed.
- **The code:** the last `main` commit with the script is `13d4228`.\
  A driver built on `job.py` is unmerged on the branch `origin/readiness-update`.

## Open decisions

These two need Drew's choice before anyone builds them.

1. **Case B's short walk in the proof checker.** Without it, the checker run above took a third
   of the seconds, with the same answers. Changing `ASTRA_CAP_B` in `recertify.py` changes the
   proof path, so it needs Drew and a review by Fable.
2. **`test.sh` and the job list.** Both keep a node on between runs and can run the checker
   (`docs/JOBS.md`). Decide whether test runs become jobs, or the two stay apart as now.
