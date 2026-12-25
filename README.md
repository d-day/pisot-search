<div align="center">

# Negative-Trace Pisot Minimality Search

[![tests](https://img.shields.io/github/actions/workflow/status/d-day/pisot-search/tests.yml?branch=main&label=tests)](https://github.com/d-day/pisot-search/actions/workflows/tests.yml)
[![pages](https://img.shields.io/github/actions/workflow/status/d-day/pisot-search/pages/pages-build-deployment?label=pages)](https://github.com/d-day/pisot-search/actions/workflows/pages/pages-build-deployment)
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

This project searches for the smallest polynomials of a special kind.\
It also tries to prove that no smaller one exists.

### Key terms

These mathematical words define the exact family of polynomials the search hunts for.

| Term | Meaning |
| :--- | :--- |
| Pisot number | An algebraic integer above 1 whose other conjugates all lie inside the unit circle. |
| Conjugates | The other roots of the same minimal polynomial. |
| Trace | The sum of a number and all its conjugates. |
| Monic | A polynomial whose leading coefficient is 1. |
| Irreducible | A polynomial that cannot be factored into smaller integer polynomials. |
| Unit | An algebraic integer whose minimal polynomial has constant term 1 or −1. |

### 1. Explore the near-integer prime recurrence

A known formula produces one example for each negative trace.\
Those examples are the targets to beat.

Start from McKee–Smyth's degree-16 trace −1 polynomial $P_1$ and apply:

```math
\begin{aligned}
P_{k+1}(z) \;=\;\; & [p_{2k+3}](z)\,[p_{2k+4}](z)\,P_k(z) \\
                  & -\; z\,A_k(z)\,[p_{2k+3} + p_{2k+4}](z)
\end{aligned}
```

This produces trace $-k$ Pisot units.\
Their dominant root $\beta_k$ sits just above the integer $k+1$:

```math
\beta_k - (k+1) \;\sim\; (k+1)^{-6}
```

| Trace $-k$ | Degree |
| :--- | :--- |
| −1 ($k = 1$) | 16 |
| −2 ($k = 2$) | 38 |
| −3 ($k = 3$) | 72 |
| −4 ($k = 4$) | 122 |
| −5 ($k = 5$) | 188 |

### 2. Find minimal polynomials and check uniqueness

This goal asks whether the known examples are the smallest and the only ones of their size.\
It sets the exact mathematical targets for the search.

| Target | Question |
| :--- | :--- |
| General trace | Determine the minimal degree $D(k)$ for traces $-1, -2, -3, \dots$ |
| Trace −2 minimality | Settle whether $D(2) = 38$. |
| Trace −2 uniqueness | Settle whether $P_2(z)$ is unique at degree 38. |

### 3. Cut the computation until the structure is clear

Raw enumeration grows exponentially with degree.\
This goal cuts the search space until either a counterexample appears or the tight obstructions reveal a general proof.

---

## What's proven and what's open

This summary lists the main results and how firmly each one is established.\
Keep proven, computer-assisted, and open claims separate.

| # | Claim | Status |
| :--- | :--- | :--- |
| 1 | $D(1) = 16$ | 🟦 Computer-assisted proof (draft, unrefereed) |
| 2 | $P_1$ is unique at $d = 16$ (trace −1) | 🟦 Unit certificate attached |
| 3 | Existence and exact prime-product optimum | 🟨 Proof drafts (unrefereed) |
| 4 | Prime-product minimizer counts 1, 1, 3 | 🟨 Proof draft + exact verification |
| 5 | Full $L = 1$ uniqueness ($k = 1, 2, 3$) | 🟨 Proof draft + exact sieve |
| 6 | Centered-conjugate expansion and Blaschke bound | 🟨 Analytic proof draft |
| 7 | Degree lower bound for all Pisot numbers | 🟨 Analytic proof draft |
| 8 | Global minimality and trace −2 uniqueness | ⬜ Open conjecture |

### 1. $D(1) = 16$

The smallest degree for a Pisot number with trace −1 is 16.\
No negative-trace Pisot number has degree $\le 15$, which settles the first case.

| Field | Detail |
| :--- | :--- |
| Covers | All $d \le 15$, all negative traces, units and non-units. |
| Replication | Two independent codebases and three exact checks. |
| Read | [`pisot-minimum.pdf`](docs/trace-minus-1-proof/pisot-minimum.pdf) |

### 2. Uniqueness of $P_1$ at $d = 16$ (trace −1)

Among unit polynomials of degree 16 and trace −1, only one example exists.\
It is $P_1$, the starting point of the recurrence above.

| Field | Detail |
| :--- | :--- |
| Result | 290 unconditional unit tasks; 804/805 are empty, which uniquely recovers $P_1$. |
| Not covered | Non-units ($|c_0| \ge 2$) at $d = 16$ are separate. |
| Read | [`trace1_d16_certificate.json`](certificates/trace1_d16_certificate.json) |

### 3. Exact prime-product optimum

One way to build these polynomials uses prime-number factors.\
This result gives the lowest degree that construction can reach, though another construction could still go lower.

A prime-product polynomial has denominator built from factors $[p] = (z^p - 1)/(z - 1)$, one for each prime $p$ in a set.

```math
d_k^{\text{prime}} \;=\; 3 + \sum_{j=1}^{r_*} (p_j - 1)
```

Within the family:

```math
P^* - P \;=\; z\,(z-1) \prod_{p \in S} [p]
```

A solution exists exactly when:

```math
r + \sum \frac{1}{p} \;>\; 2k+3
```

| Field | Detail |
| :--- | :--- |
| Matches | $r_* = 2k+2$ for $1 \le k \le 28$. |
| Disproves | Naive $r = 2k+2$ for all $k \ge 29$; at $k = 29$, $d_{29}^{\text{prime}} = 7{,}362$ against $7{,}642$. |
| Read | [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §1–2 |
| Read | [`Pisot-prime-family-proof.md`](docs/Pisot-prime-family-proof.md) |
| Read | [`verdict.md`](muse-resume/handoff_verify/herglotz/verdict.md) |

### 4. Minimizer counts at traces −1, −2, −3

This counts how many distinct polynomials reach the lowest prime-product degree.\
There is one at trace −1, one at trace −2, and three at trace −3.

| Field | Detail |
| :--- | :--- |
| Trace −1 and −2 | Proves uniqueness within the prime-product class at $k = 1, 2$. |
| Trace −3 | Proves rigidity breaks at $k = 3$. |
| New examples | Exhibits two new irreducible $d = 72$ trace −3 Pisot units: $U_1$ and $U_2$. |
| Read | [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §2 |

### 5. Full $L = 1$ uniqueness

This widens the uniqueness proof beyond prime-product polynomials to all monic ($L = 1$) unit denominators.\
It still does not cover $L \ge 2$ or non-units.

| Degree | Unique / exact count | Polynomials |
| :--- | :--- | :--- |
| $d \le 16$ | 1 | $P_1$ |
| $d \le 38$ | 1 | $P_2$ |
| $d \le 72$ | 3 | $P_3$, $U_1$, $U_2$ |

| Field | Detail |
| :--- | :--- |
| Read | [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) §3 (`cyclo2.py`) |

### 6. Centered-conjugate expansion and Schwarz–Pick Blaschke bound

One root of each polynomial sits very close to zero.\
This result locates that root and limits a quantity used to bound the degree.

| Term | Meaning |
| :--- | :--- |
| Centered conjugate ($\alpha$) | The one real root deep inside the unit circle, near $1/k$. |
| Blaschke product | A function built from roots inside the unit circle, with size 1 on the circle. |
| Schwarz–Pick | A theorem that limits how fast such a function can change. |

It proves the expansion below via a single series $E_S(x)$:

```math
\alpha \;=\; k^{-1} - k^{-8} + O(k^{-12})
```

It also proves a universal Blaschke bound, where $C$ is the Blaschke product's size at $1/\beta$:

```math
C \;\le\; \frac{L}{\,L + (\beta-1)^2\,(1-\beta^{-2})\,}
```

| Field | Detail |
| :--- | :--- |
| Read | [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) §1 |
| Origin | Drew's observation in [`ASTRA_ROUND2_BRIEF.md`](docs/ASTRA_ROUND2_BRIEF.md) |

### 7. Degree lower bound

A more negative trace forces a higher degree.\
This bound gives a floor that no Pisot number can go below.

```math
d \;>\; \frac{(k+\beta-\beta^{-1})^2}{2\log\beta} \;>\; \frac{k^2}{2\log(k+1)}
```

| Field | Detail |
| :--- | :--- |
| Scope | Holds for all Pisot numbers, units and non-units. |
| Consequence ($k = 2$, $d \le 37$) | Proves $\beta < 12$ and $|P(0)| \le 11$. |
| Read | [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §3 |

### 8. Open conjecture

The conjecture is that the prime-product construction is best possible.\
Global minimality over all Pisot polynomials ($L \ge 2$ and non-units) remains open for every $k \ge 2$.

```math
D(k) \;=\; d_k^{\text{prime}} \qquad (k \ge 2)
```

With uniqueness at trace −2.

---

## Breakthroughs by model

Several AI models contributed math, pruning cuts, and cluster software to this search.\
Each section below records what one model added and what difference it made.

### Terms used in this section

These technical terms appear in the model summaries below.

| Term | Meaning |
| :--- | :--- |
| LP | Linear programming: finds the best value of a linear quantity under linear limits. |
| Herglotz function | A function whose real part is positive inside the unit circle. |
| Toeplitz matrix | A matrix with the same value all along each diagonal. |
| AM-GM | Inequality stating that the average of positive numbers is at least their geometric mean. |
| SIMD | Hardware instructions that run one operation on several numbers at once. |
| AWS Spot | Cheap spare Amazon Web Services capacity that AWS can reclaim with short notice. |

### MUSE

MUSE built the core search pipeline and proved early structural limits.\
Its later kernel changes also cut per-node wall time.

| Area | Details |
| :--- | :--- |
| Architecture | Half-dimension $Q(y)$ pipeline; certified $L$-cap LP (`subagent1_cap_lp.py`). |
| Filters | Mod-2 integrality kills; $\mathbb{Z}[\omega]$ integrality kills; exact `ZZ` fast filter. |
| Analytic | Herglotz family for general $m$ (`verdict.md`). |
| Kernels | `v0.6.2` and `v0.6.3`: lifted $O(1)$ pre-loop tightening for `EW`, `AU`, `ph2`, `ph4`; `tp_pen` memoization; $\Phi_3$ multi-site charged CK forcing `Q(1)=0`. |
| Impact | Established search architecture; killed $L = 1$ ($d = 37$); disproved naive $r = 2k+2$ for all $k \ge 29$; cut ~10% wall-clock overhead; forced `Q(1)=0` on 16–22% of surviving `B1` depth-1 slices. |

### Fable

Fable shrank the search tree by ruling out dead branches much earlier.\
Those cuts brought growth per half-degree down from ~39× to ~10×.

| Area | Details |
| :--- | :--- |
| Versions | `enum_q` `v0.4` and `v0.5` with a certified affine tail penalty. |
| Bounds | Unit-circle Toeplitz bounds; unit-circle Verblunsky bounds; Cohn–Kumar Energy-LP majorants; leaf factored AM-GM. |
| Tail penalty | $O(1)$ Cauchy–Schwarz dual least-squares penalty on the dropped energy-LP tail ($k = n+1 \dots 2n-1$). |
| Impact | `v0.4`: ~45× fewer nodes at $t = 10$; `v0.5`: 2.1×–3.2× fewer nodes and 2.0×–2.2× faster wall clock; `B10 d1 L4` fell from `112.2M` to `40.1M` nodes; growth per $t$: ~39× to ~10×; trace −1 parity: 804/804. |
| Notes | [`FABLE_OPTIMIZATION_RESULTS.md`](docs/FABLE_OPTIMIZATION_RESULTS.md) |

### GPT-6.3-Astra

Astra proved the uniqueness theorems and derived whole-branch exclusions that remove large parts of the grid.\
It also supplied the fast exact Stage-1 verifier.

| Area | Details |
| :--- | :--- |
| Analytic | Exact prime-product criterion; full $L = 1$ uniqueness (1 at $d \le 16$, 1 at $d \le 38$, 3 at $d \le 72$ including two new trace −3 units); direct degree bound $d > k^2 / (2\log(k+1))$; centered-conjugate Blaschke theorem. |
| Cuts and verifier | Exact residue-moment Stage-1 verifier; `B1` endpoint parity rule; `u=2..4` endpoint-first QR cut; depth $1 \dots t-1$ `B1` endpoint-dual; 48 exact rational whole-branch $L$-caps ($t = 12\text{–}17$). |
| Impact | Proved full $L = 1$ uniqueness of $P_2$ through $d = 38$; excluded all 5,086 trace −2 survivors in 9.3s; `v0.6.1` on `B1` gave 4.3×–6.4× fewer nodes and 3.8×–5.5× faster wall clock on top of `v0.5`; unconditionally removed 78 of 263 tasks (25/75 $(t, L)$ pairs) for $t = 12\text{–}17$. |
| Notes | [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md), [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md), [`ASTRA-tree.md`](docs/ASTRA-tree.md), [`ASTRA-early.md`](docs/ASTRA-early.md), [`ASTRA-branches.md`](docs/ASTRA-branches.md) |

### Gemini

Gemini accelerated the C loop and built the multi-cloud cluster and dashboard.\
That infrastructure let the search clear $t = 11$ and $t = 12$ on low-cost Spot machines.

| Area | Details |
| :--- | :--- |
| Kernels | `v0.4.1` SIMD/cache hot-loop speedup (1.34×); `v0.5` Fourier-minorant mass-moment prefix prune; `v0.6`, `v0.6.1` (Astra) and `v0.6.2`, `v0.6.3` (MUSE) C integrations. |
| Infrastructure | Multi-cloud orchestration across 128 vCPUs (GCP and 3-region AWS Spot); lock-free S3 work-stealing queue (`cluster/s3_queue.py`); budget guards; dual-cloud mobile dashboard. |
| Impact | Cleared $t = 11$ for $0.62; ran $t = 12$ across 128 vCPUs; added live dual-cloud sparklines, flashing progress segments, a Bench & ETA view, and exact inline certification. |

---

## Glossary

The search splits into labeled pieces such as `A`, `B`, $\delta$, $t$, and $L$.\
This section explains how the search folds polynomials and what each label means.

### The idea

We hunt for a monic integer polynomial $P$ of degree $d$ and trace −2 with exactly one root outside the unit circle.\
Searching $P$'s coefficients directly is infeasible, so the search follows Smyth and Boyd:

1. **Combine:** pair $P$ with its reversal $P^*$ to get a symmetric polynomial whose roots lie on the unit circle in conjugate pairs.
2. **Fold:** apply the substitution below to get a half-degree polynomial $Q(y)$ whose roots are all real and positive.
3. **Enumerate:** generate all integer candidates for $Q$.
4. **Check:** test whether any genuine $P$ folds down to each surviving $Q$.

```math
y \;=\; z + \frac{1}{z} + 2
```

### Labels

These short labels appear on the dashboard and in the results ledger.

| Label | Meaning |
| :--- | :--- |
| $d$ | Degree of the polynomial $P$ being hunted; the trace −2 search covers $d \le 37$. |
| $t$ | Half-degree: the degree of the folded polynomial $Q$, about $d/2$; one dashboard row per $t$. |
| Case `A` / `B` | The two shapes of the folded combination (see below). |
| $\delta$ | `0` or `1`: whether there is also a forced root at $z = -1$. |
| $L$ | Leading coefficient of $Q$, a positive integer; larger $L$ means a larger search, and values above the certified $L$-caps (✕ on the dashboard) are excluded outright. |
| Ceiling | Bound on the size of $Q$'s other coefficients, set by $t$, $L$, the case, $\delta$, and the trace. |
| Cell (task) | One combination (case, $t$, $\delta$, $L$), such as `A13 d1 L2`; the unit of work a node claims. |
| Quadrant | One $(t, L)$ square on the dashboard, split into `Aδ0`, `Aδ1`, `Bδ0`, and `Bδ1`. |
| Survivor | A candidate $Q$ that passes the fast AM-GM and parity filters. |
| Certified row | A $t$ where every cell is done and every survivor is `EMPTY`. |

### Case and $\delta$ set the degree

Case and $\delta$ determine the exact degree $d$ covered by a cell.\
Case `A` forces a root at $z = 1$ (a factor $z - 1$), Case `B` does not, and $\delta = 1$ adds a factor $z + 1$.

```math
\begin{aligned}
\text{Case A:} \quad d &= 2t + \delta + 3 \\
\text{Case B:} \quad d &= 2t + \delta + 2
\end{aligned}
```

### Survivor results

Every survivor goes through a closer check that ends in one of three outcomes.\
Certified rows are listed in [`docs/certified_rows.json`](docs/certified_rows.json), built by `cluster/certify_rows.py` (see [`certificates/README.md`](certificates/README.md)).

| Result | Meaning |
| :--- | :--- |
| 🟩 `EMPTY` | No genuine $P$ exists, so the survivor is ruled out. |
| 🟥 `FOUND` | A valid Pisot polynomial, which would disprove the conjecture; none has been found. |
| 🟨 `BUDGET_EXCEEDED` | Undecided: the check ran out of budget, so nothing is ruled out yet. |

### Example at $t = 13$

This table shows how the four quadrants of row $t = 13$ map to polynomial degrees.\
So `A13 d1 L2` means degree-30 candidates with a forced root at 1, a forced root at −1, and the smallest leading coefficient, 2.

| Quadrant | Degree $d$ |
| :--- | :--- |
| `B δ0` | 28 |
| `A δ0` | 29 |
| `B δ1` | 29 |
| `A δ1` | 30 |

---

## Cleared by brute force

This section records the ranges checked exhaustively by computer.\
Every finished range so far found no new negative-trace Pisot polynomial.

### Trace −1

Trace −1 covers everything up to degree 16.\
No example below degree 16 exists, and $P_1(z)$ is unique among degree-16 units.

| Range | Result | Reference |
| :--- | :--- | :--- |
| $d \le 15$, all traces $\le -1$, units and non-units | 100% cleared: 0 Pisot polynomials | [`docs/trace-minus-1-proof/README.md`](docs/trace-minus-1-proof/README.md) |
| $d \le 16$, units $|c_0| = 1$, unconditional $L \ge 1$ | 290 / 290 tasks cleared; 804/805 AM-GM simplices empty; uniquely recovers $P_1(z)$ | [`certificates/trace1_d16_certificate.json`](certificates/trace1_d16_certificate.json) |

### Trace −2

Trace −2 is the active search.\
These runs cover units ($|c_0| = 1$) with `caps_mode=certified` and exploration-grade `double` `enum_q`.

$L = 1$ at $d = 37$ is complete by `Z[omega]` plus LP, with 0 survivors and 0 valid Pisot polynomials.

| Half-degree $t$ | Degree $d$ | Tasks cleared | AM-GM survivors | Valid Pisot | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 2 – 8 | 6 – 20 | 161 / 161 (100%) | 0 | 0 | — |
| 9 | 20 – 22 | 26 / 26 (100%) | 29 | 0 | — |
| 10 | 22 – 24 | 33 / 33 (100%) | 220 | 0 | Independently replicated in `PR #2` |
| 11 | 24 – 26 | 34 / 34 (100%) | 4,837 | 0 | Ran on GCP Spot for $0.62 |
| 12 | 26 – 28 | 26 / 26 (100%, certified) | 51,471 | 0 | 22 survivors excluded by recheck |
| 13 | 28 – 30 | 28 / 28 (100%, certified) | 454,298 | 0 | 1,140 survivors excluded by recheck |

Every survivor in the table above is excluded.

### Scope notes

These notes separate what the completed rows close from what still needs review or separate work.\
Rows are certified by `cluster/certify_rows.py` into [`docs/certified_rows.json`](docs/certified_rows.json).

| Item | Detail |
| :--- | :--- |
| What $t \le 13$ closes | 308 / 308 cells and 510,855 / 510,855 survivors excluded; closes all unit degrees $d \le 29$ plus `A13 d1` at $d = 30$. |
| Open review: survivor decider | Not independently reviewed yet (item 9 in [`docs/FABLE_REVIEW.md`](docs/FABLE_REVIEW.md)). |
| Open review: energy-LP bounds | Not independently reviewed yet (item 6 in [`docs/FABLE_REVIEW.md`](docs/FABLE_REVIEW.md)). |
| Open rerun: $\Phi_3$-forced slices | Four slices in `B13 d1 L7` and `B13 d1 L8` still need a rerun with the corrected constant ([`docs/reviews/A7_rerun_cells.md`](docs/reviews/A7_rerun_cells.md)). |
| Separate branch: non-units | Non-units ($|c_0| \ge 2$) live in `branch_b.py`. |
| Conditional caps | $L$-caps are conditional on `analysis/subagent1_cap_lp.py`. |

| Pipeline phase | Modules |
| :--- | :--- |
| 1 (enumeration) | `q_search.py`, `enum_q.c`, `q_search_results.jsonl` |
| 2 (verification) | `pisot_solver.py`, Astra exact verifier, LLL fallback |

---

## Test runs and staged verification

Besides the proof search, the cluster runs test runs on the same nodes and code.\
Test runs appear on the live dashboard, but their results stay separate and never count toward the proof.

| Kind | What it does |
| :--- | :--- |
| Verification | Sends saved survivors straight to the checker without searching again. |
| Smoke tests | Tries a code or fleet change on real nodes. |
| Benchmarks | Compares old and new builds on the same cells. |
| Self-tests | Checks a node's own answers whenever it powers on. |

Verification runs in three stages, and the dashboard counts how many survivors each stage settles.\
LLL is a standard lattice-reduction method for finding short integer vectors.

| Stage | Method | When it runs |
| :--- | :--- | :--- |
| 1 | Short walk | First quick check on every survivor. |
| 2 | LLL | Heavier check when the short walk does not settle the survivor. |
| 3 | Long search | Fallback when LLL runs out of budget. |

Below, all 1,167 survivors of $t = 11\text{–}13$ are checked on one 32-core node in under five minutes, shown at 8× real speed.\
Every survivor came back empty; details are in [`docs/TEST_RUNS.md`](docs/TEST_RUNS.md).

![A verification test run on the live dashboard](docs/assets/checker-run.gif)

---

## The search landscape

This chart shows where the remaining compute sits across the grid.\
Small $L$ is cheap because endpoint bounds bite, large $L$ is excluded outright, and the middle ridge holds the work.

![Coverage heatmap in 3D](docs/assets/coverage-heatmap-3d.svg)

*The trace −2 unit search as terrain.*\
*Each bar is a (half-degree $t$, leading coefficient $L$) cell, with height equal to predicted enumeration work on an exaggerated log scale.*

| Region | Range | What it shows |
| :--- | :--- | :--- |
| Ridge | $L = 4\text{–}7$ | Cost grows steeply with $t$; nearly all remaining compute sits here. |
| Green plateau | $t = 8\text{–}11$ | Cleared. |
| Flat ✕ plain | High $L$ | Excluded outright by the certified $L$-caps. |

---

## Quick start

These commands build the searcher and run local verification checks.\
They need no cloud account.

```bash
# Build enum_q (v0.5) and run self-tests
bash cluster/build_linux.sh

# Run Astra's exact residue-moment verifier on the partial certificate (~4.5s)
python3 analysis/astra/verify.py certificates/trace2_partial_certificate.json

# Run trace -1 parity benchmark (420/420 exact parity)
cd muse-resume/pipeline && python3 bench_trace1.py
```

---

## Documentation

This index lists the repository's research notes, operating guides, and review trackers.\
Removed code and old handoffs remain in git tag `archive-2026-12`.

### Research

These documents hold proofs, conjectures, and model derivations.

| Document | Topic |
| :--- | :--- |
| [`docs/ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) | Astra notes |
| [`docs/ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) | Astra round-2 notes |
| [`docs/ASTRA-branches.md`](docs/ASTRA-branches.md) | Whole-branch $L$-cap derivations |
| [`docs/ASTRA-early.md`](docs/ASTRA-early.md) | Early endpoint cuts |
| [`docs/ASTRA-tree.md`](docs/ASTRA-tree.md) | Tree structure notes |
| [`docs/ASTRA_ROUND2_BRIEF.md`](docs/ASTRA_ROUND2_BRIEF.md) | Brief for round 2 |
| [`docs/Pisot-family-conjecture.md`](docs/Pisot-family-conjecture.md) | The conjecture |
| [`docs/Pisot-prime-family-proof.md`](docs/Pisot-prime-family-proof.md) | Prime-family proof |
| [`docs/trace-minus-1-proof/README.md`](docs/trace-minus-1-proof/README.md) | Trace −1 proof |
| [`docs/PLASTIC_SEED_AND_UPWARD_DESCENT.md`](docs/PLASTIC_SEED_AND_UPWARD_DESCENT.md) | Plastic seed and upward descent |
| [`docs/FABLE_OPTIMIZATION_RESULTS.md`](docs/FABLE_OPTIMIZATION_RESULTS.md) | Optimization results |

### Review, operations, and checks

These living documents explain how the fleet is run, tested, and verified.

| Document | Topic |
| :--- | :--- |
| [`docs/CUTS_AND_EXCLUSIONS.md`](docs/CUTS_AND_EXCLUSIONS.md) | Cuts and exclusions that work |
| [`docs/EXCLUSION_LIBRARY.md`](docs/EXCLUSION_LIBRARY.md) | Every exclusion, with an interactive map |
| [`docs/FABLE_REVIEW.md`](docs/FABLE_REVIEW.md) | Claims awaiting review |
| [`docs/CONTROL_SUMMARY.md`](docs/CONTROL_SUMMARY.md) | Operating procedures |
| [`docs/FLEET.md`](docs/FLEET.md) | Fleet inventory, disks, and frozen snapshots |
| [`docs/JOBS.md`](docs/JOBS.md) | Shared job list |
| [`docs/ORACLE.md`](docs/ORACLE.md) | Oracle Cloud |
| [`docs/ORCHESTRATOR.md`](docs/ORCHESTRATOR.md) | Always-on watchdog |
| [`docs/TEST_RUNS.md`](docs/TEST_RUNS.md) | Test runs |
| [`docs/SMOKE_TESTS.md`](docs/SMOKE_TESTS.md) | Smoke tests |
| [`docs/NOTIFICATIONS.md`](docs/NOTIFICATIONS.md) | Notifications |
| [`docs/SURVIVOR_BUDGETS.md`](docs/SURVIVOR_BUDGETS.md) | Survivor budgets |
| [`docs/DEV_ENVIRONMENT.md`](docs/DEV_ENVIRONMENT.md) | Environment traps |
| [`certificates/README.md`](certificates/README.md) | Certificates |
| [`checks/README.md`](checks/README.md) | Repository checks |
| [`AGENTS.md`](AGENTS.md) | Rules for AI agents |
