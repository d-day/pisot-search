# Plan for the t=14 row, from the Fable audit

**Status: a plan only.\
Nothing in it has been run, and nothing in it is switched on.**

**Settings are still being evaluated.\
The numbers and the order of steps below may change once the Step 1 measurement is in.**

This records the audit that `math-fable` made on 2026-12-25.\
It looks at the cuts and optimisations that could finish the `t = 14` row (`d = 30..32`) in 2 to 4 days on the current fleet.\
`t = 15` (`d = 32..34`) is covered only where it changes the `t = 14` plan.

## What this plan is for

The `t = 14` row is the next row of the search that is not computed.\
The question is whether the current nodes can finish it in 2 to 4 days, and which cuts get it there.

The fleet offers about 7,300 to 14,600 core-hours in that window.\
Under the production caps (`ASTRA_EXCL_L` and `ROOT_EXCL_L`), `t = 14` and `t = 15` together were estimated at about 17T to 45T nodes.\
At the `t = 13` rate of about 134,000 nodes per second per core, that is roughly 35,000 to 95,000 core-hours.

## Answer in short

`t = 14` fits in the window.\
`t = 15` is undecided: about 3 to 4 days is plausible but not established.

- **`t = 14`, closures only:** 2,500 to 5,500 core-hours.
- **`t = 14`, with level-1 and level-2 prefix exclusions:** 400 to 2,700 core-hours.
- **Wall time:** about 1 to 1.5 days on closures alone, and under 1 day with prefix exclusions.
- **Basis:** these ranges stack guesses on inferred numbers.
- **Not included:** the survivor verification time, and the `t = 15` certificate search.

One number would settle the open part: the `enum_q` node count per `E_1` slice.\
It is now measured for one cell (`B14.1.5`, Step 1 below), and not yet for the rest.

## Independence and claim levels

This audit is not independent.\
Fable wrote most of what the plan rests on, so every saving below is conditional on mathematics nobody else has reviewed.

- **Fable-authored, so self-review only:**
  - the root-coordinate certificates (`analysis/root_coordinate_cuts/`: `DERIVATION2.md`, `certify2.py`, all claims);
  - the energy-LP, Toeplitz and tail-penalty bounds in `enum_q.c` (v0.4 and v0.5, item 6 of `docs/FABLE_REVIEW.md`);
  - `astra_candidates` (item 9);
  - the root caps (item 13);
  - `analysis/survivor_stats/FABLE_ANALYSIS.md`, including the extended case-A walk and the routing table.
