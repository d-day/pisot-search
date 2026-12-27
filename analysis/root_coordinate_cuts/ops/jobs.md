# Job recipes (the commands of each program; run them as a program job, not by hand on a node)

The table below lists the command line of each program, as it ran on 2026-12-22 and 23 inside `~/t14run/t14cuts2/gen` on a node, with `LIB=$HOME/t14run/lib`.\
**Do not type them into a node.**\
A program belongs in a job, so the run has a box on the dashboard with a plain-English description.

Start one with:

```
python3 cluster/ops/job.py start ID --code runs/ID --workdir WORKDIR --program "PROGRAM ARGS" \
    --pip ... --wake auto --what ... --learn ... --series ...
```

- **Placeholders:** `{out}`, `{workers}` and `{pylib}` stand for the output folder, the core count and the package folder (`docs/JOBS.md`, "Program jobs").
- **Steps with a suite:** the sweep, the t=14 fin run and the claims step are in `rust/certsearch/README.md`.

Every driver is resumable: a finished job leaves `NAME.res.json` and is skipped on restart.\
A stopped job is started again with `job.py start ID`, which sets `PISOT_RESUME=1`.

**Which search runs.**
The search steps go through `engine.py run NAME.py ARGS`, which picks the engine from `T14CUTS_ENGINE`.
`rust` is the default: the `certsearch` binary and the `rs_*.py` drivers.\
A suite run builds the binary on the node.\
The old by-hand route copied one built on the laptop to `~/t14port/drivers`, with a script that is now removed.
`T14CUTS_ENGINE=python` runs the Python drivers of `gen/` instead.
If the engine asked for cannot be used (no binary, no pin or a binary that does not match its pinned sha256, a failed selftest, a driver missing), the step stops with an error.
Keep one engine per output folder: `fin.sh` and `fin2.sh` use whichever engine is set, so set `T14CUTS_ENGINE=python` for a folder the Python search started.
It never runs the other engine instead.
`python3 engine.py check` prints which engine would run and why it cannot, if it cannot.
`certify2.py` (`recheck.py`) checks the result for either engine and is not part of the switch.

