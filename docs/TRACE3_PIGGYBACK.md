# Trace −3 piggyback on the trace −2 enumeration — proposal for Neon

*Hanna, 2026-12-21. Question from Drew: the project goal is confirming D(2)=38;
does the enumeration automatically clear the same space for trace −3, and can
that be attached at no extra cost?*

## Short answer

Mostly yes: at fixed (case, t, δ, L), the trace −3 candidate space is a
**subset** of the trace −2 space already being enumerated, so trace −3
coverage up to t=17 can piggyback for near-zero marginal cost. It is not a
free proof of D(3)=72, for reasons below.

## Why it's a subset

Trace k enters the enumeration in exactly two places, both monotone in k:

- **Ceiling** (`q_search.ceiling`): case B `ceil = (4t + 2δ − 2k − L)/2`,
  case A `ceil = (4t + 2δ − 2(k+1) − L)/2`. Trace −3's E₁ ceiling is exactly
  **1 lower** than trace −2's at the same cell.
- **Energy budget** (`enum_q.c`, `pisot_solver.py`):
  `F0 = 2a₁/L² − 2k/L − 1` (case B; A uses k+1). Trace −3's budget is **2/L
  smaller**, so every CK / tail-penalty / whole-LB prune fires earlier or
  equally.

Therefore the trace −2 search tree is a superset of the trace −3 tree (generic
prunes), and the trace −2 survivor list filtered to `E₁ ≤ ceil(k=2) − 1` and
re-run through `filter_lines(..., trace_k=3)` / `amgm_filter(trace_k=3)`
contains every trace −3 survivor the generic pipeline would emit. Stage-1
re-filtering is minutes, not a re-enumeration. The same argument applies to
any k > 2 (ceiling drops by k−2, budget by 2(k−2)/L), with rapidly diminishing
value.

## Caveats — why it isn't proof-grade as-is

1. **Trace-2-specific cuts prune subtrees a trace −3 search would keep.**
   - B1 endpoint-dual (`ed_init`) and Φ₃ forced-Q(1)=0
     (`phi3_forces_q1_zero`) are gated `trace_k==2` in `enum_q.c`; their
     arithmetic assumes k=2, so Q that could survive for k=3 may never be
     emitted from B1 cells.
   - Astra branch-cap exclusions remove whole (t, L) cells for k=2; with
     β≈4 the L-cap geometry shifts, so excluded cells may be live for k=3.
   - L=1 is handled by a separate exact argument for k=2 (and k=3 uniqueness
     at d≤72 is already proved separately — see ASTRA-Round-2 §3).
2. **Degree reach.** The fleet clears t ≤ 17, i.e. d ≤ 37. The trace −3
   candidate is degree 72 (t≈34). Piggybacking proves only "no trace −3 unit
   Pisot below d≈37 (modulo caveat 1)" — worth recording, nowhere near
   D(3)=72. The expensive half of trace −3 (t=18…34) is untouched; note the
   per-t cost growth means that half is also where essentially all of a
   future D(3) budget would go.
3. **Non-units** (|c₀| ≥ 2) are unsearched for both traces; piggyback
   inherits the gap.

## Cheap version worth doing

Dual-tag at survivor-emit time:

- For each trace −2 survivor with `E₁ ≤ ceil(k=2) − 1`, also run the trace −3
  Stage-1 filter and log `(cell, Q, trace3_status)` alongside the existing
  row (or in a sidecar `trace3_piggyback.jsonl` to avoid touching the main
  ledger schema).
- Record per-cell provenance flags: `b1_specific_cuts_active`,
  `cell_excluded_for_k2`, so the resulting statement can be quoted precisely:
  "no trace −3 survivor in the generic-prune superset, t ≤ 17, except
  possibly inside B1 subtrees cut by k=2-specific prunes and k=2-excluded
  cells."
- Retroactive version: run the same re-filter over the existing survivor
  ledger (dedupe Q first) — no fleet time needed for t ≤ 12/13 cells already
  complete.

If t is ever extended beyond 17 for trace −2 reasons, trace −3 coverage
extends automatically under the same dual-tag.

## What it would take to make it proof-grade for d ≤ 37

- Re-run B1 cells with `ENUM_Q_TRACE=3` (endpoint-dual/Φ₃ cuts off or
  re-derived for k=3), or prove k=3 analogues of those cuts.
- Re-derive branch-cap exclusions at k=3 and enumerate any newly-live cells.
- Non-units remain a separate programme, as for k=2.
