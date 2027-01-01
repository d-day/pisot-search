# Review of item A.7: MUSE's Φ₃ test that forces Q(1) = 0

*Reviewer: Fable, 2026-12-22. Code reviewed: `phi3_forces_q1_zero` and its two call sites
in `muse-resume/pipeline/enum_q.c` on `main` at `1133f1d` (added in commit `fdc0649`).
There was no write-up, so the argument below is reconstructed from the code.*

**Verdict: gap found. The test uses a wrong constant, so its conclusion is not proved.**
One term in the inequality is half the size the argument gives. With the right constant the
argument is valid, but it then covers fewer slices than the shipped test claims.

- **What is affected:** case B, δ = 1, trace −2 only. Every such cell from t = 12 up has
  between 0 and 5 slices (values of E₁) where the shipped test fires and the corrected one
  does not. In those slices the search kept only the Q with Q(1) = 0, without proof.
- **What I checked:** I reran 25 of the 98 affected slices with the corrected constant. Every
  slice that finished gave the same output as the shipped search: no Q at all. That
  includes every affected slice of the cells already in the ledger. See the table below
  for the 73 slices still open.
- **Fix:** PR #128 changed the constant (one line) and is merged. It only makes
  the search exclude less. Nodes need the new build before it takes effect.

## The claim

In case B with δ = 1 and trace −2, fix t, L and E₁ (the first coefficient of Q below the
leading one). If `phi3_forces_q1_zero` returns 1, the code assumes every Q in that slice
that comes from a Pisot polynomial has Q(1) = 0. At the last level it then keeps only the
one value of E_t that makes Q(1) = 0 (`enum_q.c` lines 1369–1376).

Q(1) = 0 means y = 1 is a root of Q, which is the same as the cube roots of unity being
roots of A₀(z) = z^t Q(z + 1/z + 2). Hence the name.

## The argument

Notation as in the [A.2 review](deadlift_A2_astra_exact_verifier.md): P is a Pisot unit of degree
d = 2t + 3, D = P\* + P = −z(1 + z)A₀, the N = 2t roots z_j of A₀ lie on the circle, and
r_ζ > 0 is the mass at each root ζ of D/z. The total mass is
F₀ = 2(2tL − E₁ + L)/L² − 4/L − 1. Write f₀ = |Q(0)|/L = ∏|1 + z_j| and
Δ = ∏_{i<j} |z_i − z_j|².

**Step 1, a lower bound (AM-GM).** The N pair masses satisfy
∏ r_j ≥ L^{−(2N+3)}/(Δ f₀), because ∏|P\*(z_j)| is a nonzero integer over L^d. The mass at
−1 satisfies r₋₁ ≥ 1/(L f₀), because P\*(−1) is a nonzero integer and D′(−1) = ±Q(0). For
any λ ≥ 0, the weighted AM-GM inequality on the N pair masses and λ copies of r₋₁/λ gives

  (F₀/(N + λ))^{N+λ} ≥ ∏ r_j · (r₋₁/λ)^λ,

so

  log Δ + (1 + λ) log f₀ ≥ −(2N + 3) log L − λ log(λL) − (N + λ) log(F₀/(N + λ)).  (1)

For λ = 0 the mass at −1 is dropped and (1) is the plain AM-GM bound.

**Step 2, an upper bound (energy).** Let K be the kernel K_M of `enum_q.c` for M = N, with
K(φ) ≥ log|2 sin(φ/2)| and cosine coefficients κ_k ≤ 0 for k ≥ 1. Put a charge q_w ≥ 0 at
fixed points w of the circle. Summing K over all pairs that include at least one z_j gives

  log Δ + Σ_w 2q_w Σ_j log|z_j − w| ≤ κ₀T² − (N + S)K(0) + κ₁(c₁ + q̂₁)² − X,  (2)

