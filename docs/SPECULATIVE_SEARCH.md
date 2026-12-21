# Speculative search mode

*Draft design, 2026-12-20. Companion code: `analysis/speculative_manifest.py`
(manifest validator + survivor-parity checker, stdlib only) and
`analysis/speculative_example_manifest.json`. This document changes no worker
behaviour; it defines the contract a speculative run must satisfy before any
of its numbers are quoted.*

## Why a second mode

Everything the fleet has run so far is **proof / exclusion mode**: a completed
task in `muse-resume/pipeline/q_search_results.jsonl` is a claim that a cell
`(case, t, delta, L)` contains no Pisot polynomial (modulo the caps and the
undecided `BUDGET_EXCEEDED` survivors, which are never counted as ruled out).
That mode rightly demands that every prune be verified before it runs. The
cost is that a promising but unverified cut cannot be benchmarked on the real
search spaces at all: the only way to measure it is to first prove it.

**Speculative (shadow / benchmark) mode** removes that bottleneck without
weakening the proof. A speculative run may use any algorithm, cut, or
heuristic — verified or not — on a mixture of

- **old spaces**: cells already exhausted in proof mode (e.g. t = 11, t = 12,
  completed t = 13 tasks), where the proof ledger is ground truth; and
- **new spaces**: unexplored cells (e.g. t = 17), where the run is a
  spotlight, not an exclusion.

It measures time, nodes, and candidates removed. Its results **never** count
as exclusion. The asymmetry is the point:

- A candidate Pisot polynomial *found* in speculative mode, once
  exact-verified independently, is a real find and can falsify minimality.
- Finding *nothing* in speculative mode proves nothing. Only proof mode
  closes cells.

## Terminology

| Term | Meaning |
|---|---|
| Proof / exclusion mode | The existing fleet operation. Writes the results ledger; completed cells are exclusion claims. |
| Speculative mode | Benchmark/exploration operation under this contract. Writes only speculative outputs; makes no exclusion claim. |
| Shadow run | One speculative run of one algorithm version over a declared space. |
| Trust tier | How much a cut is believed: `unverified`, `parity-tested`, or `proof-grade` (below). |
| Promotion | Moving a cut from speculative use into proof mode. Gated, explicit, human-decided. |

## Trust tiers for cuts

1. **`unverified`** — derivation/code not yet independently checked, or
   checked but resting on premises not yet proved for the production case
   definitions. May run only in speculative mode.
2. **`parity-tested`** — survivor-set parity (below) holds on identical old
   shards, and positive controls are retained. Still speculative-only: parity
   on spaces with no known Pisot is evidence against over-pruning, not proof
   of it, because there is no true positive there to lose.
3. **`proof-grade`** — premises proved or cited precisely for the exact case
   definitions, implementation reviewed (rounding directions, scope guards,
   fail-safe retain on error/timeout), parity and positive controls passing.
   Eligible for promotion; not promoted until a human decides.

## Hard invariants

These are not conventions; `analysis/speculative_manifest.py validate`
enforces the checkable ones, and a run that violates any of them is not a
speculative run under this contract — its numbers must not be quoted.

1. **Never write the proof ledger.** Speculative output must not append to,
   rewrite, or merge into `q_search_results.jsonl` (or any
   `q_search_results_tr*.jsonl`), and must not hand-edit it either
   (`AGENTS.md` already forbids hand-editing; merge tools are proof-mode
   only).
2. **Never close a cell.** A speculative run must not mark tasks done, claim
   or release S3-queue leases, write `done/` or `claims/` objects, or feed
   dashboard coverage (`coverage_cells`) / status feeds as if work were
   completed. The dashboard must be able to tell speculative activity apart
   from proof progress, or not see it at all.
3. **Separate namespace.** All outputs live under a path containing a
   `speculative` component, e.g.
   `speculative/<run_id>/results.jsonl`,
   `speculative/<run_id>/shadow_ledger.jsonl`,
   `speculative/<run_id>/manifest.json`, with checkpoints under
   `speculative/<run_id>/ckpt/`. Never the live `q_search_checkpoint/`.
   This mirrors the existing isolated-run guard: `worker.py --ckpt-dir`
   already refuses the live checkpoint dir, refuses the live results file,
   and refuses `--s3-queue`; a speculative worker run must use that
   isolation (or stronger), never less.
