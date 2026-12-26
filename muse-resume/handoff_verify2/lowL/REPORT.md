# Claim groups 4+5 verification: low-L counts, simplex volumes, enumeration size

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

> **Cleanup note.** The scripts this report says are "in this dir" were removed in the dead-code cleanup. They are in git tag `archive-2026-12`. They read a ledger outside this repository, so they could not be rerun from it.

Scope: read handoff `muse-handoff-126db6cb.md`; parsed pipeline
`stage2_results.jsonl` read-only (267 rows at parse time, worker then on
B t7 delta1 L5); brief nice'd arithmetic only. Caps treated as hypothetical.
Scripts: `analyze.py`, `extrapolate2.py`, `branchB.py`, `volume_check.py` in this dir.

Notation: case A = c0=+1, d=2t+delta+3; case B = c0=-1, d=2t+delta+2.
Q degree t, leading L, roots y_j in (0,4), ceiling on sum y_j.
Identity (checked): F0 = (2/L)(ceiling - sum y_j), so our Q_count is exactly
the count of A with F0>0 (simple roots), before AM-GM. Our survivors =
F0 - AMGM_LB >= 0 (incl. Phi3 integrality term).

## 1. Stage-2 data and consistency of 134,838 / 918 / 32

Actuals (267 tasks, t<=7, L>=2, all ceiling-positive L):
- total Q = 51,765; AM-GM survivors = 0; nodes = 19.1M; elapsed sum 2,871s
  (under contention; ~50ms/Q, dominated by sympy factor/resultant filter,
  not enum_q: e.g. B7,1 L4: Q=15,972, nodes=4.14M, 870s).
- By (case,t,delta) Q: A7,1=4,991; B7,0=4,991 (identical Q lists: same
  ceiling); B7,1 partial (L2-4 only)=24,275; B6,1=14,159; A6,1=B6,0=598.
  Duplication: A1(t,L) and B0(t,L) have identical (t,L,ceiling), hence
  identical Q enumeration; unique-(t,L,ceiling) Q sum = 46,101 vs 51,765.
- Q growth t->t+1 (same case,delta,L): L2 ~3.4x, L3 ~5x, L4 ~6-7x,
  L5 ~9-10x, L6 ~11x, L7 ~14-16x, higher L faster (ceiling relaxing).
  Nodes growth ~14-32x per t (nodes/Q: 66 at B6,1L5 -> 259 at B7,1L4).
- Q by L so far: L2=1,247 (A only 103), L3=11,487, L4=21,532, L5=8,463,
  L6=4,935, L7=2,977, L>=12: 0. Peak L rises with t.

Extrapolation model: Q(t,L,c) ~ Selberg volume
L^t/t! * int_{[0,4]^t} prod|y_i-y_j| dy * R(c), c=2t-ceiling
(B1: c=1+L/2; A1/B0: c=2+L/2; A0: c=3+L/2), R(c) calibrated from data
(R: c2=0.042, c3~0.006, c4~5e-4, c5~2e-5, c6~4e-7; log10 R ~ -0.166c^2).
This reproduces observed counts within ~2x and gives declining growth
ratio ~L*(1.36 at t6 -> 0.85 at t17), below constant-ratio extrapolation.
Model totals (L=2..15, both cases, cumulative t to d<=37): ~4.6e13 Q.
Per top task: B1 t17 total ~3.9e13 (peak L9, ~1e13); A1/B0 t16 ~8.9e10
each (peak L8); A0 t17 ~5.6e9 (peak L7). B1 t10 already ~3.5e7 Q,
t12 ~1.8e9, t14 ~9.8e10. L=2..4 only, cumulative: ~3.5e10 Q.
Constant-ratio extrapolation is larger still. Uncertainty: maybe 10-100x
at t17, not enough to change conclusions.

