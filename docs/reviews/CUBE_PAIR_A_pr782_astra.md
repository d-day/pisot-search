# Request changes on `#782`

The new default makes the probe tests prune the branches they need to count.  
Set `ENUM_Q_CUBE_PAIR_A='0'` in the probe fixture and retain every assertion.  
The production changes match the requested switch, version and worker behavior.

## Blocking finding

The [failed analysis job](https://github.com/d-day/pisot-search/actions/runs/52614672209/job/162813639271) recorded six failures and two errors in `analysis/test_cube_pair_probe_a.py`.  
The probe counts nodes that a cut would skip by visiting them with pruning disabled.

`ProbeA.run_q` at lines `89–91` removes inherited settings and leaves `ENUM_Q_CUBE_PAIR_A` unset.  
At `enum_q.c:515–520` this now enables pruning for eligible windows.  
At `enum_q.c:591–594` the real cut returns before the test-only branch, so the probe never sees descendants of a killed prefix.

- **Failures.** At line `178`, `cpa_shadow` was zero for `WA4`, `WA5` and `WA6` under both tested alive settings.
- **Errors.** At line `193`, both `WA5` cases lacked `cpa_shadow_13` because no leaf was counted.
- **Fix.** Add `ENUM_Q_CUBE_PAIR_A='0'` to `full.update(...)` at line `90`, before `full.update(env)`.  
  This restores the unpruned baseline and lets `-DCPA_TEST_CUT=1` control the comparison independently.
- **Acceptance.** Require the probe suite and `turnstile` to pass on the replacement commit.  
  The proposed change has not been applied or tested.

## Non-blocking findings

The main comparisons still check answers, counters, resume, splitting and deliberately broken builds.  
Several narrower checks need attention.

- **Version.** `analysis/test_lat_u4_default.py:20` weakened equality to a lower bound of `4`.  
  The new exact assertion at `analysis/test_cube_pair_a_default.py:24` keeps the combined suite pinned to `5`.
- **Empty setting.** `analysis/test_cube_pair_cut_a.py:222` correctly removed the empty string from disabled inputs.  
  Add an explicit empty-string run to `analysis/test_cube_pair_a_default.py:78–85` so the C behavior has direct coverage alongside Python.
- **Independent comparison.** At `analysis/test_cube_pair_cut_a.py:437`, the reference build now also takes the production cut.  
  Pass `CUT: '0'` as at line `181`, where the broader comparison still independently checks the counters.
- **Counter fixture.** At `analysis/test_cube_pair_cut_a.py:494`, the test pairs output from a cut-enabled run with a rollback environment.  
  Use a real probe-plus-cut run and its matching environment to check counter retention.
- **Outdated descriptions.** `enum_q.c:449–452` and the opening of `analysis/test_cube_pair_cut_a.py` still describe the old default.  
  `test_f_default_output_equals_base` now checks explicit rollback.

## Production checks

The source comparison found no expansion of the production allowlist.  
These conclusions cover the change in behavior, without recertifying the mathematics of the existing cut.

- **C switch.** `muse-resume/pipeline/enum_q.c:489–520` enables the cut when unset, empty or exactly `"1"`.  
  Raw `"0"`, `"2"`, `" 1 "` and `"01"` leave it off.  
  The production table remains `{13, 4, 7}`, with the existing trace, mode, kernel and ordinary-search restrictions.
- **Python settings.** `muse-resume/pipeline/q_search.py:33–72` sets integer `ENUM_Q_VERSION = 5`.  
  The default is `'1'` in `RESEARCH_DEFAULTS`, governed by `RESEARCH_STRICT_DEFAULT` and absent from `RESEARCH_EXACT_ACTIVE`.
- **Worker.** `muse-resume/pipeline/worker.py:336–360` compares raw values before startup at line `784`.  
  Proof work rejects every nonempty setting other than exact `'1'` for the cut, and every nonempty `ENUM_Q_SAMPLE_PATHS`, including whitespace and `'0'`.
- **Resume.** `q_search.py:1217–1219` discards an inherited `ENUM_Q_RESUME` before adding the cursor owned by the current work item.
- **Compatibility.** The numeric parser in `cluster/node/update.sh:87–89` accepts the new assignment.  
  Repository searches for `ENUM_Q_VERSION`, `enum_version`, `enum_q_version` and cache names found no other executable pin to `4`.  
  Checkpoint and piece identifiers use the current version.

## Evidence and limits

The clean worktree was on `feat/cube-pair-a-v5` at `2b81920e`.  
The requested base `0272da0f` was the merge base with local `origin/main`, which had advanced to `940fee90` without changing the six reviewed files.

- **CI.** At the reviewed head, 14 checks passed, two skipped and two failed, with none pending.  
  The failures were `analysis (analysis-2, 4)` and `turnstile`.
- **Cut suite.** The `analysis (analysis-4, 4)` log reports ten passes and one skip in `analysis/test_cube_pair_cut_a.py`.  
  The shallow checkout lacked `0c96ebf9` and `CPC_BASE_SRC` was unset, so historical rollback parity remains unverified here.
- **Default suite.** The `analysis (analysis-5, 4)` log reports all five tests passing in `analysis/test_cube_pair_a_default.py`, including the C default and rollback case.
- **Local checks.** `git diff --check 0272da0f 2b81920e` and `gcc -fsyntax-only muse-resume/pipeline/enum_q.c` passed.  
  `python3 -B -m unittest` passed all three tests in `analysis.test_lat_u4_default` and the four Python-only tests in `analysis.test_cube_pair_a_default`.
- **Extra checks.** Local assertions confirmed the integer type, eight nonempty sampler inputs and replacement of an inherited cursor using a mocked child process.
- **Scope.** I read existing CI results and ran no local grid search, cloud job or full suite.  
  I made no repository edits and drew no new conclusion about proof coverage.
