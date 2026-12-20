# Negative-Trace Pisot Minimality Search

Computational and analytic research into **minimal-degree irreducible Pisot polynomials of negative trace** ($-1, -2, -3, \dots$).

> **Live Cluster Dashboard:** https://d-day.github.io/pisot-search/dashboard.html
>
> **System Atlas:** https://d-day.github.io/pisot-search/atlas.html — interactive diagrams of the search & verification pipeline and the multi-cloud infrastructure/control architecture. Click any node for what it does, why it exists, and how it fails.

## The Search Landscape

![Coverage heatmap in 3D](docs/assets/coverage-heatmap-3d.svg)

*The trace −2 unit search as terrain: each bar is a (half-degree $t$, leading coefficient $L$) cell, with height = predicted enumeration work (exaggerated log scale). The cost concentrates in a ridge at $L = 4$–$7$ that grows steeply with $t$ — this peak band is where essentially all remaining compute will be spent. Green plateau ($t = 8$–$11$): cleared. Flat ✕ plain at high $L$: branches excluded outright by the certified $L$-caps. Small $L$ is cheap because the endpoint bounds bite; large $L$ is excluded; the middle is the mountain.*

---

## Project Goal

1. **Explore the near-integer prime recurrence:** Starting from McKee–Smyth's degree-16 trace $-1$ polynomial $P_1$, the recurrence
   $$P_{k+1}(z) = [p_{2k+3}](z)[p_{2k+4}](z)P_k(z) - z A_k(z)[p_{2k+3} + p_{2k+4}](z)$$
   produces trace $-k$ Pisot units whose dominant root $\beta_k$ sits **just above the integer $k + 1$** ($\beta_k - (k+1) \sim (k+1)^{-6}$), with degrees $16, 38, 72, 122, 188, \dots$
2. **Find minimal polynomials & check uniqueness at trace −2:** Determine the minimal degree $D(k)$ for traces $-1, -2, -3, \dots$ — and for **trace −2**, settle whether $D(2) = 38$ and **whether $P_2(z)$ is unique** at degree 38.
3. **Crush computational complexity until the structure is clear:** Drive down the exponential cost of enumerating and verifying candidates until either a counterexample appears or the tight obstructions reveal a general proof.

---

## What We've Proven (and What Remains Open)

