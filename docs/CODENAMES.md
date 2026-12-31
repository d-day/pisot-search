# Codenames

> [!NOTE]
> **TL;DR:** Each codename groups one feature's code, switches, PRs and reviews under a name that is easy to remember.
> Codenames live in docs, PR titles and labels only.
> Code, switches, ledger fields and pinned files keep their names.

## How codenames work

A codename is an alias, not a rename of the code.\
The review item number (`A.2`, `A.9`) stays as a second ID, because many reviews already cite it.

- **Safe to rename:** doc headings, PR titles, labels, and script or folder names after checking their links and hash lists.
- **Never renamed:** environment variables, `worker.py` constants, `enum_q.c` and verifier code, ledger fields, and pinned files.
- **Precedent:** cellblock (PR `#949`) renamed docs, scripts and a hash list, and kept `COORD_EXCL_L`.

## Registry

One row per codename.\
Details for each follow the table.

| Codename | Feature | Item |
|---|---|---|
| cellblock | Closed cells skipped | `COORD_EXCL_L` |
| tollbooth | CI run-time page | `checks/tollbooth.py` |
| looking-glass | Companion search (closed) | PRs `#864`, `#865`, `#871` |
| one-and-done | Skip every `L = 1` cell | `A.4` |
| no-fly-zone | Ceilings on `L` | `A.1`, `A.10`, `A.13` |
| backbone | Derivative-chain tree | `A.14` |
| twin-pair | Shared `A1`/`B0` tree | `A.17` |
| last-look | Leaf root-spacing tests | `A.12`, `A.15` |
| elbowroom | Root-crowding energy bounds | `A.5`, `A.6` |
| bookends | Endpoint and parity cuts | `A.3`, `A.7`, `A.11`, `A.16` |
| weighin | Root-weight check, `L ≥ 7` | `A.8` |
| cube-pair | Paired root-site cut | PRs `#43`, `#107` |
| bouncer | Cheap survivor filters | `A.18` |
| deadlift | Exact survivor walk | `A.2` |
| bordercontrol | Exact root count | `A.9` |
| shrinkwrap | LLL box search | `A.19` |
| cellblock-warden | Certificate factory for cellblock | `B` |
| sidequest | Non-unit search | `B`, PR `#295` |
| plusone | Trace −1 at degrees 16, 17 | `C.1` |

## Skipping whole cells

These decide before any search which cells never run.\
cellblock, listed above, is the newest of them.

### one-and-done

When `Q`'s leading coefficient `L` is 1, the problem can be solved by hand.\
The only answers are already known, so no cell with `L = 1` is searched.

- **Code:** `worker.py` searches `L ≥ 2` only.
- **History:** PR `#5`, §3.
- **Review:** `A.4`, reviewed by Fable.

### no-fly-zone

Proven ceilings on `L` for each row and case.\
Above the ceiling a cell provably holds no Pisot polynomial, so it is skipped.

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

- **Code:** `rec()`, `mode_whole_lb()`, `cur_q0_floor` and `cur_q4_floor`; `ENUM_Q_MODE=RAW` keeps only this.
- **History:** commits `72b0c07`, `6cda40a`, `c0ec25f`.
- **Review:** `A.14` in [FABLE_REVIEW.md](FABLE_REVIEW.md).

### twin-pair

Cases `A1` and `B0` build almost the same tree, so they share one search.\
`A1` runs the tree, and `B0` filters its output instead of searching again.

- **Code:** `MODE_A1B0` in `enum_q.c` and `_enum_q_mode` in `q_search.py`.
- **Review:** `A.17`.

### last-look

A final whole-polynomial check before a candidate leaves the tree.\
It tests whether the roots are spread far enough apart to be possible.

- **Code:** step 4 of `rec()`, `leaf_ld_certified` (exact discriminant bound) and `lf_reject` (factored test).
- **Switch:** `ENUM_Q_LEAF_FACTORED=0` turns off the factored test.
- **History:** `enum_q` v0.3, v0.4 and v0.9 (PR `#173`).
- **Review:** `A.12` (reviewed) and `A.15` (not reviewed).

### elbowroom

Roots repel each other, and a fixed energy budget limits how tightly they can crowd.\
The lattice tail asks whether any integer finish of a partial `Q` still fits the budget.

- **Code:** `vb_prepare`, `ck_c_interval`, `vb_ck_mode_lb`, `vb_levinson`, `vb_toep_mode_lb`, `tp_node_prepare`, `tp_pen`; lattice tail `lat_prune`, `lat_dfs`, `lat_check_leaf`.
- **Switches:** `ENUM_Q_VB`, `ENUM_Q_TAIL`, `ENUM_Q_LAT`, `ENUM_Q_TP_FAST`.
- **History:** PR `#1` (v0.4/v0.5), PR `#20` (lattice tail), PR `#42` (double tail penalty, on since 2026-12-28; `ENUM_Q_TP_FAST=0` turns it off).
- **Review:** `A.6` (not reviewed) and `A.5` (reviewed, needs `A.6`).

### bookends

`Q`'s values at the two ends of its range encode `P(1)` and `P(−1)`.\
Facts about whole numbers and even or odd values there rule out branches.

- **Code:** endpoint-first `ep_cf_`, `ep_ready_`; endpoint-dual `ed_init`, `ed_prepare`, `ed_cut`; Φ₃ `phi3_forces_q1_zero`, `force_q1_zero`; parity `par_B0`.
- **Switches:** `ENUM_Q_EP_CUT`, `ENUM_Q_ENDPOINT_DUAL`.
- **Where:** mostly case `B1`; the parity rule acts on `B0`.
- **Review:** `A.3`, `A.7`, `A.11`, `A.16`.

