# Review of item A.3: the endpoint-dual cut for B1

*Reviewer: Fable, 2026-12-22. Reviewed: [ASTRA-early.md](../ASTRA-early.md), `certify.py` in
`docs/ASTRA-early.zip`, and `ed_init`, `ed_prepare`, `ed_cut` in
`muse-resume/pipeline/enum_q.c`.*

**Verdict: reviewed, no gap found.** The inequality is correct, the C code computes the
stated formula, and its rounding error is about 750,000 times smaller than its margin.
The open question on the list ("check that the margin covers the rounding error") is
answered: it does, with room to spare.

## The claim

In case B with δ = 1, the point z = −1 is a pole. For a prefix c₁..c_n of power sums, and
any extra charge λ ≥ 0 at that pole, every valid polynomial satisfies

    U_n(1 + λ) + (2N + 3) log L + N log(F/N) + J(λ) ≥ 0,

with N = 2t, F the total mass, U_n(a) the energy bound with charge a/2 at −1, and
J(λ) = λ log(LFλ/(N + λ)) + N log(N/(N + λ)). The search rejects a prefix when the left
side is negative for one of eleven values of λ. Since F depends only on the first
coefficient, whole branches can go at depth 1.

## The argument, checked step by step

| Step | What it needs | Checked |
|---|---|---|
| Total mass | F = 2(A₁ + L)/L² − 4/L − 1 | Yes. The first-moment identity of [item A.1](no-fly-zone_A1_astra_L_caps.md) with k = 2, ε = 0, δ = 1. `cur_F0` in the code is the same expression |
| Mass at −1 | At least 1/m, m = \|Q(0)\| | Yes. The mass is \|P(−1)\|/m, and P(−1) is a nonzero integer |
| AM–GM | log Δ + log(m/L) + (2N + 3) log L + N log((F − 1/m)/N) ≥ 0, Δ the product of the distances between the other N poles | Yes. The product of their masses is at least L^−(2N+3)·(L/m)/Δ, because Res(P\*, A) is a nonzero integer; their sum is at most F − 1/m |
| Energy with a charge | log Δ + a·log(m/L) ≤ U_n(a) for a ≥ 0 | Yes. The charged energy inequality of item A.1 for the kernel of order N; the terms k > n are dropped, which needs w_k ≥ 0 |
| Removing m | The worst m is (N + λ)/(λF), which gives J(λ) | Yes. With a = 1 + λ the two lines combine to U_n(1 + λ) − λ log(m/L) + N log((F − 1/m)/N) + …, and the maximum over real m > 1/F is at that point |
| Any λ may be tried | The inequality holds for every λ ≥ 0 | Yes. So a fixed grid loses strength, never correctness |
| Constant work per node | U_n(1 + λ) = U_n(1) + λ[U_n(1) − U_n(0)] + λ(1 + λ) Σ_{k>n} w_k/4 | Yes. U_n is quadratic in the charge, and K(0) = p − Σ w_k fixes the coefficient |
| F rounded up | The left side grows with F | Yes. It contains (N + λ) log F and nothing else in F |

## The C code against the formula

| Formula | Code |
|---|---|
| U_n(0), U_n(1) | `ck_const_[v][0] + ck_s_[v][n][0]` for variants 0 and 1 of bank member 0 (M = N) |
| Σ_{k>n} w_k/4 | `ed_z[n]`, built in `ed_init` from the same weights |
| (2N + 3) log L + N log(F/N) + J(λ) + λ(1 + λ)·ed_z | `ed_bias[n][i]`, built in `ed_prepare` once per first coefficient, with F raised by a factor 1 + 10⁻⁶ |
| Reject | `val < -1e-6` |

The cut is switched on only for trace −2, mode B1, N < 64, and only when the first bank
member has M = N and there are exactly two variants. It reads the two running sums after
`ck_level` has updated them for the current candidate; when the energy bound is not in use
at a node, `ed_cut` is not called there.

**Rounding.** The cut uses a running sum of fewer than 30 products and a handful of
logarithms, all of size below a few thousand. A direct estimate puts the error of `val`
below 3·10⁻⁹. Two things protect it: the threshold 10⁻⁶, and the raised F, which lifts
the value by (N + λ)·10⁻⁶, which is 1.6·10⁻⁵ or more from t = 8 up.

## Tests

`analysis/astra/ed_check.py` (new). Output: `analysis/astra/ed_check_run.txt`.

**ASTRA's script as shipped.** `certify.py` reports 279 strictly negative rational upper
bounds and writes a `certificates.csv` identical to the shipped one.

**`engine`: the C code against exact arithmetic.** I built `enum_q.c` with one change:
`ed_cut` also prints its inputs and its eleven values. Each printed value was computed
again from the integer prefix alone, with the kernel solved from its definition and
50-digit arithmetic.

Eight cells, (t, L) = (8,3), (10,4), (12,4), (13,6), (14,5), (15,5), (16,6), (17,7), each
capped at 3,000,000 nodes per level. Every 97th call was printed, plus every call within
10⁻³ of the threshold, up to 4,000 per cell.

| | |
|---|---:|
| Calls compared | 28,395 |
| Values compared | 312,345 |
| Calls where the C code cuts | 18,602 |
| Calls where exact arithmetic cuts | 18,641 |
| **C cuts and exact arithmetic does not** | **0** |
| Exact cuts and C does not (lost to the margin, harmless) | 39 |

| Quantity | Largest difference, C against exact |
|---|---:|
| F, relative | 2.5·10⁻¹⁶ |
| Running sums U_n(0), U_n(1) | 7.8·10⁻¹⁴ |
| The value tested | 1.3·10⁻¹² |

The threshold is 10⁻⁶, about 750,000 times the largest error seen. Among all the cuts the
C code made, the exact value closest to zero was −3.4·10⁻⁵, which is the raised F at work.

**`premises`: the inequality on real Pisot polynomials.** No Pisot unit of trace −2 exists
in case B with δ = 1 in the range searched, so the test uses real Pisot units of other
traces, with the trace as a parameter in F.

| Fact used by the proof | Result |
|---|---|
| Real Pisot unit polynomials in case B with δ = 1 | 1,403 |
| F equals the total mass | 1,403 of 1,403 |
| Mass at −1 is at least 1/\|Q(0)\| | 1,403 of 1,403; equal to it in 262 |
| The AM–GM step | 1,403 of 1,403 |
| The energy inequality, at every depth and every charge | 130,500 of 130,500 |
| The cut expression is never negative | 130,500 of 130,500 |

The smallest value of the cut expression on a real polynomial was 0.0159, and it came
below 1 on 16 polynomials. So the test has little room: a formula that was too strong by a
small amount would have rejected a real polynomial here.

## Limits of this review

* **One reviewer.** A second review from another model is still wanted.
* **The rounding result is measured, not proved.** It covers sampled calls in eight
  (t, L) cells with a node cap, on one compiler and one CPU. The analytic estimate above
  agrees with it, but is not a formal error bound.
* **No real example at trace −2.** The premises are tested at other traces. The proof does
  not depend on the trace except through F.
* **Out of scope.** `phi3_forces_q1_zero` (item 7) and the cube-pair cut (section B) use
  the same tables and are not reviewed here.
