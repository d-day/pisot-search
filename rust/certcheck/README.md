# `certcheck`: exact certificate checker in Rust (part 1 of `ops/PORT_BRIEF.md`)

`certcheck` re-verifies root-coordinate certificates from `DERIVATION2.md` using exact rational arithmetic in Rust.\
Status: **computed, unreviewed.**

Written on `2026-12-23` by a Fable session with no shared code from `certify2.py`.\
Because the same model wrote the derivation and Python checker, this is not a model-independent review; a second reviewer (`hard-opus` or ASTRA) is still required before any result becomes a cap.

## Terms

These short names appear in the verification tables and findings below.

| Term | Meaning |
| :--- | :--- |
| `GMP` / `rug` | Arbitrary-precision integer and rational arithmetic library used so no rounding error enters decisions. |
| Root mode | Checking exclusion certificates over coefficient boxes (`A_1` and level-2 `A_2` ranges) before enumerating individual $Q$. |
| Leaf mode | Checking exclusion certificates for a known candidate polynomial $Q$. |
| Claim | Summary record asserting that a range of `A_1` (or `A_2` in `claim2`) is completely covered across all parity classes. |
| Slack multiplier (`kap`) | Positive weight on a strict box or interlacing inequality in a certificate. |

## Summary verdict

On every real directory where both checkers ran, `certcheck` and `recheck.py` gave identical verdicts (~5.6M certificates, 830 root claims including 220 level-2, and 198,895 leaf claims; `out/chk87` omitted because it overlaps `out/root`).

One real certificate failed the first Rust version and passed Python; Python was right and Rust was fixed (difference 7 below).

Nothing in `pisot-search` was changed.\
Part 2 (`../certsearch`) added `src/lib.rs` (four `pub mod` lines) so the search can call the checker as its judge; `src/main.rs` and the checker logic stayed unchanged.

## What was and was not read

This records the clean-room boundary used when writing `certcheck` from the derivation.

| Scope | Files |
| :--- | :--- |
| Read completely | `DERIVATION2.md`, first 60 lines of `certify2.py`, `recheck.py`, `ops/jobs.md`, `ops/*.sh` helpers. |
| Read for one fact | Line 45 of `gen/collect_l2.py` (`claim2` fields `A1` and `range` for `A2`) before any real `claim2` existed on nodes. |
| Not read | `certify2.py` beyond line 60 (only executed as a black-box oracle on the corpus). |
| Recovered from data | All other record-format details, documented under "Findings" below. |

## Build and run

Use these commands in WSL (requires `rustup` under `~/.cargo` and `m4` for GMP).\
Exit code `0` means every certificate passed and every claim is covered; output lines match `recheck.py` for direct `diff` comparison after sorting table lines.

```bash
cd rust/certcheck && cargo build --release
certcheck DIR [NPROC]                              # same grouping and summary layout as: python recheck.py DIR NPROC
certcheck --files F [F ...]                        # check files as one group
certcheck --selftest                               # verify auxiliary polynomials and logarithm bounds
certcheck --l2-report T CASE L MASK A1 F [F ...]   # diagnostics only: level-2 exclusions per class
```

### Environment variables

These optional flags add diagnostic output without changing any verdict.

| Variable | Effect |
| :--- | :--- |
| `CERTCHECK_MSGS=N` | Print up to `N` messages per group (default `40`). |
| `CERTCHECK_DETAIL=1` | Add one `OPEN ...` line per `(A1, class)` left open by a claim. |
| `CERTCHECK_TRACE=TEXT` | Print on `stderr` how every pattern whose key contains `TEXT` is covered. |

### Static binary for nodes

Nodes lack a Rust toolchain, so build a static GNU binary (GMP with `--enable-fat`, CPU-independent) and deploy only the binary via `deploy.sh`.\
The brief named `x86_64-unknown-linux-musl` and `ops/put.sh`; GNU `+crt-static` avoided a missing musl toolchain in WSL, and a separate `deploy.sh` avoids `put.sh` overwriting Python files on the node.

