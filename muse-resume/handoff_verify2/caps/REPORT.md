# Claim group 1 verification: degree-dependent L caps

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

> **Cleanup note.** `lp2.py`, `weaker_caps.py` and `lpS.py` are kept here. `energy.py`, `joint.py` and `lp_explore.py`, which this report also names, were removed in the dead-code cleanup; they are in git tag `archive-2026-12`.

## Verdict summary

**All nine claimed caps are UNPROVEN AS STATED.** The handoff gives no
definition of `S` or `delta_odd`, no list of the 39 auxiliary polynomials,
no weights/`alpha`/`beta`, no formula coupling the Smyth LP to the
residue/AM-GM terms, and no convexity/interval certificate; the cited
`subagent1_cap_lp.py` is not in the workspace (searched
`~/workspace/pisot-trace-minus2/`). The caps are not reproduced by a
correctly-derived Smyth root-sum LP alone: at `L = cap+1`, `d = dmax`,
that LP (even assuming the favourable case `S = empty`) falls short by
0.11–1.69 in root-sum units in most cases, and by 0.92–2.87 once
special-factor splitting is included (table below). Closing the gap
requires exactly the unspecified AM-GM/F0 coupling. Weaker caps obtained
from our LP are in §5. The mod-2 theorem is **true** (§4, with a bonus
`2 | Q(4)`). The edge-case claim is plausible only under one specific
interpretation of "slack" (§6).

Notation correction: case B residue sum is
`F0 = 2a1/L^2 - 4/L - 1` (handoff), not `-4/L - 1`; the latter is
inconsistent with the stated ceiling. Below `a1` is the second
coefficient of `A` (`A = L z^degA + a1 z^degA-1 + ...`).

## 1. Setup and root-sum ceiling (re-derived)

`Q(y) = L prod_j (y - y_j) in Z[y]`, `y_j = 2 + 2cos(theta_j) in (0,4)`
distinct, `t = floor(degA/2)`, `delta = degA mod 2` (this must be
`delta_odd`: `delta=1` iff `A` has the forced factor `z+1`).
`A(z) = (z+1)^delta z^t Q(y)`, `y = z + z^-1 + 2`.
Sum of roots of `A` gives `sum y_j = 2t + delta - a1/L`, so `F0 > 0` is
exactly

- A (`c0=+1`): `Y := sum y_j < 2t + delta - (3 + L/2)`
- B (`c0=-1`): `Y < 2t + delta - (2 + L/2)`

Also `Y in (1/L)Z` (a1 integrality), `|Q(0)| = L prod y_j >= 1`,
`Q(4) = L prod(4-y_j) >= 1`, both integers.

## 2. Smyth LP for non-monic Q (derived) and what is missing

For any auxiliary `h in Z[y]` sharing no root with `Q`,
`Res(Q,h) = L^{deg h} prod_j h(y_j)` is a nonzero integer, hence
`sum_j log|h(y_j)| >= -(deg h) log L`. (Leading coefficient of `h` is
irrelevant; only `deg h` enters. Non-monic examples that actually get
weight in our LP: `2y-1`, `2y^2-4y+1`, `3y^2-7y+3`.) With weights
`w_h >= 0`, `phi(y) = sum_h w_h log|h(y)|`, if

    phi(y) <= alpha*y + beta   on (0,4),  alpha > 0

(normalise `alpha=1`), then
`Y >= -t*beta - (sum_h w_h deg h) log L`.
The `log L` penalty (coefficient `D = sum w_h deg h ~ 2.07` in our
optimum, `beta ~ -1.71`) is the whole difficulty at finite `t`: the
asymptotic mean bound `1.71` is cut by `D log L / t ~ 0.33` at
`t=17, L=15`.

Two complications the handoff does not address:

