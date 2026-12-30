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

## Sample library

Every labelled sounding is kept as its own file, so runs can be compared later.\\
Samples live in `docs/samples/`, one file per run, named `<date>-<label>.json`.\\
`docs/samples/index.json` lists them oldest first, with settings and scope.

A sample file is immutable once written.\\
Reusing a date and label is refused before any sampling starts.\\
Pick a new `--label` for a new run instead of overwriting the old one.

```bash
python3 analysis/sounding_refresh.py --enum-q ./enum_q --label fleet-2000 --pin-baseline
python3 analysis/sounding_refresh.py --enum-q ./enum_q --label cube-pair-off --settings ENUM_Q_CUBE_PAIR=0
```

`--label` writes the new sample and still merges into `docs/sampler_data.json`.\\
Without `--label`, only that merge happens, as before.\\
`--pin-baseline` marks the sample other runs compare against by default.

Each sample records its timestamp, `git_sha` and `ENUM_Q_VERSION`.\\
It also records `ENUM_Q_*` settings, paths per slice, seed scheme and scope.\\
Shadow cuts, where it ran and wall time are recorded too.

Cells carry `t`, `L`, `log10`, `rel_se`, quadrants, `width_log10` and paths.\\
Row totals and shadow shrink sit beside them.\\
A diff between two samples is a join on `t`, `L` and quadrant.

The first entry is `2026-12-29-fleet-2000`, the pinned baseline.\\
It is the `sampler-1` fleet run, migrated from `docs/sampler_data.json`.\\
Its env settings were not recorded then, so the file says so instead of guessing.

## Run it as a job

`analysis/sounding_job.py` is the Sounding as a program job.\\
It builds `enum_q` on the node and samples one `(t, L)` cell at a time.\\
`{workers}` slices run at once, so a 32-core node is used whole.

```bash
python3 cluster/ops/job.py start sampler-1 --code runs/sampler-1 --workdir analysis \
    --program "sounding_job.py {out} --workers {workers} --paths-per-slice 2000" \
    --cell-feed yes \
    --what ... --learn ... --series ...
```

Each finished cell lands in `cells/` at once, so a stop loses no finished cell.\\
A restart skips the cells it finds.\\
`--limit-min 60` is the abandon rule: past it no new cell starts and nothing is merged.

At the end `sampler_data.json` holds this commit's `docs/sampler_data.json` with the cells merged in.\\
The job never edits the repository; merging is a separate step, after the numbers are read.\\
Exit codes: `0` done, `4` incomplete, `75` stopped on request, `1` build failed.

## What the dashboard shows

The job writes the dashboard's cell files, as every job that touches cells must (`CELL-VISIBLE` in `AGENTS.md`).\\
Each quadrant is `active` while it is sampled and `done` when it ends.\\
The run's box counts cells and names the one being sampled.

A sampled cell is drawn as dots, never as a solid searched cell.\\
Selected, it reads "sampled (tree size only, not searched)".\\
The look shows only while the run is on and leaves about 30 seconds after it ends.

The lasting record is the Cutboard page, from `docs/sampler_data.json`.\\
Nothing sampled is ever drawn on the proof's rows.\\
The files come from `analysis/sampler_feed.py`; `--feed DIR` names the folder outside a program job.

## Compare runs

The Cutboard page has two drop-down lists under the cell detail, "Run A" and "Run B".\\
They read `docs/sampler_runs.json`, which keeps each run's size and error per cell.\\
The page shows the two runs side by side for the selected cell, for each row of `t`, and in total.

A cell "agrees" when the two sizes differ by at most twice their combined standard error.\\
This compares the runs; it does not say either is right.\\
The Cutboard's own numbers stay in `docs/sampler_data.json` and do not change when you pick runs.

To add a run, use the file its job wrote:

```bash
python3 analysis/sampler_runs.py add sampler-3 --data ~/pisot-test-runs/sampler-3/out/sampler_data.json \
    --label "sampler-3: 20,000 paths per slice" --where "fleet: <node>, job sampler-3"
```

## Closed-row calibration

Rows `t=8-13` are CERTIFIED, so their proof runs left exact counts.\
`docs/certified_exact.json` holds those ledger `nodes_total` values.\
Rebuild it with `sounding_refresh.py --write-exact-overlay`.

Sample files and `sampler_data.json` carry them as `exact_*` fields.\
They sit beside the sampled values, never replacing them.\
A cell with a quadrant missing gets `exact_complete: false`, no total.

That happens at `t=9 L=7-8` (no `A1` record) and `t=12 L=8`.\
Those quadrants were capped out of the certified universe.\
`B0` often carries the shared `A1/B0` tree count, labelled as shared.

Exact is not the sampled quantity, and the files say so.\
Exact is whole-cell, all `E1`, cuts as they were when each cell ran.\
Split runs recount shared prefixes in their `nodes_total`.

Sampled is the `E1` band `[0.70, 1.00)` of `ceiling * L` only.\
It uses current cuts, with the shadow cuts excluded from the tree.\
Read exact against sampled as order-of-magnitude calibration only.
