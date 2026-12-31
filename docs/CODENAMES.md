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
| bouncer | Cheap survivor filters | `A.18` |
| deadlift | Exact survivor walk | `A.2` |
| bordercontrol | Exact root count | `A.9` |
| shrinkwrap | LLL box search | `A.19` |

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
