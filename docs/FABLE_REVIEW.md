# Mathematics awaiting review

This ledger tracks every mathematical claim in the repository that lacks an independent review, showing where it is used, what to read, and how to run its checker.\
Started `2026-12-21` (primary reviewer: Fable; keep current as new claims appear and reviews complete).

All work here is classical algebraic number theory (integer polynomials, roots, energy bounds, exact rational arithmetic), with no cryptography (see [`AGENTS.md`](../AGENTS.md) for terminology).

## How to review

These rules keep every review rigorous and independent.

| Rule | Expectation |
| :--- | :--- |
| Work from primary files | Do not trust earlier summaries or test results (including this file); each review must stand alone. |
| Check premises, not just arithmetic | Most items already have machine checkers; focus on pole setup, factor cases, and rounding direction. |
| Record outcome here | Mark each item reviewed, gaps found, or open, and link the review file. |
| Prioritize section A | Any gap in section A affects what the live production search already skips. |

## A. Already used by the production search

Review these 13 items first: an error here could cause the search to skip a real Pisot polynomial.

### A.1 ASTRA whole-branch `L` caps — [`PR #7`](https://github.com/d-day/pisot-search/pull/7)

| Field | Detail |
| :--- | :--- |
| Claim | For `t=12..17`, specific `(t, case, δ, L)` cells hold no trace −2 Pisot unit, proved by rational energy inequalities. |
| Used in | `ASTRA_EXCL_L` in `muse-resume/pipeline/worker.py` (`f04d000`); skips **78 of 263** tasks. |
| Read | [`docs/ASTRA-branches.md`](ASTRA-branches.md) |
| Check | `python check_branches.py` in `docs/ASTRA-branches.zip` (48 witnesses); `python3 analysis/astra/caps_check.py witnesses`, `kernel`, `premises`. |
| Gap / focus | Arithmetic is machine-checked; ASTRA noted pole setup and factor cases needed review. |
| Status | Reviewed `2026-12-22` by Fable, no gap found ([`reviews/A1_astra_L_caps.md`](reviews/A1_astra_L_caps.md)); pole setup and factor cases verified; second model reviewer still wanted. |

