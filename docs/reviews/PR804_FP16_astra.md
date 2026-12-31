# ASTRA review of the FP16 guard repair (PR #804)

This is the ASTRA (`gpt-6.3-astra`, high effort) review of [PR #804](https://github.com/d-day/pisot-search/pull/804), copied unchanged from the reviewer's final report on 2026-12-30.
It is kept so later readers can see the reasoning behind the verdict recorded in [`FABLE_REVIEW.md`](../FABLE_REVIEW.md).

- **Reviewer:** ASTRA, as an independent reviewer.
- **Code reviewed:** the proposed one-clause guard change, compiled in memory, with the draft differential test of #796 at `0bca04b7`; before #804 existed.
- **Later changes:** Drew decided the version bump it recommended: #804 set `ENUM_Q_VERSION = 7`.
- **Evidence runs after it:** [`analysis/cube-pair/README.md`](../../analysis/cube-pair/README.md), "FP16 evidence runs (2026-12-30)".

The text below is the reviewer's own and is not edited.

<!-- docs-lint: off -->

---

# Verdict — Relax only with conditions

**The mathematical case for accepting method `16` is sound under the existing production build restrictions.** I recommend changing the source guard, keeping every other floating-point safeguard, and requiring a real native FP16-node comparison and exact replay before proof use.

I would **not yet approve production activation**. The draft tests exercise a different compiler setting from the proposed production build.

The strongest new evidence is that I compiled the complete enumerator with the proposed guard in memory. On `GCC 15.2`, targeting `Sapphire Rapids`, its object file was byte-identical to the current method-`0` workaround after normalizing the source filename.

## 1. What method `16` means

**Verdict — Sound for evaluation precision. Instruction-by-instruction equivalence is undecided in general.**

### The standard

**Proven from the specification.** The hypothesis is correct, with one refinement. Method `16` specifies a minimum evaluation format of `_Float16`. Method `0` specifies a minimum evaluation format of `float`.

| Type | Method `0` | Method `16` |
|---|---|---|
| `_Float16` | `float` | `_Float16` |
| `float` | `float` | `float` |
| `double` | `double` | `double` |
| `long double` | `long double` | `long double` |

[C23 draft N3096, Annex H.3 paragraph 2](https://www.open-std.org/jtc1/sc22/wg14/www/docs/n3096.pdf#page=569) specifies the rule for supported interchange types `_FloatN`. For the remaining operations, it says “evaluate all other operations and constants to the range and precision of the semantic type”.

[TS 18661-3 draft N1945, page 16](https://www.open-std.org/JTC1/sc22/wg14/www/docs/n1945.pdf#page=26) gives the corresponding rule using “at most the range and precision” of `_FloatN`. The wording difference has no effect here.

[GCC 13 documentation on evaluation methods](https://gcc.gnu.org/onlinedocs/gcc-13.1.0/gcc/C-Dialect-Options.html) explains that the extended values come from TS 18661-3. Its [half-precision documentation](https://gcc.gnu.org/onlinedocs/gcc-13.1.0/gcc/Half-Precision.html) describes the change from emulated `_Float16` arithmetic to native FP16 arithmetic.

The [GCC 13.2 x86 implementation](https://github.com/gcc-mirror/gcc/blob/releases/gcc-13.2.0/gcc/config/i386/i386.cc#L22849-L22895) explicitly selects `FLT_EVAL_METHOD_PROMOTE_TO_FLOAT16` when AVX512-FP16 and SSE arithmetic are enabled.

### Independent compiler checks

**Computer-assisted.** I used WSL Ubuntu, `GCC 15.2.0`, `-O3 -fno-math-errno`, and the actual guard in [`enum_q.c`](/C:/Dev/pisot-search/muse-resume/pipeline/enum_q.c:567).

| Target | Method | Guard |
|---|---:|---:|
| `x86-64-v3` | 0 | 1 |
| `x86-64-v3 -mavx512fp16` | 16 | 0 |
| `sapphirerapids` | 16 | 0 |
| `emeraldrapids` | 16 | 0 |
| `icelake-server` | 0 | 1 |
| `sapphirerapids -mno-avx512fp16` | 0 | 1 |
| `sapphirerapids` with `c11` override | 0 | 1 |

I compiled small functions with `gcc -S` covering the score update, division, long-double reference calculations, constant folding and a vector loop.

- **Scalar doubles.** Both principal targets emitted `vaddsd`, `vmulsd` and `vfnmadd231sd` for the score update.
- **Division.** Both emitted `vdivsd`.
- **Long doubles.** Both used x87 operations including `fldt`, `fmul`, `fsubp`, `fabs`, `fdivp` and `faddp`, with a call to `logl`.
- **Vector doubles.** `x86-64-v3` and `sapphirerapids` used four binary64 lanes. Adding `-mavx512fp16` to `x86-64-v3` produced eight binary64 lanes.
- **Positive control.** The `_Float16` probe produced `vfmadd132sh` on FP16 targets.
- **Enumerator.** I found no half-precision instructions in the six full-source assembly builds inspected, including the proposed relaxed build.

### Contraction and rounding

**Proven conditionally.** The evaluation method describes precision. It does not require identical instruction selection, contraction, vector width, library implementations or constant folding.

[GCC’s optimization documentation](https://gcc.gnu.org/onlinedocs/gcc-15.2.0/gcc/Optimize-Options.html) distinguishes contraction from excess precision. The GNU C default here is `-ffp-contract=fast`.

**Computer-assisted.** I confirmed that default with `gcc -Q --help=optimizers`. With `-ffp-contract=off`, the score probe instead emitted two multiplications and a subtraction.

**Proven conditionally.** The existing budget allows correctly rounded FMA. The earlier [independent mathematical review](/C:/Dev/pisot-search/docs/reviews/CUBE_PAIR_A_astra.md:186) explicitly allows fused operations, and the [error budget](/C:/Dev/pisot-search/analysis/cube-pair/ERROR_BUDGET_A.md:85) discusses contraction.

For the existing direct score update, fusion removes one rounding factor from the usual product-and-subtraction bound. The conservative 48-operation allowance remains sufficient. A fused result can differ from the unfused result.

The existing conversion of a long-double moment to `double` also remains. Neither method eliminates the possibility of rounding twice across that explicit conversion.

## 2. Which guard to approve

**Verdict — Sound with conditions.**

I recommend accepting `0` or `16` in the source and retaining the existing restrictions on compiler flags.

| Option | Recommendation |
|---|---|
| Accept `0` or `16` | **Preferred** |
| Require `_Float16` macros | Unnecessary |
| Add arithmetic self-test | Optional diagnostic |
| Force `c11` reporting | Avoid |
| Disable AVX512-FP16 | Avoid |

**Computer-assisted.** I compared two complete, non-PGO `sapphirerapids` builds.

- The existing guard with `-fpermitted-flt-eval-methods=c11`.
- The proposed guard accepting `16`, with no override.

The assembly differed only in its compiler-options comment and source filename. After normalizing the assembler `.file` directive, both object files had SHA-256:

```text
0334f1510fd5cd04aab4dac70bc03780390665de2a260111afe7d2ad8db7f41d
```

This is strong evidence for that particular compiler and target.

### An important qualification

**Computer-assisted.** `-march=sapphirerapids -mfpmath=both` also reports method `16`, with `__SSE2_MATH__` defined.

GCC documents mixed SSE/x87 arithmetic as having unpredictable rounding precision. The [GCC 13 source](https://github.com/gcc-mirror/gcc/blob/releases/gcc-13.2.0/gcc/config/i386/i386.cc#L22872-L22890) tests the FP16/SSE combination before its mixed-arithmetic fallback.

Consequently, adding `_Float16` format checks would provide little protection against this particular problem. The existing prohibition on `-mfpmath` in the production builders is essential.

**Inferred recommendation.** Keep the supported build contract explicit. An arbitrary compiler invocation that happens to satisfy `CPC_FP_OK` is insufficient evidence for proof use.

### Existing nodes and versioning

**Computer-assisted.** [`update.sh`](/C:/Dev/pisot-search/cluster/node/update.sh:122) rebuilds on an `enum_q.c` change, missing binary or incomplete build. A flag-only change does not reliably rebuild installed binaries.

The current [`ENUM_Q_VERSION`](/C:/Dev/pisot-search/muse-resume/pipeline/q_search.py:33) is `6`.

**Inferred recommendation.** I recommend a version bump, subject to Drew’s `PROOF-PATH` decision. The change activates pruning on machines that previously traversed the uncut tree. Search identity, checkpoint comparisons and reproducibility justify separating those runs.

The bump is a compatibility and evidence decision. The mathematical inequality itself has not changed.

## 3. Error budget, certification and diagnostics

**Verdict — Sound with conditions.**

### Numerical budget

**Proven under the documented assumptions.** Re-evaluating the displayed arithmetic in [`ERROR_BUDGET_A.md`](/C:/Dev/pisot-search/analysis/cube-pair/ERROR_BUDGET_A.md:42) gives

\[
10^{-7}+16(55^2\,10^{-11}+220\,10^{-12})
+\frac{48(10^6+16\cdot3\cdot55^2)}{2^{53}-48}
=5.93623\cdot10^{-7}.
\]

The smallest stated margin is approximately \(3.60\cdot10^{-5}\). Method `16` adds no new rounding term under the supported build contract.

I would clarify one existing detail. A comparison against an approximate reference must include the reference’s own error. Even allowing another \(10^{-13}\) per weight gives approximately \(5.985\cdot10^{-7}\) in the same calculation, still comfortably inside the margin.

### Start-up certification

**Computer-assisted source inspection.**

- [`cpc_series`](/C:/Dev/pisot-search/muse-resume/pipeline/enum_q.c:604) uses long-double ratios and a 4,096-term series.
- [`cpc_reference`](/C:/Dev/pisot-search/muse-resume/pipeline/enum_q.c:612) caches the reference for the current order.
- [`cpc_cert`](/C:/Dev/pisot-search/muse-resume/pipeline/enum_q.c:662) checks the weights, kernel values, mass, 16 padded constants and exact offsets.
- [`cpa_step`](/C:/Dev/pisot-search/muse-resume/pipeline/enum_q.c:774) performs the running double-precision score updates.

Neither evaluation method changes the semantic types of these expressions.

**Correction.** Production calls `cpc_cert` once per eligible slice at [`enum_q.c:751`](/C:/Dev/pisot-search/muse-resume/pipeline/enum_q.c:751). The 1,000 calls occur in the diagnostic dump at [`enum_q.c:831`](/C:/Dev/pisot-search/muse-resume/pipeline/enum_q.c:831).

`logl` accuracy remains a library assumption. `fabsl` takes the absolute value of an already-rounded difference. Constant folding, library calls and reference arithmetic retain their existing assumptions. The certification checks constants, without independently verifying every running score.

### Other ways the cut can change

| Property | Consequence |
|---|---|
| GCC below `13`, Clang | Guard rejects |
| Different long-double ABI | Guard rejects |
| `-mfpmath=387` | Method `2`, rejected |
| Mixed SSE/x87 | Potential excess precision |
| Fast-math family | Build rejection required |
| FMA availability | Rounding sequence changes |
| AVX512 vectorization | Lane width may change |
| Different `libm` | Constant differences possible |
| MXCSR/x87 settings | Runtime rejection |
| PGO | Generated code may change |

**Computer-assisted.** [`build_linux.sh`](/C:/Dev/pisot-search/cluster/build_linux.sh:9) defaults to `PGO=1`. This is an important difference from the draft’s ordinary `-O3` comparison.

### Make rejection visible

**Inferred recommendation.** Retain fail-closed behavior and add `cpc_fp_unsupported`, counting eligible slices rejected by the compile-time predicate.

- Keep incrementing `cpc_cert_fail` for compatibility.
- Emit one diagnostic per process with compiler version, evaluation method and floating-point formats.
- Retain the new counter in proof rows and `CUBE_PAIR_FAULT` reports.
- Require supported native builds to pass a separate CI assertion.

Update the parser and fault lists in [`q_search.py`](/C:/Dev/pisot-search/muse-resume/pipeline/q_search.py:95) and [`check_test_run.py`](/C:/Dev/pisot-search/analysis/check_test_run.py:93).

A supported production build with an unexpectedly disabled guard should fail its build-readiness check. The enumerator should still continue uncut if it encounters an unsupported environment.

## 4. What the existing evidence establishes

**Verdict — Undecided for production.**

I verified that draft [PR `#796`](https://github.com/d-day/pisot-search/pull/796) remains open at `0bca04b7` and read its test source.

**Computer-assisted source inspection.** Its `Differential` class adds `C11` to every FP16 comparison build at line `239`, including its optional native build.

| Evidence | Coverage |
|---|---|
| Static disassembly | Half-instruction detection |
| Positive control | Detector sensitivity |
| 18 windows | All enabled `(t,L)` pairs |
| 20 dumps | First qualifying slices |
| Weight perturbation | Comparison sensitivity |
| Current guard tests | Existing rejection behavior |

The reported output equality is useful evidence for the tested workaround. Only two windows reportedly contain survivors. The other windows primarily test traversal and pruning counters.

It does not establish the following.

- Arithmetic with the proposed guard enabled under method `16`.
- Execution on actual AVX512-FP16 hardware.
- Production PGO behavior.
- Equality against a genuinely cut-off baseline throughout the differential.
- Correctness of every score, slice or possible completion.
- The claimed affected fleet fraction.

My normalized object comparison closes part of the first gap for one compiler and one non-PGO target.

## 5. Minimal change I would approve

**Verdict — Sound with the following specification.**

### Source

Keep the current predicate and change only the evaluation-method clause.

```c
// GCC's TS 18661-3 method 16 uses _Float16 as the minimum
// evaluation format. Like method 0, it evaluates double and
// long double at their own precision on the supported x86-64
// SSE build. Mixed x87/SSE and unsafe math flags remain forbidden.
// See analysis/cube-pair/ERROR_BUDGET_A.md.
#if defined(__x86_64__) && FLT_RADIX == 2 && \
    DBL_MANT_DIG == 53 && DBL_MAX_EXP == 1024 && \
    LDBL_MANT_DIG == 64 && defined(__FLT_EVAL_METHOD__) && \
    (__FLT_EVAL_METHOD__ == 0 || __FLT_EVAL_METHOD__ == 16) && \
    defined(__GNUC__) && !defined(__clang__) && __GNUC__ >= 13
#define CPC_FP_OK 1
#else
#define CPC_FP_OK 0
#endif
```

Leave the gate, thresholds, certification tolerances, environment checks and overflow checks unchanged.

### Error-budget additions

Add a short section to [`ERROR_BUDGET_A.md`](/C:/Dev/pisot-search/analysis/cube-pair/ERROR_BUDGET_A.md:68) covering these points.

- The C23 Annex H.3 and TS 18661-3 definitions.
- The required x86-64 SSE double evaluation and x87 extended precision.
- Why the existing score bound covers fused and unfused evaluation.
- The mixed-arithmetic counterexample and build restrictions.
- The reference’s own error in the tolerance calculation.
- The distinction between production certification and the repeated diagnostic dump.

### Tests

**Required changes to `#796`.**

1. Make unmodified method-`16` flags the primary positive differential. Retain the `c11` override as a third comparison.
2. Replace `test_current_guard_is_off_for_fp16_targets` with an assertion that both method-`16` and override builds return `1`.
3. Replace `test_current_guard_turns_the_cut_off_in_an_fp16_run` with positive certification and actual pruning assertions.
4. Compare against the explicit `ENUM_Q_CUBE_PAIR_A=0` baseline.
5. Retain the half-instruction positive control and negative checks.
6. Require the native comparison in the designated FP16 hardware test. A skipped native comparison leaves that acceptance criterion undecided.

**Required CI repair.** [`test_cube_pair_consts_a.py:105`](/C:/Dev/pisot-search/analysis/test_cube_pair_consts_a.py:105) derives `BUILD_CERT` from the guard under test. Lines [`299–301`](/C:/Dev/pisot-search/analysis/test_cube_pair_consts_a.py:299) then accept zero passes whenever that same guard rejects the build.

Determine expected platform support independently from the compiler identity, ABI and approved build configuration. On supported x86-64 GCC builds, require:

- Successful preprocessing of the native build.
- `CPC_FP_OK == 1`.
- `pass == reps == 1000`.
- The existing reference and exact-enclosure checks.

Keep the unsupported-platform and deliberate `-mfpmath=387` and `-mlong-double-64` fallback tests.

### PR order

1. **Evidence.** Finish `#796` as the baseline characterization, clearly labeling its current guard expectations as temporary.
2. **Diagnostics.** Add the specific rejection counter and fault-reporting tests.
3. **Guard.** Change the predicate, invert the temporary expectations, repair independent CI expectations and document the budget together.
4. **Proof activation.** Obtain native evidence, exact replay and Drew’s decision on versioning before merging any change that activates the guard on proof nodes.

## Exact evidence still missing

I would require the following before approval.

- **Native hardware.** A real AVX512-FP16 node reporting method `16`, with the actual compiler version and production build flags recorded.
- **Production binary.** Test the PGO build produced by the node builder, including a check of the final binary’s assembly.
- **Differential.** One short eligible cell or approved window with nonzero cuts, preferably containing survivors, and identical ordered candidate output against the cut-off baseline.
- **Certification.** Zero `cpc_cert_fail`, `cpc_fp_unsupported`, `cpc_ovf` and `cpc_ovf_nodes`. Positive evidence that pruning ran.
- **Replay.** Exact rational replay of actual native-build deaths, including deep prefixes and cases nearest the threshold. Preserve the independent evaluator as a second check.
- **Compatibility.** Resume and split checks across the chosen version boundary, plus the existing witness controls.

Use the dashboard-visible harness and the usual approval process. I have not selected or powered on a node.

### Earlier reviews to reopen

- [`CUBE_PAIR_A_astra.md`](/C:/Dev/pisot-search/docs/reviews/CUBE_PAIR_A_astra.md:178) — Reopen the compiler-assumption and native-build evidence. The underlying score inequality remains applicable.
- [`CUBE_PAIR_A_pr782_astra.md`](/C:/Dev/pisot-search/docs/reviews/CUBE_PAIR_A_pr782_astra.md:40) — Reopen evidence that default activation actually prunes on each supported build, along with version and checkpoint compatibility.
- [`q_search.py:43`](/C:/Dev/pisot-search/muse-resume/pipeline/q_search.py:43) — Its comment still describes the old narrower gate. The actual version-`6` table contains 18 pairs.

## What I did not check

I did not execute the enumerator, the grid tests, the draft differential, a replay, PGO training or any cloud operation. I did not independently verify the reported fleet percentages or previous runtime measurements.

I inspected GCC 13 source and documentation but compiled only with GCC 15.2. I made no repository edits and removed both scratch directories.

**Rules applied:** `HONEST-TESTS`, `PROVE-IT`, `DIAGNOSE-FIRST`, `HARNESS-ONLY`, `PROOF-PATH`, `NO-SECRETS`, `SUBAGENT-SCOPE` and `FRESH-REVIEW`.

**Inapplicable:** `BRANCH-FLOW`, `COST-GUARD`, `MODEL-ROUTING` and deployment procedures for this read-only independent review. 🐤