4. **Every record stamped.** The run manifest (schema below) records
   `mode: "speculative"`, algorithm name/version, git SHA (and dirty flag),
   full config/env that affects the search, space specification, and trust
   tier. Any per-task or per-event records the run emits must carry the same
   `run_id`; shadow-ledger events already carry `run_id`, `git_sha`, and
   `enum_q_sha256` in `run_start`, and a speculative run's shadow ledger
   lives in its speculative namespace, not beside the proof ledger.
5. **Finds are exact-verified before reporting.** Any candidate Pisot
   polynomial surfaced by a speculative run is verified independently of the
   speculative algorithm (exact root isolation / the existing exact filter
   path) before it is reported as a find. Until then it is an unverified
   candidate. A non-find is reported as exactly that: nothing found, nothing
   excluded.
6. **Fail-safe direction.** Errors, timeouts, assertions, and out-of-scope
   inputs in a speculative cut must *retain* candidates, never prune. A cut
   that cannot fail safe may still be benchmarked, but its candidate-removal
   numbers must be labelled as coming from a non-fail-safe implementation.
7. **No silent promotion.** Numbers from speculative runs (cut %, nodes,
   ETA) must be quoted with mode and trust tier attached, e.g.
   "98.86% sample cut, speculative, unverified". A speculative result never
   becomes a proof input by being copied; promotion is the gate below.
8. **Quarantined clusters.** Speculative runs do not share live proof
   clusters — no co-resident speculative processes on a proof node, no
   speculative tasks in a proof queue. Mode is a **per-cluster lifecycle
   property**: a cluster is provisioned in exactly one mode (proof or
   speculative) for its whole life, and changing mode means teardown and
   re-provision, never a flag flip on a running cluster. See
   "Cluster lifecycle" below.

## Cluster lifecycle: mode is per-cluster, speculative is disposable

The operating model this contract assumes — and, where it does not yet hold,
requires building toward — is that clusters come up and down fast enough
that killing/draining an existing search and bringing up a new one in the
other mode is not a big deal. Quarantine is what makes speculative mode
safe to run aggressively; fast lifecycle is what makes quarantine cheap.

- **One mode per cluster, for its whole life.** The mode is chosen at
  provision time, recorded in the cluster's config/manifest, and stamped on
  every record it emits. A proof cluster never runs speculative work; a
  speculative cluster never writes proof outputs (invariants 1–3 are then
  enforced by construction, not just by path discipline). There is no
  in-place mode switch: to change mode, drain/tear down and re-provision.
- **Speculative clusters are ephemeral.** They are provisioned for a
  declared shadow run (algorithm + space + budget), and torn down when it
  finishes, fails, or is killed. Killing a speculative cluster loses
  nothing proof-relevant: no proof checkpoints, no leases, no ledger rows
  exist on it. The only loss is the speculative run's own partial metrics,
  which is acceptable by design and must never be a reason to keep one
  alive "just in case".
- **Fast provision → run → drain/teardown is a design requirement.**
  Speculative mode must not depend on long-lived, hand-tended nodes. The
  target flow is: provision with mode + algorithm + space + budget cap in
  one step, run, collect manifest + metrics + any finds, teardown. If
  bringing a cluster up is slow or manual, that is a lifecycle bug to fix,
  not a reason to co-reside speculative work on proof clusters.
- **What "drain" means differs by mode.**
  - *Proof mode:* drain preserves everything — in-flight subtasks
    checkpoint, leases release cleanly, results sync/merge, checkpoints are
    never wiped without explicit instruction (existing SOPs in
    `docs/CONTROL_SUMMARY.md`).
  - *Speculative mode:* drain preserves only the run record — manifest,
    metrics, survivor/parity outputs, and any candidate finds are copied
    out (or already live in the speculative namespace), then the cluster,
    its checkpoints, and its scratch state are discarded. Speculative
    checkpoints exist only to resume the same shadow run cheaply; they are
    never restored into a proof cluster and never merged anywhere.
