# Review of item A.14: the base derivative chain and the v0.2/v0.3 exact prunes

*Reviewer: `math-fable`, 2026-12-26.\
Reviewed: `docs/FABLE_REVIEW.md` item 14 and the code it names in `muse-resume/pipeline/enum_q.c` (`rec()`, `mode_whole_lb()`, `calc_whole_lb`, `cur_F0`, `cur_q0_floor`, `cur_q4_floor`), as read in the local checkout of `C:\Dev\pisot-search` on 2026-12-26.\
`enum_q.c` is identical on `origin/main` at `15050ea` and at `a334aa9`.*

**Verdict: no gap found in the mathematics.\
The double-precision root, interval and sign guards in `rec()` are measured, not proved, so item 14 as stated ("never drop a valid `Q`") is undecided.**

The guards' rounding error grows 6 to 10 times per step in `t`.\
At `t = 15` it is about 3,000 times the `1e-7` allowance in the worst case measured.\
No real polynomial was lost in 1,424 tested, but none of them has trace −2.

To reproduce: read the code named above, then run the scratch scripts listed at the end (`python -I`, pure Python, no `enum_q` run).

## Authorship and independence

This section says who wrote the item, because the review rules ask for a reviewer who is not the author.

- **Base chain:** MUSE, with high confidence. `enum_q.c` is already in the MUSE bundle at the initial commit `70ded57`, and `muse-resume/pipeline/README.md` calls its margins "exploration-grade".
- **v0.1 to v0.3 prunes** (`6cda40a`, `72b0c07`, `c0ec25f`): the original session `05b6c72d`, per `docs/DESIGN_SUMMARY.md`. The model is not named. It is not Fable: the archived `FABLE_OPTIMIZATION_HANDOFF.md` (tag `archive-2026-12`, §2) lists them as already implemented.
- **v0.6.2 lifted bounds:** MUSE design with Gemini C integration, per `README.md`.
- **Fable:** no Fable authorship was found in item 14. The v0.9 certified leaf discriminant inside `rec()` is Fable's, but it belongs to item 12 and was not reviewed here.
- **Independence:** closer to independent than a self-review. The reviewer is still a Claude-family model and reused the project's own polynomial generator, so shared blind spots are possible.

## How this review was done

Claim levels: `proven` means the argument closed by hand.\
`computer-assisted` means formulas were replayed in exact or high-precision arithmetic.\
`measured` means only a sample supports the margin.

The review worked from the claim and the code, not from `docs/CUTS_AUDIT.md`.\
All line numbers below are in `muse-resume/pipeline/enum_q.c`.

## What was checked

Each numbered claim is one component of item 14, with its evidence and level.

1. **Framework behind `mode_whole_lb()`: holds.**
   - Evidence: `calc_whole_lb` (`1226–1238`) and `cur_F0` (`2330–2332`) match a hand derivation of the residue sum, its signs and exponents.
   - Evidence: an identity test (`a14_identity.py`) confirms that the residues sum to `F0` and the product identity holds exactly on 48 real Pisot units, in all four cases, `L = 1..4`.
   - Level: `proven` by hand; `computer-assisted` on the 48.
2. **Derivative chain: holds as mathematics.**
   - Evidence: `1502–1512` and `1664`. `h' = (t−k)g`, the constant term is `(−1)^n E/L`, and the sign pattern at the critical points is the Rolle condition with strict inequalities.
   - Level: `proven`. The floating-point evaluation is claim 8.
3. **Exact `w` and `u` integers and overflow: holds.**
   - Evidence: `1574–1580`, `1750`, `1761`, `2321–2322`. `EW_n = L·e_n(4−y)`, `AU_n = (−1)^n L·e_n(2−y)`, and `ph2`, `ph4` equal `Q(0)/L` and `|Q(4)|/L`.
   - Evidence: the largest `__int128` term is at most about `1.2e21` for `t ≤ 17` and `L ≤ 120`. There is no overflow check in these sums, and none is needed in that range.
   - Level: `proven` by hand. The `y` side is `long long` and double, not `__int128`.
