# Verification of handoff claim groups 2+3 (non-units, |c0| >= 2)

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

> **Cleanup note.** `verify.py`, named below, was removed in the dead-code cleanup. It is in git tag `archive-2026-12`.

Setup: P(z) = z^d + 2z^{d-1} + ... + c1 z + c0 in Z[z], trace -2, beta > 1 real,
all other roots |r| < 1, d <= 37. P*(z) = z^d P(1/z) = c0 z^d + c1 z^{d-1} + ... + 2z + 1.
S = P* + P, T = P* - P. Checks reproduced by `verify.py` (symbolic d=3..9,
window arithmetic, synthetic root sets); all computation niced/brief.

## Common facts (proved)

- S: leading c0+1, next c1+2, constant c0+1, palindromic z^d S(1/z) = S(z).
  T: leading c0-1, next c1-2, constant 1-c0, anti-palindromic z^d T(1/z) = -T(z).
  (Symbolically verified.)
- P(1) = prod(1-r_j) < 0 (beta factor negative, complex pairs give |1-r|^2 > 0,
  real roots in (-1,1) give positive factors); integer, so P(1) <= -1.
  (-1)^d P(-1) = prod(1+r_j) > 0; integer, so >= 1. Hence S(1) = 2P(1) < 0,
  T(1) = 0, S(-1) = 0 (d odd) or 2P(-1) > 0 (d even),
  T(-1) = 0 (d even) or -2P(-1) > 0 (d odd).
