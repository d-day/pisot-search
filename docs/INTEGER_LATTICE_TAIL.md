# Integer-lattice + quadratic tail penalty — proposal for Neon

*Hanna, 2026-12-20.\
Measured offline on sampled candidates; not yet prototyped in-tree.\
Baselines: B11δ1L3 (ceil 39/2) 10.53M nodes / 449 survivors; one E1=60 slice of
B12δ1L3 alone 12.9M nodes.\
Node counts peak at depth t−4…t−2, so late-level
lookahead is where the money is.*

## Structural observation

This explains why any new shortcut has to use extra information about the unknown numbers.

The derivative-chain E-interval already makes every prefix-only real-rootedness
condition (Newton/Maclaurin for any shift y−a, interlacing, root separation)
automatically satisfied.\
New culls must couple the prefix to the energy/mass
budget or to **integrality of the unknown coefficients**.\
The current tail
penalty does neither fully: it minimises Σ_{k=n+1}^{2n−1} |κ_k|(c_k+off)² over
**real** unknowns and drops all modes k ≥ 2n.

## 1. Integer-lattice tail penalty (sphere decoding)

The idea is to use the fact that the unknown values must be whole numbers.

The unknowns E_{n+1..t} are integers in a Maclaurin/Newton box, and the lattice
they induce in row space is coarse: the integer minimum exceeds the real
minimum by a lot.\
Measured on sampled candidates passing the current tail test
(instrumented dump, every 613th; slack = current bound's margin in log D units):

| task | n (u=t−n) | median d_int | frac. d_int > slack (would prune now) |
|---|---|---:|---:|
| B11 L3 | 7 (4) | 2.99 | 0.27 |
| B11 L3 | 8 (3) | 5.71 | 0.43 |
| B11 L3 | 9 (2) | 9.12 | 0.53 |
| B12 L3 slice | 8 (4) | 3.26 | 0.25 |
| B12 L3 slice | 9 (3) | 6.96 | 0.30 |
| B12 L3 slice | 10 (2) | 7.37 | 0.48 |

Median slack is ~9–11, so these are not marginal.\
On survivor prefixes d_int
median is still 1.1–1.8 (n=7–9): a real constraint, not an artifact of dead
prefixes.

**Validity: rigorous.**\
Exact integer min over a proved box (Maclaurin cap
a_j ≤ a_n^{j/n}, Newton ratio cap) of a proved lower bound.\
Sphere decoding
(Fincke–Pohst on the QR factor `tp_node_prepare` already computes, E-columns =
A-columns × the exact dA/dE transform) either finds a completion within slack
or certifies none.\
Budget-cap the enumeration (abort = no prune) and gate on
slack < ~15 (≈70% of candidates).\
This generalises the existing endpoint-dual
`ep` cut (1-D integer enumeration over Q(0), u≤4) to the full lattice.

**Grows with t:** at fixed u the row count n−1 grows, prune fraction at matched
u is stable-to-rising t=11→12, and more levels (u=2..5) become usable.

## 2. Quadratic tail rows k=2n…2t−1, jointly with §1

c_k for k ≤ 2t−1 is an exact polynomial in the unknowns (degree ≤ 2 once
n > 2t/3), so Σ_{k=n+1}^{2t−1} |κ_k|(c_k+off)² at the true completion is a
valid penalty.\
Real-minimised offline (Nelder–Mead, so optimistic): median gain
7.4/4.7/2.8 log D units at n=7/8/9 (B11), prune fractions 0.47/0.42/0.33 alone.

**Clean implementation is joint with §1:** enumerate integer x in the affine
ellipsoid (pen_affine ≤ threshold — finite list from sphere decoding),
evaluate the full penalty including quadratic rows exactly for each; prune if
all exceed threshold.\
Rigorous regardless of quadratic-minimisation difficulty.\
Measured joint prune fraction (max(d_int, d_quad) > slack, a lower bound):
**0.52–0.62 per level** at both t=11 and t=12.\
Cheaper λ-dual certificate for
the quadratic rows (Cauchy–Schwarz, λ = residual) captures part at O(nr·u²)/node
if decode cost bites.

## Combined t=13 estimate (§1+§2)

~55–60% of tail-surviving candidates pruned at each of n=t−4…t−2.\
Levels
aren't independent, so estimate **2–4× node reduction** at t=13, L=3–6; wall
1.5–3× after decode cost if gated (slack<15, u≤4, enumeration budget).\
Restricting to u=2,3: ~2× nodes below that level, much cheaper.

## 3. Soft Φ₃ charge at depth (cheap add-on)

Either Q(1)=0 (extra tail energy d_Q1, median 3.1/8.6/16.4 at n=7/8/9 on
survivor prefixes) or |Q(1)|≥1 (charged CK at e^{±2πi/3} gains Δ(q),
optimised q∈[0,1]; Res(A,Φ₃)=Q(1)²). Δ median 0.72 (n=7), 0.54 (n=9), so
effective gain ≈ min(d_Q1, Δ) ≈ **0.5–0.7 log D units** — smaller than §1/§2
but nearly free: one more CK variant per candidate, no branching, no lattice.\
Same for Φ₄/Q(2), Φ₆/Q(3).\
The existing depth-1 forced-Q(1)=0 cut is the n=1
special case where Δ already exceeds slack.

## Tested and dead (don't revisit)

These ideas were tried and did not help.

- **Box-constrained tail QP** (real x in Maclaurin box): d_box ≈ 0.000 median —
  unconstrained minimiser already in box.\
  Only integrality bites.
- **Astra mass-moment DFS below L=7:** B10δ1L4 nodes 6.919M→6.876M (−0.6%),
  wall slower.\
  Dead at L=4.
- **Mod-p / congruence filters on Q:** impossible (any palindromic D realisable).
- **Shifted Newton/Maclaurin, interlacing, root separation:** implied by the
  exact derivative-chain interval.
- **Discriminant congruence:** only binds at the leaf, where disc is exact.
- **Moment-lattice in-tree:** grid points plentiful until j≈50.
- **t13 knob sweep:** ASTRA at L4 slower; extra tail bank members much slower;
  dense bank slower; TP M≠2N neutral/worse; narrow-range tail gating worse
  (tail pruning pays for itself even on narrow nodes).

## Suggested prototype

This is the proposed first experiment.

§1+§2 jointly behind an env flag, u≤3 and slack-gated first; A/B on B11δ1L3
(10.53M nodes) and the B12 E1=60 slice (12.92M), identical survivor sets
required.\
If decode cost is acceptable, extend to u=4,5 — that's where t=13+
gains compound. §3 is an independent cheap add-on.
