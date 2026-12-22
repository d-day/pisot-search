# ASTRA integer walk in enum_q (opt-in, research only)

*2026-12-21. Builds the C handoff from PR #66 (ASTRA batch 1) into `enum_q` behind
`ENUM_Q_AWALK`, off by default. With the variable unset the tree and output are
byte-identical to `main`.*

**Status: not on the proof path.** The cut is exact integer arithmetic, but it rests on
ASTRA's mathematical premises (Foundations.md, Methods.md, kernel.md in
`ASTRA-batch1.zip`), which nobody has independently reviewed yet. Do not set
`ENUM_Q_AWALK` on proof nodes until they have been.

## What it does

At every node with E₁..E_j fixed (j = `ENUM_Q_AWALK`), `enum_q` maps the prefix to the
lift coefficients A₀..A_j of G(z) = zᵗQ(2+z+1/z) and calls `aw_cut` from
`astra_walk.h` (ASTRA's header, unchanged). For each required mode and both Φ₃ states
it charges the known power sums against 16 weighted energy bounds. If no state is
excluded yet, it walks up to `ENUM_Q_AWALK_CAP` (default 48) integer completions of the
next lift coefficients on the tightest bound, through the reflected tail. The prefix is
cut only if every mode and cube state fails. The shared A1B0 enumeration needs both A1
and B0 to fail. Any cap hit, size limit, missing table or unsupported input keeps the
prefix.

## Files

| File | Role |
|---|---|
| `muse-resume/pipeline/astra_walk.h` | ASTRA's C header, unchanged (SHA-256 in `awalk_ref/README.md`) |
| `muse-resume/pipeline/enum_q.c` | `aw_load`, `aw_try`, one call in `rec()`, env parsing, counters |
| `muse-resume/pipeline/awalk_tables.py` | builds the tables from the reference (`python3 awalk_tables.py t MODE L out`) |
| `muse-resume/pipeline/awalk_ref/` | ASTRA's `proof.py` and corrected `independent.py`, vendored unchanged |
| `analysis/awalk/aw_driver.c` | standalone driver for the header |
| `analysis/awalk/check_batch1.py` | C walk vs ASTRA's sample and reference checker |
| `analysis/awalk/check_bonus.py` | bounds the terminal adjustment the C walk omits |
| `analysis/awalk/bench_enum.py` | end-to-end A/B: main vs patched-off vs patched-on |

## Usage

```bash
python3 muse-resume/pipeline/awalk_tables.py 12 B0 3 t12_B0_L3.awk    # ~1 s
ENUM_Q_MODE=B0 ENUM_Q_AWALK=6 ENUM_Q_AWALK_BANK=t12_B0_L3.awk \
  muse-resume/pipeline/enum_q 12 3 41 2
```

The stderr summary gains `awalk_depth awalk_cap awalk_calls awalk_cuts awalk_nobank awalk_big`.
A missing, mismatched or malformed table file, RAW mode, trace ≠ 2, S-mode, t > 19,
L ∉ [2,7] or depth ≥ t exits 2 rather than running without the cut.

## One change from the draft: a +1 budget margin

The reference checker (`independent.verify_one`) accepts a reflected completion when its
cost is at most budget + an endpoint adjustment. The C draft compares against the budget
alone. That is only safe if the adjustment is never positive. `check_bonus.py` evaluated
it on 1,224,384 cases (all four modes, t = 9–19, L = 2–7, all eight grid rows,
|Q(0)| up to 256). The largest value was **1 unit at the 10⁻¹⁵ reference scale**, which is
rounding. `awalk_tables.py` adds 1 unit at the C scale (1/65536, about 1.5·10¹⁰ reference
units) to every budget. That covers it with a wide margin, and it changed no decision in
the checks below.

## Checks

**Header vs ASTRA's sample** (`check_batch1.py`, depth 6, cap 48, about 1,000 records per
task). The C exclusion rates equal the "Prefixes %" column of Batch1.md to two decimals on
all nine tasks (e.g. t12 A0 L3 84.58%, t13 B1 L2 47.10%). The reference checker
(`verify_one`, cap 4096, both cube states, every required mode) also excludes **every one
of the 7,622 prefixes** the C walk cut. That is expected: the C walk uses one of the
reference's four rows, rounds costs down and adds the margin.

**Sanitizers.** ASan + UBSan on t = 9 in A0, B0, B1 and A1B0 at depths 4 and 6: no reports,
and output identical to the `-O3` build.