```bash
RUSTFLAGS='-C target-feature=+crt-static' cargo build --release --target x86_64-unknown-linux-gnu
bash rust/certcheck/deploy.sh <cluster>            # copies only the binary to ~/t14port/certcheck
```

One-line node re-check (took 1,368 s on 8 threads on `gcs-cent1` for all of `t=14` vs 3,232 s on 30 processes for `recheck.py`; final binary SHA-256 `3b6e116161f38d0fbe694ae360d165ef64a8699aa01229c2c1850488230706f8` is on `gcs-cent1`, while AWS nodes hold the earlier binary and need `deploy.sh` again):

```bash
cd ~/t14run/t14cuts2 && nice -n 19 ~/t14port/certcheck out/root 8
```

## Design

No floating-point arithmetic participates in any decision.\
Floats appear only when printing the "least negative proved bound".

| Part | File | What it does |
| :--- | :--- | :--- |
| Numbers | `src/num.rs` | Exact integers and rationals (`rug`/GMP); polynomial evaluation, exact division, resultants; root isolation (Sturm steers, proof is one sign change per interval matching degree); `ln` upper bound via 256-bit `atanh` series with remainder. |
| Table | `src/table.rs` | Verifies the 23 auxiliary polynomials at startup (monic, irreducible via exact division, all roots real, simple, in `(0, 4)`); exact rational or isolated algebraic point comparisons; exact trace sums of conjugates. |
| Root mode | `src/rootmode.rs` | Patterns, `rules`, boxes, emptiness, tangent bound (sections 9, 13), split children, and coverage (sections 10, 13, 14). |
| Leaf mode | `src/leafmode.rs` | Same checks for a known polynomial $Q$ (section 11). |
| Driver | `src/main.rs` | `recheck.py`-compatible grouping, strict JSON (rejects unknown fields and floats), parallel over records and claims. |

## Acceptance test

All runs are from `2026-12-23` at `nice 19`.\
"Same" means identical counts of groups, certificates, and claims, 0 failed and 0 uncovered in both, and identical sorted table lines.

### Real certificates (`gcs-cent1`, final binary `3b6e1161...06f8`, 8 threads)

On `out/root`, both checkers printed the exact same level-2 summary: 100 `(cell, mask, A_1)` with checked claims, 0 closed completely, 13,544 admissible `(A_1, A_2)` pairs, and 929 left open.\
Least negative proved bounds matched every digit Python printed: `-5.94093e-7` (`l2trial`), `-6.56611e-6` (`l2trial_m3`), `-1.2644917641e-6` (`leaf`), and `-4.757e-3` (`hard`).

| Directory | Groups | Certificates | Claims | Rust wall | Python (`recheck.py`) | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `out/root` (all `t=14`) | 256 | 3,573,077 | 530 root (202 level-2) | 1,368 s | 3,232 s wall, 30,026 CPU-s, 30 procs | Same; 356 table lines identical (100 level-2) |
| `out/chk87` (`t=14`, `L=7,8`) | 13 | 39,855 | 13 root | 7.4 s | 173 s wall, 348 CPU-s, 8 procs | Same; 13 table lines identical |
| `out/leaf` | 531 | 354,641 | 198,891 leaf | 64 s | 2,687 s wall, 16,083 CPU-s, 6 procs | Same |
| `out/l2trial` | 2 | 13,126 | None | 2.5 s | 108 s wall | Same |
| `out/l2trial_m3` | 1 | 2,469 | None | 0.5 s | 27 s wall | Same |
| `out/hard` | 8 | 8 | 4 leaf | < 1 s | Run locally | Same |

### Real certificates (AWS nodes, earlier binary `426b0d90...23d0`)

These AWS nodes were stopped by the user at 10:55–11:04 UTC before the final binary existed.\
Difference 7 can only lower a proved bound, so passing certificates still pass (argument, not a re-run).

