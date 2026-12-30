<div align="center">

# Negative-Trace Pisot Minimality Search

Future home: pisot-ledger (splits with pisot-spec: problem definitions, and pisot-lab: research results and quick start)

[![tests](https://img.shields.io/github/actions/workflow/status/d-day/pisot-search/tests.yml?branch=main&label=tests)](https://github.com/d-day/pisot-search/actions/workflows/tests.yml)
[![pages](https://img.shields.io/github/actions/workflow/status/d-day/pisot-search/pages/pages-build-deployment?label=pages)](https://github.com/d-day/pisot-search/actions/workflows/pages-build-deployment)
[![dashboard live](https://img.shields.io/website?url=https%3A%2F%2Fd-day.github.io%2Fpisot-search%2Fdashboard.html&label=dashboard&up_message=live)](https://d-day.github.io/pisot-search/dashboard.html)
[![certified rows](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fd-day%2Fpisot-search%2Fmain%2Fdocs%2Fcertified_rows.json&query=%24.certified.length&label=certified%20rows)](docs/certified_rows.json)

Computational and analytic research into **minimal-degree irreducible Pisot polynomials of negative trace** ($-1, -2, -3, \dots$).

## [▶ Take the visual tour](https://d-day.github.io/pisot-search/intro.html)

[![The tour, step 5: AI assistants cut the grid down](docs/assets/intro-tour.png)](https://d-day.github.io/pisot-search/intro.html)

*Seven short interactive steps, no maths needed (~5 min).*

**[Live dashboard](https://d-day.github.io/pisot-search/dashboard.html)** ·
[Goal](#project-goal) ·
[Results](#whats-proven-and-whats-open) ·
[Glossary](#glossary) ·
[Cleared so far](#cleared-by-brute-force) ·
[Quick start](#quick-start)

[![Coverage heatmap on the live dashboard: rows t=8 to t=13 certified, t=14 to t=17 pending](docs/assets/dashboard.png)](https://d-day.github.io/pisot-search/dashboard.html)

</div>

---

## Project goal

Find the smallest irreducible Pisot polynomials of negative trace, and prove nothing smaller exists.

- **Pisot number:** algebraic integer > 1 whose other conjugates lie inside the unit circle.
- **Conjugates:** the other roots of the same minimal polynomial.
- **Trace:** sum of a number and all its conjugates.
- **Monic:** leading coefficient 1.
- **Irreducible:** cannot factor into smaller integer polynomials.
- **Unit:** constant term 1 or −1.

### 1. Near-integer prime recurrence

Starting from McKee–Smyth's degree-16 trace $-1$ polynomial $P_1$, this recurrence builds trace $-k$ Pisot units whose dominant root $\beta_k$ sits just above $k+1$ ($\beta_k - (k+1) \sim (k+1)^{-6}$):

```math
\begin{aligned}
P_{k+1}(z) \;=\;\; & [p_{2k+3}](z)\,[p_{2k+4}](z)\,P_k(z) \\
                  & -\; z\,A_k(z)\,[p_{2k+3} + p_{2k+4}](z)
\end{aligned}
```

| $k$ | Degree |
|:-:|:-:|
| 1 | 16 |
| 2 | 38 |
| 3 | 72 |
| 4 | 122 |
| 5 | 188 |

### 2. Minimal degree and uniqueness

Determine minimal degree $D(k)$ for traces $-1, -2, -3, \dots$.
For **trace −2**, settle whether $D(2) = 38$ and whether $P_2(z)$ is unique at degree 38.

### 3. Cut the computation

Drive down exponential search cost until a counterexample appears or tight obstructions reveal a general proof.

---

## What's proven and what's open

Main results and their exact claim levels:

| # | Claim | Status |
|:-:|:--|:--|
| 1 | $D(1) = 16$ | 🟦 Computer-assisted (draft) |
| 2 | $P_1$ unique at $d = 16$ | 🟦 Unit certificate attached |
| 3 | Prime-product optimum | 🟨 Proof drafts (unrefereed) |
| 4 | Counts 1, 1, 3 | 🟨 Draft + verification |
| 5 | Full $L = 1$ uniqueness | 🟨 Draft + sieve |
| 6 | Centered-conjugate & Blaschke | 🟨 Analytic proof draft |
| 7 | Degree lower bound | 🟨 Analytic proof draft |
| 8 | Trace −2 global minimality | ⬜ **Open conjecture** |

### 1. $D(1) = 16$

No negative-trace Pisot number has degree $\le 15$ (all negative traces, units and non-units; replicated by two codebases and three exact checks).
Read: [`pisot-minimum.pdf`](docs/trace-minus-1-proof/pisot-minimum.pdf).

### 2. Uniqueness of $P_1$ at $d = 16$ (trace −1)

290 unconditional unit tasks; 804/805 empty, uniquely recovering $P_1$.
Non-units ($|c_0| \ge 2$) at $d = 16$ are separate.
Read: [`trace1_d16_certificate.json`](certificates/trace1_d16_certificate.json).

### 3. Exact prime-product optimum

Within $P^* - P = z(z-1) \prod_{p \in S} [p]$ (where $[p] = (z^p - 1)/(z - 1)$), a solution exists iff $r + \sum 1/p > 2k+3$:

```math
d_k^{\text{prime}} \;=\; 3 + \sum_{j=1}^{r_*} (p_j - 1)
```

- Matches $r_* = 2k+2$ for $1 \le k \le 28$.
- Disproves naive $r = 2k+2$ for all $k \ge 29$ (at $k = 29$: $d_{29}^{\text{prime}} = 7{,}362$ vs $7{,}642$).
- Read: [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §1–2, [`Pisot-prime-family-proof.md`](docs/Pisot-prime-family-proof.md), [`verdict.md`](muse-resume/handoff_verify/herglotz/verdict.md).

### 4. Minimizer counts at traces −1, −2, −3

Prime-product minimizer counts are **1** ($k=1$), **1** ($k=2$), and **3** ($k=3$), exhibiting two new irreducible $d = 72$ trace $-3$ Pisot units: $U_1$ and $U_2$.
Read: [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §2.

### 5. Full $L = 1$ uniqueness

Extends uniqueness to **all monic ($L = 1$) unit denominators** ([`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) §3, `cyclo2.py`):

| Degree | Exists |
|:--|:--|
| $d \le 16$ | uniquely $P_1$ |
| $d \le 38$ | uniquely **$P_2$** |
| $d \le 72$ | $P_3$, $U_1$, $U_2$ |

### 6. Centered-conjugate expansion and Schwarz–Pick Blaschke bound

For the centered conjugate $\alpha$ (real root near $1/k$) and Blaschke size $C$ at $1/\beta$ ([`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) §1; origin: [`ASTRA_ROUND2_BRIEF.md`](docs/ASTRA_ROUND2_BRIEF.md)):

```math
\alpha \;=\; k^{-1} - k^{-8} + O(k^{-12})
```

```math
C \;\le\; \frac{L}{\,L + (\beta-1)^2\,(1-\beta^{-2})\,}
```

### 7. Degree lower bound

Holds for **all** Pisot numbers, units and non-units ([`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §3):

```math
d \;>\; \frac{(k+\beta-\beta^{-1})^2}{2\log\beta} \;>\; \frac{k^2}{2\log(k+1)}
```

For $k = 2$, $d \le 37$: immediately proves $\beta < 12$ and $|P(0)| \le 11$.

### 8. Open conjecture

$D(k) = d_k^{\text{prime}}$ for $k \ge 2$, with uniqueness at trace −2.

> Global minimality over *all* Pisot polynomials ($L \ge 2$ and non-units) remains open for every $k \ge 2$.

---

## Breakthroughs by model

Each AI contributor added specific mathematical or engineering advances.

- **MUSE:** half-dimension $Q(y)$ pipeline; certified $L$-cap LP (`subagent1_cap_lp.py`); mod-2 and $\mathbb{Z}[\omega]$ integrality kills; exact ZZ filter; Herglotz family (`verdict.md`); `v0.6.2`/`v0.6.3` `O(1)` interval tightening (`EW`, `AU`, `ph2`, `ph4`), `tp_pen` memoization, $\Phi_3$ multi-site CK forcing `Q(1)=0`. Killed $L = 1$ ($d = 37$); disproved naive $r = 2k+2$ for $k \ge 29$; ~10% less wall-clock overhead; forced `Q(1)=0` on 16–22% of surviving `B1` depth-1 slices.
- **Fable** ([`FABLE_OPTIMIZATION_RESULTS.md`](docs/FABLE_OPTIMIZATION_RESULTS.md)): `enum_q` **v0.4** (~45× fewer nodes at $t=10$) and **v0.5** (affine tail penalty, Toeplitz/Verblunsky bounds, Cohn–Kumar Energy-LP majorants, leaf factored AM-GM, $O(1)$ Cauchy–Schwarz tail penalty). `v0.5` cut nodes 2.1×–3.2× (`B10 d1 L4`: `112.2M` → `40.1M`), wall clock 2.0×–2.2×, growth per $t$ ~39× → ~10×; trace −1 parity 804/804.
- **GPT-6.3-Astra** ([`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md), [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md), [`ASTRA-tree.md`](docs/ASTRA-tree.md), [`ASTRA-early.md`](docs/ASTRA-early.md), [`ASTRA-branches.md`](docs/ASTRA-branches.md)): exact prime-product criterion; full $L=1$ uniqueness (1, 1, 3); degree bound $d > k^2/(2\log(k+1))$; centered-conjugate Blaschke theorem; exact residue-moment Stage-1 verifier (all 5,086 trace −2 survivors excluded in 9.3 s); `B1` endpoint parity, `u=2..4` QR cut, endpoint-dual (`v0.6.1`: 4.3×–6.4× fewer nodes, 3.8×–5.5× faster on top of `v0.5`); 48 exact rational whole-branch $L$-caps ($t = 12\text{–}17$, removing 78/263 tasks, 25/75 $(t, L)$ pairs).
- **Gemini:** `v0.4.1` SIMD/cache speedup (1.34×); `v0.5` Fourier-minorant mass-moment prefix prune; `v0.6`–`v0.6.3` C integrations; 128-vCPU multi-cloud orchestration (GCP + 3-region AWS Spot); lock-free S3 queue (`cluster/s3_queue.py`); budget guards; live dual-cloud dashboard with inline certification. Cleared $t=11$ for `$0.62`.

---

## Glossary

We combine $P$ with its reversal $P^*$, fold with $y = z + 1/z + 2$ to get $Q(y)$ with positive real roots, enumerate $Q$, and check whether any genuine $P$ lifts back.

- **$d$:** degree of $P$ (trace −2 search covers $d \le 37$).
- **$t$:** degree of $Q$ (about $d/2$; one dashboard row per $t$).
- **Case A / B:** Case A has a forced root at $z = 1$ ($d = 2t + \delta + 3$); Case B does not ($d = 2t + \delta + 2$).
- **$\delta$:** 0 or 1 (forced root at $z = -1$).
- **$L$:** leading coefficient of $Q$ (above certified $L$-caps, excluded outright as ✕).
- **Ceiling:** bound on $Q$'s other coefficients.
- **Cell (task):** one `(case, t, δ, L)` unit, e.g. **A13 δ1 L2** ($d=30$, roots at $1$ and $-1$, $L=2$).
- **Quadrant:** one $(t, L)$ square split into `Aδ0`, `Aδ1`, `Bδ0`, `Bδ1`.
- **Survivor:** candidate $Q$ passing AM-GM and parity filters.
- **Certified row:** a $t$ where every cell is done and every survivor is **EMPTY** (`docs/certified_rows.json`, built by `cluster/certify_rows.py`; see [`certificates/`](certificates/README.md)).

Survivor outcomes:

| Result | Meaning |
|:--|:--|
| 🟩 **EMPTY** | No valid $P$ exists |
| 🟥 **FOUND** | Valid Pisot (none found) |
| 🟨 **Undecided** | `BUDGET_EXCEEDED`; not ruled out |

---

## Cleared by brute force

Computer-checked ranges for traces −1 and −2.

### Trace −1

First case, up to degree 16:

- **$d \le 15$, all traces $\le -1$, units and non-units:** 100% cleared, 0 Pisot polynomials ([proof](docs/trace-minus-1-proof/README.md)).
- **$d \le 16$, units $|c_0| = 1$, unconditional $L \ge 1$:** 290/290 tasks cleared; 804/805 AM-GM simplices empty; uniquely recovers $P_1(z)$ ([certificate](certificates/trace1_d16_certificate.json)).

### Trace −2

Units ($|c_0| = 1$), `caps_mode=certified`, exploration-grade `double` `enum_q`.
$L = 1$ at $d = 37$ is **complete** by $\mathbb{Z}[\omega]$ + LP (0 survivors, **0** valid Pisot).

| $t$ | $d$ | Tasks |
|:--|:--|:--|
| 2 – 8 | 6 – 20 | 161 / 161 |
| 9 | 20 – 22 | 26 / 26 |
| 10 | 22 – 24 | 33 / 33 |
| 11 | 24 – 26 | 34 / 34 |
| 12 | 26 – 28 | 26 / 26 |
| 13 | 28 – 30 | 28 / 28 |

Survivor counts (all excluded, 0 valid Pisot): `t=2–8`: 0; `t=9`: 29; `t=10`: 220 (replicated in PR #2); `t=11`: 4,837 (GCP Spot `$0.62`); `t=12`: 51,471 (22 by recheck, certified); `t=13`: 454,298 (1,140 by recheck, certified).

### Scope notes

Closed: `308 / 308` cells and **`510,855 / 510,855` survivors excluded** (all unit degrees $d \le 29$, plus `A13 d1` at $d = 30$), certified by `cluster/certify_rows.py` ([`certified_rows.json`](docs/certified_rows.json)).

- **Still open for $t = 12\text{–}13$:** survivor decider unreviewed (item 9, [`FABLE_REVIEW.md`](docs/FABLE_REVIEW.md)); energy-LP bounds unreviewed (item 6, [`FABLE_REVIEW.md`](docs/FABLE_REVIEW.md)); four Φ₃-forced slices need reruns with the corrected constant (`B13 d1 L7`, `B13 d1 L8`; [`A7_rerun_cells.md`](docs/reviews/A7_rerun_cells.md)).
- **Separate / conditional:** non-units ($|c_0| \ge 2$) are on `branch_b.py`; $L$-caps are conditional on `analysis/subagent1_cap_lp.py`.
- **Pipeline:** Phase 1 (`q_search.py`, `enum_q.c`, `q_search_results.jsonl`) → Phase 2 (`pisot_solver.py`, Astra exact verifier, LLL fallback).

---

## Test runs and staged verification

Test runs share the same nodes and code, appear on the live dashboard, and **never count toward the proof** ([`TEST_RUNS.md`](docs/TEST_RUNS.md)): verification (saved survivors straight to checker), smoke tests, benchmarks, and power-on self-tests.

Verification stages: (1) short walk, (2) LLL (lattice short-vector reduction), (3) long search.
Below: all 1,167 survivors of $t = 11\text{–}13$ checked on one 32-core node in <5 min (8× speed; 0 valid Pisot).

![A verification test run on the live dashboard](docs/assets/checker-run.gif)

---

## The search landscape

Predicted trace −2 unit enumeration work on an exaggerated log scale.
The ridge at $L = 4\text{–}7$ dominates remaining compute; $t = 8\text{–}11$ is cleared; high $L$ is excluded by certified $L$-caps (✕).

![Coverage heatmap in 3D](docs/assets/coverage-heatmap-3d.svg)

---

## Quick start

Build `enum_q` and run the fast local checks:

```bash
# Build enum_q (v0.5) and run self-tests
bash cluster/build_linux.sh

# Run Astra's exact residue-moment verifier on its pinned 250-row snapshot (~4.5s)
python3 analysis/astra/verify.py

# Run trace -1 parity benchmark (420/420 exact parity)
cd muse-resume/pipeline && python3 bench_trace1.py
```

## Documentation

Entry points for research, operations, and checks (git tag `archive-2026-12` holds removed code and old handoffs).

### Research

Proofs, research notes, and briefs:

- [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md), [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md), [`ASTRA-branches.md`](docs/ASTRA-branches.md), [`ASTRA-early.md`](docs/ASTRA-early.md), [`ASTRA-tree.md`](docs/ASTRA-tree.md) — Astra notes
- [`ASTRA_ROUND2_BRIEF.md`](docs/ASTRA_ROUND2_BRIEF.md) — brief for round 2
- [`Pisot-family-conjecture.md`](docs/Pisot-family-conjecture.md), [`Pisot-prime-family-proof.md`](docs/Pisot-prime-family-proof.md) — conjecture and prime-family proof
- [`trace-minus-1-proof/`](docs/trace-minus-1-proof/README.md) — trace −1 proof
- [`PLASTIC_SEED_AND_UPWARD_DESCENT.md`](docs/PLASTIC_SEED_AND_UPWARD_DESCENT.md) — plastic seed and upward descent
- [`FABLE_OPTIMIZATION_RESULTS.md`](docs/FABLE_OPTIMIZATION_RESULTS.md) — optimization results

### Review, operations and checks

Guides for operating, checking, and reviewing the search:

- [`RESEARCH_QUICKSTART.md`](docs/RESEARCH_QUICKSTART.md) — codebase map and job recipes
- [`CUTS_AUDIT.md`](docs/CUTS_AUDIT.md), [`CUTS_AND_EXCLUSIONS.md`](docs/CUTS_AND_EXCLUSIONS.md), [`EXCLUSION_LIBRARY.md`](docs/EXCLUSION_LIBRARY.md) — cuts and exclusions
- [`FABLE_REVIEW.md`](docs/FABLE_REVIEW.md) — claims awaiting review
- [`CONTROL_SUMMARY.md`](docs/CONTROL_SUMMARY.md) — operating procedures
- [`JOBS.md`](docs/JOBS.md) — shared job list
- [`MODEL_ROUTING.md`](docs/MODEL_ROUTING.md) — model routing
- [`ORACLE.md`](docs/ORACLE.md), [`ORCHESTRATOR.md`](docs/ORCHESTRATOR.md) — Oracle Cloud and watchdog
- [`TEST_RUNS.md`](docs/TEST_RUNS.md), [`SMOKE_TESTS.md`](docs/SMOKE_TESTS.md) — test runs and smoke tests
- [`NOTIFICATIONS.md`](docs/NOTIFICATIONS.md) — notifications
- [`SURVIVOR_BUDGETS.md`](docs/SURVIVOR_BUDGETS.md) — survivor budgets
- [`DEV_ENVIRONMENT.md`](docs/DEV_ENVIRONMENT.md) — environment traps
- [`certificates/`](certificates/README.md), [`checks/`](checks/README.md), [`AGENTS.md`](AGENTS.md) — certificates, checks, and agent rules