1. **Special factors (`S`?).** If some `y_j` is a root of a used `h`,
   the resultant vanishes. One must split `Q = Q_S * Q_rem` where `Q_S`
   is the product of irreducible factors dividing some used `h`
   (e.g. `y-1, y-2, Q_5=y^2-3y+1, Q_7, Q_8, ...` cyclotomic-type
   factors, plus non-monic ones like `2y-1`), apply the LP to `Q_rem`
   (degree `t-t_S`, lead `L/l_S`), and add the known `Y_S`. Low-mean
   special factors (`y-1`: mean 1; `Q_5`: mean 1.5; `Q_7`: mean 5/3)
   create a deficit of up to ~1.2 in `Y` versus the `S=empty` bound.
   Presumably `S` is this set, but it is never defined, and `S` already
   denotes the polynomial `P*+P` in case B.
2. **Certification of `phi(y) <= y + beta`.** For real-rooted `h`,
   `log|h|` is strictly concave on each interval between consecutive
   roots (`(log|h|)'' = -sum 1/(y-r_i)^2`), so `phi(y)-y` is strictly
   concave there (equivalently `-phi` strictly convex — presumably the
   "strict-convexity certification"), with a unique maximum located by
   the decreasing derivative. A certificate needs: the 39 polynomials,
   rational weights, the interval list, and interval-arithmetic bounds
   on each maximum (plus endpoint behaviour `phi -> -inf` at roots).
   None is supplied. Our grid LP has fine-grid excess ~6e-5, so this
   step is feasible but not present.

## 3. AM-GM / residue coupling: the missing ingredient

With `D = T` (case A) or `S` (case B), residues
`r_zeta = P(zeta)/(zeta D'(zeta)) > 0` at roots `zeta` of `A` sum to
`F0` (plus `1/|A(1)|` in case A). Per irreducible factor `g` of `A`
(degree `e`, lead `L_g`), AM-GM gives the stage-2 term
`e * (L_g^{-d} / prod_{zeta in g} |D'(zeta)|)^{1/e} <= sum_{zeta in g} r_zeta`,
using `|prod P(zeta)| >= L_g^{-d}` (resultant). In `Q` variables
`|D'(zeta)|` involves `|Q'(y_j)|`, `y_j`, `4-y_j` (e.g. case B:
`|D'| = y_j^{delta/2} sqrt(y_j(4-y_j)) |Q'(y_j)|`).

Crucially, lower-bounding these terms requires **upper** bounds on
`prod |D'(zeta)|`, i.e. on resultants `Res(Q_S, Q_rem)` and on the
discriminant-type product `prod |Q'(y_j)|`. Resultant integrality alone
gives the wrong direction (`|Res| >= 1`). Upper bounds must come from
pointwise auxiliary inequalities `log|h(y)| <= alpha y + beta` combined
with the ceiling on `Y_rem`, optimised jointly over `S`, the remainder
root distribution, and `a1` (through `F0`). This joint LP — its
variables, constraints, and dual certificate — is entirely unspecified
in the handoff. Magnitude check: at `L=cap+1` the needed extra
contribution is `2*gap/L ~ 0.15–0.5` in `F0` units, while a naive
single-factor AM-GM term is only `~2t/L^2 * O(0.25) ~ 0.03–0.09`; so
the coupling has to do real work via the special-factor terms and
distribution constraints. It may well be possible, but as stated it is
an assertion, not a proof. (A direct joint atom optimisation attempt
timed out inconclusively; not used.)

Also unspecified: monotonicity in `d` (a cap at `dmax` must rule out
every `d <= dmax`, both parities of `delta`), monotonicity in `L`
above `cap+1`, content of `Q`, and factor-lead splitting.

## 4. Mod-2 resultant theorem: TRUE (plus bonus)