4. **Newton-type guards: hold.**
   - Covers: `emax` (`1514–1520`), the `w` Newton test (`1755`), `Q0_max` and `Q4_max` against the floors (`1746–1757`), `V` and `Qsum` (`1767`) and the `u_mag` test (`1777`).
   - Evidence: a relative Newton gap of at least `L^(−4/t) / (16 t²(t−1)²)` is proved, which is at least `2.7e-7` for `t ≤ 17` and `L ≤ 120`. The minimum measured on real polynomials is `2.8e-2`. The Maclaurin bound is never the binding one.
   - Level: `proven` by hand. The rounding-error accounting is by hand and not machine-checked.
5. **Schur–Hermite and Schur `[0, 4]` caps: hold, as upper bounds on `disc(f)`, the direction needed.**
   - Evidence: `2078–2089` and `1768–1769`. Both formulas match the classical results (Stieltjes and Schur for Hermite zeros, Schur 1918 for an interval).
   - Evidence: `a14_caps.py` gives the `[0, 4]` constant equal to the Fekete-point value to `2e-14` for `t ≤ 15`, and the Hermite constant exact at Hermite zeros. No random configuration exceeded either cap.
   - Evidence: rounding in `V` cannot matter. `disc(Q) ≥ 1` forces `V ≥ 4.5` at `t = 14` and `15` with `L ≤ 120`, and a wrong decision needs `V < 0.012`.
   - Level: `proven` (cited theorems); constants `computer-assisted`.
6. **`F0`-coupled floors: hold in all four cases.**
   - Evidence: `2324–2361`, `1531`, `1541–1542`. Each endpoint residue is strictly below `F0`, which gives `Q0 ≥ floor(1/F0) + 1` (`B1`), the same for `Q4` (`A0`), `floor(0.5/F0) + 1` for both (`A1`), and `min(A1 floor, 2)` for `A1B0`.
   - Evidence: the `(1 + 1e-9)` factor only weakens the floor. Rounding in `cur_F0` is at most `6e-10` relative for `L ≤ 119`.
   - Evidence: `B0` relies on the parity rule of item 16, which held on the 12 `B0` polynomials tested. `force_q1_zero` is `B1` only, so it never meets `par_B0`, and its `E_t` formula at `1533–1539` is right given item 7.
   - Level: `proven` by hand.
7. **v0.6.2 lifted pre-loop bounds: hold.**
   - Evidence: `1567–1625`. Each is the in-loop test solved for `E`, with one whole unit of slack, far above rounding.
   - Level: `proven`, given claims 3 and 4.
8. **Double-precision guards: undecided.**
   - Covers: the `E` interval from `hv` (`1508–1512`, `1523–1528`), the bracket sign test (`1929`), the root loop (`1931–1939`), `rr[n-1] >= 4 - 1e-10` and `rr[i]-rr[i-1] < 1e-8` (`1942–1943`), and the leaf sign test (`1907–1908`).
   - Evidence: the `1e-7` shift moves the interval inward, towards pruning. The root loop can stop at 40 iterations with a bracket up to `7e-10` wide, about once per path.
   - Evidence: the in-loop `u`-tail test (`1784`) has a `1e-9` margin against a worst-case rounding of about `2e-7` at `t = 15`. Its slack on real polynomials is at least 20, and the proof is a sketch only.
   - Level: `measured`. Nothing was lost on 1,424 real Pisot units, `t = 11` to `17`, in a Python double emulation.

## The open point in detail

This section gives the numbers behind claim 8, because it is the only place the review could not close the argument.