### weighin

For `L ≥ 7` only, it checks whether the weights carried by the roots can still add up correctly.

- **Code:** `astra_mode_prune`, `astra_dfs`; switch `ENUM_Q_ASTRA`.
- **History:** commit `55702cd`.
- **Review:** `A.8`, reviewed once.

### cube-pair

It tests two root sites together and cuts branches that no pair of values can satisfy.\
It acts on `B1` and on the shared `A1B0` tree, at `t = 13–17` and `L` from 4 to 8.

- **Code:** `cp_prepare`, `cp_cut` (`B1`, on since `ENUM_Q_VERSION = 2`); `A1B0` cut via `ENUM_Q_CUBE_PAIR_A`, on since version 7.
- **Rollback:** `ENUM_Q_CUBE_PAIR_A=0` turns off the `A1B0` cut.
- **History:** PRs `#43`, `#107`; evidence in `analysis/cube-pair/README.md`.
- **Review:** section B of [FABLE_REVIEW.md](FABLE_REVIEW.md) and [T1_tp_fast_and_cube_pair_replay.md](reviews/T1_tp_fast_and_cube_pair_replay.md).

## Settling survivors

These four run after the tree search, on each candidate `Q` it emits.\
They run in order: bouncer, then deadlift, then bordercontrol or shrinkwrap for what is left.

### bouncer

Cheap exact checks that throw out impossible candidates before the expensive tests run.

- **Code:** `prefilter_rejects`, `whole_lb`, `amgm_filter` and `phi3_integrality_lb` in `muse-resume/pipeline/q_search.py`.
- **History:** commit `e480efc`, PR `#696`.
- **Review:** `A.18` in [FABLE_REVIEW.md](FABLE_REVIEW.md), not reviewed.

### deadlift

For each surviving `Q`, it proves in exact fractions that no matching `P` exists.\
It settles over 99% of survivors in milliseconds; the fast walk is a faster engine for the same proof.

- **Code:** `analysis/astra/verify.py` and `astra_exact` in `muse-resume/pipeline/pisot_solver.py`.
- **Switches:** `STAGE1_ASTRA`, `PISOT_ASTRA_CAP`; the fast walk is chosen by `PISOT_TEST_WALK` in test runs.
- **History:** PR `#3`; fast walk in [ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md).
- **Review:** `A.2`, reviewed once ([A2_astra_exact_verifier.md](reviews/A2_astra_exact_verifier.md)).

### bordercontrol

For what deadlift leaves, it builds each possible `P` and counts its roots outside the unit circle exactly.\
A Pisot polynomial has exactly one root there, so any other count rules the candidate out.

- **Method:** Schur–Cohn, an exact count of roots inside a circle, plus a 60-digit root check.
- **Code:** `decide_astra_candidates` and `roots_outside_unit_circle` in `muse-resume/pipeline/pisot_solver.py`.
- **History:** PR `#103`.
- **Review:** `A.9` (same-model review in [A6_A9_same_model_review.md](reviews/A6_A9_same_model_review.md)).

### shrinkwrap

The fallback for the hardest survivors.\
LLL shrinks the box of possible integer coefficients of `P`, then a branch-and-bound walk searches that box.

- **Code:** `method='lll'` in `muse-resume/pipeline/pisot_solver.py`; the C loop is `muse-resume/pipeline/bb_walk.c`.
- **Switches:** `PISOT_INLINE_LLL_NODES` and `STAGE2_INLINE_LLL`, read in `worker.py` and `q_search.py`.
- **History:** commit `e480efc`, PRs `#148`, `#150`, `#156`, `#682`.
- **Review:** `A.19`; the C loop is reviewed ([V1_verifier_c_loop.md](reviews/V1_verifier_c_loop.md)), the outer setup is not.

## Not in the proof yet

These are built or proposed, but no certified row depends on them.

### cellblock-warden

The tools that search for and check the root-coordinate certificates behind cellblock's closures.\
The search proposes certificates, and a separate checker confirms each one exactly.

- **Code:** `rust/certsearch/` (search, with `claims.py`), `rust/certcheck/` and `rust/certcheck-fast/` (checkers); derivation in `analysis/root_coordinate_cuts/`.
- **History:** PRs `#184`, `#258`, `#215`.
- **Review:** section B of [FABLE_REVIEW.md](FABLE_REVIEW.md); the closures it made are imported through [cellblock](reviews/CELLBLOCK.md).

### sidequest

The search for polynomials whose constant term is not ±1.\
The full theorem needs it, and it has not been started at scale.

- **Code:** `muse-resume/pipeline/branch_b.py` (pilot, with conditional bounds flagged); report in `muse-resume/handoff_verify2/nonunit/REPORT.md`.
- **Size:** the raw tree is `10^28` to `10^37` nodes per cell (PR `#876`).
- **Review:** section B, "Non-unit branch" (`#295`); the `c_1` windows and the `c_0 ≤ −10` kill are unverified.

### plusone

Extends the trace −1 result from degree 15 to degrees 16 and 17, for units and non-units.\
It pads `P` to degree 19 and tests pairs of degree-9 polynomials.

- **Code:** `analysis/degree16-extension/` (`enumN.c`, `filtN.py`, `pairsN.py`).
- **Result:** 832,197 pairs tested; 2 survive, `P₁` at degree 16 and a new trace −1 Pisot unit `P17` at degree 17.
- **Review:** `C.1`, not reviewed; an independent replication is wanted.
