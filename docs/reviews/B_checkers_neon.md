# Independent Code Review of `rust/certcheck` and `rust/certcheck-fast` (Issue #215)

**Verdict: No accepting defect found in `rust/certcheck` or `rust/certcheck-fast` (`origin/fix/checker-hardening-3`); one `refuses-sound` inconsistency and five `cosmetic` / validation-leniency issues found.**

- **Reviewer:** Gemini 4 Neon (High)
- **Date:** 2026-12-30
- **Reviewed revision:** `origin/fix/checker-hardening-3` (archived read-only from `C:\Dev\pisot-astra-r4` into `neon215`)
- **Scope:** Soundness of `rust/certcheck` and `rust/certcheck-fast` against `analysis/root_coordinate_cuts/DERIVATION2.md` sections 8, 9, 10, 13, and 14 (and section 11 for leaf mode), with the standing scope of Pisot units ($P(0) = \pm 1$) of trace $-2$.

## Summary

This section states the main conclusion in plain English before the technical evidence.
Neither checker accepted an unsound certificate or an unjustified claim in code inspection or adversarial testing.

The exact checker (`rust/certcheck`) computes the tangent upper bound, root-coordinate boxes, mirror-image bounds, and coverage splits with exact GMP rationals and outward rounding in the safe direction.
The fast checker (`rust/certcheck-fast`) encloses every exact intermediate quantity outward in 64-bit fixed point (or Higham-bounded `f64` for reciprocal sums) and falls back to the exact checker on any doubt, overflow, zero-crossing interval, or non-negative bound.

## What Was Read and Verified

This section lists every file read line by line and every command run during the audit.

| File | Lines | Role |
|---|---|---|
| `AGENTS.md` | 1–140 | Project rules |
| `DERIVATION2.md` | 1–545 | Full derivation |
| `certcheck/Cargo.toml` | 1–17 | Build profile |
| `certcheck/README.md` | 1–435 | Design notes |
| `certcheck/src/lib.rs` | 1–7 | Library exports |
| `certcheck/src/main.rs` | 1–891 | Driver and parsing |
| `certcheck/src/num.rs` | 1–428 | Exact math |
| `certcheck/src/table.rs` | 1–605 | Table and `LinForm` |
| `certcheck/src/rootmode.rs` | 1–1723 | Root mode |
| `certcheck/src/leafmode.rs` | 1–694 | Leaf mode |
| `certcheck/tests/edge_records.rs` | 1–344 | Regression tests |
| `certcheck-fast/Cargo.toml` | 1–17 | Build profile |
| `certcheck-fast/README.md` | 1–198 | Fast-path notes |
| `certcheck-fast/src/lib.rs` | 1–9 | Library exports |
| `certcheck-fast/src/fast.rs` | 1–1211 | Fixed-point path |
| `certcheck-fast/src/fastq.rs` | 1–329 | Fast root isolation |
| `certcheck-fast/src/jsonfast.rs` | 1–277 | Fast JSON parser |
| `certcheck-fast` shared diffs | all hunks | Exact vs fast |

Exact paths under `neon215/`:

- `analysis/root_coordinate_cuts/DERIVATION2.md`
- `rust/certcheck/src/{lib.rs,main.rs,num.rs,table.rs,rootmode.rs,leafmode.rs}`
- `rust/certcheck/tests/edge_records.rs`
- `rust/certcheck-fast/src/{lib.rs,fast.rs,fastq.rs,jsonfast.rs,main.rs,num.rs,table.rs,rootmode.rs,leafmode.rs}`
- `rust/certcheck-fast/tests/edge_records.rs`

Execution checks performed in WSL Ubuntu (copied to `/tmp/neon215-test` for local ext4 builds):

- `cargo test --release` in `rust/certcheck`: all unit and integration tests passed.
- `./target/release/certcheck --selftest`: passed (all 23 auxiliary polynomials and `ln` bounds verified).
- `cargo test --release` in `rust/certcheck-fast`: all unit and integration tests passed.
- `./target/release/certcheck-fast --selftest`: passed.
- Real sample cross-check on `analysis/root_coordinate_cuts/certs/sample_t14_L8.tgz` (32 groups, 10,272 certificates, 32 root claims): identical verdicts and table lines between `certcheck` and `certcheck-fast` in `CERTCHECK_MODE=both` (10,266 fast-accepted, 6 exact fallback, 0 disagreements, least negative bound `0e0`).
- Adversarial probes covering mirror-pair emptiness, malformed `split` records, `u8` overflow in `Pat::key()`, illegal `wpos` on standalone leaves, extreme `i64::MIN`/`i64::MAX` multipliers and ranges, exact dyadic roots in `fastq`, and `jsonfast` edge inputs.

