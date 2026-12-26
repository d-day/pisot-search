# Brief: port the certificate checker and the search to Rust

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

For a fresh session. Status of everything referred to here: **computed, unreviewed**.

## Goal

1. An exact checker in Rust that re-verifies the certificate files of this folder, written from
   the mathematics, not from the Python checker. It is the missing independent review and a
   speedup of 50 to 100 times at once.
2. After that, a Rust version of the float search that produces the certificates.

Do not change any production search code, cap or verifier of `pisot-search`. This work lives
outside the repository until a human has reviewed it.

## Why it is needed

| step | today (Python) | needed for the next round |
|---|---|---|
| exact check, root certificate | about 9 ms each (39,855 in 348 CPU-s) | 10^7 to 10^8 certificates |
| exact check, leaf certificate | about 45 ms each (354,641 in 16,083 CPU-s) | same order |
| search, one node | about 30 ms, mostly the exact self-check of the emitted certificate | 10^8 nodes for level 2 and 3 at L = 5, 4 |

## Part 1: the checker

**Read:** `DERIVATION2.md`, all of it. Sections 7 to 14 define what a certificate is and what a
claim needs. **Do not read `certify2.py` before your checker passes the acceptance test below.**
If the derivation is not enough to write the checker, that is a finding: write down what was
missing and ask, do not look it up in the Python.

**Input format** (the one thing you may take from the Python side): JSON lines, one record per
line. Record types and fields are listed in the header comment of `certify2.py` (first 60
lines only) and in `ops/jobs.md`. Types: `leaf`, `leaf2`, `split`, `claim`, `claim2` (root
mode) and `qleaf`, `qsplit`, `qclaim` (leaf mode).

**Arithmetic:** exact rationals (`rug`, which wraps GMP). Logarithms of positive rationals are
bounded from above by a series with a proved remainder; irrational cut points enter through
rational enclosures taken on the unfavourable side. No floating point anywhere in a decision.

**What it must check, in order of how easy it is to get wrong:**
1. Coverage (section 10), including the class of a child after "q divides Q". The Python
   checker had this wrong for q_8, q_12, q_16, q_24 until 2026-12-23.
2. Which lower bounds `rules` may assume in which parity class, case and mask (sections 5, 8),
   and the residue states of section 14.
3. Completeness of each split type: a `w` split only where the companion polynomial cannot
   vanish, a rational cut only when the denominator does not divide L.
4. The tangent bound itself (section 9) and its level-2 form (section 13).
5. The table of auxiliary polynomials: monic, irreducible, all roots real, simple, in (0, 4).

**Acceptance test:**
- Same verdict as `python recheck.py DIR NPROC` on every file under the node directories
  `~/t14run/t14cuts2/out/` (root, level 2, leaf): pass or fail per record, covered or uncovered
  per claim.
- A corpus of deliberately broken certificates must be rejected: a multiplier with the wrong
  sign, a point outside the pattern, a range one integer too wide, a missing child, a `w`
  split where it is not allowed, a child in state q of q_8 covered under one class only, a
  rational cut with a denominator dividing L. Build this corpus yourself.
- Every disagreement with the Python checker is reported with the record, not resolved
  silently in either direction.

**Deliver:** the crate, a one-line re-check command with its runtime, and a list of every place
where the derivation was ambiguous.

## Part 2: the search

**Read:** `gen/rootgen.py` (the float model `FModel`, `to_cert`, `Search`, `Search2`) and
`gen/leafgen.py`. Here the Python is the specification, because the search proves nothing: only
the certificates it writes count, and they are judged by the checker of part 1.

- One node is a small concave program: maximise s subject to f_i(x) − s ≥ 0 and two linear
  equalities, about 30 variables and 20 constraints. A dense Newton barrier method with
  analytic gradients is enough.
- Rounding to rationals (`to_cert`): multipliers on a 2^-44 grid, then the exact check; on
  failure re-centre and retry.
- Keep the Python drivers (`drive2.py`, `fallback.py`, `push.py`, `drive_l2.py`, `collect*.py`)
  and call the binary per job, or port them last.
- The search must not share code with the checker. Today both use `Pat.constraint` from
  `certify2.py`; that is the weakness the real-unit tests are there to cover.

**Gate before any batch:** the real-unit tests (`gen/unit_test.py`, `unit_test2.py`,
`unit_test_aux.py`, `leaf_unit_test.py`) run against the new search at each of the 937 units in
`data/units1.json`. A single excluded unit stops everything.

## Where things are

| what | where |
|---|---|
| derivation | `DERIVATION2.md` |
| Python checker and parallel wrapper | `certify2.py`, `recheck.py` |
| search and drivers | `gen/` |
| how to run on a node, job recipes | `ops/README.md`, `ops/jobs.md` |
| certificate files | on the node disks, `~/t14run/t14cuts2/out/` (see `README.md` for which node holds which t) |
| real units for the tests | `data/units1.json` |

## Deployment note

The nodes have gcc but not necessarily a Rust toolchain. Build a static binary
(`x86_64-unknown-linux-musl`) once and copy it with `ops/put.sh`.