where T = N + Σq_w, S = Σq_w², c₁ = Σz_j = E₁/L − N, q̂₁ = Σq_w Re w, and
X = Σ_{w≠w′} q_w q_w′ K(θ_w − θ_w′). Terms with k ≥ 2 are ≤ 0 and are dropped.

The code takes charge (1 + λ)/2 at −1 and μ/4 at each of the two cube roots ω, ω̄. That is
`T = N + a/2 + b/2`, `S = a²/4 + b²/8` and `q1 = −a/2 − b/4` with a = 1 + λ, b = μ. It also
drops X. That is safe: the three pairs of charged points are at angles π/3 and 2π/3, where
K ≥ log|2 sin(φ/2)| ≥ 0, so X ≥ 0. The right side of (2) without X is the code's `U1`.

On the left of (2), the charge at −1 contributes (1 + λ) log f₀. For the cube roots,

  ∏_j |z_j − ω| = |A₀(ω)|/L = |Q(1)|/L,

and the same for ω̄. So the two charges of μ/4 contribute

  2 · (μ/4) · 2 log(|Q(1)|/L) = μ log|Q(1)| − μ log L.

**Step 3, combine.** Q(1) is an integer. If Q(1) ≠ 0 then log|Q(1)| ≥ 0, and (1) and (2) give

  U1 + (2N + 3) log L + λ log(λL) + (N + λ) log(F₀/(N + λ)) + **μ log L** ≥ 0.  (3)

So if the left side of (3) is negative for some λ and μ, then Q(1) = 0.

## The gap

The code computes the left side of (3) as `val = U1 + base + J + 0.5*b*log(L)`
(`enum_q.c` line 179). `base + J` is exactly the middle three terms of (3). The last term is
**(μ/2) log L where (3) has μ log L**.

So the shipped test is too small by (μ/2) log L, which is between 0.09 (μ = 0.25, L = 2)
and 10 (μ = 8, L = 13). It can report "Q(1) = 0 is forced" when (3) holds, and then nothing
has been proved. I found no way to justify the smaller term: it would need |Q(1)| ≥ √L
whenever Q(1) ≠ 0, and Q(1) can be any integer (Q = 2y − 3 has L = 2 and Q(1) = −1).

The likely cause is a dropped factor 2. The same term appears with the right size in the
cube-pair cut (`cp_prepare`, `v += u*log(L)` with u equal to four times the charge).

Everything else in the test checks out:

| Part | Lines | Checked |
|---|---|---|
| F₀ and c₁ for this slice | 2149, 2232 | Yes, rederived from P\* = G·D |
| `base` and `J` against (1), including the λ = 0 case | 167, 171 | Yes |
| T, S, q̂₁ for the three charged points | 175–177 | Yes |
| Dropping the cross terms X | 178 | Yes, X ≥ 0 |
| Dropping k ≥ 2 | 178 | Yes, κ_k ≤ 0 |
| F₀ rounded up by 1e-6, margin −1e-5 | 165, 180 | Yes. `val` increases with F₀, and the terms are below 10⁴, so double rounding is near 10⁻¹² |
| The forced value of E_t | 1370–1375 | Yes, it is the one E_t with Q(1) = 0 |
| The term for the cube-root charges | 179 | **No: (μ/2) log L, should be μ log L** |

One smaller point. `force_q1_zero` is reset inside `if(vb_prepare(1, ...))` (line 2226), so
a slice where that call failed would inherit the flag from the previous slice. The call
cannot fail at level 1 for any t the search runs, so this has no effect today. The fix moves
the reset to the top of the loop.

## How much is affected

`phi3_check.py` (new) rebuilds the test in Python with the weight as a parameter. A copy of
`enum_q.c` with the same parameter agrees with it on all 2,070 slices reached at t = 8 to 17.

**Affected slices** are those where the shipped test fires and the corrected one does not.
Cells already excluded by ASTRA's L caps are left out.