Case B, `d` even: `S(z) = P*(z)+P(z) = -zA(z)`, `degA = d-2` even,
`delta=0`, `A(z) = z^t Q(y)`. At `z=-1`:
`P*(-1) = (-1)^d P(-1) = P(-1)`, so `A(-1) = S(-1) = 2P(-1)`.
`P(-1) != 0` (no root of `P` on `|z|=1`), hence `A(-1)` is a nonzero
even integer. Since `y=0` at `z=-1`, `Q(0) = (-1)^t A(-1)`, so
**`2 | Q(0)`, `Q(0) != 0`**. ∎
Bonus, same argument at `z=1`: `A(1) = -S(1) = -2P(1)`, so for case B
with `delta=0` also **`2 | Q(4)`**. In the LP these give rewards
`w_{y} log 2` and `w_{y-4} log 2` respectively (the first is worth
~0.48 in `Y` at `w_y ~ 0.70`; the second is worth ~0 since the LP puts
no weight on `y-4`). After splitting off `Q_S`, the reward applies to
the remainder only if `Q_S(0)` (resp. `Q_S(4)`) is odd.

## 5. Numerical LP results

Dictionary: `y-k (k=0..4)`, cyclotomic `Q_n` for `n=5..40`, and small
non-monic quadratics/linears (49 polys; `lp2.py`). Grid LP (1201–1601
points), `alpha=1`. `gap = ceiling - LB` at `L=cap+1, d=dmax`;
`slack_Ssplit` = shortfall after optimising `phi` jointly with all
special-factor subsets `S` (`lpS.py`, DP over subsets; positive =
not ruled out by root-sum LP alone).

| dmax | case | cap | L=cap+1 | t | delta | ceil | LB (S=empty) | gap | slack (S-split) |
|---:|:---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 22 | A | 6 | 7 | 9 | 1 | 12.5 | 11.408 | +1.092 | 2.063 |
| 22 | B | 9 | 10 | 10 | 0 | 13.0 | 12.888 | +0.112 | 1.111 |
| 25 | A | 9 | 10 | 11 | 0 | 14.0 | 14.096 | −0.096 | 0.923 |
| 25 | B | 10 | 11 | 11 | 1 | 15.5 | 13.904 | +1.596 | 2.626 |
| 28 | A | 9 | 10 | 12 | 1 | 17.0 | 15.802 | +1.198 | 2.257 |
| 28 | B | 12 | 13 | 13 | 0 | 17.5 | 17.464 | +0.036 | 1.280 |
| 30 | A | 11 | 12 | 13 | 1 | 18.0 | 17.138 | +0.862 | 1.949 |
| 30 | B | 13 | 14 | 14 | 0 | 19.0 | 19.019 | −0.019 | 1.251 |
| 32 | A | 11 | 12 | 14 | 1 | 20.0 | 18.846 | +1.154 | 2.281 |
| 32 | B | 13 | 14 | 15 | 0 | 21.0 | 20.726 | +0.274 | 1.584 |
| 34 | A | 12 | 13 | 15 | 1 | 21.5 | 20.391 | +1.109 | 2.273 |
| 34 | B | 14 | 15 | 16 | 0 | 22.5 | 22.294 | +0.206 | 1.552 |
| 35 | A | 13 | 14 | 16 | 0 | 22.0 | 21.949 | +0.051 | 1.219 |
| 35 | B | 14 | 15 | 16 | 1 | 23.5 | 21.808 | +1.692 | 2.871 |
| 36 | A | 13 | 14 | 16 | 1 | 23.0 | 21.949 | +1.051 | 2.219 |
| 36 | B | 15 | 16 | 17 | 0 | 24.0 | 23.872 | +0.128 | 1.491 |
| 37 | A | 14 | 15 | 17 | 0 | 23.5 | 23.518 | −0.018 | 1.180 |
| 37 | B | 15 | 16 | 17 | 1 | 25.0 | 23.385 | +1.615 | 2.797 |

(B even-`d` rows include both mod-2 rewards.) Only three sub-cases are
ruled out by the `S=empty` root-sum LP alone, and none once `S`
splitting is included. Richer dictionaries (all small quadratics;
small cubics) improve `LB` by only ~0.03–0.15, nowhere near the gaps.

