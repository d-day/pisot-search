# `certsearch`: certificate search in Rust (part 2 of `ops/PORT_BRIEF.md`)

`certsearch` is a Rust port of the float certificate search (`gen/rootgen.py` and `gen/leafgen.py`) that writes exclusion certificates for `certcheck` and `certify2.py`.\
Status: **computed, unreviewed.**

The search proves nothing on its own; only certificates accepted by an exact checker count.\
Written on `2026-12-23` by a Fable session (same model family as the derivation and checkers), so a model-independent review (`hard-opus` or ASTRA) is still needed before any result becomes a cap.

## Terms

These short names appear throughout the search modes, suites, and solver deviations below.

| Term | Meaning |
| :--- | :--- |
| Exact judge | Embedded `certcheck` library that validates each candidate certificate before `certsearch` accepts an exclusion. |
| Real-unit gate | Safety test running the search on 937 known real Pisot units (`data/units1.json`), which must never be excluded. |
| Level 1 / Level 2 | Level 1 splits boxes over the first coefficient `A_1`; level 2 splits surviving `A_1` further over `A_2`. |
| `fin` / `parity` / `compare` | Managed program-job suites in `suite.py` for post-search retries, Python-vs-Rust claim checks, and targeted job comparisons. |
| Warm start | Seeding the Newton solver from a previously solved point of the same pattern or nearest solved ancestor. |

## Summary status

On by-hand WSL laptop runs (not yet full test runs), the real-unit gate passed all 937 units (`0` excluded, `0` killed) and reproduced Python's exclusions before speed changes 15–18.

Leaf mode has not been re-run since the Newton loop changed.\
One node takes ~4.5 ms on the laptop (vs ~30 ms quoted in the brief for Python, not measured here).

An independent Opus code review (`2026-12-24`) found no route for an unsound float exclusion to count without the exact checker (it can only trigger a loud `UNCOVERED` in `certify2.py`).

It flagged pre-default fixes: partial files and orphaned processes after crashes, `redo_errors.py` mixing engines, gate skipping the exact judge, and missing claim-level parity (`certify2.py` stays final checker; math still needs ASTRA).

Nothing in `pisot-search` was changed during the port, no batch was run, and no node was started during initial development.

## What needs a decision or a reviewer

These six open items must be settled before treating `certsearch` results as proven.

| # | Open issue | Details and current state |
| :--- | :--- | :--- |
| 1 | Rust closes branches earlier than Python | Example: `t=14 A0 L=5 mask 0 A1=28` took 4,038–5,902 level-1 records per class plus 2,147 level-2 records in Python, but closes in 4 level-1 records (bound `-0.32` or lower) in Rust, accepted by both checkers (caused by deviation 2: Python solver stalls). New exclusions need the same review as the rest. |
| 2 | Exact-zero bound difference between checkers | Difference 8 in [`../certcheck/README.md`](../certcheck/README.md): Rust accepted a `0` bound that `certify2.py` refused (`+1.9e-29`). Search now avoids writing those (deviation 4), but the checker difference remains. |
| 3 | Gate uses float verdict, not exact judge | Independent review (`2026-12-23`) rejected the claim that float-only is strictly stronger (even with `CERTSEARCH_SEED=0`), because splits are cached on first visit (`search.rs:239-246, 384-386`), refused subtrees change visit order, and `accept`/emptiness/retry code never runs. `unitexact` + `unitexact-c5c7` + `control-trace-all2-unitexact` partially address this, but `data/units1.json` has only 1 trace-2 unit (traces `-3`: 471, `-2`: 352, `-1`: 106, `0`: 6, `1`: 1, `2`: 1), so the gap stays open until more trace-2 units exist. |
| 4 | Initial runs were by-hand in WSL | `AGENTS.md` (`fc4618b`, `2026-12-23`) requires grid searches/checks to run on the dashboard via `test.sh` or jobs; early laptop numbers are dev checks only. Binary still flushes at job end without mid-job progress lines. |
| 5 | Speed changes 9–18 came after comparisons | Warm starts (changes 9–14) and evening session changes 15–18 alter solver paths and tree order (`5,125` to `5,105` solves on benchmark; leaf mode never re-run with new Newton loop). Gate, `chk87`, level-2, and leaf mode must be rerun as test runs both with default settings and `CERTSEARCH_SEED=0`. |
| 6 | Independent code review (`hard-opus`, `2026-12-23`) | Found no route to write an unjudged certificate or turn NaN/error into exclusion. **Open:** `check-bench` checks certificates only (0 claims checked; float-excluded patterns need claim checks via `certcheck --l2-report` / `collect.py`); minor `leafunit-*-seed0` duplication, `QCtx::new` reported as "invalid", leftover `deploy.sh`/`drivers/rs_*.py`; `certcheck`, known-split argument, `collect.py`, and leaf coverage unreviewed. **Fixed:** Rust error records now emit the full range as `error ...` survivors (`src/main.rs` has 2 tests; Python driver still uses old format, so readers must check `err`); suite pass/control/clean-dir checks tightened in `PR #194`. |

