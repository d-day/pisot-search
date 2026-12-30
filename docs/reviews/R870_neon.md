# Code Review by Gemini 4 Neon: PR #870 (`origin/caps/coord-step2`, head `e2aae601`)

**Verdict: Request changes (3 `blocks-merge`, 3 `should-fix`, 1 `nit`).**

The `COORD_EXCL_L` table values, key order, and `L` boundary math in `worker.py` match the `t = 14` claims report and the recorded `t = 15` windows, and `worker.py`'s own guard and `caps_version` behave as intended.
However, three merge-blocking defects remain: `watch_status._l_cap` applies `COORD_EXCL_L` without any guard (mutating proof totals and unguarded proof tools such as `cluster/certify_rows.py`), `analysis/test_coord_caps.py` is not registered in `Makefile` `SCRIPT_TESTS` (so CI `unittest` discovery exits with code `5`), and `test_watch_status_uses_table_only_when_on` has a tautological assertion that passes silently even when `watch_status` ignores `PISOT_TEST_COORD_CAPS=0`.

| # | Severity | Area |
|---|---|---|
| 1 | `blocks-merge` | `watch_status.py` guard |
| 2 | `blocks-merge` | `Makefile` CI runner |
| 3 | `blocks-merge` | `test_coord_caps.py` tautology |
| 4 | `should-fix` | `worker.py` test coverage |
| 5 | `should-fix` | Shared/resumed run checks |
| 6 | `should-fix` | `run.sh` `self_test` |
| 7 | `nit` | Minor test/input nits |

## Findings

### 1. `blocks-merge` — `watch_status._l_cap` applies `COORD_EXCL_L` without a guard, shrinking proof universes

- **Where:** `muse-resume/pipeline/watch_status.py:100`, `muse-resume/pipeline/watch_status.py:110`, `muse-resume/pipeline/watch_status.py:895`; callers `cluster/certify_rows.py:66`, `analysis/frontier.py:132`, `analysis/check_test_run.py:87`.
- **Cause:** `watch_status.py` reads `COORD_CAPS = os.environ.get('PISOT_TEST_COORD_CAPS') == '1'` at module import time and includes `COORD_EXCL_L` inside `_l_cap()` with no `--test-run`, `trace_k == 2`, or `caps_mode` guard.
- **Proof-tool impact:** `cluster/certify_rows.py` (which generates `docs/certified_rows.json` for proof certification), `analysis/frontier.py`, and `analysis/check_test_run.py` all call `ws._l_cap(...)` directly.
  With `PISOT_TEST_COORD_CAPS=1` in the environment, `cluster/certify_rows.py` silently shrinks the `t = 14` universe from `27` to `20` cells and `t = 15` from `30` to `23` cells without any refusal.
- **Test-run isolation violation:** Inside `watch_status.py`, `_test_run_state()` (`watch_status.py:1273-1284`) never calls `_l_cap()`; it reads the run's cell list from `run.json`.
  The only caller of `_l_cap()` in `watch_status.py` is `collect_state()` (`watch_status.py:895`), which computes the **proof** `certificate_by_t` block (`t = 8..17`).
  When `cluster/node/run.sh:565` launches `watch_status.py` in a test job with `PISOT_TEST_COORD_CAPS=1`, `watch_status.py` publishes proof `certificate_by_t` totals of `20` (`t = 14`) and `23` (`t = 15`) instead of `27` and `30`, breaking its own invariant at `watch_status.py:62-63`.
  (`docs/dashboard.html:2434` skips non-proof feeds in `mergeCertificateByT`, which hides this on the dashboard for speculative feeds, but any direct consumer of the feed or any proof-mode `watch_status.py` sees the shrunk totals.)
- **Concrete repro:** Running `watch_status.collect_state()` (with `PISOT_TEST_DIR` set) and `certify_rows.capped` under `PISOT_TEST_COORD_CAPS=0` vs `PISOT_TEST_COORD_CAPS=1` produced:
  - `PISOT_TEST_COORD_CAPS=0`: `ws_proof_certificate_by_t_totals={"14": 27, "15": 30}`, `certify_rows_universe_totals={"14": 27, "15": 30}`.
  - `PISOT_TEST_COORD_CAPS=1`: `ws_proof_certificate_by_t_totals={"14": 20, "15": 23}`, `certify_rows_universe_totals={"14": 20, "15": 23}`.
  - `analysis/test_quickfix.py` also fails under `PISOT_TEST_COORD_CAPS=1` with `AssertionError: [26, 28, 20, 23, 33, 26]`.

