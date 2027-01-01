# Review of item A.8: ASTRA's mass-moment prefix prune

*Reviewer: Fable, 2026-12-22. Code reviewed: `astra_compute_m_bounds`, `astra_dfs`,
`astra_branch_feasible`, `astra_mode_prune` and the table set-up in
`muse-resume/pipeline/enum_q.c` on `main` at `1133f1d` (added in commit `55702cd`).
There was no write-up, so the argument below is reconstructed from the code.*

**Verdict: reviewed, no gap found in the argument. The floating-point margins are not
proved, only measured.** Every test the prune applies is a necessary condition for a Pisot
polynomial. The prune does its arithmetic in double precision with fixed tolerances, and I
could not turn those into a proof. I measured them instead: 24,325 of the prune's decisions, replayed in exact arithmetic, were all confirmed, and the rounding error stayed 57,000 times below the slack.

## The claim

At a prefix E₁..E_n with n < t, in one of the four cases, `astra_branch_feasible` returns 0
only if no Pisot polynomial has a Q that starts with this prefix. The search then drops the
prefix. It is on automatically for L ≥ 7 (`ENUM_Q_ASTRA` overrides).

## The argument

Notation as in the [A.2 review](deadlift_A2_astra_exact_verifier.md). G = P\*/D has the expansion
g₀/z + g₁ + g₂z + …, with g₀ = −1/L, g₁ = (1 + F₀)/2, g₂ = μ₁ + 1/L and g_{m+1} = μ_m for
m ≥ 2, where μ_m = Σ r_ζ ζ^m is the m-th moment of the masses.

**The search variable.** P\* = G·D, so the coefficient of z^{m+1} in P\* is

  c = Σ_{i≤m} g_i D_{m+2−i} − L g_{m+1},

an integer. D₁..D_{n+1} depend only on E₁..E_n. So once μ₁..μ_{m−1} are fixed, each allowed
integer c gives one value of μ_m, and the prune walks over the integers c for m = 1..n − 1.
If every walk dies, no P exists.

**The reduced measure.** The mass at −1 is at least w₋ = 1/(|D′(−1)|) ≥ 1/(2^{[case A]} Q0_max)
when δ = 1, and likewise w₊ at +1 in case A. Subtracting these leaves a positive measure ν
of total mass M = F₀ − w₋ − w₊, with moments ν_m = μ_m − (−1)^m w₋ − w₊. It contains the
N = 2t pair masses r_j.

**AM-GM.** ∏ r_j ≥ L^{−(d+N)}/𝒟, where 𝒟 = Δ f(0)^δ |f(4)|^{[case A]}, and the search already
has an upper bound `logD` on log 𝒟 for this prefix. So for any positive weights h_j,

  Σ r_j h_j ≥ A · (∏ h_j)^{1/N},  A = N (L^{−(d+N)} e^{−logD})^{1/N}.  (1)

With h = 1 this is A ≤ M, the first rejection.

**Moment bounds.** For s > 1, s ± cos(mθ) is positive on the circle, so by (1)

  sM ± ν_m ≥ Σ r_j (s ± cos mθ_j) ≥ A · exp( mean_j log(s ± cos mθ_j) ).  (2)

Each lower bound on that mean gives a two-sided bound on ν_m. The code uses three.

- **Fourier minorant.** With ρ = s − √(s² − 1), 2s + 2cos φ = |1 + ρe^{iφ}|²/ρ, so
  log(2s + 2cos φ) = −log ρ + 2Σ_{r≥1} (−1)^{r−1} ρ^r cos(rφ)/r. Averaged over the z_j the
  r-th term is (−1)^{r−1} ρ^r c_{rm}/(rt), where c_k = Σ z_j^k. The c_{rm} with rm ≤ n are
  known from the prefix. The others satisfy |c_k| ≤ N, which costs at most
  2(−log(1 − ρ) − Σ_{r≤K} ρ^r/r) with K = ⌊n/m⌋. That is `astra_base_` and `astra_coeff_`.
- **Endpoint (m = 1).** At s = 1, ∏(2 + 2cos θ_j) = f(0)², and f(0) ≥ q0_floor/L. Likewise
  with f(4).
- **Chord.** log(s + x) is concave, so it lies above its chord on [−1, 1]. The mean is at
  least ½(1 + u) log(s + 1) + ½(1 − u) log(s − 1) with u = c_m/N.

**Positive semidefinite moments.** ν is a positive measure, so its Toeplitz matrix is
positive semidefinite. The Levinson recursion turns that into |pred + ν_m| ≤ β at each
level, an interval for ν_m and so for c.

## Checked against the code