**End to end** (`bench_enum.py`, WSL laptop, gcc -O3 -march=native, depth 6, cap 48, whole
tasks). Every task: walk off is byte-identical to `main`, and walk on adds no Q line.
CPU is user time. The runs shared the machine (up to five at once), so treat CPU
percentages as ±10 points. Node counts are exact.

| Task | Mode | Nodes main → walk | Nodes | CPU (s) main / off / on | Q main → on |
|---|---|---|---:|---|---|
| t9 B1 L4 | B1 | 578,481 → 518,379 | −10.4% | 4.3 / 3.4 / 3.9 | 12 → 12 |
| t10 B1 L4 | B1 | 5,495,601 → 4,826,604 | −12.2% | 36.7 / 35.8 / 39.1 | 80 → 80 |
| t11 B1 L3 | B1 | 8,500,597 → 7,429,482 | −12.6% | 54.3 / 59.3 / 59.7 | 449 → 449 |
| t11 B1 L2 | B1 | 346,933 → 297,808 | −14.2% | 3.7 / 4.0 / 3.3 | 9 → 9 |
| t10 A0 L3 | A0 | 393,532 → 371,778 | −5.5% | 2.3 / 2.5 / 2.1 | 0 → 0 |
| t11 A0 L4 | A0 | 18,915,155 → 10,529,379 | −44.3% | 152 / 126 / 64 | 0 → 0 |
| t12 A0 L3 | A0 | 21,653,992 → 10,001,645 | −53.8% | 234 / 214 / 79 | 0 → 0 |
| t10 B0 L3 | B0 | 808,087 → 673,011 | −16.7% | 6.4 / 7.2 / 4.4 | 0 → 0 |
| t11 B0 L4 | B0 | 43,876,225 → 23,312,916 | −46.9% | 298 / 287 / 134 | 239 → 239 |
| t12 B0 L3 | B0 | 44,585,437 → 19,481,310 | −56.3% | 471 / 338 / 142 | 163 → 163 |
| t13 B0 L2 | B0 | 6,529,667 → 1,978,037 | −69.7% | 88 / 72 / 18 | 0 → 0 |
| t10 A1B0 L5 | A1B0 | 24,650,701 → 17,207,185 | −30.2% | 209 / 261 / 158 | 3 → 3 |
| t11 A1B0 L2 | A1B0 | 624,251 → 430,926 | −31.0% | 7.1 / 8.0 / 5.2 | 4 → 4 |
| t12 A1B0 L2 | A1B0 | 2,844,005 → 1,731,280 | −39.1% | 42 / 48 / 21 | 15 → 13 |

Batch1.md's sampled estimates of total nodes saved were 55.2% (t12 A0 L3), 57.6%
(t12 B0 L3), 72.6% (t13 B0 L2) and 37.7% (t12 A1B0 L2). The whole-task measurements
above are within three points of each.

**Removed Q lines.** t12 A1B0 L2 lost 2 of 15 Q lines. Stage 1 (`q_search.filter_lines`)
rejects both in both A1 and B0, so the survivor set is unchanged. Any production use
still needs a parity rule of "subset, and every removed line rejected by Stage 1 or
certified", not byte identity.

## What this shows and what it doesn't

- **A0, B0 and the shared A1B0 enumeration:** large savings that grow with t, about −55%
  to −80% CPU at t = 12–13, consistent with ASTRA's estimates.
- **B1:** −10% to −14% nodes, and CPU is roughly a wash (−10% to +10%) at t = 9–11, because
  most calls don't cut and B1 subtrees below depth 6 are small. B1 is most of the
  remaining fleet cost. Don't enable it there on this evidence. Try other depths, and B1 at
  t ≥ 13, first.
- **Not measured:** t ≥ 14, and the costly L = 5–7 cells at t ≥ 12. The header refuses those
  when L^(2t−1) > 2^72, which covers t = 12–13 at L = 5–7 (see PR #65's table). Wider
  arithmetic needs a proved extension, not a cast.
- **No timing on cluster hardware.** These are laptop figures under shared load.

## Before any proof use

1. Independent review of ASTRA's premises (Foundations.md, Methods.md, kernel.md) and of
   `independent.py`, by a reviewer who has not seen these results.
2. A parity rule for the worker that accepts removed Q lines only when Stage 1 rejects them.
3. Tables generated on the node and checked against a pinned hash per (t, mode, L), and an
   `ENUM_Q_VERSION` bump plus a separate checkpoint namespace, so no task mixes trees.
4. Speculative-mode runs (PR #44) on a separate node at t = 13–14 before any proof-mode run.
