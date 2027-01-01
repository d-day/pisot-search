# Review of item A.2: ASTRA's exact residue-simplex verifier

*Reviewer: Fable, 2026-12-22. Code reviewed: `analysis/astra/verify.py` on `main` at `375c9a8`
(line numbers below are for that file after this PR). Write-up reviewed:
[ASTRA_RESULTS.md](../ASTRA_RESULTS.md) §1 and §4.*

**Verdict: reviewed, no gap found.** Every condition the walk applies is a necessary
condition for a Pisot polynomial, so a walk that runs to full depth keeps every Pisot
polynomial in the simplex. I found two places where soundness depended on Python
assertions being enabled, and fixed them in this PR. The limits of this review are in
the last section; the main one is that I am not an independent reviewer of this file,
because the `astra_candidates` method I added in PR #103 is built on it.

## The claim

Fix a case (A or B), δ, a trace −k and a polynomial Q with leading coefficient L ≥ 1. The
**simplex** of Q is the set of monic integer polynomials P of degree d with P(0) = s = ±1,
second coefficient k, and P\* − sP = D, where D is built from Q (lines 53–57).

`check` returns 0 only if no P in the simplex is Pisot, meaning exactly one root outside
the unit circle and none on it. With `info`, a finished walk also reports the polynomials
it could not rule out, and that list contains every Pisot P in the simplex.

## The argument, checked against the code

I rederived each step from the definitions instead of from ASTRA's note.

**Setup (not in `verify.py`, but everything rests on it).** For a Pisot unit P, the map
P\*/P has modulus 1 on the circle and winding number 2 − d, because P\* has one root
inside the circle and P has d − 1. So it takes the value s at least d − 2 times. D = P\* − sP
vanishes at 0 and has degree at most d − 1, so D/z has exactly those d − 2 roots: all on
the circle, all simple, each crossed with decreasing argument. Since D\* = −sD, the roots
are closed under inversion, and D(1) = 0 exactly when s = 1. That gives the four shapes
the search uses: D = z(z − 1)A (case A) or −zA (case B), with A = (1 + z)^δ z^t Q(z + 1/z + 2)
and Q having distinct roots in (0, 4). The leading coefficient of Q is −D₁ = L.

**Partial fractions.** F = 2P\*/D − 1 is purely imaginary on the circle, so
F = −2/(Lz) + 2z/L + Σ r_ζ (ζ + z)/(ζ − z) with r_ζ = −P\*(ζ)/(ζD′(ζ)) > 0, the reciprocal of
the angular speed at the crossing. Expanding at 0 gives the coefficients of G = P\*/D as
−1/L, (1 + F₀)/2, μ₁ + 1/L, μ₂, …, where μ_j = Σ r_ζ ζ^j and F₀ = μ₀.

| Step | Lines | What it needs | Checked |
|---|---|---|---|
| Total mass F₀ | 58 | The coefficient of z in P\* = G·D is k. With D₂ = L − A₁ (case A) or −A₁ (case B) this gives the formula used | Yes |
| Mass at −1 and at 1 | 61–62 | r = −P\*(ζ)/(ζD′(ζ)) with P\*(ζ) a nonzero integer, so r ≥ 1/\|D′(ζ)\|. D′(−1) = ±2Q(0) or ±Q(0); D′(1) = A(1) | Yes. A negative A(1) still gives a valid (trivial) lower bound |
| Mass at roots of unity of order 3, 4, 6 | 63–70 | ζD′(ζ) = a + bζ in Z[ζ]; r is rational, and r·a, r·b are integers, so r ≥ 1/gcd(a, b) for each of the pair | Yes, including the Horner reduction |
| Product of the other N masses | 71–75 | ∏ r_ζ = \|Res(h, P\*)\| / (L² \|Res(h, D′)\|) and Res(h, P\*) is a nonzero integer | Yes. The L² comes from deg P\* − deg D′ = 2 |
| First rejection | 76–77 | AM–GM on the N free masses against the mass left over | Yes |
| Grid for the next coefficient | 105–107, 113 | The next coefficient of G·D is an integer c and D₁ = −L, so the next moment is (base − c)/L | Yes |
| Range of each moment | 86–87 | \|ν_n\| ≤ M for the remaining positive measure ν of mass M | Yes |
| Tighter range | 88–100 | 2s + b(ζⁿ + ζ⁻ⁿ) ≥ 0 on the circle for s ≥ 1, then AM–GM with ∏ g(ζ) = Res(R, g)²/L^{2n}. The Nth root is rounded down, which only loosens the bound | Yes |
| Across the midpoint | 110–112 | P\*_j − sP\*_{d−j} = D_j | Yes, including the middle coefficient |
| Moment matrix | 114–124 | The Toeplitz matrix of a positive measure is positive semidefinite, so adding 2⁻⁴⁸·I makes its determinant positive | Yes. Denominators are cleared exactly |
| Rebuilding P | 130–137 | First half from G·D, second half from the reciprocity relation | Yes |
| Dropping P with Res(P, P\*) = 0 | 140 | A shared root of P and P\* is a root of D, so it is 0 or on the circle; a Pisot P has neither | Yes |