### 2. `blocks-merge` — `analysis/test_coord_caps.py` is missing from `Makefile` `SCRIPT_TESTS`, breaking CI discovery

- **Where:** `analysis/test_coord_caps.py:1-104`, `Makefile:15-16`.
- **Cause:** `analysis/test_coord_caps.py` is written as plain `test_*` functions with no `unittest.TestCase` class, like `analysis/test_quickfix.py`.
  `Makefile:15-16` lists such files in `SCRIPT_TESTS` so `checks/run_parallel.py` excludes them from `unittest` discovery and runs them as scripts instead.
  Because `coord_caps` is not in `SCRIPT_TESTS`, `make test-analysis` discovers `analysis/test_coord_caps.py` and executes `python3 -m unittest discover -s analysis -p test_coord_caps.py -v` (`checks/run_parallel.py:164-165`).
- **Concrete repro:** `.github/workflows/tests.yml` uses Python `3.12`, where `unittest` exits with status `5` (`NO TESTS RAN`) when zero test cases are discovered.
  Running `python -m unittest discover -s analysis -p test_coord_caps.py -v` in the archived copy printed `Ran 0 tests in 0.000s / NO TESTS RAN` and exited with code `5`.
  (On Python `< 3.12`, it would silently run zero assertions and exit `0`.)

### 3. `blocks-merge` — `test_watch_status_uses_table_only_when_on` has a tautological off-branch assertion

- **Where:** `analysis/test_coord_caps.py:88-96` (specifically line `94`).
- **Cause:** When `coord` is `False`, line `94` computes:
  `want = first - 1 if coord else min(_existing(ws, key) - 1, cap)`
  Because the actual output `cap` is passed into `min(...)`, `cap == min(_existing(ws, key) - 1, cap)` is true for every `cap <= _existing(ws, key) - 1`.
  If `watch_status.py` always applies `COORD_EXCL_L` even when `PISOT_TEST_COORD_CAPS=0`, then `cap == first - 1 < _existing(ws, key) - 1`, so `want == cap` and the test passes silently.
- **Concrete mutation (Mutation A):** Changing `muse-resume/pipeline/watch_status.py:100` from `COORD_CAPS = os.environ.get('PISOT_TEST_COORD_CAPS') == '1'` to `COORD_CAPS = True` still passes `python analysis/test_coord_caps.py` with exit code `0` (`all checks passed`).
  For every key in `COORD_EXCL_L`, `CLAIMED` gives `11..14` while `_existing(ws, key) - 1` is `7..9`, so the off-branch expectation should be computed without `cap` (simply `_existing(ws, key) - 1`, or `min(_existing(ws, key) - 1, claimed_cap)`).

### 4. `should-fix` — No test exercises `worker.py`'s guard, `l_cap()`, or `caps_version`

- **Where:** `analysis/test_coord_caps.py`, `analysis/test_quickfix.py:19-37`.
- **Cause:** `analysis/test_quickfix.py` only inspects `worker.py` with `ast` to compare the literal `COORD_EXCL_L` dict against `watch_status.py`, and `analysis/test_coord_caps.py` only imports `watch_status.py`.
  Neither test exercises `worker.py`'s guard (`worker.py:842-846`), `worker.py`'s `l_cap()` (`worker.py:882-897`), or `caps_version` (`worker.py:1048-1052`).
- **Concrete mutations:**
  - **Mutation E:** Replacing `worker.py:842-846` (the entire guard) with `coord_caps = True` (so `COORD_EXCL_L` is active even in proof runs!) passes both `test_coord_caps.py` (`rc=0`) and `test_quickfix.py` (`rc=0`).
  - **Mutation F:** Changing `excl - 1` to `excl - 2` in `worker.py:895-896` (skipping unclosed cells such as `t=14 L=6` and `t=15 L=7`) passes both `test_coord_caps.py` (`rc=0`) and `test_quickfix.py` (`rc=0`).

### 5. `should-fix` — Shared and resumed test runs do not pin `PISOT_TEST_COORD_CAPS` (or `caps_version`)

