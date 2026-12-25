# Job recipes

These commands run inside `~/t14run/t14cuts2/gen` on a node with `LIB=$HOME/t14run/lib`.\
Start long jobs with `nohup setsid ... > ../logs/NAME.log 2>&1 < /dev/null &` so they survive SSH disconnects; every driver skips completed `NAME.res.json` files on restart.

## Engine selection

All search steps run through `engine.py run NAME.py ARGS`, which resolves `T14CUTS_ENGINE` and never falls back silently.\
`certify2.py` (`recheck.py`) checks results from either engine and ignores `T14CUTS_ENGINE`.

| Setting / command | Behaviour |
| :--- | :--- |
| `T14CUTS_ENGINE=rust` (default) | Runs `certsearch` and `rs_*.py` drivers installed in `~/t14port/drivers` by `rust/certsearch/deploy.sh`. |
| `T14CUTS_ENGINE=python` | Runs the Python drivers in `gen/`; set this when continuing or redoing a Python-started folder (`fin.sh`, `fin2.sh`). |
| Fail-closed check | Missing binary, missing/mismatched SHA-256 pin, failed `selftest`, or missing driver stops the step with an error. |
| `python3 engine.py check` | Prints which engine will run or why it cannot. |

## Command recipes

Standard order for a new `t`: job list → root search → `fin.sh` (retry, push, claims, recheck) → `fin2.sh` (level 2, claims, recheck).

| Step | Command | Output |
| :--- | :--- | :--- |
| Job list for any `t` | `python3 full_windows.py T ../data/full_tT_windows.json` | Full admissible `A_1` range of every cell and mask. |
| Root search | `T14CUTS_T=T python3 engine.py run drive2.py $LIB WINDOWS.json ../out/root NPROC c5,c7 9 8 7 6 5 4 3 2` | `root_*.jsonl` (certs), `root_*.res.json`. |
| Retry survivors | `python3 engine.py run fallback.py $LIB ../out/root NPROC T` | `fb_*.jsonl`, `fb_*.res.json`. |
| Push on survivors | `python3 engine.py run push.py $LIB ../out/root NPROC T LMIN MAXNODES "c5,c7,c8,c9,c10,c12;c5,c7,c11"` | `fb_*_x.jsonl`. |
| Table and claims | `python3 collect.py $LIB ../out/root WINDOWS.json T ../out/root/claims_tT.jsonl` | Before/after table and claim records. |
| Exact recheck | `python3 ../recheck.py ../out/root NPROC` | Pass/fail, counts, runtime. |
| Leaf test | `python3 engine.py run leafdrive.py $LIB ../data/stored_survivors.jsonl ../out/leaf NPROC "-;c5,c7" 9 13` | `leaf_*.jsonl`, `leaf_*.res.json`. |
| Real-unit tests | `python3 unit_test.py $LIB ../data/units1.json c5,c7` and `python3 leaf_unit_test.py $LIB ../data/units1.json c5,c7 NPROC` | Must report 0 excluded / 0 killed. |
| Depth estimate (float) | `python3 depth_estimate.py $LIB ../out/root NPROC T L` | `depth_estimate_tT_LL.json`. |
| Level 2 on surviving `(mask, A_1)` | `python3 engine.py run drive_l2.py $LIB ../out/root NPROC T MAXNODES L [L ...]` (single cell: `T14CUTS_ONLY=case:mask:A_1-value`, e.g. `A0:0:39`) | `l2_*.jsonl` (`leaf2` certs), `l2_*.res.json`. |
| Level-2 table and claims | `python3 collect_l2.py ../out/root T ../out/root/claims_l2_tT.jsonl` | `claim2` records, `table_l2_tT.json`. |
| Level-2 real-unit test | `python3 unit_test2.py $LIB ../data/units1.json c5,c7` | Must report 0 excluded, 0 identity failures. |
| Screen large auxiliary polys (float) | `python3 aux_screen.py $LIB ../out/root NPROC T NMAX L [L ...]` | `aux_screen_tT.json` (margins of `q_N`, `N <= NMAX`). |
| Baseline-independent `t=14` windows | `python3 complement_windows.py ../data/full_t14_windows.json ../data/root_t14_windows.json ../data/compl_t14_windows.json` | `A_1` values already excluded by baseline. |
| Weighted factors | `python3 factors.py TABLE_t14.json BASELINE_WINDOWS.json ../data/ledger_t13.json [TABLE_L2.json]` | Before/after table and factors by metric. |
| Retry high `L` only | `T14CUTS_LMIN=8 python3 engine.py run fallback.py $LIB ../out/root NPROC T` | Skips cells below `LMIN`. |
| Rerun crashed jobs | `python3 redo_errors.py $LIB ../out/root NPROC T` | Replaces crashed result files. |
| Split stopped jobs | `python3 split_unfinished.py $LIB WINDOWS.json ../out/root T L [L ...]` (after stopping `drive2.py`), then `engine.py run fallback.py` | Turns each unfinished `A_1` into its own retry. |
| Remove cut-off files | `python3 clean_partial.py ../out/root` (no driver running) | Deletes cert files lacking `.res.json`. |
| Larger-poly real-unit test | `python3 unit_test_aux.py $LIB ../data/units1.json c8,c12,... "c8;c12;c5,c7,c8,c12" MAXNODES [slice nslices]` (`T14CUTS_M3=1` adds residue splits) | Must report 0 failures and `REAL UNITS EXCLUDED 0`. |
| Drop old even-poly retries | `python3 invalidate_even.py ../out/root T [apply]` | Lists or deletes retry results won with `c8, c12, c16, c24` outside class `(1,1)`. |
| Residue splits (§14) | Set `T14CUTS_M3=1` on `drive2.py`, `fallback.py`, `push.py`, `drive_l2.py` | Off by default. |
| Survivor parity survey (float) | `python3 parity_survey.py $LIB ../out/root NPROC T L` | Counts surviving patterns by interval parity and residue state. |
| Time-boxed ending | `bash ../ops/close.sh T NPROC MINUTES L [L ...]` | Split, retry, clean, claims, recheck; appends to `../logs/fin.log`. |
| Heatmap (laptop) | `bash ops/small.sh` per node into `FOLDER`, then `python gen/summarise.py FOLDER certs` and `python gen/heatmap.py certs/summary.json certs/heatmap_new_exclusions.html` | `summary.json` and heatmap HTML. |
| Tables (laptop) | `python gen/report.py certs/summary.json data/ledger_t13.json > certs/tables.md` | Markdown tables per `t`, level 2, recheck list. |
| Node wrap-up (WSL) | `bash ops/finish_node.sh CLUSTER NAME ARCHIVE_DIR FETCH_DIR out/root_tT ...`, then `stop.sh CLUSTER --yes` | Small bundle, verified archive, `stay_up` removed. |
| Full post-search | `bash ../ops/fin.sh T LMIN NPROC` then `bash ../ops/fin2.sh T NPROC L [L ...]` | Appends to `../logs/fin.log`. |

## Extra notes

- **Extra polynomial sets:** run `T14CUTS_SUFFIX=y python3 engine.py run push.py ... "c5,c7,c11;c5,c7,c14,c18"` so the suffix keeps output files separate.
- **Survivor file format:** `stored_survivors.jsonl` (cut from `muse-resume/pipeline/q_search_results.jsonl`) has one line per cell: `{"t":..,"case":"A","delta":1,"L":..,"survivors":[Q,...]}` with `Q` in descending coefficients.
