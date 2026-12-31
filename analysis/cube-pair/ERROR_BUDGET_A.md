# Error budget of the `A1B0` cube-pair cut

The real cube-pair cut in the `A1B0` tree (`ENUM_Q_CUBE_PAIR_A=1`) uses ordinary floating-point numbers to decide whether to skip a branch of the search.
Rounding errors could in principle make it skip a branch that holds a Pisot polynomial.

This page shows that the safety margin is far larger than any rounding error.
It lists the assumptions that needs and the test or check that enforces each one.

The cut is described in [`README.md`](README.md), section "The real cut in `A1B0`".
Its mathematics is in `astra_a/kernel_a.md` and `astra_a/proof_a.md`.
This page adds nothing to the mathematics; it covers only the arithmetic of the running program.

## The budget in plain English

A branch is skipped only when a score falls clearly below zero.
The required gap, the guard, is about `3.6e-5` at `t = 13` and grows with `t`.
Two independent reviews bounded the rounding error at under `6e-7` and `1e-10`, so the guard is about 60 times the larger.

- **Premise:** the cut's mathematics covers units whose one outside root `theta` is greater than `1`. Non-units are a separate branch of the search, not covered here.
- **Score:** each of the four bits keeps four running scores, `cpa_acc` in `muse-resume/pipeline/enum_q.c`. A bit is cleared when one of its scores drops below the guard, and a branch is skipped when all four bits are clear.
- **Guard:** `1e-5 + J log(1 + 1e-6)`. The `1e-5` is written in the code (`CPA_KILL_BELOW`); the `J log(1 + 1e-6)` comes from padding the mass by `1e-6` inside the constant.
- **Smallest `J`:** over all `A1B0` bits and picks `J >= M = 2t`, reached by the `B0` bit with `f = 0`. So `J >= 26` at `t = 13`, up to `J >= 32` at `t = 16`.
- **Fail closed:** where the program cannot vouch for its own constants, its floating-point setup or its integers, it switches the cut off for that slice. The search then goes on without the cut, so the answers do not change.

## The numbers

These are the bounds and measurements behind the budget.
"Measured" rows come from `analysis/test_cube_pair_consts_a.py` on `t` = 13–17, at all three build settings.

| Quantity | Value |
|---|---|
| Guard, `t = 13` | ≈ `3.6e-5` |
| Guard, `t = 14` | ≈ `3.8e-5` |
| Guard, `t = 15` | ≈ `4.0e-5` |
| Guard, `t = 16` | ≈ `4.2e-5` |
| Error, review 1 | < `5.99e-7` |
| Error, review 2 | < `1e-10` |
| Weights, measured | ≤ `6e-17` |
| Constants, measured | ≤ `1.2e-13` |
| Mass, measured | ≤ `3e-16` |
| Moments, bound | < `7.15e35` |
| `__int128` limit | ≈ `1.7e38` |

