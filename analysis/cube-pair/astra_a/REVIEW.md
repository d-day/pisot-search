# Independent review of the A1B0 and A0 derivation

This records a review of `kernel_a.md` by `math-fable`, who did not write it.
It says what was checked, what held and what is still open.
The review changes no search code or setting.

## Result

- **Derivation:** `math-fable` re-derived every formula and table entry for all six bits and found no error.
- **Use now:** it can be the basis for a count-only measurement, which changes no answers.
- **Use for cutting:** it cannot yet. The conditions are listed below, and any cut needs Drew's `PROOF-PATH` approval.

| Item | Verdict |
|---|---|
| Mass formulas | correct |
| Tables and `B_j` | correct |
| Four-bit logic | correct, premises unstated |
| Charge at `+1` | correct |
| Fourth roots | correct |
| Lower bounds `X`, `Y` | correct |
| Rounding | correct, conditional |
| Checker | arithmetic only |

## What was checked

- **By proof reading:** `W`, every table entry, the truncation at `k ≤ j`, the bit logic, §3, §4 and §6.
- **By computation:**
  - The kernel formulas of `kernel.md` §5 for even `M` from 4 to 40, plus 52 and 68 (`review/kern.py`).
  - The four fixture masks and the §3 and §4 example numbers, recomputed with independent code (`review/masks.py`).
  - **Soundness on real Pisot units** (`review/sound.py`): 8,976 distinct units of degree 6 to 38, all eight bits including `B1`, 93 charge pairs and every depth. There were 0 violations.
  - The Pisot polynomial `P_2` of degree 38 (`review/p2.py`): its true bit stays positive and the false factor case is cleared.
- **Controls:** deliberately wrong constants did go negative. An off-by-one in `N` was not detected.
- **Sharpness:** one real unit gives `B = 0` (`review/sound_big.out`), so the strict guard is needed.

## Corrections to the first read

- **The four checker fixtures are not Pisot polynomials.** Each is a survivor with `lll_status: EMPTY` and `Q(1) = -1`. A sound bound may kill or keep them, so they test arithmetic only.
- **Brute force at trace −2 is not possible,** because no trace −2 Pisot polynomial is known below degree 38.

## Gaps the note leaves

- **Unstated premises:**
  - the outside root is `θ > 1` (for `θ < −1` the mass identity gives `−2 − W`);
  - the polynomial is a unit with no roots on the unit circle;
  - `M` is even;
  - only ordinary `Q` is covered.
- **Convention trap:** for `δ = 1`, the ledger's `A_coeffs_asc[1]` and the code's `a1` are `A_1 + L`. Newton sums taken from the ledger array would be shifted by `(−1)^k`.
- **Rounding budget scope:** the `< 64` bound on `|m_k + q_k|` holds for the §5 picks and `t ≤ 17`. A `(40, 40)` pick gives 75.5. The budget covers a direct sum of squares, not the `b0 + (1+λ)·diff` form `cp_cut` uses.
- **Naming:** `d` in §3 is twice the `+1` charge, but `d` is the degree in `ASTRA-central.md`.

## Not checked

- **Production regime:** no real unit with `t ≥ 13` and `L ≥ 4` was tested; only `L ≤ 3` exists.
- **Pole identities:** the winding argument in `docs/ASTRA-Round-2.md` §2 was checked numerically for its sign, not re-proved.
- **Floating-point path:** no C code exists for these cases. Trigonometric bank accuracy, `vb_c_` accuracy and accumulation order are open.
- **Charge picks (§5) and implementation remarks (§7):** not reviewed for effectiveness.

## Before any cut

1. **Acceptance rule (updated 2026-12-29, approved by Drew):** replace exhaustive rational replay of every single kill (impractical: `A13.1.4` alone has `792,136,237` cuts in `cp-a-on-2`, which at `~10 ms`/line would take `~2,200` core-hours) with:
   - A uniform numerical proof (the rounding budget `< 1.2e-6` inside the `-1e-5` threshold verified in ASTRA's review of `af036bc8`), plus
   - An outward-rounded check of the deployed `-O3` binary's kernel bank, exact mass, offsets, and initial constants against exact rational intervals (`analysis/cube-pair/certify_consts_a.py`), plus
   - One seeded deep-prefix replay run (`replay_job.py --seeds ...`) across target cells (`A13.1.4..8`, `A14.1.4..7`, `A15.1.4..7`, `A16.1.4..8`) as an empirical backstop of the C loop at depths `9..t-1`.
2. The cut is gated to trace −2, `t` from 13 to 17, ordinary `Q` and the §5 picks.
3. The pole identities get their own review (completed in `review_poles/` and re-checked by ASTRA at `af036bc8`).
4. A real-Pisot-unit test like `review/sound.py` joins the test suite (done: `analysis/test_cube_pair_real_units_a.py`, `208` units).
5. Drew approves promotion under `PROOF-PATH` (with `ENUM_Q_VERSION` bump and strict proof-setting guards).

## Files in `review/`

- `NOTES.txt`: the reviewer's breadcrumbs.
- `kern.py`, `kern.out`: kernel formulas.
- `masks.py`, `masks.out`: independent recomputation of the fixtures.
- `p2.py`, `p2.out`: the degree-38 polynomial.
- `sound.py`, `sound_small.out`, `sound_big.out`: the 8,976-unit soundness test. `sound_small.out` is the first run, before reflecting the `θ < −1` units.
