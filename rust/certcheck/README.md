# certcheck: exact certificate checker in Rust (part 1 of `ops/PORT_BRIEF.md`)

Status: **computed, unreviewed**.\
Written on 2026-12-23 by a Fable session from `DERIVATION2.md`.\
It shares no code with `certify2.py`, but it was written by the same model as the derivation and
the Python checker, so it is not a model-independent review.\
A second reviewer (hard-opus or
ASTRA) is still needed before any of this becomes a cap.

Result in one line: on every real directory where both checkers ran, Rust and `recheck.py` give
the same verdict (about 5.6 million certificates, 830 root claims of which 220 level-2, and
198,895 leaf claims; `out/chk87` is left out of these totals because its cells, t=14 with
L = 7 and 8, may also be in `out/root`).\
One real certificate was rejected by the first Rust version and accepted
by Python; Python was right and Rust was changed (difference 7).\
All other differences are on
deliberately broken input and are listed below.

Nothing in `pisot-search` was changed.\
Part 2 of the brief (the Rust search) is in
`../certsearch` (see its README).\
For it this crate got a `src/lib.rs` (four `pub mod` lines), so
that the search can call the checker as its judge; `src/main.rs` and the checker itself are
unchanged, and the binary above was not rebuilt.

## What was and was not read

- Read: `DERIVATION2.md` (all), the first 60 lines of `certify2.py`, `recheck.py`, `ops/jobs.md`,
  the `ops/*.sh` helpers.
- Read for one fact: line 45 of `gen/collect_l2.py`, for the fields of a `claim2` record (`A1`,
  and `range` for A2), at a time when no `claim2` record existed on any node.
- Not read: `certify2.py` beyond line 60.\
  It was only *run*, as a program, on the corpus below.
- Everything else about the record format was recovered from the certificate files.\
  Each item
  is in the list of findings.

## Build and run

```
# in WSL (rustup is installed under ~/.cargo; apt package m4 is needed for GMP)
cd rust/certcheck && cargo build --release
certcheck DIR [NPROC]          # same grouping, same summary lines as: python recheck.py DIR NPROC
certcheck --files F [F ...]    # the files as one group
certcheck --selftest           # table of auxiliary polynomials, logarithm bounds
certcheck --l2-report T CASE L MASK A1 F [F ...]   # diagnostics, no verdict: what level 2 excludes per class
```

Environment: `CERTCHECK_MSGS=N` prints up to N messages per group (default 40),
`CERTCHECK_DETAIL=1` adds one `OPEN ...` line per (A1, class) that a claim leaves open,
`CERTCHECK_TRACE=TEXT` prints on stderr how every pattern whose key contains TEXT is covered.\
None of them changes a verdict.

The exit code is 0 only if every certificate passed and every claim is covered.\
The table lines
(`  t=...`) and the line `groups ...; certificates: ...` have the layout of `recheck.py`, so the
two outputs can be compared with `diff` after sorting the table lines.

**On a node, run it as a job.**\
A node builds the checker itself from the commit, so nothing is copied to it, and the run gets a box on the dashboard:

```
git push origin HEAD:runs/certcheck-1         # the code for the run; never merged
python3 cluster/ops/job.py start certcheck-1 --certs /var/lib/pisot/data/certs-t14 --node NODE \
    --what "..." --learn "..." --series "..."   # plain English, see docs/JOBS.md
python3 cluster/ops/job.py wait certcheck-1    # progress, then the report
```

- **Which crate:** the job builds `rust/certcheck-fast`, a copy of this crate with a fast path added (`rust/certcheck-fast/README.md`).
- **This crate's verdicts:** add `--set PISOT_TEST_CERTCHECK_MODE=exact` for the exact function only, or `both` to compare the two.
- **The folder** must be readable by the node's service user (`docs/TEST_RUNS.md`, "Check a folder of certificates"), so not under a home folder.
- **No copy script:** this folder had a `deploy.sh`, removed because it could not run.\
  It looked for the address file in a folder that does not exist, and nothing called it.\
  It is in git history.

**One-line re-check, as it was done on 2026-12-23** (before jobs could do it; kept as the record of the timing):

```
cd ~/t14run/t14cuts2 && nice -n 19 ~/t14port/certcheck out/root 8
```

Runtime of that line on gcs-cent1 (all of t=14: 3,573,077 certificates, 530 claims): 1,368 s on
8 threads, against 3,232 s on 30 processes for `python3 recheck.py out/root 30`.\
The binary on gcs-cent1 had the sha256 `3b6e116161f38d0fbe694ae360d165ef64a8699aa01229c2c1850488230706f8`.