Each rejection uses only a lower bound on a mass or a necessary inequality, and every
rounding goes in the safe direction. An exception anywhere (for example a zero
denominator when Q has a repeated root) is caught by `pisot_solver`, which then runs LLL.

## Test: does the walk ever lose a real Pisot polynomial?

`analysis/astra/planted_check.py` (new) collects real Pisot unit polynomials, derives
(case, δ, Q, k) for each from D = P\* − sP, runs the walk and checks that the polynomial is
still there. It uses no search code and no ledger. Output of the run below:
`analysis/astra/planted_check_run.txt`.

Command: `python3 analysis/astra/planted_check.py --mutations` (42 minutes on one core).

**Result: no Pisot polynomial was lost.**

| | Count |
|---|---|
| Polynomials tried | 248,898 |
| Skipped because the exact root count hit a tie (not used) | 25,073 |
| Pisot unit polynomials found | 5,142 |
| Kept by the walk on the polynomial's own path | 4,599 |
| No answer on its own path (see below) | 543 |
| **Lost on its own path** | **0** |
| Whole walk run (degree ≤ 8): kept | 1,330 |
| Whole walk run: no answer | 541 |
| **Whole walk run: lost** | **0** |
| Setup failures, exceptions, walks stopped by the cap | 0 |

**The "no answer" cases are not losses.** In all 543, every root of D is at ±1 or a root
of unity of order 3, 4 or 6, so no free mass is left (N ≤ 0, line 71). The walk then
returns "unresolved" without deciding anything, and `pisot_solver` goes on to LLL. These
are all low-degree polynomials (541 of the 543 have degree ≤ 8).

Where the 4,599 kept polynomials come from:

| Source | Degree | Case A δ0 | Case A δ1 | Case B δ0 | Case B δ1 |
|---|---|---|---|---|---|
| Every polynomial with coefficients −3..3 | 4–6 | 54 | 201 | 459 | 103 |
| Random | 7–12 | 12 | 9 | 13 | 30 |
| Families zⁿB(z) + C(z) | 4–6 | 14 | 25 | 100 | 42 |
| | 7–12 | 143 | 131 | 225 | 298 |
| | 13–20 | 149 | 173 | 257 | 355 |
| | 21–38 | 303 | 319 | 478 | 706 |

By leading coefficient of Q: L = 1: 792; L = 2 to 5: 3,756; L > 5: 51. In 1,132 of them Q
has a root at 1, 2 or 3, so the code for roots of unity of order 3, 4 and 6 is used.
All 4,599 have trace ≥ 0. Separately, `verify.controls()` confirms that the walk keeps
the five known negative-trace polynomials on their own paths.

**Would this test notice a broken walk?** I ran it again against eight copies of
`verify.py`, each with one condition made too strict on purpose. This used the 2,103
polynomials of degree ≤ 15 from the exhaustive and family sources that the real walk
keeps. Every broken copy lost some:

| Change made to the walk | Polynomials lost (of 2,103) |
|---|---|
| Mass at −1 doubled | 171 |
| Mass at +1 doubled | 179 |
| Mass at roots of unity of order 3, 4, 6 doubled | 175 |
| First AM–GM bound doubled | 158 |
| Mass product bound without the L² | 47 |
| Moment matrix shift subtracted instead of added | 1,679 |
| Moment range halved | 1,192 |
| Trace term off by one | 1,758 |

So the test is sensitive to each of the conditions in the table above. It says nothing
about a mistake that would only show at trace < 0 or at degrees above 37.

Other checks after the changes in this PR: `pisot_solver.py --self-test` passes, with and
without `python -O`; `verify.py` run as a script passes; `test_recertify`,
`test_certify_rows`, `test_shadow_ledger`, `test_split_deep` and `test_reconcile` pass.

## Fixed in this PR

* **Two soundness checks were `assert` statements.** Under `python -O` they vanish: the
  moment matrix would be built from silently truncated fractions (line 123), and the
  Schur–Cohn root count used by `astra_candidates` would continue past a tie it cannot
  break (`outside`). Nothing in the repository runs Python with `-O`, so no result so far
  is affected. Both now raise `ArithmeticError`, and `pisot_solver` catches that.

## Limits of this review

* **Independence.** The method added in PR #103 depends on this walk, and I wrote it. A
  second reviewer from another model, working from the claim and the files, is still
  worth having. The step PR #103 added (test each polynomial left over with an exact
  root count) has not been reviewed by anyone else.
* **Negative trace is barely tested.** Negative-trace Pisot polynomials are what the
  project is looking for and almost none are known, so the test set is nearly all trace
  ≥ 0. The trace enters the walk only through F₀ (line 58). The five known negative-trace
  polynomials (degree 16, 38 and three of degree 72, all L = 1) are kept on their paths.
* **The whole walk was tested only at low degree.** Above degree 8 the test follows each
  polynomial's own path. That checks every condition on that path, which is what
  soundness needs, but not the bookkeeping of a wide walk.
* **Out of scope.** That `enum_q` lists every Q (items A.1, A.3, A.5–A.8), the LLL
  verifier, and whether a walk stopped by its cap is handled correctly by callers other
  than `pisot_solver`.
