# Error budget of the `A1B0` cube-pair cut

The real cube-pair cut in the `A1B0` tree (`ENUM_Q_CUBE_PAIR_A=1`) uses ordinary floating-point numbers to decide whether to skip a branch of the search.
Rounding errors could in principle make it skip a branch that holds a Pisot polynomial.

This page shows that the safety margin is far larger than any rounding error.
It lists the assumptions that needs and the test or check that enforces each one.

The cut is described in [`README.md`](README.md), section "The real cut in `A1B0`".
Its mathematics is in `astra_a/kernel_a.md` and `astra_a/proof_a.md`.
This page adds nothing to the mathematics; it covers only the arithmetic of the running program.

## The budget in plain English

A branch is skipped only when a score falls clearly below zero, not merely below zero.
The required gap, called the guard, is at least `3.4e-5`.
Two independent reviews bounded the total rounding error at under `6e-7` and `1e-10`: the guard is at least 57 times the larger one.

- **Score:** each of the four bits keeps four running scores, `cpa_acc` in `muse-resume/pipeline/enum_q.c`. A bit is cleared when one of its scores drops below the guard, and a branch is skipped when all four bits are clear.
- **Guard:** `1e-5 + J log(1 + 1e-6)` with `J >= 2t - 2`. The `1e-5` is written in the test (`CPA_KILL_BELOW`); the `J log(1 + 1e-6)` comes from padding the mass by `1e-6` inside the constant.
- **Fail closed:** where the program cannot vouch for its own constants or integers, it switches the cut off for that slice. The search then goes on without the cut, so the answers do not change.

## The numbers

These are the bounds and measurements behind the budget.
"Measured" rows come from `analysis/test_cube_pair_consts_a.py` on `t` = 13–17, at all three build settings.

| Quantity | Value |
|---|---|
| Guard, `t = 13` | ≥ `3.4e-5` |
| Error, review 1 | < `5.94e-7` |
| Error, review 2 | < `1e-10` |
| Weights, measured | ≤ `6e-17` |
| Constants, measured | ≤ `1.2e-13` |
| Mass, measured | ≤ `3e-16` |
| Moments, bound | < `7.15e35` |
| `__int128` limit | ≈ `1.7e38` |

- **Guard:** at `t = 13`, `J >= 24`, so the guard is at least `1e-5 + 24e-6`. It grows with `t`.
- **Review 1:** `1e-7 + 16 (55^2 1e-11 + 2 * 110 * 1e-12) + 48/(2^53 - 48) (1e6 + 16 * 3 * 55^2) < 5.94e-7`. It allows `1e-7` for the padded constant, `1e-11` for each weight and `1e-12` for each charged moment, over at most 16 steps with charged values under 55 in size.
- **Review 2:** a separate estimate for genuine completions with `t <= 20` and `L <= 40`; it found the constants within `5.3e-17` (weights) and `1.7e-16` (`K_M(0)`) of 50-digit values.
- **Measured:** the gap between the running build's values and `cpc_cert`'s independent reference values (below). These are far smaller than the reviews' allowances.
- **Moments:** the scaled integer Newton sums stay below `(n + 34) 6^t L^n`, under `7.15e35` up to `L = 17`, on every path that can still be completed. Paths that cannot be completed are covered by the overflow check below.

## Assumptions and what enforces them

The budget holds only under the assumptions in this table.
Each row names the place that stops the cut, the build or the test suite when the assumption fails.

| Assumption | Enforced by |
|---|---|
| binary64, double evaluation | `CPC_FP_OK` |
| Round to nearest | `cpc_cert` |
| No fast-math | `#error`, build scripts |
| Accurate `log`, trig | consts test, `cpc_cert` |
| Exact `__int128` moments | `vb_prepare_checked` |
| x86-64 only | `CPC_FP_OK` |
| No test macros | `#error`, build scripts |
| Right constants at run time | `cpc_cert` |