The brief names `x86_64-unknown-linux-musl` and `ops/put.sh`.\
The run used the gnu target with a static C runtime, because there was no musl toolchain in WSL.

## Design

| part | file | what it does |
|---|---|---|
| numbers | `src/num.rs` | exact integers and rationals (`rug`/GMP); polynomial evaluation, exact division, resultants; root isolation (Sturm sequences only steer it, the proof is one sign change per interval and as many intervals as the degree); `ln` of a positive rational bounded from above by an atanh series at 256 bits with a remainder term |
| table | `src/table.rs` | the 23 auxiliary polynomials, each verified at start: monic, irreducible (no proper subset of roots has integer symmetric functions, confirmed by exact division), all roots real, simple, in (0, 4); points on the line as rationals or isolated algebraic numbers with exact comparison; sums of conjugates through the exact trace |
| root mode | `src/rootmode.rs` | patterns, `rules`, boxes, emptiness, the tangent bound (sections 9, 13), children of every split type, coverage (sections 10, 13, 14) |
| leaf mode | `src/leafmode.rs` | the same for a known Q (section 11) |
| driver | `src/main.rs` | grouping as in `recheck.py`, strict JSON (unknown fields and floats are refused), parallel over records and claims |

No floating point takes part in a decision.\
Floats appear only in the printed "least negative
proved bound".

### Mirror images in the linear bound

The table finds the polynomials whose roots are the others' roots under y -> 4 - y (`Table::refl`: `c7` and `c14`, `c5` and `c10`, `c9` and `c18`, `c11` and `c22`, `c13` and `c26`, `c15` and `c30`, `c21` and `c42`; `c8`, `c12`, `c16`, `c20`, `c24`, `c28` and `c36` are their own mirror images; `c17` and `c19` have none).\
The pair is found by exact equality of integer polynomials, and at start the table asserts that the enclosures of the roots add up to 4 in the reversed order.\
`LinForm::upper` is the least of `upper_plain` (the bound before) and `upper_mirrored` (the same number with one polynomial of each pair written in the other's roots).\
Why: diagnostics run `diag-empty-cell-1` found five empty cells whose exact bound is 0, which the plain bound reported as a small positive number, so the checker refused a correct certificate ("the bound is not negative at A1 = N").\
The coverage of A1 by empty sums (`empty_sums`, `empty_v`) keeps `upper_plain`.\
Status: computer-assisted, not independently reviewed; see `docs/FABLE_REVIEW.md`, section B.

## Acceptance test

All runs are from 2026-12-23, on the nodes at nice 19. "Same" means: same count of groups,
certificates and claims, 0 failed and 0 uncovered in both, and the same table lines after
sorting (where the directory has claims).

### Real certificates

Final binary (sha256 `3b6e1161...06f8`), gcs-cent1, 8 threads:

| directory | groups | certificates | claims | Rust wall | Python (`recheck.py`) | verdict |
|---|---|---|---|---|---|---|
| `out/root` (all of t=14) | 256 | 3,573,077 | 530 root, of which 202 level-2 | 1,368 s | 3,232 s wall, 30,026 CPU-s, 30 processes | same; 356 table lines identical, 100 of them level-2 |
| `out/chk87` (t=14, L=7, 8) | 13 | 39,855 | 13 root | 7.4 s | 173 s wall, 348 CPU-s, 8 processes | same; 13 table lines identical |
| `out/leaf` | 531 | 354,641 | 198,891 leaf | 64 s | 2,687 s wall, 16,083 CPU-s, 6 processes | same |
| `out/l2trial` | 2 | 13,126 | none | 2.5 s | 108 s wall (run by me) | same |
| `out/l2trial_m3` | 1 | 2,469 | none | 0.5 s | 27 s wall (run by me) | same |
| `out/hard` | 8 | 8 | 4 leaf | under 1 s | run by me | same |

The level-2 summary line of `out/root` is the same text in both outputs: 100 (cell, mask, A_1)
with checked claims, 0 closed completely, 13,544 admissible (A_1, A_2) pairs, 929 left open.

The least negative proved bound agrees with Python to every digit Python prints:
-5.94093e-7 (`l2trial`), -6.56611e-6 (`l2trial_m3`), -1.2644917641e-6 (`leaf`), -4.757e-3
(`hard`).

