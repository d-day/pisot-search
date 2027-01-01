# Codenames

> [!NOTE]
> **TL;DR:** Each codename groups one feature's code, switches, PRs and reviews under a name that is easy to remember.
> Codenames live in docs, PR titles, labels, review file names and the names of the search switches.
> Ledger fields, pinned files and code identifiers keep their names.

## How codenames work

A codename is an alias, not a rename of the code.\
The review item number (`A.2`, `A.9`) stays as a second ID, because many reviews already cite it.

- **Safe to rename:** doc headings, PR titles, labels, and script or folder names after checking their links and hash lists.
- **Renamed with both names kept:** the search switches below. `enum_q.c` reads the new name first and the old one when the new is unset; `job.py` warns when it is given an old name.
- **Never renamed:** `worker.py` constants, identifiers in `enum_q.c` and verifier code, ledger fields, and pinned files.
- **Records:** the pipeline records and checks switches under their old names, so saved research identities and proof-work refusals are unchanged.
- **Precedent:** cellblock (PR `#949`) renamed docs, scripts and a hash list, and kept `COORD_EXCL_L`.
- **Stay descriptive:** wherever a codename heads a table row or a heading, put the descriptive name and the standard mathematical terms next to it.

## Switch names

Each renamed switch keeps its old name as an alias. Update a node before you give it a new name: a node on older code ignores the new name and searches without that setting.

| Codename | New name | Old name |
|---|---|---|
| elbowroom | `ENUM_Q_ELBOWROOM` | `ENUM_Q_VB` |
| elbowroom | `ENUM_Q_ELBOWROOM_TAIL` | `ENUM_Q_TAIL` |
| elbowroom | `ENUM_Q_ELBOWROOM_TAIL_MIN_W` | `ENUM_Q_TP_MIN_W` |
| elbowroom | `ENUM_Q_ELBOWROOM_TAIL_FAST` | `ENUM_Q_TP_FAST` |
| elbowroom | `ENUM_Q_ELBOWROOM_TOEP_GATE` | `ENUM_Q_TOEP_GATE` |
| elbowroom | `ENUM_Q_ELBOWROOM_TZ_EXACT` | `ENUM_Q_TZ_EXACT` |
| elbowroom | `ENUM_Q_ELBOWROOM_LAT` | `ENUM_Q_LAT` |
| elbowroom | `ENUM_Q_ELBOWROOM_LAT_U` | `ENUM_Q_LAT_U` |
| elbowroom | `ENUM_Q_ELBOWROOM_LAT_QUAD` | `ENUM_Q_LAT_QUAD` |
| elbowroom | `ENUM_Q_ELBOWROOM_LAT_SLACK` | `ENUM_Q_LAT_SLACK` |
| elbowroom | `ENUM_Q_ELBOWROOM_LAT_BUDGET` | `ENUM_Q_LAT_BUDGET` |
| weigh-in | `ENUM_Q_WEIGHIN` | `ENUM_Q_ASTRA` |
| weigh-in | `ENUM_Q_WEIGHIN_BUDGET` | `ENUM_Q_ASTRA_BUDGET` |
| weigh-in | `ENUM_Q_WEIGHIN_MIN_N` | `ENUM_Q_ASTRA_MIN_N` |
| weigh-in | `ENUM_Q_WEIGHIN_RATIO` | `ENUM_Q_ASTRA_RATIO` |
| bookends | `ENUM_Q_BOOKENDS_EP_CUT` | `ENUM_Q_EP_CUT` |
| bookends | `ENUM_Q_BOOKENDS_DUAL` | `ENUM_Q_ENDPOINT_DUAL` |
| twin-pair | `ENUM_Q_TWINPAIR_ALIVE` | `ENUM_Q_A1B0_ALIVE` |
| last-look | `ENUM_Q_LASTLOOK_FACTORED` | `ENUM_Q_LEAF_FACTORED` |
| last-look | `ENUM_Q_LASTLOOK_EXACT` | `ENUM_Q_LF_EXACT` |

