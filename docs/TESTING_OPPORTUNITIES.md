# Testing Opportunities: Automated, Unit, Acceptance and CI

Audit of `origin/main` (`f50a1c6`, 2026-12-21) — 237 tracked files, ~16,800
lines of Python (93 files), ~3,300 lines of C, ~5,700 lines of shell/JS/HTML.
Method: inventory of every test file and what it imports, function counts per
production module, grep for each production module across all tests, and timed
runs of the existing suites in WSL (Python 3.14, gcc 15, sympy 1.14; no pytest,
coverage or node installed there).

## TL;DR

Testing here is strong where it is habitual — `watch_status`, the S3 queue,
split partitioning, reconcile, node update and ops scripts all have real
tests — and absent where a failure would be quietest: the C kernel, the
Stage-1 verifier, the caps table the proof depends on, the budget guard that
can power a node off, and the certificate/ledger merge path. The machinery to
fix this mostly exists already (`docs/SMOKE_TESTS.md` tiers, golden
certificates, `certify_rows.py --check`, fake S3 clients); it is not wired
into any CI gate. There is no `.github/` on `main`, no Makefile (the one in
PR #57 lives on that branch), no pytest/coverage/lint config, and requirements
are unpinned (`sympy>=1.12`, `mpmath>=1.3`).

The top five moves, in order:

1. One CI workflow that runs the tests as they are written today (see
   "Runner contract" — `unittest discover` alone is a trap here).
2. Turn `docs/SMOKE_TESTS.md` tiers 1–2 into automated enum_q parity gates.
3. Unit tests for the untested proof path: `pisot_solver`, `stage1`,
   `subagent1_cap_lp` caps, `merge_results`, `gcp_budget_guard`.
4. Property/chaos tests for the queue rebuild (split-at-cursor partition,
   piece stealing, kill-a-node races).
5. Acceptance gates from artifacts that already exist: `certify_rows.py
   --check`, certificate regeneration byte-compare, dashboard render test.

## What exists today

20 test files. Two styles coexist:

| Style | Files | How they run |
|---|---|---|
| `unittest.TestCase` | `analysis/test_reconcile.py`; `cluster/test_s3_queue.py`, `cluster/test_ckpt_sync.py`, `cluster/control/test_engine.py`, `cluster/control/test_mailbox.py`, `cluster/node/test_update.py` | `python -m unittest` (discover works) |
| Script asserts (`test_*` functions run from a `__main__` list) | 9 files in `analysis/` (`test_patches`, `test_v04_bounds`, `test_split_deep`, `test_dashboard_*`, `test_certify_rows`, `test_shadow_*`, `test_recertify`, `test_quickfix`, `test_construct`) | `python3 analysis/test_x.py` only — discover *imports* them but never calls the functions |
| Shell stubs | `cluster/ops/test_ops.sh` (60 checks), `cluster/node/test_run_budget.sh` | `bash <file>` with stub `aws`/`gcloud`/`systemctl` |
| Node extraction | `analysis/test_dashboard_labels.py::test_dashboard_js`, `cluster/control/test_panel.cjs` | Regex-extracts JS functions from the HTML and runs them under `node` |

Measured baseline (this audit, WSL):

| Suite | Result | Time |
|---|---|---|
| `python -m unittest discover -s analysis` | **12 tests run** (only `test_reconcile`), OK — but **5m45s wall**, almost all of it import-time work in the other test modules | 345 s for 12 tests |
| Each `analysis/test_*.py` run as a script | 10 pass in 0–9 s each; **3 fail on a clean checkout** (below) | ~80 s total |
| `cluster.test_s3_queue` + `cluster.test_ckpt_sync` (unittest) | 22 tests OK | <1 s |
| `cluster/control` (unittest) | 11 tests OK | <1 s |
| `cluster.node.test_update` | 12 tests OK | ~2 s |
| `cluster/ops/test_ops.sh` | 60 passed, 0 failed | ~30 s |

Three clean-checkout failures, all invisible until someone runs the files
fresh (this audit's worktree was one):

| File | Failure | Cause |
|---|---|---|
| `analysis/test_v04_bounds.py` | `ModuleNotFoundError: numpy` after 38 s | `numpy` is imported at line 184 but is not in `cluster/requirements.txt` (only `sympy`, `mpmath`) — the suite passes only on machines that happen to have it |
| `analysis/test_patches.py` | `FileNotFoundError: muse-resume/old_racer/ledger.jsonl` | Test 5 needs a gitignored data file; on a clean clone the suite fails for a reason unrelated to code (FABLE doc notes this but the test still hard-fails) |
| `analysis/test_construct.py` | Still running at the 240 s timeout; **importing it alone takes 295 s** | It is a Durand–Kerner construction computation with test-shaped names, executed at import/`__main__` — and it is the reason `unittest discover` on `analysis/` burns 5m45s while running only 12 real tests |

So the honest gate today is "run each file the way its author ran it, on the
machine its author used", which nobody can reproduce — `AGENTS.md` says only
"Tests: `analysis/` and `cluster/control/`", and
`docs/DASHBOARD_SPEED_PLAN.md` lists a subset by hand.

### Runner contract (CI must respect this, or it will go falsely green)

- **Discover is a trap.** Script-style tests define `test_*` functions but run
  them only under `__main__`. `unittest discover` imports every file — 295 s
  of it is `test_construct.py` computing at import — and then runs only the
  `TestCase` suites (12 of roughly 90+ checks). A CI badge from discover means
  almost nothing for `analysis/`. Rename or quarantine `test_construct.py`
  (it is an experiment, not a test) before any discover/pytest collection.
- **Declare the real dependencies.** Add `numpy` (used by
  `test_v04_bounds.py`) to requirements, and make data-dependent tests
  (`test_patches` test 5) skip-with-a-loud-warning or fixture the ledger
  slice they need, so a clean clone is green for code reasons only.
- **pytest fits the existing code** (it collects bare `test_*` functions), but
  several files also execute work at import or in the `__main__` list order,
  so adoption needs a per-file check, not a bare `pytest analysis/`.
- **Skips must fail CI.** `test_split_deep.py` exits 0 on `ImportError`;
  `test_dashboard_js` prints `[skip]` without node. In CI those must be hard
  failures (install sympy/mpmath/node), or the badge covers a skip.
- Requirements are floor-only; pin exact versions in CI so a sympy/mpmath
  release cannot change proof-path numerics unnoticed.

## Coverage map (what each production area has)

| Area | Production code | Existing tests | Verdict |
|---|---|---|---|
| Dashboard status math | `muse-resume/pipeline/watch_status.py` (1,032 lines, 40 defs) | 6 test files import it (`dashboard_actions/labels`, `quickfix`, `certify_rows`, `shadow_egress`, `reconcile`) | **Well covered** — the model to copy |
| Work queue (cells) | `cluster/s3_queue.py` (435), `cluster/ckpt_sync.py` (212) | `test_s3_queue` (fake client, lease races), `test_ckpt_sync` | Covered for cells; piece-level (PR #55 Part B) has none yet |
| Worker orchestration | `muse-resume/pipeline/worker.py` (1,061, 39 defs) | Via `test_reconcile` (mocks) + `test_shadow_ledger`; drain/exit-75 paths mostly via node shell tests | Partial — see gaps §2 |
| Split / resume logic | `q_search.py` `_split_spec`, `_continue_specs`, `_emax_prefix` (47 defs in file) | `test_split_deep`: exact partition property to depth 6 — excellent | Covered at spec level; enum_q cursor semantics untested (§2) |
| Exact filters | `q_search.py` `amgm_filter`, `phi3_integrality_lb`, `filter_lines`, `whole_lb` | `test_v04_bounds` (bounds maths, not the filter glue), `test_patches` (controls) | Partial |
| **C kernel** | `muse-resume/pipeline/enum_q.c` (~2,500 of the 3,300 C lines; modes A0/A1/B0/B1/A1B0, ~25 `ENUM_Q_*` env switches) | **No direct test.** Only manual parity (`bench_trace1.py`, `docs/SMOKE_TESTS.md`, historical md5s) | ** Biggest gap (§1)** |
| **Stage-1 verifier** | `pisot_solver.py` (389, LLL `certify_Q_simplex`), `stage1.py` (318), `stage1_lp.py` (163) | `--self-test` (d16A/d38A controls) run by `build_linux.sh`; not in any test suite | ** Gap (§1)** |
| **Proof caps** | `analysis/subagent1_cap_lp.py` (734) — the certified L-caps every `caps_mode=certified` run depends on | **No test references it** | ** Gap (§1)** |
| **Ledger merge** | `muse-resume/pipeline/merge_results.py` | One dedupe check inside `test_patches.py` test 5 | Thin for a proof-critical, conflict-detecting merge |
| **Budget guard** | `cluster/gcp_budget_guard.py` (171; can power a node off) | Pattern-mocked in `test_run_budget.sh` only | ** Gap** — arithmetic (`calc_max_minutes`, `conservative_rate`) is pure and testable today |
| Certificates | `cluster/generate_certificates.py` (365), `cluster/certify_rows.py` | `test_certify_rows` (rules + check mode) | Generator itself untested; `certify_rows --check` not gated anywhere |
| Node lifecycle | `cluster/node/{run,update,bootstrap}.sh`, `cluster/ops/*.sh` | `test_update.py` (throwaway git repos), `test_ops.sh` (60 stub checks), PR #57 adds `test_run.sh` mode tests | Good — extend, don't rebuild |
| Control panel | `cluster/control/` (disabled since PR #35) | `test_engine`, `test_mailbox`, `test_panel.cjs` | Tested but dead code; decide keep-or-archive before adding more |
| Non-unit branch | `branch_b.py`, `factor_branch*.py`, `analysis/subagent3_nonunit.py` | None | Untested branch of the search |
| One-off analyses | `analysis/subagent2_lowL_hunt.py` (1,281), `analysis/claude-cuts/*`, hunts in `cluster/` | `test_construct` only | Mostly throwaway; freeze as scripts, test only what results depend on |
| HTML/JS | `docs/dashboard.html` (1,445 lines), `atlas.html`, `control*.html` | Regex-extracted function tests (fragile); no render test | Gap (§3) |
| Speculative mode | PR #44 branch (`analysis/speculative_manifest.py`) | Has its own tests on the branch | Gate its invariants (never writes proof ledger etc.) when it merges |

## §1 Unit-test opportunities (new tests, ranked)

1. **`enum_q.c` harness + mode matrix.** Build once, run the SMOKE tier-1
   cells (`t=8` whole + `B9δ1L4`, md5 `cd99dd07`) across the env-switch matrix
   that changes semantics: modes × `ENUM_Q_TAIL/VB/TP_FAST/ASTRA/ENDPOINT_DUAL`
   on/off. Invariant: Q sets identical unless the switch is documented to
   prune, in which case survivors must be a superset-check against RAW.
   Add ASan+UBSan build (the SMOKE doc already records one clean run — make
   it a job, not a memory). Also argv validation (`t=1` fix from PR #61
   regresses silently without a test).
2. **`pisot_solver` controls as unit tests.** The `--self-test` controls
   (d16A recovers P1, d38A recovers P2, d37B empty) plus planted-Pisot
   positives for `lll_reduce`/`certify_Q_simplex`, including a
   `BUDGET_EXCEEDED` case that must stay undecided — never "empty".
3. **Caps snapshot test.** Pin `subagent1_cap_lp`'s caps table by (t, case)
   to a golden file. The whole certified search is conditional on this
   table; a silent change must be a red test, not a different proof.
4. **`merge_results` property tests.** Duplicate rows agree → merged;
   conflicting Q_count/survivors for a cell → loud failure, never a pick;
   merging is idempotent and order-independent. (Extends the one check in
   `test_patches`.)
5. **`gcp_budget_guard` arithmetic.** `calc_max_minutes`/`conservative_rate`
   against per-machine spot prices, 95% cap behaviour, idle-kill off in
   `PISOT_HOLD`. A bug here spends money or kills a node.
6. **`q_search` filter glue.** `filter_lines`/`prefilter_rejects` on known
   Q lines: RAW-vs-filtered survivor parity on the recorded controls
   (d16/d38), fail-safe direction (error/timeout ⇒ retain, never prune) —
   the same invariant PR #44 demands of speculative cuts.
7. **`generate_certificates` regeneration.** Run it on the committed ledger
   slice and byte-compare the certificate JSONs (they already pin inputs by
   SHA-256 and carry no timestamps by design).
8. **`worker.py` pure helpers.** `parse_shard_spec`/`shard_bucket` (already
   deterministic — pin the twin rule: A1 and B0 always share a bucket),
   caps-version abandonment, and `PISOT_RUN_MODE` selection (lands with
   PR #57's `test_run.sh`).

## §2 Acceptance / integration opportunities

1. **Automate SMOKE tiers 1–2** (`docs/SMOKE_TESTS.md`): tier 1 (<10 s) per
   PR; tier 2 (t=9 whole, t=10 on 8 cores, `--sub-timeout 1` to force
   splitting) on kernel/queue changes; tier 4 nightly soak. The doc gives
   expected node/Q counts and md5s — they are ready-made assertions.
2. **Split-at-cursor parity (PR #55 Part A, blocking).** Force
   split-at-cursor on every timeout with a tiny `ENUM_Q_MAX_SEC` on 3–4
   finished cells with heavy resume chains; Q sets (sorted sha256) and
   survivors must equal the unsplit run. Plus the partition property:
   `_continue_specs` children are disjoint and complete (extend
   `test_split_deep`'s synthetic box to real checkpoint resume dicts).
3. **Piece-stealing chaos (PR #55 Part B).** Fake-S3 unit tests for the
   one-commit-object rule (`If-None-Match` on `out/`), split-repair by the
   coordinator, and assembly coverage; then a 3-node parity run of a small
   finished cell (1 node vs 3 nodes sharing pieces, `audit_cell.py` green);
   kill a worker mid-piece and the coordinator mid-assembly and require
   identical results.
4. **Node lifecycle acceptance (the nimble gates from PR #57).** Scripted
   on the local `PROVIDER=local` node: drain ≤90 s, start-to-searching
   ≤90 s, git update with in-flight work loses nothing, proof→speculative→
   proof returns to the same checkpoints. These are measurable today with
   `cluster/ops/` + `test_ops.sh` stubs, then once for real per release.
5. **Certificate gate.** `cluster/certify_rows.py --check` + the two
   `analysis/astra/verify.py` certificate checks as a required job whenever
   `q_search_results.jsonl`, `certificates/` or `certify_rows.py` changes.
   A stale `docs/certified_rows.json` or a certificate that no longer
   verifies must block merge — the dashboard's CERTIFIED lock reads it.
6. **Dashboard acceptance.** Replace regex-extraction with a headless
   render: serve `docs/dashboard.html` with fixture status objects
   (live/stale/held/speculative neighbours) and assert the rendered state
   labels — the bug class behind PRs #50–#76 (drift, flicker, stale
   series, understated undecided counts). Keep the extracted-function
   tests as the unit layer underneath.
7. **Speculative quarantine acceptance (when PR #44 merges).** A speculative
   run against a real finished cell must produce zero writes to the proof
   ledger path, zero `done/`/`claims/` objects, and a manifest whose
   records all carry its `run_id` — asserted by diffing the fake-S3 key set.

## §3 CI opportunities (jobs, in adoption order)

| Job | Runs | Trigger | Cost |
|---|---|---|---|
| `unit-fast` | unittest suites (`cluster/`, `cluster/control`, node) + script tests run as scripts (explicit list, skips = failure) + `bash -n` on every shell script, `test_ops.sh`, `test_run.sh` | every PR | ~2 min |
| `kernel-smoke` | build `enum_q` (gcc, `-O2` and `-march=x86-64-v3`, PGO off) + SMOKE tier 1 parity md5s + ASan/UBSan run | PRs touching `enum_q.c`, `q_search.py`, `worker.py`, `s3_queue.py` (path filter) | <5 min |
| `proof-artifacts` | `certify_rows.py --check`, `astra/verify.py` on both certificates, `pisot_solver --self-test` | PRs touching ledger/certificates/pipeline | ~1 min |
| `nightly-soak` | SMOKE tier 2/4, trace-−1 recheck (~21 s minimal tier), caps regeneration vs golden, dashboard render | scheduled | ~15 min |
| `lint-guardrails` (later) | `py_compile` all, `shellcheck` on `cluster/`, secret scan (gitleaks) — this repo is public and has already had to redact instance IDs from history | every PR | <1 min |

Notes: GitHub-hosted runners have no cloud credentials, which is fine —
every suite above already runs on fakes/stubs. Pin `sympy`/`mpmath`
exactly in CI. Fail the job on `[skip]` output. PR #57 (open) already
contains a `Makefile` + `tests.yml` sketch; reconcile it with the runner
contract above (explicit script list or pytest, not discover alone) when
it lands, instead of merging it as-is.

## §4 What not to do

- Don't chase a coverage % across `analysis/` one-offs and `old_racer/` —
  freeze them; test only code whose output a result depends on.
- Don't rewrite script tests into `TestCase` wholesale; wrap them (pytest
  collects the functions as-is) and only convert files people still edit.
- Don't use node counts as parity (prefix re-entry changes them by design,
  PR #55 §2.5); Q sets and survivor sets, hashed, are the oracle.
- Don't run t≥11 or anything needing real S3/cloud in CI; fakes plus the
  nightly soak cover it, and paid nodes are for searching, not gating.

## Appendix: evidence index

- Existing suites: `analysis/test_*.py` (12 files), `cluster/test_s3_queue.py`,
  `cluster/test_ckpt_sync.py`, `cluster/control/test_{engine,mailbox}.py`,
  `cluster/control/test_panel.cjs`, `cluster/node/{test_update.py,test_run_budget.sh}`,
  `cluster/ops/test_ops.sh`.
- Oracle assets: `docs/SMOKE_TESTS.md` (tiers + md5s), `certificates/*.json`,
  `cluster/certify_rows.py --check`, `muse-resume/pipeline/bench_trace1.py`
  (trace-−1 parity, 420/420 historical), `docs/certified_rows.json`.
- Measured this audit: discover trap (12 tests / 345 s), unittest suites
  22+11+12 tests all OK in seconds, `test_ops.sh` 60/60.