- **Not Fable-authored:** the cube-pair derivation (ASTRA) and the lattice tail (Hanna's proposal).
- **Also not independent:** `docs/CLAUDE_PRUNING_PROPOSALS.md` §4b, by an earlier Claude session.
- **What the audit did:** it read files and derived algebra.
  It ran no `enum_q`, no `worker.py` and no grid scripts.

Claim levels follow `README.md`:

- **Proven:** the index mapping, the logic of prefix exclusion, the level-3 concavity, and the cube-pair term match.
- **Measured:** the `t = 13` core-hour split, and the per-slice node counts in `docs/reviews/bookends_A7_phi3_forced_q1.md`.
- **Inferred:** the transfer of the `t = 13` figures to `t = 14` and `t = 15`.
- **Guessed:** the 2 to 3 times gain from level-1 exclusion, and every other gain marked "guess" below.

## Index mapping (the off-by-L trap)

The certificates use `A_1` and `A_2`, the coefficients of `H_0(z) = z^t Q(2 + z + 1/z)`.\
`enum_q.c` and `q_search.py` use `E_1` and `E_2`, the coefficients of `Q(y) = L y^t - E_1 y^(t-1) + E_2 y^(t-2) - ...`.

The map holds in all four cases (`A0`, `A1`, `B0`, `B1`), with no shift by `e` or `delta`:

```
E_1 = 2tL - A_1
E_2 = A_2 - L t (2t - 1) + (2t - 2) E_1
```

- **The trap:** the pipeline's own `a1` is `A_1 + delta L`, set in `q_search.py` (`_e1_F0` and `whole_lb`).
  Mapping through it is wrong by `L` in `A1` and `B1`.
- **Cross-checks that agree:** `F0` in both conventions, the `a1_range` counts against `analysis/root_coordinate_cuts/certs/tables.md` (150, 164 and 122), and the `B1` `t = 14` `L = 5` slices in `docs/reviews/bookends_A7_phi3_forced_q1.md`.

## The plan, in order

Each step names what it needs before it starts.\
Steps 1 to 4 are the plan; steps 5 and 6 are optional.

### Step 0: review and approve the certificates

Every saving below depends on the root-coordinate certificates.\
Using them is a proof-path change under `PROOF-PATH` in `AGENTS.md`, so it needs Drew's approval.

- **Needs:** a non-Fable review of `DERIVATION2.md` (Theorems 1 to 4, §10 coverage, §15 gaps), `certify2.py` and `rust/certcheck/` (issue `#215`).
- **Also needs:** ASTRA to review Theorems 1 and 2 and §10 before any result becomes a cap.
- **Not read by the audit:** `certify2.py` lines 719 to 1182 and 1359 onward (`children`, `qlabels` and the leaf mode).

### Step 1: measure the per-`E_1` node profile

Run one dashboard test run on one `t = 14` cell, for example `B1` `L = 5`.\
It replaces the 2 to 3 times guess with a measured number, and it decides whether `t = 15` fits.

- **Known points:** `B1` `L = 5`, `E_1 = 97` and `98` took 26.7M and 70.4M nodes.
- **Why it matters:** those slices map to `A_1 = 43` and `42`.
  The run shows whether `enum_q` spends its nodes inside or outside the `A_1` values the `certify2.py` survivors keep.
- **Correction (2026-12-27):** the planning review for this step found that `E_1 = 97` and `98` are not the peak.
  The `t = 13` analogue (`E_1 = 89` and `90`) took only 0.12% of the nodes.
  For `B1` `L = 5` at `t = 14` the `certify2.py` survivors keep `A_1 = 22..28`, which is `E_1 = 112..118`, so slices 97 and 98 lie outside that window.
- **Result (2026-12-27):** the test run `e1prof-b14-1` finished (cell `B14.1.5`, one `c7i.8xlarge` node, not a proof run).
  Wall time was 14 h 29 min, `173.4B` nodes, `1,617,927` core-seconds (about 449 core-hours), `$5.80`, none of the 39,677 pieces timed out.
  The ledger events carry the `E_1` prefix from PR #501.
  The benchmark line is in PR #577.

| `E_1` range | `A_1` | Share |
|---|---|---|
| `119..122` | `18..21` | 5.3% |
| `112..118` | `22..28` | 70.3% |
| `94..111` | `29..46` | 24.4% |

- **Peak:** `E_1 = 116` (`A_1 = 24`) holds 12.0%.
  Slices `97` and `98` hold 0.02% and 0.04%, so they are not the peak.
- **Spread:** the effort is not in a few slices.
  Fifteen slices (`E_1 = 105..119`) hold 1% or more each.
- **Inside the window:** the `certify2.py` survivors keep `A_1 = 22..28`, and those slices hold 70.3% of the nodes.
  So the node peak is inside the window, as the Step 3 caveat guessed.
- **Consequence for Step 3:** on this cell, skipping every `E_1` outside the window would remove at most 29.7% of the nodes, a factor of about 1.4.
  The "5 times" ceiling below does not hold for this cell.
  Other cells are not measured.
- **Not measured:** other cells and other `L`.
  Whether `B14.1.5` is among the longest `t = 14` cells is not established.
- **Candidates:** the cell left `1,782,510` candidates after the search, and `76` of them were undecided (`BUDGET_EXCEEDED`) at the inline budget of 1M nodes.
  The node's own recheck was cut short after 9 of the 76, all ruled out.
- **Recheck:** the follow-up test job `recheck76-b14-1` rechecked all 76 with the 20M budget.
  All 76 are `EMPTY`, none `FOUND`, none open, at most `3.8M` nodes each.
  These are test-job answers; they count toward the proof only once imported with a reviewed PR.
- **Data:** the run folder was copied from `s3://pisot-search-status-773643949985/queue/test-runs/e1prof-b14-1/results` and is `715 MB`.

### Step 2: use the whole-cell closures

A closed cell is one where the certificates cover every `A_1` in all 8 masks (`0..7`), so `enum_q` does not need to run it.\
The audit found these cells closed.

- **`t = 14`:** `L = 7` and `L = 8` in all four cases.
- **`t = 15`:** `L = 8` and `L = 9`, plus `B1` `L = 7`.
  **Evidence gap (ASTRA, 2026-12-29):** the saved report `claims-t14-8` has no `t = 15` ranges for `L = 8` and `L = 9`, and only one `A1` `L = 7` value.
  These closures need separate evidence, which has not been independently reviewed.
- **Gain:** about 50 to 65% of `t = 14` work and 60 to 75% of `t = 15` work (inferred).
  At `t = 13`, `L = 7` and `L = 8` took about 1,038 of 1,650 core-hours, which is about 63%.
- **Soundness:** sound as logic, given the claims.

### Step 3: skip `E_1` prefixes, and split `A1` from `B0`

On the cells that are not closed, skip every `E_1` value that all 8 masks cover with a verified `claim` record.\
Then run `A1` in `MODE_A1` on its own surviving list, and `B0` in `MODE_B0` on its own, instead of the shared `MODE_A1B0` tree.

- **Gain:** about 2 to 3 times on the remaining cells (guess).
  Roughly 5 to 14 `E_1` values survive per cell out of about 25 to 30 that do real work, so 5 times is the ceiling.
- **Why decoupling helps:** after exclusion the two lists are small and often disjoint.
  For example, at `t = 15` `L = 7`, `A1` survives at `A_1 = {46}` and `B0` at `A_1 = {44, 45}`, so a shared tree has nothing to share.
- **What the earlier decoupling result does not say:** the `C6` result (−14%, `docs/archive/README.md`) was measured on the full grid, where the shared tree does reuse work.
  It is not evidence about the small surviving lists.
- **Not yet run on proof work:** `MODE_A1`'s own floor (`⌊0.5/F0⌋ + 1`, capped at 2 in `A1B0`).
- **Caveat:** the surviving `E_1` slices sit where the `t = 13` survivors sit, so they probably include the node peak.

### Step 4: skip `(E_1, E_2)` prefixes (level 2)

Skip every `(E_1, E_2)` pair covered in all 8 masks by a `claim` on `A_1` or a `claim2` on `(A_1, A_2)`.

- **Gain:** perhaps 1.5 to 3 times (guess, unmeasured).
- **Caveat on "5 to 10% left":** that figure is measured against the Newton-admissible `A_2` range, which is far wider than the range `enum_q` walks.
  It is not a 10 to 20 times node saving.
  The open `A_2` values may be exactly where the nodes are.
- **Coverage gaps at `t = 14`:** level 2 is mostly unfinished at `L = 4`.
  ASTRA counted 118 and 202 level-two records at `L = 2` and `3` in the saved inventory, so "absent" there was wrong (2026-12-29).
- **For `t = 15`:** level 2 has not run at `L = 2..6`, and `A0` `L = 7`, `A_1 = 50` is unfinished.

### Step 5 (optional): verifier changes

These save no `enum_q` nodes.\
They reduce the number of undecided survivors.

- **Extended case-A walk** (`analysis/survivor_stats/FABLE_ANALYSIS.md`): the pole at `z = 1` is another positive atom with lower bound `1/A(1)`.
  At `2j == d` the condition reduces to `D[d/2] == 0`, so the middle coefficient stays free, which is correct.
  Sound by the audit's derivation, but written by Fable and not independent, and the planted test is unchecked.
- **Case-B routing and `bb_walk.c`:** both only reorder or re-implement exact methods.
  Routing was measured on 200 survivors only.
- **Not timed:** `factor_list()` per survivor.
  It runs only on emitted `Q`, and nobody knows whether it bottlenecks `t = 15`.

### Step 6 (optional): small `enum_q` changes

None of these is needed to fit `t = 14`.

- **`lat_check_leaf` floors and positivity:** at `z == 0` all of `A_0..A_t` are fixed, so `E_t = |A_0(-1)|` and `EW_t = |A_0(1)|` are exact integers.
  Adding the floors, the `par_B0` parity and `Q(1) == 0` checks is sound, because `rec` enforces them later at leaf depth.
  Gain is probably under 15% (guess), and it needs exact integer arithmetic.
- **`max_pen` tightening:** sound in outline, but the exact form against `reqA` per case and variant was not fixed.
- **Cube-pair cut:** matches ASTRA's derivation term by term, but is `B1` only and measured at `t = 13` only (−37% of `B1` nodes).
  About 5% overall.
  Certifying it needs an exact-rational replay, a planted-unit test, a non-Fable review and an `ENUM_Q_VERSION` bump with Drew's approval.
- **`ENUM_Q_TP_FAST`:** sound for any multiplier given padded evaluation, pending a short error analysis.
  The gain is a constant factor and is unmeasured.

## Ranked summary

This table ranks the cuts by how much work they are expected to save.\
Only rank 1 is measured at `t = 13`; the other gains are guesses.

| Rank | Cut | Gain |
|---|---|---|
| 1 | Whole-cell closures | 50–65% of `t=14` |
| 2 | `E_1` prefix and decoupling | 2–3× (guess) |
| 3 | `(E_1, E_2)` exclusion | 1.5–3× (guess) |
| 4 | Verifier walk and routing | fewer survivors |
| 5 | `lat_check_leaf` floors | under 15% (guess) |
| 6 | Cube-pair, mask conditioning | about 5% |
| 7 | `ENUM_Q_TP_FAST` | constant factor |
| 8 | Level 3 | unknown |
| 9 | `A0` parity bit | near zero |

## Not for this window

These ideas are sound or harmless, but they cannot be ready and reviewed in 2 to 4 days.

- **Level 3** (`(A_1, A_2, A_3)` to `(E_1, E_2, E_3)`): `c_3 = -(q_1/L)^3 + 3 q_1 q_2/L^2 - 3 q_3/L` is affine in `A_3` with step `3/L`.
  Since `y^3` is convex for `y > 0`, the lower side stays concave and the chord gives a linear upper side, so `G_3` stays concave.
  It is sound, but it needs new certificate-search code and review, and no gain was measured.
- **`A0` parity bit:** proved in `docs/CLAUDE_PRUNING_PROPOSALS.md` §4b, with near-zero effect.
- **`ENUM_Q_LAT_U = 4`:** the arrays support it, but the `A5` review did not cover `u > 3`.

## Risks

These are the ways the plan could give a wrong or incomplete answer.

- **A finished run is not a proved row.**
  A survivor marked `BUDGET_EXCEEDED` is undecided and stays so.
- **All savings depend on unreviewed mathematics.**
  See "Independence and claim levels".
- **The `A12` gap is still open.**
  The leaf discriminant fix is merged, but `t = 13` is "measured, not proved", and no `t ≥ 14` results exist to rerun (`docs/FABLE_REVIEW.md`, item 12).
- **The `A7` reruns may be open.**
  73 slices were open when the Φ₃ review was written.
  Whether they have since been rerun was not checked.

## Approvals needed

These are the decisions that belong to Drew, not to an agent.

Each of these needs a yes from Drew before it happens.

- using the root-coordinate certificates as caps or prefix exclusions (`PROOF-PATH`);
- the proposal for the Step 1 test run, including the cost of powering a machine on;
- any change to `enum_q.c` that touches what the search excludes, and any `ENUM_Q_VERSION` bump;
- each stage's start, with its budget.

**Defer option:** run Step 1 alone first.\
It changes nothing about the proof, and its result decides how the rest is staged.

## Not checked

This section lists what the audit did not read or measure, so that nobody treats a gap as a pass.

- **Per-`E_1` node profile:** measured for `B14.1.5` only; see Step 1.
- **`t = 15` `L = 2..6` surviving lists:** the stage 1b results are on the nodes, not in the repository.
- **`certify2.py`:** `children`, `qlabels` and the leaf mode.
- **`bb_walk.c`:** only the header comment was read.
- **Review files:** `docs/reviews/elbowroom_A5_integer_lattice_tail.md` and `docs/reviews/deadlift_A2_astra_exact_verifier.md` were not read in full.
- **Timing:** `factor_list()` per survivor, and verifier cost at `t = 14` and `t = 15`.
- **Float margin of the cube-pair cut:** about 1e-10 against `-1e-5` is an estimate, not a proof.

## Mismatches found

These are places where a document and the code or another document disagree.

- **Line numbers in the brief:** about 80 lines off from `enum_q.c`, so the audit cited the real ones.
- **`analysis/root_coordinate_cuts/README.md`:** says `y^3` "is not concave on the whole interval".
  What level 3 needs is convexity of `y^3`, which holds.
- **`docs/CLAUDE_PRUNING_PROPOSALS.md` §4b:** the text says "`Q(0)` even" and the summary row says "`Q(4)` even".
  These agree, because `Q(4) ≡ Q(0)` mod 4.

## Related documents

These documents cover the same rows from other angles.

- [T14_T15_MULTINODE_PLAN.md](T14_T15_MULTINODE_PLAN.md): the multi-node plan for the root-level exclusions.
- [FABLE_REVIEW.md](FABLE_REVIEW.md): mathematics awaiting review.
- [CUTS_AUDIT.md](CUTS_AUDIT.md): the audit of active and proposed cuts.
- [TEST_RUNS.md](TEST_RUNS.md): the rules for test runs.