## Key Soundness Checks (No Defect Found)

This section summarizes the main mathematical and implementation invariants checked against `DERIVATION2.md`.

- **Exact logarithm upper bound (`num.rs::LogCtx`):** Uses 256-bit fixed-point `atanh` with ceiling division and a proved geometric tail bound, multiplying negative $k$ by `ln2_lb` and non-negative $k$ by `ln2_ub`.
- **Table verification and mirror images (`table.rs`):** Every polynomial in `RAW` is checked monic, degree $\ge 2$, squarefree with all roots real and isolated in `(0, 4)`, irreducible over $\mathbb{Q}$ via Gauss's lemma plus interval subset elimination and exact division, and pairwise separated by enclosures; `Table::refl` checks $q_b(y) = (-1)^d q_a(4-y)$ by exact coefficient equality, and `LinForm::upper` takes the minimum of valid upper bounds (`upper_plain` and `upper_mirrored`).
- **Certificate inequality and sign domain (`rootmode.rs::check_leaf`, `leafmode.rs::check_qleaf`):** Multipliers (`lam`, `kap`, `mu2`, `sg2`) are checked non-negative, denominators positive, and every factor of every constraint with a positive multiplier has its sign verified on both the pattern box and $x^*$ (`side` and interlacing order).
- **Zero bound with strict slacks:** Every entry in `Layout::slacks()` is a strict inequality on any Pisot unit in the pattern, so accepting `ub == 0` only when `strict == true` (at least one `kap > 0`) is sound.
- **Level 2 (`rootmode.rs`, `DERIVATION2.md` section 13):** `c2_of` matches Newton's identities; `(S-)` uses the exact concave tangent of $-\mu_2 \sum y_i^2$; `(S+)` uses the outward rational box `[ybox[i].0.lo, ybox[i].1.hi]` for the linear chord bound; rational cuts require lowest terms, $D \ge 2$, $0 < N/D < 4$, and $L \bmod D \ne 0$; `a2_range` errors and fails the group and run if endpoints exceed `i64` or width exceeds $2^{20}$.
- **Coverage and child parity (`rootmode.rs::children`, `Cover`, `leafmode.rs::qchildren`, `qcover`):** `initial_patterns` enumerates all 4 parity classes and all root compositions; `g` splits in state `q` correctly branch over both parities (`qlabels`) whenever $q(0)$ or $q(1)$ is even and drop residue states (`m3a`, `m3b`, `m4`); `w` splits require $\tilde W(p) \ne 0$ to be forced; the split graph is a strict DAG.
- **Fast path (`fast.rs`, `fastq.rs`, `jsonfast.rs`, `certcheck-fast/src/rootmode.rs`):** `mul_wide`, `mulf`, `mulk`, `divu`, `recip`, `recip_int`, `Mp::mul`, `ln_m`, `FLin::upper`, `SumsCtx`, `empty_v_fast`, and `FSum` (Higham's recursive-summation error bound with `.next_down()`/`.next_up()` and exact power-of-2 scaling) all round outward safely; `fastq::isolate_fast` proves exact sign changes on $d$ disjoint cells (or exact dyadic roots) before returning; `jsonfast::parse_rec` accepts only a strict subset of JSON matching `serde_json` and rejects `-0`, floats, escapes, and duplicate keys.

## Findings (Ranked Most Severe First)

This section lists every defect found, ordered from highest to lowest severity.
No `accepts-unsound` defect was found.

### 1. Inconsistency between `empty_v()` and `last_root_cap_is_empty()` creates uncertifiable empty patterns

- **Severity:** `refuses-sound`
- **Locations:**
  `rust/certcheck/src/rootmode.rs:660-683` (`Layout::empty_v`), `rust/certcheck/src/rootmode.rs:762-774` (`last_root_cap_is_empty`), `rust/certcheck/src/rootmode.rs:785-787` (`check_leaf`);
  `rust/certcheck-fast/src/rootmode.rs:730-750`, `:969-981`, `:992-994`; `rust/certcheck-fast/src/fast.rs:559-561`.
- **What is wrong:**
  `Layout::empty_v()` (and `empty_v_fast()` in `certcheck-fast`) tests emptiness under equation (5) using `LinForm::upper_plain()`, which does not collapse mirror pairs (`Table::refl`).
  In contrast, `last_root_cap_is_empty()` tests `f.upper() < 0`, which uses `min(upper_mirrored, upper_plain)`.
  When $c_v - \sum_k \text{vbox}[k].0$ is strictly negative by less than the enclosure gap of a mirror pair ($\approx 2^{-87}$), `empty_v()` returns `false` (so coverage does not treat the pattern as empty), while `last_root_cap_is_empty()` returns `true` (so `check_leaf` and `leaf_fast` refuse every leaf certificate for that pattern, even an exact Farkas certificate).
- **Concrete failure input (verified on both checkers):**
  Take `t = 4`, `case = B0`, `L = 1`, `mask = 0` ($m = 4$, $c_v = 5.5$), with `c7` and `c14` in state `n` and two rational cuts `r1 = r625000000000002/1000000000000003`, `r2 = r875000000000006/1000000000000007` satisfying $r_1 + r_2 = 1.5 + 5 \times 10^{-31}$ and $c_{14}.0 + c_7.2 = 4$ exactly:
  ```json
  {"type":"leaf","t":4,"case":"B0","L":1,"mask":0,"cls":[0,0],"gst":{"c7":"n","c14":"n"},"cuts":["r625000000000002/1000000000000003","c14.0","r875000000000006/1000000000000007","c7.2"],"counts":[0,1,1,1,1],"wpos":{},"range":[1,1],"den":1,"lden":1,"lam":{},"kap":{"0":1,"2":1,"4":1,"6":1,"8":1,"10":1,"12":1,"14":1},"nu":[0,-1],"x":[1,1,2,3,1,2,3,4]}
  ```
- **Observed behavior:**
  - Running `certcheck --files` and `certcheck-fast --files` (modes `fast` and `both`) on this leaf fails with exit code `1`:
    `FAIL test.jsonl:1: the cap from (5) on the last root of W~ is below its lower end: the pattern is empty (certify2.py: 'empty box'); a certificate for it is refused`.
  - Splitting down to the same pattern inside a `claim` for `range: [1, 1]` with `CERTCHECK_TRACE` prints `after the sums (4), (5): 0 of 1` in both checkers, confirming `empty_v()` does not cover it.

### 2. Unvalidated `split` / `qsplit` records accepted silently; `Pat::key()` can panic or collide on malformed splits

- **Severity:** `cosmetic` (cannot cause an unsound claim acceptance)
- **Locations:**
  `rust/certcheck/src/main.rs:193-209` (`do_record`), `rust/certcheck/src/rootmode.rs:62-90` (`Pat::key`);
  `rust/certcheck-fast/src/main.rs:291-307`, `rust/certcheck-fast/src/rootmode.rs:62-90`.
- **What is wrong:**
  `do_record` accepts `"split"` and `"qsplit"` records without calling `parse_pat` / `qbuild` or validating `by`.
  A malformed `split` with invalid `cls`, `gst`, `cuts`, `counts`, `wpos`, and `by` is counted as a valid split record with `unusable records: 0`.
  In `Pat::key()`, `s.push((b'0' + self.cls[0]) as char)` overflows `u8` and panics when `cls[i] >= 208` (caught by `catch_unwind` as `BAD RECORD ... internal: attempt to add with overflow`).
  Also, because `Pat::key()` joins `cuts` with `,` without validating point syntax, a malformed split with `cuts: ["c5.0,s1"]` collides with the key of `cuts: ["c5.0", "s1"]`.
- **Concrete failure inputs (verified on both checkers):**
  - Accepted with exit code `0` (`split records: 1; unusable records: 0`) alongside a valid leaf:
    ```json
    {"type":"split","t":16,"case":"B1","L":2,"mask":0,"cls":[200,200],"gst":{"BOGUS":"INVALID"},"cuts":["NOT_A_POINT"],"counts":[],"wpos":{"INVALID":999999},"by":["bogus","bogus"]}
    ```
  - Triggers overflow panic (`BAD RECORD ... internal: attempt to add with overflow`, exit code `1`):
    same record with `"cls":[255,0]`.
- **Why not `accepts-unsound`:**
  Coverage in `Cover::expand` and `qcover` only visits patterns generated from `initial_patterns` via `children` / `qchildren`, which validate `by` against the genuine pattern and enumerate all genuine children.
  An invalid `by` is refused and noted; a valid `by` injected by a key collision can only apply a valid, complete split to the real pattern.

### 3. `CERTCHECK_MODE=both` prints `FASTBUG` on stderr without failing the exit code when the exact checker accepts

- **Severity:** `cosmetic` (cross-check harness weakness; does not affect proof verdicts)
- **Locations:**
  `rust/certcheck-fast/src/main.rs:150-165` (`parse_line`), `:202-223` (`both_compare`), `:1077-1123` (`main`);
  `rust/certcheck-fast/src/leafmode.rs:51-62` (`QInfo::new`).
- **What is wrong:**
  In `CERTCHECK_MODE=both`, disagreements where the fast bound falls below the exact bound on an accepted leaf, where `jsonfast` differs from `serde_json` on a valid line, or where `isolate_fast` differs from `isolate_0_4` on a valid `Q` increment `FASTSTAT[2]` or `num::FASTBUGS` and log `FASTBUG` to stderr.
  However, `let mut rc = tot.failed();` at line 1084 does not check `FASTSTAT[2] + num::FASTBUGS > 0`.
  If a regression in `fast.rs`, `fastq.rs`, or `jsonfast.rs` triggered such a disagreement on an otherwise passing corpus, `certcheck-fast` in `both` mode would still print `RESULT: all certificates passed, all claims covered` and exit `0`.
- **Status:** Theoretical (no disagreement was found on any tested input).

### 4. Standalone `leaf` records do not validate `wpos` legality or residue-cut prerequisites; stray fields on records are ignored

- **Severity:** `cosmetic` (cannot cause an unsound claim acceptance)
- **Locations:**
  `rust/certcheck/src/rootmode.rs:206-215` (`parse_pat`), `:515-565` (`build`);
  `rust/certcheck/src/main.rs:143-156` (`fields_ok`); matching lines in `rust/certcheck-fast`.
- **What is wrong:**
  `parse_pat` and `build` allow a `wpos` entry at any cut point (or `s4`) without verifying that $\tilde W(p) \ne 0$ is forced (`rl.w[j].is_some()`), and accept `m3a`/`m3b` in `gst` without requiring `s3`/`s1` in `cuts`.
  Similarly, `fields_ok` does not reject stray fields such as `cls` on a `claim`, `by` on a `leaf`, or `"A1": null` on a `claim` (noted in comments and README).
- **Concrete input (verified on both checkers):**
  Case `A1` where $\tilde W(2) = 0$ is possible (`w[2] == None`), accepted standalone with exit code `0`:
  ```json
  {"type":"leaf","t":3,"case":"A1","L":1,"mask":0,"cls":[0,0],"gst":{},"cuts":["s2"],"counts":[3,0],"wpos":{"s2":3},"range":[100,100],"den":1,"lden":1,"lam":{},"kap":{"0":1},"nu":[-1,0],"x":[1,1,1,1,1,1,3,5]}
  ```
- **Why not `accepts-unsound`:**
  Claims start at `initial_patterns` (`wpos = {}`, `gst = {}`) and can only reach patterns produced by `children()`, which strictly enforces `rl.w[j].is_some()` and required cuts.
  A standalone leaf with `wpos: {"s2": 3}` is mathematically valid for the strict sub-pattern $v_2 < 2 < v_3$; it is simply unreachable from any claim.

### 5. Operational sharp edges in `certcheck-fast`: `CERTCHECK_SKIP` exits `0` and `CERTCHECK_WORST_START` disables the exact re-check backstop

- **Severity:** `cosmetic` (documented behavior; operational risk if callers check exit code only)
- **Locations:**
  `rust/certcheck-fast/src/main.rs:912-949`, `:1090-1123`.
- **What is wrong:**
  When `CERTCHECK_SKIP` skips one or more groups (even all groups), `certcheck-fast` prints `RESULT: PARTIAL: ...` instead of `all certificates passed`, but exits with code `0` if checked groups pass.
  When `CERTCHECK_WORST_START=0` is supplied, fast-accepted records with `fast_key <= 0` skip the exact recomputation loop in `process_group`.
  Both behaviors are documented in `rust/certcheck-fast/README.md`, but any downstream script checking only the exit code could mistake a `PARTIAL` run for a full verification.

### 6. Minor documentation, `t = 1` level-2 admissibility, and scope-output nits

- **Severity:** `cosmetic`
- **Locations:**
  - `rust/certcheck/src/num.rs:203` (and `certcheck-fast/src/num.rs:263`): comment states `isolate_0_4` returns intervals of width `<= 2^-ENC` (`2^-90`), whereas `ENC` halvings of `(0, 4]` yield width `4 * 2^-ENC = 2^-88` (as `fastq.rs:129` states).
  - `rust/certcheck/src/rootmode.rs:1656-1660` (`a2_admissible`): for `t = 1`, `a2_admissible` includes values $A_2 < L$ even though $H_0(z) = L z^2 + A_1 z + L$ forces $A_2 = L$; this only over-includes impossible $A_2$ values and never drops an admissible one.
  - `rust/certcheck/src/main.rs:429` (and `certcheck-fast/src/main.rs:588`): stdout table lines (`t=... excluded: mask ... A1 ...`) do not state that exclusions apply only to Pisot units ($P(0) = \pm 1$) of trace $-2$ (`TRACE_K = 2`); `DERIVATION2.md` section 10 and source comments do state this clearly.
  - `rust/certcheck-fast/Cargo.toml:15`: `overflow-checks = true` applies only when `certcheck-fast` is built as the root crate, not if imported as a library dependency; our audit of `fast.rs` found no exploitable unchecked wrap even without it (only `i64` exponent additions in `Mp::mul`, which cannot overflow for $t \le 200$).

## What Was Not Checked

This section states clearly what fell outside this audit.

- **Python reference checker and generators:** `analysis/root_coordinate_cuts/certify2.py`, `recheck.py`, and everything under `analysis/root_coordinate_cuts/gen/` were not read.
- **Rust search crate and cluster drivers:** `rust/certsearch` and `muse-resume/pipeline/certcheck_run.py` were not archived or read.
- **Full proof corpus:** Only `analysis/root_coordinate_cuts/certs/sample_t14_L8.tgz` (10,272 certificates, 32 root claims) and `tests/data/t14_A0_L8_m0_57_59.jsonl` were run; no full `t=14..17` certificate directories or leaf-mode corpus (`QDIR`) were run.
- **Theorems 1–2 outside sections 8, 9, 10, 13, 14:** I re-verified equations (4) and (5), Theorem 3 parity tables, Theorem 4 integer divisibility, and section 13 Newton identities from scratch, but did not perform a separate formal audit of the complex-analysis argument-principle proof of Theorem 1 or the earlier `t14-cuts/DERIVATION.md` sign remark in section 2.
- **Third-party crates:** `rug` (GMP), `serde`, `serde_json`, `rayon`, and `flate2` were treated as trusted dependencies.

## Comparison with Prior Reviews (Read After Writing Findings)

After writing the independent findings above, I read `docs/reviews/B_mirror_pairs_astra.md` and the two recent commit messages (`50442b6e` and `09376ee6`) on `origin/fix/checker-hardening-3` (read-only via `git show`).

- **Agreement with `B_mirror_pairs_astra.md`:** I independently confirmed every soundness claim of `B_mirror_pairs_astra.md` (`mirror_poly`, pair accounting, `U_new <= U_plain <= U_fast`, `FLin::upper` monotonicity, and strictness at zero with positive `kap`).
- **New interaction found in `50442b6e` (PR #837):** `B_mirror_pairs_astra.md` noted that empty-sum coverage intentionally keeps `upper_plain`.
  Commit `50442b6e` added `last_root_cap_is_empty()` using `f.upper() < 0` (which includes `upper_mirrored`), creating the `refuses-sound` dead zone documented in Finding 1 where `last_root_cap_is_empty()` rejects a leaf while `empty_v()` leaves the pattern uncovered.
- **Additional scope covered here:** Beyond the mirror-image diff of PR #625 and the hardening fixes summarized in `rust/certcheck-fast/README.md`, this review audited the full exact and fast checker implementations (`num.rs`, `table.rs`, `rootmode.rs`, `leafmode.rs`, `fast.rs`, `fastq.rs`, `jsonfast.rs`, and `main.rs`) and identified Findings 2–6.

## Main-session check (added by Claude Opus 5.5)

This section records what the main session reran before publishing.

- **Finding 1:** the leaf input fails on both checkers of the `fix/checker-hardening-3` build used for the full-corpus run, with the same message (exit `1`).
- **Finding 2:** the `cls: [255, 0]` split gives `BAD RECORD ... attempt to add with overflow` on both checkers (exit `1`).
- **Finding 3:** confirmed by reading `rust/certcheck-fast/src/main.rs`: `rc` starts from `tot.failed()` and never reads the disagreement count.
- **Not rerun:** the claim trace in Finding 1 (that coverage leaves the pattern uncovered), and Findings 4–6.
- **Full corpus:** all 6,806,470 certificates passed on that build (PR #837), so no real cell hit the Finding 1 dead zone.