| `t` | Max error | Smallest value |
|---|---|---|
| 13 | `6.4e-6` | `1.9e-2` |
| 14 | `2.3e-5` | `1.8e-2` |
| 15 | `3.0e-4` | `7.6e-3` |
| 16 | `2.6e-3` | `1.5e-2` |
| 17 | `1.7e-2` | `1.5e-2` |

- **Max error:** the largest double error of `L*(hv[i]+c)` over all levels and polynomials.
- **Smallest value:** the smallest exact critical value seen, at a different point from the largest error.
- **Pointwise margin:** the worst error-to-value ratio is `2.4e-6` at `t = 14` and `3.9e-5` at `t = 15`.
- **Failure scenario:** a real `Q` with a critical value of some level polynomial `L·g_n`, in units of `Q`'s coefficients, below the rounding error at that point. Then `Emin`/`Emax` excludes the true `E_n`, or the sign test fails, and the `Q` or its whole subtree is dropped with no counter.
- **Why it is not proved:** `disc(L·g_n) ≥ 1` bounds only the product of the critical values. No lower bound for a single one was found, and none for the root gaps of `f` either.
- **What nobody knows:** whether such a polynomial exists. None is known, and none of the polynomials tested has trace −2.

## Could item 14 skip a real Pisot polynomial at t = 14 or 15?

This section says whether the open point can hide a lost polynomial at the two rows this search is aiming at.

- **Claims 1 to 7:** no, as far as they were checked.
- **Claim 8:** not ruled out. A real `Q` is safe only if every critical value at every level exceeds the local rounding error, which reaches `2.3e-5` at `t = 14` and `3.0e-4` at `t = 15` for `L ≤ 4`.
- **Evidence it has not happened:** 212 and 219 real units at those sizes pass, with pointwise margins of 400,000 and 25,000 times.
- **Trend:** the margin shrinks 6 to 10 times per step in `t`.
- **Overflow:** no threshold is near at `t ≤ 17`.

## Not checked

This list is what the review did not read, run or prove, so a gap here is not a pass.

- **`enum_q` itself:** it was not run. The emulation is Python doubles without FMA, so the C binary may differ in the last bits.
- **Recorded C run:** `analysis/astra/leaf_check_run.txt` shows 0 "no leaf" and 0 "not printed" on the same polynomials. It was read, not rerun.
- **Proxies:** all measured polynomials have trace ≥ 0 and `L ≤ 4`. Larger `L` and production survivors were not measured.
- **Rounding bounds:** done by hand, not by interval arithmetic or a machine checker.
- **`u`-tail proof:** a sketch only (AM–GM stability plus `disc(Q) ≥ 1`), with the constants not written out.
- **Residue positivity:** a hand argument (winding number), not tested numerically.
- **Out of scope:** items 5, 6, 7, 11, 12, 15, 16 and 17, `smode`, resume and prefix plumbing, and `max_nodes` truncation.

## What would settle claim 8

Two things would close it.

- **A proved bound:** a proved running error bound on `hv`.
- **An exact check:** either an exact re-decision of the candidates inside that error band, or a per-run counter of them.

Either one changes what the search excludes, so it needs approval under `PROOF-PATH` in `AGENTS.md`.\
This review made no change to the code.

## Mismatches between documents and code

These are recorded here and not fixed in this change.

- **"Exact" labels:** the `enum_q.c` header (lines 9 to 12) and the comments at `1742`, `1749` and `2334` say "exact" for tests done in double with fixed margins. Only `EW_n`, `AU_n` and the integer floors are exact.
- **Item 14 claim text:** said "exact `__int128` `y`/`w`/`u` bounds". The `y` bound is not `__int128`, and the `w` and `u` comparisons are in double. The claim text in `docs/FABLE_REVIEW.md` is corrected in this change.
- **Comment at `1581`:** says `+ 1e-12`; the code at `1582` uses `1e-9L`.
- **Comment at `1899–1901`:** says the leaf conditions "guarantee" `t` distinct roots. That holds only up to the double error in `hv`, and the error can only emit an extra `Q`, never drop one.
- **Lines `1496–1500`:** unreachable for `t ≥ 2`, because the leaf is handled inside the loop.
- **Usage comment, lines 4 and 5:** says prefix ranges `k = 1, 2, 3`; the code takes any number.
- **"Newton + Maclaurin" at `1513`:** the Maclaurin bound never binds.
- **Item 12 coverage:** the fix of `PR #173` covers the leaf `lb` decision only. The leaf `E_t` interval and sign test read the same double `hv[i]+c` and are not covered.