![Where ASTRA's whole-branch caps sit on the exclusion map (ringed: the squares they added)](images/exclusions/astra-pr7.png)

### A.2 ASTRA exact residue-simplex verifier — [`PR #3`](https://github.com/d-day/pisot-search/pull/3)

| Field | Detail |
| :--- | :--- |
| Claim | `verify.py` proves a survivor's residue simplex is empty via exact necessary conditions. |
| Used in | Default Stage-1 survivor check `astra_exact` in `muse-resume/pipeline/pisot_solver.py` (`d6d1918`); closed `t=11` in `PR #69`. |
| Read | [`docs/ASTRA_RESULTS.md`](ASTRA_RESULTS.md) §4 and [`analysis/astra/verify.py`](../analysis/astra/verify.py). |
| Check | `python3 analysis/astra/verify.py certificates/trace2_partial_certificate.json` and `python3 analysis/astra/planted_check.py`. |
| Status | Reviewed `2026-12-22` by Fable, no gap found ([`reviews/A2_astra_exact_verifier.md`](reviews/A2_astra_exact_verifier.md)); 2 assertion-dependent checks hardened; Fable is not independent (wrote item `A.9` on top of it), so a second model reviewer is still wanted. |

### A.3 ASTRA endpoint-dual cut for `B1` — [`PR #6`](https://github.com/d-day/pisot-search/pull/6)

| Field | Detail |
| :--- | :--- |
| Claim | In `B1`, charging the `−1` endpoint against the energy budget excludes whole branches from their first coefficient. |
| Used in | `enum_q` `v0.6.1` (`1129285`), default on in `B1` (`ed_init`, `ed_cut`; `ENUM_Q_ENDPOINT_DUAL=0` disables). |
| Read | [`docs/ASTRA-early.md`](ASTRA-early.md) |
| Check | `python certify.py` in `docs/ASTRA-early.zip`; `python3 analysis/astra/ed_check.py engine`, `premises`. |
| Gap / focus | C version uses floats with margin `val < -1e-6`. |
| Status | Reviewed `2026-12-22` by Fable, no gap found ([`reviews/A3_endpoint_dual.md`](reviews/A3_endpoint_dual.md)); margin exceeds rounding error ~750,000× (measured on 312,345 values, not proved); second model reviewer still wanted. |

![Where the endpoint-dual cut acts: case B1, every t and L (lit)](images/exclusions/cut-b1.png)

### A.4 `L = 1` uniqueness — [`PR #5`](https://github.com/d-day/pisot-search/pull/5) §3

| Field | Detail |
| :--- | :--- |
| Claim | Exact cyclotomic sieve covers every monic (`L = 1`) unit denominator, so `L = 1` needs no search. |
| Used in | `worker.py` (`range(2, 61)` searches only `L >= 2`). |
| Read | [`docs/ASTRA-Round-2.md`](ASTRA-Round-2.md) §3 |
| Check | `cyclo2.py` in `docs/ASTRA-Round-2.zip`; `python3 analysis/astra/l1_check.py formulas`, `sieve`, `premises`. |
| Status | Reviewed `2026-12-22` by Fable, no gap found ([`reviews/A4_L1_uniqueness.md`](reviews/A4_L1_uniqueness.md)); sufficient for trace −2 through `d <= 37` (note: worker skips `L=1` for any trace/degree passed); second model reviewer still wanted. |

### A.5 Integer-lattice tail — [`PR #20`](https://github.com/d-day/pisot-search/pull/20)

| Field | Detail |
| :--- | :--- |
| Claim | Exact quadratic tail rows + Fincke–Pohst lattice search prune nodes without dropping valid $Q$. |
| Used in | `enum_q` `v0.8` (`d83ae6f`), default on (`lat_on`; `ENUM_Q_LAT=0` disables). |
| Read | [`docs/INTEGER_LATTICE_TAIL.md`](INTEGER_LATTICE_TAIL.md) and `lat_prune` in `enum_q.c`. |
| Check | `python3 analysis/astra/lat_check.py prunes`, `broken`, `planted`. |
| Status | Reviewed `2026-12-22` by Fable, no gap found in lattice step ([`reviews/A5_integer_lattice_tail.md`](reviews/A5_integer_lattice_tail.md)); conditional on `A.6`, rounding margins measured not proved; uncovered gap in `A.12` and missing item `A.11`; second model reviewer still wanted. |

### A.6 Energy-LP, Toeplitz and tail-penalty bounds (`v0.4`/`v0.5`) — [`PR #1`](https://github.com/d-day/pisot-search/pull/1)

| Field | Detail |
| :--- | :--- |
| Claim | Unit-circle moment, Toeplitz/Verblunsky, energy-LP, and affine tail-penalty bounds are valid lower bounds. |
| Used in | Default on in every non-RAW mode. |
| Read | [`docs/FABLE_OPTIMIZATION_RESULTS.md`](FABLE_OPTIMIZATION_RESULTS.md) |
| Check | `python3 analysis/test_v04_bounds.py` |
| Status | **Not reviewed** (written by Fable; needs independent reviewer from another model). |

### A.7 MUSE Φ₃ forced `Q(1) = 0` — commit `fdc0649` (no PR)

| Field | Detail |
| :--- | :--- |
| Claim | In `B1`, if charged Cohn–Kumar rules out `\|Q(1)\| >= 1` at depth 1, then `Q(1) = 0` throughout the subtree, fixing `E_t`. |
| Used in | `enum_q` `v0.6.3`, default on in `B1` (`phi3_forces_q1_zero`). |
| Read | `phi3_forces_q1_zero` in `enum_q.c`, [`docs/DESIGN_SUMMARY.md`](DESIGN_SUMMARY.md), and [`reviews/A7_phi3_forced_q1.md`](reviews/A7_phi3_forced_q1.md). |
| Check | `python3 analysis/enum_cuts/phi3_check.py` |
| Gap & fix | Test used `(\mu/2)\log L` instead of `\mu\log L`, firing without proof; fixed in [`PR #128`](https://github.com/d-day/pisot-search/pull/128) (`2026-12-22`). |
| Open reruns | 98 slices affected in `t=12..17`: 25 rerun (0 $Q$), 73 open — 4 sit in queue-done cells `B13 δ=1 L=7` and `L=8` ([`reviews/A7_rerun_cells.md`](reviews/A7_rerun_cells.md)). |
| Status | Reviewed `2026-12-22` by Fable (**gap found & fixed**); second reviewer for corrected inequality wanted. |

![Where the Φ₃ cut acts: case B1 (lit)](images/exclusions/cut-b1.png)

### A.8 ASTRA mass-moment prefix prune — commit `55702cd` (no PR)

| Field | Detail |
| :--- | :--- |
| Claim | Fourier-minorant bound on mass moments excludes invalid prefixes. |
| Used in | `enum_q` `v0.5`, automatic at `L >= 7` (`astra_dfs`, `astra_mode_prune`; controlled by `ENUM_Q_ASTRA`). |
| Read | `astra_dfs` in `enum_q.c` and [`reviews/A8_astra_mass_moment.md`](reviews/A8_astra_mass_moment.md). |
| Check | `python3 analysis/enum_cuts/astra_moment_check.py planted` and `replay`. |
| Status | Reviewed `2026-12-22` by Fable, no gap found in argument (double-precision margins measured, not proved). |

![Where the mass-moment prune acts: L = 7 and above (lit)](images/exclusions/cut-l7.png)

### A.9 Direct test of polynomials left by ASTRA's walk — [`PR #103`](https://github.com/d-day/pisot-search/pull/103)

| Field | Detail |
| :--- | :--- |
| Claim | Full-depth walk leftovers are the only possible Pisot candidates in the simplex, each decided by an exact Schur–Cohn root count outside the unit circle. |
| Used in | `astra_candidates` in `muse-resume/pipeline/pisot_solver.py`, default on since `PR #103`; settles survivors blocking `t=12..13` certification. |
| Read | [`docs/SURVIVOR_BUDGETS.md`](SURVIVOR_BUDGETS.md) §5 and `decide_astra_candidates` in `pisot_solver.py`. |
| Check | `python3 analysis/test_recertify.py` and `analysis/survivor_budgets/`. |
| Status | **Not reviewed** (written by Fable; needs independent reviewer from another model). |

### A.10 Older claimed `L` caps (`t <= 11`) — `CLAIMED` in `worker.py` (initial commit)

| Field | Detail |
| :--- | :--- |
| Claim | Above degree-dependent `L` caps (6–14 in `A`, 9–15 in `B`), no trace −2 Pisot unit exists. |
| Used in | `--caps-mode certified` for `t <= 11` (item `A.1` dominates for `t=12..17`). |
| Read | `muse-resume/handoff_verify2/caps/REPORT.md` (marked all 9 caps "unproven as stated"); source `analysis/subagent1_cap_lp.py`. |
| Replacement | Found `2026-12-22` during `A.1` review; replaced by 81 exact certificates for `t=2..11` in `analysis/astra/caps_low_witnesses.json` (`worker.py` unchanged). |
| Check | `python3 analysis/astra/caps_check.py low` |
| Status | Original unproven; replacement (by Fable with ASTRA's optimizer) **not independently reviewed** ([`reviews/A1_astra_L_caps.md`](reviews/A1_astra_L_caps.md)). |

![The older claimed caps on the exclusion map](images/exclusions/claimed-caps.png)

![The 81 certificates that replace them](images/exclusions/low-t-certs.png)

### A.11 ASTRA endpoint-first integer cut & parity rule (`B1`) — commit `e54d1da` (no PR)

| Field | Detail |
| :--- | :--- |
| Claim | In `B1` with 2–4 unknown coefficients, every integer `Q(0)` in a certified interval is tested with endpoint mass `>= 2/\|Q(0)\|` (even) or `1/\|Q(0)\|` (odd) charged against `F`. |
| Used in | `enum_q` `v0.6` (`e54d1da`), default on in `B1` (`ep_on`; `ENUM_Q_EP_CUT=0` disables). |
| Read | [`docs/ASTRA-tree.md`](ASTRA-tree.md), [`docs/ASTRA-Round-2.md`](ASTRA-Round-2.md) §4, and `ep_cf_` / "endpoint-first 1D integer" in `enum_q.c`. |
| Evidence | ASTRA's `cut.cjs` only; float C version unreviewed. Found `2026-12-22` during `A.5` review (2 `t=11` survivors already certified empty are no longer printed). |
| Status | **Not reviewed.** |

![Where the endpoint-first cut acts: case B1 (lit)](images/exclusions/cut-b1.png)

### A.12 Leaf test with double-precision discriminant — commit `c0ec25f` (`enum_q` `v0.3`)

| Field | Detail |
| :--- | :--- |
| Claim | Whole-polynomial AM-GM leaf bound `lb` using `disc(Q)` may reject $Q$ when `lb > F0 (1 + 1e-7)`. |
| Used in | Every non-RAW leaf (step 4 of `rec` in `enum_q.c`); feeds `lf_reject`. |
| Gap found (`2026-12-22`) | Double-precision discriminant error exceeds margin from `t=14` (rejected 6 real `L=1` trace `+1` units at `t=15..17`, and 1/212 real polys at `t=14`; at `t <= 12` error `<= 13%` of margin; at `t=13` up to `78%` on real polys / `24%` on survivors — measured, not proved). |
| Check | `python3 analysis/astra/leaf_check.py` |
| Fix & second review | [`PR #173`](https://github.com/d-day/pisot-search/pull/173) (Fable design, Sonnet 5.5 code) recomputes any double-rejected leaf with a certified integer upper bound on `log\|disc Q\|` (primes `< 2^62`, Garner mixed radix; [`reviews/A12_leaf_exact_discriminant.md`](reviews/A12_leaf_exact_discriminant.md)). Claude Opus found no soundness defect ([comment](https://github.com/d-day/pisot-search/pull/173#issuecomment-7979169032)). |
| Open | Zero `t >= 14` search results existed on `2026-12-23` (only `A17 δ=1 L=1` verifier tests), so no `t >= 14` reruns needed; `t=13` stays measured not proved, and other double-precision leaf steps / `smode` remain uncovered. |
| Status | **Fix merged & second-reviewed**; `t=13` proof and other leaf double steps remain open ([`reviews/A5_integer_lattice_tail.md`](reviews/A5_integer_lattice_tail.md)). |

### A.13 Root-bound caps below ASTRA's — [`PR #146`](https://github.com/d-day/pisot-search/pull/146)

| Field | Detail |
| :--- | :--- |
| Claim | 15 more `(t, case, L)` cells at `t=14..17` hold no trace −2 Pisot unit across all `A_1` and vanishing patterns, via 140 rational certificates. |
| Used in | `ROOT_EXCL_L` in `worker.py` (merged `2026-12-22` with Drew's approval; brings skips to 93 of 263). |
| Read | [`analysis/root_caps/DERIVATION.md`](../analysis/root_caps/DERIVATION.md) and [`analysis/root_caps/README.md`](../analysis/root_caps/README.md). |
| Check | `python3 analysis/root_caps/check_caps.py witnesses`, `kernel`, `premises`. |
| New math | Exact resultant-square identity and pair-reduced energy (used in 94 of 140 certs; `A.1` uses neither). |
| Status | **Not reviewed** (written by Fable; needs independent reviewer; requested from ASTRA in [`docs/ASTRA_REVIEW_ROOT_CAPS.md`](ASTRA_REVIEW_ROOT_CAPS.md)). |

![Where the root-bound caps sit on the exclusion map (ringed: the 15 squares they added)](images/exclusions/root-caps.png)

## B. Proposed, not used yet

Review before enabling any of these on proof nodes.

| Item | What to review | Read |
| :--- | :--- | :--- |
| ASTRA integer walk ([`PR #71`](https://github.com/d-day/pisot-search/pull/71), archive [`PR #67`](https://github.com/d-day/pisot-search/pull/67)) | Premises (`Foundations.md`, `Methods.md`, `kernel.md` in `ASTRA-batch1.zip`), corrected `independent.py`, `+1` budget margin | `docs/ASTRA_WALK.md` on `#71` branch |
| Cube-pair cut ([`PR #43`](https://github.com/d-day/pisot-search/pull/43)) | The cut itself and how to make it exact (currently float `-1e-5` margin) | `analysis/cube-pair/astra/ASTRA-central.md` |
| `TP_FAST` ([`PR #42`](https://github.com/d-day/pisot-search/pull/42)) | Whether looser double rounding preserves tail-penalty validity | PR description and `enum_q.c` diff comment |
| Trace −3 piggyback ([`PR #60`](https://github.com/d-day/pisot-search/pull/60)) | Claim that trace −3 search space is a subset of trace −2 per cell | `docs/TRACE3_PIGGYBACK.md` |
| Claude pruning proofs ([`PR #14`](https://github.com/d-day/pisot-search/pull/14)) | Draft proofs including non-unit sign choice | [`docs/CLAUDE_PRUNING_PROPOSALS.md`](CLAUDE_PRUNING_PROPOSALS.md) |

## C. Results not used by the search

Lower priority: unrefereed analytic results that do not feed production search skips.

| Item | Reference | Note |
| :--- | :--- | :--- |
| Prime-product results & all-Pisot degree lower bound | [`PR #3`](https://github.com/d-day/pisot-search/pull/3), [`docs/ASTRA_RESULTS.md`](ASTRA_RESULTS.md) §1–3 | Analytic results only. |
| Centered-conjugate expansion & Blaschke bound | [`PR #5`](https://github.com/d-day/pisot-search/pull/5), [`docs/ASTRA-Round-2.md`](ASTRA-Round-2.md) §1 | Analytic results only. |
| Endpoint-first search tree | Commit `b8ad01c`, [`docs/ASTRA-tree.md`](ASTRA-tree.md) | Write-up calls it an experiment, but `e54d1da` shipped it into `enum_q`; tracked as `A.11` above. |

## Review log

Chronological record of completed reviews and outcomes.

| Date | Item | Reviewer | Outcome | Link |
| :--- | :--- | :--- | :--- | :--- |
| `2026-12-22` | `A.2` ASTRA exact verifier | Fable | No gap found; 2 assertion checks hardened; second reviewer wanted. | [`reviews/A2_astra_exact_verifier.md`](reviews/A2_astra_exact_verifier.md) |
| `2026-12-22` | `A.1` ASTRA whole-branch `L` caps | Fable | No gap found; uncovered unproven `t <= 11` caps (`A.10`) and built 81 replacement certs; second reviewer wanted. | [`reviews/A1_astra_L_caps.md`](reviews/A1_astra_L_caps.md) |
| `2026-12-22` | `A.4` `L = 1` uniqueness | Fable | No gap found; re-enumerated all 16,085 cases; second reviewer wanted. | [`reviews/A4_L1_uniqueness.md`](reviews/A4_L1_uniqueness.md) |
| `2026-12-22` | `A.3` ASTRA endpoint-dual (`B1`) | Fable | No gap found across 28,395 calls; rounding far below margin; second reviewer wanted. | [`reviews/A3_endpoint_dual.md`](reviews/A3_endpoint_dual.md) |
| `2026-12-22` | `A.7` MUSE Φ₃ forced `Q(1) = 0` | Fable | **Gap found:** wrong constant fixed in `PR #128`; 25 of 98 slices rerun (0 $Q$), 73 open. | [`reviews/A7_phi3_forced_q1.md`](reviews/A7_phi3_forced_q1.md) |
| `2026-12-22` | `A.8` ASTRA mass-moment prune | Fable | No gap in argument; float margins measured, not proved. | [`reviews/A8_astra_mass_moment.md`](reviews/A8_astra_mass_moment.md) |
| `2026-12-22` | `A.5` Integer-lattice tail | Fable | No gap in lattice step given `A.6` (31,849 nodes verified); **found `A.12` leaf gap (`t >= 15` losses)** and missing `A.11`; second reviewer wanted. | [`reviews/A5_integer_lattice_tail.md`](reviews/A5_integer_lattice_tail.md) |
| `2026-12-23` | `A.12` Leaf test discriminant | Fable (design), Sonnet 5.5 (code) | Fixed in `PR #173` (certified integer upper bound on double rejections); `t >= 14` check & second reviewer tracked above. | [`reviews/A12_leaf_exact_discriminant.md`](reviews/A12_leaf_exact_discriminant.md) |
