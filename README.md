<div align="center">

# Negative-Trace Pisot Minimality Search

[![tests](https://img.shields.io/github/actions/workflow/status/d-day/pisot-search/tests.yml?branch=main&label=tests)](https://github.com/d-day/pisot-search/actions/workflows/tests.yml)
[![pages](https://img.shields.io/github/actions/workflow/status/d-day/pisot-search/pages/pages-build-deployment?label=pages)](https://github.com/d-day/pisot-search/actions/workflows/pages-build-deployment)
[![dashboard live](https://img.shields.io/website?url=https%3A%2F%2Fd-day.github.io%2Fpisot-search%2Fdashboard.html&label=dashboard&up_message=live)](https://d-day.github.io/pisot-search/dashboard.html)
[![certified rows](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fd-day%2Fpisot-search%2Fmain%2Fdocs%2Fcertified_rows.json&query=%24.certified.length&label=certified%20rows)](docs/certified_rows.json)

Computational and analytic research into<br>
**minimal-degree irreducible Pisot polynomials of negative trace** ($-1, -2, -3, \dots$).

**[Live dashboard](https://d-day.github.io/pisot-search/dashboard.html)** ·
[Goal](#project-goal) ·
[Results](#whats-proven-and-whats-open) ·
[Glossary](#glossary) ·
[Cleared so far](#cleared-by-brute-force) ·
[Quick start](#quick-start)

[![Coverage heatmap on the live dashboard: rows t=8 to t=13 certified, t=14 to t=17 pending](docs/assets/dashboard.png)](https://d-day.github.io/pisot-search/dashboard.html)

*Where the proof stands: the dashboard's coverage heatmap.*

</div>

---

## Project goal

A **Pisot number** is an algebraic integer above 1 whose other conjugates all lie inside the unit circle.
The **trace** is the sum of all the conjugates.

### 1. Explore the near-integer prime recurrence

Start from McKee–Smyth's degree-16 trace $-1$ polynomial $P_1$ and apply

```math
\begin{aligned}
P_{k+1}(z) \;=\;\; & [p_{2k+3}](z)\,[p_{2k+4}](z)\,P_k(z) \\
                  & -\; z\,A_k(z)\,[p_{2k+3} + p_{2k+4}](z)
\end{aligned}
```

This produces trace $-k$ Pisot units.
Their dominant root $\beta_k$ sits **just above the integer $k+1$**:

```math
\beta_k - (k+1) \;\sim\; (k+1)^{-6}
```

The degrees run $16,\ 38,\ 72,\ 122,\ 188,\ \dots$

### 2. Find minimal polynomials and check uniqueness

- Determine the minimal degree $D(k)$ for traces $-1, -2, -3, \dots$
- For **trace −2**, settle whether $D(2) = 38$.
- Settle **whether $P_2(z)$ is unique** at degree 38.

### 3. Cut the computation until the structure is clear

Drive down the exponential cost of enumerating and verifying candidates.
Stop when a counterexample appears, or the tight obstructions reveal a general proof.

---

## What's proven and what's open

| # | Claim | Status |
|:-:|:--|:--|
| 1 | $D(1) = 16$ | 🟦 Computer-assisted proof (draft, unrefereed) |
| 2 | $P_1$ is unique at $d = 16$ (trace −1) | 🟦 Unit certificate attached |
| 3 | Existence and exact prime-product optimum | 🟨 Proof drafts (unrefereed) |
| 4 | Prime-product minimizer counts 1, 1, 3 | 🟨 Proof draft + exact verification |
| 5 | Full $L = 1$ uniqueness ($k = 1,2,3$) | 🟨 Proof draft + exact sieve |
| 6 | Centered-conjugate expansion and Blaschke bound | 🟨 Analytic proof draft |
| 7 | Degree lower bound for all Pisot numbers | 🟨 Analytic proof draft |
| 8 | Global minimality and trace −2 uniqueness | ⬜ **Open conjecture** |

### 1. $D(1) = 16$

No negative-trace Pisot number has degree $\le 15$.

- **Covers:** all $d \le 15$, all negative traces, units and non-units.
- **Replication:** two independent codebases and three exact checks.
- **Read:** [`pisot-minimum.pdf`](docs/trace-minus-1-proof/pisot-minimum.pdf)

### 2. Uniqueness of $P_1$ at $d = 16$ (trace −1)

- **Result:** 290 unconditional unit tasks; 804/805 are empty, which uniquely recovers $P_1$.
- **Not covered:** non-units ($|c_0| \ge 2$) at $d = 16$ are separate.
- **Read:** [`trace1_d16_certificate.json`](certificates/trace1_d16_certificate.json)

### 3. Exact prime-product optimum

```math
d_k^{\text{prime}} \;=\; 3 + \sum_{j=1}^{r_*} (p_j - 1)
```

Within the family

```math
P^* - P \;=\; z\,(z-1) \prod_{p \in S} [p]
```

a solution exists exactly when

```math
r + \sum \frac{1}{p} \;>\; 2k+3
```

- **Matches** $r_* = 2k+2$ for $1 \le k \le 28$.
- **Disproves** the naive $r = 2k+2$ for all $k \ge 29$.
  At $k = 29$, $d_{29}^{\text{prime}} = 7{,}362$ against $7{,}642$.

| Read | |
|:--|:--|
| [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) | §1–2 |
| [`Pisot-prime-family-proof.md`](docs/Pisot-prime-family-proof.md) | proof draft |
| [`verdict.md`](muse-resume/handoff_verify/herglotz/verdict.md) | verdict |

### 4. Minimizer counts at traces −1, −2, −3

- Proves uniqueness within the prime-product class at $k = 1, 2$.
- Proves rigidity breaks at $k = 3$.
- Exhibits two new irreducible $d = 72$ trace $-3$ Pisot units, $U_1$ and $U_2$.
- **Read:** [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §2

### 5. Full $L = 1$ uniqueness

Extends prime-product uniqueness to **all monic ($L = 1$) unit denominators**:

| Degree | What exists |
|:--|:--|
| $d \le 16$ | uniquely $P_1$ |
| $d \le 38$ | uniquely **$P_2$** |
| $d \le 72$ | exactly 3: $P_3$, $U_1$, $U_2$ |

**Read:** [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) §3 (`cyclo2.py`)

### 6. Centered-conjugate expansion and Schwarz–Pick Blaschke bound

It proves the expansion below via a single series $E_S(x)$:

```math
\alpha \;=\; k^{-1} - k^{-8} + O(k^{-12})
```

It also proves a universal Blaschke bound:

```math
C \;\le\; \frac{L}{\,L + (\beta-1)^2\,(1-\beta^{-2})\,}
```

- **Read:** [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) §1
- **Origin:** Drew's observation in [`ASTRA_ROUND2_BRIEF.md`](docs/ASTRA_ROUND2_BRIEF.md)

### 7. Degree lower bound

```math
d \;>\; \frac{(k+\beta-\beta^{-1})^2}{2\log\beta} \;>\; \frac{k^2}{2\log(k+1)}
```

- Holds for **all** Pisot numbers, units and non-units.
- Immediately proves $\beta < 12$ and $|P(0)| \le 11$ for $k = 2$, $d \le 37$.
- **Read:** [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §3

### 8. Open conjecture

```math
D(k) \;=\; d_k^{\text{prime}} \qquad (k \ge 2)
```

with uniqueness at trace −2.

> Global minimality over *all* Pisot polynomials ($L \ge 2$ and non-units) remains open for every $k \ge 2$.

---

## Breakthroughs by model

### MUSE

- Half-dimension $Q(y)$ pipeline.
- Certified $L$-cap LP (`subagent1_cap_lp.py`).
- Mod-2 and $\mathbb{Z}[\omega]$ integrality kills, and an exact ZZ fast filter.
- Herglotz family for general $m$ (`verdict.md`).
- `v0.6.2` / `v0.6.3` kernel optimizations:
  - lifted `O(1)` `EW`/`AU`/`ph2`/`ph4` pre-loop interval tightening
  - `tp_pen` memoization
  - $\Phi_3$ multi-site charged CK forcing `Q(1)=0`

**Impact:**

- Established the search architecture.
- Killed $L = 1$ ($d = 37$).
- **Disproved** the naive $r = 2k+2$ formula for all $k \ge 29$.
- Shaved ~10% wall-clock overhead across all modes.
- Forced `Q(1)=0` on 16–22% of surviving `B1` depth-1 slices.

### Fable

`enum_q` **v0.4** and the **v0.5 certified affine tail penalty**
([`FABLE_OPTIMIZATION_RESULTS.md`](docs/FABLE_OPTIMIZATION_RESULTS.md)):

- Unit-circle Toeplitz/Verblunsky bounds.
- Cohn–Kumar Energy-LP majorants.
- Leaf factored AM-GM.
- An $O(1)$ Cauchy–Schwarz dual least-squares penalty on the dropped energy-LP tail ($k = n+1 \dots 2n-1$).

**Impact:**

| Version | Gain |
|:--|:--|
| `v0.4` | **~45× fewer nodes** at $t = 10$ |
| `v0.5` | **2.1×–3.2× fewer nodes**, **2.0×–2.2× faster** wall clock |
| `B10 d1 L4` | `112.2M` → `40.1M` nodes |
| Growth per $t$ | ~39× → ~10× (804/804 trace −1 parity) |

### GPT-6.3-Astra

- Exact prime-product criterion.
- **Full $L = 1$ uniqueness:** 1 / 1 / 3 at $d \le 16, 38, 72$, with two new $d = 72$ trace −3 units.
- Direct degree bound $d > k^2 / (2\log(k+1))$.
- Centered-conjugate Blaschke theorem.
- Exact residue-moment Stage-1 verifier.
- `B1` endpoint parity rule.
- `u=2..4` endpoint-first QR cut.
- Depth $1 \dots t-1$ `B1` endpoint-dual.
- **48 exact rational whole-branch $L$-caps** ($t = 12\text{–}17$).

**Impact:**

- Proved full $L = 1$ uniqueness of $P_2$ through $d = 38$.
- **Effectively solved Stage 1:** all 5,086 trace −2 survivors excluded in **9.3s**.
- On `B1` (`v0.6.1`), on top of `v0.5`:
  - **4.3×–6.4× fewer nodes**
  - **3.8×–5.5× faster** wall clock
- Unconditionally removed **78 of 263 tasks** (25/75 $(t, L)$ pairs) for $t = 12\text{–}17$.

| Astra notes |
|:--|
| [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) |
| [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) |
| [`ASTRA-tree.md`](docs/ASTRA-tree.md) |
| [`ASTRA-early.md`](docs/ASTRA-early.md) |
| [`ASTRA-branches.md`](docs/ASTRA-branches.md) |

### Gemini

- `v0.4.1` SIMD/cache hot-loop speedup (1.34×).
- `v0.5` Fourier-minorant mass-moment prefix prune.
- C integration of Astra `v0.6` / `v0.6.1` and MUSE `v0.6.2` / `v0.6.3`.
- Multi-cloud GCP and 3-region AWS Spot orchestration (128 vCPUs).
- Lock-free S3 work-stealing queue (`cluster/s3_queue.py`).
- Budget guards and a dual-cloud mobile dashboard.

**Impact:**

- Low-cost multi-cloud Spot clearing: $t = 11$ for `$0.62`, with $t = 12$ running across 128 vCPUs.
- Live dual-cloud sparklines and flashing progress segments.
- Bench & ETA view, and exact inline certification.

---

## Glossary

The labels below (A, B, δ, $t$, $L$, …) look like codes.
Each one marks a way the search is split into pieces.

### The idea

We look for a monic integer polynomial $P$ of degree $d$ and trace −2,
with exactly one root outside the unit circle.

Searching $P$'s coefficients directly is hopeless.
Instead, following Smyth and Boyd:

1. Combine $P$ with its reversal $P^*$.
   The result is symmetric, with roots on the unit circle in conjugate pairs.
2. Fold it in half with the substitution below.
   This gives a smaller polynomial $Q(y)$ whose roots are all real and positive.
3. Enumerate candidates for $Q$.
4. Ask whether any genuine $P$ folds down to each one.

```math
y \;=\; z + \frac{1}{z} + 2
```

### Labels

| Label | Meaning |
|:--|:--|
| $d$ | Degree of the polynomial $P$ being hunted. The trace −2 search covers $d \le 37$. |
| $t$ | Half-degree: the degree of the folded polynomial $Q$, about $d/2$. One dashboard row per $t$. |
| Case A / B | The two shapes of the folded combination. See the table below. |
| δ | 0 or 1: whether there is also a forced root at $z = -1$. |
| $L$ | Leading coefficient of $Q$, a positive integer. Larger $L$ means a larger enumeration. Above the certified $L$-caps (✕ on the dashboard) it is excluded outright. |
| Ceiling | Bound on the size of $Q$'s other coefficients, set by $t$, $L$, the case, δ and the trace. |
| Cell (task) | One combination (case, $t$, δ, $L$), such as **A13 δ1 L2**. The unit of work a node claims. |
| Quadrant | Each dashboard square is one $(t, L)$ pair, split into Aδ0, Aδ1, Bδ0, Bδ1. |
| Survivor | A candidate $Q$ that passes the fast (AM-GM and parity) filters. |
| Certified row | A $t$ where every cell is done and every survivor is EMPTY. |

### Case and δ set the degree

Case A has a forced root at $z = 1$ (a factor $z-1$); case B does not.
δ = 1 adds a factor $z+1$.
Together they cover both odd and even $d$ for each $t$.

```math
\begin{aligned}
\text{Case A:} \quad d &= 2t + \delta + 3 \\
\text{Case B:} \quad d &= 2t + \delta + 2
\end{aligned}
```

### Survivor results

| Result | Meaning |
|:--|:--|
| 🟩 **EMPTY** | No genuine $P$ exists, so the survivor is ruled out. |
| 🟥 **FOUND** | A valid Pisot polynomial, which would disprove the conjecture. None has been found. |
| 🟨 **Undecided** | `BUDGET_EXCEEDED`: the check ran out of budget, so nothing is ruled out yet. |

Certified rows are listed in [`certified_rows.json`](docs/certified_rows.json),
built by `cluster/certify_rows.py` (see [`certificates/`](certificates/README.md)).

### Example, $t = 13$

| Cells | Degree $d$ |
|:--|:--|
| B δ0 | 28 |
| A δ0 and B δ1 | 29 |
| A δ1 | 30 |

So **A13 δ1 L2** means degree-30 candidates
whose folded polynomial has both forced roots (at 1 and −1)
and the smallest leading coefficient, 2.

---

## Cleared by brute force

### Trace −1

| Range | Result |
|:--|:--|
| $d \le 15$, all traces $\le -1$, units and non-units | **100% cleared: 0 Pisot polynomials** ([proof](docs/trace-minus-1-proof/README.md)) |
| $d \le 16$, units $\lvert c_0 \rvert = 1$, unconditional $L \ge 1$ | **290 / 290 tasks cleared**; 804/805 AM-GM simplices empty, uniquely recovering $P_1(z)$ ([certificate](certificates/trace1_d16_certificate.json)) |

### Trace −2

Units $|c_0| = 1$, `caps_mode=certified`, exploration-grade `double` `enum_q`.

| Half-degree $t$ | Degree $d$ | Tasks cleared | AM-GM survivors | Valid Pisot |
|:--|:--|:--|--:|:-:|
| $L = 1$ (exact) | 37 | **Complete** (`Z[omega]` + LP) | 0 | **0** |
| 2 – 8 | 6 – 20 | 161 / 161 (100%) | 0 | **0** |
| 9 | 20 – 22 | 26 / 26 (100%) | 29 | **0** |
| 10 | 22 – 24 | 33 / 33 (100%) | 220 | **0** |
| 11 | 24 – 26 | 34 / 34 (100%) | 4,837 | **0** |
| 12 | 26 – 28 | 26 / 26 (100%, certified) | 51,471 | **0** |
| 13 | 28 – 30 | 28 / 28 (100%, certified) | 454,298 | **0** |

Every survivor in the table is excluded. Along the way:

- $t = 10$ was independently replicated in PR #2.
- $t = 11$ ran on GCP Spot for `$0.62`.
- $t = 12$ had 22 survivors excluded by recheck.
- $t = 13$ had 1,140 excluded by recheck.

### Scope notes

**What it closes:** $t \le 13$ covers `308 / 308` cells and
**`510,855 / 510,855` survivors excluded**.
That closes **all unit degrees $d \le 29$**, plus `A13 d1` at $d = 30$.
Rows are certified by `cluster/certify_rows.py` ([`certified_rows.json`](docs/certified_rows.json)).

**Still open for $t = 12\text{–}13$:**

- The survivor decider and the energy-LP bounds are not reviewed yet
  (items 9 and 6 in [`FABLE_REVIEW.md`](docs/FABLE_REVIEW.md)).
- Four Φ₃-forced slices in `B13 d1 L7/L8` still need a rerun with the corrected constant
  ([`A7_rerun_cells.md`](docs/reviews/A7_rerun_cells.md)).

**Other branches and conditions:**

- Non-units ($|c_0| \ge 2$) are a separate branch (`branch_b.py`).
- $L$-caps are conditional on `analysis/subagent1_cap_lp.py`.

**Pipeline:**

| Phase | Modules |
|:--|:--|
| 1 | `q_search.py` (`enum_q.c` + `q_search_results.jsonl`) |
| 2 | `pisot_solver.py` (Astra exact verifier + LLL fallback) |

---

## Test runs and staged verification

Besides the proof search, the cluster can do test runs.
A test run uses the same nodes and code, and shows on the live dashboard like real work.
Its results are kept apart and never count toward the proof.

| Kind | What it does |
|:--|:--|
| **Verification** | Sends saved survivors straight to the checker, without searching again. |
| **Smoke tests and benchmarks** | Try a change on real nodes, or compare old and new versions. |
| **Self-tests** | Every node checks its own answers when it powers on. |

Verification is staged, and the dashboard counts what each stage settles:

1. A quick check (the short walk).
2. A heavier one (LLL).
3. A long search, if LLL runs out of budget.

Below, all 1,167 survivors of $t = 11\text{–}13$ are checked on one 32-core node
in under five minutes, shown at 8 times real speed.
Every one came back with no valid polynomial.
Details: [`TEST_RUNS.md`](docs/TEST_RUNS.md).

![A verification test run on the live dashboard](docs/assets/checker-run.gif)

---

## The search landscape

![Coverage heatmap in 3D](docs/assets/coverage-heatmap-3d.svg)

*The trace −2 unit search as terrain.*
*Each bar is a (half-degree $t$, leading coefficient $L$) cell.*
*Height is predicted enumeration work, on an exaggerated log scale.*

| Region | What it shows |
|:--|:--|
| **Ridge** at $L = 4\text{–}7$ | Cost grows steeply with $t$. Essentially all remaining compute goes here. |
| **Green plateau**, $t = 8\text{–}11$ | Cleared. |
| **Flat ✕ plain**, high $L$ | Excluded outright by the certified $L$-caps. |

Small $L$ is cheap because the endpoint bounds bite, and large $L$ is excluded.
The middle is the mountain.

---

## Quick start

```bash
# Build enum_q (v0.5) and run self-tests
bash cluster/build_linux.sh

# Run Astra's exact residue-moment verifier on the partial certificate (~4.5s)
python3 analysis/astra/verify.py certificates/trace2_partial_certificate.json

# Run trace -1 parity benchmark (420/420 exact parity)
cd muse-resume/pipeline && python3 bench_trace1.py
```

## Documentation

### Research

| Document | |
|:--|:--|
| [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) | Astra notes |
| [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) | Astra notes |
| [`ASTRA-branches.md`](docs/ASTRA-branches.md) | Astra notes |
| [`ASTRA-early.md`](docs/ASTRA-early.md) | Astra notes |
| [`ASTRA-tree.md`](docs/ASTRA-tree.md) | Astra notes |
| [`ASTRA_ROUND2_BRIEF.md`](docs/ASTRA_ROUND2_BRIEF.md) | Brief for round 2 |
| [`Pisot-family-conjecture.md`](docs/Pisot-family-conjecture.md) | The conjecture |
| [`Pisot-prime-family-proof.md`](docs/Pisot-prime-family-proof.md) | Prime-family proof |
| [`trace-minus-1-proof/`](docs/trace-minus-1-proof/README.md) | Trace −1 proof |
| [`PLASTIC_SEED_AND_UPWARD_DESCENT.md`](docs/PLASTIC_SEED_AND_UPWARD_DESCENT.md) | Plastic seed and upward descent |
| [`FABLE_OPTIMIZATION_RESULTS.md`](docs/FABLE_OPTIMIZATION_RESULTS.md) | Optimization results |

### Review, operations and checks

| Document | |
|:--|:--|
| [`CUTS_AND_EXCLUSIONS.md`](docs/CUTS_AND_EXCLUSIONS.md) | Cuts and exclusions that work |
| [`FABLE_REVIEW.md`](docs/FABLE_REVIEW.md) | Claims awaiting review |
| [`CONTROL_SUMMARY.md`](docs/CONTROL_SUMMARY.md) | Operating procedures |
| [`JOBS.md`](docs/JOBS.md) | Shared job list |
| [`ORACLE.md`](docs/ORACLE.md) | Oracle Cloud |
| [`ORCHESTRATOR.md`](docs/ORCHESTRATOR.md) | Always-on watchdog |
| [`TEST_RUNS.md`](docs/TEST_RUNS.md) | Test runs |
| [`SMOKE_TESTS.md`](docs/SMOKE_TESTS.md) | Smoke tests |
| [`NOTIFICATIONS.md`](docs/NOTIFICATIONS.md) | Notifications |
| [`SURVIVOR_BUDGETS.md`](docs/SURVIVOR_BUDGETS.md) | Survivor budgets |
| [`DEV_ENVIRONMENT.md`](docs/DEV_ENVIRONMENT.md) | Environment traps |
| [`certificates/`](certificates/README.md) | Certificates |
| [`checks/`](checks/README.md) | Repository checks |
| [`AGENTS.md`](AGENTS.md) | Rules for AI agents |

**Removed code and old handoffs:** git tag `archive-2026-12` holds the last copy of everything removed in the dead-code cleanup.