| step | command | output |
|---|---|---|
| job list for any t | `python3 full_windows.py T ../data/full_tT_windows.json` | full admissible A_1 range of every cell and mask |
| root search | `T14CUTS_T=T python3 engine.py run drive2.py $LIB WINDOWS.json ../out/root NPROC c5,c7 9 8 7 6 5 4 3 2` | `root_*.jsonl` (certificates), `root_*.res.json` |
| retry survivors | `python3 engine.py run fallback.py $LIB ../out/root NPROC T` | `fb_*.jsonl`, `fb_*.res.json` |
| push on survivors | `python3 engine.py run push.py $LIB ../out/root NPROC T LMIN MAXNODES "c5,c7,c8,c9,c10,c12;c5,c7,c11"` | `fb_*_x.jsonl` |
| table and claims | `python3 collect.py $LIB ../out/root WINDOWS.json T ../out/root/claims_tT.jsonl` | before/after table, claim records |
| exact re-check | `python3 ../recheck.py ../out/root NPROC` | pass/fail, counts, runtime |
| leaf test | `python3 engine.py run leafdrive.py $LIB ../data/stored_survivors.jsonl ../out/leaf NPROC "-;c5,c7" 9 13` | `leaf_*.jsonl`, `leaf_*.res.json` |
| real-unit tests | `python3 unit_test.py $LIB ../data/units1.json c5,c7` and `python3 leaf_unit_test.py $LIB ../data/units1.json c5,c7 NPROC` | must report 0 excluded / 0 killed |
| depth estimate (float) | `python3 depth_estimate.py $LIB ../out/root NPROC T L` | `depth_estimate_tT_LL.json` |
| level 2 on surviving (mask, A_1) | `python3 engine.py run drive_l2.py $LIB ../out/root NPROC T MAXNODES L [L ...]` (one cell: `T14CUTS_ONLY=case:mask:A_1-value`, e.g. `A0:0:39`) | `l2_*.jsonl` (`leaf2` certificates), `l2_*.res.json` |
| level-2 table and claims | `python3 collect_l2.py ../out/root T ../out/root/claims_l2_tT.jsonl` | `claim2` records, `table_l2_tT.json` |
| level-2 real-unit test | `python3 unit_test2.py $LIB ../data/units1.json c5,c7` | must report 0 excluded, 0 identity failures |
| screen of large auxiliary polynomials (float) | `python3 aux_screen.py $LIB ../out/root NPROC T NMAX L [L ...]` | `aux_screen_tT.json`: margins of every q_N, N ≤ NMAX, on the surviving cells |
| baseline-independent t = 14 windows | `python3 complement_windows.py ../data/full_t14_windows.json ../data/root_t14_windows.json ../data/compl_t14_windows.json` | the A_1 values the baseline had already excluded |
| weighted factors | `python3 factors.py TABLE_t14.json BASELINE_WINDOWS.json ../data/ledger_t13.json [TABLE_L2.json]` | before/after table, factors by metric |
| retry only the high cells | `T14CUTS_LMIN=8 python3 engine.py run fallback.py $LIB ../out/root NPROC T` | skips cells with L below the limit |
| re-run crashed jobs | `python3 redo_errors.py $LIB ../out/root NPROC T` | replaces the result of jobs that record a crash |
| split stopped jobs | `python3 split_unfinished.py $LIB WINDOWS.json ../out/root T L [L ...]` (after stopping `drive2.py`), then `engine.py run fallback.py` | each A_1 of an unfinished window becomes its own retry |
| remove cut-off files | `python3 clean_partial.py ../out/root` (no driver running) | deletes certificate files without a `.res.json` |
| real-unit test for larger polynomials | `python3 unit_test_aux.py $LIB ../data/units1.json c8,c12,... "c8;c12;c5,c7,c8,c12" MAXNODES [slice nslices]` (`T14CUTS_M3=1` adds the residue splits) | must report 0 failures and `REAL UNITS EXCLUDED 0` |
| drop results that used an even polynomial under the old class rule | `python3 invalidate_even.py ../out/root T [apply]` | lists (or deletes) retry results won with c8, c12, c16, c24 outside class (1,1) |
| residue splits (section 14) | set `T14CUTS_M3=1` for `drive2.py`, `fallback.py`, `push.py`, `drive_l2.py` | off by default |
| survey of what survives (float) | `python3 parity_survey.py $LIB ../out/root NPROC T L` | surviving patterns by parity of the interval counts and residue state |
| time-boxed ending for one t (old route; the job form is a sweep with `--limit-min`) | `bash ../ops/close.sh T NPROC MINUTES L [L ...]` | split, retry, clean, claims, re-check; appends to `../logs/fin.log` |
| picture | on the laptop: `bash ops/small.sh` output per node into a folder, `python gen/summarise.py FOLDER certs`, `python gen/heatmap.py certs/summary.json certs/heatmap_new_exclusions.html` | `summary.json`, the heat map |
| before/after tables | on the laptop: `python gen/report.py certs/summary.json data/ledger_t13.json > certs/tables.md` | Markdown tables per t, level 2, re-check list |
| end of a run on one node (old route; the job form is `job.py results ID`) | from WSL: `bash ops/finish_node.sh CLUSTER NAME ARCHIVE_DIR FETCH_DIR out/root_tT ...`, then the project's `stop.sh CLUSTER --yes` | small bundle, verified archive, stay-up marker removed |
| everything after the root search, for one t (old route; the job forms are `suite.py --suites fin` for t=14, else a sweep and `claims.py`) | `bash ../ops/fin.sh T LMIN NPROC` then `bash ../ops/fin2.sh T NPROC L [L ...]` | appends to `../logs/fin.log` |

Order for a new t: job list → root search → `fin.sh` (retry, push, claims, re-check) → `fin2.sh`
(level 2 on what survived, claims, re-check). A push with other polynomial sets is
`T14CUTS_SUFFIX=y python3 engine.py run push.py ... "c5,c7,c11;c5,c7,c14,c18"`; the suffix keeps its files apart.

`stored_survivors.jsonl` has one line per cell: `{"t":..,"case":"A","delta":1,"L":..,"survivors":[Q,...]}`
with Q in descending coefficients. It is cut from `muse-resume/pipeline/q_search_results.jsonl`.
