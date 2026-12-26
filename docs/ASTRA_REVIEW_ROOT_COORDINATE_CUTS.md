# Review request for GPT-6.3-Astra: the root-coordinate certificates (t = 14 and 15)

*Prepared 2026-12-26. Repository base: `main` at `6770102` (after PRs [#258](https://github.com/d-day/pisot-search/pull/258) and [#434](https://github.com/d-day/pisot-search/pull/434)).*\
*Principal investigator: Drew (`d-day`). Author of the claim under review: Fable (with Claude agents).*

## What we are asking

The search has to rule out a very long list of candidate polynomials.\
A certificate rules out a whole block of them at once, and an exact checker re-does every certificate in exact arithmetic.\
A block counts as ruled out only if a checker accepted its certificates.

Please review, independently, the mathematics behind these certificates: the inequality (`DERIVATION2.md`), the exact checker `certify2.py`, and the two Rust ports that accepted the claims below.\
Nothing here has had an independent mathematical review.\
`DERIVATION2.md` §15 says so itself: "Nothing here is reviewed."

Please do not rely on Fable's conclusions, its test results or its summaries, including the ones in this file.\
Work from the statements and the code.

These exclusions do not feed the production caps ([PR #184](https://github.com/d-day/pisot-search/pull/184) is additive).\
A gap you find changes no live search today.\
It would stop anyone from using these exclusions later.

## What was checked, and what came out

A claims check (`rust/certsearch/claims.py`, run `claims-t14-7`) built one claim per range of first coefficients `A_1` and had the checker accept every claim.\
Its full report is [analysis/root_coordinate_cuts/certs/claims-t14-7/claims_report.txt](../analysis/root_coordinate_cuts/certs/claims-t14-7/claims_report.txt).

| | t = 14 | t = 15 |
|---|---:|---:|
| claims | 1,040 | 256 |
| certificates checked | 10,050,791 | 2,119,233 |
| failed | 0 | 0 |
| claims not covered | 0 | 0 |

- **Verdict:** `INCOMPLETE`, not `PASSED`, with 0 problems.
- **Pairs alive at t = 14, L = 2..9:** 31,872 before, 355 after (L = 2: 59, 3: 101, 4: 103, 5: 74, 6: 18, 7 to 9: 0).
- **Why `INCOMPLETE`:** 4 retry searches and 1 cell ended without a result (`empty cell without a certificate`).
  Their `A_1` values stay alive, so no exclusion rests on them, and none of them closes a window.
- **Accepted by:** `certcheck-fast` in mode `both` (see "Which tools checked the claims"), not by `certify2.py`.

## What to read

| File | What it is |
|---|---|
| [analysis/root_coordinate_cuts/DERIVATION2.md](../analysis/root_coordinate_cuts/DERIVATION2.md) | The inequality, step by step (§15: what is not rigorous) |
| [analysis/root_coordinate_cuts/certify2.py](../analysis/root_coordinate_cuts/certify2.py) | The exact checker of record |
| [rust/certcheck/](../rust/certcheck/) | Rust port of the exact checker |
| [rust/certcheck-fast/](../rust/certcheck-fast/) | Fast Rust checker that accepted the claims |
| [analysis/root_coordinate_cuts/gen/collect.py](../analysis/root_coordinate_cuts/gen/collect.py) | What counts as an exclusion, and the `A_1` windows |
| [analysis/root_coordinate_cuts/README.md](../analysis/root_coordinate_cuts/README.md) | The cells, the evidence and the limits |

## The parts most in need of review

1. **Theorems 1 to 4 and the certificate inequality (§2 to §9).**
   Are they correct as stated?
2. **Pattern coverage (§10).**
   A coverage error was found there on 2026-12-23 ("the class of a child"), by the author, not by a test.
   An independent re-implementation of §8 to §10 is the proper review.
3. **The generator and the checker share code.**
   `gen/rootgen.py` builds its float model from the same `Pat.constraint` that the checker uses.
   A wrong constraint there would be wrong in both.
4. **Certificate trees that declare q_8, q_12, q_16 or q_24.**
   They went through fewer real-unit tests than q_5 and q_7 (§12).
5. **Patterns that are empty without a certificate.**
   At t = 15, 5,554 claimed `(A_1, class)` pairs have no result file with a certificate file.
   They count as covered only if the checker finds their patterns empty without one.
   Is that step sound?
6. **One watch item: t = 14, A0, L = 7, `A_1` = 46.**
   One certificate per class excluded it in 0.0 s, and the claims check asked for a closer look.
   The baseline's own certificate also excludes it.
7. **Level 2 (§13) and the residues modulo 3 and 4 (§14).**
   Section 14 follows a suggestion of yours (ASTRA's stage 3).
   Please keep that attribution.

Section 15 lists the other limits of the derivation.

## Which tools checked the claims

The claims were accepted by Rust programs, not by `certify2.py`.\
So a bug in a port could accept a certificate that `certify2.py` would reject.

- **`certify2.py`:** the exact checker of record, in Python.
- **`rust/certcheck`:** an exact port of `certify2.py`, checked against a test corpus (`rust/certcheck/corpus`).
- **`rust/certcheck-fast`:** a faster checker, 18 to 53 times faster than the exact one.
  It accepts most certificates on a fast path and hands the rest to the exact function.
  In mode `both`, as run here, it also counts the disagreements between the fast path and the exact function.
  At t = 15 it accepted 2,119,013 certificates on the fast path, left 220 to the exact function, and the two disagreed 0 times.
  That agreement is the checker with itself, so it is not independent evidence.
- **`rust/certsearch`:** the search that finds certificates, in floating point.
  It proves nothing: a wrong search can only miss an exclusion, never create one, because every exclusion must pass a checker.
  You do not need to review it.

`certify2.py` has not been run on the certificates of this claims check.\
Earlier checks of archived t = 14 data with both Python and Rust passed, but that is different data.

## What this check does not cover

- **t = 14 at L = 10 and above.**
  The check covers L = 2 to 9.
  `certify2.a1_range` is not empty up to L = 49 to 53 at t = 14, depending on the case.
  The repository relies on the production caps and on the root-coordinate "line" there, which the README calls evidence, not proof.
- **Stage 2 and 2b results.**
  36 GB in S3, not claims-checked.
- **The five unresolved searches** listed above.
- **Nothing here says a window is closed.**
  The README defines "closed" as all eight masks and every admissible `A_1` covered by the exact checker.
- **The two families are not nested.**
  The production caps exclude cells that this search leaves open, and the other way round.
  These certificates are a second, different inequality, not a stronger version of the first.

## How to run anything

Please do not build or run heavy code on Drew's laptop.\
The laptop is on a slow connection, so please do not ask for bulk downloads either.\
Results stay in the cloud, and small reports can be copied.

- Reading the files above needs no run.
- Small local checks need no approval: unit tests and single-inequality checks.
- Grid tests, sweeps, benchmarks and certificate runs go through the job queue after a proposal to Drew.
  Say exactly what to run and why, and Drew approves it.
- The queue and its commands are in [docs/JOBS.md](JOBS.md).
  The short entry page for a new researcher is [docs/RESEARCH_QUICKSTART.md](RESEARCH_QUICKSTART.md), and the proposal rule is in [docs/TEST_RUNS.md](TEST_RUNS.md).

The cheapest independent check is a `certify2.py` run over a sample of the claims.\
`rust/certsearch/claims.py` has `--engine python` with `--sample N` and `--only CASE[:L[:MASK]]` for that.\
It would have to be queued as a program job, so ask Drew.

## Background

[docs/CUTS_AUDIT.md](CUTS_AUDIT.md) maps every rule the search uses to skip work or reject candidates, which are certified and which are unreviewed.\
It was audited on 2026-12-26 and is written for a researcher handed this repository.\
It is background, not the review target, and it is a summary written by an agent: the review itself should come from `DERIVATION2.md` and the code.

It lists four active mechanisms (`A.6`, `A.9`, `A.10`, `A.13`) as not yet reviewed.\
They are separate from this request.

## What to send back

- **A verdict:** no gap found, or a gap with the step, a counterexample if you have one, and which certificates or cells it affects.
- **A review file** in the style of [reviews/A1_astra_L_caps.md](reviews/A1_astra_L_caps.md), to be saved under `docs/reviews/`, and a line for the review log in [FABLE_REVIEW.md](FABLE_REVIEW.md).
- **If you find a gap:** say so first.