Earlier binary (sha256 `426b0d90...23d0`, before the change described in difference 7), AWS
nodes.\
These nodes were stopped at 10:55 to 11:04 UTC (a user-initiated stop, not by this
session), before the final binary existed, so they could not be re-run.\
The change can only lower a proved bound, so a
certificate that passed then passes now; that is an argument, not a re-run.

| node | directory | groups | certificates | claims | Rust | Python (`recheck.py`) | verdict |
|---|---|---|---|---|---|---|---|
| aws-west2 | `out/root_t16` | 96 | 979,764 | 119 root | 675 s, 6 threads | 1,088 s wall, 8,255 CPU-s, 16 processes | same; 96 table lines identical |
| aws-west2 | `out/root_t15` | 96 | 436,457 | 99 root + 18 level-2 | 235 s, 6 threads | 745 s wall, 3,690 CPU-s, 30 processes | same counts (Python prints 117 = 99 + 18); level-1 table lines identical; level-2 summary line identical |
| aws-east1 | `out/root_t16` | 64 | 205,249 | 64 root | 168 s, 4 threads | 1,148 s wall, 2,138 CPU-s, 16 processes | same |
| aws-east1 | `out/leaf` | 330 | 236,020 | 122,722 leaf | 79 s, 4 threads | no log on that node | Rust only: all pass, all covered |
| aws-east1 | `out/root_t17`, files finished by 10:32 UTC | 32 | 674,317 | 43 root | 535 s, 4 threads | none seen before the node stopped | Rust only: all pass, all covered |
| aws-east2 | `out/root_t17` | | | | not run | | **not checked by Rust** |

For `out/root_t15` the earlier binary printed level-2 claims one line per claim, Python one line
per (cell, mask, A_1), so those 18 + 9 lines were compared by their numbers (admissible range,
count of open A_2), not as text.\
The final binary prints Python's layout.

CPU time, on shared nodes, so rough: Rust needs about 3 times less than Python in root mode and
15 to 30 times less in leaf mode.

On copies in WSL (a sample of 128 MB): `l2` 57,194 certificates and `fbx` 310,973 certificates all
pass with the earlier binary.\
The `fbx` sample ends with RESULT FAILED only because its claims
file names cells whose files are not in the sample.

### Corpus of broken certificates

`corpus/mkcorpus.py` makes it from real files (seed 20261223); `corpus/compare.py` runs both
checkers on it and compares line by line.

Per record: 10,805 lines (270 unchanged controls, the rest one edit each, about 55 kinds of
edit).\
Both pass 3,800; both fail 6,933; 72 differ.

Per group (a claim with all its files): 123 variants of 9 groups of `chk87`, 12 variants of 4
groups of `fbx` for state q, and 11 variants of one level-2 group.\
Of the first 135, 133 have
the same verdict and the same open (A1, class) in both checkers; the 2 others are difference 6.\
The 11 level-2 variants have the same verdict in both (for level-2 claims only the verdict is
compared, not a list of open classes).

Both numbers above are from the final binary.\
The per-record result is the same, line for line,
as with the earlier binary.

