# certcheck-fast: the certificate checker with a fast path

Status: **computed; reviewed by a same-family model, then code-reviewed once by ASTRA (2026-12-29) with defects found; repair unreviewed.**\
Written on 2026-12-23 by an Opus 5.5
session, as a copy of `../certcheck` (Fable's exact checker, which is itself unreviewed).\
`../certcheck` was not changed.

A hard-opus subagent (Opus 5.5) reviewed the soundness of the code by reading it line by line.\
It did not run anything.\
It covered `src/fast.rs`, `src/fastq.rs`, `src/jsonfast.rs`, the
coverage enclosures in `src/rootmode.rs`, the changes to `src/table.rs` and `src/leafmode.rs`,
and the bound logic in `src/main.rs`.

- **Main result (superseded):** it found no way for the fast path to accept a certificate that the exact
  checker rejects.\
  ASTRA's later review showed otherwise: see "Independent code review" below.
- **Output gap, now fixed:** the first way of computing the printed "least negative proved
  bound", an exact recompute of the top 16 records, was not provably identical to the original.\
  It was replaced by the per-group recompute described below.
- **Robustness nits:** checked i128 arithmetic in the coverage enclosures and two wrong comments.\
  The `Iv::neg` made "checked" at that time was sound (its `assert!` stays on in release builds).\
  The wraps were the unchecked negations `-e.lo` and `-f2c.lo` in `leaf_fast` (see below).

The reviewer is the same model family as the author, so this is not an independent review.\
ASTRA
or Fable would be the second reviewer.\
The review did not cover the exact checker itself.

For the mathematics, the record format, the build, the command line and the list of findings, see
`../certcheck/README.md`.\
Everything there applies here: the command line and the output are the
same.

## Results (measured on the 128 MB port sample, on a laptop in WSL, by hand before the test-run rule)

| sample | records | original, 4 threads | fast, 4 threads | speedup |
|---|---|---|---|---|
| chk87 (root mode) | 39,855 | 34.9 s | 0.97 s | ~36x |
| l2 (root mode, level 2) | 57,194 | 84.9 s | 1.61 s | ~53x |
| leafs (leaf mode) | 9,335 + 5,128 claims | 8.8 s | 0.49 s | ~18x |
| fbx (root mode) | 310,973 | not timed | 9.3 s | |

On one thread, chk87 went from 119.6 s to 3.0 s (~40x), and leafs from about 33 s to 1.3–1.8 s
(the laptop's timings vary).\
No timings exist yet on the nodes or the full corpus.

Correctness checks, all on the sample:

- **Output:** for every directory (chk87, leafs, l2, hard, l2trial, l2trial_m3 and fbx), the
  output is identical to the original binary's, except for the wall-time line.\
  That covers about
  450,000 certificates.
- **Both mode:** `CERTCHECK_MODE=both` (below) gave 0 disagreements on every directory on an
  earlier build.\
  On the final build it was rerun on chk87 and leafs, again with 0
  disagreements.
- **Root isolation:** fast and exact isolation agree on all 5,128 distinct Qs of the leaf sample
  (test `fastq::tests::real_q`).
- **Fallbacks:** about 1 record in 3,000 is left to the exact function.\
  These are coordinates
  within about 1e-10 of an auxiliary root, where the 2^-64 enclosures are too coarse.

## How it works

Every leaf certificate first goes to a fast version of the exact function.\
The contract is in
the header of `src/fast.rs`:

- **`Some` (accept)** only if all of the following hold:
  - every check of the exact function passes, using exact comparisons;
  - there is a rigorous upper bound U_fast of the number U_exact that the exact function compares
    with 0;
  - U_fast < 0.

  So U_exact <= U_fast < 0, and the exact function would also accept.
- **`None`** in every other case: an interval that contains 0, an overflow, a denominator that is
  not a power of two, a failed check or a panic.\
  The original exact function then runs and gives
  the verdict and the message.\
  The fast path can therefore reject nothing.

The fast path does not affect the printed "least negative proved bound" (`process_group` in
`src/main.rs`):

1. Each record the fast path accepts gets a key: `Rational::to_f64` of its fast upper bound.\
   That is the same monotone conversion that the exact path prints, so the key is never below
   the number the exact path would print for that record.
2. Per group, records are taken by decreasing key and recomputed exactly while the key exceeds
   the largest exact bound known so far.\
   That bound covers earlier groups, this group's
   exact-path records and the recomputed ones.
3. A record that is not recomputed therefore cannot raise the maximum, so the printed value is
   the original's.

| part | file | what replaces the exact code |
|---|---|---|
| tangent bound, root mode and leaf mode | `src/fast.rs` | Fixed point: i128 with 64 fraction bits, as intervals with outward rounding.<br>Each factor is a difference of two enclosed points; q(x) = prod (x - r_k).<br>The log of a product is taken once per term, on a mantissa interval: a table of ln(1 + k/128) plus an atanh series.<br>Gradient sums 1/d use binary64 with a Higham error bound. |
| upper bound of the linear part | `FLin` in `src/fast.rs` | LinForm::upper_plain with interval coefficients.<br>It is valid because LinForm::upper_plain is non-decreasing in every coefficient and in every hi_k (argument in the comment).<br>`LinForm::upper` is the least of `upper_plain` and the bound with mirror images (see `rust/certcheck/README.md`), so U_fast is still an upper bound of it; a certificate that only the mirror images accept is left to the exact function. |
| point comparisons | `src/table.rs` (`PtData.fx`) | Each point carries a 2^-64 enclosure.<br>Comparisons whose enclosures are disjoint are decided without GMP; otherwise the exact comparison runs. |
| claim coverage (empty sums) | `Layout::sums_ctx` in `src/rootmode.rs` | Fixed-point enclosures on both sides decide each A1.<br>The exact sums are computed lazily, only when the enclosures do not decide. |
| roots of Q (leaf mode) | `src/fastq.rs` | Aberth in binary64, then Newton in 192-bit fixed point.<br>The cells are then proved exactly by sign changes at the ends of the aligned 2^-88 cells, and exact dyadic roots (such as 2) by p(r) = 0.<br>The result is identical to `isolate_0_4`, or None. |
| resultants (leaf mode) | `QInfo::res` in `src/leafmode.rs` | Computed lazily.<br>Only the exact function uses them; the fast path encloses prod abs(Q(r)) instead. |
| JSON lines | `src/jsonfast.rs` | A strict parser for the plain subset; anything else goes to serde_json. "-0", escapes, duplicate keys and floats are refused. |

## Modes

`CERTCHECK_MODE` (environment variable):

- **`fast` (default):** the fast path first, with the exact function as fallback.
- **`exact`:** the original checker only.
- **`both`:** fast and exact on every record and every line.\
  Any disagreement is counted and printed
  as `FASTBUG ...` on stderr; the verdict is always the exact one.\
  Use this to re-validate after
  any change.\
  It runs at the original's speed.

stderr ends with a summary line: `fast path: N accepted, M left to the exact function; disagreements ...`.

## Build

`bash rust/build.sh certcheck-fast OUT_DIR` (a pinned toolchain; needs `gcc` and `m4` for GMP).\
The binary is `certcheck-fast`.\
On a node, a certificate-check test run builds it by itself
(`docs/TEST_RUNS.md`, "Check a folder of certificates").

```
QDIR=<dir with leaf files> cargo test --release --lib -- --nocapture   # isolation test, microbenchmarks
```

The test-run driver (`muse-resume/pipeline/certcheck_run.py`) sets three environment variables.\
`CERTCHECK_PROGRESS` only writes progress. The other two change what a run proves, and the output says so.

- `CERTCHECK_PROGRESS=1` writes JSON lines to stderr: `CERTCHECK_GROUPS` at the start, and
  `CERTCHECK_GROUP` after each group, with the least negative bound so far.
- `CERTCHECK_SKIP=<file>` leaves out the groups named in the file, one per line. The skipped groups are not checked.
  A run that skipped any group prints `SKIPPED: n groups …` and ends with `RESULT: PARTIAL …`, never with
  "all certificates passed". The exit code is still 0 when the checked groups pass, because the driver tracks
  the skipped groups itself and reads the exit code. A name that is not a group is reported on stderr and skips nothing.
- `CERTCHECK_WORST_START=<number>` starts the least negative bound there, so a resumed run ends
  with the same bound as a run done in one go. It must be 0 or less (a recorded bound can be exactly `0e0`). The value is trusted,
  not recomputed, and the output has a `NOTE:` line when it is used. It does not change whether a certificate or claim
  is accepted by the exact function. In mode `fast` it can, though, stop the exact recheck of fast-accepted records
  whose bound is below it, and that recheck is the backstop against a fault in `fast.rs`. So "it never changes a verdict"
  holds only if `fast.rs` is correct.
- A run that reads no certificate and no claim (an empty file or folder) ends with `NOTHING CHECKED` and `RESULT: FAILED`, in `certcheck`, `certcheck-fast` and `certify2.py`.
  `recheck.py` calls `certify2.py` once per group, so there a group whose files hold no record fails too, while both Rust checkers fail only a whole run that read nothing. `out/hard` is known to contain empty `.jsonl` files.
- Folder mode: a second folder or any argument after `NPROC` is refused (exit 2), and so is an `NPROC` that is not a number or above 4096. `--selftest` takes no argument. Entries that are not `.jsonl` or `.jsonl.gz` files are never read: the output has an `IGNORED:` line that names them (up to 50), and the `RESULT:` line ends with `(n entries not read)`. A subfolder may hold certificates, so it fails the run (`SUBFOLDERS NOT CHECKED`, exit 1). A file name with a control character (a newline could print lines that look like the checker's own) and two file names that are not UTF-8 and read the same once made printable are refused (exit 2). `--l2-report` arguments must be integers.
- Mixed records: a `q` record (`qleaf`, `qsplit`, `qclaim`) has `Q` and no root field (`mask`, `cls`, `cuts`, `counts`, `range`); a root record has no `Q`; only `leaf2` has `a2`, `mu2` and `sg2`; only `claim2` has `A1`. A record that breaks these is an unusable record, as in `certify2.py`. Other stray fields (for example `cls` on a claim) are not refused, and `"A1": null` counts as absent in Rust (`certify2.py` refuses it).
- A level-2 claim whose admissible `A_2` range cannot be read fails its own group (the progress line says `failed`), so a stopped and resumed run keeps that failure with the group.
- The test-run driver keeps a failure that belongs to the whole run (a failing exit code with no failed group, or no certificate and no claim checked at all) in `stages.json` as `run_failed`, in every write of that file. A restart skips the finished groups, the checker ends with `PARTIAL` and exit 0, and the driver still reports `FAILED`.
  The driver also keeps the count of disagreements in mode `both` (`disagree`) in `stages.json`, and adds each session's count to it.
- The test-run driver has four known limits on restarts:
  - It does not notice if the files of a finished group change between a stop and the resume (`recheck_run.py` guards against that with file hashes).
  - After a run has ended `passed`, a restart does not run the checker again. So a bad group added to the folder later is not checked. Start a new run, with a new run id.
  - A run whose checker was killed after its last group stays `FAILED`. A restart does not clear it; start a new run, with a new run id. This errs on the safe side.
  - A session that is stopped before its checker ends loses its own count of disagreements in mode `both`.
    The checker prints that count only once, at the end, and a restart skips the groups of that session.
    The verdict does not depend on this count, because mode `both` keeps the exact result.
    The `FASTBUG` lines of those groups stay in `worker.log`.

## Independent code review (ASTRA, 2026-12-29)

ASTRA (`gpt-6.3-astra`) reviewed this code and its exact twin and wrote a review report (a file of ASTRA's that is not committed to this repository).\
It found that the promise "every overflow falls back to the exact checker" was false.

- **Negation wrap:** negating the smallest `i128` with `-e.lo` or `-f2c.lo` in `leaf_fast` wrapped to the same negative value in release builds.\
  A positive bound became negative, and the default mode `fast` accepted one invalid witness, given for each of the four classes, in a probe.\
  Mode `both` compares the fast result with the exact one and printed `FASTBUG` for these negation wraps, so it caught them.\
  It caught only these: the range, gzip and `A_2` defects below were in the exact path too, and mode `both` does not catch them.\
  So whether an earlier run, such as `claims-t14-8` (mode `both`), was affected is **not established**: that needs a check of that run's input records, which I have not done.
- **Range length:** a claim range too wide for the bit sets wrapped to a length of zero and counted as covered.
- **Gzip:** only the first member of a concatenated gzip file was read.
- **Large `A_2` range:** a range that did not fit `i64` was reported as "no admissible values".

The repair is on branch `fix/checker-input-hardening`:

- `checked_neg` in the fast path.
- A `ClaimRange` type with a cap of 2^20 values.
- `MultiGzDecoder` for gzip input.
- A separate error for the `i64` case.

The repair is not independently reviewed.\
Other unchecked arithmetic in the fast path has not been searched.\
Until that is done, use mode `both` for anything that counts.

## Not done

- The repair above has no independent review, and the checker as a whole is not audited for other overflows.
- Not run on the full corpus, or with `both` on fbx with the final build.\
  Before the cleanup,
  fbx gave 0 disagreements in both mode.\
  Such runs are now test runs:
  `cluster/ops/test.sh <node> start --certs <folder>`.
- Further speed is possible: about 2x more from fewer allocations, faster integer parsing,
  cheaper reciprocals and better thread use in leaf mode.\
  Past that, the remaining time is spread
  thinly across many functions.
