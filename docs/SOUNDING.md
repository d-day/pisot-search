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
