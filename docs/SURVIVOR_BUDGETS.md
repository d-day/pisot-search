# Survivor certification budgets: data and open problem

*Future home: `pisot-lab` (primary; cap and method decisions feed `pisot-engine` and `pisot-check`)*

*Data gathered 2026-12-22 on aws-east2 from S3 done records, the committed ledger, `recert_results.jsonl`, and an Astra exact-check probe. Raw data: `analysis/survivor_budgets/`.*

Every AM-GM survivor must be settled (EMPTY or FOUND) before `cluster/certify_rows.py` certifies its row.
Settling runs inline (`pisot_solver.certify_Q_simplex`: Astra residue-moment check capped at 2,000 prefixes, then exact LLL branch-and-bound; was 50k nodes), then recheck (`recertify.py`; was 2M, then 20M).
Anything still undecided blocks its row.

## 1. Budget needed per survivor (t = 9..13)

Counts of how much effort settled each candidate; no survivor was FOUND.

- **Inline (≤50k):** t=9 `29`, t=10 `220`, t=11 `4,832`, t=12 `51,449`, t=13 `414,332` — total `470,862` (99.76%)
- **Recheck at 2M:** t=11 `5`, t=12 `17`, t=13 `1,035` — total `1,057`
- **Recheck at 20M:** t=12 `2`, t=13 `3` — total `5`
- **Undecided after 20M:** t=12 `3`, t=13 `20` — total `23`
- **Waiting for 20M pass:** t=13 `82` — total `82`

Actual nodes and time for successful rechecks:

- `< 50k`: `5` survivors, median `0.1` s, p90 `1.1` s, max `1.1` s
- `50k–200k`: `809` survivors, median `6.1` s, p90 `6.8` s, max `84` s
- `200k–1M`: `219` survivors, median `7.1` s, p90 `9.0` s, max `12` s
- `1M–2M`: `24` survivors, median `13` s, p90 `16` s, max `21` s
- `2M–20M`: `5` survivors, median `99` s, p90 `128` s, max `128` s

97% of missed survivors settle under 1M nodes, dominated by a ~6 s fixed cost.
At 20M, 5 of 28 attempts settled (18%, ~3 min each).

Hard survivors by cell (≤2M / ≤20M / undecided >20M / waiting):

- **A12 δ1 L2:** `–` / `–` / `3` / `–`
- **A12 δ1 L3:** `1` / `2` / `–` / `–`
- **A13 δ1 L2:** `–` / `–` / `19` / `–`
- **A13 δ1 L3:** `–` / `1` / `1` / `67`
- **A13 δ1 L4:** `15` / `–` / `–` / `11`
- **A13 δ1 L5:** `5` / `2` / `–` / `–`
- **B13 δ1 L2–L5:** `1,015` / `–` / `–` / `4`
- **A11, B11, B12:** `21` / `–` / `–` / `–`

Case A, δ = 1, small L is where LLL fails; every A δ1 L2 survivor failed at 20M.

## 2. Probe of Astra's exact check (`astra_probe.py`)

121 of 147 probed survivors at prefix caps `2k → 20k → 200k` (n / settled exact / <2k cap / hit 2k cap / unresolved median/max / prefixes median/max):

- **Control (LLL ≤2M, case B, A11):** `11` / `11` / `1` / `10` / `0 / 0` / `5,049 / 22,193`
- **LLL settled 20M (case A):** `5` / `0` / `5` / `0` / `1 / 6` / `31 / 63`
- **Waiting 20M (mostly A13 δ1 L3):** `82` / `4` / `67` / `15` / `5 / 736` / `186 / 86,634`
- **Undecided >20M (A δ1 L2):** `23` / `0` / `19` / `4` / `8 / 4,175` / `156 / 9,589`

Two regimes emerged:

- **Case B:** the 2,000-prefix cap is the only obstacle; all 11 controls settled exactly at 20,000 (one at 200,000).
- **Case A δ1, small L:** the walk finishes with 1 to 4,000+ unresolved prefixes, then whole-simplex LLL runs out of budget.

## 3. Budget changes in that PR

These changes raised inline effort and simplified rechecks without altering what counts as settled (EMPTY at any budget is EMPTY).

- `q_search.INLINE_LLL_NODES`: default **1M** (env `PISOT_INLINE_LLL_NODES`), replacing hard-coded 50k at both inline sites (~10–15 s failure inside a 110 s piece; a few core-hours across t=13).
- Inline survivors record `lll_method`, `lll_nodes`, `lll_sec`, and `astra_walk` when not using the reference walk ([ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md)).
- `recertify.py` default: **one pass at 20M** (was 2M then 20M).

## 4. Requested of Fable

