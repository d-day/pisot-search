# The Plastic Constant Seed & Bottom-Up Peeling of the Negative-Trace Pisot Tower

**Status:** Exact algebraic/numerical verification for the prime-product family (`S = ∅` through `S = {2,3,5,7,…}`); speculative proof & search directions in §4.

## Attribution

This records who contributed each idea.

- **Drew (`d-day`):** Asked whether the minimal trace $-1$ polynomial $P_1$ is structurally linked to the **plastic constant** ($\rho^3 - \rho - 1 = 0$), proposed inverting the minimal-degree ladder to **start at large negative trace ($k = 6, \dots$) and recurse/iterate upward**, and proposed targeting an **even-$L$ / parity half-exclusion** across the lower-$L$ peak band.
- **GPT-6.3-Astra:** Derived the exact single-series Herglotz formula $F_S(z) = 2z - (2k+1) - 2E_S(z)$ in [`ASTRA-Round-2.md`](ASTRA-Round-2.md) §1 and proved full $L = 1$ uniqueness through $d = 38$.
- **MUSE:** Originated the Herglotz representation (`verdict.md`), certified $L$-cap LP, and general-$m$ prime-product optimality analysis ($r_* < 2k+2$ for $k \ge 29$).
- **Gemini:** Executed the exact SymPy upward prime-peeling computation (`S = {2,3,5,7} → {2,3,5} → {2,3} → {2} → ∅`), identifying the $\beta$/$\alpha$ root-collision bifurcation at $z = +1$ and establishing $P_\emptyset^*(-z) = -(z^3 - z - 1)$ as the exact $0$-prime seed of the tower.

---

## 1. Exact Upward Prime-Peeling Table

Removing primes one at a time gives a ladder of related polynomials.

From [`ASTRA-Round-2.md`](ASTRA-Round-2.md) §1, every member of the canonical prime-product family with prime set $S$ satisfies

$$T_S(z) = P_S^*(z) - P_S(z) = z(z-1)\prod_{p \in S}[p](z), \qquad F_S(z) = \frac{P_S^*(z) + P_S(z)}{T_S(z)} = 2z - \frac{2}{z} - \frac{1+z}{1-z} + \sum_{p \in S}\frac{1+z^p}{1-z^p},$$

with $P_S(z) = \tfrac{1}{2}(F_S(z) - 1)T_S(z)$ (normalized monic).

Starting at large negative trace (e.g. $k = 6$) and **peeling primes off $S$ upward** all the way to $S = \emptyset$ yields an exact, unified ladder:

| Rung ($r = \|S\|$) | Prime Set $S$ | Trace | Deg | Monic $P_S(z)$ | Roots outside $\|z\| = 1$ | Real root $\alpha \in (0, 1)$ |
|---:|---|---:|---:|---|---|---|
| $k = 6$ ($r=14$) | $\{2,3,\dots,43\}$ | $-6$ | $284$ | $P_6(z)$ | **1 real:** $\beta_6 \approx 7.000009$ | $\alpha_6 \approx 0.1667$ ($\approx 1/6$) |
| $k = 2$ ($r=6$) | $\{2,3,5,7,11,13\}$ | $-2$ | $38$ | $P_2(z)$ | **1 real:** $\beta_2 \approx 3.001387$ | $\alpha_2 \approx 0.4956$ ($\approx 1/2$) |
| $k = 1$ ($r=4$) | $\{2,3,5,7\}$ | $-1$ | $16$ | $P_1(z)$ *(McKee–Smyth)* | **1 real:** $\beta_1 \approx 2.015561$ | $\alpha_1 \approx 0.7739$ |
| $k = \tfrac12$ ($r=3$) | $\{2,3,5\}$ | $-\tfrac12$ | $10$ | $\tfrac12(2z^{10}+z^9-\dots+2)$ | **1 real:** $1.534765$ *(non-monic)* | $\alpha_{1/2} \approx 0.9435$ |
| **$k = 0$ ($r=2$)** | **$\{2, 3\}$** | **$0$** | **$6$** | **$z^6 - z^4 - z^3 + z + 1$** | **2 complex:** $\|r\| = 1.1662$ | **None (collided at $z = 1$)** |
| $k = -\tfrac12$ ($r=1$) | $\{2\}$ | $+\tfrac12$ | $4$ | $\tfrac12(2z^4 - z^3 - 2z^2 + z + 2)$ | 2 complex: $\|r\| = 1.1525$ | None |
| **$k = -1$ ($r=0$)** | **$\emptyset$** | **$+1$** | **$3$** | **$z^3 - z^2 + 1$** | **2 complex:** $\|r\| = 1.1510 = \sqrt{\rho}$ | **Real root at $-1/\rho$** |

