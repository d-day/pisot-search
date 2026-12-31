# Fable review of the FP16 guard repair (PR #804)

This is the Fable (`math-fable`) review of [PR #804](https://github.com/d-day/pisot-search/pull/804), copied unchanged from the reviewer's final report on 2026-12-30.
It is kept so later readers can see the reasoning behind the verdict recorded in [`FABLE_REVIEW.md`](../FABLE_REVIEW.md).

- **Reviewer:** Fable, as an independent mathematics reviewer.
- **Code reviewed:** the #804 branch, with `enum_q.c` at `c8e12be3`, before the wording fixes.
- **Later changes:** Fable's four wording fixes were applied to `ERROR_BUDGET_A.md` before the merge; the native-node evidence it asked for was then run.
- **Evidence runs after it:** [`analysis/cube-pair/README.md`](../../analysis/cube-pair/README.md), "FP16 evidence runs (2026-12-30)".

The text below is the reviewer's own and is not edited.

<!-- docs-lint: off -->

---

**Verdict: approve with conditions.** The relaxed guard is mathematically sound: method `16` changes no `double` or `long double` operation in `enum_q.c`. The conditions are evidence on real FP16 hardware before proof use, and three wording fixes in the budget.

Scratch folder `/home/d-day/pr804-review-scratch` (WSL) is deleted, and the repository working tree is untouched. I staged scripts in Git Bash `/tmp` and removed them too.

## 1. What method 16 promises — sound

- **Standard (inferred, from memory of C23 H.3 / TS 18661-3):** method `16` evaluates only types no wider than `_Float16` in `_Float16`; `float`, `double` and `long double` keep their own type, as under `0`.
- **No affected types (verified):** `enum_q.c` at `c8e12be3` has no `float`, `_Float16`, `float_t`, `double_t`, FP pragmas or `fesetround`.
- **Same code (computer-assisted, strongest evidence):** `-march=sapphirerapids` and `-march=sapphirerapids -mno-avx512fp16` (method `0`) give byte-identical objects. This holds on GCC 15.2 (also `emeraldrapids`, `graniterapids`) and GCC 13.4.
- **Mirror functions (computer-assisted):** `cpa_step` scores use `vaddsd`, `vmulsd`, `vfnmadd213sd`; `cpc_series`, `cpc_reference` and the `cpc_cert` comparison are x87 only. Per-function operations match across `x86-64-v3`, `sapphirerapids`, `emeraldrapids`.
- **Vector width:** no `zmm` and no approximate-reciprocal instruction in any object; no half-precision instruction in the four FP16 objects built with GCC 15.2 or in the GCC 13.4 `sapphirerapids` object.
- **Budget:** unchanged. I re-derived `5.9362e-7`, plus `16 * 55^2 * 1e-13 = 4.84e-9`, giving `5.985e-7`, against `3.5999987e-5` (t=13) to `4.1999984e-5` (t=16).

## 2. Other routes to method 16 — sound with conditions

Guard value read from the preprocessor on GCC 15.2:

| Flag | Guard | Barrier |
|---|---|---|
| `-mfpmath=both` + FP16 | `1` | builders only |
| `-mfpmath=both`, no FP16 | `0` | guard |
| `-mfpmath=387` | `0` | guard |
| `-mlong-double-64` | `0` | guard |
| `-ffast-math` family | `1` | `#error` |
| `-fexcess-precision=*` | `1` | allowlists |
| `-fpermitted-flt-eval-methods=*` | `1` | allowlists |
| `-mavx512fp16` alone | `1` | allowlists |
| `-ffp-contract=off` | `1` | allowlists |
| `-fno-trapping-math` | `1` | allowlists |
| clang | `0` | guard |

- **`-mfpmath=both` is a real hole in the guard (verified):** it reports `16` on GCC 13.4 and 15.2, and x87 instructions in the whole object rise from 2,963 to 3,394 (15.2). No predefined macro differs from the plain build, so C cannot detect it.
- **Fast-math detail:** a lone `-fassociative-math` compiles, because GCC ignores it without its companion flags.
- **`-fexcess-precision`, `-fno-trapping-math`:** safe for doubles by inference only; I did not compare code.
- **Clang:** read from the source, not run.
- **Builders block it (verified):** `ARCH_FLAGS` exits 2 for all 20 flags I tried, including `--machine-fpmath=both` and `--optimize=fast`. `CFLAGS` and `EXTRA_FLAGS` never reach the compiler (a fake `CC` logged only the fixed flags). `compiler_words`, `certify_consts_a.py` and `replay_job.build` refuse them.
- **Fixed flags:** `test_code.sh`, `sounding_job.py`, `Makefile` and `tests.yml` take no flag input.
- **`FORBIDDEN` misses the long spellings (verified), as the author said.** It also misses `-mlong-double-64`, `-fsingle-precision-constant` and `-mrecip`; the allowlists stop them.
- **CI test change is real (verified):** with the guard mutated to reject method `0`, the new test fails 25 times (18 in `test_start_up_certification`) and the old test passes with 11 skips. On the unmodified head, 21 tests pass.

## 3. The new budget section — sound, three fixes wanted

- **"Same bound" reasoning is loose:** `48 = 16 * 3` matches the fused form (add, multiply, FMA), and unfused has 4 roundings a step. GCC 13.4 emits a mix. The bound still holds, since no term passes through more than 20 roundings, and 20 < 48 (my derivation, given review 1's data bounds).
- **"Same code" is mislabelled:** `x86-64-v3` and FP16 objects differ; only the results match. The B-versus-C object equality shows just that the `c11` flag changes no code.
- **"Proven, from the standards"** covers the definition only; that GCC obeys it is computer-assisted.
- **Correct as written:** the once-per-slice `cpc_cert` call (`enum_q.c:757`), the 1,000-repeat dump (`:835`), the `-mfpmath` paragraph and the `5.99e-7` arithmetic.
- **Cosmetic:** the numbers table still shows `5.94e-7`.

## 4. Evidence

- **Established (my runs):** `test_cube_pair_fp16_eval` passes on GCC 15.2 and GCC 13.4 (17 tests, 1 skip). That covers 24 windows, 200,206 cuts, 2 survivors, 20 constants slices bit-for-bit and PGO agreement.
- **Not established:** the only FP16 binary ever executed is the synthetic `x86-64-v3 -mavx512fp16`. `sapphirerapids` is compile-only.
- **Required before a proof node:**
  1. On a real FP16 node with its own GCC, the FP16 test with the `native` target not skipped, and the constants test passing.
  2. The `build_linux.sh` PGO binary there, compared with `ENUM_Q_CUBE_PAIR_A=0` through the harness: same survivors, `cpc_cert_fail=0`, `cpc_ovf=0`, cuts above 0.
  3. Exact replay of that node's prunes, both evaluators. `replay_job.py` builds without PGO, so it needs a PGO-versus-plain counter comparison beside it.
  4. Same cells on an FP16 and a non-FP16 node, with any counter difference explained.
  5. A piece started by the old binary and resumed by the new one.
- **`ENUM_Q_VERSION`:** the mathematics does not call for a bump; rule, thresholds and gate are unchanged. Old FP16 rows should already carry `cpc_cert_fail > 0` (read from code, not from stored rows). Item 5 is needed either way.

## 5. Findings by severity

- **Medium, verified by reading:** `Builds.setUpClass` (`test_cube_pair_fp16_eval.py`, about lines 281–292) skips `Differential`, `ProfileGuided` and `Guard` on a CPU without the AVX-512 subsets. CI then stays green on compile-only checks.
- **Medium, verified:** the `-mfpmath=both` hole above is opened by this PR. The repository scan uses `FORBIDDEN`, so a future script hard-coding `--machine-fpmath=both` would likely pass it (inferred).
- **Low:** `test_native_build_is_compared` asserts only `(16, 1)` and compares nothing itself.
- **Low:** `q_search.py:43` is correct (5+4+4+5 = 18). Line 42 says "v5" while `enum_q.c:45` says 6 (already there before this PR).

## Not checked

- **Hardware:** a real AVX512-FP16 CPU, an executed `sapphirerapids` binary, emulation.
- **Compilers:** clang, GCC 14, the nodes' exact GCC 13 build, `-m32` and `-mx32`.
- **Sources:** the standards' text and GCC source (memory only); review 1's original derivation, which is not in the repository.
- **Tests:** the constants test under GCC 13, `test_cube_pair_cut_a`, full `make test` and `make check`, behaviour on CI runners.
- **Project state:** ledger rows, nodes, `update.sh`, and the cube-pair mathematics itself.

Rules applied: `FRESH-REVIEW`, `HONEST-REPORT`, `PROVE-IT`, `CLAIM-LEVELS`, `HEAVY-COMPUTE` (unit tests only), `SUBAGENT-SCOPE`, `NO-SECRETS`, `PLAIN-FIRST`, `LAYOUT-CAPS`, `TABLES`. Not applicable: `CANARY`, `COST-GUARD`, `BRANCH-FLOW`, `APPROVAL-GATE` (nothing gated was done).
