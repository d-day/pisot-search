# Targeted Counterexample Hunting at $t = 17$ ($d = 36\text{–}38$) — Handoff Brief

*Prepared for handoff, 2026-12-20. Problem & research direction: Drew Day.*
*Repository: `d-day/pisot-search` (`main` at `fd4e5c2`, `enum_q v0.8` + PGO).*

---

## 1. Context & Goal

We are testing the conjecture $D(2) = 38$: that no irreducible monic Pisot polynomial of trace $-2$ exists with degree $d \le 37$, and that the known degree-$38$ polynomial $P_2(z)$ is minimal (and unique at $d = 38$).

- **Exhaustive proof frontier (`enum_q v0.8`):** `t <= 11` ($d \le 26$) is 100% certified empty (`0` valid Pisots); `t = 12` ($d = 26\text{–}28$) is nearly complete (`29+/38`); `t = 13` ($d = 28\text{–}30$) is underway on our 128-vCPU cluster.
- **Why not blind sampling at $t = 17$ ($d = 36\text{–}38$)?** The full $Q$-enumeration tree at $t = 17$ has $\sim 10^{15}\text{–}10^{20}$ nodes, while any counterexample is an isolated lattice point (like $P_2(z)$). Uniform random sampling of $Q(y)$ has near-zero hit probability.
- **Goal of this handoff:** Design and run **targeted counterexample hunters** at $d \in \{36, 37\}$ (and uniqueness checks at $d = 38$) that focus strictly on the razor-thin pockets where negative-trace Pisot polynomials actually live.

---

## 2. Four High-ROI Hunting Strategies

### Strategy 1 — Low-$L$ (`L = 2, 3`) + `F0 ∈ [0.4, 2.0]` Sweet-Spot Sweeps
Across all empirical runs ($t = 8 \dots 13$), nearly all AM-GM survivors cluster at small leading coefficient $L \in \{2, 3\}$ and $F_0 \in [0.4, 2.0]$ (where `q_search.py` already prioritizes `E1`).
- **Action:** Run `enum_q` (`v0.8`, with `ENUM_Q_LAT=1`, `ENUM_Q_LAT_U=3`) on `(case, delta)` at $t = 17$ ($d \in \{36, 37\}$) restricted to:
  - `L = 2` (full sweep — dramatically smaller than `L = 5..10`), and
  - `L = 3` restricted to the narrow `E1` band with $F_0 \in [0.4, 2.0]$.
- **Existing hooks:** `muse-resume/pipeline/q_search.py` (`_e1_F0`, `run_spec_isolated`) and `muse-resume/pipeline/enum_q.c` (`elo`/`ehi` CLI ranges).

### Strategy 2 — Factored / S-Mode Exhaustive Sweeps (`Q = h_S · Q_rem`)
Minimal-degree negative-trace Pisots and near-misses frequently carry small cyclotomic/Salem factors in their auxiliary polynomial $Q(y)$ (or sit near prime-product factorizations). Fixing a factor $h_S = \prod_{m \in S} h_m$ drops the enumeration degree from $t = 17$ down to $t_{\text{rem}} = t - \deg(h_S) \in [10, 13]$, which is **exhaustively tractable in minutes to hours** with our existing C engine!
- **Action:** Enumerate subsets $S$ of small cyclotomic $y$-factors ($\Phi_3, \Phi_4, \Phi_5, \Phi_6, \Phi_7, \Phi_8, \Phi_9, \Phi_{10}, \Phi_{12}$) with $\deg(h_S) \in [4, 7]$ using `enum_q`'s built-in S-mode (`ENUM_Q_S` / `ENUM_Q_F` in `muse-resume/pipeline/enum_q.c`), then pass all surviving $Q = h_S \cdot Q_{\text{rem}}$ through `pisot_solver.certify_Q_simplex()`.
- **Bonus:** Even if empty, these runs immediately produce rigorous certified exclusions for entire factored strata at $t = 17$.