| Claim | Status | Scope & Reference |
| :--- | :--- | :--- |
| **$D(1) = 16$** (no negative-trace Pisot number has degree $\le 15$) | **Computer-assisted proof (draft, unrefereed)** | [`docs/trace-minus-1-proof/pisot-minimum.pdf`](docs/trace-minus-1-proof/pisot-minimum.pdf). Covers all $d \le 15$, all negative traces, units & non-units; independently replicated by two codebases and three exact checks. |
| **Uniqueness of $P_1$ at $d = 16$ (trace −1)** | **Unit certificate attached** | [`certificates/trace1_d16_certificate.json`](certificates/trace1_d16_certificate.json) (290 unconditional unit tasks, 804/805 empty, uniquely recovers $P_1$). Non-units ($|c_0| \ge 2$) at $d=16$ are separate. |
| **Existence & exact prime-product optimum** $d_k^{\text{prime}} = 3 + \sum_{j=1}^{r_*}(p_j - 1)$ | **Proof drafts (unrefereed)** | [`docs/ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §1–2, [`docs/Pisot-prime-family-proof.md`](docs/Pisot-prime-family-proof.md), [`verdict.md`](muse-resume/handoff_verify/herglotz/verdict.md). Within $P^*-P = z(z-1)\prod_{p\in S}[p]$, existence holds iff $r + \sum 1/p > 2k+3$: matches $r_*=2k+2$ for $1 \le k \le 28$, **disproves** naive $r=2k+2$ for all $k \ge 29$ ($d_{29}^{\text{prime}} = 7{,}362$ vs $7{,}642$). |
| **Prime-product minimizer counts: 1, 1, 3 at traces −1, −2, −3** | **Proof draft + exact verification** | [`docs/ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §2. Proves uniqueness within the prime-product class at $k=1, 2$ and proves rigidity breaks at $k=3$, exhibiting two new irreducible $d=72$ trace $-3$ Pisot units ($U_1, U_2$). |
| **Full $L = 1$ uniqueness ($k=1,2,3$)** | **Proof draft + exact sieve** | [`docs/ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) §3 (`cyclo2.py`). Extends prime-product uniqueness to **all monic ($L=1$) unit denominators**: uniquely $P_1$ ($d\le 16$), uniquely **$P_2$ ($d\le 38$)**, and exactly 3 ($P_3, U_1, U_2$) at $d\le 72$. |
| **Centered-conjugate expansion & Schwarz–Pick Blaschke bound** | **Analytic proof draft** | [`docs/ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) §1 (from Drew's observation in [`ASTRA_ROUND2_BRIEF.md`](docs/ASTRA_ROUND2_BRIEF.md)). Proves $\alpha = k^{-1} - k^{-8} + O(k^{-12})$ via a single series $E_S(x)$ and a universal Blaschke bound $C \le L / (L + (\beta-1)^2(1-\beta^{-2}))$. |
| **All-Pisot degree lower bound** $d > \frac{(k+\beta-\beta^{-1})^2}{2\log\beta} > \frac{k^2}{2\log(k+1)}$ | **Analytic proof draft** | [`docs/ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) §3. Holds for **all** Pisot numbers (units & non-units); immediately proves $\beta < 12$ and $|P(0)| \le 11$ for $k=2, d \le 37$. |
| **Global minimality $D(k) = d_k^{\text{prime}}$ ($k \ge 2$) & trace −2 uniqueness** | **Open conjecture** | Global minimality over *all* Pisot polynomials ($L \ge 2$ and non-units) remains open for every $k \ge 2$. |

---

## Mathematical & Algorithmic Breakthroughs (By Model)

| AI Model | Breakthrough | Impact |
| :--- | :--- | :--- |
| **MUSE** | Half-dimension $Q(y)$ pipeline, certified $L$-cap LP (`subagent1_cap_lp.py`), mod-2 & $\mathbb{Z}[\omega]$ integrality kills, exact ZZ fast filter, general-$m$ Herglotz family (`verdict.md`), and `v0.6.2`/`v0.6.3` search-kernel optimizations (lifted `O(1)` `EW`/`AU`/`ph2`/`ph4` pre-loop interval tightening, `tp_pen` memoization, and $\Phi_3$ multi-site charged CK forcing `Q(1)=0`). | Established the search architecture, killed $L=1$ ($d=37$), **disproved** the naive $r=2k+2$ formula for all $k \ge 29$, shaved ~10% wall-clock overhead across all modes, and forced `Q(1)=0` on 16–22% of surviving `B1` depth-1 slices. |
| **Fable** | `enum_q` **v0.4** + **v0.5 certified affine tail penalty** ([`docs/FABLE_OPTIMIZATION_RESULTS.md`](docs/FABLE_OPTIMIZATION_RESULTS.md)): unit-circle Toeplitz/Verblunsky bounds, Cohn–Kumar Energy-LP majorants, leaf factored AM-GM, and an $O(1)$ Cauchy–Schwarz dual least-squares penalty on the dropped energy-LP tail ($k = n+1 \dots 2n-1$). | **~45× fewer nodes at $t=10$** (`v0.4`), plus an additional **`2.1×–3.2×` fewer nodes / `2.0×–2.2×` faster wall clock** (`v0.5` tail penalty; `B10 d1 L4: 112.2M → 40.1M` nodes), cutting per-$t$ growth from ~39× to ~10× (804/804 trace −1 parity). |
| **GPT-6.3-Astra** | [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md), [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md), [`ASTRA-tree.md`](docs/ASTRA-tree.md), [`ASTRA-early.md`](docs/ASTRA-early.md), & [`ASTRA-branches.md`](docs/ASTRA-branches.md): exact prime-product criterion, **full $L=1$ uniqueness** (1 / 1 / 3 at $d\le 16, 38, 72$ with two new $d=72$ trace −3 units), direct degree bound $d > k^2/(2\log(k+1))$, centered-conjugate Blaschke theorem, exact residue-moment Stage-1 verifier, `B1` endpoint parity rule, `u=2..4` endpoint-first QR cut, depth-1..$t-1$ `B1` endpoint-dual, and **48 exact rational whole-branch $L$-caps** ($t=12\text{–}17$). | Proved full $L=1$ uniqueness of $P_2$ through $d=38$, **effectively solved Stage 1** (all 5,086 trace −2 survivors excluded in **9.3s**), delivered a **`4.3×–6.4×` node / `3.8×–5.5×` wall-clock speedup** on `B1` (`v0.6.1`) on top of `v0.5`, and unconditionally removed **78 of 263 tasks** (`25/75` `(t, L)` pairs) for $t=12\text{–}17$. |
| **Gemini** | `v0.4.1` SIMD/cache hot-loop speedup (`1.34×`), `v0.5` Fourier-minorant mass-moment prefix prune, C integration of Astra `v0.6`/`v0.6.1` + MUSE `v0.6.2`/`v0.6.3`, multi-cloud GCP + 3-region AWS Spot orchestration (`128 vCPUs`), lock-free S3 work-stealing queue (`cluster/s3_queue.py`), budget guards, and dual-cloud mobile dashboard. | Enabled low-cost multi-cloud Spot clearing (`t = 11` for `$0.62`, `t = 12` running across 128 vCPUs) with live dual-cloud sparklines, flashing progress segments, Bench & ETA view, and exact inline certification. |

---

## What We've Cleared Through Brute Force

### Trace −1
- **$d \le 15$ (all traces $\le -1$, units & non-units):** **100% cleared — 0 Pisot polynomials** ([`docs/trace-minus-1-proof/`](docs/trace-minus-1-proof/README.md)).
- **$d \le 16$ (units $|c_0|=1$, unconditional $L \ge 1$):** **290 / 290 tasks cleared** — 804/805 AM-GM simplices empty, uniquely recovering $P_1(z)$ ([`certificates/trace1_d16_certificate.json`](certificates/trace1_d16_certificate.json)).

### Trace −2 (Units $|c_0| = 1$, `caps_mode=certified`, exploration-grade `double` `enum_q`)
| Half-degree $t$ | Degree $d$ | Tasks Cleared | AM-GM Survivors | Valid Trace −2 Pisot |
| :--- | :--- | :--- | :--- | :--- |
| $L = 1$ (exact) | $d = 37$ | **Complete** (`Z[omega]` + LP) | 0 | **0** |
| $2 \le t \le 8$ | $6\text{–}20$ | **161 / 161** (100%) | 0 | **0** |
| $t = 9$ | $20\text{–}22$ | **26 / 26** (100%) | 29 | **0** (all excluded) |
| $t = 10$ | $22\text{–}24$ | **33 / 33** (100%) | 220 | **0** (all excluded; independently replicated in PR #2) |
| $t = 11$ | $24\text{–}26$ | **34 / 34** (100%, GCP Spot, `$0.62`) | 4,837 | **0** (all 4,837 excluded) |
| $t = 12$ | $26\text{–}28$ | Running across 128 vCPUs (GCP + 3 AWS regions, `v0.6.1`) | — | — |

*Scope notes:* $t \le 11$ (`254 / 254` tasks, **`5,086 / 5,086` survivors excluded**) closes **all unit degrees $d \le 25$** (plus `A11 d1` at $d = 26$). Non-units ($|c_0| \ge 2$) are a separate branch (`branch_b.py`); $L$-caps are conditional on `analysis/subagent1_cap_lp.py`. Pipeline modules: **Phase 1 `q_search.py`** (`enum_q.c` + `q_search_results.jsonl`) → **Phase 2 `pisot_solver.py`** (Astra exact verifier + LLL fallback).

---

## Documentation & Quick Start

- **Active Docs:** [`PLASTIC_SEED_AND_UPWARD_DESCENT.md`](docs/PLASTIC_SEED_AND_UPWARD_DESCENT.md) · [`ASTRA-branches.md`](docs/ASTRA-branches.md) · [`ASTRA-early.md`](docs/ASTRA-early.md) · [`ASTRA-tree.md`](docs/ASTRA-tree.md) · [`ASTRA-Round-2.md`](docs/ASTRA-Round-2.md) · [`ASTRA_ROUND2_BRIEF.md`](docs/ASTRA_ROUND2_BRIEF.md) · [`ASTRA_RESULTS.md`](docs/ASTRA_RESULTS.md) · [`Pisot-family-conjecture.md`](docs/Pisot-family-conjecture.md) · [`Pisot-prime-family-proof.md`](docs/Pisot-prime-family-proof.md) · [`trace-minus-1-proof/`](docs/trace-minus-1-proof/README.md) · [`FABLE_OPTIMIZATION_RESULTS.md`](docs/FABLE_OPTIMIZATION_RESULTS.md) · [`CLUSTER_PILOT.md`](docs/CLUSTER_PILOT.md)
- **Archive (Dead Ends & Old Handoffs):** [`docs/archive/README.md`](docs/archive/README.md)

```bash
# Build enum_q (v0.5) and run self-tests
bash cluster/build_linux.sh

# Run Astra's exact residue-moment verifier on the partial certificate (~4.5s)
python3 analysis/astra/verify.py certificates/trace2_partial_certificate.json

# Run trace -1 parity benchmark (420/420 exact parity)
cd muse-resume/pipeline && python3 bench_trace1.py
```
