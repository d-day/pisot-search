# Survivor certification budgets: data and solution

Every AM-GM survivor must be settled (`EMPTY` or `FOUND`) before its row can be certified (`cluster/certify_rows.py`).\
Data gathered `2026-12-22` on `aws-east2` from S3 done records, committed ledger, `recert_results.jsonl`, and `astra_probe.py` (raw files in `analysis/survivor_budgets/`).

## Terms

These verification terms appear across the budget tables and Fable's solution below.

| Term | Meaning |
| :--- | :--- |
| Inline check | `pisot_solver.certify_Q_simplex` run during search: Astra exact walk (capped at 2,000 prefixes), then exact LLL branch-and-bound. |
| Recheck (`recertify.py`) | Offline retry of `BUDGET_EXCEEDED` survivors with larger node budgets (2M, then 20M). |
| Leftover polynomial | Complete candidate polynomial $P$ remaining when Astra's walk finishes at full depth without hitting its cap. |
| Schur–Cohn recursion | Exact integer test (`verify.outside`) counting how many roots of $P$ lie outside the unit circle. |

## 1. Budget needed per survivor (`t = 9..13`)

Inline checks settle 99.76% of all survivors; no survivor has ever been `FOUND`.\
Among rechecked survivors, 97% settle under 1M nodes (~6 s fixed cost), while 20M settles only 5 of 28 (18%, ~3 min each) and fails on every `A δ1 L2` survivor.

| Settled by | `t=9` | `t=10` | `t=11` | `t=12` | `t=13` | Total |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Inline (`<= 50k`) | 29 | 220 | 4,832 | 51,449 | 414,332 | 470,862 (99.76%) |
| Recheck at 2M | — | — | 5 | 17 | 1,035 | 1,057 |
| Recheck at 20M | — | — | — | 2 | 3 | 5 |
| **Undecided after 20M** | — | — | — | **3** | **20** | **23** |
| Waiting for 20M pass | — | — | — | — | 82 | 82 |

### Nodes used by successful rechecks

| Nodes used | Survivors | Median (s) | p90 (s) | Max (s) |
| :--- | :--- | :--- | :--- | :--- |
| `< 50k` | 5 | 0.1 | 1.1 | 1.1 |
| `50k–200k` | 809 | 6.1 | 6.8 | 84 |
| `200k–1M` | 219 | 7.1 | 9.0 | 12 |
| `1M–2M` | 24 | 13 | 16 | 21 |
| `2M–20M` | 5 | 99 | 128 | 128 |

### Where rechecked survivors concentrate

| Cell | `<= 2M` | `<= 20M` | Undecided `> 20M` | Waiting |
| :--- | :--- | :--- | :--- | :--- |
| **`A12 δ1 L2`** | — | — | **3** | — |
| `A12 δ1 L3` | 1 | 2 | — | — |
| **`A13 δ1 L2`** | — | — | **19** | — |
| `A13 δ1 L3` | — | 1 | 1 | 67 |
| `A13 δ1 L4` | 15 | — | — | 11 |
| `A13 δ1 L5` | 5 | 2 | — | — |
| `B13 δ1 L2–L5` | 1,015 | — | — | 4 |
| `A11`, `B11`, `B12` | 21 | — | — | — |

## 2. Probe of Astra's exact check (`astra_probe.py`)

Probing 121 of 147 rechecked survivors across caps `2k → 20k → 200k` revealed two opposite regimes.

| Group | `n` | Settled exact | Finished `< 2k` | Hit `2k` cap | Unresolved (med/max) | Prefixes (med/max) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Control: LLL `<= 2M` (`B`, `A11`) | 11 | **11** | 1 | 10 | `0 / 0` | `5,049 / 22,193` |
| LLL settled at 20M (`A`) | 5 | 0 | 5 | 0 | `1 / 6` | `31 / 63` |
| Waiting for 20M (mostly `A13 δ1 L3`) | 82 | 4 | 67 | 15 | `5 / 736` | `186 / 86,634` |
| Undecided `> 20M` (`A δ1 L2`) | 23 | **0** | 19 | 4 | `8 / 4,175` | `156 / 9,589` |

| Regime | Diagnosis |
| :--- | :--- |
| Case `B` | Only the 2,000-prefix cap stopped Astra: all 11 controls settled exact at 20k (1 at 200k) in seconds to ~1 min. |
| Case `A δ1`, small `L` | Walk finishes on its own leaving 1–4,000+ prefixes; old code threw them away and restarted LLL on the full simplex, exhausting budget. |

## 3. Initial budget-tuning PR changes

These changes gave inline checks more headroom without altering soundness (`EMPTY` at any budget stays `EMPTY`).