- **Born with a codename:** `ENUM_Q_BOUNCER_EXACT` (bouncer, issue #1011) has no old name.
- **Kept:** the `ENUM_Q_CUBE_PAIR*` switches already carry their codename. `ENUM_Q_F` and `ENUM_Q_S` (the fixed-factor search) have no codename yet.

## Registry

One row per codename.\
Details for each follow the table.

| Codename | Meaning | Terms |
|---|---|---|
| cellblock | Closed cells skipped | Root-coordinate certificates, resultant bound |
| tollbooth | CI run-time page | None (tooling) |
| looking-glass | Companion search, closed | Companion polynomial enumeration |
| one-and-done | Skip every `L = 1` cell | Leading coefficient one |
| no-fly-zone | Ceilings on `L` | Leading-coefficient caps, root bounds |
| backbone | Derivative-chain tree | Rolle condition, derivative sign patterns |
| twin-pair | Shared `A1`/`B0` tree | None (search engineering) |
| last-look | Leaf root-spacing tests | Discriminant bound, AM–GM |
| elbowroom | Root-crowding energy bounds | Energy-LP, Toeplitz, Verblunsky, lattice tail |
| bookends | Endpoint and parity cuts | `P(±1)`, parity, Φ₃ forcing |
| weigh-in | Root-weight check, `L ≥ 7` | Mass-moment bound, residue measure |
| cube-pair | Endpoint pair under many bounds | Cube-root factor orders, energy bounds |
| bouncer | Cheap survivor filters | AM–GM prefilter, Φ₃ integrality |
| deadlift | Exact survivor walk | Residue-simplex walk, exact rationals |
| bordercontrol | Exact root count | Schur–Cohn recursion |
| shrinkwrap | LLL box search | LLL reduction, branch and bound |
| cellblock-warden | Certificates for cellblock | Resultant certificates, Sturm sequences |
| sidequest | Non-unit search | Non-unit Pisot, `\|c_0\| ≥ 2` |
| plus-one | Trace −1, degrees 16–17 | Winding number, coprime pairs, Sturm |

The review item for each codename (`A.n`, `B`, `C.1`) is in its section below.

## Skipping whole cells

These decide before any search which cells never run.\
cellblock, listed above, is the newest of them.

### one-and-done

When `Q`'s leading coefficient `L` is 1, the problem can be solved by hand.\
The only answers are already known, so no cell with `L = 1` is searched.

- **Terms:** leading coefficient one; uniqueness by exhaustive enumeration (`cyclo2.py`, 16,085 cases).
- **Code:** `worker.py` searches `L ≥ 2` only.
- **History:** PR `#5`, §3.
- **Review:** `A.4`, reviewed by Fable.

### no-fly-zone

Proven ceilings on `L` for each row and case.\
Above the ceiling a cell provably holds no Pisot polynomial, so it is skipped.

- **Terms:** leading-coefficient caps, root bounds, whole-branch exclusion.
- **Code:** `CLAIMED`, `ASTRA_EXCL_L` and `ROOT_EXCL_L` in `muse-resume/pipeline/worker.py`; proofs for the root-bound caps in `analysis/root_caps/`.
- **Older claimed caps:** `CLAIMED`, the only caps for `t ≤ 11`; the original claim is unproven and certificates replace it (`A.10`).
- **ASTRA caps:** 78 of 263 tasks at `t = 12–17`; PR `#7`, reviewed by Fable (`A.1`).
- **Root-bound caps:** 15 more tasks at `t = 14–17`; PR `#146`, not reviewed (`A.13`).
- **Proof path:** these are caps under PROOF-PATH, and the switch names stay as they are.

## Building the tree

These run inside `enum_q.c` while it fills in `Q` one coefficient at a time.\
All code named here is in `muse-resume/pipeline/enum_q.c`.

### backbone

At each step it checks that `Q`'s derivatives could still have all their roots in the allowed range.\
Every other tree cut is added on top of it.

- **Terms:** Rolle condition on successive derivatives, sign patterns at critical points, real-rootedness on `[0, 4]`.
- **Code:** `rec()`, `mode_whole_lb()`, `cur_q0_floor` and `cur_q4_floor`; `ENUM_Q_MODE=RAW` keeps only this.
- **History:** commits `72b0c07`, `6cda40a`, `c0ec25f`.
- **Review:** `A.14` in [FABLE_REVIEW.md](FABLE_REVIEW.md).

### twin-pair

Cases `A1` and `B0` build almost the same tree, so they share one search.\
`A1` runs the tree, and `B0` filters its output instead of searching again.

- **Terms:** none; this is search engineering, not a mathematical cut.
- **Code:** `MODE_A1B0` in `enum_q.c` and `_enum_q_mode` in `q_search.py`.
- **Review:** `A.17`.

### last-look

A final whole-polynomial check before a candidate leaves the tree.\
It tests whether the roots are spread far enough apart to be possible.

- **Terms:** discriminant lower bound, AM–GM inequality on root gaps.
- **Code:** step 4 of `rec()`, `leaf_ld_certified` (exact discriminant bound) and `lf_reject` (factored test).
- **Switch:** `ENUM_Q_LEAF_FACTORED=0` turns off the factored test.
- **History:** `enum_q` v0.3, v0.4 and v0.9 (PR `#173`).
- **Review:** `A.12` (reviewed) and `A.15` (not reviewed).

### elbowroom

Roots repel each other, and a fixed energy budget limits how tightly they can crowd.\
The lattice tail asks whether any integer finish of a partial `Q` still fits the budget.

- **Terms:** energy-LP (Fekete/Smyth-type kernels), Toeplitz (Carathéodory) feasibility, Verblunsky coefficients, Levinson recursion, Hausdorff moment conditions, integer-lattice tail.
- **Code:** `vb_prepare`, `ck_c_interval`, `vb_ck_mode_lb`, `vb_levinson`, `vb_toep_mode_lb`, `tp_node_prepare`, `tp_pen`; lattice tail `lat_prune`, `lat_dfs`, `lat_check_leaf`.
- **Switches:** `ENUM_Q_VB`, `ENUM_Q_TAIL`, `ENUM_Q_LAT`, `ENUM_Q_TP_FAST`.
- **History:** PR `#1` (v0.4/v0.5), PR `#20` (lattice tail), PR `#42` (double tail penalty, on since 2026-12-28; `ENUM_Q_TP_FAST=0` turns it off).
- **Review:** `A.6` (not reviewed) and `A.5` (reviewed, needs `A.6`).

### bookends

`Q`'s values at the two ends of its range encode `P(1)` and `P(−1)`.\
Facts about whole numbers and even or odd values there rule out branches.

- **Terms:** endpoint values `P(1)`, `P(−1)`, parity mod 2, cyclotomic factor Φ₃, endpoint dual.
- **Code:** endpoint-first `ep_cf_`, `ep_ready_`; endpoint-dual `ed_init`, `ed_prepare`, `ed_cut`; Φ₃ `phi3_forces_q1_zero`, `force_q1_zero`; parity `par_B0`.
- **Switches:** `ENUM_Q_EP_CUT`, `ENUM_Q_ENDPOINT_DUAL`.
- **Where:** mostly case `B1`; the parity rule acts on `B0`.
- **Review:** `A.3`, `A.7`, `A.11`, `A.16`.

### weigh-in

For `L ≥ 7` only, it checks whether the weights carried by the roots can still add up correctly.

- **Terms:** mass-moment bound; the masses are residues of a partial-fraction measure, `μ_m = Σ r_ζ ζ^m`.
- **Code:** `astra_mode_prune`, `astra_dfs`; switch `ENUM_Q_ASTRA`.
- **History:** commit `55702cd`.
- **Review:** `A.8`, reviewed once.

### cube-pair

It requires one pair of integers, `Q(0)` and `Q(1)`, to satisfy several energy bounds at once.\
It acts on `B1` and on the shared `A1B0` tree, at `t = 13–17` and `L` from 4 to 8.

- **Terms:** ASTRA's cube-pair test; both cube-root factor orders; one integer pair `Q(0)`, `Q(1)` across several energy bounds.
- **Code:** `cp_prepare`, `cp_cut` (`B1`, on since `ENUM_Q_VERSION = 2`); `A1B0` cut via `ENUM_Q_CUBE_PAIR_A`, on since version 7.
- **Rollback:** `ENUM_Q_CUBE_PAIR_A=0` turns off the `A1B0` cut.
- **History:** PRs `#43`, `#107`; evidence in `analysis/cube-pair/README.md`.
- **Review:** section B of [FABLE_REVIEW.md](FABLE_REVIEW.md) and [T1_tp_fast_and_cube_pair_replay.md](reviews/T1_tp_fast_and_cube_pair_replay.md).

## Settling survivors

These four run after the tree search, on each candidate `Q` it emits.\
They run in order: bouncer, then deadlift, then bordercontrol or shrinkwrap for what is left.

### bouncer

Cheap exact checks that throw out impossible candidates before the expensive tests run.

- **Terms:** AM–GM prefilter, Φ₃ integrality bound.
- **Code:** `prefilter_rejects`, `whole_lb`, `amgm_filter` and `phi3_integrality_lb` in `muse-resume/pipeline/q_search.py`.
- **History:** commit `e480efc`, PR `#696`.
- **Review:** `A.18` in [FABLE_REVIEW.md](FABLE_REVIEW.md), not reviewed.
- **Gap:** the prefilter's float rejection is unproven outside a `1e-9` band (issue #1011). `ENUM_Q_BOUNCER_EXACT=1` makes it a proposal that the exact comparison confirms (research, off by default).

### deadlift

For each surviving `Q`, it proves in exact fractions that no matching `P` exists.\
It settles over 99% of survivors in milliseconds; the fast walk is a faster engine for the same proof.

- **Terms:** ASTRA residue-simplex walk, exact rational arithmetic.
- **Code:** `analysis/astra/verify.py` and `astra_exact` in `muse-resume/pipeline/pisot_solver.py`.
- **Switches:** `STAGE1_ASTRA`, `PISOT_ASTRA_CAP`; the fast walk is chosen by `PISOT_TEST_WALK` in test runs.
- **History:** PR `#3`; fast walk in [ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md).
- **Review:** `A.2`, reviewed once ([deadlift_A2_astra_exact_verifier.md](reviews/deadlift_A2_astra_exact_verifier.md)).

### bordercontrol

For what deadlift leaves, it builds each possible `P` and counts its roots outside the unit circle exactly.\
A Pisot polynomial has exactly one root there, so any other count rules the candidate out.

- **Terms:** Schur–Cohn recursion (exact root count in the unit disc), Pisot condition.
- **Method:** Schur–Cohn gives the exact count, and a 60-digit root check confirms it.
- **Code:** `decide_astra_candidates` and `roots_outside_unit_circle` in `muse-resume/pipeline/pisot_solver.py`.
- **History:** PR `#103`.
- **Review:** `A.9` (same-model review in [A6_A9_same_model_review.md](reviews/A6_A9_same_model_review.md)).

### shrinkwrap

The fallback for the hardest survivors.\
LLL shrinks the box of possible integer coefficients of `P`, then a branch-and-bound walk searches that box.

- **Terms:** LLL lattice basis reduction, branch and bound.
- **Code:** `method='lll'` in `muse-resume/pipeline/pisot_solver.py`; the C loop is `muse-resume/pipeline/bb_walk.c`.
- **Switches:** `PISOT_INLINE_LLL_NODES` and `STAGE2_INLINE_LLL`, read in `worker.py` and `q_search.py`.
- **History:** commit `e480efc`, PRs `#148`, `#150`, `#156`, `#682`.
- **Review:** `A.19`; the C loop is reviewed ([shrinkwrap_V1_verifier_c_loop.md](reviews/shrinkwrap_V1_verifier_c_loop.md)), the outer setup is not.

## Not in the proof yet

These are built or proposed, but no certified row depends on them.

### cellblock-warden

The tools that search for and check the root-coordinate certificates behind cellblock's closures.\
The search proposes certificates, and a separate checker confirms each one exactly.

- **Terms:** resultant lower bound, interlacing roots, Sturm sequences, exact rational certificates.
- **Code:** `rust/certsearch/` (search, with `claims.py`), `rust/certcheck/` and `rust/certcheck-fast/` (checkers); derivation in `analysis/root_coordinate_cuts/`.
- **History:** PRs `#184`, `#258`, `#215`.
- **Review:** section B of [FABLE_REVIEW.md](FABLE_REVIEW.md); the closures it made are imported through [cellblock](reviews/CELLBLOCK.md).

### sidequest

The search for polynomials whose constant term is not ±1.\
The full theorem needs it, and it has not been started at scale.

- **Terms:** non-unit Pisot polynomials, constant term `|c_0| ≥ 2`.
- **Code:** `muse-resume/pipeline/branch_b.py` (pilot, with conditional bounds flagged); report in `muse-resume/handoff_verify2/nonunit/REPORT.md`.
- **Size:** the raw tree is `10^28` to `10^37` nodes per cell (PR `#876`).
- **Review:** section B, "Non-unit branch" (`#295`); the `c_1` windows and the `c_0 ≤ −10` kill are unverified.

### plus-one

Extends the trace −1 result from degree 15 to degrees 16 and 17, for units and non-units.\
It pads `P` to degree 19 and tests pairs of degree-9 polynomials.

- **Terms:** padding to degree 19, winding number (argument principle), coprime pairs, Sturm sequences.
- **Code:** `analysis/degree16-extension/` (`enumN.c`, `filtN.py`, `pairsN.py`).
- **Result:** 832,197 pairs tested; 2 survive, `P₁` at degree 16 and a new trace −1 Pisot unit `P17` at degree 17.
- **Review:** `C.1`, not reviewed; an independent replication is wanted.