## Reasoning in brief

This section gives the shape of the arguments for claims 1 to 5, for a reader who wants to check them.

**Setup.** For a Pisot unit `P` with `s = P(0)`, put `D = P* − sP`.\
The quotient `P/P*` has modulus 1 on the circle and winding number `d − 2`, and `D` has exactly `d − 2` nonzero roots, so all are simple, lie on the circle and are crossed in one direction.\
Hence every residue `|P(w)/(wD'(w))|` is positive.

Evaluating at `z = 1` (case B) and using the residue at 1 (case A) fixes the sign of `L`, so `D = z(z−1)A` or `−zA` with `L > 0`.

Summing residues of `P/(zD)` at 0 and infinity gives `F0 = 2a1/L² − 2(k + 1_A)/L − 1`.

The product of `|wD'(w)|` over the `2t` roots of `A0` is `disc(Q)² Q0^a Q4^b / L^c`, and the product of `|P(w)|` is a nonzero integer over `L^d`.

AM–GM then gives `calc_whole_lb`, and every input it takes is an upper bound, so `lb` is a lower bound.

**Chain.** With `g_n = f^(t−n)/(t−n)!`, the coefficients are `C(t−i, n−i)(−1)^i e_i`, so `g_n' = (t−n+1) g_(n−1)`.\
The normalised means `p_i = e_i/C(t,i)` are shared by all levels.\
Also `g_n(4) = e_n(4−y)` and `g_n(2) = e_n(2−y)` are Taylor coefficients, which gives the `EW` and `AU` sums.

**Newton gap.** For `g_n` with roots `ρ_j` and `x_j = 1/ρ_j`, the ratio `p_(n−1)²/(p_(n−2) p_n) − 1` equals `(p_1(x)² − p_2(x))/p_2(x)`.

That is at least `Σ(x_i − x_j)² / (n²(n−1) x_max²)`, hence at least `span(g_n)² / (16 n²(n−1))`.

The largest critical point `ξ` of a real-rooted polynomial of degree `m` satisfies `y_max − ξ ≤ span/m`, so each derivative keeps a fraction `(m−2)/m` of the span.

Then `disc(Q) ≥ 1` gives `span(f) ≥ L^(−2/t)`, and the stated bound follows.

**`u` bounds.** `|e_n(u)| ≤ e_n(|u|) ≤ C(t,n)·mean(|u|)^n ≤ C(t,n)·qm^n` by Maclaurin and the power-mean inequality, so `u_mag_` and `u_tail_` are valid.\
The tail test is sound when the true tail is below the bound by more than the rounding in `ph2`, and that slack was measured only.

**Rejected.**

- Proving the critical-value guard from `disc ≥ 1`: it bounds only the product.
- Proving root separation from Mahler's bound: far below `1e-8`.
- Robinson's span theorem for the Newton gap: replaced by the self-contained `(m−2)/m` bound, because Robinson's statement was recalled from memory.

## Files

The scratch scripts are not committed.\
They were written to the reviewer's scratchpad and can be rerun with `python -I`.

- `a14_measure.py`: `python -I a14_measure.py <repo> 11 17 34` (about 16 minutes), output in `a14_measure_11_17.txt`.
- `a14_identity.py`: `python -I a14_identity.py <repo>`.
- `a14_caps.py`: `python -I a14_caps.py`.