| requirement of the brief | what was tested | result |
|---|---|---|
| multiplier with the wrong sign | `lam`, `kap`, `mu2`, `sg2` negated | rejected by both on every line |
| point outside the pattern | coordinates moved, swapped, below 0 | rejected by both when the point crosses something a used constraint sees.<br>Both accept a point across a cut that no used constraint sees; real files contain such points |
| range one integer too wide | leaf `range`, `a2`; claim `range` at each end | leaves: rejected where the bound no longer holds, on the same lines in both.<br>Claims: 18 of 18 FAILED in both, same open (A1, class) |
| missing child | one record removed | 64 of 64 removed leaves and 6 of 8 removed splits: FAILED in both, same open sets. 2 removed splits: difference 6 below |
| `w` split where it is not allowed | split fabricated at site 1 with U(1) even, and at a root of a polynomial in state w | 24 of 24 FAILED in both, same open sets |
| state q of q_8, q_12 under one class only | in an `fb_*` file, all records in state q of c8 (2 groups) or c12 (2 groups) removed under one class: once the class that differs from the parent's, once the parent's own | 8 of 8 FAILED in both: the parent's class becomes open at that A1, the same in both.<br>One of the 4 unchanged groups passes in both; the other 3 are already open in other classes in both, because the sample lacks those files |
| level-2 claim (not in the brief's list) | the two real claims of t=14 A0 L=5 mask 0 A1=30 with their 6 files: each claim one A2 too wide at each end, 3 `leaf2` records and 3 splits removed one at a time | unchanged: pass in both, same line of open A2 (88..102). 4 of 4 widened claims FAILED in both, also the one widened onto an A2 that is not admissible.<br>Removed `leaf2`: 2 FAILED in both, 1 passes in both.<br>Removed splits: 3 pass in both |
| rational cut with D dividing L | cut renamed to such a point | rejected by both on every line (tested on records, not on a whole claim) |

### Every difference between the two checkers

In none of them did I find one checker accepting a false inequality.\
They are differences of
form, and one crash.

1. **`kap` in leaf mode** (60 lines, edit `kap_add`).\
   Rust refuses any slack multiplier in leaf
   mode; Python accepts.\
   No real leaf-mode record has `kap`.\
   Rust is stricter.
2. **`Xj` without a cut at site j** (5 lines, edit `lam_rename`).\
   Python:
   `AssertionError('X3 needs a cut at the site')`.\
   Rust passes: with no cut at j, every free root
   still has its whole box on one side of j, which is all the tangent bound needs.\
   Python is
   stricter on form.
3. **L raised by 1** (5 lines).\
   Python: `AssertionError('empty box')`.\
   The pattern is empty under
   the edited L.
   Python refuses to certify an empty box.\
   Before `last_root_cap_is_empty`, Rust proved its (vacuous) bound and passed.\
   Both Rust checkers now refuse a leaf whose cap from (5) on the last root of W~ is proved to lie below that root's lower end (`last_root_cap_is_empty`).\
   A cap equal to the lower end still passes in Rust: the root is then fixed at one point, and the bound stays valid.\
   The 5 edited lines were not run again after this change.
4. **`wpos` entry dropped while `WGc7` is used** (2 lines).\
   Python:
   `AssertionError('WGc7 needs the positions of the group among the roots of W~')`.\
   Rust passes,
   because the boxes of all roots of W~ are still on one side of every root of c7 (a remaining
   position at `s1` gives that).
5. **Python stops without a verdict** (3 lines: `kap_move:56->57`, `kap_move:56->58`, one
   `count_move_left`).\
   `certify2.py` ends with an uncaught `IndexError: list index out of range`
   and a non-zero exit, so the whole file gets no verdict.\
   Rust reports these lines as failed.\
   This is a robustness defect of the Python checker on malformed input, not a wrong acceptance.
6. **A removed split that Rust does not need** (2 groups):
   - `root_t14_A0_L8_m0_c11_60_66.jsonl:133`:
     `{"type":"split","cls":[1,1],"gst":{"c5":"w"},"cuts":["c5.0","s1"],"counts":[1,6,7],"by":["cut","c5.1"]}`
   - `root_t14_A1_L7_m2_c11_44_54.jsonl:819`:
     `{"type":"split","cls":[1,1],"gst":{"c7":"q"},"cuts":["c7.0","s1","c7.1","s2"],"counts":[4,1,0,2,3],"by":["cut","c7.2"]}`

   Without the record Python says class (1, 1) is open at every A1 of the claim (60..66 and
   44..54); Rust says covered.\
   Cause, found with `CERTCHECK_TRACE`: in Rust the children of a
   `g` split in state w or q already have every root of that polynomial as a cut point, with
   every distribution of the free roots.\
   Python reaches the same patterns through one `cut`
   split per root, and these two records are such intermediate steps.\
   Rust never visits their
   patterns.\
   The two partitions are the same set of final patterns: a free root of Q cannot sit
   on a root of W~ (interlacing is strict) nor on another root of Q (roots are simple).\
   So Rust
   reads fewer records, not weaker ones.\
   The other direction is the conservative one: a leaf
   placed on such an intermediate pattern would be ignored by Rust and reported as uncovered.\
   No real file needs that.
7. **A real certificate that the first Rust version rejected** (found on 2026-12-23 in
   `out/root` on gcs-cent1, the only one among all real records checked):
   `fb_t14_B0_L5_m0_c01_23.jsonl:6556`, a leaf for A1 = 23 with pattern
   `cls [0,1]`, `gst {c5:n, c7:n, c9:n}`, `counts [1,0,2,0,1,2,0,8,0,0]`,
   `wpos {c5.0:3, c9.0:1, c9.1:6, c9.2:14, s1:3}`, `lam {n: 2^40}`.\
   Python proves the bound -24.7735.\
   Rust said "the bound is not negative", and so left the claim
   t=14 B0 L=5 mask 0 A1 23..24 uncovered at A1 = 23, class (0, 1).\
   Cause: the position `c9.2: 14` gives the last root v_14 of W~ the upper end c9.2 = 3.53.\
   Rust
   used that end.\
   Python uses the cap from the sum (5), which is 2.56 here, as section 9 says.\
   With the gradient of v_14 at +107 the two choices differ by about 104.\
   **Python was right and Rust was too weak; Rust was changed** (it now takes the smaller of the
   two bounds, see finding 6) and proves -24.773548502.\
   This is the only change made to the
   checker in response to a comparison.\
   It can only lower a proved bound, so every certificate
   that passed before still passes.

8. **A zero bound that Python misses by its enclosures** (found on 2026-12-23 with the Rust
   search of part 2, not in any file of the Python search).\
   The record, an emptiness
   certificate (`lam` empty, slack multipliers only) for t=14 A0 L=8 mask 0, A1 60..66:
   `cls [1,1]`, `gst {c5:w}`, `cuts [c5.0, s1, c5.1]`, `counts [1,6,1,6]`, `lden 2666688`,
   `nu [0, -41667]`, `kap {2: 187136, 16: 187136, 30: 187136, 31: 156864, ..., 56: 41667}`.\
   Rust proves the bound exactly 0 and accepts (finding 5: 0 is enough with a positive slack
   multiplier).\
   Python computes 43/2258002631656533621416002584576 = +1.9e-29 and refuses.\
   Cause: these multipliers are LP duals rounded one by one to denominators up to 64, so they
   do not cancel exactly on the free roots of W~, and the linear part is maximised over the box.\
   The ends of that box are the two roots of c5.\
   Rust puts every coefficient of a cut point,
   from the slacks and from the box ends, into one linear form and replaces the common part of
   conjugate points by the exact trace.\
   Python uses the trace only for the coefficients that
   come from the slacks and takes the box ends from their rational enclosures; the 1.9e-29 is
   the width of those enclosures.\
   The same multipliers rounded so that they cancel exactly
   (`lden 85`, `kap` 6, 5, 4, 3, 2, 1) are accepted by both checkers.\
   I see no false inequality
   on either side: Rust's value is the exact one, Python's is a valid upper bound of it that
   happens to be positive.\
   A reviewer should still look at this spot, because it is the one
   place found so far where Rust accepts a record that Python refuses on a well-formed input.\
   The Rust search now tries exactly cancelling multipliers first, and after that change
   `certify2.py` accepts all of its output on the `chk87` sample.

## Findings: where the derivation was not enough

The brief asks for every place where `DERIVATION2.md` was not enough to write the checker.\
None
of them was looked up in `certify2.py`.\
Each was settled from the certificate files or by
choosing the reading that proves less, and each is a place where a reviewer should look.

**The record format is not in the derivation.**

1. The fields of the records.\
   Recovered from the data: `cls` = parities [even part, odd part]
   with 1 = odd; `gst` = state of each auxiliary polynomial (`n`, `q`, `w`) and the residue
   states `m3a`, `m3b`, `m4`; `cuts` sorted, with names `sJ`, `cN.k`, `rN/D`; `counts` = free
   roots of Q per interval; `wpos` = for a point, the number of roots of W~ below it; leaf fields
   `range`, `den`, `lden`, `lam`, `kap`, `nu`, `x` (free roots of Q first, then free roots of
   W~); level 2 adds `a2`, `mu2`, `sg2`; splits have `by` = [`cut` | `w` | `g`, name].
2. The fields of `claim2` (`A1`, and `range` for A2).\
   Taken from line 45 of
   `gen/collect_l2.py`.\
   The 220 real records that appeared later have these fields.
3. The numbering of the slack multipliers `kap`.\
   Recovered as: per free root of Q, [above the
   lower end, below the upper end]; then per root k of W~ (fixed ones included), [above root k
   of Q~, below root k+1 of Q~]; then per `wpos` entry in the order of the keys, [root c below
   the point, root c+1 above it]; an inequality between two fixed points gets no number.\
   Soundness does not depend on the numbering, since every slot is a strict inequality that
   holds on the pattern.\
   A wrong numbering would show as failed records, and there are none.

**Section 9 (tangent bound).**

4. The derivation asks for the point x* inside the pattern.\
   The files hold points outside it,
   on the wrong side of a cut that no used constraint sees.\
   Requiring the whole pattern failed
   9,121 of 39,855 records of `chk87`.\
   The rule in Rust: for every factor of every constraint
   with a positive multiplier, the box lies on one side and x* on the same side; for `n`, x*
   keeps the interlacing order.\
   This is what concavity of each used term needs, no more.
5. Certificates whose bound is exactly 0 (the linear constraints alone are infeasible).\
   The
   derivation speaks of a negative bound.\
   Rust accepts 0 only with a positive slack multiplier,
   because the slack is a strict inequality.\
   To get exactly 0 the sums of conjugate cut points
   must be exact (their trace), not enclosed.
6. Upper end of the last root of W~.\
   Section 9 says "for v_m the cap from (5)".\
   I first read
   this as: use the cap only when v_m has no other upper end.\
   That made Rust reject one real
   certificate that Python accepts (difference 7).\
   Both the end of the box and the cap are valid
   upper ends, so Rust now uses the smaller of the two bounds.\
   For every other root of W~ Rust
   uses the end of its box only; the cap would be valid there too, and no real record needs it.

**Section 10 (coverage).**

7. When is a pattern empty by itself?\
   Rust uses: a class with no rule (impossible parity or
   residue), a contradiction with the interlacing (two fixed roots of W~ between consecutive
   roots of Q~, a position that contradicts a fixed root, an empty interval), and the sums (4)
   and (5) against the ends of the boxes.\
   The boxes are open, so a sum of ends *equal* to the
   target also counts as empty; three claims of `chk87` are covered only with that, and it
   needs the exact trace as in 5.
8. A certificate for a pattern that is empty by itself is refused by Rust (and such a pattern
   counts as covered without one).\
   Python accepts or refuses differently in places
   (differences 3 and 6 above).
9. Where a `w` split is allowed, and its children.\
   The derivation gives the principle (only
   where W~ cannot vanish).\
   Rust accepts it at a site 1..4 where the rules force a bound on
   |W~(j)|, and at a root of a polynomial in state n or q.<br>It refuses it at a rational point, at
   a root of a polynomial in state w and at a root of an undeclared polynomial.\
   There is one
   child if the point is itself a root of Q~ (a site of the mask, a root in state q, site 4 in
   the cases A0 and A1) or if no root of Q~ lies below it; otherwise two.
10. Children of a `g` split in state w or q get all roots of the polynomial as cut points at
    once (difference 6).\
    In state q each root takes one free root from its interval; if an
    interval has too few, there is no child in state q.
11. Case B0.\
    The text of section 8 says "impossible for B0 when Q(0) would be odd"; the table
    under Theorem 3 says Q(j) is even at j = 0, 2, 4.\
    Rust applies it at all three.\
    That is
    sound, since Q(0), Q(2), Q(4) have the same parity, but it can count a class as impossible
    that the other reading leaves to the certificates.\
    No verdict differed because of it.

**Section 11 (leaf mode).**

12. `kap` and a non-zero first entry of `nu` are refused in leaf mode: the derivation gives no
    meaning for them there, and no real record uses them.

**Section 13 (level 2).**

13. Which A2 a level-2 claim must cover: every integer of its range, per class, and the report
    counts as admissible the integers with p1^2/t <= c2 < 4 p1.\
    A claim that names an A2 outside
    that set is refused unless a certificate covers it (Python does the same).\
    Level-2 claims
    appeared on the nodes only during this work: 202 at t=14 and 18 at t=15, all with the same
    verdict and the same admissible and open A2 in both checkers.

**Not mathematics.**

14. `recheck.py` prints "N checked, M uncovered" for root claims where M counts (A1, class)
    patterns, not claims.\
    Rust prints the same number so the lines can be compared.
15. The brief names the musl target and `ops/put.sh`; see "Build and run" for what was used
    instead and why.

## Where things are

- This crate: source, `corpus/mkcorpus.py`, `corpus/compare.py`.
- WSL Ubuntu, `~/t14port/`: build directories (`target`, `target-static`), the certificate sample
  (`portsample/`, 128 MB, copied from the nodes), the corpus (`corpus/`, `corpus_l2/`) with the
  comparison reports (`corpus/report.txt`, `corpus/report.json`, `corpus_l2/report.txt`; the
  `v1_` files are the same comparison with the earlier binary).
- Nodes, `~/t14port/`: the binary `certcheck` and `logs/`.\
  On gcs-cent1 the `final_*.log` files are
  the runs of the first table.\
  Nothing under `~/t14run` or `/opt/pisot` was written.