## Where this stands on the exclusion map

`certsearch` adds no new exclusion of its own to the map; it closes the same branches faster (e.g. `t=14 A0 L=5 A_1=28` at level 1 instead of level 2).

Sweep stages target more blocks, but none counts until claims are built and verified ([`docs/EXCLUSION_LIBRARY.md`](../../docs/EXCLUSION_LIBRARY.md); stripes and dots mark work in progress).

Sweep stage 1a (nearly closed squares and level 2 at `t=14`):

![Sweep stage 1a](../../docs/images/exclusions/sweep-1a.png)

Sweep stage 1b (`t=15` at `L=2..6`):

![Sweep stage 1b](../../docs/images/exclusions/sweep-1b.png)

Stage branches (`runs/sweep-*`) are never merged; their squares are tracked in `analysis/exclusion_library/sweep_snapshot.json`.

## Running it under the harness (program job)

All cluster searches and checks run through program jobs (`docs/JOBS.md`, "Program jobs"), never by hand.\
`suite.py` builds `certsearch` and `certcheck` from the target commit with `rust/build.sh` and runs the selected suites step by step.

```bash
git push origin HEAD:runs/certsearch-gate-1        # run branch; never merged
python3 cluster/ops/job.py start certsearch-gate-1 --code runs/certsearch-gate-1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers}" \
    --what "..." --learn "..." --series "..."      # plain English, see docs/JOBS.md
python3 cluster/ops/job.py list                    # progress; `show` prints S3 address
```

### Default suite steps

This table defines every step in the default gate-and-benchmark run and its exact pass rule.

| Steps | What it runs | Passes when |
| :--- | :--- | :--- |
| `selftest` | Cut-point table and linear program self-check | Exit `0`. |
| `unit-*`, `unit2-*`, `leafunit-*`, `unitaux-all`, `m3-*` | Real-unit gate on all 937 units in `data/units1.json` | Exit `0`, all violation counts `0`, summary shows real counts (937 units; 710 or 480 searched; <= 2% undecided). |
| `...-seed0` | Full gate rerun with `CERTSEARCH_SEED=0` (warm starts off) | Same pass criteria. |
| `unitexact-*` | Exact-judge search (`certcheck`) on trace-2 units (**1 unit only**, see item 3) | Exit `0`, summary names 1 trace-2 unit of 937, >= 1 level-1 searched, 0 errors, 0 excluded. |
| `control-trace-*` | Gate with every unit's trace shifted up or down by 1 | Gate **fails** (exit `1` after summary line). |
| `control-trace-all2-unitexact` | Exact-judge step on 1/10 of units with all traces forced to 2 | Exit `1` after summary line with >= 1 excluded (first node run confirms). |
| `bench-*` | Three jobs (`A0 L=7`, `B1 L=7`, level-2 `B1 L=6`), with and without `CERTSEARCH_SEED=0` | Excluded counts `11`, `14`, `160` and survivors none, none, `[92, 93]` (matches `2026-12-23` runs). |
| `check-bench*` | Verifies every benchmark certificate with `rust/certcheck` | All pass and count matches result files (**certificates only, no claims**; see item 6). |

### Operational notes for `suite.py`

| Aspect | Detail |
| :--- | :--- |
| Node prerequisites | Needs `m4`, `gcc`, `make`, and `curl` for GMP (`cluster/node/bootstrap.sh` installs them on new nodes; older nodes like `aws-east1` on `2026-12-23` fail 3× to `GIVEN UP` until installed via `sudo apt-get install -y m4 gcc make curl` and retried with `job.py start <id> --retry`). |
| Output files (`{out}`) | Flushed `rows.jsonl`, `logs/<step>.log`, and `summary.json` (`PASSED`/`FAILED`, binary SHA-256s, commit from `program.json`). `FAILED` still exits `0` so the runner does not loop retries. |
| Progress and resume | Prints progress every ~60 s (first row `selftest` in seconds); stopped jobs keep rows and skip completed steps (including failed ones). |
| Dashboard (`PR #197`) | Benchmark jobs light up `t=14` cells `A0 L=7`, `B1 L=7`, `B1 L=6` (green when both bench and check rows exist, red on failure); box shows step counter, current step, ETA, and verdict via `Feed` beside `{out}` (not yet seen on live page). |
| Abandon rule | Any step over 30 min (`--step-min`) is killed and fails; first 32-core run took 27 s suite time plus a few minutes for initial Rust install/build. |
| Not covered | Comparisons needing `~/t14port/portsample` (`chk87`, 16 level-2 jobs, 22 leaf chunks) and `fast-judge` feature builds stay open. |
| Unit tests | `python3 -m unittest analysis.test_certsearch_suite` (stub binaries; part of `make test-analysis`). |

