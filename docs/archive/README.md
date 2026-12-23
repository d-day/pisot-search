# Documentation Archive

Superseded handoff briefs and negative computational experiments, preserved so future contributors do not repeat dead ends.

## What Didn't Work (Negative / Low-ROI Results)

| Idea | Where Tested | Measured Result | Why It Hit a Wall |
| :--- | :--- | :--- | :--- |
| **Fixed-factor `S`-mode branching** ($Q = h_S Q_{\text{rem}}$) | [`../FABLE_OPTIMIZATION_RESULTS.md`](../FABLE_OPTIMIZATION_RESULTS.md) §5 | `B9 d1 L4`: `8.43M → 11.14M` nodes (**worse**) | `|Q_rem(1)|` stays undetermined until the leaf in prefix coordinates. |
| **Lagrange dual-basis clipping inside `(E_1..E_t)`** | [`DUAL_BASIS_NOTES.md`](DUAL_BASIS_NOTES.md) §2 | `B9 d1 L4`: `1.04×` nodes, `0.85×` wall (**slower**) | Exact Cohn–Kumar bounds on `Q(0..3)` still cannot shrink the fat projection of the thin `Q(1)` slab onto early `E_k` prefixes. |
| **Bottom-up `Q(1+v)` enumeration (`n=1` Bernstein–Cauchy bounds)** | [`DUAL_BASIS_NOTES.md`](DUAL_BASIS_NOTES.md) §3 | Depth-2 box `~2.2M` vs `534` in `v0.4.1` (**worse**) | Bernstein ellipse must wrap around $y=4$ where $|Q(4)|$ is large; loses $c_2, c_3, \dots$ until the end. |
| **Naive `|Q(1)| = 1` as a proof gate** | [`../ASTRA_RESULTS.md`](../ASTRA_RESULTS.md) §5 | Holds on 249/249 `t <= 10` survivors, **fails on `A11 d1 L2`** (`Q(1) = 0`) | Useful only as a counterexample-hunting heuristic, never an exact filter. |
| **Separate `A1` and `B0` trees instead of the shared `A1B0` tree** (candidate C6) | [`../../analysis/survivor_stats/C6_STEP3.md`](../../analysis/survivor_stats/C6_STEP3.md), test runs `a1mode-t11-L6` / `a1b0-t11-L6` (2026-12-23) | `A11 d1 L6` + `B11 d0 L6`, same code and node: `2,364 → 2,029` core-s (**−14%**), `547M → 594M` nodes (+8.5%) | The pure `A1` tree is not small: 48% of the shared tree's time although it yields 0 lines. Too little gain for a proof-path change. |

## Superseded Handoff Briefs

- [`ASTRA_HANDOFF.md`](ASTRA_HANDOFF.md) — Brief for GPT-6.3-Astra (completed in [`../ASTRA_RESULTS.md`](../ASTRA_RESULTS.md)).
- [`FABLE_OPTIMIZATION_HANDOFF.md`](FABLE_OPTIMIZATION_HANDOFF.md) — Brief for Fable (completed in [`../FABLE_OPTIMIZATION_RESULTS.md`](../FABLE_OPTIMIZATION_RESULTS.md)).
- [`muse-handoff.md`](muse-handoff.md) — Early MUSE derivation, $L$-cap framework, and $k \ge 29$ Herglotz construction (verified in [`../../muse-resume/handoff_verify/herglotz/verdict.md`](../../muse-resume/handoff_verify/herglotz/verdict.md)).
