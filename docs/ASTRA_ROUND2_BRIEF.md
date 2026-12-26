# Round-2 Research Brief for GPT-6.3-Astra

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

*Prepared: 2026-12-19 | Repository base: `main` at `e480efc`*  
*Principal Investigator & Attribution: Drew (`d-day`)*

---

## 0. Current Repository State (Since `a2f7fb6`)

Before diving into the new targets, here is what has landed since your Round-1 review ([`ASTRA_RESULTS.md`](ASTRA_RESULTS.md)):

1. **`t = 11` (`d = 24–26`, units $|c_0|=1$) is 100% cleared on GCP Spot (`$0.62` total, `31.47B` nodes):**
   - All **34 / 34** `t = 11` tasks completed; **`4,837 / 4,837` AM-GM survivors certified EMPTY** (the 8 hardest cases that timed out in LLL were solved in `5.31s` total by your exact verifier `analysis/astra/verify.py`, now wired directly into `pisot_solver.py`).
   - Cumulative unit coverage through `t <= 11`: **`254 / 254` tasks complete, `5,086 / 5,086` survivors EMPTY, `0` valid trace −2 Pisot units through degree $d = 25$** (plus `A11 d1` at $d = 26$). Regenerated certificate: [`certificates/trace2_partial_certificate.json`](../certificates/trace2_partial_certificate.json).
2. **Fable's `v0.5` certified affine tail penalty is merged & verified (`eae241d`):**
   - In [`muse-resume/pipeline/enum_q.c`](../muse-resume/pipeline/enum_q.c), Fable added an $O(1)$ per-candidate Cauchy–Schwarz dual least-squares penalty on the previously dropped Cohn–Kumar tail ($k = n+1 \dots 2n-1$) using the exact affine relation $c_k = c_k^{(p)} - k\sum_{j=p+1}^k a_j h_{k-j}$ ($1/\hat{A}_p = \sum h_m x^m$).
   - Independently verified via [`analysis/parity_tail.py`](../analysis/parity_tail.py): **63/63 tasks, 100,145 Q lines 100% identical** (`184.7M → 75.8M` nodes = **`2.44×`**, `B10 d1 L4` `2.7×` nodes / `1.9×` wall, `B11 d1 L2` `3.0×` nodes / `2.0×` wall; `P1`, `P2 d=38`, `Sub2 L=2 d=36` controls all preserved).
   - Combined with `v0.4.1` SIMD and a Fourier-minorant version of your §5 mass-moment prune (auto-enabled for `L >= 7`, `1.5×` nodes), `t = 12` now projects to ~`$3–$4` on GCP Spot.
3. **Pipeline renamed for clarity (zero backwards numbering):**
   - Phase 1 (Denominator Search): `q_search.py`, `q_search_results.jsonl`, `q_search_checkpoint/` (formerly `stage2*`).
   - Phase 2 (Pisot Solver): `pisot_solver.py` (formerly `stage1_lll.py`, now running `analysis/astra/verify.py` first).
4. **Ruled-out dead ends archived in git tag `archive-2026-12` (`docs/archive/README.md`):**
   - `S`-mode fixed-factor branching (`8.43M → 11.14M` nodes), Lagrange dual-basis prefix clipping (`1.04×` nodes, slower wall), and bottom-up `Q(1+v)` enumeration with `n=1` Bernstein–Cauchy bounds (`2.2M` depth-2 pairs vs `534` in `v0.4.1`). Please do not spend time on these.

### Attribution of Principal-Investigator Observations (`d-day`)
Please preserve attribution to **Drew (`d-day`)** for the following original observations if any of them lead to proved results:
- The prime-product recurrence and near-integer root phenomenon $\beta_k - (k+1) \sim (k+1)^{-6}$ ([`Pisot-family-conjecture.md`](Pisot-family-conjecture.md)).
- The **centered interior root vs. Case-B contrast** (Direction 1 below): observing that our negative-trace prime-product Pisot units always carry a lone centered real root deep inside the unit circle while the remaining $d-2$ conjugates sit on an outer shell — and contrasting this with Drew's degree-17 trace −1 example, which lacks a lone centered root.
- The `t <= 11` survivor forensics (`|Q(1)| = 1` holding on `99.63%` of all `4,837` `t = 11` survivors, softening gently to `Q(1) ∈ {-1, 0, 1, 2}`, and the sterile `L >= 7` compute peak).