| Step | Lines | Checked |
|---|---|---|
| F₀, D₁..D_{n+1} for both cases and both δ | 555–556, 583–590 | Yes |
| g₀, g₁, the 1/L shift at m = 1 | 592–593, 502 | Yes |
| The integer c and the value of g_{m+1} it gives | 499–507, 522–525 | Yes |
| Mass floors at −1 and +1 | 559–562 | Yes. D′(−1) = ±Q(0) or ±2Q(0), D′(1) = ±Q(4) or ±2Q(4) |
| A and the first rejection | 564–568 | Yes, given `logD` is an upper bound (item A.6) |
| Fourier minorant tables | 1939–1954 | Yes, including the sign pattern for s − cos |
| The three moment bounds | 440–471 | Yes |
| Shift between ν_m and μ_m | 472–474, 486, 524 | Yes |
| Levinson recursion and its interval | 489–497, 528–544 | Yes. It is the same recursion as `vb_levinson` |
| Every integer in the range is visited | 509–521 | Yes, including ranges with a negative midpoint |
| Budget and overflow exits | 481, 501, 547 | Yes, all answer "feasible" |
| The five modes pass the right case and bound | 602–631 | Yes. A1B0 prunes only if both cases are dead |

All rounding choices in the tables go in the safe direction except one clamp
(`if(tail < 0) tail = 0`, line 1950), which can only matter at the 10⁻¹⁹ level.

## Floating point

This is the part I could not prove. The walk keeps g and the sum Σ g_i D_{m+2−i} in double
precision. The D_j are integers as large as L·C(2t, j), and the sum can cancel. The code
allows a slack of 10⁻⁵ on the integer c, plus L·10⁻⁵(1 + F₀) from the padding of the moment
bounds, and relative 10⁻⁶ on A and M.

- **What would go wrong:** if the rounding error in that sum exceeded the slack, the walk
  could step past the true integer and prune a prefix that has a valid path.
- **Why a proof is hard:** the error is carried from level to level by a recurrence whose
  growth depends on how the roots of the unknown Q cluster. I found no bound that holds for
  every prefix.
- **What bounds it in practice:** the prune only runs when A ≥ 0.85 M, which forces the
  masses to be nearly equal and the roots well spread. Then the D_j are far below their
  worst case.

`astra_moment_check.py replay` measures it. It prints the inputs of calls in which the
prune answered "no path", and repeats each decision with exact rational arithmetic for g,
the sum and the Levinson recursion, and tolerances of 10⁻⁹.

Command: `python3 analysis/enum_cuts/astra_moment_check.py replay`. Output: `analysis/enum_cuts/astra_replay_run.txt`.
It ran 16 tasks for 30 to 90 seconds each: t = 9 to 17, L = 5 to 10, all five modes, trace −2, prune forced on.

| | Count |
|---|---|
| "No path" decisions replayed | 24,325 |
| Confirmed by the exact search | 24,325 |
| Exact search found a path | **0** |
| Exact search undecided | 0 |

The largest rounding error seen in the sum was 1.9 × 10⁻⁹ (t = 16, L = 10, case B, δ = 1).
The slack there is at least 1.1 × 10⁻⁴, about 57,000 times larger.

The sample is the first 400 decisions of each task and every 997th after that, so it
leans toward the start of each tree. It is evidence for the margins, not a proof.

## Test on real Pisot polynomials

`astra_moment_check.py planted` takes the Pisot unit polynomials of
`analysis/astra/planted_check.py`, computes the true g, masses and moments exactly from
P\*/D, and tests every inequality above on them. It uses the true 𝒟 in (1), so the bounds
are as tight as they can be. It uses no `enum_q` code.

Command: `python3 analysis/enum_cuts/astra_moment_check.py planted`.
Output: `analysis/enum_cuts/astra_planted_run.txt`.

| | Count |
|---|---|
| Pisot unit polynomials with t ≥ 3, all four cases, any trace | 3,363 |
| Moment bounds tested (every level n and every m < n) | 137,362 |
| Of those, tighter than the trivial \|moment\| ≤ mass | 110,732 |
| **Failures of any check** | **0** |

Some of these polynomials have equal pair masses, so AM-GM holds with equality (to
4 × 10⁻¹⁶) and the bounds are tested at their limit.

A first run reported 469 failures of size 10⁻⁸. They came from the test, not the prune:
at exact AM-GM equality it chose s near 10⁸ in the chord bound and lost eight digits to
cancellation. `enum_q` cannot do that, because its 10⁻⁶ padding keeps s below about 500.
The test now applies the same floor.

## What this review does not cover

- **`logD`, `Q0_max`, `Q4_max` and the floors.** The prune takes these from the rest of
  `enum_q`. They are items A.6 and the older exact prunes. If one is wrong, this prune
  inherits the error.
- **The floating-point margins.** Measured on the tasks above, not proved.
- **The setup.** The pole representation and the four cases are those of the A.2 review.
- **Second reviewer.** ASTRA wrote the method, so Fable is independent here. A second
  reviewer is not needed for the argument but would help for the margins.

## Recommendation

No change is needed for soundness on the evidence above. To make the margins provable,
the walk could track Σ|g_i D_{m+2−i}| and answer "feasible" when 10⁻¹⁵ times that sum is
above a tenth of the slack. That only weakens the prune. It is a proof-path change, so it
needs Drew's approval; I have not made it.
