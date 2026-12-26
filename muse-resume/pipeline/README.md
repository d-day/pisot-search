# New-pipeline worker (trace -2, units)

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

> **Historical engineering log (2026-12-18 to 2026-12-21).**\
> Launch examples below use legacy direct `worker.py` commands.\
> For current cluster runs and cut trials, use [`docs/RESEARCH_QUICKSTART.md`](../../docs/RESEARCH_QUICKSTART.md), [`docs/JOBS.md`](../../docs/JOBS.md), and [`docs/EVALUATE.md`](../../docs/EVALUATE.md).

## Verdicts on revised handoff claims

### 1. d=37 c0=-1 L=1 Z[omega] kill: CORRECT (exact)
S=-z*A2, A2=prod_{p in 2,3,5,7,11,13} Phi_p, omega=e^{2pi i/3}.
Exact reduction mod Phi_3: omega*S'(omega) = 1-omega (verify_new_claims.py).
r_omega = P(omega)/(omega S'(omega)) = P(omega)/(1-omega) in R_{>0}.
P(omega)=a+b*omega, a,b in Z: (a+bw)/(1-w) = ((2a-b)+(a+b)w)/3, real iff
a+b=0, then r=a in Z_{>0}. Pair contribution 2r>=2 vs AM-GM 2/sqrt3.
LB 6.834974 -> 7.680274 > F0=7. Stage-1 lattice certification unnecessary.
Independent cross-check: LP lattice enumeration of the d37 simplex also
completed with 0 points (2824 nodes, AM-GM rows on; slack 1e-6 and 1e-9).

Generalization implemented in q_search.amgm_filter: if Phi_3 | A,
delta=omega*D'(omega) in Z[omega], r=P(omega)/delta real>0 forces
r in (1/gcd(delta coeffs))Z, pair >= 2/gcd; replaces Phi_3 AM-GM term by
max of the two. Case A A2: delta=-3omega, bound 2/3 = AM-GM term, no gain
(family r_omega=1/3). Phi_2 gives no gain (equals AM-GM term). p>=5:
real subfield degree >1, r not rational, no such tightening.

### 2. Large-L caps (L>=17 A / L>=20 B): UNPROVEN as stated
Auxiliary function coefficients not specified; coupling of Smyth bound
(monic factors) to non-monic Q and to Phi_2,3,5,7 AM-GM terms not derived
in handoff. Cannot reproduce. Worker default does NOT assume caps
(--assume-large-L-caps flag available, conditional only). L is bounded
only by trace ceiling >0.

## Controls
- d16A LP enumeration: unique point, family P recovered, Res=1 all p,
  beta=2.015560586, second mod 0.990889. 15 nodes.
- d38A LP enumeration: unique point, family P recovered exactly,
  Res=1 all p, beta=3.001386943, second mod 0.998633. 4839 nodes.
- d37B: 0 points (2824 nodes with AM-GM; without AM-GM incomplete at
  9846 nodes/180s, 0 points) + exact Z[omega] kill above.

## Stage-2 pilot (L>=2)
enum_q.c: derivative-chain enumeration of Q, roots in (0,4), e1<ceiling,
e_k in (1/L)Z, Newton/Maclaurin/future-product prunes. Numeric margins:
root separation 1e-8, sign-interval epsilon 1e-7 (exploration-grade).
q_search.py: reconstruct A, exact F0, AM-GM + Phi_3 integrality filter
(exact resultants/factorization via sympy; slow per Q under contention).

Counts (both cases, all delta, L>=2): t<=5 complete except B t5 delta1
L>=6 unfinished in pilot window: Q counts <=479 per (case,t,delta,L),
AM-GM survivors 0 everywhere completed.
Enum-only scaling, case B delta1: t6 nodes <=2.8e5, Q<=4196;
t7 nodes up to 7.4e6 (L6), Q<=25850, L5 timed out at 20s under contention;
t8 all L=2..6 timed out at 20s. Growth ~25-30x nodes per t.
Extrapolation: t=10 ~1e9-1e10 nodes, t=17 astronomically infeasible
(~1e21 nodes) with current prunes. AM-GM filter at leaves does not help
enumeration; stronger in-tree pruning or factor-based enumeration needed
before t~17 is feasible. Pilot is exhaustive only to about t<=7-8.

## Launch (main agent, single worker, resumable)
  cd ~/workspace/pisot-trace-minus2/pipeline && nice -n 5 python3 worker.py --t-max 17
Conditional on unverified large-L caps add --assume-large-L-caps.
Progress: progress_pipeline.txt. Results: q_search_results.jsonl (resume
skips completed (case,t,delta,L)). Checkpointed Stage-1 LP enumeration:
stage1_lp.py d37B|d38A|d16A <budget-sec> (resume via checkpoint JSON).

## Worker allocation recommendation
Pipeline worker is cheap and decisive for L=1 (done) and exhaustive
Stage-2 to t~7-8, but will stall at t>=9 without new pruning. Keep
old-method racer as main coverage for L>=2/non-units; run pipeline as
the second worker with task timeout, and treat t>=9 Stage-2 as a
pruning-development problem (factor-based A enumeration, in-tree
AM-GM/residue constraints), not brute force.

## Update 2026-12-19 handoff 126db6cb (Drew pre-approved techniques)
- worker.py --caps-mode none|claimed|weaker|large. claimed/weaker/large
  are CONDITIONAL (caps unproven as stated; weaker = own Smyth LP).
  Default none = unconditional.
- q_search.py: exact mod-2 filter case B even d: 2|Q(0); delta=0: 2|Q(4).
  Proved, unconditional.
- q_search.py fast pre-filter (2026-12-19): sound whole-polynomial AM-GM
  bound via exact disc(Q)/Q(0)/Q(4) (Bareiss), rel. margin 1e-9 + exact
  rational margin-zone comparison; sympy factored filter only for
  near-survivors. Integer-convolution A reconstruction. A1/B0 share Q
  enumeration via q_search_checkpoint/q_*.txt cache (dropped after B0);
  per-task batch checkpoint ckpt_*.json (batch=2000) resumes mid-task
  (next_index/survivors/stats) without re-filtering or re-enumerating.
  B t7 delta1: L4 870s->16.8s, L5 1824s->31.6s incl. enumeration.
- branch_b.py: non-unit task table + candidate checker. Conditional:
  beta ceiling, c0<=-10 kill, c1 far endpoints unverified; c0>=2 c1
  lower bound widened by 1 (proved c0(c0+2), claimed (c0+1)^2 unproven);
  Q_T even-d root location gap.
Restart (parent): stop pipeline worker, then
  cd ~/workspace/pisot-trace-minus2/pipeline && nice -n 5 python3 worker.py --t-max 17 --caps-mode weaker
Use --caps-mode claimed only for conditional exploration; none for proof.
Old racer unchanged 1 worker; pipeline 1 worker.

## Update 2026-12-19 enum_q timeout crash fix (split subtasks)
Crash: A t9 delta1 L5 (ceiling 27/2) enum_q exceeded 3600s whole-task
timeout; subprocess.TimeoutExpired unhandled in q_search._get_Q_lines.
Fix, no whole-task timeout can stall/crash the worker now:
- enum_q.c: optional prefix ranges e1lo e1hi e2lo e2hi e3lo e3hi on
  E_k=L*e_k (hi=0=inf). Disjoint prefix specs partition the Q set exactly.
- q_search.py: EnumTimeout exception; legacy _get_Q_lines raises it instead
  of crashing. Split machinery: initial queue = one subtask per E1 value
  (descending); process_one_subtask runs ONE subtask with sub_timeout
  (default 120s; why: docs/TIMEOUT_MEASUREMENTS.md). enum_q saves its cursor
  and stops 10s earlier, and the rest is re-queued (see _continue_specs below).
  On a hard timeout the spec splits in half (E1, then E2, then E3) and re-queues; atomic (E1,E2,E3 exact) timeouts recorded in
  pending_atomic and skipped, never fatal. Every completed subtask is
  checkpointed (q_search_checkpoint/split_<key>.json + qparts_<key>/*.txt,
  atomic writes); resume replays queue/aggregates exactly. A1/B0 qcache
  assembled from parts on completion; B0 cache-hit path preserved.
- worker.py: round-robin window (--window 4) over pending tasks ordered
  (t,L,case,delta), one subtask per task per cycle: heavy A9L5 splits
  proceed while B t9 etc. make progress (no head-of-line blocking).
  Per-task exceptions logged, task re-queued, worker continues.
  --max-subtasks N for bounded tests; state checkpointed on pause.
Restart (preserves q_search_results.jsonl completed tasks):
  cd ~/workspace/pisot-trace-minus2/pipeline && nice -n 5 python3 worker.py --t-max 17 --caps-mode weaker --window 4 --sub-timeout 120

## Update 2026-12-20 enum_q v0.4 (moment + energy bounds, leaf factored AM-GM)
Full write-up, proofs and measurements: docs/FABLE_OPTIMIZATION_RESULTS.md.
- enum_q.c (all non-RAW modes): Toeplitz feasibility + Verblunsky bound on the unit-circle
  power sums c_1..c_n, energy-LP bound (Cohn-Kumar majorant bank) as per-candidate prune and
  as E_n interval, exact leaf-level factored AM-GM for cyclotomic factors of degree <= 3.
  ENUM_Q_VB=0 and ENUM_Q_LEAF_FACTORED=0 restore the v0.3 tree / leaf set.
- Same CLI, same output format; emitted Q lines are a subset of v0.3's that contains every
  Stage-2 survivor, so existing split checkpoints and A1/B0 qcaches remain valid.
- B9 d1 L4: 313.1M -> 8.4M nodes, 5191 -> 19 Q. B10 d1 L2 completes in 4 s (1.15M nodes).
- Gates: bench_trace1.py (420/420, and 804/804 with --d-max 16), pisot_solver.py --self-test,
  analysis/test_v04_bounds.py, analysis/parity_slices.py (analysis/test_patches.py was removed; it is in tag archive-2026-12).
- factor_branch2.py + ENUM_Q_F / ENUM_Q_S: experimental fixed-factor mode. Parity-checked,
  but it does not reduce nodes (S = {} keeps ~70% of the tree); not wired into worker.py.
- Windows build: gcc -O3 -march=native -o enum_q.exe enum_q.c -lm

## Update 2026-12-20 enum_q v0.5 (tail penalty)
docs/FABLE_OPTIMIZATION_RESULTS.md section 9.
- For levels (t+1)/2 < n <= t-2 the power sums c_{n+1..2n-1} are affine in the unknown
  coefficients; a certified least-squares bound on their energy tightens the energy-LP bound.
  Exact __int128 rows, dual (Cauchy-Schwarz) certificate, O(1) per candidate.
- 2.1x-3.2x fewer nodes and 1.6x-2.2x less time than v0.4 at t = 9..11; same output lines.
- ENUM_Q_TAIL=0 restores the v0.4 tree. Gate: analysis/parity_tail.py (output must be identical
  with and without the penalty; 100,145 Q lines over 63 tasks).


## Update 2026-12-21 deeper subtask prefixes (E1..EK) and A1/B0 dedupe
- enum_q.c takes any number K of prefix ranges: `enum_q t L num den e1lo e1hi [... eKlo eKhi]`
  (the 3-range form is unchanged; levels beyond t are ignored). The summary line adds
  `npre=K` and `nodes_owned: ...`: per level, the nodes this spec owns (all its ranges below
  that level start at 1). Summed over disjoint specs that partition a task, `nodes_owned`
  equals the unsplit run's per-level node counts; plain `nodes` double-counts shared prefixes.
  A resumed run (ENUM_Q_RESUME) no longer recounts the cursor-path nodes the stopped run counted.
- q_search.py: `_split_spec` keeps halving at E4..EK once E1..E3 are fixed, with finite upper
  bounds from Maclaurin/Newton on the fixed prefix (`_emax_prefix`, capped by `_emax`). A spec
  that stops at ENUM_Q_MAX_SEC is continued by `_continue_specs`: one resume spec (E1..ED fixed
  to the cursor, D = min(cursor depth, K)) plus, per level j <= D, the plain range of siblings
  E_j > c_j. These are disjoint and cover exactly the remaining work, so idle workers take part
  of a heavy subtask instead of waiting for a serial resume chain. K = PISOT_SPLIT_DEPTH
  (default 6, capped at t-1); PISOT_SPLIT_DEPTH=0 restores the old E1..E3 split and serial resume.
  Existing checkpoints load unchanged. Specs with more than 3 ranges need the new enum_q:
  `_run_enum_q` checks `npre=` and raises EnumError against an old binary.
- worker.py: B-delta0 waits while its A-delta1 twin is incomplete and in progress anywhere: on
  this node (as before), or claimed by another node (new; the owner pairs B0 with A1 and
  filters it from its qcache). Paths: B0 after a local A1 = qcache hit (`qcache_hit: true`,
  filter only); B0 that this node gets after A1 finished elsewhere, or with A1 capped, or a
  resumed B0 checkpoint = standalone B0 tree (valid and harder-pruned; same results). Cells
  leased elsewhere (A1 included) are retried, so a dead owner's stale lease is taken over; a node
  with nothing else to do for PISOT_HELD_WAIT_SEC exits 76, not 0.
- Checks: analysis/test_split_deep.py (partition + bound soundness), analysis/test_reconcile.py
  (B0 waits for a remote A1).
