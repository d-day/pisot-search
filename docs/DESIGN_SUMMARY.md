# DESIGN Handoff Summary — Pisot Trace `-2` Search (`d-day/pisot-search`)

> **Historical snapshot (2026-12-20).**\
> Proof progress and next-step notes below are from 2026-12-20.\
> For the current frontier, active cuts, and job commands, read [`README.md`](../README.md), [`RESEARCH_QUICKSTART.md`](RESEARCH_QUICKSTART.md), [`CUTS_AND_EXCLUSIONS.md`](CUTS_AND_EXCLUSIONS.md), and [`FABLE_REVIEW.md`](FABLE_REVIEW.md).

*Prepared 2026-12-20 for incoming AI sessions.\
Repository: `d-day/pisot-search` (`main` at `02c8a00`).*\
*Note: Full timestamped conversation histories (`docs/DESIGN_HISTORY.md`, 106 turns from `1a429f4a`; and `docs/DESIGN_HISTORY_2.md`, 30 turns from original session `05b6c72d`) exist locally on Drew's machine (excluded from git via `.gitignore`) if deeper context or historical timing comparisons are ever needed.*

---

## 1. Mathematical Goal & Current Proof Frontier

This says what the project is trying to prove, and how far it had got.

- **Conjecture:** $D(2) = 38$ — no irreducible monic Pisot polynomial of trace $-2$ exists for degree $d \le 37$, and $P_2(z)$ ($d = 38$) is minimal (and unique at $d = 38$).
- **General Prime-Recurrence Conjecture Refuted ($k \ge 29$):** The original formula $D(k) = 3 + \sum_{j=1}^{2k+2}(p_j - 1)$ was disproved in the original session (`05b6c72d`) via exact Herglotz closed form $F(z) = -2/z + 2z + \sum_{j=1}^r \frac{1+z^{p_j}}{1-z^{p_j}} - m\frac{1+z}{1-z}$ ($r+m$ odd, $\sum 1/p_j > m$): at $r=59, m=2$ ($\sum 1/p_j = 2.00235 > 2$), this yields an irreducible Pisot unit of trace $-29$ and degree $7{,}362 < 7{,}642 = d_{29}$.
- **$L = 1$ Units Proved Impossible for $d \le 37$:** Exhaustive cyclotomic AM-GM kills all $c_0 = +1, L = 1$ for $d \le 37$ (unique survivor at $d = 38$: $[2][3][5][7][11][13]$), and exact $\mathbb{Z}[\omega]$ integrality at $\omega = e^{2\pi i/3}$ ($\omega S'(\omega) = 1-\omega \implies 2r_\omega \ge 2$) kills the sole $c_0 = -1, L = 1$ survivor at $d = 37$ (`LB = 7.680 > 7.0`).
- **Certified Smyth LP $L$-Caps (`analysis/subagent1_cap_lp.py`):** 39-polynomial strict-convexity Smyth LP + mod-2 resultant theorem caps $L \le 14$ ($c_0=+1$) and $L \le 15$ ($c_0=-1$) for $d \le 37$.
- **Certified Empty:** All $t \le 11$ ($d \le 26$) are 100% certified empty (`0` valid Pisots).
- **In Progress:** `t = 12` ($d = 26\text{–}28$) is **~95% done** (`35+/38`, `0` valid Pisots); `t = 13` ($d = 28\text{–}30$) is **~20% done** (`9/43` done + `~116B` in-flight nodes, `0` valid Pisots).\
  Total merged in `muse-resume/pipeline/q_search_results.jsonl`: `470+` tasks, `63,476+` survivors, `0` valid Pisots.

## 2. Engine Evolution (Currently `enum_q v0.8` + PGO)

This is the history of how the search program got faster.

All major speedups verified with **100% byte-for-byte Q parity** (anchored by the 222-task trace $-1$ `bench_trace1.py` 420/420 survivor gate):
- **`v0.1`–`v0.3` (Original Session `05b6c72d`):**
  - Ledger-compatible in-tree `whole_lb` (Schur–Hermite + exact Schur 1918 $[0,4]$ discriminant cap), exact `__int128` $w = 4-y$ & $u = 2-y$ tail bounds, exact `n = t` algebraic leaf discriminant $\operatorname{disc}(f) = t^t \prod |h(r_i) + c|$ with zero leaf root-finding, and `F₀`-coupled `Q(0)`/`Q(4)` integer floors (`ENUM_Q_MODE` + `ENUM_Q_TRACE=1`).
  - Continuous `FIRST_COMPLETED` work-stealing dispatch + twin-safe weighted `--shard` in `worker.py`, `pending_atomic` silent-completion bugfix in `stage2.py`, 3-member Pareto Smyth `factor_branch.py` (`t_rem == 0, L_rem >= 1` content fix), and `stage1_lll.py` LLL + interval branch-and-bound Stage-1 certifier (eliminates AM-GM survivors in ~0.2s each; recovers `d16A` in 1.6s).
- **`v0.6` / `v0.6.1` (Astra PR #4–#6):** Odd Case B (`B1`) endpoint parity rule + 1D endpoint-first QR (`ep_on`) + endpoint-dual (`ed_cut`) → **4.3×–6.4× fewer nodes on `B1`**.
- **Astra PR #7 (`worker.py`):** Exact rational `ASTRA_EXCL_L` caps removing **78 of 263 tasks** across $t = 12\text{–}17$.
- **Root-bound caps (`worker.py`, `analysis/root_caps/`):** `ROOT_EXCL_L` lowers Astra's thresholds by one or two values of $L$ at $t = 14\text{–}17$, removing **15 more tasks** (93 of 263).\
  Computed, not reviewed.
- **Root-coordinate closures (`worker.py`, `analysis/root_coordinate_cuts/`):** `COORD_EXCL_L` removes **14 more tasks** at $t = 14\text{–}15$ (107 of 263), for Pisot units only.\
  Computer-assisted.
- **`v0.6.2` / `v0.6.3` (MUSE #1/#2):** Lifted `O(n)` `EW_n`/`AU_n`/`ph2`/`ph4` bases out of the `E` loop, tightened `[Emin, Emax]` pre-loop, depth-1 $\Phi_3$ multi-site charged CK forcing `Q(1) = 0` on `B1`.
- **`v0.7` (MUSE #3):** Zero-waste lexicographic frontier suspend/resume (`ENUM_Q_MAX_SEC` + `ENUM_Q_RESUME` / `RESUME_CURSOR` in `enum_q.c` + `q_search.py`), eliminating the >50% CPU loss from 120s timeout-splits.
- **Audit + PR #17 (`5f41b4e`, `91f629e`):**
  - `B5` (`ck_M_`): Fixed `tp_mem_` bank member selection (`M` closest to `2N` instead of broken index math) → **-15% nodes** on `B1`, **-7%** on `A1B0`.
  - `S5` (hoisted `log(Q0_max)`/`log(Q4_max)`), `B7` (`argv` validation), `B1` (`EnumError` on nonzero exit), `B2` (per-task quarantine in `worker.py` after 3 consecutive errors without killing healthy workers), `B3a` (mode-keyed `qcache` preventing `B0` from poisoning `A1`), `S7` (Maclaurin `e2cap`), `S8` (`_spec_key` cache), $O(1)$ append-only `surv_*.jsonl` sidecar.
  - **Backward-compatible `ENUM_Q_VERSION = 1`** (`st.get('enum_version', 1)`) so live checkpoints are never wiped on pull.
- **Perf Audit (`985a664`):** Adaptive 1-pass MGS (reorth only on norm drop), precomputed `inv_ipowL_`, cached `sw*rb`/`sw*rg`, Toeplitz gate (`lb_ck >= 0.80 * cur_F0`), 1 MB `setvbuf` (dropped per-line `fflush`), and 2-pass PGO + `-fno-math-errno` in `cluster/build_linux.sh`.
- **`v0.8` — PR #20 §1+§2 (`d83ae6f`, Hanna's proposal):** Rigorous Fincke–Pohst integer-lattice sphere decoding over `A_{n+1..t}` (`u <= 3`) + exact quadratic tail rows `k = n+1..2t-1` evaluated in `double` with certified error bounds and early exit, placed post-CK/ED/tail-whole.\
  Measured **-38.8% nodes / -24.0% wall (1.32×)** on `A10 d1 L3` (`A1B0`) and **-21.9% nodes / -7.7% wall** on `B10 d1 L3` (`B1`) — **works on ALL 4 cases (`A0, A1, B0, B1`)** and grows with $t$.

## 3. Proven Dead Ends (Do NOT Revisit)

These ideas were tried and did not help.

- **Narrow-range tail width-gating (`ENUM_Q_TP_MIN_W > 1`):** Net loss on `B1` and neutral/worse on `A1B0` (tail+EP saves Newton root-finding even on 1–3 candidates).
- **Astra mass-moment DFS below `L = 7`:** `+4%` wall for `-0.6%` nodes at `L = 5`.
- **`vb_levinson` to `double`:** Only `1.1%` of CPU in `gprof` (once per accepted node, not per candidate).
- **`A0` endpoint-dual (`z = +1`):** `ed_prunes = 0` because $c_1 < 0$.
- **`-ffast-math`:** Unsafe (breaks `1e-6`/`1e-9` prune margins and `isfinite` checks).
- **Box-constrained real tail QP:** Unconstrained minimizer is already inside box; only **integrality** bites.

## 4. Highest-Value Next Design Directions

These are the ideas thought most worth trying next.

1. **Joint `Q(0)·Q(4)` cap** (feeds `ext` in CK, Toeplitz, and whole-bound simultaneously — applies to `A0/A1/B0`).
2. **PR #20 §3 — Soft $\Phi_3$ charge at depth** (`Q(1) = 0` vs `|Q(1)| >= 1`, ~`0.5–0.7 log D`, cheap 1-variant add-on).
3. **Incremental `CN` caching along DFS** in `tp_build` (`tp_node_prepare` + `tp_build` is still ~40% of C CPU).
4. **Targeted $t = 17$ ($d = 36\text{–}38$) counterexample hunting:** See branch `t17-hunting-brief` (`docs/T17_COUNTEREXAMPLE_HUNTING_BRIEF.md`) — direct LLL/Boyd–Mossinghoff hunting, S-mode factored sweeps, low-`L` sweeps, plastic-seed perturbations.
5. **Mathematical discovery (`docs/PLASTIC_SEED_AND_UPWARD_DESCENT.md`):** Drew Day's upward prime-peeling shows $S = \emptyset$ yields the **plastic constant** $z^3 - z^2 + 1$, with a $\beta/\alpha$ root-collision bifurcation at $z = +1$ between $S=\{2,3,5\}$ and $S=\{2,3\}$.

## 5. Dashboard (`docs/dashboard.html`)

This is the web page that shows the search as it runs.

- Live at `https://d-day.github.io/pisot-search/dashboard.html` (GitHub Pages from `main/docs/`).
- Features: 4-cluster live KPIs, overlapping GCP/AWS sparklines, coverage heatmap (fixed desktop `prefers-reduced-motion` glow in `51d115e`), coverage-by-half-degree bar (fixed `Math.max` shard merge in `4f25264`), ETA/cost table, survivor funnel.
