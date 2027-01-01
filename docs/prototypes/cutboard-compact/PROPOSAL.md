# Cutboard compact v2 — proposal, no PR

## Drew corrections applied
- Graph right edge complete: axis t8–17, end labels inside plot, no clipped lines.
- Cuts overlaid on sampler data: grid now L2–15, ✕ excluded/capped, ◐ partially capped (n/4 quadrants), purple Cellblock-closed.
- Graph shows actual remaining work: solid = after caps/Cellblock, dashed = raw sampled, toggle Remaining/Raw/Both. t14 drops 12.94 → 12.56 log10 (Cellblock, real sampler_data.json Dec 29).
- Tap a cut chip: grid highlights where it bites + measured shrink; proposed stacks never synthesized.
- Picker scales past 4 runs: search box, horizontal scroll rail, pinned selected tray, colour cycle + dash for >8.

## Honesty
- L9+ unsampled: capped state shown, no fake numbers. Totals are sampled-range L2–8 remaining, labelled.
- t17 L8 is not excluded in sampler_data (wide, 16.66); caps bite L9+ partially (0–3/4 quadrants). If dashboard shows it cut, that state must feed this view — flagged, not invented.
- Non-fleet runs' remaining = raw minus fleet cut delta (modelled, mockup only); production computes per-run from its own cells.
- Exact certified ≠ sampled; unsampled stacks never synthesized.

Mockup: mockup.html, real cells/boxes embedded, iPad width.

## Blank-chart fix (2027-01-02)
Right chart was blank everywhere, not just iPad: unquoted SVG attributes
(`stroke=#1d2c4d/>`) put the `/` inside the attribute value, so `<line>`
never self-closed and swallowed every following chart element as
unrendered children. All SVG attributes now quoted; end labels staggered;
t8–13 annotated "exact rows, no sampled totals" (sampled row totals exist
t14–17 only, so left half of axis is intentionally empty). Verified
headless Chromium screenshots at 820/1024px: screenshot-820.png,
screenshot-1024.png. Selected fleet-2000/v6-20000 lines nearly coincide
(data really is that close), blue mostly hidden under yellow.


## Auto-zoom difference graph (2027-01-02)
Right graph no longer plots absolute log10 row totals (several orders of
magnitude, so proportional gaps were compressed into overlap). It plots each
selected run as % of the first selected baseline at the same t (t14–17),
y-axis auto-cropped to the selected spread with padding, baseline = 100%,
differential % labelled on points (≤4 selected) and in the table below.
Remaining/Raw/Both toggle preserved. Annotation states overlap meant
proportionally close, not identical, and row totals alone cannot localise a
gap to tail cells — grid/cut overlay does that. Verified screenshot-820.png:
fleet-2000 baseline vs v6-20000 = 115% / 93% / 98% / 98% at t14–17,
y auto-zoomed 85–120%.

## Graph follows selection (2027-01-02, v4)
Right graph is driven by grid selection, auto-zoomed in every mode:
- **None:** row totals t14–17 as % of first selected baseline (85–120% zoom for fleet-2000 vs v6), differential table below.
- **Row** (tap t label): that row's L profile L2–15, white cell total (sampled t14–17 / exact t8–13), thin quadrant lines A0/A1/B0/B1, ✕/◐ capped markers at top with no fake height, Cellblock band t14 L7–8, peak-L label (peak at L8 = sampled edge, true peak may be L9+), L table below.
- **Cell** (tap cell): quadrant bars A0/A1/B0/B1 auto-zoomed truncated axis (labelled, compare labels not bar lengths), dashed cell total, cuts biting that cell with measured shrink + scope (e.g. Cube-pair −75% in B1 scope, 25% remains), never stacked. Exact/capped cells with no quadrant split show state + cut list instead of invented bars.
- Tap again or ✕ clear returns to row totals. Hash presets #row14 / #cell14-6 for sharing/screenshots.
- Honesty gap, stated in UI: per-run L profiles / per-run cell values are **not** in embedded data — runs carry row totals only, so row/cell modes show the one real cell dataset plus run row-total % as context. Production feed must carry cells per run to overlay runs in row/cell modes; nothing synthesized to fake it.
Verified headless Chromium 820px: screenshot-820-none.png, screenshot-820-row.png (= screenshot-820.png), screenshot-820-cell.png.