| t | L | Affected E₁ |
|---|---|---|
| 12 | 4 | 66 |
| 12 | 5 | 81, 82 |
| 12 | 6 | 97, 98 |
| 12 | 7 | 112, 113, 114 |
| 13 | 2 | 38 |
| 13 | 4 | 72, 73 |
| 13 | 5 | 89, 90, 111 |
| 13 | 6 | 106, 107, 130 |
| 13 | 7 | 123, 124, 125 |
| 13 | 8 | 141, 142, 143, 164 |
| 14 | 3 | 60 |
| 14 | 4 | 79 |
| 14 | 5 | 97, 98 |
| 14 | 6 | 116, 117 |
| 14 | 7 | 134, 135, 136, 162 |
| 14 | 8 | 153, 154, 155, 156 |
| 14 | 9 | 173, 174, 175, 176, 198 |
| 15 | 3 | 65 |
| 15 | 4 | 85 |
| 15 | 5 | 105, 106 |
| 15 | 6 | 125, 126 |
| 15 | 7 | 146, 147 |
| 15 | 8 | 166, 167, 168, 197 |
| 15 | 9 | 187, 188, 189, 190 |
| 16 | 2 | 48 |
| 16 | 3 | 70 |
| 16 | 4 | 92, 115 |
| 16 | 5 | 114 |
| 16 | 6 | 135, 136 |
| 16 | 7 | 157, 158 |
| 16 | 8 | 179, 180, 181 |
| 16 | 9 | 201, 202, 203, 204, 235 |
| 16 | 10 | 224, 225, 226, 227, 255 |
| 17 | 3 | 75 |
| 17 | 4 | 99 |
| 17 | 5 | 122 |
| 17 | 6 | 145, 146 |
| 17 | 7 | 168, 169 |
| 17 | 8 | 192, 193 |
| 17 | 9 | 216, 217, 218 |
| 17 | 10 | 240, 241, 242, 243, 276 |

That is 98 slices. `python3 analysis/enum_cuts/phi3_check.py slices` prints this table.

