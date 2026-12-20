# DESIGN Handoff Summary — Pisot Trace `-2` Search (`d-day/pisot-search`)

*Prepared 2026-12-20 for incoming AI sessions. Repository: `d-day/pisot-search` (`main` at `02c8a00`).*
*Note: A full timestamped conversation history (`docs/DESIGN_HISTORY.md`, 106 turns) exists locally on Drew's machine (excluded from git via `.gitignore`) if deeper context or historical timing comparisons are ever needed.*

---

## 1. Mathematical Goal & Current Proof Frontier
- **Conjecture:** $D(2) = 38$ — no irreducible monic Pisot polynomial of trace $-2$ exists for degree $d \le 37$, and $P_2(z)$ ($d = 38$) is minimal (and unique at $d = 38$).
- **Certified Empty:** All $t \le 11$ ($d \le 26$) are 100% certified empty (`0` valid Pisots).
- **In Progress:** `t = 12` ($d = 26\text{–}28$) is **~95% done** (`35+/38`, `0` valid Pisots); `t = 13` ($d = 28\text{–}30$) is **~20% done** (`9/43` done + `~116B` in-flight nodes, `0` valid Pisots). Total merged in `muse-resume/pipeline/q_search_results.jsonl`: `470+` tasks, `63,476+` survivors, `0` valid Pisots.

## 2. Engine Evolution (Currently `enum_q v0.8` + PGO)
All major speedups verified with **100% byte-for-byte Q parity**:
- **`v0.6` / `v0.6.1` (Astra PR #4–#6):** Odd Case B (`B1`) endpoint parity rule + 1D endpoint-first QR (`ep_on`) + endpoint-dual (`ed_cut`) → **4.3×–6.4× fewer nodes on `B1`**.
- **Astra PR #7 (`worker.py`):** Exact rational `ASTRA_EXCL_L` caps removing **78 of 263 tasks** across $t = 12\text{–}17$.
- **`v0.6.2` / `v0.6.3` (MUSE #1/#2):** Lifted `O(n)` `EW_n`/`AU_n`/`ph2`/`ph4` bases out of the `E` loop, tightened `[Emin, Emax]` pre-loop, depth-1 $\Phi_3$ multi-site charged CK forcing `Q(1) = 0` on `B1`.
- **`v0.7` (MUSE #3):** Zero-waste lexicographic frontier suspend/resume (`ENUM_Q_MAX_SEC` + `ENUM_Q_RESUME` / `RESUME_CURSOR` in `enum_q.c` + `q_search.py`), eliminating the >50% CPU loss from 120s timeout-splits.
- **Audit + PR #17 (`5f41b4e`, `91f629e`):**
  - `B5` (`ck_M_`): Fixed `tp_mem_` bank member selection (`M` closest to `2N` instead of broken index math) → **-15% nodes** on `B1`, **-7%** on `A1B0`.
  - `S5` (hoisted `log(Q0_max)`/`log(Q4_max)`), `B7` (`argv` validation), `B1` (`EnumError` on nonzero exit), `B2` (per-task quarantine in `worker.py` after 3 consecutive errors without killing healthy workers), `B3a` (mode-keyed `qcache` preventing `B0` from poisoning `A1`), `S7` (Maclaurin `e2cap`), `S8` (`_spec_key` cache), $O(1)$ append-only `surv_*.jsonl` sidecar.
  - **Backward-compatible `ENUM_Q_VERSION = 1`** (`st.get('enum_version', 1)`) so live checkpoints are never wiped on pull.
- **Perf Audit (`985a664`):** Adaptive 1-pass MGS (reorth only on norm drop), precomputed `inv_ipowL_`, cached `sw*rb`/`sw*rg`, Toeplitz gate (`lb_ck >= 0.80 * cur_F0`), 1 MB `setvbuf` (dropped per-line `fflush`), and 2-pass PGO + `-fno-math-errno` in `cluster/build_linux.sh`.
- **`v0.8` — PR #20 §1+§2 (`d83ae6f`, Hanna's proposal):** Rigorous Fincke–Pohst integer-lattice sphere decoding over `A_{n+1..t}` (`u <= 3`) + exact quadratic tail rows `k = n+1..2t-1` evaluated in `double` with certified error bounds and early exit, placed post-CK/ED/tail-whole. Measured **-38.8% nodes / -24.0% wall (1.32×)** on `A10 d1 L3` (`A1B0`) and **-21.9% nodes / -7.7% wall** on `B10 d1 L3` (`B1`) — **works on ALL 4 cases (`A0, A1, B0, B1`)** and grows with $t$.

## 3. Proven Dead Ends (Do NOT Revisit)
- **Narrow-range tail width-gating (`ENUM_Q_TP_MIN_W > 1`):** Net loss on `B1` and neutral/worse on `A1B0` (tail+EP saves Newton root-finding even on 1–3 candidates).
- **Astra mass-moment DFS below `L = 7`:** `+4%` wall for `-0.6%` nodes at `L = 5`.
- **`vb_levinson` to `double`:** Only `1.1%` of CPU in `gprof` (once per accepted node, not per candidate).
- **`A0` endpoint-dual (`z = +1`):** `ed_prunes = 0` because $c_1 < 0$.
- **`-ffast-math`:** Unsafe (breaks `1e-6`/`1e-9` prune margins and `isfinite` checks).
- **Box-constrained real tail QP:** Unconstrained minimizer is already inside box; only **integrality** bites.

## 4. Highest-Value Next Design Directions
1. **Joint `Q(0)·Q(4)` cap** (feeds `ext` in CK, Toeplitz, and whole-bound simultaneously — applies to `A0/A1/B0`).
2. **PR #20 §3 — Soft $\Phi_3$ charge at depth** (`Q(1) = 0` vs `|Q(1)| >= 1`, ~`0.5–0.7 log D`, cheap 1-variant add-on).
3. **Incremental `CN` caching along DFS** in `tp_build` (`tp_node_prepare` + `tp_build` is still ~40% of C CPU).
4. **Targeted $t = 17$ ($d = 36\text{–}38$) counterexample hunting:** See branch `t17-hunting-brief` (`docs/T17_COUNTEREXAMPLE_HUNTING_BRIEF.md`) — direct LLL/Boyd–Mossinghoff hunting, S-mode factored sweeps, low-`L` sweeps, plastic-seed perturbations.
5. **Mathematical discovery (`docs/PLASTIC_SEED_AND_UPWARD_DESCENT.md`):** Drew Day's upward prime-peeling shows $S = \emptyset$ yields the **plastic constant** $z^3 - z^2 + 1$, with a $\beta/\alpha$ root-collision bifurcation at $z = +1$ between $S=\{2,3,5\}$ and $S=\{2,3\}$.

## 5. Dashboard (`docs/dashboard.html`)
- Live at `https://d-day.github.io/pisot-search/dashboard.html` (GitHub Pages from `main/docs/`).
- Features: 4-cluster live KPIs, overlapping GCP/AWS sparklines, coverage heatmap (fixed desktop `prefers-reduced-motion` glow in `51d115e`), coverage-by-half-degree bar (fixed `Math.max` shard merge in `4f25264`), ETA/cost table, survivor funnel.