On `out/root_t15` the earlier binary printed one line per level-2 claim instead of per `(cell, mask, A_1)`, so counts and open `A_2` were compared numerically; the final binary matches Python's layout.

| Node | Directory | Groups | Certificates | Claims | Rust | Python (`recheck.py`) | Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `aws-west2` | `out/root_t16` | 96 | 979,764 | 119 root | 675 s, 6 threads | 1,088 s wall, 8,255 CPU-s, 16 procs | Same; 96 table lines identical |
| `aws-west2` | `out/root_t15` | 96 | 436,457 | 99 root + 18 level-2 | 235 s, 6 threads | 745 s wall, 3,690 CPU-s, 30 procs | Same counts (117 = 99 + 18); level-1 and level-2 summary identical |
| `aws-east1` | `out/root_t16` | 64 | 205,249 | 64 root | 168 s, 4 threads | 1,148 s wall, 2,138 CPU-s, 16 procs | Same |
| `aws-east1` | `out/leaf` | 330 | 236,020 | 122,722 leaf | 79 s, 4 threads | No log on node | Rust only: all pass, all covered |
| `aws-east1` | `out/root_t17` (by 10:32 UTC) | 32 | 674,317 | 43 root | 535 s, 4 threads | None seen before stop | Rust only: all pass, all covered |
| `aws-east2` | `out/root_t17` | — | — | — | Not run | — | Not checked by Rust |

Rough shared-node CPU speedup: ~3× less CPU time in root mode and 15–30× less in leaf mode.\
On 128 MB WSL copies (`l2`: 57,194 certs; `fbx`: 310,973 certs), all certificates pass with the earlier binary (`fbx` reports `RESULT FAILED` only because its claims file names cells absent from the sample).

### Corpus of broken certificates

`corpus/mkcorpus.py` generates mutated certificates from real files (seed `20261223`), and `corpus/compare.py` compares both checkers line by line.\
Numbers below are from the final binary (per-record results matched the earlier binary line for line).

| Corpus level | Scope | Result |
| :--- | :--- | :--- |
| Per record | 10,805 lines (270 unchanged controls, ~55 mutation kinds) | Both pass 3,800; both fail 6,933; 72 differ (listed below). |
| Per group (level 1 & `fbx`) | 123 variants of 9 `chk87` groups + 12 variants of 4 `fbx` state-`q` groups | 133/135 match verdict and open `(A1, class)`; 2 differ (difference 6). |
| Per group (level 2) | 11 variants of one level-2 group | 11/11 match verdict (open-class lists not compared). |

| Brief requirement | Mutations tested | Result |
| :--- | :--- | :--- |
| Wrong multiplier sign | `lam`, `kap`, `mu2`, `sg2` negated | Rejected by both on every line. |
| Point outside pattern | Coordinates moved, swapped, or `< 0` | Rejected by both when crossing any used constraint; both accept points across unused cuts (present in real files). |
| Range 1 integer too wide | Leaf `range`, `a2`; claim `range` at each end | Leaves rejected on the same lines; claims 18/18 `FAILED` in both with same open `(A1, class)`. |
| Missing child | One record removed | 64/64 leaves and 6/8 splits `FAILED` in both with same open sets; 2 removed splits are difference 6. |
| Disallowed `w` split | Fabricated at site `1` with `U(1)` even, and at a root in state `w` | 24/24 `FAILED` in both with same open sets. |
| State `q` of `q_8`, `q_12` under one class | All state-`q` records of `c8` (2 groups) or `c12` (2 groups) removed under one class | 8/8 `FAILED` in both with same parent class opened; 1 unchanged group passes in both, 3 already open on missing sample files. |
| Level-2 claim (extra) | 2 real claims of `t=14 A0 L=5 mask 0 A1=30` (6 files): widened at each end, 3 `leaf2` and 3 splits removed | Unchanged pass with same open `A2` (`88..102`); 4/4 widened claims `FAILED` in both (including inadmissible `A2`); removed `leaf2`: 2 `FAILED`, 1 pass in both; removed splits: 3 pass in both. |
| Rational cut with `D \| L` | Cut renamed to such a point | Rejected by both on every line (record-level test). |