- **Budget caps still apply, per service — as a total-spend limit only.**
  Speculative spend counts toward the same per-service cap as proof spend
  (Google, Amazon, Oracle when it exists, Local notional), because the
  cap's only purpose is to not spend more money than allocated. There is
  **no speculative sub-cap, no mode allocation, and no speculative
  fraction limit**: how total search cost splits between modes/purposes is
  not something the accounting needs to enforce or optimise. Labelling
  speculative spend as speculative is fine for visibility, but it is
  visibility only. A speculative cluster still declares an explicit budget
  at provision time and stops at it — that is simply how a run avoids
  blowing the service's total cap, not an allocation of the cap between
  modes.
- **Local node:** the same rule applies in miniature — a local speculative
  run uses its own speculative namespace and notional budget, and does not
  share checkpoint/results state with a local proof run.

## Benchmark protocol

### Old spaces: differential / parity benchmarking

Purpose: measure speed and detect over-pruning against ground truth.

- Pick completed proof-mode tasks (identical `(case, t, delta, L)` cells).
- Run baseline (cut off) and candidate (cut on) on identical shards, same
  binary/config except the cut, isolated checkpoint/results paths.
- Compare **survivor-set parity**: for each task, the multiset of survivor
  `Q` vectors must be identical (canonical sorted form, md5 reported).
  `analysis/speculative_manifest.py parity BASELINE.jsonl CANDIDATE.jsonl`
  does this comparison and exits nonzero on any difference, including
  missing/extra tasks. Duplicates count: a change in duplicate multiplicity
  is a parity failure to investigate, not noise to dedupe away.
- Record nodes (total and, where available, by level/depth), wall time,
  candidates/prefixes in and out, cut %, and cost. A cut % without the
  node/wall numbers is not a benchmark result.
- Parity failure on any old-space task blocks promotion and must be
  explained before the cut's new-space numbers are quoted.

### New spaces: exploration / spotlight

Purpose: learn where retained candidates concentrate and what the cut costs,
in spaces proof mode cannot yet reach.

- Declare the space and sampling method exactly (cells, depth, seed, how
  prefixes were drawn, what the reference enumerator omits). Sampled cut
  rates must not be presented as whole-cell or whole-t rates.
- Record retained-region density (retained prefixes by cell/depth),
  cut rate, cost per prefix/node, undecided/fallback rate (e.g. intervals
  too wide to decide), and any candidate finds (invariant 5).
- Weight by subtree size where possible: a rejected prefix with no
  descendants under the full worker saves nothing, and equal-weight-per-cell
  pooling can flatter the headline number when weak cells dominate cost.
  Report per-cell numbers alongside any pooled figure.
- State plainly that the run excludes nothing, however large the cut.

### Positive controls

Parity on old spaces cannot detect a cut that would remove a true Pisot,
because those spaces contain none. Every cut benchmarked for eventual
promotion must therefore also retain, at every depth the cut acts:

- the degree-16 trace −1 Pisot polynomial's prefixes (in the generalised
  form of the cut, if the cut is trace-specific), and
- the degree-38 trace −2 candidate's prefixes.

A cut that prunes a positive-control prefix is wrong, full stop, whatever
its parity numbers say.

## Run manifest

One JSON manifest per shadow run, validated before the run's numbers are
quoted:

```sh
python3 analysis/speculative_manifest.py validate speculative/<run_id>/manifest.json
```

Required content (see `analysis/speculative_example_manifest.json` for a
filled example):

- `schema_version`, `mode` (must be `"speculative"`), `run_id`
- `algorithm`: `name`, `version`, `git_sha`, `git_dirty`, `trust_tier`,
  `config` (every flag/env var that affects the search), `fail_safe`
- `space`: `kind` (`old`, `new`, or `mixed`), `trace_k`, and the cells or
  sampling specification actually run
- `outputs`: `dir`, `results_path`, `shadow_ledger_path`, `ckpt_dir`
  (all inside the speculative namespace)
- `cluster`: `mode` (must be `"speculative"` — the cluster was provisioned
  speculative for its whole life), `service` (`google`, `amazon`,
  `oracle`, or `local`), `budget_usd` (explicit run budget; counts toward
  that service's total cap — there is no speculative sub-cap or mode
  allocation), `lifecycle` (`ephemeral`), and
  `proof_cluster_shared` (must be `false`)
- `metrics`: nodes, wall seconds, candidates in/out, cut % (checked for
  arithmetic consistency), cost where applicable