- **binary64, double evaluation:** `CPC_FP_OK` in `enum_q.c` is `1` only on x86-64 with a 64-bit `long double` mantissa and `__FLT_EVAL_METHOD__ == 0`. Elsewhere `cpc_cert` fails, so the cut never acts.
- **Round to nearest:** `cpc_cert` calls `fegetround()` on every slice and fails unless it returns `FE_TONEAREST`.
- **No fast-math:** `enum_q.c` stops with `#error` when the compiler defines `__FAST_MATH__`, `__FINITE_MATH_ONLY__`, `__ASSOCIATIVE_MATH__` or `__RECIPROCAL_MATH__` (GCC sets these for `-ffast-math`, `-Ofast`, `-funsafe-math-optimizations` and similar). `cluster/build_linux.sh` refuses those flags in `CC`, `ARCH_FLAGS`, `EXTRA_FLAGS` and `CFLAGS` (`cluster/enum_q_flags.sh`), and `replay_job.py` refuses them in `--cflags`.
- **Repository check:** `checks/test_enum_q_build_flags.py` (part of `make test`) scans every build script and workflow that compiles `enum_q.c`, runs the shell guard and checks that the compiler refuses such builds.
- **Accurate `log` and trig:** `analysis/test_cube_pair_consts_a.py` compares the running build's weights, `kappa_0`, `K_M(0)` and constants with exact rational enclosures from `astra_a/check_a.py`. It builds at `-O2` and at the node flags `-O3 -fno-math-errno -march=native` and `-march=x86-64-v3`.
- **Exact moments:** while the cut is on, `vb_prepare_checked` does every `__int128` step with `__builtin_*_overflow`. An overflow its magnitude estimate missed switches the cut off for the rest of the slice and counts `cpc_ovf`.
- **x86-64 only:** every node in `docs/fleet.json` is x86-64 today, so `long double` is the 80-bit x87 format everywhere.
- **No test macros:** `CPA_TEST_CUT`, `CPA_KILL_BELOW`, `CPC_TEST_ALLOW_*`, `CPC_TEST_STOP_AT`, `CPC_TEST_HOOKS` and `CK_DUMP_A*` stop the compile with `#error` unless `ENUM_Q_TEST_BUILD` is also set, which only the unit tests do. The build scripts refuse all of them, `ENUM_Q_TEST_BUILD` included.
- **Right constants:** `cpc_cert` re-derives the cut's constants on every `E_1` slice where the gate holds, as the next section explains. A failure counts `cpc_cert_fail`.
- **Fused multiply-add:** `-march=native` and `-march=x86-64-v3` let GCC fuse `a*b + c` into one instruction with one rounding instead of two. That never adds a rounding, and the consts test runs at both settings.

## The start-up certification

Once per `E_1` slice, before the cut may act, `cpc_cert` recomputes all the cut reads by a second route.
The second route shares no code with the energy bank that produced the values.
It costs about `0.1`–`0.25 ms` once per run and `3`–`15 µs` per slice (laptop, all three build settings).

| Value | Second route | Tolerance |
|---|---|---|
| Weights `w_k` | series, no trig | `1e-11` |
| `kappa_0`, `K_M(0)` | same series | `1e-11` |
| Mass `W` | exact integers | `1e-12` relative |
| 16 constants | `long double` | `1e-9` |
| Offsets | integers | exact |

- **Weights:** `w_k = 1/k - 2/M + 2(M-k)/M^2 (S(M,k) - S(M,1))` with `S(M,j) = sum_{i>=1} j^2 / (i (M^2 i^2 - j^2))`, as in `check_a.weights`. `cpc_series` sums 4096 terms, smallest first, each an exact integer ratio, and adds the midpoint-rule tail `-(1/2) log(1 - q)` by its power series.
- **Series error:** the tail's truncation is under `2e-16` and the rounding of the sum under `1e-15`. The consts test confirms the reference weights lie within `1e-13` of the exact enclosures, which are themselves about `6e-14` wide.
- **`kappa_0`, `K_M(0)`:** `(1 + S(M,1))/M` and `1 + S(M,1) - log M` (`kernel_a.md` section 8).
- **Mass:** `W = (2 A_1 - 4L - L^2) / L^2` with `A_1 = 2tL - E_1`, from exact integers (`check_a.mass`).
- **Constants:** the 16 padded constants `cpa_acc[0][b][i]` of `A1B0`, rebuilt in `long double` from the reference `kappa_0`, `K_M(0)` and `W`.
- **Offsets:** `4 cpa_off[b][i][k]` must equal an integer formula exactly.
- **Not a NaN pass:** each comparison is written so that a NaN fails.

### What it proves and what it does not

The check is independent and strong, but it is not an interval proof.
These bullets state its limits plainly.

- **Proves:** in the running binary, on this slice, every weight, `kappa_0`, `K_M(0)`, the mass and the 16 constants agree with a second computation far inside the guard. A wrong bank member, a miscompiled trig sum, a rounded mass or a changed offset is caught.
- **Not interval arithmetic:** the reference uses `long double` with round-to-nearest, not directed rounding. Its error bound (`1e-15`) is an analysis, written in `enum_q.c` and here, not a computed enclosure.
- **Same formula for the logs:** the constants' logarithm terms use the same formula as the running code, in `long double` (`logl`) instead of `double`. Whether that formula matches the mathematics is checked by the consts test against `check_a.scores`, not by `cpc_cert`.
- **Per-node sums:** `cpc_cert` does not check the running sums `cpa_step` forms at each node. Those are covered by the review budgets above and by the replay checks (`replay_a.py`, `replay_job.py`).

## Tests

These commands run every check named on this page.

```bash
python3 -m unittest analysis.test_cube_pair_consts_a      # constants at -O2 and node flags, cpc_cert's reference
python3 -m unittest analysis.test_cube_pair_cut_a         # gate, answers, resume, pieces, fail-closed controls
python3 -m unittest checks.test_enum_q_build_flags        # build guards and script scan
```

- **Fail-closed controls:** `test_cube_pair_cut_a` builds `enum_q` with `-DCPC_TEST_HOOKS=1`. Perturbing a weight, `kappa_0`, a constant, an offset or the mass must fail `cpc_cert` on every slice and leave the cut-off output; a perturbation of `1e-14` must not. A forced overflow (`CPC_TEST_OVF_DEPTH`) must count `cpc_ovf` and leave the answers unchanged.
- **Broken copies:** copies of `enum_q.c` that skip `cpc_cert` or ignore an overflow must fail those controls.
