# Sounding

Sounding fills Cutboard with sampled data from the fleet.\\
A sounding is a sampler run over cells too big to enumerate.\\
It replaces illustrative grid heat with sampled estimates and ranges.

## Spend rule

Fleet spend for sampler data is approved in principle.\\
Estimate first, from measured path cost, before committing a run.\\
Caps are per service: Google one, Amazon one, Oracle its own.

Modelled cost is labelled modelled, never presented as billed.\\
A run that threatens a cap stops for a fresh decision.\\
Small runs that populate cells are fine inside the estimate.

## Measured basis

On the validation slice, `10,000` shadow paths took `0.82 s` locally.\\
That is about `82 µs` per path, including process startup.\\
Bigger cells cost more per path; width by depth is the driver.

A first sounding should measure path cost on `t=14` slices first.\\
Then extrapolate to `t=15-17` from measured, not guessed, rates.\\
`analysis/sounding_plan.py` does that arithmetic and checks caps.

## First run proposal

Sample `t=14` first: four cases, `L=2-8`, `2,000` paths per `E1` slice.\\
Shadow-evaluate endpoint-dual and cube-pair where they apply.\\
That prices the row Drew wants to run and its waiting cuts.

Then sample `t=15-17` peak band `L=4-7` at `1,000` paths per slice.\\
Widen paths only where the range is too wide to decide.\\
Runs go through the test harness so results land on the dashboard.

## Estimate shape

Cost is slices times paths times measured seconds per path.\\
Divide by node cores for wall time, multiply by the service rate.\\
The plan script prints modelled dollars per service against its cap.

No run in this PR spends anything.\\
It adds the plan and the estimator only.\\
The first actual sounding needs its estimate checked against live caps.

## First sounding, 2026-12-28 (local, $0)

The first sounding ran locally, not on the fleet.\
Fleet nodes were all stopped when checked that evening.\
AWS nodes sat near their shown budgets, so nothing was launched.

Scope: `t=14-17`, `L=2-8`, all four cases, `200` paths per `E1` slice.\
That is `112` quadrant cells and `892,200` paths in `511 s` wall.\
B1 peak cells also got cube-pair and endpoint-dual shadow runs.

Sampled row totals (`L=2-8`): `t=14` `10^13.0`, `t=15` `10^14.26`.\
`t=16` `10^15.38`, `t=17` `10^16.93`, relative SE `10-35%` per row.\
Per-cell relative SE runs `10-65%`; wide cells are hatched on the board.

Shadow shrink on B1 `L=4-7`, median over `16` cells:\
cube-pair `-74%` (range `-44..-97%`), endpoint-dual `-38%`.\
Ranges are wide at `200` paths per slice; treat them as first soundings.

Modelled fleet cost for the same `1,524` core-seconds is cents.\
That is modelled, not billed; actual spend was `$0` local.\
A fleet rerun at more paths per slice is the way to narrow ranges.

Reproduce with `analysis/sounding_run.py --enum-q ./enum_q`.\
Aggregates live in `docs/sampler_data.json`, labelled sampled-local.\
`L>=9` board states come from the real caps and were not sampled.

## Second sounding, 2026-12-29 (fleet, 10x paths)

The second sounding ran as job `sampler-1` on `oci-e5-ad1`, `8` cores, `4 min` wall.\\
Scope matches the first: `t=14-17`, `L=2-8`, all four cases, `2,000` paths per `E1` slice.\\
That is `28` cells and `8,922,000` paths, ten times the local run.

Sampled row totals (`L=2-8`): `t=14` `10^12.94`, `t=15` `10^14.24`.\\
`t=16` `10^15.43`, `t=17` `10^16.83`, relative SE `4%`, `8%`, `9%` and `20%`.\\
The local totals agreed within `0.1` in `log10`; the error is lower.

Shadow shrink on B1 `L=4-7`, median over `16` cells:\\
cube-pair `-74.5%` (range `-48..-90%`), endpoint-dual `-40.6%` (range `-28..-55%`).\\
Cost was modelled at about `$0.01`, not billed.

Measured path cost was about `0.18 ms` on this node, not the modelled `1.7 ms`.\\
The job drew no cells while it ran, which `CELL-VISIBLE` now forbids; this data replaced the local sounding in `docs/sampler_data.json`.

## Refresh Cutboard data

One command reruns the sounding and merges into `docs/sampler_data.json`.\\
Hand-maintained boxes, validation and verdict are preserved.\\
The page fetches that JSON; there is no embedded copy to drift.

```bash
python3 analysis/sounding_refresh.py --dry-run
python3 analysis/sounding_refresh.py --enum-q ./enum_q --paths-per-slice 2000
```

`--dry-run` prints slices, paths and modelled core-hours, spending nothing.\\
Scope flags: `--t-min/--t-max`, `--l-min/--l-max`, `--shadow` cuts.\\
Output records generated time, paths per slice, scope and per-cell SE.