### Parity run (`--suites parity`)

This suite compares Python and Rust end to end at claim level on the same jobs, as requested by the code review.\
Start it explicitly:

```bash
python3 cluster/ops/job.py start certsearch-parity-1 --code runs/certsearch-parity-1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers} --suites parity --step-min 120" \
    --what "..." --learn "..." --series "..."
```

| Aspect | Detail |
| :--- | :--- |
| Steps | `parity-prepare` (shared `parity/lib` with `rootgen.py`, `certify2.py`, `recheck.py`) → `parity-<engine>-root` (8 jobs per engine: all 4 mask-0 classes of `A0 L=7 A1 48..58` and `B1 L=7 A1 36..49` via `drive2.py`/`rs_drive2.py`) → `parity-<engine>-l2` (`B1 L=6 class 10 A1=32`) → `parity-<engine>-claims` (`gen/collect.py`) → `parity-<engine>-check` (`recheck.py`/`certify2.py`) → `parity-compare` (`parity/compare.json`). |
| `PARITY PASSED` criteria | Same `certify2.py` (identical SHA-256) passes both engines with 0 failed certificates and 0 uncovered claims; 0 job errors; every `A1` and level-2 `A2` excluded by Python is also excluded by Rust (Rust-only `A1` are listed for human review, not failed). |
| Dashboard | Shows `t=14` cells `A0 L=7`, `B1 L=7`, `B1 L=6` (done only after both engines finish) plus current step and ETA. |
| Limits | Level 2 is checked as certificates only (no whole-cell level-1 survivors for claims); 3 jobs are a small sample of ~2,000 cells; fallback and push passes are not run. |
| Time and tests | Python windows are the slow part (28–3,300 s root, ~105 s level 2 on `2026-12-23`, hence `--step-min 120`). Tests: `python3 -m unittest analysis.test_certsearch_parity`. |

### Fin run (`--suites fin`)

This suite runs the post-search `ops/fin.sh` retry-and-check sequence for `t=14` on a copy of `RESULTS_DIR`, leaving the original untouched.

```bash
python3 cluster/ops/job.py start certsearch-fin-1 --code runs/certsearch-fin-1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers} --suites fin \
    --results RESULTS_DIR --windows WINDOWS_FILE --limit-min 60" \
    --what "..." --learn "..." --series "..."
```

| Aspect | Detail |
| :--- | :--- |
| Steps | `selftest` (skipped for `--engine python`) → `fin-prepare` (copies results, shared `rootgen.py`/`certify2.py`/`recheck.py`, checks engine) → `fin-redo` (`gen/redo_errors.py`) → `fin-fallback` → `fin-push` (`L >= --lmin`, default `7`; `--sets -` skips) → `fin-claims` (cleans cut-offs, runs `gen/collect.py`) → `fin-check` (`recheck.py` over all certs and claims). |
| Time budget | `--limit-min` (default `60`) is shared across `fin-redo`, `fin-fallback`, and `fin-push` (tracked in `OUT/budget_spent.json` across resumes). Timeout kills the full search process tree, cleans cut-offs, restores unreached redo inputs, marks remaining search steps `PARTIAL`/`incomplete` (`SEARCH INCOMPLETE`), and still runs `fin-claims` (30 min) and `fin-check` (`--check-min`, default `120` min; `fin-prepare` gets 120 min). |
| Engine pinning | `--engine rust` (default) pins the binary SHA-256 at `fin-prepare`; `--engine python` uses `gen/`. Fails closed with no fallback and strips search-altering env vars (`T14CUTS_LMIN`, `LMAX`, `FBQUICK`, `ONLY`, `L2OUT`, `SUFFIX`, `M3`, `CERTSEARCH_*`). Mixing Python root results with Rust retries is fine because `certify2.py` checks every certificate independently. |
| Dashboard & limits | Lights up all `t=14` cells of `WINDOWS_FILE` (done together at end; ETA is rough because `fin-check` dominates). Retries survivors only, stops at `t=14`, and `PASSED` means the exact check passed on the copy (check `incomplete` for search completeness). |
| Tests | `python3 -m unittest analysis.test_certsearch_fin` (41 tests; 12 require POSIX). |