**Weaker caps obtained** (single fixed `phi` from the `t=17,L=15` LP,
`beta` padded by 0.002 over fine-grid excess, full `S`-splitting DP,
mod-2 reward, a1 integrality; `weaker_caps.py`). These are LP-numeric:
the `phi(y) <= y+beta` continuum step still needs the interval
derivative certificate of §2, so treat as rigorous-modulo-that-check,
not as a formal proof.

| dmax | 22 | 25 | 28 | 30 | 32 | 34 | 35 | 36 | 37 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| weaker cap A (`c0=+1`) | 14 | 15 | 17 | 17 | 18 | 19 | 19 | 20 | 20 |
| weaker cap B (`c0=-1`) | 17 | 19 | 19 | 20 | 21 | 21 | 22 | 22 | 23 |
| claimed cap A | 6 | 9 | 9 | 11 | 11 | 12 | 13 | 13 | 14 |
| claimed cap B | 9 | 10 | 12 | 13 | 13 | 14 | 14 | 15 | 15 |

Per-cap verdict: **every claimed cap — unproven as stated; weaker bound
obtained as above.** No cap is reproduced.

## 6. Edge cases

`d=37, A, L=14` (`t=17, delta=0`, ceiling `Y<24`) and
`d=36, B, L=15` (`t=17, delta=0`, ceiling `Y<24.5`): the `delta=0`
part is consistent. But "slack < 0.028" cannot be root-sum slack: our
`S=empty` LP gaps there are 0.338 and 0.494 respectively, and if the
true `Y`-lower-bound were within 0.028 of the ceiling, a1 integrality
(`Y in (1/L)Z`) would kill both cases outright
(`a1 in (140, 140.39]` resp. `(142.5, 142.92]`, no integer), rather
than pinning `a1` to 2–4 values. The claim is coherent only if slack
is measured in `F0` units: `F0` steps by `2/L^2 = 0.0102` (L=14) /
`0.0089` (L=15) per unit `a1`, so slack 0.028 ≈ 3 values of `a1`, and
the required AM-GM contribution beyond our sum-LP is
`2*0.338/14 = 0.048` resp. `2*0.494/15 = 0.066` in `F0`, of which all
but <0.028 must be supplied by the unspecified coupling. Plausible
magnitude, not verified. "Only `S=empty` survives" is likewise
unverifiable without the definition of `S` and the per-`S` bounds;
note `S` nonempty is exactly where the root-sum LP is weakest, so the
AM-GM terms for special factors must more than compensate a deficit of
up to ~1.2 in `Y` (~0.17 in `F0` at L=14).

## 7. Precise gaps to close for certification

1. Define `S`, `delta_odd`; list the 39 auxiliary polynomials.
2. Give weights/`alpha`/`beta` for each `(case, d, L, S, delta)` (or a
   uniform `phi`), with rational rounding.
3. Interval/derivative certificate for `phi(y) <= alpha y + beta` on
   each subinterval of `(0,4)`.
4. Exact AM-GM coupling: per-factor term formula in `Q` variables,
   upper bounds on `prod|D'|` / resultants from the auxiliary
   inequalities and ceiling, and how they combine with `F0(a1)`.
5. Treatment of special factors, content, factor leads, repeated
   factors; parity rewards after splitting.
6. Monotonicity/coverage: all `d <= dmax`, both `delta`, all
   `L > cap` (not just `cap+1`).
7. Definition of "slack" in the edge cases and the per-`S` table.

Scripts: `lp_explore.py` (dictionary growth), `lp2.py` (49-poly LP +
mod-2 rewards), `lpS.py` (joint phi + S-splitting LP), `weaker_caps.py`
(fixed-phi weaker caps), `energy.py` (discriminant-energy check: weak,
margin >20 — not the mechanism), `joint.py` (timed out, inconclusive).
