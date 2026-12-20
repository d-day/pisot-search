# Pisot search: why the ETAs keep being wrong, and a plan to fix them

Draft plan for clarification / implementation (e.g. by Opus).
Repo: `d-day/pisot-search`, inspected at `main` = `1440b2f` (2026-12-20).
Live feeds checked 2026-12-20 ~10:34 EST. No operational identifiers in this doc.

## TL;DR / verdict on the idea

The shadow-ledger idea is sound, but timestamps alone will not fix the
predictions. The ledger already contains a per-task `elapsed`, and the
predictions were still wrong by a lot, because the *model* that turns ledger
numbers into an ETA is wrong in at least four independent places, all of
which biased the t=12 prediction in the optimistic direction:

1. **Node budget**: dashboard hard-codes t=12 at 25–55B nodes (point 35B,
   "calibrated v0.6.1", `docs/dashboard.html` ETA_ROWS / v061Nodes) and a
   flat 10×/t growth after that. The repo ledger's *completed* t=12 rows
   alone already sum to 31.2B nodes, with the heaviest tasks still running.
2. **Speed**: dashboard floors fleet throughput at 0.25M nodes/s/vCPU
   (`effNps = max(totNps, liveVcpus * 0.25e6)`) and the bench table quotes
   0.30M/vCPU from a B9 d1 L4 micro-benchmark. Live fleet right now:
   ~7.6M nodes/s over 64 vCPUs ≈ **0.12M/vCPU** on the actual t=12/13 mix —
   the floor alone makes ETAs ~2× optimistic whenever live throughput is
   measured correctly, and masks it when it isn't.
3. **Progress fraction**: remaining work is computed as
   `nodes × (1 − tasks_done/tasks_total)` with a 5% floor. Task count is
   not work: the remaining t=12 tasks are precisely the heavy L=5–8 ones,
   and the denominator is inconsistent (coverage feed says 38 t=12 tasks,
   claimed-caps only; the ETA node budget assumes the Astra-reduced 26).
4. **Throughput measurement itself is broken**: `watch_status.py` computes
   `done_nodes` from a top-level `nodes_total`/`nodes` field that result
   rows don't have (it's nested under `split`, or only in the `stderr`
   string), so `total_nodes` = active-checkpoint nodes only. The feed's
   `current_nps` is the derivative of that: it drops to 0 / goes negative
   (clamped) every time a task completes and its checkpoint is deleted,
   and only updates when a ≤120s subtask lands. Any ETA dividing by this
   number inherits the noise.

So the fix has three parts, in order of value:

- **(A) Measure core-seconds directly, per bucket, under the current code** —
  re-run t=8,9,10 end-to-end in isolation (cheap, parity-checkable), and
  sample specs from t=13–17 (and remaining t=12) with a stratified,
  probability-recorded design. Estimate *core-seconds*, not nodes × assumed
  nodes/s. Nodes are not a stable work unit across engine versions
  (v0.4→v0.8 changed node counts by design) or across t (per-node cost
  rises with t; see table below).
- **(B) Shadow ledger** so every future number carries its provenance:
  wall timestamps, host/hardware, git SHA, `enum_q` binary hash, workers/
  window/sub-timeout, caps mode, and a phase split
  (enum / filter / LLL / checkpoint). Without provenance, `elapsed` values
  from different versions, machines, and timeout regimes get averaged
  together — which is a large part of how we got here.
- **(C) Backtest before trusting**: run the sampling estimator blind on
  t=10 and t=11 (known totals) and on remaining t=12. If its intervals
  don't cover the known answers, the sampling design is refuted at that
  granularity and we say so, rather than shipping another confident ETA.

Concrete motivating case (Drew, 2026-12-20): t=12 was predicted done at
least 10 hours ago; it is still running and the remaining time is genuinely
unclear. Section 2 decomposes that miss. Nothing in this plan requires
stopping the live search; instrumentation deploys at the next natural
restart/redeploy, and all re-runs/sampling happen in isolated directories
off the live checkpoint tree (see hard rules, §7).

---

## 1. What timing data already exists (audit)

### 1.1 Result ledger `muse-resume/pipeline/q_search_results.jsonl`

470 rows in repo at inspection (live GCP feed: 483 completed, so repo lags
live by ~13 rows). Fields: `case,t,delta,L,d,ceiling,Q_count,survivors,
stderr,elapsed` on all rows; newer rows (202/470) add
`stats{...},resumed_from,qcache_hit,split{subtasks_done,splits,timeouts,
nodes_total}`. **No timestamps, no host, no code/binary version, no
workers/window/sub-timeout, no caps mode.**