Verdicts:
- 134,838 cannot be the exhaustive count of F0>0 A/Q candidates for
  d<=37 under our definitions, for any L range containing L=3 or 4:
  we already have 51,765 at t<=7 (d<=18, B1 t7 unfinished), B1 t8 L5
  alone is ~2e5 by growth, and L2..4 cumulative model is ~3.5e10.
  It is plausible only as a restricted/generated set: factor-based A
  generation (irreducible-factor combos), Herglotz/prime-set generation,
  sampled/heuristic search, or candidates after an extra strong filter.
  As stated ("targeted attacks", LLL probes) it reads as heuristic
  coverage, NOT exhaustive elimination. Zero counterexamples in that set
  is evidence, not proof, unless generation is proven complete.
- 918 positive-slack simplices: if slack = F0-AMGM_LB (our survivors),
  plausible in magnitude only via factor-based generation: we have
  0/51,765 at t<=7; survivors must concentrate at larger t and in
  factorable A (small per-factor AM-GM terms), which are a vanishing
  fraction of all Q (~918/3.5e10 for L2..4 exhaustive). Rate within a
  factor-generated candidate set, 918/134,838 = 0.68%, is plausible.
  If slack meant merely F0>0, 918 is inconsistent (already 51,765).
- L=2, c0=+1, only 32 positive-slack A: consistent with slack=AMGM
  definition (we have 103 F0>0 A at t<=7, 0 survivors; model cumulative
  A L2 Q to t16/17 ~8e4, so 32 survivors = 4e-4 rate, rising with t).
  Inconsistent if slack=F0>0 (already 103 > 32 at d<=18).
- Need from handoff authors to verify: candidate list/code with
  generation completeness argument, and per-survivor
  (case,t,delta,L,F0,LB,Q(0),Q(4),disc Q). Without that, groups 4+5
  are unverified heuristic claims, however plausible.

## 2. Simplex volume formula (exact) and L=3,4 claim