### Every difference between the two checkers

No difference involved either checker accepting a false inequality.\
They are form differences, one Python crash, one fixed Rust weakness, and one Python enclosure slack.

| # | Case | Observed behaviour | Assessment |
| :--- | :--- | :--- | :--- |
| 1 | `kap` in leaf mode (60 lines, `kap_add`) | Rust refuses any slack multiplier in leaf mode; Python accepts. | No real leaf record has `kap`; Rust is stricter. |
| 2 | `Xj` without cut at site `j` (5 lines, `lam_rename`) | Python raises `AssertionError('X3 needs a cut at the site')`; Rust passes because every free root box stays on one side of `j`. | Python is stricter on form. |
| 3 | `L` raised by 1 (5 lines) | Python raises `AssertionError('empty box')`; Rust proves vacuous bound on the empty pattern and passes. | Form difference on empty patterns. |
| 4 | `wpos` entry dropped while `WGc7` used (2 lines) | Python raises `AssertionError('WGc7 needs the positions...')`; Rust passes because remaining `s1` position still puts all `W~` boxes on one side of `c7`. | Python is stricter on form. |
| 5 | Malformed indices (3 lines: `kap_move:56->57`, `56->58`, `count_move_left`) | `certify2.py` crashes with uncaught `IndexError` (no verdict); Rust reports failed lines. | Python robustness defect on malformed input. |
| 6 | Removed intermediate split (2 groups: `root_t14_A0_L8_m0_c11_60_66.jsonl:133`, `root_t14_A1_L7_m2_c11_44_54.jsonl:819`) | Python reports class `(1,1)` open across `60..66` / `44..54`; Rust reports covered because `g` split in state `w`/`q` adds all roots of that polynomial as cut points at once (`CERTCHECK_TRACE`). | Same final partition (strict interlacing, simple roots); a leaf on an intermediate pattern would be ignored by Rust as uncovered (conservative), and no real file needs it. |
| 7 | Real cert rejected by first Rust build (`fb_t14_B0_L5_m0_c01_23.jsonl:6556`, `A1=23`, `cls [0,1]`, `gst {c5:n, c7:n, c9:n}`, `lam {n: 2^40}`) | Python proved `-24.7735`; first Rust used box upper end `c9.2 = 3.53` instead of sum-(5) cap `2.56` (gradient `+107`, ~104 gap). | Fixed: Rust now takes `min(box_end, sum_cap)` and proves `-24.773548502` (only code change made from comparison; strictly stronger). |
| 8 | Zero bound missed by Python enclosures (`t=14 A0 L=8 mask 0 A1 60..66`, `cls [1,1]`, `gst {c5:w}`, `lden 2666688`, `nu [0, -41667]`) | Rust proves exactly `0` and accepts (strict slack multiplier present); Python gets `+1.9e-29` (`43/2258002631656533621416002584576`) because box ends use rational enclosures instead of exact conjugate trace. | Not in any Python search file; exact-cancelling multipliers (`lden 85`, `kap` `6..1`) pass both. Rust search now tries exact-cancelling multipliers first; reviewer should inspect this spot. |

## Findings: where `DERIVATION2.md` was not enough

The brief asked for every gap where the derivation alone did not specify the checker.\
None of these was looked up in `certify2.py`; each was inferred from files or settled conservatively, and every item warrants independent review.

### Record format (absent from derivation)