- **Where:** `muse-resume/pipeline/worker.py:502-573` (`check_resume_env`, `check_shared_run_env`).
- **Cause:** `check_shared_run_env` records `enum_q_env`, `piece_queue`, `split_bias_pct`, and `init_e2_geo` in `run_settings.json` so nodes in a shared test run cannot search different configurations, and `check_resume_env` checks `enum_q_env` in `run.json` on resume.
  Neither function checks `PISOT_TEST_COORD_CAPS` or `caps_version`.
- **Failure scenario:** If Node 1 starts a shared test run with `PISOT_TEST_COORD_CAPS=1` and Node 2 joins (or a stopped run resumes) with `PISOT_TEST_COORD_CAPS=0`, `worker.py` does not refuse; the two nodes enumerate different cell sets and overwrite `run.json['cells']`.

### 6. `should-fix` — `cluster/node/run.sh` `self_test` does not clear `PISOT_TEST_COORD_CAPS`, breaking `PISOT_POST=long`

- **Where:** `cluster/node/run.sh:521-526` (interacting with `muse-resume/pipeline/worker.py:843-846`).
- **Cause:** `self_test` clears test-mode variables (`PISOT_TEST_SURVIVORS`, `PISOT_TEST_CERTS`, `PISOT_TEST_PROGRAM`, etc.) before re-invoking `run.sh`, but does not unset `PISOT_TEST_COORD_CAPS`.
  For `PISOT_POST=long`, `self_test` sets `PISOT_CAPS_MODE=none` (`run.sh:501,523`).
- **Failure scenario:** On a node running with `PISOT_TEST_COORD_CAPS=1` and `PISOT_POST=long` (e.g. via `test.sh --set PISOT_TEST_COORD_CAPS=1 --set PISOT_POST=long`), `self_test` calls `worker.py --test-run ... --caps-mode none` while `PISOT_TEST_COORD_CAPS=1` is still set, triggering `worker.py:845`'s refusal (`exit 1`) and failing the self-test.

### 7. `nit` — Minor test-completeness, input-validation, and comment nits

- **No `t = 15` completeness check (`analysis/test_coord_caps.py:59-66`):** **Mutation B** (raising `(15, 'B', 1)` from `7` to `8` in both `worker.py` and `watch_status.py`) passes both `test_coord_caps.py` and `test_quickfix.py` silently because only `t = 14` has a count assertion (`assert n == 56`).
  Raising a threshold is conservative (never skips an unclosed cell), so this is a nit.
- **Silent ignore of non-`0`/`1` values (`muse-resume/pipeline/worker.py:842`):** `os.environ.get('PISOT_TEST_COORD_CAPS') == '1'` silently treats typos like `true` or `yes` as off when launched outside `cluster/jobs.py` (which enforces `[01]`), e.g. via `test.sh --set` or manual runs.
- **Stale docstrings:** `analysis/test_quickfix.py:20` still lists only `CLAIMED, ASTRA_EXCL_L and ROOT_EXCL_L`; `muse-resume/pipeline/watch_status.py:103-104` does not mention `COORD_EXCL_L` (though removing `COORD_CAPS` from `_l_cap` for Finding 1 keeps that docstring accurate).

## What I Checked

- **PR diff and history:** `git diff origin/main...origin/caps/coord-step2` (`5` files, `+140/-7`), commits `ee3e105d`, `cfd0ae89`, and merge `e2aae601` (confirmed the `cluster/jobs.py` conflict resolution cleanly kept `PISOT_TEST_COORD_CAPS: ('[01]', 'search')`).
- **Key order, case/delta mapping, and `L` boundary math:**
  - `COORD_EXCL_L` uses `(t, case, delta)` keys matching `ASTRA_EXCL_L`, `ROOT_EXCL_L`, `worker.py:894`, and `watch_status.py:111`.
  - Both `l_cap` and `_l_cap` set `cap = excl - 1`, and callers skip `L > cap`, so `L >= excl` is excluded and `L == excl - 1` is searched.
  - Newly excluded cells vs `min(ASTRA_EXCL_L, ROOT_EXCL_L)`: `7` cells at `t = 14` (`A0 L=7,8`, `A1 L=7`, `B0 L=7,8`, `B1 L=7,8`; `A1 L=8` already excluded by `ROOT_EXCL_L`) and `7` cells at `t = 15` (`A0 L=8,9`, `A1 L=8`, `B0 L=8,9`, `B1 L=7,8`; `A1 L=9` and `B1 L=9` already excluded by `ROOT_EXCL_L`).
