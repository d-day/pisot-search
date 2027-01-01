# Review of item A.1: ASTRA's whole-branch L caps

*Reviewer: Fable, 2026-12-22. Reviewed: [ASTRA-branches.md](../ASTRA-branches.md), the
files in `docs/ASTRA-branches.zip`, and `ASTRA_EXCL_L` in `muse-resume/pipeline/worker.py`
on `main` at `b2cb742`.*

**Verdict: reviewed, no gap found.** The two things ASTRA's note asked to have checked,
the pole representation and the factor cases, are both correct. The 48 certificates
recompute with separate code, and the table in `worker.py` matches them.

**A separate problem turned up, and this PR closes it.** For t ≤ 11 the worker does not
use ASTRA's caps. It uses an older table (`CLAIMED`), which an earlier report in this
repository found unproven. That table was not on the review list. ASTRA's method, run
on t = 2 to 11, proves caps that are tighter than the older table in every cell. See
"The older caps table" below.

## The claim

Fix t, a case (A or B), δ and a leading coefficient L. ASTRA gives, for each of the 23
cells with 12 ≤ t ≤ 17 and degree ≤ 37, a threshold L₀ and claims that no Pisot unit of
trace −2 exists in that cell with L ≥ L₀. The worker skips those L.

## The argument, checked step by step

I rederived each step from the definitions. Notation as in ASTRA's note: ε = 1 in case
A and 0 in case B, n = 2t + ε, the degree is n + δ + 2, and H = (P\* − sP)/z up to sign,
with |leading coefficient| = L.

| Step | Section | What it needs | Checked |
|---|---|---|---|
| Poles and masses | 1 | The n + δ roots of H are distinct and on the circle, each with mass r = \|P\*(ζ)\| / \|H′(ζ)\| > 0 | Yes. Same setup as [item A.2](deadlift_A2_astra_exact_verifier.md); rederived here |
| First moment | 1 | −Σζ = 2 + L(1 + F)/2, where F is the total mass | Yes. It is the coefficient of z in P\* = G·(P\* − sP). For trace −k the 2 becomes k |
| Factor cases | 1 | H = (z + 1)^δ Φ₃^f Φ₄^g R₀: every Pisot unit of the cell is in exactly one case | Yes. Roots are simple, so each factor appears at most once; the checker requires a certificate for f = 0 and f = 1, and for both g where the fourth-root split is used |
| Resultant | 1 | ∏ \|P\*(ζ)\| ≥ L^−degree over the roots of R₀ | Yes. Res(R₀, P\*) is a nonzero integer |
| Derivative product | 1 | ∏ \|H′(ζ)\| = L^N Δ (X/L)^δ (Y/L)^{2f} (Z/L)^{2g} | Yes |
| Mass removed at −1 | 1 | r ≥ 1/(2^g X), because P\*(−1) is a nonzero integer and H′(−1) = 2^g R₀(−1) | Yes |
| Mass removed at the cube roots | 1 | Each r ≥ 1/(√3 Y): \|P\*(ω)\|² is a positive integer, \|Φ₃′(ω)\| = √3, \|ω + 1\| = \|Φ₄(ω)\| = 1 | Yes |
| Mass removed at ±i | 1 | The pair has mass ≥ 1/Z when δ = 0 | Yes. The checker refuses the split unless δ = f = 0 and the case is B |
| −1 absent | 1 | X ≥ 2^{1−g}. Case A: H(−1) = ±2Q(0). Case B, δ = 0: H(−1) = ±2P(−1) | Yes |
| Cube roots absent | 1 | Y ≥ 1, and Y ≥ √3 in case A from the factor z − 1 | Yes |
| ±i absent, in the split | 1 | Z = \|Q(2)\| ≥ 2 because Q(0) = ±2P(−1) is even and Q(2) ≡ Q(0) mod 2 | Yes |
| AM–GM | 1 | The N remaining masses sum to at most F − e | Yes |
| Energy bound | 2 | K_M ≥ log\|2 sin(θ/2)\|; the interaction term I between the added charges | Yes. I recomputed all six distances between the added sites |
| Removing X, Y, Z | 3 | Weighted AM–GM over the removed sites, floors at the absent ones | Yes |
| Removing the moments | 4 | Adding Σ\|P₀(−ζ)\|² ≥ 0 and completing squares needs w_k > 0 | Yes. Using a lower bound for w_k is safe |
| All larger L | 4 | After the maximum over x, L appears only in U log L − w h L | Yes |
| Kernel constants | 5 | p = (v + log M)/M, v = 1 − log M + H₁ with 0 ≤ H₁ ≤ 2/(M² − 1), w₁ = 1 − 2/M, and the lower bounds for w_k | The first by a short proof; the rest numerically, see below |
| The checker | | `check_branches.py` computes the expression of section 4 with every rounding upward | Yes, line by line |

Two remarks that follow from the argument:

* **The caps also hold for trace −3 and below.** The trace enters only through the first
  moment, and the certificate expression decreases as k grows. The worker does not use
  this: it refuses caps for any trace other than −2.
* **The thresholds do not depend on the older caps table** or on any ceiling for L.

## Tests

`analysis/astra/caps_check.py` (new). Output: `analysis/astra/caps_check_run.txt`.

**ASTRA's own checkers.** `check_branches.py` passes (48 certificates, 78 of 263 tasks
removed) and regenerates the shipped table exactly. `crosscheck.py` passes.

**`witnesses`: the 48 certificates recomputed.** I wrote the certificate expression again
from section 4 of the note, with logarithms enclosed by mpmath interval arithmetic
instead of ASTRA's series. All 48 are negative with the slope condition. The bounds
differ from the shipped ones by less than 10⁻⁶; the least negative is −0.0659 (t = 17,
B1), as ASTRA reports. Every cell has a certificate for each factor case, and the 23
thresholds are identical to `ASTRA_EXCL_L` in `worker.py`.