| # | Area | Finding |
| :--- | :--- | :--- |
| 1 | Record fields | Recovered from files: `cls` (`[even, odd]`, `1`=odd); `gst` (`n`, `q`, `w`, `m3a`, `m3b`, `m4`); sorted `cuts` (`sJ`, `cN.k`, `rN/D`); `counts`; `wpos`; leaf fields `range`, `den`, `lden`, `lam`, `kap`, `nu`, `x` (free `Q` then free `W~`); level-2 adds `a2`, `mu2`, `sg2`; splits have `by = [cut\|w\|g, name]`. |
| 2 | `claim2` fields | Taken from `gen/collect_l2.py:45`: `A1` and `range` for `A2`; confirmed by 220 real records later. |
| 3 | `kap` numbering | Free `Q` roots `[above lower, below upper]`, then `W~` roots `k` `[above Q~_k, below Q~_{k+1}]`, then `wpos` keys `[root c below, root c+1 above]`; fixed-to-fixed inequalities get no slot. Soundness is order-independent; wrong numbering would fail records (none failed). |

### Mathematical and coverage details

| # | Section | Finding |
| :--- | :--- | :--- |
| 4 | §9 Tangent bound | Real files hold `x*` across unused cuts (requiring whole pattern failed 9,121/39,855 of `chk87`); Rust requires `x*` on the same side as the box for every positive-multiplier factor and preserving interlacing for `n`. |
| 5 | §9 Zero bound | Rust accepts bound `0` only when a positive slack multiplier is present (strict inequality), using exact conjugate trace sums rather than enclosures. |
| 6 | §9 Last `W~` root cap | Uses `min(box_end, sum-(5) cap)` for `v_m` (difference 7); other `W~` roots use box end only. |
| 7 | §10 Empty patterns | Empty if no rule, interlacing contradiction, or open-box sum-(4)/(5) endpoints reach or cross target (exact trace needed for 3 `chk87` claims). |
| 8 | §10 Empty-pattern certs | Rust refuses a certificate on an already-empty pattern (counts covered without one); Python differs in differences 3 and 6. |
| 9 | §10 `w` splits | Allowed at sites `1..4` with forced `|W~(j)|` bound and at roots in state `n`/`q`; refused at rationals, state `w`, and undeclared polynomials. One child if point is a `Q~` root or has no `Q~` root below it; else two. |
| 10 | §10 `g` splits | Children in state `w`/`q` get all roots of the polynomial as cuts at once (difference 6); state `q` takes one free root per interval (no child if short). |
| 11 | §8 Case `B0` | Text says `Q(0)` even; Theorem 3 table says `Q(j)` even at `j=0,2,4`. Rust enforces all three (sound since parities agree; no verdict differed). |
| 12 | §11 Leaf mode | Refuses `kap` and non-zero first `nu` entry (undefined in derivation; unused in real files). |
| 13 | §13 Level 2 | Must cover every integer in `range` per class; report counts admissible `A2` with `p1^2/t <= c2 < 4*p1` (inadmissible `A2` in range still refused unless certified). Matched Python across 202 `t=14` and 18 `t=15` claims. |
| 14 | Non-math output | `recheck.py` prints `N checked, M uncovered` where `M` counts `(A1, class)` patterns, not claims; Rust matches this layout. |
| 15 | Non-math build | Used GNU `+crt-static` and `deploy.sh` instead of musl and `ops/put.sh` (see "Build and run"). |

## Where things are

This table locates source, build directories, samples, and node logs.

| Location | Contents |
| :--- | :--- |
| `rust/certcheck/` | Source, `deploy.sh`, `corpus/mkcorpus.py`, `corpus/compare.py`. |
| WSL `~/t14port/` | Build folders (`target`, `target-static`), 128 MB sample (`portsample/`), and broken corpora (`corpus/`, `corpus_l2/`) with `report.txt`, `report.json`, and `v1_*` reports. |
| Nodes `~/t14port/` | Binary `certcheck` and `logs/` (`final_*.log` on `gcs-cent1`); nothing under `~/t14run` or `/opt/pisot` was modified. |