### Exact Seed Identity ($S = \emptyset \Longleftrightarrow$ Plastic Constant)

At $S = \emptyset$ (zero primes):
$$F_\emptyset(z) = 2z - \frac{2}{z} - \frac{1+z}{1-z}, \qquad T_\emptyset(z) = z(z-1) \implies P_\emptyset(z) = z^3 - z^2 + 1.$$

Its reciprocal is $P_\emptyset^*(z) = z^3 - z + 1$, and substituting $z \mapsto -z$ gives:
$$P_\emptyset^*(-z) = -(z^3 - z - 1),$$
whose unique real root is the **plastic constant $\rho \approx 1.324717957$** (the smallest Pisot number, trace $0$, degree $3$).

Thus, the entire infinite prime-product family $\{P_k\}_{k \ge 1}$ is generated directly from the **inverted-negated plastic constant $z^3 - z^2 + 1$** by recursively dressing $T_\emptyset(z) = z(z-1)$ with cyclotomic prime factors $[2], [3], [5], [7], \dots$.

---

## 2. The Bottom-Up Limit ($k \to \infty$)

This looks at what the family tends to as the trace gets very negative.

Rewriting $F_{S_k}(x)$ in terms of the **all-primes universal series**
$$E_\infty(x) = \sum_{n \ge 2}(\omega(n) - 1)x^{-n} = x^{-6} + x^{-10} + x^{-12} + \dots$$
(where $\omega(n)$ is the number of distinct prime divisors of $n$) yields:
$$F_{S_k}(x) = \underbrace{\big(2x - 1 - 2E_\infty(x)\big)}_{F_\infty(x)} - 2k + 2\sum_{p \notin S_k}\frac{1}{x^p - 1}.$$

- **Why $x^{-6}$ is the universal leading error:** $6 = 2 \cdot 3$ is the first integer with $\omega(n) \ge 2$, so every $k \ge 1$ inherits the same $m^{-6}$ shift ($\beta_k \approx (k+1) + (k+1)^{-6}$, $\alpha_k^{-1} \approx k + k^{-6}$).
- **Bottom-up = vertical shift + prime peeling:** Starting from large $k$ (e.g. $k = 6$), every member is sampling the **same fixed analytic curve $F_\infty(x)$** shifted vertically by $-2k$, with missing primes $p > p_r$ contributing only an exponentially tiny tail $O(k^{-p_{r+1}})$.

---

## 3. The Root-Collision Bifurcation & Polytope Contraction

This describes what happens at the far end of the ladder.

Climbing **upward** ($k = 6 \to 5 \to \dots \to 1 \to \tfrac12 \to 0 \to -1$) produces two structural phenomena:

1. **Root collision at $z = +1$:** The exterior root $\beta_k \approx k+1$ descends toward $+1$ while Drew's centered interior root $\alpha_k \approx 1/k$ climbs outward toward $+1$ ($0.167 \to 0.496 \to 0.774 \to 0.943$).\
   Between $S = \{2,3,5\}$ and $S = \{2,3\}$ ($P_0(z) = z^6 - z^4 - z^3 + z + 1$), the two real roots **collide at $z = +1$ and split off the real axis** into a complex-conjugate pair outside $|z| = 1$.\
   That is why the tower ceases to be Pisot above $k = 1$ until $P \leftrightarrow P^*$ is flipped at $S = \emptyset$ (recovering the plastic constant).