- Winding/level-crossing: on |z|=1, P != 0 and w := P*/P = e^{i phi(theta)},
  phi continuous, Delta phi = 2pi(wind P* - wind P) = 2pi(1-(d-1)) = -2pi(d-2)
  (P: d-1 roots inside; P*: roots 1/r_j, only 1/beta inside).
  S = 0 on |z|=1 iff w = -1; T = 0 iff w = +1. The half-open interval
  (phi(2pi), phi(0)] has length 2pi(d-2) and contains exactly d-2 levels
  congruent to pi (resp. 0) mod 2pi; IVT gives d-2 *distinct* unit roots of
  S and of T. NOTE: phi' is NOT always negative
  (phi' = sum (|r_j|^2-1)/|z-r_j|^2, beta term positive), so monotonicity/
  interlacing does not follow from winding alone; the distinct-root count
  above does not need it.
- Homotopy: P* +/- lambda P, lambda in [0,1), has no unit roots
  (|w| = 1 != lambda) and 1 root inside, d-1 outside. Hence at lambda = 1,
  S and T each have either all d roots on |z|=1, or d-2 unit roots plus one
  reciprocal pair {r, 1/r}, r real (nonreal off-unit r would force the
  quadruplet r, conj(r), 1/r, 1/conj(r)), one inside, one outside, same sign.

## A. Beta ceiling beta < 11.0533, |c0| bounds — NOT VERIFIED (no certificate)

- The deduction |c0| < beta is correct: |c0| = beta * prod_{others}|r_j|,
  product < 1 (nonzero since |c0| >= 2). So beta < 11.0533 => |c0| <= 11,
  and the tighter rows are equivalent to beta <= 6, 8, 9, 10, 11 at
  d <= 20, 24, 28, 32, 36 respectively.
- But the beta bound itself is far beyond elementary arguments: trace alone
  gives only beta < d-3 (sum of other real parts > -(d-1)), i.e. beta < 34
  at d = 37, and continuous root configurations with beta ~ 20, trace -2,
  |c0| = 11 exist. The bound must use integrality of all coefficients
  (Smyth-type LP / auxiliary polynomial). The handoff gives no LP, dual
  certificate, or auxiliary polynomial, so 11.0533 and the threshold table
  cannot be checked from the document. The thresholds are *consistent* with
  the Q_S/Q_T Smyth lower bounds in C (see below), but that is consistency,
  not verification. GAP: supply the LP dual certificate (auxiliary
  polynomial + exact rational verification) for each (d, L) or beta bound.

## B. Theorem 1 — S pair PROVED; c1 bound proved for c0 <= -2, OFF BY ONE for c0 >= 2

S pair (c0 >= 2): S leading c0+1 > 0, S(1) < 0, so S has a root gamma > 1;
reciprocity gives 1/gamma in (0,1). Together with d-2 distinct unit roots
(winding) that is d distinct roots: exactly d-2 simple unit roots plus the
Salem pair (gamma, 1/gamma). PROVED as stated. (Also S(1) != 0, and
S(-1) != 0 for d even, = 0 simple for d odd.)

c1 bound via Schur-Cohn reduction: B(z) := c0 P*(z) - P(z) = z A1(z), where
A1 has degree d-1, leading c0^2-1, constant term 2c0 - c1.
On |z|=1, |c0 P*| > |P| (since |c0| > 1, |P*| = |P| != 0), so by Rouche B
has the same number of inside roots as c0 P*, namely 1, and no unit roots.
That root is z = 0, so ALL roots of A1 satisfy |s| > 1. Hence
  |2c0 - c1| / (c0^2 - 1) = prod |s| > 1,  i.e.  |c1 - 2c0| > c0^2 - 1.
A1 has no roots in [-1,1], so A1(0) and A1(1) = B(1) = (c0-1)P(1) have the
same sign. P(1) < 0.

- c0 <= -2: A1(1) > 0, so 2c0 - c1 > 0, and the product bound gives
  c1 - 2c0 < -(c0^2-1), i.e. c1 < -|c0|(|c0|+2) + 1, so integrality gives
  c1 <= -|c0|(|c0|+2). PROVED exactly as claimed.
- c0 >= 2: A1(1) < 0, so c1 > 2c0, and the product bound gives
  c1 > c0^2 + 2c0 - 1 = (c0+1)^2 - 2, so integrality gives only
  c1 >= (c0+1)^2 - 1 = c0(c0+2). The claimed c1 >= (c0+1)^2 is ONE MORE.
  The continuous bound is sharp: synthetic trace -2 root sets with c0 = 2,
  beta -> 2+ give c1 -> 7+ (e.g. d=12, beta=2.01: c1 = 7.03), so no
  root-location argument can improve it; excluding c1 = (c0+1)^2 - 1
  (e.g. c0=2, c1=8) requires extra integrality input not in the handoff.
  GAP / possible error: either supply that exclusion, or widen every
  c0 >= 2 window by one at the bottom (c1 = 8, 15, 24, ..., 143).

## C. c0 <= -10 killed; c1 windows at d=37 — arithmetic OK, Smyth input UNVERIFIED

- Window endpoints that come from Theorem 1 check out exactly:
  lower endpoints (c0 >= 2) are (c0+1)^2 = 9,16,...,144 (subject to the
  off-by-one above); upper endpoints (c0 <= -2) are -|c0|(|c0|+2) =
  -8,-15,...,-99. PROVED (modulo B).
- The other endpoints are equivalent, via the root-sum formulas in D
  (m = 18 at d = 37), to a lower bound sum_y >= Smin(L), L = |c0|+1:
  c0=2: sum_y in [27.333, 33.333], implied Smin(3) in (27.0, 27.333];
  L=4: (26.25, 26.5]; L=5: (26.0, 26.2] (pos) vs (25.8, 26.0] (neg);
  L=6: ~(25.5, 25.67]; L=7: ~(25.14, 25.29]; L=8: ~(24.75, 25.0];
  L=9: (24.556, 24.667]; L=10: ~(24.3, 24.5]; L=11: (24.09, 24.18];
  L=12: (23.917, 24.0]. (Full table from verify.py.) The pos/neg implied
  intervals mostly overlap, with small parity differences (Q(0), Q(4)
  integer constraints differ), which is internally consistent.
- Such an Smin ~ 24-27.3 (average y ~ 1.33-1.52) does NOT follow from root
  location + Q(0), Q(4) nonzero integers alone: real polynomials
  L (y-t)^{17} (y-s), s > 4, satisfy those with sum_y ~ 18.7 at L=3.
  It needs the full Smyth LP (integrality of Q, Galois conjugacy of the
  y_j, auxiliary polynomials nonnegative on (0,4) etc.). No LP/certificate
  is in the handoff, so the far endpoints (27, 40, ..., 154 and
  -21, -32, ..., -103) are UNVERIFIED, though plausible and consistent.
- Killing c0 <= -10 at d=37 is the same input: L=11 needs
  Smin > sum_y,max = 35 - 11 - 1/11 = 23.909 (implied Smin ~ 24.1, OK if
  the LP bound for Q_T matches Q_S to that accuracy); L=12 needs
  Smin > 22.917. For d < 37 it also uses A. UNVERIFIED without certificates.
- Note the windows are stated only at d=37; using them at d<37 needs
  Smin(L, m) for each m = floor(d/2) resp. floor((d-1)/2), not just m=18.

## D. Branch B reductions — algebra PROVED, one root-location gap

Q_S (c0 >= 2): d=2m: S(z) = z^m Q_S(y), y = z + z^{-1} + 2;
d=2m+1: S(z) = (z+1) z^m Q_S(y) (the unit root z=-1 factored out).
Q_S in Z[y] (Chebyshev basis is monic), degree m = floor(d/2), leading
c0+1, roots: m-1 values 2+2cos(theta_j) in (0,4), distinct (S unit roots
simple, none at +-1 except the factored -1), and gamma+1/gamma+2 > 4.
Root sum: sum_y = sum_S_roots - (-1 if d odd) + 2m
  = -(c1+2)/(c0+1) + d.  PROVED, both parities.

Q_T (c0 <= -2): T = (z-1) U with U palindromic degree d-1; d even also
factor (z+1). V := T/(z-1) (d odd) or T/(z^2-1) (d even) is palindromic
degree 2m, m = floor((d-1)/2), leading c0-1 = -(|c0|+1).
So the claimed leading |c0|+1 requires the sign convention
Q_T(y) := -(quotient in y); with that, Q_T in Z[y], degree m.
Root sum: sum_y = sum_T_roots - [1 + (-1 if d even)] + 2m
  = (c1-2)/(|c0|+1) + d - 2.  PROVED, both parities.
Root location: T is all-unit or d-2 unit + real reciprocal pair.
Positive pair <=> one y > 4, rest in [0,4]; all-unit <=> all y in [0,4].
The claim "all roots > 0, at most one > 4" is exactly the exclusion of a
NEGATIVE pair (which would give one y < 0). For d odd this follows from
signs: T(-1) > 0, T(0) = 1-c0 > 0, and a negative pair would put exactly
one simple root in (-1,0), forcing a sign change. For d EVEN the handoff
gives no argument (T(-1) = 0, sign of T'(-1) is the issue; equivalently
phi'(pi) < 0). Synthetic random root sets (c0 <= -2, trace -2) never
produced a negative T pair (positive pair or all-unit only), so the claim
is plausible, but as documented it is a GAP: if a negative pair occurred
at even d, a search over y > 0 would miss that P.
Also in the all-unit case T unit roots need not be simple a priori
(winding gives d-2 distinct, total multiplicity d), so Q_T roots y = 0
(double root z=-1, d even) or y = 4 (double root z=1) and repeated y in
(0,4) must be allowed or separately excluded; "roots > 0" as stated
would miss y = 0. (For Q_S simplicity is proved, no such issue.)

Reconstruction: given integer Q_S/Q_T as above, S resp. T is recovered
exactly (formulas above; integer, palindromic/anti-palindromic, correct
leading and next coefficients, hence correct c0, c1, trace coefficient 2
in P = (S-T)/2). Sufficiency for a *constructed* candidate P is fine:
P(1) <= -1 and (-1)^d P(-1) >= 1 are necessary filters (automatic given
root location + integrality), and a Schur-Cohn count of d-1 roots inside,
1 outside, plus P(1) < 0, rigorously certifies a trace -2 Pisot polynomial
(the sole outside root is real, and > 1 since P(1) < 0 < P(+inf)).
What is NOT established in the handoff is completeness of the residue/
interlacing enumeration: the residue variables, their sign pattern
(especially for c0 <= -2, where the T root z=1 carries the exceptional
residue sign in the all-unit case), parity/integrality lattice for
S, T coefficients (P integer iff S, T same parity coefficientwise), and
bounds making the simplex search exhaustive are not specified. Spurious
candidates are harmless (Schur-Cohn filters them); missed residue
configurations would not be.

## Summary verdicts

A. Beta ceiling / |c0| table: deduction from beta bound OK; bound itself
   UNVERIFIED (no Smyth LP certificate in handoff).
B. S Salem pair + d-2 simple unit roots (c0>=2): PROVED.
   c1 <= -|c0|(|c0|+2) (c0<=-2): PROVED (Schur-Cohn reduction).
   c1 >= (c0+1)^2 (c0>=2): NOT PROVED; standard argument gives
   c1 >= (c0+1)^2 - 1, continuous bound sharp. Off-by-one gap affecting
   all c0>=2 window lower endpoints.
C. Window arithmetic: internally consistent; Theorem-1 endpoints exact;
   far endpoints <=> Smyth sum_y lower bounds Smin(L) ~ 24-27.3 at m=18,
   UNVERIFIED without LP certificates. c0<=-10 kill likewise.
D. Q_S/Q_T construction, degrees, leading coefficients (Q_T needs sign
   flip), root-sum formulas: PROVED. Q_S root location: PROVED.
   Q_T root location: proved for odd d; even-d negative-pair exclusion
   and all-unit multiplicity/endpoints (y=0,4, repeats) are gaps.
   Reconstruction sufficiency via Schur-Cohn: OK for constructed
   candidates; exhaustiveness of residue enumeration: not documented.