- **Evidence and `A_1` windows:**
  - Checked all `17` entries of `WINDOWS` in `analysis/test_coord_caps.py` against `certify2.a1_range(t, case, L)` (`0` mismatches) and against `q_search.py`'s `e1min..e1max` mapped via `A_1 = 2*t*L - E_1` (all `17` `WINDOWS` intervals strictly contain `q_search.py`'s search range).
  - Independently checked `analysis/root_coordinate_cuts/certs/claims-t14-8/claims_report.txt` for `t = 14`, `L = 2..9`: every `L = 7, 8, 9` cell has `8/8` masks covering its full `a1_range`, while every `L <= 6` cell has open masks (`L = 6`: `A0 7/8`, `A1 6/8`, `B0 7/8`, `B1 7/8`).
  - Note on `origin/docs/step0-signoff:docs/reviews/STEP0_root_coordinate_signoff.md:25`: that doc says `t = 14 A0 L = 7 leaves A_1 = 46 open; it is closed only together with the baseline`, whereas `claims_report.txt:74-81` reports `46..195` covered for all `8` masks (with a `WATCH` note at lines `28` and `490-527`).
  - Checked `analysis/root_coordinate_cuts/certs/aws-west2/table_t15.json`: shows `new: []` (`pairs_new: 0`) for `t = 15` `L = 8, 9` all four cases and `B1 L = 7`, and open `A_1` values for `A0`, `A1`, `B0` at `L = 7`.