- **Guard:** `1e-5 + 2t log(1 + 1e-6)` at the smallest `J`: `3.5999987e-5` at `t = 13`, `3.7999986e-5` at `t = 14`, `3.9999985e-5` at `t = 15` and `4.1999984e-5` at `t = 16` (the gate's largest `t`). The padding part alone is about `26e-6` to `32e-6`.
- **Review 1:** `1e-7 + 16 (55^2 1e-11 + 2 * 110 * 1e-12) + 48/(2^53 - 48) (1e6 + 16 * 3 * 55^2) < 5.94e-7`. It allows `1e-7` for the padded constant, `1e-11` for each weight and `1e-12` for each charged moment, over at most 16 steps with charged values under 55 in size. The `5.94e-7` is review 1's own bound; adding the reference's error gives `5.99e-7` ([below](#the-references-own-error)).
- **Review 2:** a separate estimate for genuine completions with `t <= 20` and `L <= 40`; it found the constants within `5.3e-17` (weights) and `1.7e-16` (`K_M(0)`) of 50-digit values.
- **Measured:** the gap between the running build's values and `cpc_cert`'s reference values (below). These are far smaller than the reviews' allowances.
- **Moments:** the scaled integer Newton sums stay below `(n + 34) 6^t L^n`, under `7.15e35` up to `L = 17`, on every path that can still be completed. Paths that cannot be completed are covered by the overflow check below.

## Assumptions and what enforces them

The budget holds only under the assumptions in this table.
Each row names the place that stops the cut, the build or the test suite when the assumption fails.

| Assumption | Enforced by |
|---|---|
| binary64, double evaluation | `CPC_FP_OK` |
| Round to nearest, no flush | `cpc_fpenv_ok` |
| x87 64-bit precision | `cpc_fpenv_ok` |
| No fast-math | `#error`, build scripts |
| No macro injection | build scripts |
| Accurate `log`, trig | consts test, `cpc_cert` |
| Exact `__int128` moments | `vb_prepare_checked` |
| x86-64, GCC 13 or later | `CPC_FP_OK` |
| No test macros | `#error`, build scripts |
| Right constants at run time | `cpc_cert` |

- **binary64, double evaluation:** `CPC_FP_OK` in `enum_q.c` is `1` only when `FLT_RADIX == 2`, `DBL_MANT_DIG == 53`, `DBL_MAX_EXP == 1024`, the `long double` mantissa has 64 bits and `__FLT_EVAL_METHOD__` is `0` or `16` ([below](#evaluation-methods-0-and-16)). Otherwise `cpc_cert` fails, counts `cpc_cert_fail` and the cut never acts.
- **Rounding and flush:** `cpc_fpenv_ok` runs on every slice. It needs `fegetround() == FE_TONEAREST`, the SSE control register `MXCSR` with rounding to nearest and flush-to-zero and denormals-are-zero off, and the x87 control word rounding to nearest. Any other setting fails `cpc_cert` (`cpc_cert_fail`).
- **x87 precision:** the x87 precision bits must say 64-bit mantissa, which `long double` needs. A process switched to 53- or 24-bit precision fails the same way. The build scripts also refuse `-mpc32`, `-mpc64`, `-mpc80`, `-mfpmath=` and `-mno-sse`.
- **No fast-math:** `enum_q.c` stops with `#error` when the compiler defines `__FAST_MATH__`, `__FINITE_MATH_ONLY__`, `__ASSOCIATIVE_MATH__` or `__RECIPROCAL_MATH__`. GCC 15.2 sets these for `-ffast-math`, `-Ofast`, `-funsafe-math-optimizations` and `-ffinite-math-only` (checked on the laptop only).
- **Older GCC:** an older GCC may not define `__ASSOCIATIVE_MATH__` or `__RECIPROCAL_MATH__`; there the build scripts are the barrier. `CPC_FP_OK` also needs GCC 13 or later (not clang), so an older compiler builds but never runs the cut. Nodes run Ubuntu 24.04, whose GCC is 13.
- **Build scripts:** `cluster/build_linux.sh` refuses the fast-math family in `CC`, `ARCH_FLAGS`, `EXTRA_FLAGS` and `CFLAGS` (`cluster/enum_q_flags.sh`). `replay_job.py` and `certify_consts_a.py` refuse the same in `--cflags` (`cluster/enum_q_flags.py`).
- **No macro injection:** the same guards refuse every way of reaching the preprocessor: `@file` response files, `-D`, `-U`, `-I`, `-include`, `-imacros`, `-Wp,`, `-Xpreprocessor`, `--sysroot`, `-specs`, `-B` and `-fplugin`. A response file would otherwise slip test macros past the `#error`.
- **Allowlists:** `ARCH_FLAGS` may hold only `-march=NAME` and `-mtune=NAME`, and `CC` only one program name. `build_linux.sh` also clears the environment variables from which GCC reads include and tool paths.
- **Compiler environment:** every build of `enum_q` compiles with only the variables of `enum_q_flags.ENV_KEPT` (`PATH`, `HOME`, `TMPDIR`, the locale, `SOURCE_DATE_EPOCH`, `TERM`): `compiler_env()` in the Python builders, `enum_q_clean_env` (`env -i`) in `build_linux.sh` and `test_code.sh`. So `CPATH`, `LPATH` (a folder GCC reads a `specs` file from) and any name not listed yet cannot add a `cpc_allow` row. `build_linux.sh` also unsets the known names (`ENV_CLEARED`).
- **Accepted trust:** gcc and the assembler and linker it runs are found through `PATH`. A fake `gcc` earlier in `PATH` is trusted like the machine itself; no check here can catch it.
- **Repository check:** `checks/test_enum_q_build_flags.py` (part of `make test`) scans every build script and workflow that compiles `enum_q.c`. It runs both guards on each refused form and checks that the compiler refuses such builds.
- **Accurate `log` and trig:** `analysis/test_cube_pair_consts_a.py` compares the running build's weights, `kappa_0`, `K_M(0)` and constants with exact rational enclosures from `astra_a/check_a.py`. It builds at `-O2` and at the node flags `-O3 -fno-math-errno -march=native` and `-march=x86-64-v3`.
- **Exact moments:** after `cpc_cert` passes, every `vb_prepare` call of the slice runs `vb_prepare_checked`, which does each `__int128` step with `__builtin_*_overflow`. It acts on an overflow before either magnitude estimate may return early.
- **After an overflow:** the cut goes off for the rest of the slice and `cpc_ovf` counts one. Checking goes on to the end of the slice (`vb_chk`), and `cpc_ovf_nodes` counts every node where it found an overflow.
- **Level 1:** `vb_prepare(1, ...)` runs before `cpa_prepare` switches checking on, so that one call is unchecked. Its values are below `2^20`, far from any limit.
- **x86-64 only:** every node in `docs/fleet.json` is x86-64 today, so `long double` is the 80-bit x87 format everywhere.
- **No test macros:** `CPA_TEST_CUT`, `CPA_KILL_BELOW`, `CPC_TEST_ALLOW_*`, `CPC_TEST_STOP_AT`, `CPC_TEST_HOOKS` and `CK_DUMP_A*` stop the compile with `#error` unless `ENUM_Q_TEST_BUILD` is also set. The build scripts refuse all of them, `ENUM_Q_TEST_BUILD` included.
- **Who sets `ENUM_Q_TEST_BUILD`:** the unit tests, and `certify_consts_a.py`, whose `CK_DUMP_A` build prints the constants and exits without searching. That script is the one documented exception in the repository scan.
- **Right constants:** `cpc_cert` re-derives the cut's constants on every `E_1` slice where the gate holds, as the next section explains. A failure counts `cpc_cert_fail`.
- **Fused multiply-add:** `-march=native` and `-march=x86-64-v3` let GCC fuse `a*b + c` into one instruction with one rounding instead of two. That never adds a rounding, and the consts test runs at both settings.

## Evaluation methods 0 and 16

GCC reports in `__FLT_EVAL_METHOD__` how much precision it may use inside an expression.
The cut accepts two values, `0` and `16`, because both evaluate `double` as `double`.
GCC gives `16` for CPUs with AVX512-FP16, for example with `-march=sapphirerapids`, or `-march=native` on such a CPU.

| Method | Smallest format | `double` |
|---|---|---|
| `0` | `float` | as `double` |
| `16` | `_Float16` | as `double` |

- **Definition (proven, from the standards):** C23 Annex H.3 and TS 18661-3 say which types each method widens. Method `0` widens only types narrower than `float`, and method `16` only types narrower than `_Float16`. Under both, `float`, `double` and `long double` are evaluated in their own type. This covers the definition only.
- **GCC obeys it (computer-assisted):** that GCC follows the definition for `enum_q.c` rests on checks, not on a proof. `-march=sapphirerapids` and `-march=sapphirerapids -mno-avx512fp16` give byte-identical objects after normalisation, on GCC 15.2 and GCC 13.4, and `analysis/test_cube_pair_fp16_eval.py` passes on both.
- **SSE needed (proven, from the budget's assumptions):** the budget needs `double` arithmetic in the x86-64 SSE unit, and `long double` in the x87 unit at 64-bit precision. `cpc_fpenv_ok` checks the control registers of both on every slice.
- **Same bound (proven, given review 1):** no term of the score bound depends on the evaluation method. `-ffp-contract=fast` is GCC's default for GNU C, so GCC may fuse `a*b + c`. Review 1 charges `48 = 16 * 3` roundings, which matches the fused form. The unfused form has 4 roundings a step, so no term passes through more than 20 roundings, and `20 < 48`. The bound therefore covers both forms.
- **Same results (computer-assisted):** the method `16` object and the `x86-64-v3` object are not the same code. `analysis/test_cube_pair_fp16_eval.py` compares their results on small windows for all 18 `(t, L)` of the gate, and the constants on 20 slices. It is evidence for those cases and that compiler, not a proof.
- **Real FP16 nodes (computer-assisted):** the native test `test_native_build_is_compared` ran, not skipped, on `gcs-cent1` and `aws-west2` (Xeon Platinum 8581C and 8488C), and the cell `A13.1.4` with the cut on matched the committed ledger on both (`cpa-fp16-gcs-1`, `cpa-fp16-aws-1`, 2026-12-30). An exact replay with both evaluators, at the later code `787e2764`, then had `0` failures on an FP16 and a non-FP16 node ([FP16 evidence runs](README.md#fp16-evidence-runs-2026-12-30)).

### Why `-mfpmath` stays forbidden

Method `16` alone does not show that the build uses only SSE for `double`.
With GCC 15.2, `-march=sapphirerapids -mfpmath=both` also reports `16`, while the same flag on `x86-64-v3` reports `-1` (computer-assisted: read from the preprocessor on the laptop).

That flag lets GCC mix SSE and x87 arithmetic, so the precision of a `double` operation is unpredictable and the budget does not cover it.
`CPC_FP_OK` cannot see this. The bans in the build scripts are the only barrier, and the supported build is exactly what they accept.

- **`cluster/build_linux.sh`:** `ARCH_FLAGS` may hold only `-march=NAME` and `-mtune=NAME`; the other flags are fixed in the script.
- **`replay_job.py`, `certify_consts_a.py`:** `--cflags` may hold only the words in `enum_q_flags.ALLOWED`.
- **Not covered:** an `enum_q` compiled by hand with other flags.

### The reference's own error

`cpc_cert` compares with a reference that is itself rounded, so a passed check bounds the true error by the tolerance plus the reference's error.
For the weights that error is at most `1e-13` (computer-assisted: the consts test compares the reference with exact enclosures).

Review 1 allows `1e-11` for each weight. Adding `1e-13` to that raises its bound by `16 * 55^2 * 1e-13`, about `4.9e-9`:

`5.937e-7 + 0.049e-7 < 5.99e-7`

That is still about 60 times smaller than the guard, `3.6e-5` (proven, given review 1 and the `1e-13`).

### How often the check runs

The search and the tests call `cpc_cert` a different number of times.

- **In the search:** `cpa_prepare` calls `cpc_cert` once for each `E_1` slice where the gate holds.
- **In the diagnostic dump:** `ck_dump_a` calls it 1,000 times on one slice, to time it and to show that the verdict is stable. The `pass=1000 reps=1000` in the tests comes from there, not from the search.

## The start-up certification

Once per `E_1` slice, before the cut acts, `cpc_cert` recomputes what the cut reads by a second route.
The weights, `kappa_0` and `K_M(0)` come from a series that shares no code with the energy bank.
It costs about `0.1`–`0.25 ms` once per run and `3`–`15 µs` per slice (laptop, all three builds).

| Value | Second route | Tolerance |
|---|---|---|
| Weights `w_k` | series, no trig | `1e-11` |
| `kappa_0`, `K_M(0)` | same series | `1e-11` |
| Mass `W` | exact integers | `1e-12 max(1, W)` |
| 16 constants | `long double` | `1e-9` |
| Offsets | integers | exact |

- **Weights:** `w_k = 1/k - 2/M + 2(M-k)/M^2 (S(M,k) - S(M,1))` with `S(M,j) = sum_{i>=1} j^2 / (i (M^2 i^2 - j^2))`, as in `check_a.weights`. `cpc_series` sums 4096 terms, smallest first, each an exact integer ratio, and adds the midpoint-rule tail `-(1/2) log(1 - q)` by its power series.
- **Series error:** the tail's truncation is under `2e-16` and the rounding of the sum under `1e-15`. The consts test confirms the reference weights lie within `1e-13` of the exact enclosures, which are themselves about `6e-14` wide.
- **`kappa_0`, `K_M(0)`:** `(1 + S(M,1))/M` and `1 + S(M,1) - log M` (`kernel_a.md` section 8).
- **Mass:** `W = (2 A_1 - 4L - L^2) / L^2` with `A_1 = 2tL - E_1`, from exact integers (`check_a.mass`). The tolerance `1e-12 max(1, W)` is relative when `W >= 1` and absolute (`1e-12`) when `W < 1`.
- **Constants:** the 16 padded constants `cpa_acc[0][b][i]` of `A1B0`, rebuilt in `long double` from the reference `kappa_0`, `K_M(0)` and `W`.
- **Offsets:** `4 cpa_off[b][i][k]` must equal an integer formula exactly.
- **Not a NaN pass:** each comparison is written so that a NaN fails.

### What it proves and what it does not

The check is strong, but it is not an interval proof and not an independent derivation of the constants.
These bullets state its limits plainly.

- **Proves:** in the running binary, on this slice, every weight, `kappa_0`, `K_M(0)`, the mass and the 16 constants agree with a second computation far inside the guard. A wrong bank member, a miscompiled trig sum, a rounded mass or a changed offset is caught.
- **Repeats the formula:** the constants and offsets in `cpc_cert` follow the same production formula as `cpa_prepare`, only in `long double`. They catch a typo, a wrong value or a miscompile, not a wrong formula.
- **Still required:** so `test_cube_pair_consts_a.py` (against `check_a.scores`) and the exact replay (`replay_a.py`, `replay_job.py`) stay required gates before any `ENUM_Q_VERSION` bump.
- **Not interval arithmetic:** the reference uses `long double` with round-to-nearest, not directed rounding. Its error bound (`1e-15`) is an analysis, written in `enum_q.c` and here, not a computed enclosure.
- **Per-node sums:** `cpc_cert` does not check the running sums `cpa_step` forms at each node. Those are covered by the review budgets above and by the replay checks.

## Faults in a run

Any `cpc_ovf > 0`, `cpc_cert_fail > 0` or `cpc_fp_unsupported > 0` in a run is a failure to investigate, not a pass.
The answers stay right, but node counts then differ from a run where the cut stayed on.
A resumed piece starts a new slice, in which the cut can be on again.

- **Recorded everywhere:** fault counters above zero are kept in every configuration, also the default proof one: in the piece's and the row's `research_counters`, as a `CUBE_PAIR_FAULT` note in the row's `stderr` and as a `CUBE_PAIR_FAULT` log line.
- **Not thrown away:** the result is correct, so it is kept; re-running it would only search the same cell again.
- **Never clean:** `check_test_run.fault_problem` reports such a row as a `CUT FAULT` problem, apart from the answer comparison, in the answer check of test runs, the test-run `report.md` and `cluster/ops/evaluate.py` (exit status 3). `q_search.cube_pair_cut_faults(counters)` returns the fault counters above zero.
- **`cpc_ovf_nodes`:** counts every node where the checked moments found an overflow, the first one (which switched the cut off) included. An overflow while the cut is on always counts in `cpc_ovf` too, but `cpc_ovf_nodes` above zero is also treated as a fault on its own, so a row can never pass as clean with it alone.
- **`cpc_fp_unsupported`:** counts the slices refused because `CPC_FP_OK` is `0`, so the build itself is the reason. Each one also counts in `cpc_cert_fail`. A failed `cpc_fpenv_ok` or a failed comparison counts in `cpc_cert_fail` only.
- **Which build it was:** the first such slice of an `enum_q` process prints one `CPC_FP_UNSUPPORTED` line on `stderr`. It gives the compiler version, `FLT_EVAL_METHOD` and the floating-point formats, and `q_search.py` copies it to the worker's log after the `CUBE_PAIR_FAULT` line.

## Tests

These commands run every check named on this page.

```bash
python3 -m unittest analysis.test_cube_pair_consts_a      # constants at -O2 and node flags, cpc_cert's reference, certify_consts_a
python3 -m unittest analysis.test_cube_pair_cut_a         # gate, answers, resume, pieces, fail-closed controls
python3 -m unittest checks.test_enum_q_build_flags        # build guards and script scan
python3 -m unittest analysis.test_cube_pair_faults       # fault counters kept in proof work, answer check
```

- **Fail-closed controls:** `test_cube_pair_cut_a` builds `enum_q` with `-DCPC_TEST_HOOKS=1`. Perturbing a weight, `kappa_0`, a constant, an offset or the mass must fail `cpc_cert` on every slice and leave the cut-off output; a perturbation of `1e-14` must not.
- **Floating-point controls:** each `CPC_TEST_FPENV` setting (`MXCSR` rounding, flush, denormals; x87 rounding, precision) must fail `cpc_cert` and leave the cut-off output.
- **Overflow controls:** a forced overflow after both estimates (`CPC_TEST_OVF_DEPTH`) and one together with the early return (`CPC_TEST_OVF_EST`) must each count `cpc_ovf = 1`, keep checking (`cpc_ovf_nodes > cpc_ovf`) and leave the answers unchanged.
- **Broken copies:** copies of `enum_q.c` that skip `cpc_cert` or the floating-point check, ignore an overflow, test it after the early return or stop checking after it must fail those controls.