Orbits: t conjugate pairs (weight 2) + delta root -1 (weight 1) +
(case A) root z=1 (weight 1); N=n+1 orbits, n = free unknown coefficients
(A0/B1: n=t; A1: n=t+1; B0: n=t-1). r_j = P(zeta_j)/(zeta_j D'(zeta_j)),
sum w_j r_j = F0, r_j>0. In unknown-coefficient space u (parity lattice,
covolume 2^n), exact volume (derived via trig-Vandermonde minor +
Cauchy-Binet; L cancels; verified numerically to ratio 1.000000 on
examples in all four cases):

  A0: Vol = F0^t     |Q(4)|        sqrt|disc Q| / t!
  A1: Vol = 4 F0^{t+1} |Q(0)Q(4)|  sqrt|disc Q| / (t+1)!
  B1: Vol = F0^t     |Q(0)|        sqrt|disc Q| / t!
  B0: Vol = F0^{t-1}               sqrt|disc Q| / (t-1)!

Expected parity-lattice points E = Vol/2^n. Q(0),Q(4),disc Q are nonzero
integers, so E >= ~F0^n/(n!2^n) (x4 for A1). No explicit L dependence:
L enters only through F0 and the Q-factor sizes of survivors.

Check L=1: A2 (primes 2,3,5,7,11,13), t=17,delta=1, Q(0)=-1,
Q(4)=15015, disc Q=1,331,844,699,185, sqrt=1.154e6.
B (d37): F0=7, Vol=7^17*1.154e6/17! = 754,788; E=Vol/2^17=5.76.
Matches quoted ~7.5e5 / ~5.8 exactly. A (d38): F0=5,
Vol=4*5^18*15015*1.154e6/18! = 4.13e7, E=158 (unique actual point;
AM-GM rows, not volume, do the work there).

L=3,4 claim (E = 10^-1.5..10^-4.4 = 0.03..4e-5): plausible but
unverifiable without the survivor list. Scale: n=16, F0=3 gives
F0^n/(n!2^n)=3e-11, so E in claimed range needs Q-factor
|Q0|sqrt|disc| (etc.) ~1e6..1e9, comparable to A2's 1.15e6 and larger
for more spread roots. Caution: A1 has extra factor 4|Q(4)| and A0/B1
have |Q(4)|/|Q(0)|; survivors with large |Q(4)| (small r at z=1, helps
AM-GM slack) get proportionally large E, so A1 L=3,4 is the case most
likely to violate the claimed range. B0 (no Q factor) is safest.
Also E<<1 is only a heuristic: volume below covolume does not prove
emptiness (thin simplices can contain lattice points; LLL boundary
probes are not a proof). Each of the 918 still needs exact MILP /
branch-and-bound with AM-GM rows, as stage1 did for d37B (2,824 nodes).

L=2: same formula; F0 granularity 1/L and larger F0 typical => E larger
than L=3,4 at same n, consistent with L=2 being the hard case and only
32 A-case survivors needing individual certification. That part is
credible conditional on the 32 being complete.

## 3. Remaining enumeration size (caps hypothetical)

Branch A units, caps L<=14/15 at d37 (per-d table): caps barely reduce
size. Model Q mass peaks at L=6 (t10) rising to L=9 (t17), well inside
caps; L>=12 tail is <1% of total; even L<=7 cumulative is ~9e12 Q and
L<=4 is ~3.5e10. Nodes grow ~25x/t vs Q ~Lx/t, so node count at t17 is
astronomical (~1e20+ for single tasks by naive scaling). Q-enumeration
+ per-Q AM-GM filter is infeasible beyond t~8-9 (B1 t9 ~4.9e6 Q,
t10 ~3.5e7 Q; at current 50ms/Q filter, t9 B1 alone ~68 CPU-hours;
nodes/Q also growing). Caps are proof-essential (bound L per d) but
enumeration-irrelevant. Feasibility requires factor-based A generation
+ in-tree AM-GM/residue pruning, not bigger Q enumeration.

Branch B non-units (formulas assumed): naive Q count much smaller
because exact root sum is far below 2m (c=2m-sum ~5.7..11.6 at d37).
Model estimate at d37, m=18 (Selberg x R(c) x c1-window width; factor
~few uncertainty, plus one-root->4 volume factor not modelled):
c0>0 total ~1.3e8 Q (peak c0=4,5: ~6e7,3e7; c0=2: 4e6; c0>=9: <=6e3),
c0<0 total ~4e5 Q (peak c0=-3,-4: ~1.5e5 each). Cumulative over
d<=37 maybe ~3e8 Q. That is large but not astronomical: with a fast
in-C filter and in-tree exact-sum/Q(0)/Q(4) divisibility pruning it is
the most tractable exhaustive branch; at 50ms/Q sympy filtering it is
~170 CPU-days, so filter speed is the whole game. Lower d and
|c0|>=7 are cheap; start there for validation.

## 4. Recommendations (conditional on caps verification)

1. Pipeline worker: do not let it grind B1 t>=8 in current form.
   Finish B1 t7 (L5..~10; model ~6e4 Q) only after replacing sympy
   per-Q filter with fast numeric/global-AMGM pre-filter (disc/Q0/Q4
   based) + exact factor filter only for passers; dedupe A1/B0 Q
   enumeration (same lists, different A/filter). Then t8 A0/A1/B0
   (~3.5e4 Q model) and B1 t8 low-L as pilot; pause B1 t>=9 pending
   factor-based generation.
2. Implement per-d L caps from table (conservative interpolation:
   cap at smallest table dmax>=d), not flat 14/15 and not ceiling-only.
   Mainly saves wasted high-L tasks at low d; does not change asymptotics.
   Keep caps behind flag until group verifying Smyth LP confirms.
3. Task ordering: ascending model Q (t, then peak-L last), interleaving
   Branch B pilot (d<=29, |c0|>=5 first, then c0=2..4) which is
   exhaustively tractable, ahead of Branch A t>=10 Q enumeration which
   is not. Prioritize obtaining/verifying the 918-survivor list and
   running exact MILP emptiness on each (918 x stage1-scale effort is
   feasible); prioritize A1 L=2..4 survivors (largest E).
4. Allocation: keep old-method racer at 1 CPU (exact d18/19 coverage,
   incl. non-units pipeline has not touched); pipeline at ~0.5 CPU
   redirected as above. Do not add CPU to Q enumeration; spend it on
   factor-based generation + MILP certification + Branch B fast filter.
5. Ask handoff authors for: subagent2 code + candidate/survivor lists +
   generation completeness argument. Until then treat 134,838/918/32
   and L=3,4 volume range as plausible-but-unverified heuristic evidence,
   not elimination.