t ≤ 11 is not affected: those cells were finished before `fdc0649` (their ledger rows and
node counts are already in `fdc0649`'s parent).

## Test: rerun the affected slices with the corrected constant

The shipped test forces more than the corrected one, so the shipped output is always a
subset of the corrected output. If a slice gives no Q with the corrected constant, the
shipped search lost nothing there.

Command, per slice (B1, trace −2, corrected constant, E₁ pinned):
`ENUM_Q_MODE=B1 ENUM_Q_TRACE=2 enum_q t L (4t−2−L) 2 E1 E1 0 0 0 0`, with the corrected
constant, one core per slice, 20-minute limit.

**Result: 25 slices finished, all with no Q. 73 are open.**

| t | L | E₁ | Q found | Nodes | Seconds |
|---|---|---|---|---|---|
| 12 | 4 | 66 | 0 | 489,289 | 8 |
| 12 | 5 | 81 | 0 | 951,847 | 13 |
| 12 | 5 | 82 | 0 | 2,055,163 | 45 |
| 12 | 6 | 97 | 0 | 3,009,093 | 49 |
| 12 | 6 | 98 | 0 | 5,559,243 | 80 |
| 12 | 7 | 112 | 0 | 2,961,555 | 52 |
| 12 | 7 | 113 | 0 | 5,901,998 | 109 |
| 12 | 7 | 114 | 0 | 10,110,416 | 225 |
| 13 | 2 | 38 | 0 | 35,674 | 1 |
| 13 | 4 | 72 | 0 | 1,588,237 | 25 |
| 13 | 4 | 73 | 0 | 4,291,616 | 79 |
| 13 | 5 | 89 | 0 | 5,693,192 | 118 |
| 13 | 5 | 90 | 0 | 13,457,129 | 294 |
| 13 | 5 | 111 | 0 | 5,352 | 0 |
| 13 | 6 | 106 | 0 | 14,240,729 | 306 |
| 13 | 6 | 107 | 0 | 30,917,173 | 703 |
| 13 | 6 | 130 | 0 | 281,420 | 6 |
| 13 | 7 | 123 | 0 | 24,565,413 | 621 |
| 13 | 7 | 124 | 0 | 51,265,015 | 1,140 |
| 13 | 8 | 164 | 0 | 13,758,621 | 287 |
| 14 | 3 | 60 | 0 | 1,202,241 | 18 |
| 14 | 4 | 79 | 0 | 12,289,346 | 182 |
| 14 | 5 | 97 | 0 | 26,715,515 | 417 |
| 14 | 5 | 98 | 0 | 70,382,640 | 1,130 |
| 14 | 7 | 162 | 0 | 17,011,389 | 421 |

- **Ledger cells are covered.** The B, δ = 1 rows in the ledger after `fdc0649` are t = 12 (all L) and t = 13 with L = 2, 3, 4. Every affected slice of those cells is in the table, so those rows stand.
- **Two finished cells are not covered.** The nodes' proof queue also marks B, δ = 1, t = 13, L = 5 to 8 as done; those rows are not in the ledger on `main`. Their affected slices for L = 5 and 6 are in the table. For L = 7 and L = 8, four are open: L = 7 E₁ = 125 and L = 8 E₁ = 141, 142, 143. Those two cells were finished with the wrong constant and have to be run again: see [bookends_A7_rerun_cells.md](bookends_A7_rerun_cells.md).
- **Not finished in 20 minutes (9):** t = 13: L = 7 E₁ = 125; L = 8 E₁ = 141, 142, 143. t = 14: L = 6 E₁ = 116, 117; L = 7 E₁ = 134, 135, 136.
- **Not attempted (64):** the remaining slices of t = 14 (L = 8, 9) and all of t = 15, 16, 17.
- **How it was run:** on a laptop, with a test build of `enum_q.c` that reads the weight from an environment variable. That build matches the fix branch on six small cells. The seconds are from a machine busy with other work, so they overstate the cost.
- **Why it stopped:** it was run with one-off scripts, which `AGENTS.md` no longer allows (PR #130). A job can name cells since PR #137, so the two finished cells above can be run again on the dashboard. The slices at t ≥ 14 are in cells nobody has finished; the corrected searcher covers them when the search gets there.

## Two more checks

`python3 analysis/enum_cuts/phi3_check.py` (8 minutes) also runs these.

- **The kernel.** For M = 6 to 68, K_M ≥ log|2 sin(φ/2)| on a grid of 2,000 points, κ_k ≤ 0,
  and K_M(π/3) ≥ 0, K_M(2π/3) > 0. This is the part of item A.6 that step 2 relies on.
- **The cube-root product.** ∏|z_j − ω||z_j − ω̄| = (Q(1)/L)² on six small Q, to 10⁻⁸.
- **Real Pisot polynomials.** 1,253 Pisot units in case B with δ = 1 and t ≥ 3 (any trace),
  1,142 of them with Q(1) ≠ 0. Neither version of the test fires on any of them. That is
  consistent with (3) but is not evidence for or against the shipped constant: these
  polynomials have a large F₀, far from where the test fires.

## What this review does not cover

- **No Pisot polynomial was shown to be lost.** The gap is in the proof. Whether the
  conclusion is still true in a given slice is settled only by rerunning it.
- **Item A.6 is assumed.** Step 2 uses the kernel K_M and step 1 the product bound. I
  rederived both for this use and checked the kernel numerically, but A.6 has its own entry.
- **The slices that did not finish** in the table above are open until they are rerun.
- **Second reviewer.** The derivation is short. A check by a model other than Fable and
  MUSE would settle whether (3) is right.

## Fix

PR [#128](https://github.com/d-day/pisot-search/pull/128), merged 2026-12-22, changes `0.5*b` to `b` on line 179 and moves the
reset of `force_q1_zero`. Drew approved it. A node uses the corrected test only once it
runs that build. Any B, δ = 1 cell finished on an older build needs its slices from the
table above rerun.
