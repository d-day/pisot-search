# `certcheck-fast`: certificate checker with a fast path

`certcheck-fast` puts a rigorous fixed-point interval checker in front of `certcheck`, falling back to exact GMP arithmetic whenever the fast path cannot decide.\
Status: **computed; reviewed once, not independently.**

Written on `2026-12-23` by an Opus 5.5 session as a copy of `../certcheck` (Fable's unreviewed exact checker); `../certcheck` was not modified.\
Mathematics, record format, CLI flags, and derivation findings are identical to [`../certcheck/README.md`](../certcheck/README.md).

## Terms

These short names describe the interval arithmetic and fallback design below.

| Term | Meaning |
| :--- | :--- |
| Outward rounding | Rounding the lower end down and the upper end up so the true number always stays inside the interval. |
| Fixed-point `i128` | 128-bit integer representing a number scaled by `2^64` (exact integer shifts, no float mantissa drift). |
| Enclosure | Rigorous interval `[lo, hi]` known to contain an algebraic or transcendental value. |
| Fallback | Handing a record to the original exact GMP checker when the fast path returns `None`. |

## Review summary

An Opus 5.5 `hard-opus` subagent reviewed `src/fast.rs`, `src/fastq.rs`, `src/jsonfast.rs`, `src/rootmode.rs` enclosures, `src/table.rs`/`src/leafmode.rs` edits, and `src/main.rs` bound logic line by line (code inspection only).

Because the reviewer shares the author's model family, an independent review by ASTRA or Fable is still needed, and the exact checker itself was not covered.

| Review item | Outcome |
| :--- | :--- |
| Soundness of fast path | No route found for the fast path to accept any certificate that the exact checker rejects. |
| "Least negative proved bound" gap | Fixed: replaced top-16 exact recompute with the provably exact per-group decreasing-key recompute below. |
| Robustness nits | Fixed: checked `i128` arithmetic in coverage enclosures, checked `Iv::neg`, and corrected two wrong comments. |

## Measured results (128 MB port sample)

These timings were taken on a laptop in WSL by hand before the test-run rule.\
No timings exist yet on cluster nodes or the full corpus.

| Sample | Records | Original (4 threads) | Fast (4 threads) | Speedup |
| :--- | :--- | :--- | :--- | :--- |
| `chk87` (root mode) | 39,855 | 34.9 s | 0.97 s | ~36× |
| `l2` (root mode, level 2) | 57,194 | 84.9 s | 1.61 s | ~53× |
| `leafs` (leaf mode) | 9,335 + 5,128 claims | 8.8 s | 0.49 s | ~18× |
| `fbx` (root mode) | 310,973 | Not timed | 9.3 s | — |

On 1 thread, `chk87` fell from 119.6 s to 3.0 s (~40×), and `leafs` fell from ~33 s to 1.3–1.8 s (laptop timings vary).

### Correctness checks on the sample

Every check below ran on the 128 MB sample and produced zero disagreements.

| Check | Result |
| :--- | :--- |
| Output parity | Identical to original binary (except wall time) across `chk87`, `leafs`, `l2`, `hard`, `l2trial`, `l2trial_m3`, and `fbx` (~450,000 certificates). |
| `CERTCHECK_MODE=both` | 0 disagreements on every directory on an earlier build; rerun on `chk87` and `leafs` on the final build with 0 disagreements. |
| Root isolation | Fast and exact isolation agree on all 5,128 distinct $Q$ in the leaf sample (`fastq::tests::real_q`). |
| Fallback rate | ~1 record in 3,000 falls back to exact GMP (coordinates within ~`1e-10` of an auxiliary root where `2^-64` enclosures are too coarse). |

## How it works

Every leaf certificate tries the fast path first (`src/fast.rs`).\
The fast path can never reject a certificate on its own.

| Fast-path return | Condition | Action |
| :--- | :--- | :--- |
| `Some` (accept) | All exact structural checks pass, rigorous upper bound `U_fast >= U_exact` holds, and `U_fast < 0` (so `U_exact <= U_fast < 0`). | Certificate accepted without running exact GMP. |
| `None` (fallback) | Interval contains `0`, overflow, non-power-of-two denominator, failed check, or panic. | Exact GMP checker runs and produces the verdict and error message. |

### Exact "least negative proved bound" (`process_group` in `src/main.rs`)

1. **Key each fast-accepted record:** store `Rational::to_f64` of its fast upper bound (monotone, so never below its exact printed bound).
2. **Recompute from largest down:** per group, recompute exact bounds in decreasing key order while `key > largest_exact_bound_seen` (spanning prior groups, exact-path records, and recomputed records).
3. **Stop once dominated:** no remaining record can raise the maximum, so the printed value matches the original checker bit for bit.

### Component map

This table shows what each fast component replaces and how it stays sound.

| Part | File | Replacement for exact code |
| :--- | :--- | :--- |
| Tangent bound (root & leaf) | `src/fast.rs` | `i128` fixed point (64 fraction bits) with outward rounding; one `ln` per term via `ln(1 + k/128)` table + `atanh` series; gradient sums `1/d` in `binary64` with Higham error bound. |
| Linear upper bound | `FLin` in `src/fast.rs` | `LinForm::upper` with interval coefficients (valid because monotone non-decreasing in coefficients and `hi_k`). |
| Point comparisons | `src/table.rs` (`PtData.fx`) | `2^-64` enclosure per point; disjoint enclosures skip GMP, overlaps fall back to exact comparison. |
| Claim coverage (empty sums) | `Layout::sums_ctx` in `src/rootmode.rs` | Fixed-point enclosures decide each `A1`; exact sums run lazily only on overlap. |
| Roots of $Q$ (leaf mode) | `src/fastq.rs` | Aberth in `binary64`, 192-bit fixed-point Newton, exact sign-change proof on aligned `2^-88` cells, and exact dyadic root check `p(r) = 0`; identical to `isolate_0_4` or `None`. |
| Resultants (leaf mode) | `QInfo::res` in `src/leafmode.rs` | Computed lazily only for exact fallbacks; fast path encloses `prod abs(Q(r))`. |
| JSON lines | `src/jsonfast.rs` | Strict fast parser for plain subset (`-0`, escapes, duplicate keys, floats refused); everything else goes to `serde_json`. |

## Modes

Select the execution mode via `CERTCHECK_MODE`.\
`stderr` always ends with `fast path: N accepted, M left to the exact function; disagreements ...`.

| `CERTCHECK_MODE` | Behaviour |
| :--- | :--- |
| `fast` (default) | Fast path first, exact GMP fallback on `None`. |
| `exact` | Original exact checker only. |
| `both` | Runs fast and exact on every record; prints any mismatch as `FASTBUG ...` on `stderr`; verdict stays exact; runs at original speed. |

## Build and test-run hooks

Build with `bash rust/build.sh certcheck-fast OUT_DIR` (pinned toolchain; needs `gcc` and `m4` for GMP).\
On a node, certificate-check test runs build `certcheck-fast` automatically ([`docs/TEST_RUNS.md`](../../docs/TEST_RUNS.md), "Check a folder of certificates").

```bash
QDIR=<dir with leaf files> cargo test --release --lib -- --nocapture   # isolation test and microbenchmarks
```

The test-run driver (`muse-resume/pipeline/certcheck_run.py`) sets three progress variables that never alter verdicts.

| Variable | Effect |
| :--- | :--- |
| `CERTCHECK_PROGRESS=1` | Writes `CERTCHECK_GROUPS` and per-group `CERTCHECK_GROUP` JSON lines (with worst bound so far) to `stderr`. |
| `CERTCHECK_SKIP=<file>` | Skips group names listed in `<file>` (one per line) on resumed runs. |
| `CERTCHECK_WORST_START=<number>` | Seeds the least negative bound so a resumed run finishes with the same bound as an uninterrupted run. |

## Not done

These items remain open before relying on `certcheck-fast`.

| Item | Status |
| :--- | :--- |
| Independent review | Not done (needs ASTRA or Fable). |
| Full corpus and final `both` run on `fbx` | Not run (earlier build had 0 disagreements on `fbx`; future runs must use `cluster/ops/test.sh <node> start --certs <folder>`). |
| Further optimization | ~2× more speedup likely from fewer allocations, faster integer parsing, cheaper reciprocals, and better leaf-mode threading; beyond that time is spread thinly. |
