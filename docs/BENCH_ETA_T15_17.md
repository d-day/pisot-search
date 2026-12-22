# Benchmarking + honest ETA for t=15,16,17 (Fable advisory backend)

## Why
Dashboard Bench & ETA `ETA_ROWS` are hard-coded priors: t15 25–55T,
t16 250–550T, t17 2.5–5.5P nodes. t=12 was once predicted done 10+ h
early. This replaces priors with sampled measurements, labelled by basis.

## Front end
`docs/bench-eta.html` renders `docs/bench_eta_samples.json` (estimates
produced by `analysis/bench_eta.py`): per t, basis (prior-only / thin /
sampled), sampled/total tasks, strata covered, node range, ETA + cost
range. No point estimate without its range and basis. Wiring this panel
into `dashboard.html` Bench & ETA tab is a follow-up single-purpose PR
(mockup-exact rule); the JSON contract is the interface.

## Sampling plan
Strata: t × case(A/B) × delta(0/1) × L-band(2–3, **4–7 peak**, 8+).
Peak band gets 50% of sample budget (heavy tasks dominate work).
Samples are shadow-ledger records with phase timing
(enum/stage1/io), subtask progress, nodes, survivors. Partial tasks
scale by subtask fraction; <5% progress is refused, not extrapolated.
Calibration: predicted-vs-actual on completed t≤14 rows gives a median
correction factor + spread, applied only with its n shown.

## Estimator
Stratified mean nodes/task × total tasks, bootstrap 90% CI over sampled
tasks. Unsampled t falls back to dashboard prior, labelled
"prior-only, NOT sampled". CI covers sampling error only — not model
error, fleet speed, or new culls; those stay separate multipliers.

## Fable backend (dry-run default, no spend)
`bench_eta.fable_payload()` builds a Batch API JSONL record from
estimates + survivor characterization (companion survivor PR) +
calibration. Fable proposes per-t multiplicative corrections with
reasons/risks. **Advisory only, never proof.** A correction is accepted
only if `check_correction()` shows it improves log-error on holdout
samples. Going live needs: claimed API credits + key in env
(`ANTHROPIC_API_KEY`, never committed), real fleet samples, holdout set.

## Honest-ETA rules
1. Range + basis + sampled/total always shown together.
2. Prior-only is labelled prior-only. 3. No 100% before done=total.
4. Calibration factor shown with n. 5. Fable corrections gated by holdout.