3 survivors in A12 δ1 L2 blocked t=12, and A13 δ1 L2/L3 held most of t=13's undecided survivors.

1. Settle all 110 in `analysis/survivor_budgets/hard_survivors_2026-12-22.jsonl` (A12 δ1 L2 first).
2. Hand Astra's unresolved prefixes to LLL or strengthen case A δ1 at small L.
3. Decide whether inline Astra cap should rise from 2,000 (e.g. 20,000) or adapt by case.
4. Review the 1M inline LLL budget against search throughput.

Requirements: sound (EMPTY only when no Pisot polynomial is in the simplex; zero disagreements against the 1,062 in `analysis/survivor_budgets/recert_results_2026-12-22.jsonl` and 11 probe controls), distinct `method` name, plugs into `pisot_solver.certify_Q_simplex` or `recertify.py` unchanged.

## 5. Answer (2026-12-22): test Astra's leftover candidates directly

*Laptop (8 threads, WSL). Results: `analysis/survivor_budgets/candidates_*.jsonl`. Tool: `candidates_crosscheck.py`.*

**All 110 hard survivors are EMPTY, including the 3 in A12 δ1 L2 and the 23 LLL left undecided at 20M; none is FOUND.**
They are not in the ledger yet until `recertify.py` runs against the live ledger.

### The idea

At full depth, each "unresolved prefix" is a complete polynomial P already built by `verify.check` to test `resultant(P, P*)`.
Instead of discarding the list and restarting LLL on the whole simplex, the new code tests each P directly.

### Why it is sound

This adds no mathematical premise beyond `astra_exact`'s completeness (`docs/FABLE_REVIEW.md` item `A.2`, second reviewer wanted).

- Every remaining P has `resultant(P, P*) ≠ 0`, so no root lies on the unit circle; P is Pisot iff it has one root outside.
- Schur–Cohn (`verify.outside` on `(2z+1)·P`) counts roots outside in exact integer arithmetic; any count ≠ 1 rules P out.
- Count = 1 or an unbroken tie falls back to the 60-digit root test; any disagreement or root within `10⁻⁹` of the circle returns no answer and defers to LLL.
- A walk stopped by its cap returns no answer.

### Results

All 110 hard candidates settled with zero disagreements against LLL.

| Set | n | Result |
|---|---|---|
| Hard survivors | 110 | 110 EMPTY |
| LLL undecided (20M) | 23 | 23 EMPTY |
| Case A settled | 27 | 27 agree |
| Case B settled | 1,035 | 57 agree |
| Disagreements | 1,167 | 0 |

Details:

- **Hard survivors:** median `1` s, slowest `211` s, `32` core-minutes total, `17,192` polynomials tested.
- **Case A settled:** `26` via leftover polynomials, `1` with none left.
- **Case B settled:** `4` at 2,000 cap, `53` at 200,000 cap (run stopped early; rest hit cap and fall back to LLL).
- **Evidence limits:** only `26` LLL-settled survivors hit the new step; exact count matched the 60-digit test on all `662` compared (all non-Pisot); positive case is the degree-16 Pisot unit self-test (now FOUND via this method).

### Caps (question 3)

Do not raise the inline cap for case B: 1,031 case B walks hit 2,000 (median `12` s laptop; finishing t=12–13 walks need `15`–`260` s) vs LLL median `6` s on a node.
All case A walks finished within `9,589` prefixes.

- **Search (inline):** unchanged at `2,000` (`PISOT_ASTRA_CAP`); finishing case A walks settle without LLL.
- **Recheck:** `20,000` (case A) and `2,000` (case B) before LLL; `--astra-late-cap` `200,000` if LLL runs out.

### Inline budget (question 4)

The 1M inline LLL budget was not re-measured; it matters less now that case A δ1 usually settles in the walk first.
Node data is still needed for case B.

### Changes

Code changes implementing `astra_candidates`:

- `analysis/astra/verify.py`: `check(..., info=)` exposes leftover polynomials and completion flag (compute unchanged).
- `pisot_solver.py`: method `astra_candidates`, arguments `astra_cap` and `astra_late_cap`.
- `recertify.py`: applies the caps above; writes `solver: 2` so older failed 20M attempts are re-tried.

### To do

Remaining work recorded when this answer was written:

1. Run `recertify.py` against the live ledger so answers reach `recert_results.jsonl` and `cluster/certify_rows.py` (nodes pick up the solver on restart).
2. Review Astra's walk (PR #74 item A.2), which now underpins certifying t=12 and t=13.
3. Finish the 200,000-cap case B comparison on a node.
4. Measure how often inline case B walks hit the cap before LLL settles them.