`elapsed` semantics (`q_search.py: apply_spec_outcome`, `split_result`):
sum over subtask attempts of `run_spec_isolated` wall time (enum_q +
`filter_lines` + qparts write), including timed-out attempts. It is
approximately *core-seconds*, not task wall time (subtasks run in parallel
across workers). It excludes: queue/claim wait, parent-process checkpoint
saves (`_save_split` in `apply_spec_outcome`), survivor sidecar appends,
S3 sync, idle/downtime, and any attempt in flight when a worker was killed
(that attempt's time is simply lost). Duplicate work on another shard is
not in the row that "won". Q-cache-hit rows (B0 twins) have `elapsed` =
filter-only time and `nodes_total` ≈ 0.

Aggregating the repo ledger (nodes from `split.nodes_total` or parsed from
`stderr`; 13 legacy B8 qcache rows have no node count):

| t | rows | nodes | Σ elapsed (core-h) | nodes/elapsed | Q | survivors | timeouts |
|---|------|-------|--------------------|---------------|---|-----------|----------|
| 8 | 58 | 1.80B | 1.10 | 454k/s | 1,065,511 | 0 | 0 |
| 9 | 34 | 4.45B | 4.06 | 304k/s | 457,445 | 29 | 28 |
| 10 | 33 | 6.70B | 16.9 | 110k/s | 18,233 | 220 | 320 |
| 11 | 34 | 31.5B | 63.0 | 139k/s | 8,299 | 4,837 | 1,226 |
| 12 | 28 | 31.2B | 180.5 | 48k/s | 69,632 | 46,289 | 3,953 |
| 13 | 3 | 0.43B | 4.96 | 24k/s | 18,280 | 12,101 | 59 |

Read this table as a warning, not as calibration: each row mixes engine
versions (v0.4.1→v0.8), machines (laptop / GCP c4 / AWS c7i), timeout
regimes (pre-v0.7 timeout-split waste vs frontier resume), and filter load.
Examples:

- `A12 d1 L6`: elapsed 95.7 core-h, 11.5B nodes, **2,301 timeouts**.
  At up to 120s per timed-out attempt, timeout-split waste alone can
  account for most of that elapsed; its nodes/elapsed (33k/s) says almost
  nothing about current engine speed. This one row is >50% of t=12's
  Σ elapsed.
- `B13 d1 L3`: 0.42B nodes but 18,280 Q, all exact-checked, 12,101
  survivors, 4.93 core-h → 24k nodes/s. Survivor/filter load and/or
  version effects are lumped into the same `elapsed` as enumeration.
- t=8's 454k/s vs t=12's 48k/s is not a 9× engine slowdown; it's
  confounded by all of the above plus genuinely rising per-node cost
  with t (deeper tree, larger coefficient arrays, cache pressure) and
  32-workers-on-32-vCPUs contention in cloud runs vs however t=8 was run.

### 1.2 Split checkpoints `q_search_checkpoint/split_*.json`

Per active task: queue of remaining specs, `subtasks_done`, `splits`,
`timeouts`, `Q_count`, `nodes_total`, `elapsed`, `enum_version` (=1,
deliberately not bumped across v0.5–v0.8 so checkpoints survive upgrades —
good for resume, bad for provenance), survivor counters. No timestamps;
file mtime is the only "when". Dashboard `pct` =
`subtasks_done/(subtasks_done+len(queue))`: **not a work fraction** —
specs are wildly unequal, the queue grows as splits happen, and the
initial queue is ordered heavy/sweet-spot E1 first
(`load_or_init_split`). A task at "95%" can have most of its core-seconds
left, and vice versa. Live example: `A13 d1 L7` shows 97.7% with 53.5B
nodes already counted; `A12 d1 L9` shows 8.2% with 0.27B.

### 1.3 S3 queue (`cluster/s3_queue.py`)

`claims/<key>.json` = `{host, ts, task}`, heartbeat-renewed (ts is *last
heartbeat*, not claim start — start time is overwritten).
`done/<key>.json` = the result row; S3 `LastModified` is a real
completion timestamp (for AWS-shard tasks; GCP has no S3 queue).
`_list_keys` already returns LastModified but `list_done()` discards it.

### 1.4 Status feeds (`watch_status.py` → dashboard)

Per shard, every ~10s: `updated_ts`, host, vcpus, session/cumulative
elapsed and USD (from `cost_state.json`: `cum_usd, cum_elapsed_sec,
updated_ts`), `current_nps` (broken, see TL;DR #4), cpu%, completed count,
coverage_by_t (claimed-caps denominator, t=8..13 only), coverage_cells,
active_tasks (label, pct, nodes, Q, surv), and a 60-sample in-memory
history (not archived anywhere — once the watcher restarts, it's gone).
Cumulative USD is `elapsed × assumed hourly rate`, not billing data.

### 1.5 Existing benchmarks / predictors

- `cluster/startup_bench.py`: ~10s, all cores on B9 d1 L4, then
  ETA = hard-coded v0.5 node totals (12×/t growth) / measured nps × 1.25
  cushion. Node totals and growth are two engine generations stale;
  B9 L4 throughput does not transfer to t=12/13 L=5–8 mix (see §2).
- `cluster/pilot_bench.py`: weak/strong scaling + high-t sample +
  clearance table anchored on t=10 v0.4 nodes (1.3B) with 10–15×/t
  growth and nps-per-core interpolated by a `t_ref/t` guess. Useful
  harness skeleton; its constants are stale and its high-t sample
  measures only raw enum_q nodes/s at L=2, B1, no filter, no splits,
  no checkpointing.
- Dashboard ETA (above): hard-coded node ranges, 10×/t, task-count
  progress, live-nps-or-floor speed, burn = assumed hourly rates
  (GCP $0.32, AWS $0.40/32vCPU). Also `ETA_ROWS` totalTasks for t=17
  (36) doesn't match the actual certified+Astra universe (29; A1 has
  d=38 > 37), and coverage denominators (38/43 for t=12/13) don't match
  the Astra universe (26/28) the node budgets assume.
- `docs/CONTROL_SUMMARY.md` (2026-12-20 09:04 EST): "t=12 clears within
  ~30–60 min; full t=13 (~500–800B nodes) ~10–15 hrs at ~12–15M/s fleet
  rate." At 10:34 EST t=12 was still running with heavy tasks active,
  fleet was 64 vCPUs (E1/W2 down) doing ~7.6M nodes/s. This is the
  prediction style this plan replaces: a point range with no stated
  basis, no interval methodology, no recalibration when reality diverges.

### 1.6 Filter/LLL cost — checking the "almost O(1)" claim

Drew was told filter/LLL is extremely cheap, almost O(1). Code check
(`q_search.py: filter_lines, prefilter_rejects, whole_lb, disc_Q,
amgm_filter`; `pisot_solver.certify_Q_simplex`):

- Per Q line: mod-2 check (cheap), else `prefilter_rejects` →
  `whole_lb` → `disc_Q`: exact Bareiss determinant of a (2t−1)×(2t−1)
  matrix with big-integer entries. That's O(t³) big-int work per Q —
  not O(1) in t, though small next to enumeration when Q_count ≪ nodes.
- Q that pass prefilter (`exact_checked`): `amgm_filter` does sympy
  `factor_list` + resultants per factor. Per survivor: inline LLL
  certification (`certify_Q_simplex`, max_nodes=50,000).
- Empirical isolation via qcache rows (filter-only, no enumeration):
  37 rows, 209,836 Q, Σ elapsed 291.8s. But distribution is skewed:
  `B12 d0 L4` alone: 9,138 Q, 2,353 exact-checked, 2,160 survivors,
  **225.7s** (~104ms/survivor). Most other qcache rows are <5s.
- Relative scale: that 225.7s is ~1% of its A1 twin's 6.6 core-h
  enumeration. For survivor-dense low-L buckets at higher t
  (e.g. B13 L3/L4/L5: tens of thousands of survivors already in active
  checkpoints), filter+LLL could plausibly reach several % to >10% of
  bucket core-seconds — currently unknowable because `elapsed` lumps
  phases together.

Verdict: "almost O(1)" is defensible *relative to nodes* in most buckets,
false as an absolute, and exactly wrong for B0 qcache tasks (filter is
100% of their cost) and possibly material in low-L survivor-dense
buckets. The shadow ledger's phase split (§3) settles this with data
instead of assertion; the sampler (§5) must include filter/LLL in spec
cost, not just enum_q.


---

## 2. The t=12 miss, decomposed

Live at ~10:34 EST 2026-12-20: GCP feed 483 completed, t=12 coverage
34/38, t=13 10/43, active A12 L8 (95% subtasks, 2.97B nodes), A12 L9
(8%, 0.27B — note L9 is *outside* the Astra cap for A1 t=12, i.e. work
the current caps say is unnecessary, still consuming a shard), B12 L8,
A13 L7 (98%, 53.5B nodes). AWS-E2: 470 completed, t=12 28/38 in its
local view, active A12 L5/L6/L7 and B12 L5/L6/L7/L8 among many t=13
tasks — including A12 L6, which is already *done* in the repo ledger
(duplicate work across shards, invisible to any single ledger).
E1/W2 down. Fleet 64 vCPUs, ~7.6M nodes/s combined, ~$0.72/hr burn.

Why "done 10+ hours ago" was predictable from the model, and wrong:

| Factor | Model assumed | Reality |
|---|---|---|
| t=12 node total | 35B point (25–55B) | 31.2B already in completed repo rows; heavy L5–8 tasks still active with billions more; total plausibly ≥45–60B in current node units |
| Fleet speed | ≥0.25M/vCPU floor; 0.30M bench | ~0.12M/vCPU live on this mix |
| Fleet size | 128 vCPUs | 64 (E1 MaxSpotInstanceCountExceeded, W2 capacity; both unwound) |
| Progress | task-count fraction, 5% floor | remaining tasks are the heavy band; B0 twins wait on A1; excluded L9 work still running; duplicate A12 L6 |
| Throughput signal | feed `current_nps` | derivative of active-only nodes (done_nodes bug); collapses on every completion |
| Elapsed history | ledger `elapsed` as calibration | mixes versions/machines/timeout waste (A12 L6: 95.7 core-h, 2,301 timeouts) |

Each factor is 1.3–2.5× optimistic; multiplied, that's the miss. No
single "multiplier" patch fixes this — the estimand and the measurement
both have to change. Note also the honest unknown: even now, remaining
t=12 time can't be read off subtask-% (unequal specs, growing queue) or
active nodes (no denominator). That is precisely what §5 sampling of the
remaining specs would provide.

## 3. How many tasks must we characterize? (concentration + heatmap)

Companion visual: `pisot-work-overhead-heatmap.html` — per (t, L) cell,
quadrants Aδ0/Aδ1/Bδ0/Bδ1, four panels: core-hours, nodes, multiplier
`m(task) = (elapsed/nodes)/median_t(elapsed/nodes)`, and timeout
exposure `o = min(1, timeouts·120s/elapsed)`, with hover detail
(Q, exact_checked, survivors). It is the height map's quantitative
sibling: same terrain, but height = measured core-seconds and color
overlays for overhead. Caveat printed on it: mixed versions/machines.

Concentration from the ledger (share of a t-row's Σ elapsed):

| t | tasks | top-3 | top-5 | top-10 |
|---|-------|-------|-------|--------|
| 8 | 58 | 51% | 71% | 91% |
| 9 | 34 | 36% | 56% | 84% |
| 10 | 33 | 42% | 60% | 91% |
| 11 | 34 | 51% | 68% | 92% |
| 12 | 28 | 66% | 77% | 94% |

Answer: **~10–16 tasks per t need deep characterization** (the
L≈3–8 band, δ1-heavy, plus A1 tasks whose B0 twins ride the qcache);
they carry ~90% of core-seconds. The remaining ~15–20 tasks per t can
carry a bucket multiplier with a wide interval — even a 2× error there
moves the t-total by only a few %. For remaining t=12 specifically, the
enum-heavy remainder is essentially A1 L5/L7/L8 (+B0 filter twins), so
characterizing 3 tasks' remaining specs answers Drew's immediate
question. For t=13: 28-task Astra universe, deep-characterize the
L=4–7 quadrants (~12–16 tasks, B0 mostly filter-only).

But "characterize a task" cannot mean "run it and see" for t≥14 — that's
the search itself. Within a heavy task, the sampling unit is the
**spec** (E1×E2×E3 range; initial queue = E1 exact × ~8 E2 chunks,
then split descendants). The multiplier for a heavy task is then
estimated as

```
core_sec(task) ≈ Σ_strata  N_h · mean(core_sec of sampled specs in stratum h)
m(task)        =  core_sec(task) / (predicted_nodes(task) / nps_ref)
```

with strata by E1/F0 band × E2 chunk (× split depth if sampling
descendants), N_h known exactly from the spec frame, inclusion
probabilities recorded. How many *specs* per heavy task is a variance
question, answered by a pilot: sample ~20–40 specs per heavy task
stratified, estimate within-stratum CV, then Neyman-allocate further
samples ∝ N_h·sd_h until the task-total CI half-width ≤ ~15–20% or the
sample budget cap hits. If spec costs are so heavy-tailed that this
doesn't converge within budget, that refutes spec-sampling at that
depth for that t — fall back to finer split depth (cheaper, more
homogeneous specs) or report the wider interval honestly.

## 4. Shadow ledger design

Append-only JSONL per shard, e.g. `shadow_ledger.jsonl` beside the
results file, synced to S3/GCS alongside `done/`, merged deduped by
`event_id`. Written only by the worker parent process (in
`apply_spec_outcome` / `_finish_task` / claim path), never by pool
workers, to avoid contention. Env kill-switch; overhead A/B-measured
with acceptance <0.1% wall.

Event types: `run_start`, `task_claim`, `subtask_attempt`,
`task_finish`, `run_heartbeat` (optional, 60s), `sample_attempt`
(§5, same schema + inclusion probability). Fields:

- Identity/provenance: `event_id` (uuid), `run_id`, `ts_wall` (UTC ISO),
  `ts_mono`, host/shard label, provider/region, instance type, vcpus,
  cpu model, git SHA, `enum_q` binary sha256 + build flags/PGO on/off,
  worker args (workers, window, sub_timeout, caps_mode, trace_k,
  t range, shard spec / s3-queue on/off), assumed hourly USD.
- Task/spec: case,t,delta,L, spec ranges + spec hash, split depth,
  attempt index, resume-cursor in/out, outcome
  (done/resumed/split/timeout/error/qcache), nodes (total; by level if
  enum_q stderr parsing is extended), Q_count, survivors,
  stats{mod2,prefilter,exact}, lll counts by status.
- Phase times (the key addition): `enum_sec`, `filter_sec`, `lll_sec`,
  `checkpoint_sec`, `queue_wait_sec` — requires timing inside
  `run_spec_isolated`/`filter_lines` (return phase breakdown) and around
  `_save_split`/`_append_survivors` in the parent. This settles the
  filter/LLL question per bucket permanently.
- Also add to the *result row* itself (small, joinable): `finished_ts`,
  `run_id`, git SHA. Everything else stays in the shadow file so the
  proof ledger format barely changes.

Fixes that should ride along (small, independent):
`watch_status.done_nodes` (parse nested `split.nodes_total` / stderr),
coverage denominator = certified+Astra universe (26/28/32/34/36/29 for
t=12..17), feed emits per-active-task `elapsed` + queue length, and
archive feed snapshots (append to a status history file) instead of
60 in-memory samples.

Historical backfill (best-effort, label inferred vs exact, with
uncertainty): S3 `done/` LastModified (exact, AWS tasks), checkpoint/
surv/qparts mtimes in unwind tarballs, per-shard results append order
+ git commit times of the ledger file (merged file is sorted — order
destroyed there), `cost_state.json` updated_ts, watchdog/ntfy logs,
cloud launch/billing records, CONTROL/DESIGN history files on Drew's
machine. Purpose is attribution (which version/machine/fleet produced
each `elapsed`), not false precision. Cap effort: half a day; if
attribution stays ambiguous for a row, mark it unusable for calibration
rather than guessing.

## 5. Re-runs and sampling experiments

### 5.1 Isolation prerequisite (do first, safety)

`worker.py --results-file` does **not** isolate checkpoints:
`q_search.CKPT_DIR` is shared for trace-2, `load_or_init_split` would
load live checkpoints and `cleanup_split` would delete them. Add
`--ckpt-dir` (and qcache under it) or run from a copied pipeline dir.
No re-run/sampling touches live `q_search_checkpoint/`, S3 claims, or
the live results file. Ever. (Existing hard rule: never wipe
checkpoints; in-flight state holds tens of billions of nodes.)

### 5.2 Re-run t=8,9,10 under current code (calibration + parity)

- Same binary/build as production per hardware class (GCP c4-highcpu-32,
  AWS c7i.8xlarge), workers=32, window as production, sub_timeout=120,
  caps certified. Plus a 1-worker subset to separate per-core speed
  from 32-way contention.
- Expected cost from old ledger: t8+9+10 Σ elapsed ≈ 22 core-h at old
  versions; current engine should be less. Budget cap ~$2 / ~2h wall
  on one 32-vCPU shard, abort-and-report if exceeded (that itself is
  a finding). Do not run on the live fleet while it's the bottleneck;
  use a replacement/idle shard or accept explicitly.
- Acceptance: Q_count and survivor sets match ledger exactly per task
  (parity gate, like bench_trace1); shadow ledger captures phase split;
  report per-(case,delta,L) core-sec, nodes, m, filter/LLL share.
- Deliverable: current-code ground truth for three t values, and the
  training set for the estimator in §5.4. Stretch: t=11 (~63 old
  core-h) only if t=10 finishes well under budget.

### 5.3 Sample t=13–17 (and remaining t=12) specs, discard work

- Estimand, stated before sampling: remaining core-seconds per t under
  frozen code/binary/hardware, then wall = core-sec/(vcpus × measured
  parallel efficiency) + straggler/tail allowance, cost = wall × burn
  + downtime scenarios (fleet 64 vs 128, spot loss). Report intervals,
  not points.
- Frame: enumerate initial specs per task exactly as
  `load_or_init_split` does (E1 ordered list × E2 chunks, Maclaurin
  pruning), minus specs already done in live checkpoints for
  "remaining" estimates. Strata: t × case/delta × L × E1/F0 band ×
  E2 chunk. B0 tasks: filter-only cost model from qcache data, sampled
  separately if survivor-dense.
- Run sampled specs isolated (`run_spec_isolated` equivalent) with
  production sub_timeout and split recursion, discarding results
  (option: keep-and-fold-in if spec identity matches a live queue and
  Drew approves — saves the sample cost but risks claim/qcache
  interference; default discard, budget is small).
  Record full recursive cost: enum+filter+LLL+checkpoint, timeouts,
  splits, nodes, Q, survivors. Specs too big to finish: split first to
  a target depth calibrated from t=12/13 spec costs (~minutes each);
  never cap-and-extrapolate a single spec's cost from partial nodes
  without a stated model.
- Allocation: pilot 20–40 specs/heavy task → CV per stratum → Neyman
  allocation; sequential batches; stop at CI half-width ≤20% (t=13),
  ≤30% (t=14–15), or sample budget cap (propose ≤2% of predicted
  remaining cost per t, hard $ cap set by Drew). t=16/17: expect only
  order-of-magnitude; say so.
- Bias traps checklist: sweet-spot E1 ordering (stratify, don't take
  queue head), qcache twins, survivor-dense low L (filter load),
  timeout waste regime, sampling contention if run beside live fleet
  (record load; prefer separate shard), PGO/binary identity, spot
  preemption mid-sample (attempt events make it recoverable).

### 5.4 Estimator + backtest (the refutation gate)

- Estimator: stratified Horvitz–Thompson / ratio estimator for
  core-seconds per task and per t, model-assisted (GREG) with
  covariates E1/F0, L, predicted nodes from lower-t fit — but direct
  core-sec is the headline, nodes only a covariate.
- Backtest blind on t=10, then t=11, then remaining-t=12 (sample its
  remaining specs, predict, compare as it finishes): intervals must
  cover known/observed totals at stated confidence, and point error
  should be ≪ current model error. If not, revise strata/depth or
  declare sampling refuted at that t and fall back to wider,
  growth-model intervals with the failure documented.
- Recalibration loop thereafter: every completed task gives
  predicted-vs-actual; maintain per-bucket correction factor and
  publish it on the dashboard with last-calibrated date + code SHA.
  Replace dashboard constants (node ranges, 10×/t, 0.25M floor,
  task-count progress) with ledger/shadow aggregates; keep ranges.

## 6. Implementation phases (PR-sized)

0. **Instrumentation + isolation + feed fixes** (§4, §5.1): shadow
   ledger writer, phase timing, `--ckpt-dir`, watch_status done_nodes
   + denominator, status history archive. Tests: overhead A/B,
   parity on trace-1 bench, kill-switch. Deploy at next restart /
   E1-W2 redeploy; single-file checkout updates on live shards only,
   never `git reset --hard` (tracked results file).
1. **Historical backfill script** (§4): attribution table for existing
   470+ rows, exact vs inferred flags.
2. **Re-run harness + t=8,9,10 run** (§5.2): report vs ledger.
3. **Sampler + estimator** (§5.3–5.4): backtest report on t=10/11/12.
4. **t=13–17 sampling run** within approved budget; prediction report
   with intervals and fleet/downtime scenarios.
5. **Dashboard ETA v2**: consume aggregates, show basis + calibration
   date; remove optimistic floor or label it as assumption.

## 7. Hard rules / risks

- Never wipe or mutate live `q_search_checkpoint/`; never clear S3
  claims except per existing control summary; sampling/re-runs fully
  isolated (dirs, results, qcache, no S3 queue).
- Freeze code/binary during a measurement campaign, or record SHA per
  attempt and treat version as a stratum — don't average across it.
- Spend: explicit caps per experiment, approved by Drew before cloud
  runs; sample cost reported as its own line, not hidden in search burn.
- Proof integrity: shadow/sample data never enters the results ledger;
  parity gates on re-runs; a sampled spec's survivors are discarded
  with the work (or, if kept, go through the normal checkpoint path).

## 8. Refutation criteria (when to stop / change approach)

- Shadow overhead >0.5% wall after optimization → reduce event
  granularity to task-level + sampled subtasks.
- Re-run parity failure → stop; that's a correctness bug, not an ETA
  issue, and outranks this plan.
- Backtest intervals miss on t=10/11 → sampling design refuted as-is;
  do not publish t≥14 estimates from it.
- Spec-cost CV so high that CI targets need >5% of remaining cost in
  samples → report order-of-magnitude only for that t; the honest
  answer may be "unpredictable until the heavy band is partly done,
  here is the recalibration schedule."
- Filter/LLL share >10% in any heavy bucket → it gets its own term in
  the estimator and possibly its own optimization pass.

## 9. Open questions for Drew / Opus

1. Sample + re-run budget cap ($ and wall), and on which shard(s)?
2. Fleet assumption for headline ETA: 64 vCPUs (current) vs 128
   (E1/W2 redeployed)? Publish both?
3. Target accuracy: is ±20% at t=13, ±30% at t=14–15, order-of-
   magnitude beyond, the right bar?
4. Discard sampled work (default) or fold into live checkpoints?
5. Deploy instrumentation at next redeploy, or restart live shards
   sooner (warm-resume cost vs earlier data)?
6. Freeze engine version during measurement, or keep optimizing and
   stratify by SHA (slower convergence, fresher numbers)?

## Appendix: key numbers used above

- Ledger by t: §1.1 table. Concentration: §3 table.
- Astra universe sizes t=12..17: 26, 28, 32, 34, 36, 29 tasks.
  Claimed-only denominators in feed: 38 (t=12), 43 (t=13).
- Live 2026-12-20 ~10:34 EST: GCP 483 done, AWS-E2 470 done (local
  views), fleet ~7.6M nodes/s / 64 vCPUs ≈ 0.12M/vCPU, burn ~$0.72/hr
  at assumed rates; A13 L7 active checkpoint alone: 53.5B nodes.
- Dashboard assumptions: t=12 25–55B nodes, 10×/t growth, speed floor
  0.25M/vCPU, bench 0.30M/vCPU (B9 L4), progress = task fraction.
- Filter isolation: 37 qcache rows, 209,836 Q, 291.8s total;
  worst B12 d0 L4 225.7s / 2,160 survivors.

## 10. Addendum: is the L=4–7 pattern uniform? Are L=8,9 surprising us?

Short answer: the ridge is real but it *moves* with t and differs by
quadrant, and yes — L=8 (and excluded L=9) is a live source of surprise,
partly genuine work, partly accounting/selection effects. Do not attach
one multiplier to "the L4–7 block"; characterize per (t, quadrant, L),
with L=8 included in the heavy set for t≥11.

Elapsed share by L (repo ledger, completed rows only — t=12 is partial
and biased, see below):

| t | L3 | L4 | L5 | L6 | L7 | L8 | L9 | L10 |
|---|----|----|----|----|----|----|----|-----|
| 8 | 5% | 9% | 19% | 18% | 20% | 12% | 9% | 4% |
| 9 | 13% | 26% | 24% | 19% | 8% | 4% | 2% | 0% |
| 10 | 33% | 18% | 20% | 14% | 5% | 1% | 0% | 0% |
| 11 | 1% | 7% | 21% | 31% | 23% | 11% | 1% | 0% |
| 12* | 1% | 6% | 7% | 66% | 11% | 4% | 3% | 3% |

*t=12 excluding the A1L6 outlier (95.7 core-h, 2,301 timeouts):
L4 12%, L5 14%, L6 27%, L7 23%, L8 7%, L9 6%, L10 7% of 84.8 core-h.

Observations:

- **Peak L is not fixed**: broad L5–8 at t=8, L4–6 at t=9, L3–6 at
  t=10 (L3 elapsed share inflated vs its node share — overhead/filter
  or version effects), L5–7 at t=11, L6–7 at t=12 so far. A single
  growth factor per t applied to a fixed L-profile will misplace work
  even if the t-total is right; straggler/tail risk lives in whichever
  L the ridge moves to.
- **Quadrant matters as much as L**: elapsed share by quadrant at
  t=10/11/12 — B1 47%/66%/20%, A1 41%/30%/57%, A0 13%/4%/19%,
  B0 ~0%/0%/4% (qcache filter-only). Within an L block, B1/A1 are the
  heavy tasks; A0 is mid; B0 is cheap unless survivor-dense. The
  heatmap quadrants make this visible cell by cell.
- **L=8 is genuinely heavy at t≥11**: t=11 L8 = 11% of elapsed
  (B1L8 4.29 core-h, A1L8 2.32); t=12 A0L8 done at 6.23 core-h /
  1.81B nodes while A1L8 and B1L8 are *still active* live
  (A1L8 2.97B nodes at 95% subtasks on GCP). At t=13, L8 is inside
  the Astra cap for all quadrants and active checkpoints already hold
  billions of nodes at low subtask-% (e.g. B1L8, A1L8, A0L8 on E2).
  Any model that treats L≥8 as tail/cheap (as t=9/10 suggested) will
  be surprised at t=12/13.
- **L=9/10 surprise is partly scope/accounting, not just work**:
  t=12 completed rows include A0L9 (3.28 core-h), B0L10 (6.18),
  B1L9 (1.59) — branches the Astra caps now exclude — and A1L9 was
  still actively running on GCP at inspection. Work spent outside the
  current universe still burns wall-clock and money, and pollutes
  calibration if pooled with in-universe tasks. Conversely, completed
  L8/L9 rows are biased toward cheaper quadrants (A0/B0 done, A1/B1
  pending), so naive extrapolation from completed rows understates
  remaining L8 cost — a selection effect the sampler must avoid by
  sampling the *remaining* frame, not fitting completed rows.
- **Node accounting needs an audit before nodes are trusted at t=13**:
  active t=13 checkpoints sum to well over 100B nodes across two
  shards with most tasks at low subtask-% (A1L7 alone 53.5B at 98%),
  against a dashboard t=13 budget of 250–550B total. Either t=13 is
  far heavier than budgeted, or `nodes_total` double-counts across
  frontier-resume segments / duplicate shard work, or subtask-% is
  wildly non-linear in nodes (all three may be partly true). Phase 0
  should include a nodes-accounting test: run one spec uninterrupted
  vs in MAX_SEC resume segments and compare Σ nodes and Q parity.
  Until then, core-seconds (shadow ledger) is the only trustworthy
  currency; nodes are a covariate with a warning label.

Implication for characterization count (§3): heavy set per t =
L=4–8 × {B1, A1} plus L=5–8 × {A0} where live/ledger data shows
weight, i.e. still ~10–16 tasks, but chosen from the heatmap/remaining
frame per t — not a fixed L4–7 block carried across t.

Correction (2026-12-20 ~10:40 EST): Astra caps were wired into
`worker.py` at 05:48Z / 00:48 EST that day (commit `f04d000`). The GCP
worker's cumulative elapsed (~10.5h at 10:40 EST) implies it started
before that and has never been restarted since (only `watch_status.py`
was updated/restarted that morning), so its in-memory pending list and
code predate the caps — under the old claimed caps A1 t=12 L9 was
allowed. `worker.py` builds `pending` once at startup and has no
cap-recheck/abandon path for checkpoints admitted under older caps;
`watch_status.py` lists every `split_*.json` as "active" whether or not
it is progressing (A12 d1 L9 was frozen at 8.2% / 267M nodes over
8+ minutes while A13 d1 L7 moved). AWS-E2, started after the caps
landed, shows only in-cap active tasks. Fix: warm-resume restart of
the GCP worker on current code (pending rebuild excludes capped
tasks; archive, don't delete, the capped checkpoint), plus a
startup/refill cap audit and a dashboard flag for capped checkpoints.

## 11. Addendum: granular pending-list rebuilds in worker.py

Current decision points (worker.py, main 1440b2f):

1. **Startup only** (lines 131–207): `done` from local results file +
   S3 `list_done()` once; `pending` built once applying caps
   (`l_cap`: claimed table + Astra exclusions), ceiling>0, degree≤d_max,
   shard bucket. Nothing re-reads caps, results, or S3 done afterwards.
2. **Refill** (`_refill_active`, 283): pops from pending into the active
   window; defers B0 until A1 twin done; S3 `try_claim` (which does
   re-check S3 done/claim at claim time — the only post-startup
   revalidation in the system). No cap/done recheck of the popped key.
3. **Spec dispatch** (`_pick_next_spec`, 314): round-robin over active
   tasks; qcache-hit check; atomic requeue. No check that the task is
   still in-universe, still claimed by us, or not done elsewhere.
4. **Quarantine** (235): task dropped after 3 consecutive errors — the
   only existing "abandon active task" path, and a template for capped
   abandonment.
5. Checkpoint files are never audited against the universe; orphans
   (capped, done-elsewhere, duplicate) persist and `watch_status`
   reports them as active.

Proposed granularity (cheap because pending/active are tens of tasks;
the parent dispatch loop must never block on network):

- **Pure universe function**: extract `universe(caps_version, shard,
  t_range, d_max) -> ordered keys` + `in_universe(key)`; caps tables
  carry a version string logged at startup and in shadow events.
- **Admission gate at refill**: before claiming, recheck
  `in_universe(key)` and `key not in done_local`; S3 claim already
  rechecks done/lease. Cost: O(1) per admission.
- **Periodic reconciliation** (every ~60s in the main loop, cached,
  non-blocking): reload local results file if mtime changed; S3
  `list_done()` (one LIST per minute is negligible); diff against
  pending + active. Pending keys now capped/done-elsewhere are
  dropped with a shadow event; active keys now capped/done-elsewhere
  are abandoned gracefully (below).
- **Dispatch gate**: `_pick_next_spec` skips tasks flagged abandoned;
  in-flight subtasks finish and their outcomes are discarded (or
  checkpointed but never merged) — bounded waste ≤ workers ×
  sub_timeout, vs unbounded capped work today.
- **Graceful abandonment**: archive checkpoint + survivor sidecar to
  `q_search_checkpoint/abandoned/<key>_<reason>_<ts>/` (never delete),
  release S3 claim, remove from active, shadow event
  `task_abandoned{reason: capped|done_elsewhere|duplicate}`.
  B0-twin care: abandoning A1 must also release/re-evaluate its
  pre-claimed B0; abandoning B0 alone is harmless (filter-only).
- **Reload triggers**: caps are code today, so a caps change still
  needs new code on the shard — but with reconciliation, a worker
  restart is no longer the only path if caps move to a versioned
  config file the worker re-reads on mtime change / SIGHUP. Minimum
  viable: reconciliation + admission/dispatch gates (fixes
  done-elsewhere duplicates and orphan reporting even without config
  caps); config-file caps as step 2.
- **Feed honesty**: `watch_status` should classify checkpoints as
  active / capped / done-elsewhere / orphan using the same universe
  function, instead of listing every `split_*.json` as active.

Safety: abandoning a task writes no result row and merges no
survivors, so proof integrity is untouched; the only risk is
abandoning in-universe work due to a caps-config error — mitigated by
archiving checkpoints (resumable), logging caps version, and requiring
the caps config to parse + version-bump before it takes effect.

## 12. Addendum: easier remote control (GCP IAP + AWS SSM)

Problem: Hanna's VM egress resets outbound port 22, and no GCP
credentials were handed over, so all instance-internal work routes
through T3/Drew's WSL. HTTPS egress works (status feeds, AWS API,
`iap.googleapis.com`, `compute.googleapis.com`,
`tunnel.cloudproxy.app` all reachable, checked 2026-12-20). So use
cloud-native tunnels that ride HTTPS/443:

### GCP: IAP TCP forwarding (`gcloud compute ssh --tunnel-through-iap`)

How it works: `gcloud` opens an authenticated HTTPS/WebSocket tunnel
to Google's IAP endpoint; IAP connects to the VM's internal IP:22
from `35.235.240.0/20`. VM needs no external IP. SSH auth still
applies inside the tunnel (existing `google_compute_engine` key in
instance/project metadata, or OS Login).

Setup checklist (Drew/T3, once):
1. Enable IAP API in the project (`iap.googleapis.com`).
2. Firewall: allow ingress tcp:22 from `35.235.240.0/20`, scoped by
   target tag/service account to the pisot shard(s) only:
   `gcloud compute firewall-rules create allow-ssh-ingress-from-iap
   --direction=INGRESS --action=allow --rules=tcp:22
   --source-ranges=35.235.240.0/20 --target-tags=<shard-tag>`
3. Create a dedicated service account for Hanna (not Drew's personal
   login), least privilege: `roles/iap.tunnelResourceAccessor`
   (ideally bound per-instance), plus compute read
   (`compute.instances.get/list`, `compute.projects.get`) so
   `gcloud compute ssh` can resolve the instance. Avoid
   `compute.instanceAdmin.v1` if possible — it can push SSH keys /
   set metadata; test first with the pre-existing metadata key +
   `--ssh-key-file`. Add start/stop permissions only as a separate,
   explicitly-scoped grant if ops need them.
4. Hand over SA key JSON + `google_compute_engine` private key via
   the same outside-repo folder-copy mechanism as the AWS keys;
   Hanna installs mode-600, deletes upload copies, never records
   values in memory/notes.
5. Hanna installs Google Cloud SDK under `~/workspace/tools/`
   (not present on her VM today; 149G free, Python 3.12 — fine),
   activates SA, tests:
   `gcloud compute ssh <instance> --zone=<zone> --tunnel-through-iap
   --ssh-key-file=<key> --command='hostname; uptime'`
   then a no-op worker-status read before any mutating op.
6. Fallbacks if `gcloud compute ssh` wants metadata-write perms:
   `gcloud compute start-iap-tunnel <instance> 22
   --local-host-port=localhost:2222` + plain
   `ssh -p 2222 -i <key>`, or ProxyCommand with `--listen-on-stdin`.
   OS Login (`roles/compute.osLogin`/`osAdminLogin`) is the cleaner
   long-term auth if metadata keys prove awkward with an SA.

Risks/notes: long-lived SA key on Hanna's VM — scope it narrowly,
rotate on redeploy, audit via GCP logs (IAP tunnel access is logged);
IAP is not for bulk transfer (fine for ops; results already move via
S3/GCS). Firewall rule exposes :22 only to Google's IAP range, which
is strictly better than any direct-SSH exposure.

### AWS: SSM Session Manager / Run Command (same trick, other cloud)

AWS shards: attach IAM role with `AmazonSSMManagedInstanceCore`
(SSM agent is preinstalled on Ubuntu AMIs; verify), then Hanna can
`aws ssm start-session` / `send-command` over HTTPS with the existing
`pisot-cli` identity + added `ssm:StartSession/SendCommand` perms
scoped to the shard instances. No inbound ports, no SSH egress
needed, full command audit in CloudTrail/SSM logs. Prefer
`send-command` with an allowlist of ops (restart watch_status,
warm-resume worker, sync results) over interactive sessions for
routine work; interactive session for diagnosis.

### What not to build

A home-grown control channel (shard polls S3/GCS for command objects)
works over HTTPS on both clouds but is a bespoke RCE surface:
signing, replay protection, allowlists, audit — all re-inventing
IAP/SSM worse. Only consider if IAP+SSM both prove impossible.

### Acceptance test

From Hanna's VM, no T3 in the loop: (a) GCP IAP ssh `hostname`,
(b) read worker/watch_status process state, (c) AWS SSM
`send-command` hostname on E2, (d) one real but reversible op
(e.g. restart watch_status on one shard) with feed verification.
Then update ops notes: T3 becomes backup, not bottleneck.

## 13. Addendum: symmetric fleet — no special shards

Goal: any worker, any cloud, spin up/down cleanly; no instance holds
unique state or a privileged role. Verdict: **achievable at the
logical level**; physical/economic asymmetry (price, spot capacity,
CPU speed, quotas) remains and is handled by measurement, not by
special-casing code paths.

### Why shards are special today

- GCP: deterministic `--shard 0/4` hash slice, no S3 access, local
  results/checkpoints authoritative for its slice, manual S3-done
  fold-in on restart, GCS status feed, own budget guard.
- AWS: dynamic S3 work-stealing queue (claims/done), S3 status,
  paired A1/B0 claiming, spot restart logic, per-region budgets.
- Everywhere: authoritative state on the instance root volume —
  `q_search_checkpoint/` (split state, survivor sidecars, qparts,
  qcache), results file, `cost_state.json`. Losing an instance means
  extraction/unwind archaeology (E1/W2, 2026-12-20) instead of just
  lease expiry. Worker pending list built once at startup (§11);
  watchdog lives on Drew's PC with provider-specific restart rules;
  binary built/PGO'd per machine with no pinned identity in results.

### Symmetric design

1. **One canonical shared store** (object storage) for queue +
   ledger + checkpoints + status, reachable from both clouds.
   Options: S3 as canonical (GCP workers get scoped AWS keys — they
   already need queue access; cross-cloud egress is small: claims,
   done rows, checkpoint deltas), or GCS canonical (AWS workers get
   scoped GCP SA), or mirrored buckets with one designated writer
   per object prefix. Pick one canonical; mirroring for reads only.
   Conditional writes exist on both (S3 `IfNoneMatch`/`IfMatch`,
   GCS `ifGenerationMatch`) — the existing lease design ports.
2. **Stateless workers**: bootstrap is identical everywhere — pull
   code at pinned git SHA, build or fetch `enum_q` (record binary
   hash in shadow ledger), join queue, claim tasks. No shard hash,
   no provider branch in worker.py beyond a thin launch adapter
   (instance type, hourly rate, credentials source).
3. **Checkpoint state in the store**, not (only) on disk: on each
   subtask completion (or every N sec / M subtasks), upload split
   state + survivor sidecar delta + qparts manifest under
   `ckpt/<task>/`, conditional on lease ownership. Local disk is a
   cache. Preemption/termination = lease expires (existing 1800s
   TTL), another worker claims and resumes from store checkpoint.
   No unwind, no snapshot extraction, no "never wipe" terror —
   worst case is re-doing ≤ checkpoint-interval work.
   Size check needed: split JSON + surv sidecars for heavy tasks;
   delta/compress, and qcache can be shared via store or treated as
   disposable optimization (B0 twin pairing becomes a scheduling
   hint, not correctness).
4. **Results/shadow/status as store objects**: `done/<key>.json`
   (exists), `shadow/<run_id>/...` events (§4), `status/<worker>.json`
   heartbeats. Dashboard and ETA read the store, not per-provider
   feeds; coverage/denominators computed once, correctly (§1.5).
   Merge/dedupe by key with survivor-conflict check (existing
   `merge_results.py` logic) as a store-side invariant, idempotent
   under at-least-once execution.
5. **Reconciler instead of watchdog-on-PC**: desired state =
   {workers per provider, budget cap, t range, caps version, code
   SHA}; thin provider adapters (GCP IAP/Compute API, AWS SSM/EC2
   API, §12) launch/terminate to match, respecting spot capacity
   and per-provider price. Budget is a fleet budget with per-provider
   burn rates, not four siloed caps with stranded remainders.
   Clean spin-down = stop claiming, checkpoint, exit; or just
   terminate — lease expiry + store checkpoints make it safe.
6. **Heterogeneity by measurement**: on join, worker runs the
   startup bench and registers measured core-sec rate + hourly cost;
   scheduler/ETA use measured $/core-sec per worker. Faster/cheaper
   workers naturally get more claims via work-stealing. Claim
   granularity can later move from task to spec-batch for straggler
   control (§3), same lease machinery.

### What stays asymmetric (and that's fine)

Spot capacity/prices/quotas per provider/region, CPU generation
(c4 vs c7i per-core speed), egress pricing, failure modes. The
reconciler sees these as prices and availability, not as different
kinds of shard. If a provider is down or overpriced, desired-state
shifts workers elsewhere; no work is stranded because no state is
local.

### Migration (no flag day, live search keeps running)

1. Give GCP worker S3-queue access (scoped keys) and drop `--shard`
   hash in favour of the same queue AWS uses; delete the manual
   GCP fold-in SOP. (Also fixes duplicate/capped admission via §11
   reconciliation reading shared done.)
2. Checkpoint upload to store behind a flag; verify resume-from-store
   on a killed test worker; then make local disk cache-only.
3. Unified bootstrap script + pinned SHA + binary hash in shadow
   events; status/shadow/done all in store; dashboard reads store.
4. Reconciler + fleet budget; retire PC watchdog and per-shard caps;
   IAP/SSM (§12) become break-glass, not routine control.
5. Delete provider branches from worker/watch_status; keep adapters
   only in launch/reconcile layer.

Risks: object-store request cost/latency at subtask frequency
(batch checkpoint uploads; measure), cross-cloud credential scope
on workers (least-privilege, per-worker, short-lived where
possible), checkpoint size for survivor-heavy tasks, and
at-least-once duplicate execution (already present today; make
merge idempotence explicit and tested).

## 14. Addendum: has the 120s split timer ever been profiled?

No evidence in repo: `--sub-timeout 120` is a default copied through
every launch script and doc; no sweep, bench, or justification found.
(The atlas text calling it "the tuned compromise" is unsupported —
flagged for correction.) The only related measurement claim is
DESIGN_SUMMARY v0.7: frontier resume "eliminating the >50% CPU loss
from 120s timeout-splits" — i.e. waste at 120s was large pre-resume,
which suggests 120s was not optimal in that regime either, or the
loss was structural at any timeout.

Tradeoff by regime:
- Pre-resume: each split discards up to `sub_timeout` of work;
  smaller timeout = less waste per split + finer load balance, but
  more splits, checkpoint/filter/parent overhead per subtask.
- Post-resume (current): timeout is a segment length
  (`ENUM_Q_MAX_SEC = timeout-10`); if resume is truly zero-waste,
  smaller = more checkpoint/filter/serialization overhead, larger =
  worse tail/straggler behaviour, longer preemption-loss bound, and
  slower progress visibility. Atomic specs escalate ×2 per round to
  16× (1920s at default), interacting with lease TTL 1800s.
- Interacts with initial E2 pre-split (~8 chunks), window size,
  workers, and spec-cost tail — optimum is per-regime, not universal.

Experiment (fold into §5.2/5.3): sweep sub_timeout ∈
{15,30,60,120,240,480} on (a) t=8–10 re-run subsets and (b) sampled
heavy t=11/12 specs, fixed binary/hardware/workers, isolated dirs.
Measure core-sec to complete the fixed spec set, wall, splits,
resumed vs timeout outcomes, checkpoint/filter phase time (shadow
ledger), tail latency. Also verify resume zero-waste directly:
same spec uninterrupted vs segmented, Σ nodes + Q parity + core-sec.
Pick default from data; consider adaptive timeout (scale with
remaining queue / workers idle) if sweep shows tail effects dominate.

Correction (2026-12-20 ~10:52 EST): A12 d1 L8 and B12 d1 L8 are also
Astra-capped (t=12 exclusions: A1/B1 L>=8, A0/B0 L>=9) — earlier text
treating A1/B1 L8 as remaining t=12 work was wrong; remaining t=12
enumeration is A1 L5/L7 plus B0 filter twins. GCP active checkpoints
A12 d1 L8 (95.4%, 992/1040, 2.974B nodes), A12 d1 L9 (8.2%, 53/643,
267M), B12 d1 L8 (5.5%, 38/685, 65M) were bit-identical across feed
checks 10:34–10:52 EST: no progress in ~18 minutes, i.e. orphaned or
starved checkpoints, while A13 d1 L7 on the same shard did move.
All three are ruled out by caps and should be archived/abandoned
per §11, not completed.

## 15. Addendum: dynamic, self-tuning process (Drew, 2026-12-20)

Requirements: parameter sweeps (e.g. split timer) as part of
initialization when sweep cost is low enough; benchmarks fed into
decision-making when benchmark cost is low enough; snappy response
to change (new caps, new algorithm versions from frontier-model
work); never spend compute on ruled-out work.

### Hard invariants (non-negotiable, enforced in code)

1. Versioned universe: caps + code SHA + config version are data in
   the shared store (§13), polled by workers every 30–60s and on
   SIGHUP. Every admission (refill, dispatch, claim) rechecks
   `in_universe` (§11). Tightening caps => capped pending dropped,
   capped active abandoned gracefully (archive checkpoint, release
   claim, shadow event) within one poll interval + in-flight bound
   (≤ workers × segment). Loosening caps => new tasks appear in
   queue without restart.
2. No stale processes: worker reports code SHA/config version in
   heartbeat; reconciler restarts/drains any worker behind current
   version. A worker running yesterday's caps (the GCP A12L8/L9
   incident) becomes impossible to miss and self-correcting.
3. Parity gate: any algorithm/binary change must reproduce Q and
   survivor sets exactly on a canary spec set before it touches
   production claims.

### Adaptive initialization (join sequence)

1. Identify: hardware, code SHA, binary hash, provider price.
2. Micro-bench (~10–30s): enum nodes/sec on fixed specs, filter
   cost per Q at current t, checkpoint write cost. Registers
   $/core-sec for scheduler/ETA (§13.6).
3. Parameter sweep, cost-gated: candidates sub_timeout
   {30,60,120,240}, initial E2 chunks, window/workers ratio.
   Sample specs drawn from the *actual current queue* (stratified
   by bucket, §5.3), run isolated, successive-halving/racing with
   early elimination. Sweep budget rule: run only if estimated
   sweep cost ≤ ~0.5% of predicted remaining fleet core-seconds
   (and ≤ a hard wall cap, e.g. 3–5 min/worker); skip to defaults
   when remaining work is small. Sampled spec results that are
   valid production work may be folded in (idempotent merge, §13)
   so sweep cost is partly recoverable.
4. Publish chosen params + bench + sweep evidence to shadow ledger;
   dashboard shows current params, basis, and when last tuned.

### Continuous tuning (not just init)

- Telemetry loop: shadow events (§4) feed per-bucket multipliers,
  split-waste, filter share, straggler detection. Scheduler adapts:
  claim granularity (task -> spec-batch as queue drains), segment
  timeout (shrink when workers idle / tail phase, grow when queue
  deep), B0 twin pairing, worker allocation across t by measured
  $/core-sec and predicted remaining work.
- Re-sweep triggers: code SHA change, caps change, hardware class
  change, bucket mix shift (new t), or measured efficiency drift
  beyond threshold. Each re-sweep under same cost gate.
- A/B canary for algorithmic improvements: new version gets a
  small % of spec claims, parity-checked, compared on core-sec/spec
  vs incumbent on matched buckets; auto-promote on significant
  speedup, auto-rollback on parity failure or regression. This is
  the pipeline for frontier-model improvements: PR -> bench harness
  -> canary -> fleet rollout, with evidence at each step and no
  manual redeploy archaeology.
- Rolling updates: stateless workers (§13) drain (stop claiming,
  checkpoint, exit) and are replaced at new SHA; valid checkpoints
  resume under new code if enum_version compatible, else specs are
  re-queued explicitly — never silently mixed.

### Decision rules made explicit

- Sweep/bench only when `cost <= min(fraction × predicted remaining
  work, hard cap)`; log the decision either way.
- Promote a parameter/algorithm only on measured improvement with
  parity; keep incumbent otherwise. No "tuned compromise" claims
  without the sweep table behind them (§14).
- Any change that invalidates work (caps, correctness fix) takes
  effect within one poll interval; abandonment is archived and
  auditable, never silent deletion.

## 16. Addendum: any-model orchestration + watchdog on a shard

### Orchestration interface (model-agnostic)

Any of Drew's models — Fable, OpenAI, Muse (Hanna), Antigravity,
and future ones — must be able to
orchestrate the whole system without chat-history archaeology or a
specific PC being awake:

- **State in the store, not in chat**: desired state, caps/config
  version, queue/claims/done, shadow ledger, status heartbeats,
  budget, chosen params — all readable as JSON objects (§13). A
  model cold-starting reads desired-vs-actual and acts; handoff =
  store state + this plan + ops runbook in repo.
- **Small allowlisted ops API/CLI** (same for every model):
  `status`, `set-desired` (workers/budget/t-range/caps version),
  `drain`, `restart-worker`, `abandon-task`, `promote-version`,
  `sweep-params`, each with `--dry-run`, idempotency key, and
  structured JSON output. No raw shell on shards for routine ops;
  IAP/SSM (§12) is break-glass and audited.
- **Per-model identities**: each orchestrator gets its own scoped
  credentials (cloud SA/IAM user + repo access), least privilege,
  revocable independently; every action writes a shadow/audit event
  with actor identity. Spend-increasing or destructive ops above a
  threshold require Drew approval; routine ops within desired-state
  bounds do not.
- **Secrets** in cloud secret manager / scoped credential files,
  never in repo, chat, or model memory. Runbook documents where
  each credential lives and how to rotate, without values.
- **Guardrails in code**: ops API refuses out-of-universe claims,
  budget-cap breaches, and un-parity-checked promotions regardless
  of which model asks (§15 invariants).

### Watchdog on a shard (not Drew's PC)

- Watchdog/reconciler runs as a lightweight role on one of the
  fleet workers (negligible CPU), holding a **leader lease** in the
  shared store (conditional write, heartbeat renewal). If that shard
  dies or is preempted, another worker acquires the lease and takes
  over — watchdog placement is itself symmetric (§13), no special
  shard.
- Duties: desired-vs-actual reconciliation (§13.5), stale-version
  worker drain (§15), lease/claim expiry cleanup, budget guard,
  alerts (ntfy) on valid Pisot / job done / budget / imbalance.
- Self-watchdog paradox: if the entire fleet is down, no shard can
  restart it. Mitigations: provider-native minimum capacity /
  health-check restart for at least one worker per provider in use,
  plus an external dead-man's switch (heartbeat object in store;
  cloud scheduler/alarm or ntfy check alerts Drew if stale > X min).
  Drew's PC becomes an optional observer, never a dependency.
