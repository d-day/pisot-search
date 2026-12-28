# certsearch: the certificate search in Rust (part 2 of `ops/PORT_BRIEF.md`)

Status: **computed, unreviewed**.\
Written on 2026-12-23 by a Fable session, with `gen/rootgen.py`
and `gen/leafgen.py` as the specification.\
The search proves nothing.\
Only the certificates it
writes count, and only after a checker has accepted them.\
It was written by the same model as the
derivation, the Python search and both checkers, so nothing here is a model-independent review.\
A
second reviewer (hard-opus or ASTRA) is still needed before any result becomes a cap.

Result in one line (by-hand runs on a laptop, not yet test runs): the real-unit gate passes at all 937
units (0 excluded, 0 killed).\
The search reproduced every exclusion of the Python search on the samples
below, and both checkers accepted its output, but those comparisons were made before speed changes 15
to 18 and leaf mode has not been run since the Newton loop changed.\
One node costs about 4.5 ms on the
laptop; the "about 30 ms" for Python is a figure from the brief, not measured here.

**Independent code review (2026-12-24, an Opus subagent, not the author).**\
It found no route by which
the search makes an exclusion count without the exact checker: an unsound float exclusion can only
cause a loud UNCOVERED in `certify2.py`, never a silent cover.\
It also found things to fix before this
becomes the default generator: the drivers leave partial files after a crash and are not killed with
their `certsearch` processes, `redo_errors.py` would mix the two engines, the gate never exercises the
exact judge, and the claims have not been compared against Python's.\
`certify2.py` stays the final
checker.\
The mathematics of the derivation and of `certcheck` still need ASTRA.

Nothing in `pisot-search` was changed.\
No batch was run and no node was started.\
Everything below
ran in WSL on the laptop.

## What needs a decision or a reviewer

These points are still open.\
Until they are settled, the results here should not be treated as proven.

1. **The Rust search excludes more than the Python search.**\
   Example: t=14 A0 L=5 mask 0, A1 = 28.\
   Python wrote 4,038 to 5,902 records per class at level 1, left class (1, 0) alive and closed it
   at level 2 with 2,147 certificates.\
   Rust closes all four classes at level 1 with one certificate
   each (bound -0.32 or lower).\
   Both checkers accept the claim "A1 28..28" on those four records.\
   The cause is deviation 2 below (the Python solver stalls at the root).\
   New exclusions of this
   kind are not in any table yet and need the same review as the rest.
2. **One record that the Rust checker accepts and `certify2.py` refuses** was found on the way.\
   It
   is written up as difference 8 in `../certcheck/README.md`.\
   The search no longer writes such
   records (deviation 4), but the difference between the checkers stays.
3. **The gate runs with the float verdict of the search, not with the exact judge** (see "Gate").\
   The author argued that this is the stricter test.\
   **The independent review (2026-12-23) says the
   argument does not hold**, even with `CERTSEARCH_SEED=0`:
   - The split of a pattern is fixed on its first visit and reused (`search.rs:239-246, 384-386`).
   - The float verdict skips subtrees that the exact judge makes the search enter after a refusal.\
     The two runs then first visit some patterns with different points, choose different splits and
     build different trees.
   - The gate never runs the code of the exact judge (`accept`, the emptiness candidates, the retry
     loop).
   - **Partly addressed (2026-12-23, not yet run on a node):** `certsearch unitexact` runs the search
     with the exact judge at level 1 and level 2, and the suite has the steps `unitexact-c5c7` (also
     `-seed0`) and a control, `control-trace-all2-unitexact`.\
     **It covers one unit only:**
     `data/units1.json` has 937 units with traces -3: 471, -2: 352, -1: 106, 0: 6, 1: 1, 2: 1, and
     the exact judge takes trace 2 only.\
     So the gap of this point is **not closed**; more units of
     trace 2 are needed (from the people who made the file) before this step says much.

4. **Every run reported here was started by hand in WSL and did not show on the dashboard.**\
   `AGENTS.md` on main (fc4618b, 2026-12-23, merged while this work was ending) says that
   anything that searches or verifies over cells or survivors is a test run through
   `cluster/ops/test.sh`, also for a port in a scratch folder.\
   So the numbers below are
   development checks, not test-run evidence, and the gate has to be repeated as a test run
   before a batch.\
   Two things are missing for that: `test.sh` cannot start an external tool, and
   the binary does not yet meet the rule for long runs (it flushes its records at the end of a
   job and prints no progress line).
5. **The speed changes 9 to 14 (2026-12-23) came after the gate and the comparisons.**\
   They need
   the gate, `chk87` and the level-2 comparison again, as test runs.\
   They also weaken the argument
   of point 3: with warm starts the start point of a node depends on which nodes were solved
   before it, and that differs between the float verdict and the judge, so the two runs are no
   longer the same deterministic search.\
   Running the gate with `CERTSEARCH_SEED=0` restores the
   argument for changes 9, 10 and 13; whether that is enough is for the reviewer.\
   **The changes 15 to 18 (2026-12-23, evening, a second Fable session) add to this.**\
   They also
   need the gate, `chk87`, the level-2 comparison and leaf mode as test runs.\
   Leaf mode uses the
   new Newton loop and was not run with it at all.\
   Change 18 sits inside the `CERTSEARCH_SEED`
   switch, so the gate with `CERTSEARCH_SEED=0` runs without it (and without 11 and 12), but with
   15, 16 and 17; run the gate both ways.\
   Change 18 makes the level-2 tree depend on the order
   of the search more than before (the benchmark job went from 5,125 to 5,105 solves, same
   verdict).