2. **Contraction of the residue-mass polytope:** Going down ($k$ increasing) widens the lattice polytope of valid residue assignments around $P_k$, triggering non-uniqueness at $k = 3$ ($P_3, U_1, U_2$ straddling the center) and the $r_* < 2k+2$ phase transition at $k = 29$.\
   Going **up** contracts that polytope until it locks to a single rigid lattice point at $k = 2$ and $k = 1$ (inside $L = 1$).

---

## 4. Speculation: How This Can Help the Search & Proof Effort

> [!NOTE]
> The ideas below are **unproved research directions**, not established theorems.

### A. Upward "Peeling Descent" ($k = 2 \to k = 1$ Reduction)
Since $D(1) = 16$ and $L = 1$ uniqueness at $d \le 38$ are already established, the entire open problem for trace $-2$ units is ruling out **$L \ge 2$ at $d \le 37$**.
- Given a hypothetical minimal trace $-2$ Pisot unit $P$ with $L \ge 2$ and $D = P^* \pm P$, its Herglotz function $F_P(z) = (P^*+P)/(P^*-P)$ behaves like $\frac{2}{L}z - c + \dots$ near $\infty$.
- **Question for Astra/MUSE:** Can we define a **Herglotz peeling map** (removing a divisor $g \mid D$ or shifting the residue measure so trace moves $-2 \to -1$ while degree drops by $\deg g$) that forces any hypothetical $d \le 37$ trace $-2$ polynomial to either (i) descend to a forbidden $d \le 15$ trace $-1$ Pisot polynomial, or (ii) violate a **non-peelability obstruction** (e.g., all its irreducible factors of $D$ have high degree, which directly forces a massive discriminant/energy penalty in `enum_q`)?

### B. Why $L \ge 2$ Fights the Slope of $F_\infty(x)$ (Monic-Denominator Conjecture)
In the bottom-up formula, $L = 1$ gives $F_S(z) \sim 2z - (2k+1)$ — the **steepest possible linear slope ($2$)** at $\infty$, which maximally separates $\beta \approx k+1$ from the unit circle and gives the widest gap between $\beta$ and $\alpha^{-1}$.
- Increasing $L$ to $L \ge 2$ **flattens the leading slope to $2/L$** while simultaneously charging $(D + N)\log L$ in the AM-GM energy budget.
- **Conjecture:** No minimal-degree trace $-k$ Pisot unit can have $L \ge 2$.\
  Proving an analytic ceiling that closes $L \ge 2$ (complementing Astra's $L = 1$ uniqueness theorem) would settle both $D(2) = 38$ and uniqueness of $P_2$ without brute-forcing $t = 14\text{–}17$.

### C. Targeted Half-Exclusion via Parity ($2 \mid L$, Peak Band $L \in \{4, 6\}$)
Rather than pushing the global $L$-cap down uniformly from $L \le 11$ to $L = 1$ in one jump, Drew's parity suggestion attacks **50% of all remaining $L$ values** (even $L = 2, 4, 6, 8, \dots$) directly:
- For trace $-2$ ($c_{d-1} = 2$ even), $2 \mid L$ forces $c_1$ even, $H(z) \equiv z\tilde{H}(z) \pmod 2$, and $Q(2) \equiv Q(0) \pmod 2$.
- Feeding 2-adic residue/resultant floors at $\{-1, +1, \pm i\}$ conditioned on $2 \mid L$ into Astra's multi-charge energy framework (`ASTRA-branches.md`) could potentially close **$L = 4$ and $L = 6$** — eliminating roughly half of the peak-cost search band (`L = 4..7`) in one analytic cut.

### D. Practical Search Filter Spin-Off (`t = 13..15`)
In `enum_q.c`, every valid $L \ge 2$ unit must satisfy Astra's two-sided Schwarz–Pick Blaschke bound $C \le L / (L + (\beta - 1)^2(1 - \beta^{-2}))$ alongside the flattened Herglotz slope $2/L$.\
Testing whether the $L \ge 2$ survivors at `t = 11..13` systematically fail a coupled $(L, \beta, F_0)$ Herglotz-slope inequality (analogous to the $z = +1$ collision barrier in §3) is a cheap standalone experiment on our existing survivor dataset.