| Change | Detail |
| :--- | :--- |
| `q_search.INLINE_LLL_NODES` | Default raised from `50k` to `1M` (`PISOT_INLINE_LLL_NODES`); failure costs ~10–15 s inside a 110 s piece (few core-hours across `t=13`). |
| Inline telemetry | Inline survivors now log `lll_method`, `lll_nodes`, and `lll_sec`. |
| `recertify.py` passes | Single `20M` pass replaces `2M` then `20M` (easy survivors still stop early; avoids wasting 2M on hard ones). |

## 4. Request to Fable

Because 3 survivors in `A12 δ1 L2` blocked `t=12` and `A13 δ1 L2/L3` blocked `t=13`, Fable was asked to:

1. **Settle all 110 hard survivors** in `analysis/survivor_budgets/hard_survivors_2026-12-22.jsonl` (`open: >20M`, `pending 20M pass`, `recheck <= 20M`), starting with `A12 δ1 L2`.
2. **Use Astra's unresolved prefixes** instead of restarting LLL on the whole simplex (or derive a stronger exact cut for `A δ1` small `L`).
3. **Decide Astra caps for Case `B`** (whether to raise inline cap from 2,000 or make it case-specific).
4. **Review the 1M inline LLL budget** against throughput.

Acceptance rules: mathematically sound (zero disagreements across all 1,062 LLL-settled survivors in `recert_results_2026-12-22.jsonl` + 11 controls), distinct `method` tag, and drop-in integration with `pisot_solver.certify_Q_simplex` / `recertify.py`.

## 5. Solution (`2026-12-22`): test Astra's leftover polynomials directly

Measured on an 8-thread WSL laptop (`analysis/survivor_budgets/candidates_*.jsonl`, `candidates_crosscheck.py`).\
**All 110 hard survivors are `EMPTY` (0 `FOUND`), including all 3 in `A12 δ1 L2` and all 23 undecided at 20M.**

### Method and soundness

When Astra's walk reaches full depth, each leftover is already a complete candidate polynomial $P$ (built by `verify.check` to test `resultant(P, P*)`), so testing $P$ directly replaces restarting LLL.

| Soundness step | Guarantee |
| :--- | :--- |
| No new premise | Relies solely on completeness of Astra's walk (`A.2`, unreviewed at the time of writing); capped walks return no answer. |
| No unit-circle roots | Every leftover satisfies `resultant(P, P*) != 0`, so $P$ is Pisot iff it has exactly 1 root outside the unit circle. |
| Exact root count | Integer Schur–Cohn recursion (`verify.outside` on `(2z+1)·P` to break unit ties) rules out any count `!= 1`. |
| Fallback on count 1 / tie | Runs the 60-digit LLL leaf root test; any disagreement or root within `10^-9` of the unit circle falls back to LLL. |

### Cross-check results

Limits: only 26 LLL-settled survivors exercised the new step (few `A δ1` settled by LLL), and the 200k-cap Case `B` run stopped after 53 on the laptop.

Exact root counts agreed with 60-digit roots on all 662 non-Pisot polynomials, and the degree-16 trace −1 self-test polynomial is `FOUND` through this path.

| Dataset | `n` | Result |
| :--- | :--- | :--- |
| Hard survivors (§4) | 110 | **110 `EMPTY`** (median 1 s, max 211 s, 32 core-min, 17,192 polynomials tested). |
| Subset undecided by LLL at 20M | 23 | **23 `EMPTY`**. |
| Case `A` settled by LLL | 27 | **27 agree** (26 via leftover polynomials, 1 with 0 left). |
| Case `B` settled by LLL | 1,035 | **57 answered** (4 at 2k cap, 53 at 200k), all agree; rest hit cap and fall back to LLL. |
| Disagreements with LLL | 1,167 | **0**. |

### Caps, inline budget, code changes, and follow-ups

Do **not** raise the inline Case `B` cap: 1,031 Case `B` survivors spent median 12 s hitting the 2k cap (finishing walks took 15–260 s) vs median 6 s for LLL on a node, while every Case `A` walk finished within 9,589 prefixes.

| Area | Decision / change |
| :--- | :--- |
| Inline & recheck caps | Inline stays `2,000` (`PISOT_ASTRA_CAP`); `recertify.py` uses `20,000` (Case `A`) and `2,000` (Case `B`) before LLL, then `200,000` (`--astra-late-cap`) if LLL runs out. |
| 1M inline LLL budget | Not remeasured; matters less now that `A δ1` settles in walk first (Case `B` needs node telemetry). |
| Code changes | `analysis/astra/verify.py` (`check(..., info=)`); `pisot_solver.py` (`astra_candidates`, `astra_cap`, `astra_late_cap`); `recertify.py` (`solver: 2` invalidates older failed 20M attempts). |
| Remaining to-dos | 1. Run `recertify.py` against live ledger (`recert_results.jsonl` → `certify_rows.py`); 2. Complete independent review of `A.2`; 3. Finish 200k Case `B` cross-check on a node; 4. Measure wasted inline Case `B` walk rate across all survivors. |