### Strategy 3 — Direct LLL / Boyd–Mossinghoff / Schur–Cohn Hunting (No $Q$-Tree)
Tree enumeration is built for *proofs*; direct lattice/heuristic search is orders of magnitude stronger for *finding* counterexamples at $d = 36\text{–}38$:
- **Method A (LLL on target $\beta$ & power sums):** Fix $d \in \{36, 37\}$, $a_1 = +2$ (trace $-2$), and sweep target Pisot root $\beta \in (1.05, 2.60)$ (or $\beta$ near $\beta(P_2)$). Construct a weighted lattice enforcing:
  1. $P(z) = z^d + 2 z^{d-1} + a_2 z^{d-2} + \dots + a_d \in \mathbb{Z}[z]$,
  2. $P(\beta) = 0$ (high weight), and
  3. small $L^2$ norm on the unit circle $\frac{1}{2\pi} \int_0^{2\pi} |P(e^{i\theta}) / (e^{i\theta} - \beta)|^2 d\theta$ (which forces the $d - 1$ conjugate roots toward $|z| < 1$ via Parseval/Schur–Cohn!).
  Run LLL/BKZ (`fplll` or improved `pisot_solver.py` LLL) and filter short vectors by exact root-counting.
- **Method B (Simulated annealing / tabu search on Schur–Cohn / Mahler measure):** Initialize at a low-measure trace-$-2$ polynomial of degree $d \in \{36, 37\}$ (e.g., from $P_2(z)$ divided/truncated or from random small-coefficient polynomials with $a_1 = 2$) and minimize $\max_{|\alpha| \neq \beta} |\alpha|$ (or the number of roots outside the unit disk + excess modulus) over integer coefficient moves $\pm 1$.
- **Why this works:** This is the classic Smyth / Boyd / Mossinghoff paradigm that routinely discovers record small-measure and negative-trace polynomials at $d = 40+$.

### Strategy 4 — Prime-Product / Plastic-Seed Perturbations
Building on [PLASTIC_SEED_AND_UPWARD_DESCENT.md](PLASTIC_SEED_AND_UPWARD_DESCENT.md) (Drew Day's upward-descent observation connecting the prime-product table down to the plastic constant seed $z^3 - z^2 + 1$):
- **Action:** Take $P_2(z)$ ($d = 38$) and its sister rungs / prime-product relatives, form degree-$36$ and degree-$37$ projections (via Padé / Laurent truncation / dividing out a linear or quadratic factor and rounding), and run dense local LLL / coordinate-descent neighborhood search in $\mathbb{Z}[z]$ with fixed trace $-2$.

---

## 3. Mandatory Verification Gate (Zero False Positives)

Any candidate polynomial $P(z) = z^d + 2 z^{d-1} + \dots + a_d \in \mathbb{Z}[z]$ flagged by any hunter **must** pass all 5 checks before reporting:
1. **Exact integer monic polynomial** with $a_1 = +2$ (trace $= -2$) and $a_d \neq 0$.
2. **Irreducible over $\mathbb{Z}[z]$** (via `sympy.factor_list`, or if reducible, check whether its unique Pisot factor still has trace $\le -2$ and degree $\le 37$!).
3. **Exact root separation (Schur–Cohn / Cohn–Marden / Sturm + 100-digit `mpmath.polyroots`):**
   - Exactly **one** root $\beta$ with $|\beta| > 1$ (real, $\beta > 1$).
   - All remaining $d - 1$ roots strictly inside $|z| < 1 - \varepsilon$ (verify zero roots on $|z| = 1$ via $\gcd(P(z), z^d P(1/z)) = 1$).
4. **Degree check:** $d \le 37$ (counterexample to $D(2) = 38$) or $d = 38$ with $P(z) \neq P_2(z)$ (counterexample to uniqueness of $P_2$).
5. **Reproducible artifact:** Save exact coefficient vector, $\beta$ to 50 digits, $\max_{j \ge 2} |\alpha_j|$, and a standalone verification script.

---

## 4. Suggested Execution Order for Tomorrow's Session

1. **Quick win (30 min):** Build a standalone Python/C prototype for **Strategy 3A (LLL on weighted $P(\beta)=0$ + unit-circle $L^2$ norm)** and test that it **rediscovers $P_1(z)$ ($d=17$, trace $-1$) and $P_2(z)$ ($d=38$, trace $-2$)** as a sanity check!
2. **Run Strategy 3A + 3B** across $d = 36, 37$ (and $d = 38$ excluding $P_2$).
3. **Run Strategy 2 (S-mode)** for top small cyclotomic subsets $S$ at $t = 17$ using the existing `enum_q` binary.
4. **Run Strategy 1 (`L = 2` at $t = 17$)** if time/cores permit.