### Compare run (`--suites compare`)

This suite runs selected `t=14` retry jobs through both engines side by side to check whether Python and Rust fail on the same jobs in the same way.

```bash
python3 cluster/ops/job.py start certsearch-compare-1 --code runs/certsearch-compare-1 \
    --workdir rust/certsearch --program "suite.py {out} --workers {workers} --suites compare \
    --results RESULTS_DIR --limit-min 60" \
    --what "..." --learn "..." --series "..."
```

| Aspect | Detail |
| :--- | :--- |
| Inputs & options | Reads `RESULTS_DIR` read-only. `--jobs` takes `CASE:L:MASK:CLASS:A1` separated by `;` (default: the 7 jobs that errored in the first `fin` run — 5 node-limit, 2 empty-cell-without-cert). `--compare-engines rust\|python` runs one engine; `--maxnodes N` (with `--sets`, default `fin.sh`'s 3 sets) runs push driver instead of 60,000-node retry driver. |
| Steps | `selftest` → `compare-prepare` (per-engine trimmed copies with no prior retry records) → `compare-rust` (SHA-256 pinned) → `compare-python` → `compare-report` (per-job/engine outcome, seconds, per-set nodes, and diffs). |
| Time, dashboard & limits | Two engine steps share `--limit-min` (`PARTIAL` on timeout); dashboard shows step counter only. Certifies nothing (no `certify2.py`), does not compare node counts directly (engines count differently), and `PASSED` only means both ran and wrote the report (read last line of `compare-report`). |
| Tests | `python3 -m unittest analysis.test_certsearch_compare`. |

### Remaining harness checklist

| Item | Status | Notes |
| :--- | :--- | :--- |
| Harness run type for external tool | Done | Program job + `suite.py`. |
| Binary mid-job streaming & progress | Open | Needed before long multi-`A1` level-2 jobs run under harness. |
| Resume inside a job | Open | Currently resumes at whole-step granularity only. |
| Legacy `drivers/rs_*.py` | Open | Unused by `suite.py`; decide whether harness replaces them. |
| On-node build | Done | Built from commit by `rust/build.sh`. |
| Checker under harness | Done | `test.sh --certs` (`PR #191`) plus suite self-checks. |
| Repeat gate as test run | Done (needs rerun for `unitexact`) | Ran as `certsearch-gate-1` on `aws-east1` (`2026-12-23`, `a3ed928`): 30/30 steps passed in 27 s suite time (computed, unreviewed); 33 steps since `unitexact` added (not yet run on node). |
| Repeat Python comparisons as test runs | Open | `chk87`, level 2, leaf mode need `portsample` in repo or on node first. |
| Record notable run | Open | Save screenshot or GIF in `docs/assets/`. |

## Layout

This table maps each Rust source file to its responsibility.\
No code is shared with `../certcheck`; the checker is linked as a library (`src/lib.rs`, four `pub mod` lines) and called only in `judge_root` and `QJudge` (`src/cert.rs`) to accept or refuse finished certificates.

| Part | File | Responsibility |
| :--- | :--- | :--- |
| Points | `src/pts.rs` | 23 auxiliary polynomials, exact-isolated then bisected float roots, cut-point order, exact helpers (resultant, evaluation). |
| Patterns | `src/pat.rs` | Cells, `rules`, patterns, boxes, cell inequalities, constraints, split children, `qlabels`, level-2 ranges. |
| Linear program | `src/lp.rs` | Dense two-phase simplex (Bland's rule) for start points and emptiness multipliers. |
| Model | `src/model.rs` | `FModel`: concave program of one node and log-barrier Newton solver. |
| Certificates | `src/cert.rs` | Rounding to `2^-44` / `2^-40` grids, emptiness candidates, record format, and judge call. |
| Search | `src/search.rs` | `Search` (level 1) and `Search2` (level 2): `node`, `under`, `decide`, residue splits, rational cuts. |
| Leaf mode | `src/leaf.rs` | `LeafSearch` for a known polynomial $Q$. |
| Real-unit tests | `src/units.rs` | Ports of `unit_test.py`, `unit_test2.py`, `unit_test_aux.py`, and `leaf_unit_test.py`. |
| CLI | `src/main.rs` | Single-job command-line entry point. |
| Drivers | `drivers/rs_*.py` | Wrappers matching the Python drivers' arguments and output formats. |

## Build and run

Use these commands in WSL to compile and deploy `certsearch`.\
The `2026-12-23` static binary has SHA-256 `324a6459ca6628615a128c17c0bea80c791f35bc22bca5b7ccd354c4fea95486` and is on no node.

```bash
cd rust/certsearch && cargo build --release
# static binary for nodes:
RUSTFLAGS='-C target-feature=+crt-static' cargo build --release --target x86_64-unknown-linux-gnu
bash rust/certsearch/deploy.sh <cluster>    # copies binary and drivers to ~/t14port/drivers/
```

### Subcommands

`CLS` is two digits (`11`, `10`, `01`, `00`) and `GROUPS` is a comma list or `-`.\
Output filenames and fields match the Python drivers plus a `stats` field (solver time, judge time, refused certificates).

```bash
certsearch root T CASE L MASK CLS LO HI OUTDIR [MAXNODES] [GROUPS]   # one job of drive2.py
certsearch one  T CASE L MASK CLS A1 OUTFILE MAXNODES GROUPS         # one attempt of fallback.py / push.py
certsearch l2   T CASE L MASK CLS A1 OUTDIR MAXNODES GROUPS          # one job of drive_l2.py
certsearch leaf JOB.json                                             # one chunk of leafdrive.py
certsearch unit | unit2  UNITS.json [GROUPS] [I N]                   # real-unit tests
certsearch unitaux UNITS.json POLYS [SETS [MAXNODES [I N]]]
certsearch leafunit UNITS.json [GROUPS]
certsearch unitexact UNITS.json [GROUPS [I N]]                       # exact-judge search, trace-2 units only
certsearch node FILE.json                                            # diagnostics for one node
certsearch selftest
```

### Environment switches and drivers

Key switches: `T14CUTS_M3=1` enables residue splits, `T14CUTS_L2OUT` redirects level-2 output, `CERTSEARCH_THREADS` (default `4`) sets real-unit test threads, `CERTSEARCH_TRACE=1` logs every Newton step on `stderr`, and speed switches (`CERTSEARCH_SEED`, `_KERN`, `_KNOWN`, `_SEEDMU`, `_LPWIDE`, `_LP2`, `_LPRULE`, `_JUDGE`, `_MUSCALE`, `_EARLY`, `_CHOL`) are detailed in "Deviations" below.

Drivers (`drivers/rs_drive2.py`, `rs_fallback.py`, `rs_push.py`, `rs_drive_l2.py`, `rs_leafdrive.py`) use `$CERTSEARCH` or sibling `certsearch`, list jobs via `certify2.classes`/`certify2.rules`, leave `gen/` untouched, and feed `collect.py`, `collect_l2.py`, and `recheck.py` unchanged.

### Driver safety and `T14CUTS_ENGINE` switch

Reviewed `2026-12-24`; covered by `analysis/test_certsearch_drivers.py` and `analysis/test_certsearch_engine.py`.

| Mechanism | Behaviour |
| :--- | :--- |
| Process cleanup | Binary runs in its own process group and dies on driver `SIGTERM`/`SIGINT` (`close.sh`'s `pkill -f drive2.py`) and on Linux `SIGKILL`. |
| Crash atomicity | If the binary dies before writing its result, the driver deletes the certificate file and writes a clean error record so `clean_partial.py` never keeps truncated files. |
| Startup log | Prints binary path, SHA-256, and every set `CERTSEARCH_*` / `T14CUTS_*` variable. |
| `T14CUTS_ENGINE` | Read only in `analysis/root_coordinate_cuts/gen/engine.py`: `rust` (default if unset/empty) or `python`; anything else is refused. Used by `fin.sh`, `fin2.sh`, `close.sh`, `redo_errors.py`, and `ops/jobs.md`. |
| Fail-closed & pinning | Refuses to fall back if the chosen engine is unavailable; requires a 64-hex SHA-256 pin (`T14CUTS_RS_SHA256` or sibling `certsearch.sha256` written by `deploy.sh`) and passing `selftest`. `T14CUTS_RS_ALLOW_UNPINNED=1` allows dev runs (logs `NOT PINNED`). |
| Atomic deploy & lookup | `deploy.sh` writes a temp file, checks SHA-256 and `selftest`, then replaces the binary. Lookup order: `T14CUTS_RS_DIR` → `~/t14port/drivers` → `rust/certsearch/drivers`. Set `T14CUTS_ENGINE=python` to redo Python folders; `certify2.py` remains judge for both. |

## What was ported and what was not

This shows which pieces of the Python search exist in Rust and which remain Python-only.

| Status | Components |
| :--- | :--- |
| Ported | `FModel` (start point, solver, missing constraints), `to_cert`, `to_cert2`, `farkas_cert`, `Search` (level 1), `Search2` (level 2, rational cuts, dead set), `LeafSearch`, the 4 real-unit tests, and 5 driver wrappers. |
| Not ported | Level 3 (named in brief, but does not exist in Python or derivation); `Search` survey mode (`collect`, used by `parity_survey.py`); `collect*.py` and `recheck.py` (run unchanged on Rust output). |

## Deviations from the Python

Four behavioral changes alter what the search finds, four small differences do not alter verdicts, and ten speed optimizations (9–18) came after the initial gate and comparisons.

### Core solver deviations (1–4)

| # | Deviation | Reason and effect |
| :--- | :--- | :--- |
| 1 | Own two-phase simplex (`lp.rs`) instead of HiGHS | Multiple LP optima give different start points and trees. |
| 2 | Repeat stalled stage with `4×` larger `mu` (up to 8× per solve) | Fixed solver stalls far from optimum (e.g. `t=14 B1 L=7 mask 0 class (0,0) A1=38`: started at `-756`, reached optimum `-572` in 104 steps vs Python's `-691` in 81 steps). |
| 3 | Re-centring starts from current point | Avoids restarting from LP vertex. |
| 4 | Try exact-cancelling emptiness multipliers first | Same rounding ladder (`64`, `4096`, `10^6`, `2^-40`), but exact-cancelling first to avoid difference 8 in `certify2.py`. |

Effect of deviations 2 and 3 on `chk87` (48 root jobs, `t=14`, `L=7,8`, 4 processes):

| Build | Solves | Judge refusals | `(class, A1)` missed vs Python | Wall time |
| :--- | :--- | :--- | :--- | :--- |
| First version (Python schedule) | 46,801 | 10,140 | 5 | 230 s |
| With deviations 2 and 3 | 18,407 | 1 | 0 | 23 s |

### Minor non-verdict differences (5–8)

| # | Area | Difference |
| :--- | :--- | :--- |
| 5 | Pattern emptiness | Exact when all ends are rational, else float with `1e-9` margin (unsure falls through to a node). |
| 6 | Leaf emptiness cert | None written (judge refuses `kap` in leaf mode); would emit `error: empty cell without a certificate` (0 times in 5,238 $Q$). |
| 7 | `unitaux` precision | Compares in `f64` (tol `1e-7`, max seen `4.2e-13`) vs Python's 60 digits / `1e-18`. |
| 8 | Judge crash | Counts as a refusal. |

### Speed changes 9–14 (`2026-12-23`, after initial gate/comparisons)

Gate, `chk87`, and comparisons have not been rerun with these yet; the 3 benchmark jobs kept identical verdicts.

| # | Change | Switch & detail |
| :--- | :--- | :--- |
| 9 | Scale initial `mu` to distance | `CERTSEARCH_MUSCALE` (default `1`): `mu >= -s0 / barrier_terms` so deep nodes reach centre in a few steps. |
| 10 | Early exclusion stop | `CERTSEARCH_EARLY` (default on): when `s < -1e-4`, estimate judge bound in floats; below `-1e-4` send to judge (continues ordinary schedule if refused). |
| 11 | Warm starts | `CERTSEARCH_SEED` (default on): seed from last point of same pattern or nearest solved ancestor if strictly interior (equalities within `1e-11` rel). |
| 12 | Skip strictly feasible known split | When pattern already has a split and prior point has min constraint `> 1e-7`, skip solve as `Feasible`. |
| 13 | Cholesky + Schur complement | Negated Hessian Cholesky with LU fallback (`CERTSEARCH_CHOL=0` forces LU). |
| 14 | Fast judge (`../certcheck-fast`) | Cargo feature `fast-judge` (off on this branch); `CERTSEARCH_JUDGE=exact` disables at runtime; checker of record remains `../certcheck`. |

### Speed changes 15–18 (`2026-12-23` evening, second Fable session)

Only the 3 benchmark jobs were rerun with changes 15–18.

Off-by-default options: `CERTSEARCH_SEEDMU=1` (reuse ending `mu`, ~3% fewer level-2 Newton steps) and `CERTSEARCH_LPRULE=dantzig` (half the pivots, ~0.1 s saved, changes start points).\
Tried and dropped: early `Feasible` at `> 0` (doubled trees), loose centring (more ~3 ms refusals), larger early-stop margins (no effect).

| # | Change | Switch & detail |
| :--- | :--- | :--- |
| 15 | New Newton loop (`solve_core2`) | `CERTSEARCH_KERN=0` restores old loop; lower-triangle `M = -H`, cached trial values, one `ln` per 32 factors, 2-column right-looking Cholesky, combined forward solve; matches to rounding with identical benchmark counts. |
| 16 | LP without artificial columns (`lp_max`) | `CERTSEARCH_LPWIDE=1` restores wide tableau; same Bland pivots, agrees to rounding. |
| 17 | Skip redundant second LP at level 2 | `c2` is in no equality so second LP repeats first (`CERTSEARCH_LP2=check` verified 2,497/2,497 bit-identical; `always` restores; level 1 unchanged). |
| 18 | Known-split shortcuts | `CERTSEARCH_KNOWN` (default on): exit `Feasible` when all constraints `> 1e-7`, try nearest solved ancestor for skip, and shift `c2` (`adapt_seed`) at level 2. Unreviewed argument (relies on `1e-7`/`1e-11` float margins) and changes tree/certificate set. |

## Gate: real-unit tests

A gate must pass before results are used: the search must never exclude any of the 937 known real Pisot units in `data/units1.json`.\
All runs below ran on `2026-12-23` on the final source before changes 9–18.

| Test | Result |
| :--- | :--- |
| `unit -` | 0 rule violations, 0 own-config failures, 710 searched, **0 excluded**. |
| `unit c5,c7` | Same, **0 excluded**. |
| `unit2 c5,c7` | 509 units with `t >= 2`, 0 identity failures, 480 searched, **0 excluded**. |
| `leafunit -` and `leafunit c5,c7` | 937 units survive, **0 killed**. |
| `unitaux all` (11 sets, 3,000 nodes) | 10,432 own configs, 2,811 residue states, 0 failures; each set 710 searched, 0 undecided, **0 excluded**. |
| `T14CUTS_M3=1` (`unit`, `unit2`, `unitaux c5` × 4 sets) | 0 failures, **0 excluded**. |

The 11 sets are: none, `c5`, `c7`, `c5,c7`, `c5,c7,c9`, `c5,c7,c8,c12`, `c5,c7,c11`, `c5,c7,c14,c18`, `c5,c7,c8,c9,c10,c12`, `c8`, `c12`.

| Gate check | Observation |
| :--- | :--- |
| Python comparison (`gen/unit_test.py ... c5,c7`) | 199 s vs Rust 2.4 s; both 710 searched, 0 excluded. Python reported 1 false own-config failure (`n = -0.000165` on a `t=17 A1 L=1 mask 1` unit with exact `n=1`) from `numpy.roots` (`numpy 2.5.5`, `5.6e-6` root error; 60-digit value is `-5.5e-49`). Rust isolates roots exactly first. |
| Negative controls (trace shifted) | Trace `+1`: `unit` excludes 306/710, `unit2` 219/480, `leafunit` kills 390/937. Trace `-1`: 0 excluded (absorbed by last `W~` root), but 937/937 own configs fail. |
| Verdict caveat | Units span traces `-3..2` while exact judge handles trace `2` only, so gate uses float verdict (see open point 3; `unitexact` tests the single trace-2 unit). |

## Comparison with the Python search

These comparisons used `~/t14port/portsample` before speed changes 9–18.\
"Both checkers" means `certcheck` and `certify2.py`.

| Mode | Scope | Comparison result |
| :--- | :--- | :--- |
| Level 1 (`chk87`) | 48 root jobs (`t=14`, `L=7,8`, `c5,c7`) | Exact same excluded `A1` on all 13 `(case, L, mask)`; 15,934 certs vs Python's 39,843; both checkers pass all certs and cover all 13 claims. |
| Level 2 | 16 jobs (`t=14`, `L=5,6`, `c5,c7`) | `B1 L=6 mask 0 class (1,0) A1=32`: identical `160` excluded, `[92, 93]` alive, `4,923` solves, `3,083` records (`4,947` / `3,089` with `T14CUTS_M3=1`). `A0 L=5 mask 0 A1=30`: same open `88..102`. `A0 L=5 mask 0 class (1,0) A1=28`: 1 cert vs 2,147. Other 13 lack Python files (up to 72,177 vs 24,383 `leaf2` records). `certcheck` passes 233,613 certs; both checkers pass all 4 `claim2` groups (`295` admissible `A2`, `17` open). |
| Leaf mode | 22 chunks (`5,238` $Q$, sets `"-;c5,c7"`) | `hard` (8 chunks): identical `106` survive, `4` killed, `16` records. `leafs` (14 chunks): kills all `5,128` in `18,677` records (exact match). `certcheck`: 9,343 certs, 5,132 claims; `certify2.py`: 9,343 certs, all covered (`4` checked on `hard`). |
| Drivers | All 5 wrappers + static binary | Tested on small, resumed, low-budget, and missing-binary jobs; static and dynamic binaries produced byte-identical 2,871-line certificate output. |

## Speed

All figures below are by-hand development benchmarks on a shared laptop; authoritative numbers must come from a harness test run.

### Baseline vs Python (before changes 9–14)

| Workload | Rust | Python |
| :--- | :--- | :--- |
| `chk87` per node | 4.5 ms (1.1 ms solver + 3.6 ms judged cert) | ~30 ms (brief figure) |
| Level-2 job (same 4,923-solve tree) | 24.5 s | 105.9 s (on a node) |
| Leaf mode `hard` (110 $Q$) | 3.6 s | 24.9 s (on a node) |

### Changes 9–14 benchmark (`2026-12-23`, CPU seconds, 1 process)

Jobs: `root 14 A0 7 0 11 48 58 c5,c7`, `root 14 B1 7 0 00 36 49 c5,c7`, `l2 14 B1 6 0 10 32 c5,c7`.

| Build | `A0` (s) | `B1` (s) | `l2` (s) | Total (s) | Solves (`A0` / `B1` / `l2`) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Before (exact judge) | 8.56 | 7.06 | 12.49 | 28.1 | 2,498 / 2,115 / 4,923 |
| Fast judge only | 2.56 | 2.24 | 5.38 | 10.2 | 2,498 / 2,115 / 4,923 |
| All changes, exact judge (default / `CERTSEARCH_JUDGE=exact`) | 9.46 | 0.08 | 11.36 | 20.9 | 2,498 / 13 / 5,125 |
| All changes (with fast judge) | 2.00 | 0.08 | 3.29 | **5.4** | 2,498 / 13 / 5,125 |

~5× speedup (~10% noise): fast judge cut `A0` judge 6.3 → 0.3 s, change 9 cut `B1` solves 2,115 → 13, changes 11–12 gave 1,553 warm starts and 1,048 skips on `l2` (Newton steps 122k → 81k), and change 13 added ~10%.

All 4,764 certificates passed both checkers with identical verdicts.

### Changes 15–18 benchmark (`2026-12-23` evening, fast judge on)

CPU seconds varied 10–20% on a busy laptop, while `perf stat -e instructions:u` stayed stable.\
All 4,770 certificates passed `certcheck --files` and `certify2.py` with identical verdicts (`11 / 14 / 160` excluded, `A2 = 92, 93` open).

| Build | `A0` (s) | `B1` (s) | `l2` (s) | Total CPU (s) | Instructions | Solves (`A0` / `B1` / `l2`) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Changes 9–14 (remeasured) | 1.76 | 0.06 | 3.05 | 4.87 | 32.9 G | 2,498 / 13 / 5,125 |
| Plus 15 | 1.34 | 0.06 | 2.00 | 3.40 | 20.3 G | 2,498 / 13 / 5,125 |
| Plus 16 and 17 | 1.27 | 0.06 | 1.70 | 3.03 | 18.9 G | 2,498 / 13 / 5,125 |
| Plus 18 (current default, quiet) | 1.40 | 0.07 | 1.57 | 3.09 | 16.7 G | 2,498 / 13 / 5,105 |
| Same binary (busy laptop) | 1.76 | 0.08 | 1.93 | 3.77 | 16.7 G | 2,498 / 13 / 5,105 |

~9× faster than 28.1 s on quiet runs (1.6× over 9–14; 2.0× by instructions).\
On `l2`, Newton steps fell 81,362 → 56,292, skips rose 1,048 → 2,053, and start-LP time halved.

50× (`0.56 s`) is out of reach: the fast judge alone takes ~0.6 s (`0.28 + 0.05 + 0.27`), plus ~4,800 leaves (~100 us LP, ~16 × 11 us Newton, ~130 us judge) and ~0.6 s overhead.

Further tuning might reach 2.0–2.3 s (12–14×), while exact checking takes ~3 ms/cert (~14 s total), so search is no longer the bottleneck.

## Where the files are

This table locates the source, WSL build outputs, and comparison directories.

| Path | Contents |
| :--- | :--- |
| `rust/certsearch/` | Crate source and `suite.py`. |
| WSL `~/t14port/target-search`, `target-search-static` | Local release and static build outputs. |
| WSL `~/t14port/swork` | Test outputs (`chk87_rs`, `cmp2`, `smoke`, `teeth`, `gates_*.log`). |
| WSL `~/t14port/venv`, `~/t14port/pygen` | Virtual environment (`numpy`, `scipy`) and copies of `rootgen.py`/`leafgen.py` for Python comparisons. |