**`kernel`: section 5.** For each M from 6 to 60 I built K_M from its definition (equal
to log|2 sin(θ/2)| and to its slope at the nonzero Mth roots of unity) by solving the
linear system at 120 digits. In every case the constant term, K_M(0), the first weight
and the lower bounds for the other weights agree with section 5, and K_M is above the
logarithm at 4,000 test points. The certificates use M from 13 to 52.

**`premises`: sections 1 to 4 on real Pisot polynomials.** A certificate is a statement
about every Pisot unit in a cell, so each fact it uses can be tested on real Pisot unit
polynomials. I used the 5,142 from the item A.2 test (degree 4 to 37, trace ≥ 0) and the
five known ones of negative trace (degree 16, 38 and 72), with the trace as a parameter.
33 minutes on one core.

| | Count |
|---|---|
| Pisot unit polynomials | 5,147 |
| Checked without the fourth-root split | 5,113 |
| Checked again with the split (case B, δ = 0, no cube roots) | 1,444 |
| Skipped: no pole left after removing factors | 49 |
| **Failed any check** | **0** |

The first-moment identity, the positivity of every mass, the derivative product and the
AM–GM step held every time. For the floors, the smallest ratio seen is exactly 1 in
every row, and the floor is often met with equality, so none of them could be raised:

| Fact used by the proof | Times checked | Smallest value / floor | Met with equality |
|---|---:|---:|---:|
| \|Res(R₀, P\*)\| ≥ 1 | 6,557 | 1 | 216 |
| Mass at −1 | 2,824 | 1 | 561 |
| Mass at the cube roots | 721 | 1 | 145 |
| Mass at ±i | 204 | 1 | 92 |
| \|R₀(−1)\| when −1 is absent | 3,733 | 1 | 1,444 |
| \|R₀(ω)\| when the cube roots are absent | 5,836 | 1 | 2,233 |
| \|R₀(i)\| in the split when ±i is absent | 1,240 | 1 | 461 |

The energy inequality of section 2, with random extra charges, held 6,557 times; its
smallest slack is 0 to rounding. The final certificate expression, evaluated exactly at
each polynomial's own L and trace with two choices of parameters, was never negative
(13,114 evaluations, smallest value 4.99). That last test is weak: real polynomials sit
far from the boundary, so it would not notice a small error. The floor tests above are
the sharp ones.

## The older caps table

`worker.py` runs with `--caps-mode certified`. In that mode the cap on L is the smaller of
ASTRA's threshold and an older table, `CLAIMED`, indexed by degree. ASTRA's table covers
every cell with 12 ≤ t ≤ 17 and is tighter there, so the older table decides nothing for
those t. **For t ≤ 11 the older table is the only cap**, and t ≤ 11 is reported as closed.
(An optional exclusions file can remove more cells; the cluster scripts do not set it.)

The older table has no proof in this repository:

* It is credited to `analysis/subagent1_cap_lp.py` (a Smyth-type linear programme).
* `muse-resume/handoff_verify2/caps/REPORT.md` tried to reproduce it and concluded "all
  nine claimed caps are unproven as stated".
* It is not on the review list, and the certificates describe the search as conditional
  on it.

I ran ASTRA's own optimiser, unchanged, on t = 2 to 11 and verified the result with exact
arithmetic (`caps_check.py low`):

| t | B0 | B1 | A0 | A1 | Older table excludes from (case A / case B) |
|---|---:|---:|---:|---:|---|
| 2 | 2 | 2 | 3 | 2 | 7 / 10 |
| 3 | 3 | 2 | 4 | 2 | 7 / 10 |
| 4 | 3 | 2 | 4 | 2 | 7 / 10 |
| 5 | 4 | 2 | 4 | 2 | 7 / 10 |
| 6 | 4 | 3 | 4 | 3 | 7 / 10 |
| 7 | 4 | 4 | 4 | 3 | 7 / 10 |
| 8 | 4 | 5 | 4 | 5 | 7 / 10 |
| 9 | 6 | 6 | 6 | 6 | 7 / 10 |
| 10 | 7 | 7 | 7 | 7 | 10 / 10 (B0), 11 (B1) |
| 11 | 8 | 8 | 8 | 7 | 10 / 11 |

The middle columns are the first excluded L proved by the new certificates. All 81
certificates are negative with the slope condition; the least negative is −0.051 (t = 7,
A1). In all 40 cells the proved threshold is at or below the older one.

So every L that the search skipped at t ≤ 11 because of the older table is excluded by a
certificate of ASTRA's kind. The searched range was larger than it needed to be, never
smaller. **This PR does not change `worker.py`.** What changes is the status of the
t ≤ 11 results: they no longer rest on the unproven linear programme, but on these 81
certificates, which have had the same review as ASTRA's 48 and no more.

## Limits of this review

* **One reviewer, and not a fresh one for the new part.** I reviewed ASTRA's 48
  certificates, but I produced the 81 for t ≤ 11 myself with ASTRA's optimiser. Both sets
  need a reviewer from another model, working from the claim and the files.
* **Real Pisot units of trace −2 are too rare to test on.** The premises test uses real
  Pisot polynomials of other traces, with the trace as a parameter. One polynomial of
  trace −2 is known (degree 38); it is included and passes.
* **Kernel closed forms are confirmed numerically, not rederived.** For M = 6 to 60 the
  kernel built from its definition agrees with section 5 to 40 digits. That K_M lies above
  the logarithm, and the formula for the constant term, I did prove by hand.
* **Out of scope.** Whether `enum_q` lists every Q below the caps, and the L = 1 claim
  (item 4).