- **Entry points and `caps_version`:**
  - Grepped all `.py` and `.sh` files for `ASTRA_EXCL_L`, `ROOT_EXCL_L`, `COORD_EXCL_L`, `l_cap`, `_l_cap`, `caps_version`, `PISOT_TEST_COORD_CAPS`, `coord_caps`, and `watch_status`.
  - Confirmed `piece_worker.py` receives `pending` from `worker.py` (so it shares `worker.py`'s guard and caps), and no other file parses `worker.py`'s `trace_k=... caps_mode=...` start line.
  - Confirmed `caps_version` is byte-for-byte identical to `origin/main` across all `5` `caps_mode` values (`none`, `large`, `weaker`, `claimed`, `certified`) when `PISOT_TEST_COORD_CAPS` is off, and changes when `PISOT_TEST_COORD_CAPS=1`.

## What I Ran (and Outputs)

All tests ran from an archived temp copy of `origin/caps/coord-step2` (`e2aae601`) inside the output folder.

| Check | Result | Key output |
|---|---|---|
| `test_coord_caps.py` | pass (`0`) | `56 (cell, mask) pairs`; `all checks passed` |
| `test_quickfix.py` | pass (`0`) | `universe t=12..17 = [26, 28, 27, 30, 33, 26]` |
| `unittest discover` | fail (`5`) | `Ran 0 tests in 0.000s`, `NO TESTS RAN` |
| `test_quickfix.py` (`=1`) | fail (`1`) | `AssertionError: [26, 28, 20, 23, 33, 26]` |
| `watch_status` + `certify_rows` | repro | `t=14,15` totals `27,30` (`=0`) -> `20,23` (`=1`) |
| `worker.py` WSL (9 cases) | pass | Cases 1–6 refused (`1`); 7 skips 14 cells; 9 keeps 8 open |

### Mutation test results

| Mutation | Caught? | Failing check |
|---|---|---|
| A: `watch_status` `COORD_CAPS = True` | **No** | `test_coord_caps.py` exited `0` |
| B: raise `(15, 'B', 1): 7 -> 8` (both) | **No** | both tests exited `0` |
| C: lower `(14, 'A', 0): 7 -> 6` (both) | Yes | `test_coord_caps.py`: missing window |
| D: lower `(15, 'A', 0): 8 -> 7` (both) | Yes | `test_coord_caps.py`: missing window |
| E: delete `worker.py` guard + `coord_caps = True` | **No** | both tests exited `0` |
| F: `worker.py` `excl - 2` off-by-one | **No** | both tests exited `0` |
| G: `watch_status.py` `excl - 2` off-by-one | Yes | `test_coord_caps.py`: `(True, (14,'B',0), 5, 6)` |
| H: drop `A_1=46` in `claims_report.txt` | Yes | `test_coord_caps.py`: `window not covered` |

### `worker.py` WSL run summary (Cases 1–9)

- Cases 1–6 (`PISOT_TEST_COORD_CAPS=1` with: no `--test-run`, `--trace-k 1`, `--caps-mode none`, `--caps-mode weaker`, `--caps-mode large`, `--assume-large-L-caps`): all exited `1` with `ERROR: PISOT_TEST_COORD_CAPS=1 needs --test-run, trace -2 and --caps-mode claimed or certified (not approved for proof work).`
- Case 7 (`PISOT_TEST_COORD_CAPS=1`, `--test-run run1`, `--caps-mode certified`, `--only-cells` with all 14 newly excluded cells): printed `coord_caps=1` and reported every one of the 14 cells `excluded by a cap, so not searched`.
- Case 8 (`PISOT_TEST_COORD_CAPS=0`, `--only-cells A14.1.8`): printed `coord_caps=0` and excluded `A14.1.8` via `ROOT_EXCL_L`.
- Case 9 (`PISOT_TEST_COORD_CAPS=1`, `--only-cells` with all 8 boundary cells `B14.1.6,A14.1.6,B14.0.6,A14.0.6,B15.1.6,A15.1.7,B15.0.7,A15.0.7`, plus `PISOT_FAIL_CELL=A14.0.7` to stop before `enum_q`): printed `only_cells=B14.1.6,A14.1.6,B14.0.6,A14.0.6,B15.1.6,A15.1.7,B15.0.7,A15.0.7`, confirming none of the boundary cells was skipped.

## What I Did Not Check

- **External `root_t15` certificate archive:** Not in the repository; I verified `t = 15` against `analysis/root_coordinate_cuts/certs/aws-west2/table_t15.json`, `certify2.a1_range`, and `docs/reviews/STEP0_root_coordinate_signoff.md`, not by re-running the certificate checkers on `root_t15` or `claims-t14-8`.
- **Full `make test` and `make check` suites:** Not run locally (following `TEN-SECOND-RULE` and read-only scope); only `test_coord_caps.py`, `test_quickfix.py`, the exact `unittest discover` invocation, targeted `watch_status`/`certify_rows` repros, mutation tests, and `worker.py` CLI guard/boundary checks were run.
- **`test_quickfix.py` `q_search` sub-tests:** On Windows `python` (stdlib only), the two `q_search` checks inside `test_quickfix.py` were skipped (`No module named 'q_search'`); the `watch_status` / table-equality / universe / `collect_state` checks ran and passed.
- **Live cluster or `enum_q` execution:** No cloud jobs, `enum_q` binaries, or `test_test_runs.py` end-to-end runs were started.

## Status after the review (added by Claude Opus 5.5)

Each finding was checked against the code before it was fixed.

| # | Status | Commit |
|---|---|---|
| 1 | fixed | `8f25608d` |
| 2 | fixed | `8f25608d` |
| 3 | fixed | `8f25608d` |
| 4 | mostly fixed | `8f25608d` |
| 5 | fixed | `8f25608d`, `c25933b4` |
| 6 | fixed | `8f25608d` |
| 7 | partly fixed | `8f25608d` |

- **1:** `watch_status._l_cap` never applies `COORD_EXCL_L`; the table stays there only as a checked copy.
- **3:** the check now computes the expected cap without the value under test. Mutation A now fails it.
- **4:** `test_coord_caps.py` runs `worker.py` and expects the refusal; Mutation E now fails it (WSL, with sympy). Mutation F (`excl - 2` in `worker.py`'s `l_cap`) is still not caught by a unit test.
- **5:** shared and resumed test runs record `coord_caps` when on and refuse a node with the other value; tested with a fake queue, and disabling the check fails the test.
- **7:** a count check (7 new cells at `t = 14`, 7 at `t = 15`) now catches Mutation B. Values other than `0`/`1` are still read as off outside `cluster/jobs.py`.
- **Doc mismatch** (`A_1 = 46`): the Step 0 page (#868) was corrected to match `claims_report.txt`.