---

## 1. Priority Target 1 — Exploiting the Centered Interior Root & Blaschke Factor $C^2$ in §3

**Observation (Drew / `d-day`):**  
Unlike typical Pisot numbers (and unlike Drew's degree-17 trace −1 example), our minimal-degree negative-trace prime-product witnesses $P_1, P_2, P_3$ all exhibit a striking interior-root geometry: **$d - 2$ conjugates hug the outer shell near $|z| = 1$, while a single real positive root $\alpha_0$ sits deep inside the unit circle:**

| Witness | Degree $d$ | $\beta$ | Lone centered root $\alpha_0$ | Remaining $d-2$ shell moduli | Single-root Blaschke factor $\left|\frac{b-\alpha_0}{1-b\alpha_0}\right|^2$ ($b=1/\beta$) |
| :--- | ---: | ---: | ---: | :--- | ---: |
| $P_1$ ($k=1$) | 16 | `2.01556` | **`0.77393`** | `[0.9272, 0.9909]` | `0.206` (`4.9×` penalty) |
| $P_2$ ($k=2$) | 38 | `3.00139` | **`0.49601`** ($\approx 1/2$) | `[0.9535, 0.9986]` | **`0.038`** (**`26×` penalty**) |
| $P_3$ ($k=3$) | 72 | `4.00025` | **`0.33318`** ($\approx 1/3$) | `[0.9802, 0.9996]` | **`0.0082`** (**`120×` penalty**) |

**Exact mechanism & Case-A vs. Case-B boundary:**
- For **every Case-A unit** ($P(0) = +1$, $P(1) < 0$), the Intermediate Value Theorem *guarantees* a real root $\alpha_0 \in (0, 1)$. Because $\prod_{i=1}^{d-1} |\alpha_i| = 1/\beta$, if the remaining $d-2$ roots stay near the unit circle, $\alpha_0$ must sit near $1/\beta$.
- For **Case-B units** ($P(0) = -1, P(1) < 0$) and **non-units** ($|P(0)| \ge 2$), no root in $(0, 1)$ is forced — consistent with Drew's degree-17 trace −1 example, where the $|P(0)|/\beta$ product spreads across the shell instead.

**Direct hook into your §3 identity ([`ASTRA_RESULTS.md`](ASTRA_RESULTS.md) §3):**
$$1 \le |\operatorname{Res}(P, P^*)| = \beta^{2d} \cdot \underbrace{\prod_{i=1}^{d-1} \left|\frac{b - \alpha_i}{1 - b\alpha_i}\right|^2}_{C^2 \;<\; 1} \cdot \exp\!\left(-\sum_{n \ge 1} \frac{(u_n + b^n)^2}{n}\right), \qquad b = \frac{1}{\beta}.$$

In Round 1 you dropped $C^2 < 1$ and all $n \ge 2$ terms, giving $d > \frac{(k+\beta-\beta^{-1})^2}{2\log\beta}$. Yet for units ($\prod |\alpha_i| = b$), there is an **unavoidable tradeoff**:
- Either an interior root sits near $b = 1/\beta$ (crushing $C^2$, e.g. $26\times$ on $P_2$, $120\times$ on $P_3$), **or**
- Many roots pull inward away from the unit circle, contracting $\sum |\alpha_i|^2$ and constraining the higher power sums $u_2, u_3, \dots$

**Questions for Astra:**
1. Can we derive a **joint lower bound on $-\log C^2 + \sum_{n \ge 1} \frac{(u_n + b^n)^2}{n}$** under $\prod |\alpha_i| = |P(0)|/\beta$ (both generally, and specifically for Case A where a real root $\alpha_0 \in (0, 1)$ is guaranteed)?
2. Does combining $C^2$ with $n = 2, 3, \dots$ (and/or $|P(1)| \ge 1$, $|P(-1)| \ge 1$) significantly tighten the all-Pisot degree lower bound toward $D(2) = 38$, or sharply narrow the allowed $(\beta, |P(0)|)$ window?

---

## 2. Priority Target 2 — Cohn–Kumar-Coupled $L$-Caps (Killing the Sterile High-$L$ Compute Peak)

Our complete `t = 11` data (`31.47B` nodes, `63.05` CPU-hrs) reveals a massive mismatch between where compute is spent and where AM-GM survivors actually live:

| $L$ at `t = 11` | Nodes (`v0.4.1`) | % of Compute | AM-GM Survivors | Valid Pisot |
| :--- | ---: | ---: | ---: | ---: |
| `L = 2` | `911.7M` | `2.9%` | `5` | `0` |
| `L = 3` | `303.2M` | `1.0%` | `663` | `0` |
| `L = 4` | `2,155.3M` | `6.8%` | `2,973` | `0` |
| `L = 5` | `6,290.2M` | `20.0%` | `1,189` | `0` |
| `L = 6` | `9,686.5M` | `30.8%` | `7` | `0` |
| **`L = 7..10`** | **`12,120.8M`** | **`38.5%`** | **`0`** | **`0`** |

- **`L = 6..10` consumed `69.3%` of all `t = 11` compute** for just `7 / 4,837` survivors (`0.14%`), and **`L >= 7` (`38.5%` of compute) was 100% sterile**.
- Meanwhile, `analysis/subagent1_cap_lp.py` currently derives $L$-caps solely from Smyth's measure LP — completely ignoring Fable's Cohn–Kumar energy-LP bound (and the new affine tail penalty).

**Question for Astra:**
Can we couple Fable's Cohn–Kumar energy bound (or a direct analytic inequality in $L, t, k$) into the $L$-cap derivation to rigorously cut `L_max(case, d)` by 2–4 across `t = 12..17` — eliminating `40%–70%` of the brute-force search *before* `enum_q` runs?

---

## 3. Priority Target 3 — Trace −2 Uniqueness at $d = 38$ & Non-Prime-Product Structure

In Round 1 you proved that within the prime-product class $P^* - P = z(z-1)\prod_{p \in S}[p]$, the minimizer counts at traces $-1, -2, -3$ are **1, 1, 3** (uniqueness holds at $k = 1, 2$ and breaks at $k = 3$ with two new irreducible $d = 72$ units $U_1, U_2$).

**Question for Astra:**
1. Can your residue-mass / finite norm inequality (`ASTRA_RESULTS.md` §1–§2) be extended to **non-prime-product denominators** (e.g. $L = 1$ with composite cyclotomic factors, or $L \ge 2$ at $d = 38$) to test whether $P_2(z)$ is unique at $d = 38$, or to hunt for a non-prime-product / non-unit counterexample at $d \le 37$?
2. Given that AM-GM false-positive survivors are growing ~`22×` per `t` (`29 → 220 → 4,837` at `t = 9, 10, 11`, with `max(F0 - LB)` widening from `0.15 → 0.32`), is there a cheap **analytic or leaf-level strengthening** of the AM-GM filter that kills these `L = 3..5` false positives before Phase 2?

---

## Goal Reminder

We are **not** just chasing incremental constant-factor speedups — we want to:
1. Explore the near-integer recurrence ($\beta_k - (k+1) \sim (k+1)^{-6}$) and understand what makes it rigid at $k = 1, 2$ and flexible at $k = 3$.
2. Settle **$D(2) \stackrel{?}{=} 38$** and **uniqueness of $P_2$ at $d = 38$** (either by proof or counterexample).
3. Crush the computational complexity of `q_search` / `pisot_solver` until the mathematical obstruction becomes clear enough for a general theorem.
