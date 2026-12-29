# Cube-pair cut for the shared `A1B0` tree and for `A0`: plan and questions for ASTRA

This is a brief for ASTRA.
It asks for the mathematics needed to carry the cube-pair cut from `B1` over to the shared `A1B0` tree and to the `A0` tree, and says how we would measure it before anything prunes.
Nothing here changes the search.

## Why this tree

The cube-pair cut skips a branch when an energy bound shows no Pisot polynomial lies below it.
Today it runs only in `B1` cells with `t` from 13 to 17 and `L` from 4 to 7 ([`ASTRA-central.md`](astra/ASTRA-central.md), stage 1).

Most of the work at `t = 13` is elsewhere, as the share of search nodes shows.

| Cells | Nodes |
|---|---|
| `B1`, `L` 4–7 (cut on) | 11.4% |
| `B1`, `L` 8 | 3.8% |
| `A1`, `L` 5–8 | 62.2% |
| `A0`, `L` 6–8 | 10.2% |
| `B0`, `L` 4–6 | 10.0% |

- **Source:** search nodes in the committed `t = 13` ledger, 800.8 billion in all.
- **`A1` runs as `A1B0`:** an `A1` cell is searched in `MODE_A1B0`, one tree for both `A1` and `B0`, because both use the same polynomial `Q`.
  The `B0` cell then filters the saved `Q` list instead of searching again.
- **`A0` has its own tree:** an `A0` cell is searched in `MODE_A0`, not shared with any other cell.
  It is 10.2% of the nodes, and the same kernel covers it.
- **`B1` at `L = 8`:** the count-only probe (`cp-probe-2`, running now) shows the cut as it stands would skip about 84% of the nodes there.
  That cell is small; `A1B0` and `A0` are where the volume is.

## What "four bits" means

In `B1` the cut keeps two bits per prefix, one for each factor case: `Q(1) ≠ 0` and `Q(1) = 0` (the cube-root pair is a root or not).
A bit is cleared when its bound is negative, and a prefix is cut only when both bits are clear.

In `A1B0` one prefix stands for two different polynomials, the `A1` one and the `B0` one.
So the cut needs a bit for each pair of polynomial and factor case:

| Bit | Polynomial | Factor case |
|---|---|---|
| `A1·f0` | `A1` | `Q(1) ≠ 0` |
| `A1·f1` | `A1` | `Q(1) = 0` |
| `B0·f0` | `B0` | `Q(1) ≠ 0` |
| `B0·f1` | `B0` | `Q(1) = 0` |

- **Shared factor case:** `Q(1)` is a property of `Q`, so `f` is the same for both polynomials at a leaf.
  At a prefix all four bits can still be live.
- **Cut rule:** a prefix may be cut only when all four bits are clear.
- **`A0` needs two bits:** it is a single polynomial, so it keeps one bit per factor case, `A0·f0` and `A0·f1`, as `B1` does.
  A prefix is cut when both are clear.
- **Link to the existing alive mask:** `enum_q.c` already keeps `ALIVE_A1` and `ALIVE_B0` under `ENUM_Q_A1B0_ALIVE=1` (off by default, commit `6efbcf23`).
  When both `A1` bits are clear, `A1` is dead in that subtree, which is the same fact that mask records.
  Narrowing the mask that way is a separate step, not part of this plan's first stage.

## What we need from ASTRA

`kernel.md` §1–3 already covers `A` and `B`, both final digits, and the fourth-root split.
The `B1` stage-1 test in `ASTRA-central.md` specialises it to `ε = 0`, `δ = 1`.

We need the same specialisation for `A1` (`ε = 1`, `δ = 1`), `B0` (`ε = 0`, `δ = 0`) and `A0` (`ε = 1`, `δ = 0`), in the form the running search can use.

1. **Mass from the prefix.**
   For `B1`, `W = 2(A_1 + L)/L² − 4/L − 1`.
   We need the `A1`, `B0` and `A0` formulas for `W` (the total positive mass `F`) in terms of `L` and `A_1`.
2. **Charged moments from the Newton sums.**
   For `B1`, `m_k + q_k = (−1)^k c_k + (1 + λ)/2 + (μ/2 − f) cos(kπ/3)`, where `c_k` are the Newton sums of `G(z) = z^t Q(2 + z + 1/z)`.
   We need the `A1`, `B0` and `A0` versions:
   - `A1` keeps the root at `+1` in `R_0` and removes the root at `−1`.
   - `B0` has no `−1` pole, so `a = λ` there.
   - `A0` has the root at `+1` like `A1` and no `−1` pole like `B0`.