- `parity`: for old/mixed spaces, baseline/candidate survivor md5s and
  result; `null` only for pure new-space runs
- `positive_controls`: retained or not, per control; required before any
  promotion discussion
- `finds`: candidate finds with exact-verification status; a find may be
  reported only with `exact_verified: true`
- `notes`: scope limits, what the reference omitted, known caveats

## Promotion gate (speculative → proof)

A cut enters proof mode only when **all** of the following hold, recorded in
the promoting PR:

1. Survivor-set parity byte-identical on identical old shards that complete
   and emit survivors, across the cases/L range the cut will act on.
2. Positive controls retained at every acting depth.
3. Premises proved or cited precisely for the production case definitions
   (including scope guards: mode/L/t ranges, shared/fixed-factor bypasses,
   non-unit branches), and implementation reviewed for rounding direction
   and fail-safe retain.
4. Measured node/wall benefit on production-like prefixes, not only a
   sample cut %.
5. Explicit human decision to promote, with the cut env-gated/default-off
   first where the code structure allows it.

Until then the cut stays speculative, however good its numbers look.

## Worked example: Astra t = 17 joint test

First intended tenant: the joint `(x = -Q(0), y = Q(1))` integer-projection
test from the Astra t = 17 bundle (depth-11 sample cut 98.86% over 23,200
sampled prefixes; early three-coefficient lookup 72.63% against a floating
reference). Evaluated 2026-12-20: derivation and rounding check out
conditional on imported premises (pole representation/mass formula, B0
even-`x`, B1 parity mass floor, `x`/`y` bounds, claimed-cap coverage);
bundle numbers reproduce exactly; C patch uncompiled and t = 17-hardcoded.
Trust tier today: **`unverified`** (premises not yet tied to production case
definitions). Nothing from the bundle — in particular not its generated
header or patch — is imported by this PR.

Under this contract, benchmarking it would look like:

- **Old-space parity:** generalise the test to t = 12/13 (the method is
  t-generic; constants, L caps, and kernel orders are not), run identical
  completed shards cut-off vs cut-on in isolated speculative directories,
  require survivor `Q` parity per task, and record nodes-by-level + wall.
  This also measures the per-prefix cost question the sample cannot answer:
  the Python reference is exact big-integer work, so a production version
  would need to reuse the existing tail QR with certified outward bounds or
  exact fallback.
- **Positive controls:** degree-38 candidate prefixes retained at each
  acting depth (and degree-16 under the trace −1 generalisation).
- **New-space spotlight:** t = 17 retained-prefix density by cell (B1
  L = 2–3 retained ~7.3% in sample vs ~0.45% for B0/A0 — per-cell reporting
  matters), cost per prefix, undecided rate. Even a genuine 98% cut at
  depth 11 does not make t = 17 exhaustible; the spotlight value is
  concentrating any future hunt and pricing the remaining tree, not closing
  it.

## How Drew hands over a new algorithm

1. Land or point at the algorithm code (branch/PR/bundle) with its scope:
   cases, t/L ranges, branches it does *not* cover.
2. Declare trust tier honestly; `unverified` is a fine starting point and
   needs no apology or pre-verification.
3. Write the manifest (copy the example), validate it, provision a
   disposable speculative cluster (or local speculative namespace) with an
   explicit budget (counting toward that service's total cap), run
   old-space parity and/or new-space spotlight there, fill in metrics,
   then drain the run record out and tear the cluster down.
4. Quote results with mode + tier. Promotion, if ever, goes through the
   gate above as its own PR.

## Implemented vs deferred

Implemented in this PR: this contract, the manifest validator, the
survivor-parity checker, an example manifest, and tests. No worker, ledger,
dashboard, or cluster behaviour changes; proof mode is byte-identical
because no proof-path code is touched.

Deferred (separate PRs, only if wanted): provision-time mode selection in
the node agent / `cluster/ops/` (mode fixed for the cluster's life,
speculative clusters ephemeral with budget stop and record-only drain);
a `--mode speculative` worker flag that forces isolated paths and stamps
shadow-ledger `run_start` with mode/algorithm/tier; dashboard rendering of
speculative runs/clusters as a visually distinct, non-coverage series with
speculative spend labelled for visibility (no sub-cap/allocation
accounting); automatic manifest generation from shadow-ledger events.