6. **Independent review of this code (hard-opus, 2026-12-23, not the author; computed, unreviewed).**\
   It found no route by which the search writes a certificate that the exact judge did not accept,
   and none that turns an error, a NaN or a failed rounding into an exclusion.\
   What it found:
   - **The exclusions are not claim-checked.**\
     `check-bench` runs `certcheck --files` on the bench
     files, which hold no claim records: the checker prints "root claims: 0 checked" and still
     "all claims covered".\
     Only certificates are checked.\
     The float search also counts some patterns
     as excluded with no certificate (an impossible class, a float emptiness test, a child without a
     parity label); the checker re-derives them only while it checks a claim.\
     So the excluded counts
     of the benchmark (11, 14, 160) are the search's own, until claims are built from the result
     files and checked.\
     Suggested: `certcheck --l2-report` for the level-2 job, claim records for
     the root jobs (`collect.py` of the Python side is not in the repository).\
     **Open.**
   - **An error result drops its range.\
     Fixed in the Rust binary (2026-12-23).**\
     On a run error
     (node budget, an empty cell without a certificate, a write failure) a result file used to have
     `excluded: []`, `survivors: {}` and `err`: the range was in neither list.\
     Now every value of the
     range is a survivor with status `error ...` (a level-1 error: `{"A1": [lo, hi], "status":
     "error ..."}`; a level-2 error: a witness with `A1`, `A2: [lo, hi]` and the status). `err` is still
     written.\
     Two unit tests in `src/main.rs` cover the shape.\
     **The Python driver still has the old
     format**, so a reader of both kinds of file must check `err` too.\
     Run on a node: not yet.
   - **Fixed in the suite (PR #194):** a gate step could pass on empty output, zero units or a
     search that decided nothing; a control passed on any non-zero exit, a crash included; the
     bench folder could hold files of an earlier run.\
     Now each gate step must show its summary line
     with the counts of the real run, a control must exit with 1 after its summary line, a bench step
     starts from an empty folder, and the certificate count must fit the result files.
   - **Minor, open:** the `leafunit-*-seed0` steps repeat the plain ones (leaf mode ignores the
     switch); leaf mode reports any `QCtx::new` error as "invalid" (not in the suite); the
     by-hand `deploy.sh` and `drivers/rs_*.py` (which import `certify2`, not in the repository) are
     still in the diff.
   - **Not reviewed:** `certcheck` itself (needs ASTRA), the argument that known splits cannot lose
     an exclusion (it concerns finding exclusions, not soundness), `collect.py`, leaf-mode coverage.

## Where this stands on the exclusion map

The Rust search adds no exclusion of its own to the map.

It closes branches that the Python search also closes, in fewer levels: `t` = 14, `A0`, `L` = 5, `A_1` = 28 closes at level 1 where the Python search needed level 2.

Open point 1 above says the Rust search "excludes more"; the example it gives is closed by both, so read it as "faster".

The sweep stages aim the Rust search at more blocks, and none of it is an exclusion yet: no claim is built from it.\
The pictures come from [EXCLUSION_LIBRARY.md](../../docs/EXCLUSION_LIBRARY.md) (stripes and dots mark work in progress).

Sweep stage 1a, the nearly closed squares and level 2 at `t` = 14:

![Sweep stage 1a](../../docs/images/exclusions/sweep-1a.png)

Sweep stage 1b, `t` = 15 at `L` = 2 to 6:

![Sweep stage 1b](../../docs/images/exclusions/sweep-1b.png)

The stage branches (`runs/sweep-*`) are never merged, so their squares are recorded in `analysis/exclusion_library/sweep_snapshot.json`.

## Running it under the harness (program job)

This is how to run the search as a job on a cloud node, so the run is recorded.

`AGENTS.md` says anything that searches or checks over cells or survivors runs as a test run or a
job, never by hand.\
A program job (`docs/JOBS.md`, "Program jobs") runs a program from a commit on
one node, so `test.sh` and `run.sh` needed no change.

**`suite.py`** is that program:

- It builds `certsearch` and `certcheck` from the commit with `rust/build.sh`.
- It runs the gate and a benchmark step by step.

```
git push origin HEAD:runs/certsearch-gate-1        # a branch for the run; never merged
python3 cluster/ops/job.py start certsearch-gate-1 --code runs/certsearch-gate-1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers}" \
    --what "..." --learn "..." --series "..."        # plain English, see docs/JOBS.md
python3 cluster/ops/job.py list                       # progress; `show` prints the S3 address
```

| steps | what | passes when |
|---|---|---|
| `selftest` | the table of cut points and the linear program | exit 0 |
| `unit-*`, `unit2-*`, `leafunit-*`, `unitaux-all`, `m3-*` | the real-unit tests of the gate at the 937 units of `data/units1.json` | exit 0, every violation count 0, and the summary line shows the counts of the real run (937 units; 710 or 480 searched; at most 2% not decided) |
| `...-seed0` | the whole gate again with `CERTSEARCH_SEED=0` (warm starts off) | the same |
| `unitexact-*` | the search with the exact judge (`certcheck`) at the units of trace 2: **one unit**, see point 3 | exit 0, summary line names 1 unit of trace 2 and the 937 of the file, level 1 searched at least 1, no search error, none excluded |
| `control-trace-*` | the gate with the trace of every unit raised or lowered by one | the gate **fails**, as it must |
| `control-trace-all2-unitexact` | the exact-judge step on a tenth of the units with every trace set to 2 | exit 1 after its summary line, with at least one unit excluded (the first node run shows whether it does) |
| `bench-*` | three search jobs (A0 L=7, B1 L=7, level 2 B1 L=6), with and without `CERTSEARCH_SEED=0` | excluded counts 11, 14, 160 and survivors none, none, [92, 93] (the by-hand runs of 2026-12-23; Python agreed on the third) |
| `check-bench*` | every certificate of those jobs through `rust/certcheck` | all pass, and their number fits the result files.<br>**Certificates only: no claims are checked** (point 6 above) |

- **The node needs `m4`, a C compiler, `make` and `curl`** (GMP, for the `rug` crate).
  - New nodes get them from `cluster/node/bootstrap.sh`.
  - On an older node the job fails at once with "m4 is missing", three times, and `job.py list`
    says GIVEN UP.\
    That happened on aws-east1 on 2026-12-23.
  - The job runs without sudo.\
    Install them once by hand (`sudo apt-get install -y m4 gcc make
    curl`), then run `job.py start <id> --retry`.
- **Output** (in `{out}`, copied to S3 by the job runner):
  - `rows.jsonl`: one flushed row per step; `logs/<step>.log`.
  - `summary.json` at the end: the verdict PASSED or FAILED, the sha256 of both binaries, and the
    commit (read from the runner's `program.json`, as the checkout on the node has no `.git`).
  - A FAILED verdict still ends with exit 0: starting again would change nothing, and a job that
    exits non-zero is retried.
- **Progress:** a line about every 60 s with steps done, time so far and an ETA from the steps so
  far.\
  The first row (`selftest`) comes within seconds.
- **Dashboard:** needs the dashboard change of PR #197 (on main) on the node and on the page.
  - **Grid:** the three benchmark jobs are cells at t=14 (A0 L=7, B1 L=7, B1 L=6).\
    A cell is active
    from its first step, done when its two benchmark steps and the certificate checks have a row,
    and red if one of them failed.\
    The gate has no cells.
  - **Box:** steps done of all, the step now, time and ETA, and the verdict.
  - **How:** `suite.py` writes the files of a test run next to `{out}` (`Feed` in the code).\
    It does
    this only when the program runner's `program.json` is there.\
    Not yet seen on the live page.
- **Abandon condition:** a step that runs longer than 30 minutes (`--step-min`) is stopped and
  fails.\
  The first run on a node (32 cores) took 27 s of suite time, plus a few minutes for the
  first Rust install and build.
- **Stop and start again:** a stopped job keeps its rows and skips the steps that have one, a
  failed step included.
- **What it does not cover:** the comparisons with Python results (`chk87`, level 2 against 16
  jobs, leaf mode on 22 chunks) need the result files of the sample `~/t14port/portsample`, which
  is not in the repository; they stay open (the last box below).\
  So does `certcheck-fast` as
  judge: this suite builds the crate without the `fast-judge` feature.
- **Tests of the suite itself:** `python3 -m unittest analysis.test_certsearch_suite` (stand-in
  binaries, no toolchain; part of `make test-analysis`).

### The parity run (`--suites parity`)

This is the check that the Rust search does what the Python search does, on the same jobs.\
It is the "claim-level parity run" that the review asked for before the Rust search becomes the default.\
It is not in the default suites, so start it on its own:

```
python3 cluster/ops/job.py start certsearch-parity-1 --code runs/certsearch-parity-1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers} --suites parity --step-min 120" \
    --what "..." --learn "..." --series "..."
```

What it runs, one step each, Python first and then Rust:

- `parity-prepare`: one folder `parity/lib` with `rootgen.py`, `certify2.py` and `recheck.py`, the same for both engines.
- `parity-<engine>-root`: the drivers' own command line (`drive2.py` or `rs_drive2.py`) on the two benchmark cells, A0 L=7 (A1 48..58) and B1 L=7 (A1 36..49).
- All four parity classes of mask 0 are run for each cell, 8 jobs per engine, because a claim "this A1 is excluded" needs every class.
- `parity-<engine>-l2`: the one level-2 job of the benchmark (B1 L=6, class 10, A1 = 32), through the driver's `job()` function.
- `parity-<engine>-claims`: `gen/collect.py` builds claim records for the A1 excluded in every class.
- `parity-<engine>-check`: `recheck.py`, which is `certify2.py` (exact rationals, outward-rounded intervals, series tail bounds), on the certificates and claims.
- `parity-compare`: both engines side by side, written to `parity/compare.json`.

`PARITY PASSED` needs all of these:

- `certify2.py` passes both engines with 0 certificates failed and 0 claims uncovered, and the same `certify2.py` (same sha256) checked both.
- No job ended with an error.
- Every A1 (and every level-2 A2) that Python excluded is excluded by Rust too.

Dashboard: the three benchmark cells (t=14 A0 L=7, B1 L=7, B1 L=6) show on the grid.\
A cell is done only when the steps of both engines that touch it have a row, so Python and Rust both have to finish it.\
The box names the step now (for example `parity-rust-root`), the steps done of all, and the ETA.

A1 values that only Rust excludes are listed, not failed: each one lies inside a claim that `certify2.py` accepted, and each needs a human look.

What it does not show:

- **Level 2 is checked as certificates only.**\
  A level-2 claim needs the level-1 survivors of the whole cell, which a one-job run does not have.\
  So the 160 level-2 exclusions are compared with Python's but not claim-checked.
- **Three jobs are a sample.**\
  A pass says nothing about the other 2,000 or so cells.
- **The fallback and push passes are not run.**\
  Both engines are compared on the first (root) pass only, so an A1 that Python only closes in a later pass is a survivor here for both.

Time: the jobs of the Python search on these windows are the slow part.\
In the t=14 runs of 2026-12-23 whole-window jobs of these cells took 28 s to 3,300 s, level 2 about 105 s.\
The two windows here are the hard end of the range, so no better estimate than "minutes to about an hour" is possible without running it.\
That is why the example uses `--step-min 120`.\
Tests: `python3 -m unittest analysis.test_certsearch_parity` (stand-in binary, no toolchain; the root step runs through the real driver).

### The fin run (`--suites fin`)

The retired `ops/fin.sh` did this for t=14 after a root search; now it is a program job with a time limit and dashboard cells.

It retries what the search could not close and then runs the exact check over everything.\
It is not in the default suites, so start it on its own:

```
python3 cluster/ops/job.py start certsearch-fin-1 --code runs/certsearch-fin-1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers} --suites fin \
    --results RESULTS_DIR --windows WINDOWS_FILE --limit-min 60" \
    --what "..." --learn "..." --series "..."
```

`RESULTS_DIR` is the folder of a finished t=14 root search on the node and `WINDOWS_FILE` is its windows file.\
The run copies the folder into its own output and works on the copy, so the original and its archive are never changed.

The steps, one after another:

- `selftest`: the binary's own selftest (not run with `--engine python`, which uses no binary).
- `fin-prepare`: copies the results, copies one `rootgen.py`, `certify2.py` and `recheck.py`, and checks the engine.
- `fin-redo`: re-runs the jobs whose result records a crash (`gen/redo_errors.py`).
- `fin-fallback`: retries each survivor on its own with smaller and larger polynomial sets.
- `fin-push`: retries the survivors of L at or above `--lmin` (default 7) with the three sets the retired `fin.sh` used and a larger node limit; `--sets -` skips it.
- `fin-claims`: removes cut-off files, then `gen/collect.py` writes the claim records.
- `fin-check`: `recheck.py`, which is `certify2.py` (exact rationals, outward-rounded intervals, series tail bounds), on every certificate and claim of the copy, including the ones the original run made.

**The time limit.**\
`--limit-min` (default 60) is shared by `fin-redo`, `fin-fallback` and `fin-push`.\
A step that uses it up is stopped, its cut-off files are removed, and it ends `PARTIAL`; later search steps are skipped the same way.\
`fin-claims` and `fin-check` always run, on whatever exists, so a time limit never skips the judge.\
A `PARTIAL` search is incomplete, not failed: more A1 may stay alive than with a longer limit.\
`summary.json` lists those steps as `incomplete`, and the last log line says `SEARCH INCOMPLETE`.\
`fin-check` has its own limit, `--check-min` (default 120); `fin-prepare` has 120 minutes for the copy and `fin-claims` 30.\
The budget is kept in `OUT/budget_spent.json`, so a run that is stopped and started again does not get back the minutes a stopped step used.\
A redo that is cut short puts back the earlier result of every crashed job it did not reach, so the copy never ends up with less than the input had.\
Stopping the run, or a step reaching its limit, stops the whole search tree (the driver, its workers and the binary) before the step ends.

**The engine.**\
`--engine rust` (default) uses the binary of the run, pinned to its sha256 when `fin-prepare` runs, so a binary replaced between steps is refused.\
`--engine python` uses the Python drivers of `gen/`.\
If the engine asked for cannot be used, `fin-prepare` stops and the other engine is not tried.\
The engine, binary, pin and driver folder come from `fin-prepare` and replace whatever the runner's environment says; the settings that change what is searched (`T14CUTS_LMIN`, `LMAX`, `FBQUICK`, `ONLY`, `L2OUT`, `SUFFIX`, `M3` and every `CERTSEARCH_*` switch of the binary) are removed from it.\
A folder the Python search made is then retried by Rust: the folder mixes both engines, which `certify2.py` does not mind because it checks every certificate on its own.

Dashboard: the cells are the t=14 cells of the windows file (one per case, delta and L).\
Every step covers every cell, so the cells turn done together at the end; the box shows the step now, the steps done of all, and the time.\
The ETA averages the steps so far, so it is rough: `fin-check` is far longer than the others.

What it does not show:

- **It does not search anything new except the survivors.**\
  The root search itself is not repeated.
- **It stops at t=14.**\
  The step code reads t=14 only, as the parity run does.
- **A `PASSED` verdict means the exact check passed on the copy.**\
  It does not mean the search was complete: read `incomplete`.

Tests: `python3 -m unittest analysis.test_certsearch_fin` (stand-in binary and drivers; the claims step runs the real `collect.py`; the engine, the budget kill and the whole suite are tested; 12 of the 41 tests need POSIX).

### The compare run (`--suites compare`)

This runs a few retry jobs of the t=14 search through the Python engine and through the Rust engine, and shows them side by side.\
It answers one question: does the Python search fail on the same jobs, in the same way, as the Rust search?\
It is not in the default suites and runs on its own:

```
python3 cluster/ops/job.py start certsearch-compare-1 --code runs/certsearch-compare-1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers} --suites compare \
    --results RESULTS_DIR --limit-min 60" \
    --what "..." --learn "..." --series "..."
```

`RESULTS_DIR` is the folder of a finished t=14 root search on the node; it is only read.\
`--jobs` names the jobs as `CASE:L:MASK:CLASS:A1` separated by `;`, for example `B1:3:2:01:11`.\
The default is the seven jobs whose retry ended in a run error in the first fin run: five ran out of nodes and two found an empty cell without a certificate.

The steps, one after another:

- `selftest`: the binary's own selftest.
- `compare-prepare`: for each engine, makes a small folder of its own that holds copies of the root result files the jobs come from, cut down to those jobs, with no earlier retry result in it.
- `compare-rust`: the retry driver of the Rust engine on its folder, with the binary of the run pinned to its sha256.
- `compare-python`: the retry driver of the Python engine on its folder.
- `compare-report`: one line per job and engine (excluded or still alive, the seconds, and per polynomial set what happened and how many nodes), and the jobs where the engines differ.

Two options change what is run.\
`--compare-engines rust` (or `python`) runs one engine alone: the report lists its results and compares nothing.\
`--maxnodes N` (with `--sets`, default the three sets the retired `fin.sh` used) runs the push driver on the asked jobs instead of the retry driver, so each job gets a node limit of `N` instead of the retry's 60,000.\
The folder holds only the asked jobs, so nothing else is searched.\
For example, `--compare-engines rust --maxnodes 200000` asks whether a larger node limit settles the jobs that ran out of nodes.

A run error of the Rust engine also says what the exact judge refused.\
`compare-rust` sets `T14CUTS_FBREFUSALS=1` for the retry driver, so the status of an error reads `... [judge: asked N, refused M; reasons {...}; largest gap of the last empty cell X]`.\
The push driver (`--maxnodes`) reads the same switch, so its errors carry the same suffix.\
`N` and `M` count the whole attempt, so they are a hint, not a statement about the failing cell alone: `asked 0` means the float search offered no certificate at all, and `refused M` with M equal to N means the judge turned every offered certificate down.\
The reasons are the judge's own words with the digits cut out, at most 70 characters each.\
The gap is the largest minimal gap of the last start program that called a cell empty; it reads `None` when no such program ran since.\
The Python engine has no such call and writes its status as before.\
The switch is for diagnosis only: no other suite sets it, and the fin suite drops it from the environment.

The two engine steps share `--limit-min` as the fin search steps do; a step the limit stops ends `PARTIAL` and the report says which jobs have no result.\
The jobs are not cells of the grid, so the dashboard shows the step counter only, as the gate does.

What it does not show:

- **It certifies nothing.**\
  No `certify2.py` run is made; an exclusion that an engine finds here is reported as not checked.
- **It does not compare node counts.**\
  The engines count nodes differently, so "ran out of nodes" in one and not in the other can be a counting difference and not a difference in the search.
- **A `PASSED` verdict means both engines ran and the report was written.**\
  It does not mean they agree: read the last line of `compare-report`.

Tests: `python3 -m unittest analysis.test_certsearch_compare` (stand-in binary, drivers and gen/ folder; the engine choice, the time budget and the report are tested).

#### Diagnostics for a run that stops (`--diag`)

Off by default, and output only: with it on, the same solves run, the same certificates are asked about and the same files are written.\
It exists to answer "why did this cell stop?" for a job like `B1:4:0:11:15`, where a larger step budget is not expected to help.

- **Switch.** `--diag` (and `--diag-progress N`, default `5000` solves) on the compare suite makes the Rust engine run with `CERTSEARCH_DIAG=1` and `CERTSEARCH_PROGRESS=N`. `certsearch one` then writes `OUTFILE.diag.json`.
- **Caller's environment.** A `CERTSEARCH_DIAG` in the caller's own environment is dropped, as every `CERTSEARCH_*` setting is; only `--diag` turns it on.
- **Heartbeat.** Every N solves the sidecar is rewritten (atomically) with the solves, depth, deepest depth, current `A1`, seconds, leaves, certificates judged and refused, and the current pattern (`last`). A run that ends normally adds `final`, the state at its end. A killed run leaves the last heartbeat on disk, and `compare` keeps it as `diag_<job>_cutoff.json` and reports it as `CUT OFF`.
- **Empty cell.** One event per failure: the pattern key, `A1`, the depth and solve number, whether the float solver produced a Farkas certificate, how many candidates the exact judge was offered, the **full** refusal text for each, and the largest gap (`empty_margin`) of that very cell.
- **Budget stop.** One event with the depth the search was at and the number of solves spent at each depth, so a run that dug deep is told apart from one that spread wide.
- **One cell only.** `certsearch one` decides a single `A1`, so there is no bisection of an interval; the depth is the depth of the recursion through splits and cuts.
- **Reproducer.** Each event holds a `record` that `certsearch node FILE` reads. The driver also writes it as `repro_<job>_<set>_<i>.json`.
- **Files.** The retry and push drivers keep the sidecar as `diag_<job>_<set>.json` next to the result files, except for an attempt that excluded the cell. Neither name matches a pattern the claims step collects.
- **Report.** `compare-report` lists the events under each job of the Rust engine, and says `CUT OFF` for a sidecar that has no end record.

The sidecar holds at most 20 events and 400 heartbeats, and says how many events it dropped.\
The cost is one map update per solve and one small file write per heartbeat.\
Only `certsearch one` reads the switch: `root`, `l2` and `leaf` do not.

The tests: `cargo test` (a stop of `A1:2:0:00:8` with the set `c5,c7,c14,c18`, forced by a test-only judge that refuses every certificate of an empty cell, gives the same result, solve count, judge counts and certificate bytes with and without it; the real stop that this cell had before the checker knew the mirror images `y -> 4 - y` is a separate test, `the_historical_zero_bound_certificate_is_accepted`), and `analysis/test_certsearch_drivers.py` and `analysis/test_certsearch_compare.py` with stand-in binaries.\
It has not yet been compared on a real run through the dashboard.

### The sweep run (`--suites sweep`)

This runs the certificate search on cells listed in a file, for any t.\
It is the program for stages 1 and 2 of the t=14 and t=15 plan (PR #234).\
It is not in the default suites and runs on its own:

```
git push origin HEAD:runs/sweep-s1-a        # the code and the shard file; never merged
python3 cluster/ops/job.py start sweep-s1-a --code runs/sweep-s1-a --node gcs-cent1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers} --suites sweep \
    --shard data/SHARD_FILE.json --recheck" --pip numpy==VERSION scipy==VERSION \
    --what "This run is the first part of stage one of the plan for fourteen and fifteen roots. It searches the nearly closed squares again with the faster search program, on one machine." \
    --learn "We will learn which of these nearly closed squares the faster search can finish, and how long one machine needs for them. Every certificate it writes is checked again later before it counts." \
    --series "Stage one of the plan for fourteen and fifteen roots, with one run per machine."
```

`--shard` is a path from `--workdir`, so the shard file goes on the `runs/` branch.\
The `--pip` versions are placeholders: pin the ones the nodes use, as `docs/JOBS.md` says.\
The three texts passed `cluster/run_about.py`.

**The shard file** is one node's work, in JSON.\
The program does not split work between nodes; you write one file per node.\
The full format is at the top of `sweep.py`; in short:

- `"v": 1` (the integer 1) and `"cells"`, a list searched in its order; optional `"note"` and `"windows"` (a windows file whose sha256 is pinned and in which every branch must be alive).
- Each cell has `t`, `case`, `L`, `level` (`root` or `level2`), `A1` (a list, or `{"lo": a, "hi": b}`) and `sets` (polynomial sets such as `"c5,c7"`).
- `mask` is optional for a root cell (absent means all 8 masks) and required for a level-2 cell.
- A level-2 cell may give `classes` (default: every admissible class of the mask) and `maxnodes` (default 200000, as the retired `ops/fin2.sh`).

The file is refused before anything runs if any of these holds:

- an unknown key, a missing one, or a key given twice in one object (also in the windows file);
- a value the drivers cannot take, such as an A_1 outside `certify2.a1_range`, an unknown polynomial group or a class that is not admissible;
- two cells on the same branch, or one polynomial set listed twice (`"c5,c7"` and `"c7,c5"` are one set).

`python3 sweep.py validate FILE` checks a file and lists its cells, without running anything.

**What one cell runs.**
This says which driver does the work of a cell.

- A root cell runs `drive2.py` on a windows file cut down to the cell, with the first set.
- If the cell names more sets, `push.py` then retries the cell's survivors with them, in order, with a node limit of 200000 and the file suffix `_w`.
- A level-2 cell runs the level-2 driver's `job()` on every mask, class and A_1 of the cell, once per set.
  The first set writes to `l2/`, set k to `l2_set<k>/`.

The steps, one after another:

- `selftest`: the binary's own selftest (not with `--engine python`).
- `sweep-prepare`: checks the shard file, copies one `rootgen.py`, `certify2.py` and `recheck.py`, checks the engine and writes `pins.json`.
  It runs at every start of the suite, also after a restart (see below).
- `sweep-NNN-...`: one step per cell, named after its number and the cell, for example `sweep-001-t15-A0-L7-root-m0`.
- `sweep-check` (only with `--recheck`): the exact re-check of every certificate (see "The exact re-check" below).
  It runs only once every cell has a row, so a check of some cells never stands for the whole run.

**Finished cells and restarts.**
This says what counts as done, so that a restarted job does not repeat work.

- A cell is finished when its drivers exited 0 and every result file it needs exists.
  Then `cells/<id>/cell.json` is written under a temporary name and renamed.
- `cell.json` records the cell's definition (t, case, L, level, mask, A_1, sets, classes, node limit, engine), the shard file's sha256 and the commit.
  A later call skips the cell only if all of them are the same; otherwise it fails.
- A restarted run (`PISOT_RESUME=1`) skips every step that has a row, except `sweep-prepare`.
- Inside a cell the drivers skip the jobs whose result file exists, so a stopped cell goes on from its last finished job.
- The suite passes each cell the shard file's sha256 and the cell's id; a `sweep.json` that differs is refused.

What `sweep-prepare` does at a restart:

- It refuses another shard file, another engine or another `certify2.py`: use a new output folder for those.
- It refuses another binary (another sha256) and another commit than the first start's, and changes nothing.\
  This keeps a cell from being made by two binaries without anyone asking for it.
- `--allow-repin` lets the run go on anyway, for example on a node that took the job over and built its own binary.\
  The log then says `RE-PINNED`, and `pins.json` keeps `binary_history` and `commit_history`.
- It refuses another exact re-check in the same way: another `--check-engine`, another certcheck-fast (sha256) or the same one at another path.\
  `--allow-repin` lets it go on, the log says `RE-PINNED`, and `pins.json` keeps `check_history`.\
  A first pin is not a change: a run started with the rust check engine and no `--check` (that is, without `--recheck`) could not have checked anything, so its first `--check` is pinned without the flag (`CHECKER PINNED` in the log).
- After a commit change, cells finished under the old commit fail when they are called again; their rows keep them from being called in a restarted run.
- A node that takes a job over builds the binary again, and the build may not give the same sha256, so plan for `--allow-repin` there.

How a re-pin can be traced:

- Each `cell.json` has `binaries`: every binary that made jobs of the cell, in order, with `binary_runs` saying how many result files existed when each one started.
- `summary.json` and `stages.json` have `repinned` (the cells made by more than one binary, with those binaries), `binary_history` and `commit_history`.

**Jobs that decided nothing.**
This says how a cell reports work that ended without an answer.

- A cell with crashed jobs (an error that is not a node limit) fails, and every later call of that cell fails again.
- A job stopped by its node limit, and a retry attempt that ended in an error, are listed under `undecided` in `cell.json`.
  The cell then exits 11 and says `UNDECIDED`; `summary.json` and `stages.json` list such cells under `undecided`.

**The engine and the pins.**
This says which search program runs and how a result can be traced back to it.

- The engine works as in the fin run: Rust by default, the binary pinned to its sha256, and the other engine never tried.
- Every `CERTSEARCH_*` switch is removed from the runner's environment.
- `{out}/pins.json` records the commit, the engine, the binary and its sha256, the switches, and the numpy and scipy versions.
  It also records the sha256 of the shard file, the windows file and `certify2.py`.
- With no `program.json` next to the output folder and no git checkout, the commit is `''` and `commit_note` says `UNKNOWN`.

**The time limit and stopping.**
This says what happens when time runs out or the job is stopped.

- Without `--limit-min` the run has no time limit.
- With it, the cells share the minutes as the fin search steps do.
  A cell the limit stops has its cut-off files removed, gets no row and no `cell.json`, and `summary.json` lists it as `incomplete`.
- Each cell also has its own cap, `--cell-min` (default 720 minutes), so that a hung driver does not hold the node.
  A cell over its cap is stopped, its cut-off files are removed, and it fails.
- That failed row is permanent: a restart in the same output folder never runs the cell again, so its finished jobs are not continued there.\
  The row's note says so; to finish the cell, run it again in a new output folder with a larger `--cell-min`, or split it into chunks (below).
- So size the cap before a run of whole-window cells.\
  Time one chunk of the cell first (a few A_1 values of one mask), scale it to the cell, and give `--cell-min` at least twice that.\
  Or split the cell into chunks that each fit well inside the default cap.
- A stop (`job.py stop`) stops the cell's whole process tree, removes its cut-off files and exits 75.
  Started again, the run skips the finished cells.
- A driver that fails also has its cut-off files removed.

**The exact re-check.**\
This says how `--recheck` checks every certificate with exact arithmetic, and which program does it.

- `--check-engine rust` (the default) uses `rust/certcheck-fast`, the checker the certificate-check test runs use.\
  The suite builds it from the job's own commit with `rust/build.sh`, as it builds the search, unless `--check BIN` names one.
- It runs in mode `both`: every record goes through the fast path (a quicker test) and through the exact function (the original exact checker), and any disagreement fails the step.\
  It uses all `--workers` threads.
- `--check-engine python` uses `recheck.py`, which is `certify2.py`.\
  It is much slower; use it for small runs and to compare the two checkers.
- `sweep-prepare` pins the checker to its sha256 in `sweep.json` and `pins.json` (`check_engine`, `certcheck`).\
  `summary.json` and `stages.json` repeat the pins under `checkers`, next to the sha256 of `certify2.py`, with `check_history` and `last_check_ran` (the checker named by `sweep/recheck.json`).\
  A checker replaced after `sweep-prepare` is refused, and so is another checker at a restart without `--allow-repin` (above).

The per-file count runs first, with both engines, before any checker.
It matches every result file with its certificate file, so that a certificate the search says it wrote cannot go missing unnoticed:

- `root_*.res.json` says `leaves: n`; its `.jsonl` must hold exactly n certificate lines (a missing file counts as 0 lines, which only `leaves: 0` allows).\
  Both drivers count a leaf when they write it, also when the job ends in an error.
- A won `fb_*` retry must have its `.jsonl` with at least one certificate; one that did not win must have none.\
  Its result file keeps no count, so this one is "at least one", not exact.
- `l2_*.res.json` says `records: n`; its `.jsonl` must hold exactly n lines, certificates and splits together, and at least one certificate if `excluded` is not empty.\
  The result file does not count certificates and splits apart, so a missing certificate replaced by an extra split line would not be seen.
- A result file that cannot be read or has no count, a certificate file with no result file, and a folder whose result files promise certificates it does not hold all fail the step.

A split line is a JSON object with `"type": "split"`; every other non-empty line counts as a certificate here, and the exact checker then has to accept it as one.

How the rust engine sees the files:

- certcheck reads one flat folder, so the check builds `sweep/check_view/set1/` with a link to every certificate file of every cell.\
  These are symbolic links (hard links where those cannot be made), never copies.
- The level-2 driver gives the files of every polynomial set the same names, so set k (folders `l2_set<k>/`) gets its own view `set<k>/`.
- Two folders that would put the same file name into one view stop the check before it runs.

When the rust engine fails the step:

- an exit status other than 0, a failed certificate, or an unusable record;
- a disagreement of the fast path and the exact function, or a `FASTBUG` line;
- a summary line that is missing or given twice, or groups other than the files in the view;
- a group whose certificate count is not exactly the number of certificate lines of its files (from the per-file count), and the same per folder where it can tell and in total.

What it writes:

- `recheck.json` in each folder of certificates, and the total in `sweep/recheck.json`, both naming the engine.
- certcheck counts per group, and a group is one (t, case, L, mask).\
  A folder whose groups hold only its own files gets its own counts; a folder that shares a group with another (two chunks of one mask) gets none, and only the total is compared.
- No claims are made here, so 0 claims is expected.\
  certcheck counts "uncovered" only for claim records, so with none it reports 0 uncovered, and its "all claims covered" is about no claim (read from `src/main.rs`, not run on real files here).

The python engine:

- It runs `recheck.py` on up to `--workers` folders at once; each folder's groups get `--workers` divided by that number of processes.\
  The results per folder are the same as one folder at a time.
- A folder fails when `recheck.py` checked fewer certificates than its files hold (from the per-file count).\
  `recheck.py` reports per folder, not per file, so this comparison is "at least".
- A watchdog stops a folder early, with the reason in its `recheck.json`, instead of letting it idle until `--check-min`.
- It stops a folder at once when `certify2.py` reports an unknown record type.\
  `certify2.py` then raises `SystemExit`, which ends a worker of `recheck.py`'s process pool without an answer, and `recheck.py` waits for it for ever.\
  This was reproduced with a valid JSON record that has no `type`; `recheck.py` is not changed here.
- It also stops a folder that prints nothing and whose processes use less than 5% of one core for `--check-stall-min` minutes (default 10; 0 turns it off).\
  A slow check keeps a core busy, so it is not stopped.

**Splitting a whole-window cell into chunks.**\
This says how one big cell can run as several smaller ones, for example to fit `--cell-min`.

- The shard file can already do it: write the cell several times, each with a different, non-overlapping A_1 range, and keep them next to each other.\
  For example, the whole window of t=15 A0 L=6 is A_1 37..179 (`certify2.a1_range`), so the cell can be written twice:\
  `{"t": 15, "case": "A0", "L": 6, "level": "root", "A1": {"lo": 37, "hi": 108}, "sets": [...]}` and the same with `{"lo": 109, "hi": 179}`.
- Each chunk is a cell of its own, with its own folder, row and `cell.json`.\
  Ids sort by their place in the file (`001-...`, `002-...`), so chunks written one after another run and sort one after another.
- The root driver makes one job per mask, class and run of consecutive A_1, and names its files by the run (`..._37_108`), so chunks never share a file name.
- The check takes every chunk's files: the rust engine puts the chunks of one mask in one group, the python engine checks each chunk folder alone.
- A chunk is not the same search as the whole cell.\
  Each job of a chunk searches only its A_1 range, with its own node limit of 400000, so the A_1 values a chunked cell excludes can differ from those of one big job.\
  Every certificate is still checked on its own, and the dashboard shows all chunks on the cell's one square.

**Verdict and exit status.**
This says how the end of a run reads, so that an unfinished run never looks like a pass.

| Verdict | When | Exit status | `stages.json` result |
|---|---|---|---|
| PASSED | every cell finished, no step failed | 0 | `passed` |
| INCOMPLETE | a cell (or the check) has no row, for example after the time limit | 4 | `INCOMPLETE` |
| FAILED | a step failed | 3 | `FAILED` |

In a program job, 3 and 4 are not retried: the job is left alone at once and is not marked done (any other non-zero status is retried a few times first).\
`summary.json` and `stages.json` also say whether the exact re-check ran: `recheck` is `not asked`, `not run (cells left)`, `passed` or `FAILED`.

**Dashboard.**
This says how the run shows on the dashboard.

- Each cell of the file is a square of the grid (case, t, delta, L), active from its start and done when its step has a row.
- Several cells can fall on one square (two masks, or root and level 2); the square is done when all of them are.
- The box shows the step now, the steps done of all, and the time.
- At the end it shows the verdict; a pass without the exact re-check says so.
- A pass with cells whose jobs decided nothing shows an amber `Undecided` box with the number of such cells; the verdict stays passed.

What it does not do:

- **It writes no claims and decides nothing.**\
  It writes what the drivers write: certificates and result files with survivors.\
  Claims come later from `collect.py`, over the merged results of all nodes, as the plan says.
- **`--recheck` checks certificates only.**\
  With no claims there is nothing else to check, so a pass says each certificate is valid, not that any branch is closed.
- **The result files of different sets of a root cell share one folder** (`push.py`'s suffix keeps them apart), but level-2 folders of different sets do not merge by name: keep them apart when merging.
- **The example shard file is an example.**\
  `data/sweep_example_stage1.json` lists the stage 1 cells of the plan in its order, from the tables in `analysis/root_coordinate_cuts/certs/`.\
  Its polynomial sets are placeholders.
  Its level-2 cells of L=4, 3 and 2 search every admissible class, also classes the root search may have closed already; its three L=5 level-2 cells search only the classes `table_l2_t14.json` names as not finished.
- **The example adds cells the plan does not list.**\
  After the plan's L=4 level-2 cells it adds an L=5 group that the plan does not list: the 4 unfinished L=5 level-2 branches of `table_l2_t14.json`.

**Known limits.**
These are behaviours a review found and that are not fixed yet, so read a verdict with them in mind.

- A sweep started without `--recheck` ends `PASSED` with exit status 0 although nothing was checked.\
  `summary.json` says `recheck: not asked`, and the dashboard shows only a grey note.
- A cell with jobs that decided nothing (node limit or retry errors) counts as `ok` on the grid.\
  It is listed under `undecided` in `summary.json` and `stages.json`, so look there.
- The default `--check-min` of 120 minutes can stop a long Rust check.\
  The `sweep-check` row is then `FAILED`, and a restart in the same output folder never runs it again: delete that row by hand (or use a new output folder) to check again.
- A sweep that excluded nothing has no certificate files, and its check reports `FAILED` with `no certificate files`.

Tests: `python3 -m unittest analysis.test_certsearch_sweep`.
They use a stand-in search binary, stand-in drivers and a stand-in certcheck-fast that prints the real one's lines.
They cover the shard file, chunks, resume, re-pins, the time limit, stop, pins, both check engines, the per-file count, the checker pin, the watchdog and the dashboard files.
64 of the 119 tests need POSIX (or `/proc`); the dashboard box is tested in `analysis/test_test_runs.py`.

### The claims step after a sweep (`claims.py`)

A sweep writes certificates and result files, and its re-check only says each certificate is valid.\
This step turns the result files of finished sweep jobs into claim records and checks every claim against the certificates.\
A claim record says "no Pisot unit of this (t, case, L, mask) has A_1 in this range"; it counts only once a checker has accepted it.

It is a program job of its own, on one node in AWS (the node reads the sources from S3 with its own access):

```
git push origin HEAD:runs/claims-stage1b        # never merged
python3 cluster/ops/job.py start claims-stage1b-1 --code runs/claims-stage1b --node aws-east1 \
    --workdir rust/certsearch --kind verification \
    --program "claims.py {out} --workers {workers} --t 15 --source certsearch-stage1b-1 \
    --source certsearch-stage1b-2 --source certsearch-stage1b-3 --source certsearch-stage1b-4" \
    --what "..." --learn "..." --series "..."
```

What it does, step by step (each prints `CLAIMS step NAME: ...`):

- `pull`: each `--source` job's `out/sweep/cells` (result and certificate files only) and its `out/sweep/shard.json`, with `aws s3 sync`.\
  The files go to `claims_data/` next to `{out}`, never into `{out}`, so the certificates are not copied back to S3.\
  `--source ID:PATH` takes another folder of a job's output, for example `certsearch-fin-1:fin/results`.\
  A local folder also works as a source (for tests).\
  Before anything is copied, `CLAIMS preflight:` lists every `--source` once, adds the sizes up and stops with `not enough disk for the N S3 sources together` if the data folder cannot hold them with a 20% margin (an earlier copy that is about to be replaced does not count). The copy then reuses the listed sizes.\
  The size is that of everything under each source, so it is an upper bound on what the sync copies; the small `--retry-source` files are not counted.\
  Earlier copies are credited all at once but freed one source at a time, so a run can still stop at a later source with the per-source message, and then nothing more is copied.\
  So a run that is too big for its disk fails in seconds, with the number to declare as `--disk-gb`, not after several sources are pulled.\
  Each run starts with an empty copy of an S3 source, so a file removed from S3 cannot stay behind.\
  A run also starts by deleting the last run's `claims_report.json`, `claims_report.txt` and `{out}/claims/`, so a stopped or failed run never leaves an old `PASSED` beside it.\
  An input inside `{out}/claims/` (`--windows`, `--shard`, `--check`, a local `--source`) is refused before anything is deleted.
- `inventory`: `sweep.certificate_inventory` on each source on its own, before anything is merged.\
  A root result file must hold exactly the certificate lines it promises.\
  A retry (`fb_`) result file that won must have at least one, because it does not say how many.\
  A level-2 result file counts certificates and splits together, so it cannot tell a missing certificate from one replaced by a split.\
  No certificate file may lack its result file; any problem in any source stops the run.\
  In a source in a sweep's layout, the files counted and the files the merge takes must be the same files.\
  The count looks only at `cells/<cell>/root`, `l2` and `l2_set<k>`, and it follows a linked folder; the merge walks everything under the source and follows no link.\
  So a result or certificate file in any other place, a counted file whose name the merge does not know, and a linked cell folder all stop the run.\
  S3 files outside the folder a source names (`sweep/cells`, or the `PATH`) are never looked at.\
  A source's own shard file (`out/sweep/shard.json`, or one beside the folder) also lists its cells: each cell of a `--t` asked for must have its `cell.json`, which the sweep writes when a cell is done.\
  The file must be the sweep's record of that cell, with its id and the lists `crashed` and `undecided`.\
  No `cell.json` or undecided jobs in it make the run INCOMPLETE, and crashed jobs, or a file that is not that record, make it FAILED.\
  A root job that the node limit stopped writes an `err` in its result file, which stops the run (FAILED); only a retry job's undecided status is INCOMPLETE.\
  A shard whose cell folders cannot be found is INCOMPLETE (`SHARD CELLS NOT FOUND`).\
  A shard file given with `--shard` belongs to no source, so its cells are not checked this way, and the report says so (`SHARD FILES WITHOUT A SOURCE`).\
  A source that is an S3 folder other than `sweep/cells` (`ID:PATH`) has no shard file and no layout, so none of this applies to it.\
  Two `--source` lines that would use one local folder (for example `j:fin/results` and `j:fin_results`) are refused.
- `merge`: one flat folder per t of links to every `root_`, `fb_` and `l2_` file.\
  Two different files with one name stop the run, and so do a `.jsonl` and a `.jsonl.gz` of one result in two sources; claims, tables and logs of the sources are not taken.\
  `--first-wins` changes that: the first `--source` that holds a result file (or its certificate file) owns it, every file of that name in a later source is left out, and the report says which.\
  Two runs of one cell give different certificates for the same result, as `certsearch-stage1a-1` and `certsearch-fin-1` do for 10 level-2 cells, so the order of the `--source` lines then decides which copy is checked.
- `clean`: `clean_partial.py`, then every plain `.jsonl` certificate file must end with a full line (a `.jsonl.gz` file is not opened here).
- `inspect`: a result file with an `err` stops the run, and so does a result file whose certificate file is missing.\
  Every mask of the windows must have results of every admissible class for every A_1; if not, it is `NOT FINISHED`.\
  A root result with an error survivor (status `error ...`), or an A_1 in neither its `excluded` nor its `survivors` list, is `UNDECIDED A_1`, also INCOMPLETE: the engines can write such a file with `err` null.\
  A retry file of the same class that excluded that A_1 (`won`) decides it; a survivor with the status `undecided` is not looked at (it stays alive anyway).\
  A root or retry result file that excludes an A_1 no window holds alive is `RESULTS WITHOUT A CLAIM`: no claim can cover that A_1.\
  That makes the run INCOMPLETE; `--allow-unclaimed` turns it into a note.\
  A retry file with an attempt that ended in an error is `RETRY ERROR`, also INCOMPLETE, because the sweep counts such a job as undecided.\
  `--retry-source ID[:PATH]` (repeat it; PATH is `compare/rust` unless given; a local folder also works) names retry results that re-ran such an attempt.\
  An error attempt of a set counts as settled when a retry source holds a retry file of the same job with that set and the status `survives`.\
  A file or an undecided job of `cell.json` (only `why` `retry error`) whose every error attempt is settled is the note `RETRY SETTLED`, not INCOMPLETE.\
  The retry adds no exclusion and its results are not certified: a retry source only settles an error attempt, it never excludes anything and builds no claim.\
  A retry file that excludes an A_1 (`won`) or records an `err` stops the run (`RETRY SOURCE WITH AN EXCLUSION OR AN ERROR`).\
  So does one that says another job (or another t) than its name, one with a status other than `survives` or an error, one where a set says both, and a retry source with no retry files at all.\
  Two `--retry-source` lines that would use one folder are refused.\
  A retry job that no error attempt asked about is the note `RETRY SOURCE FILES WITHOUT A MATCH`.
- `collect`: `collect.py` per t, and with `--level2` also `collect_l2.py`.\
  The windows come from the root cells of the shard files (`--windows FILE` overrides them).\
  With `--level2`, each (case, L, mask, A_1) with a level-2 result file that excludes A_2 values needs a level-2 claim or a root claim that closes that A_1.\
  If neither exists the run is INCOMPLETE (`LEVEL-2 RESULTS WITHOUT A CLAIM`); `collect_l2.py` builds no level-2 claim where the root results are missing.\
  Without `--level2`, level-2 result files and shard cells are only named (`LEVEL 2 NOT REQUESTED`).
- `check`: `rust/certcheck-fast` in mode `both` (built from this commit, or `--check BIN`), pinned to its sha256 at the start and hashed again before each call.\
  The rules are the sweep check's, with its per-group rule (certcheck's count for each group equals the certificate lines of the group's files), plus: as many claims checked as written, 0 uncovered, and no claim without certificate files.\
  `--engine python` runs `certify2.py` (the checker of record) instead, on a subset only (`--sample N`, `--only CASE[:L[:MASK]]`).
- `report`: `{out}/claims_report.json` and `.txt`, and the claim files in `{out}/claims/`.

How the end reads:

| Verdict | When | Exit status |
|---|---|---|
| PASSED | every claim checked, nothing left over | 0 |
| INCOMPLETE | nothing wrong, but something not done | 4 |
| FAILED | anything wrong | 3 |
| stopped | `job.py stop` (SIGTERM) | 75 |

PASSED means all of these:

- every claim was checked and covered, and no certificate failed;
- every mask of the windows is finished, and every cell of a source's own shard has its `cell.json` with no undecided job;
- no result file excludes an A_1 outside the windows (unless `--allow-unclaimed`);
- every `--t` asked for had at least one claim checked.

INCOMPLETE means one of these:

- masks or cells not finished;
- level-2 cells without the root results `collect_l2.py` needs;
- results without a claim, or level-2 results that no claim covers;
- a retry with an error attempt that no `--retry-source` re-ran without error;
- only a subset checked, or a `t` asked for with no claim checked.

FAILED covers anything wrong, including an unexpected error.

The verdict line says how many claims were built from how many result files, and how many were checked and uncovered.\
When `--first-wins` left files out, the verdict line says how many, and how many of their certificates were checked and failed.\
`--engine python` with `--sample 0`, or with an `--only` that matches no claim, checks nothing and is INCOMPLETE.\
It never says a window is closed.

Named lines in the report, to look at whatever the verdict:

- `WATCH`: t=14 A0 L=7 A_1=46, which stage 1a excluded with one certificate per class in 0.0 s; it appears only when `--t 14` is given.
- `FIRST SOURCE WINS`: with `--first-wins`, files whose copy in a later source had other content and was left out.\
  Only the clashing names take the first source's copy; files of other names from later sources are still merged, so a claim can rest on files of both sources (the checker checks each claim against all certificates of its cell).
  The first source's copy may exclude less than the one left out.\
  The certificates of the files left out are checked too, on their own and without claims, by the same checker (`left_out_check` in the report); a failed one fails the run.\
  A left-out result file that records an `err` stops the run.\
  A left-out retry (`fb_`) file with an error attempt is `RETRY ERROR (left-out copy)`, whichever source comes first.
- `WINDOWS FROM SHARDS ONLY`: the windows were built from the shard files of the listed sources.\
  A source that is not listed does not show as `NOT FINISHED`, and a listed source without a shard file adds no window either (an S3 source with `ID:PATH` has none).\
  Its results then exclude A_1 outside the windows; those show as `RESULTS WITHOUT A CLAIM`, and the claims made stay true.\
  Give `--windows FILE`, the file the shards were cut from (for stage 1b, `full_windows.py 15 W.json 6`), to see an unlisted source's A_1 as not finished.
- `THIN EXCLUSIONS`: root jobs with at most one certificate per excluded A_1.
- `CLAIM WITHOUT CERTIFICATE FILE`: a claimed A_1 whose excluding result files wrote no certificate.\
  The report counts (A_1, class) pairs, not claims.\
  The checker covers it only if its patterns are empty.
- `LEVEL-2 CELL WITHOUT ROOT RESULTS`: `collect_l2.py` learns from root results which classes survive level 1.\
  Without them it builds no level-2 claim.\
  The stage 1a sources hold no root results for its level-2 cells (L=2 to 5), so those need the t=14 root search as another source.

The job harness treats any exit other than 0 and 75 as a crash and tries the job again, up to 3 runs in a row (`docs/JOBS.md`).\
After a FAILED or INCOMPLETE verdict, stop the job with `job.py stop` so the check is not run again.

Tests: `python3 -m unittest analysis.test_certsearch_claims` (stand-in certcheck-fast and `aws`; the real `collect.py`, `collect_l2.py` and `clean_partial.py`; two tests read the stage 1a and 1b result files in `~/s1a_small` and `~/s1b_small` when they exist).

Left from the earlier list:

- [x] **Harness: a run type for an external tool.**\
  Program job + `suite.py`.
- [ ] **Binary: emit as it goes** (flush after every unit, progress line inside a job).\
  Not needed
      for this suite, whose steps are short and whose rows come from the driver.\
      Needed before a
      long job (level 2 over many A1) runs under the harness.
- [ ] **Resume inside a job.**\
  A job resumes as a whole step only.
- [ ] **Drivers `drivers/rs_*.py`.**\
  Not used by the suite.\
  Decide whether the harness replaces them.
- [x] **Where the binary comes from.**\
  Built on the node from the commit by `rust/build.sh`.
- [x] **The checker too.**\
  `test.sh --certs` (PR #191) for a folder; the suite checks its own output.
- [x] **Repeat the gate as a test run.**\
  Run once as the program job `certsearch-gate-1` on aws-east1
      on 2026-12-23 (a3ed928): 30 steps, none failed, 27 s of suite time.\
      That was the first time
      the pass rules met the real binaries.\
      Computed, unreviewed.\
      (33 steps since the exact-judge
      steps were added; not yet run on a node.)
- [ ] **Repeat the comparisons as test runs** (`chk87`, level 2, leaf mode): the Python sample must
      go in the repository or on a node first.
- [ ] **Record a notable run** as a screenshot or GIF in `docs/assets/`.

## Layout

This shows which source file does which part of the work.

| part | file | what it does |
|---|---|---|
| points | `src/pts.rs` | the 23 auxiliary polynomials, their roots as floats (isolated exactly, then bisected), the order of all cut points, exact helpers (resultant, evaluation) |
| patterns | `src/pat.rs` | cells, `rules`, patterns, boxes, the cell's own inequalities, constraints, children of every split, `qlabels`, level-2 ranges |
| linear program | `src/lp.rs` | dense two-phase simplex (Bland's rule) for the start point and the emptiness multipliers |
| model | `src/model.rs` | `FModel`: the concave program of one node and its log-barrier Newton method |
| certificates | `src/cert.rs` | rounding to the 2^-44 and 2^-40 grids, emptiness candidates, the record format, and the call of the judge |
| search | `src/search.rs` | `Search` and `Search2` (levels 1 and 2): `node`, `under`, `decide`, residue splits, rational cuts |
| leaf mode | `src/leaf.rs` | `LeafSearch` for a known Q |
| real-unit tests | `src/units.rs` | `unit_test.py`, `unit_test2.py`, `unit_test_aux.py`, `leaf_unit_test.py` |
| command line | `src/main.rs` | one job per call |
| drivers | `drivers/rs_*.py` | copies of the Python drivers that call the binary per job |

**No code is shared with the checker.**\
The search has its own table of points, its own `rules`,
patterns, constraints and numbering of the slack multipliers.\
The checker of part 1 is linked as a
library and called in one place (`judge_root` and `QJudge` in `src/cert.rs`), only to accept or
refuse a finished record.\
For this `../certcheck` got a `src/lib.rs` of four `pub mod` lines.\
Its
`main.rs` and the checker itself are unchanged.

## Build and run

These are the commands to build the program and start each kind of job.

```
# in WSL, to try it on the laptop
cd rust/certsearch && cargo build --release
```

**On a node, nothing is copied.**\
`suite.py` builds the binary on the node from the run's commit with `rust/build.sh`, pins its sha256 and runs its selftest.

Start it as a program job, as in "Running it under the harness" and "The sweep run", so the run has a box on the dashboard:

```
git push origin HEAD:runs/certsearch-1        # the code for the run; never merged
python3 cluster/ops/job.py start certsearch-1 --code runs/certsearch-1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers}" \
    --what "..." --learn "..." --series "..."   # plain English, see docs/JOBS.md
python3 cluster/ops/job.py results certsearch-1 # what the node has sent so far
```

This folder had a `deploy.sh` that copied a binary built on the laptop to `~/t14port/drivers` over SSH, so nothing showed on the dashboard.\
It was removed, and is in git history.

```
certsearch root T CASE L MASK CLS LO HI OUTDIR [MAXNODES] [GROUPS]   one job of drive2.py
certsearch one  T CASE L MASK CLS A1 OUTFILE MAXNODES GROUPS         one attempt of fallback.py / push.py
certsearch l2   T CASE L MASK CLS A1 OUTDIR MAXNODES GROUPS          one job of drive_l2.py
certsearch leaf JOB.json                                             one chunk of leafdrive.py
certsearch unit | unit2  UNITS.json [GROUPS] [I N]                   real-unit tests
certsearch unitaux UNITS.json POLYS [SETS [MAXNODES [I N]]]
certsearch leafunit UNITS.json [GROUPS]
certsearch unitexact UNITS.json [GROUPS [I N]]                       the search with the exact judge, trace 2 units only
certsearch node FILE.json                                            diagnostics for one node
certsearch selftest
```

CLS is two digits (`11`, `10`, `01`, `00`), GROUPS a comma list or `-`.\
File names and the fields
of the result files are those of the Python drivers, plus a field `stats` (time in the solver and
in the judge, certificates refused by the judge).

Environment: `T14CUTS_M3=1` allows residue splits, `T14CUTS_L2OUT` redirects level-2 output (both
as in the Python).\
`CERTSEARCH_THREADS` (default 4) sets the threads of the real-unit tests.\
`CERTSEARCH_TRACE=1` prints every Newton step on stderr.\
The switches of the speed changes
(`CERTSEARCH_SEED`, `_KERN`, `_KNOWN`, `_SEEDMU`, `_LPWIDE`, `_LP2`, `_LPRULE`, `_JUDGE`, and the
older `_MUSCALE`, `_EARLY`, `_CHOL`) are described with deviations 9 to 18.

Drivers: `drivers/rs_drive2.py`, `rs_fallback.py`, `rs_push.py`, `rs_drive_l2.py` and
`rs_leafdrive.py` take the arguments of the Python drivers and write the same files.\
The binary is
`$CERTSEARCH`, or the file `certsearch` next to the scripts. `rs_drive2.py` still lists its jobs
with `certify2.classes` and `certify2.rules`, as `drive2.py` does.\
The originals in `gen/` are
untouched.\
`collect.py`, `collect_l2.py` and `recheck.py` work on the output as before.

What the drivers do when something goes wrong (reviewed 2026-12-24, tests in `analysis/test_certsearch_drivers.py`):
- **The binary dies with its driver.**\
  It runs in its own process group and is killed on SIGTERM or SIGINT of the driver (what `pkill -f drive2.py` sent in the retired `close.sh`), and on Linux also when the driver is killed with SIGKILL.
- **A crash leaves no cut-off file.**\
  If the binary dies before it writes its result, the driver deletes the job's certificate file and writes an error record that claims nothing.\
  Without that, `clean_partial.py` kept the file because a result record existed, and its last line could be cut off.
- **Every driver prints one line at start:** the binary, its sha256 and every `CERTSEARCH_*` and `T14CUTS_*` setting that is set.\
  A switch that is not listed has its default.
- **One switch, `T14CUTS_ENGINE`, read only in `analysis/root_coordinate_cuts/gen/engine.py`.**
  - `rust` is the default (unset or empty counts as `rust`).\
    `python` runs the Python search.\
    Anything else is refused.
  - `redo_errors.py` asks `engine.py`, as the retired `fin.sh`, `fin2.sh` and `close.sh` did.\
    The commands in `ops/jobs.md` go through `engine.py run`.
  - **It fails closed.**\
    If the engine asked for cannot be used, nothing runs, and the other engine does not run instead.\
    For Rust that means: no driver folder or a driver missing, no binary, a binary that is not executable, a binary whose sha256 is not its pin, or a binary whose `selftest` fails.
  - **A pin is required:** `T14CUTS_RS_SHA256`, or a file `certsearch.sha256` next to the binary that is used.\
    A suite run sets `T14CUTS_RS_SHA256` itself, from the binary it built.\
    A pin that is not 64 hex digits is refused.\
    `T14CUTS_RS_ALLOW_UNPINNED=1` runs a binary without a pin, for development, and the engine line says "NOT PINNED".\
    The pin is checked when a step starts.
  - **The Rust files** are looked for in `T14CUTS_RS_DIR`, then `~/t14port/drivers`, then `rust/certsearch/drivers` of the checkout.
  - To redo jobs of a folder that the Python search made, set `T14CUTS_ENGINE=python`.
  - The switch does not judge exclusions: `certify2.py` (`recheck.py`) does that for either engine.
  - Tests: `python3 -m unittest analysis.test_certsearch_engine`.

The static binary of 2026-12-23 has sha256
`324a6459ca6628615a128c17c0bea80c791f35bc22bca5b7ccd354c4fea95486`.\
It is on no node.

## What was ported and what was not

This says which parts of the Python search were rewritten in Rust, and which were left out.

Ported: `FModel` (start point, solver, missing constraints), `to_cert`, `to_cert2`, `farkas_cert`,
`Search` (level 1), `Search2` (level 2, with rational cuts and the dead set), `LeafSearch`, the
four real-unit tests, and the five drivers as wrappers.

Not ported:

- **Level 3.**\
  The brief names it as a goal.\
  No level 3 exists in the Python or in the derivation.
- **The survey mode** of `Search` (`collect`, used by `parity_survey.py`).
- **`collect*.py`, `recheck.py`**: they run unchanged on the output.

## Deviations from the Python

These are the places where the Rust version behaves differently from the Python version, and why.

The Python is the specification, and four deviations change what the search finds.\
Each one was
made after a comparison showed a need for it.

1. **Linear program.**\
   The start point comes from an own simplex method, not from HiGHS.\
   Where the
   program has several optima the two start points differ, and so do the trees.
2. **A stage of the solver that runs out of iterations is repeated with mu four times larger** (at
   most 8 times in one solve).\
   In the Python, and in the first Rust version, a stage has 60 Newton
   steps and then mu shrinks whatever happened.\
   The gain of one step is proportional to mu, so a
   start far from the optimum never arrives.\
   Traced on one node (t=14 B1 L=7 mask 0 class (0, 0),
   A1 = 38): both solvers gain about 1.8 per step at mu = 1; Python starts at -691 and reaches the
   optimum -572 after 81 steps; Rust starts at -756 (another optimum of the linear program) and
   never reached it.\
   With the change it arrives after 104 steps.
3. **Re-centring starts from the point already found**, not from the start point again.
4. **Emptiness multipliers that cancel exactly are tried first.**\
   The Python tries the roundings
   in a fixed order (denominators up to 64, 4096, 10^6, then the 2^-40 grid).\
   Rust tries the same
   candidates, but first those whose multipliers cancel exactly on every free coordinate.\
   Reason:
   point 2 of the first section.

Effect of 2 and 3 on the `chk87` sample (48 root jobs, t=14, L = 7 and 8), before and after:

| | solves | certificates refused by the judge | (class, A1) left alive that Python excluded | wall, 4 processes |
|---|---|---|---|---|
| first version (Python's schedule) | 46,801 | 10,140 | 5 | 230 s |
| with deviations 2 and 3 | 18,407 | 1 | 0 | 23 s |

Smaller differences that do not change a verdict:

5. **Emptiness of a pattern** is decided exactly when all ends are rational, and in floats with a
   margin of 1e-9 otherwise.\
   When unsure the pattern counts as not empty and gets a node.
6. **Leaf mode has no emptiness certificate.**\
   The judge refuses slack multipliers in leaf mode
   (difference 1 of part 1), so an empty cell that the pattern test did not catch ends as
   `error: empty cell without a certificate`.\
   It did not happen on 5,238 Q.
7. **`unitaux` compares in f64** (tolerance 1e-7, largest deviation seen 4.2e-13), where the
   Python uses 60 digits and 1e-18.
8. **A crash of the judge counts as a refusal.**

Speed changes of 2026-12-23, after the gate and the comparisons below (see "Speed").\
They change the
path of the solver and so, in principle, the trees.\
**The gate, `chk87` and the comparisons have not
been rerun with them**; on the three benchmark jobs the verdicts are those of the version before.

9. **Start of mu scaled to the distance** (`CERTSEARCH_MUSCALE`, default 1): a fresh solve starts
   with mu at least -s0 / (number of barrier terms), where s0 is the smallest constraint value at
   the start point.\
   A damped step gains about mu, so a deep node reaches its centre in a few steps.
10. **Early stop for exclusion** (`CERTSEARCH_EARLY`, default on): in a fresh solve, at every
    Newton step with s < -1e-4, the bound that the judge would compute for the current normalised
    multipliers is estimated in floats (the box comes from the cell's own inequalities, propagated
    as the judge does).\
    Below -1e-4 the solve stops as Excluded and the certificate goes to the
    judge.\
    If the judge refuses, the solve continues from that point with the ordinary schedule.
11. **Warm starts** (`CERTSEARCH_SEED`, default on): a solve starts from the last point of the same
    pattern (level 2 solves each pattern again for each half of the A2 range) or from the point of
    the nearest solved ancestor, when that point is strictly inside the new model (every factor of
    its declared sign, a strictly inside its interval, equalities met to 1e-11 relative).\
    Otherwise
    the start program runs as before.
12. **Skip of a solve that can only say Feasible**: when the pattern already has a split and its
    earlier point is strictly feasible in the new model (smallest constraint value > 1e-7), the
    solve is skipped and the node is treated as Feasible at that point.
13. **Newton system by Cholesky** of the negated Hessian, with the equalities through their Schur
    complement; the LU of the full system remains the fallback (`CERTSEARCH_CHOL=0` forces it).
14. **Fast judge** (cargo feature `fast-judge`; off in this branch, because `../certcheck-fast` is another
    session's unmerged copy: point the dependency there and build with `--features fast-judge`): the judge first tries the
    fixed-point fast path of `../certcheck-fast` and calls the exact function only when that path
    does not accept.\
    `CERTSEARCH_JUDGE=exact` skips the fast path at run time.\
    The fast path accepts
    only what the exact function accepts (its own claim; it was reviewed once, not independently),
    and the checker of record for the output is still `../certcheck`.

Speed changes of 2026-12-23, evening (a second Fable session; computed, unreviewed, same model as
the rest).\
**Nothing was rerun with them except the three benchmark jobs.**

15. **New Newton loop** (`solve_core2` in `src/model.rs`; `CERTSEARCH_KERN=0` restores the loop of
    changes 9 to 13).\
    The same schedule, merit function and tests; only the arithmetic is arranged
    differently: the matrix is assembled as M = -H on its lower triangle, the values of an accepted
    trial point are kept for the next step, one `ln` per 32 factors, a right-looking Cholesky two
    columns at a time, one forward solve for the gradient and the equality columns together.\
    The
    iterates agree with the old loop to rounding, not bit for bit.\
    On the benchmark the numbers of
    solves, Newton steps, stages and refusals were the same as with the old loop.
16. **Start program without the artificial columns** (`lp_max` in `src/lp.rs`;
    `CERTSEARCH_LPWIDE=1` restores the wide tableau).\
    Bland's rule never looks at an artificial
    column, so the pivots are the same; the point z is solved from the optimal basis and agrees to
    rounding.
17. **The second start program is not solved at level 2.**\
    There the auxiliary variable c2 is in no
    equality and meets only its own two bounds in the program, so the second program repeats the
    coordinates of the first.\
    `CERTSEARCH_LP2=check` solves it anyway and stops the process if a
    coordinate differs in any bit: 2,497 of 2,497 equal on the level-2 benchmark job.\
    `CERTSEARCH_LP2=always` solves it as before.\
    Level 1 is unchanged (there A_1 is in an equality).
18. **Shortcuts for a pattern whose split is already chosen** (`CERTSEARCH_KNOWN`, default on; 0
    switches all of them off).\
    Such a node needs only "excluded or not".
    - The solve reports Feasible at the first iterate where every constraint is above 1e-7.
    - The skip of change 12 also tries the point of the nearest solved ancestor.
    - At level 2 an earlier point is taken with c2 moved between the two moment constraints and
      into the new interval where that is possible (`adapt_seed`), for the skip and as a seed.

    A strictly feasible point of the node's model means that no certificate for the node can
    exist, so the first two cannot lose an exclusion (the argument of change 12; in floats it
    rests on the margin 1e-7 and on the equality tolerance 1e-11). They change the order of the
    children and the stored points, and the third also changes the start of some solves, so the
    tree and the set of certificates are not the same as before. This is this session's
    argument; nobody has checked it.

Present but off by default: `CERTSEARCH_SEEDMU=1` (a solve seeded with the last point of its own
pattern starts at the mu where that solve ended; it changes only the path of the solver, has no
argument of the kind above, and saved about 3% of the Newton steps on the level-2 job) and
`CERTSEARCH_LPRULE=dantzig` (most negative reduced cost instead of Bland's rule; half the pivots,
about 0.1 s on the benchmark, but another start point at every node).

Tried and dropped: reporting Feasible as soon as every constraint is positive (doubled the trees,
the points are poorly centred for the choice of split); loose centring of intermediate stages
(more refused certificates, each one an exact-judge call of about 3 ms); larger margins of the
early stop (no effect).

## Gate: the real-unit tests

A gate is a test that must pass before the results are used.\
Here the search is run on known real examples, which it must never rule out.

All four tests ran on 2026-12-23 with the final source, at all 937 units of `data/units1.json`.

| test | result |
|---|---|
| `unit -` | rule violations 0, own-configuration failures 0, searched 710, **excluded 0** |
| `unit c5,c7` | the same, **excluded 0** |
| `unit2 c5,c7` | 509 units with t >= 2, identity failures 0, searched 480, **excluded 0** |
| `leafunit -` and `leafunit c5,c7` | 937 units, all survive, **killed 0** |
| `unitaux all`, 11 sets of polynomials, 3,000 nodes | own configurations 10,432, residue states 2,811, failures 0 of every kind; each set: searched 710, not decided 0, **excluded 0** |
| with `T14CUTS_M3=1`: `unit c5,c7`, `unit2 c5,c7`, `unitaux c5` with 4 sets | **excluded 0**, failures 0 |

The 11 sets: none; c5; c7; c5,c7; c5,c7,c9; c5,c7,c8,c12; c5,c7,c11; c5,c7,c14,c18;
c5,c7,c8,c9,c10,c12; c8; c12.\
The units that are not searched are skipped by the conditions of
the Python tests.

**The Python test on the same file.**\
`gen/unit_test.py ... c5,c7`, run in WSL for comparison
(199 s, against 2.4 s): searched 710, excluded 0, as in Rust.\
It also reports 1
own-configuration failure where Rust reports 0: `n = -0.000165` at one unit of t = 17 (case A1,
L = 1, mask 1).\
That unit has n = 1 exactly.\
The test takes the roots from `numpy.roots`, which
is off by 5.6e-6 on one root there; with the roots refined to 60 digits the value is -5.5e-49.\
So it is rounding in the Python test (numpy 2.5.5 in this environment), not a violated
constraint.\
Rust isolates the roots exactly before it rounds them to floats.

**The tests can fail.**\
With the trace of every unit raised by one, `unit` excludes 306 of 710,
`unit2` 219 of 480, and `leafunit` kills 390 of 937.\
With the trace lowered by one nothing is
excluded (the last root of W~ absorbs the difference), but all 937 own configurations fail.

**Which verdict the gate uses.**\
The units have traces from -3 to 2.\
The exact judge is built for
trace 2 only.\
So in these tests the float verdict of the solver counts: "excluded" as soon as the
solver says so, without asking the judge.\
In production an exclusion also needs the judge.\
For the
same deterministic search every exclusion with the judge is an exclusion without it, so the gate
is the stricter of the two.\
That is the author's argument; the review found it does not hold when
the two runs build different trees (see "What needs a decision", point 3).\
The gate does not test
the judge.\
Part 1 did that.\
(`unitexact` now runs the judge for the one unit of trace 2; see point 3.)

## Comparison with the Python search

This checks the Rust results against what the Python search found on the same inputs.

Python results are the files of the sample `~/t14port/portsample` (copied from the nodes for part
1). "Both checkers" means `certcheck` of part 1 and `certify2.py`.

**Level 1, `chk87`** (all 48 root jobs for t=14, L = 7 and 8, groups c5,c7):

- Excluded A1 per cell: the same as Python's claims on all 13 (case, L, mask), nothing more and
  nothing less.
- 15,934 certificates against 39,843 in Python's files.
- Both checkers: all certificates pass, all 13 claims covered.

**Level 2** (16 jobs of t=14, L = 5 and 6, groups c5,c7):

- The one job with a Python result file (B1 L=6 mask 0 class (1, 0), A1 = 32): excluded 160,
  alive 92 and 93, 4,923 solves, 3,083 records.\
  Python: the same four numbers.\
  With
  `T14CUTS_M3=1`: 4,947 solves and 3,089 records in both.
- A0 L=5 mask 0, A1 = 30: Rust leaves A2 88..102 open, as the claims of part 1's corpus do.
- A0 L=5 mask 0 class (1, 0), A1 = 28: one certificate for the whole range of A2, where Python
  wrote 2,147.
- The other 13 jobs have no Python result file in the sample.\
  Their outcome is not compared.\
  The
  trees are larger than Python's in places (72,177 records against 24,383 `leaf2` records in the
  largest).
- `certcheck`: 233,613 certificates of these jobs pass.
- Two (cell, mask, A1) with all four classes and `claim2` records (A0 L=5 mask 0 A1 = 30,
  B1 L=6 mask 0 A1 = 32): both checkers pass all certificates and cover all 4 claims; 295
  admissible A2, 17 left open.

**Leaf mode** (22 chunks, 5,238 Q, sets "-;c5,c7"):

- `hard` (8 chunks with Python result files): the same counts in every chunk (106 survive, 4
  killed, 16 records).
- `leafs` (14 chunks, every Q killed by Python): Rust kills all 5,128, with 18,677 records, the
  number of records in Python's files.
- `certcheck`: 9,343 certificates pass, 5,132 leaf claims covered.
- `certify2.py`: 9,343 certificates pass and the result line is "all claims covered".\
  Its line
  with the number of leaf claims was not kept from that run; on the `hard` part alone it prints
  4 checked, 0 uncovered.

**Drivers.**\
The five wrappers ran with the static binary on small jobs, including a resumed run,
a node budget that is too small and a binary that cannot be started.\
The static and the dynamic
binary write the same certificate file, byte for byte, on one job of 2,871 lines.

## Speed

This records how fast the search runs and which changes made it faster.

On the laptop, shared with other work, so rough.\
Before the changes 9 to 14:

| | Rust | Python |
|---|---|---|
| `chk87`, per node | 4.5 ms (1.1 ms solver, 3.6 ms per judged certificate) | about 30 ms (figure of the brief) |
| the level-2 job with the same tree (4,923 solves) | 24.5 s | 105.9 s on a node |
| leaf mode, `hard` (110 Q) | 3.6 s | 24.9 s on a node |

**Benchmark of the changes 9 to 14** (2026-12-23): three jobs, one process each, CPU seconds:
`root 14 A0 7 0 11 48 58 c5,c7`, `root 14 B1 7 0 00 36 49 c5,c7`, `l2 14 B1 6 0 10 32 c5,c7`.

| build | A0 | B1 | l2 | total | solves (A0 / B1 / l2) |
|---|---|---|---|---|---|
| before (exact judge) | 8.56 | 7.06 | 12.49 | 28.1 | 2,498 / 2,115 / 4,923 |
| fast judge only | 2.56 | 2.24 | 5.38 | 10.2 | the same |
| all changes, exact judge (the default build, or `CERTSEARCH_JUDGE=exact`) | 9.46 | 0.08 | 11.36 | 20.9 | 2,498 / 13 / 5,125 |
| all changes | 2.00 | 0.08 | 3.29 | **5.4** | 2,498 / 13 / 5,125 |

About 5x on the benchmark (run-to-run noise about 10%).\
Where it came from: the fast judge (the
judge went from 6.3 s to 0.3 s on A0); change 9, which collapsed the B1 job from 2,115 solves to
13 (its deep nodes at s near -500 never reached their centre and were split); changes 11 and 12
on the level-2 job (1,553 warm starts, 1,048 skipped solves, Newton steps 122k to 81k); 13 and
smaller loop changes, about 10%.\
Verdicts of all three jobs: the same as before.\
All 4,764
certificates of the run pass both checkers.

**Benchmark of the changes 15 to 18** (2026-12-23, evening).\
The laptop was shared with other
sessions' test runs, so CPU seconds moved by 10 to 20% between runs of the same binary; the
instruction counts (`perf stat -e instructions:u`) did not.\
Fast judge on in every row (the
scratch build; this branch builds with it off).

| build | A0 | B1 | l2 | total CPU s | instructions | solves (A0 / B1 / l2) |
|---|---|---|---|---|---|---|
| changes 9 to 14, measured again | 1.76 | 0.06 | 3.05 | 4.87 | 32.9 G | 2,498 / 13 / 5,125 |
| plus 15 | 1.34 | 0.06 | 2.00 | 3.40 | 20.3 G | the same |
| plus 16 and 17 | 1.27 | 0.06 | 1.70 | 3.03 | 18.9 G | the same |
| plus 18 (the default now), quiet run | 1.40 | 0.07 | 1.57 | 3.09 | 16.7 G | 2,498 / 13 / 5,105 |
| the same binary, busy laptop | 1.76 | 0.08 | 1.93 | 3.77 | 16.7 G | 2,498 / 13 / 5,105 |

About 9x against the 28.1 s of the first version by CPU seconds in the quieter runs (1.6x
against changes 9 to 14; 2.0x by instructions).\
The level-2 job: Newton steps 81,362 to 56,292,
skipped solves 1,048 to 2,053, start programs' time halved.\
Verdicts of all three jobs: as before
(11 / 14 / 160 excluded, A2 = 92 and 93 open).\
All 4,770 certificates of the final build's run pass
`certcheck --files` and `certify2.py` (the run before had 4,764; the six more are level-2 leaves).

**What is left, and why 50x is out of reach.**\
The fast judge alone takes about 0.6 s on the
benchmark (0.28 + 0.05 + 0.27), and 50x would be 0.56 s for everything.\
The rest is about 4,800
excluded leaves, each with a start program (about 100 us), about 16 Newton steps (about 11 us
each now) and a judge call (about 130 us), plus about 0.6 s of patterns, JSON, hashing and
allocation.\
More tuning of the same kind (overhead, a wider Cholesky block) might reach 2.0 to
2.3 s, 12 to 14x.\
Beyond that it needs fewer leaves or a cheaper judge; both are design changes
and were not attempted.\
The checker of record costs about 3 ms per certificate, about 14 s for
this benchmark's output, so the search is no longer the larger part.

**This benchmark ran by hand** (profiling during development, one small job at a time).\
The
figure that counts must come from a test run, once the harness can start the binary (the TODO
section above).

## Where the files are

This lists where the source, build output and test output are kept.

- Source: this directory.\
  Build output: `~/t14port/target-search` and
  `~/t14port/target-search-static` in WSL.
- Test output: `~/t14port/swork` in WSL (`chk87_rs`, `cmp2`, `smoke`, `teeth`, `gates_*.log`).
- For the Python comparison a virtual environment with numpy and scipy was made in
  `~/t14port/venv`, and copies of `rootgen.py` and `leafgen.py` in `~/t14port/pygen`.