3. **Constants per bit.**
   `N`, `D`, `T`, `S`, `J`, `U`, `C` and the `E` entries (the "removed" and "absent" table in `kernel.md` §3) for each of the six bits (four for `A1B0`, two for `A0`).
4. **Charge at `+1`.**
   `A1` and `A0` have a root at `+1` that no test charges, in `B1` or anywhere else.
   Does adding a charge there help, and if so what are its `E` entry and its interaction term?
5. **Fourth-root split in `B0`.**
   `kernel.md` splits `B0` with `f = 0` at `t = 13, 16` on the fourth-root pair.
   May a prefix test leave the fourth roots in `R_0` (`g = 0`, no charge) and skip the split, as `B1` does?
   Or is the split needed for the bound to bind?
6. **Starting charges.**
   Four `(λ, μ)` pairs per bit, six bits in all at `M = 2t`, as in the `B1` table.
   We can tune them on a sample if ASTRA gives the formulas and a starting guess.
7. **Rounding guard.**
   `B1` cuts only below `−(1e-5 + J·1e-6)` with the mass padded by `1 + 1e-6`.
   Is the same guard enough here, given the larger `N` in the `A` cases?
8. **Overlap with existing `A1B0` rules.**
   Which of these does the new bound assume, and which may it not assume: the `B0` parity rule (`par_B0`; `A.16`, maths proved, code not reviewed), the shared-tree rule (`A.17`, not reviewed) and the per-polynomial `Q` floors (`cur_qfA` for `A1`, `2` for `B0`)?

Please give the answer in the style of `kernel.md`, with a rational checker like `check_sample.py` that verifies all six bits on a sample of real `A1B0` and `A0` prefixes.

## How we would measure it

The first stage counts and never cuts, as the `B1` probe did (`ENUM_Q_CUBE_PAIR_PROBE`, PR #648).
Only measured numbers and ASTRA's checked derivation would justify asking to cut.

1. **Sample.**
   Dump prefixes from a real `A1B0` cell (for example `A13.1.5`) and a real `A0` cell with their Newton sums, as `sample.json` does for `B1`.
2. **ASTRA's derivation and checker**, against that sample.
3. **Count-only switch in `enum_q.c`,** off by default and listed in `RESEARCH_ENV`.
   It runs only in `MODE_A1B0` and `MODE_A0`, `t` from 13 to 17.
   Counters, per depth and in all:
   - `cpa_hits_<bit>` (six bits): prefixes where that bit's bound first goes negative.
   - `cpa_kill`: prefixes where all of a tree's bits are clear (four in `A1B0`, two in `A0`), so the cut would skip them.
   - `cpa_shadow`: nodes searched below such a prefix, so the nodes it would save.
   - `cpa_dead_a1`, `cpa_dead_b0`: prefixes where both bits of one polynomial are clear but the alive mask still has it.
4. **Unit tests** like `analysis/test_cube_pair_probe.py`.
   Answers and every other counter must be unchanged with the switch on.
   The kill rule in the probe must match the checker.
5. **Count runs** on one `A1` cell and one `A0` cell through the harness, on the piece queue so the counts are kept per piece.
   It needs its own proposal with placement and cost.
6. **Then, only if the counts justify it:** an independent review (`math-fable` or ASTRA, not the author) and a `PROOF-PATH` request to cut.

## Open questions for Drew

These are choices about scope, for Drew rather than ASTRA. One is settled.

- **`A0`:** Drew chose to include `A0` now, so it is part of this brief.
- **Stage 2/3:** `ASTRA-central.md` stages 2 and 3 cut more in `B1` on ASTRA's sample.
  They are not in production, and production already has an endpoint projection, so their gain over production is unmeasured.
  This plan leaves them out.

## Files

These are the files a reader needs to answer the questions above.

- `analysis/cube-pair/astra/kernel.md`: the general bound, §1–3.
- `analysis/cube-pair/astra/ASTRA-central.md`: the `B1` stage-1 test and its charge table.
- `analysis/cube-pair/astra/check_sample.py`: the `B1` rational checker to copy.
- `muse-resume/pipeline/enum_q.c`: `cp_prepare` and `cp_cut` (the `B1` cut), `cpp_*` (the probe), `ALIVE_*` and `a1b0_alive_on` (the existing mask).
