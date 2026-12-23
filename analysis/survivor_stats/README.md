# Survivor statistics, certified rows t ≤ 13 (trace −2)

Built 2026-12-22 from pisot-search main `9b8f464` (t ≤ 13 certified, PR #163).
Per-row survivor and inline-EMPTY counts are asserted equal to `docs/certified_rows.json`
(sha256 `667b6d2f…`). Report page: `index.html`, with heat maps of the grid and of q₁ inside cells (open it through any
static file server from this folder; it reads `data/report_data.json`).

Data only: nothing here changes the search, the ledger or what is certified.

## Files

| File | What |
|---|---|
| `data/survivors.csv.gz` | 510,855 rows, one per unique AM-GM survivor in a certified universe cell (duplicate ledger records merged) |
| `data/cells.csv` | 424 universe cells t = 2–17 (t ≥ 14 have no record yet): Q_count, survivors, tier counts, search time, nodes_total, max C-loop nodes |
| `data/hard_survivors.jsonl` | the 1,167 survivors with tier ≥ 1, all columns |
| `data/report_data.json` | aggregates the page draws |
| `inputs/bbd-110-c8x4_survivors.jsonl`, `inputs/bbe-open7-20g_survivors.jsonl` | per-survivor results of the Verifier C test runs (2G and 20G budgets) on the 110 hardest. **Test-run evidence, not ledger evidence** |
| `build_dataset.py` | `python analysis/survivor_stats/build_dataset.py` rebuilds `data/` from this checkout (reproduces the committed files byte for byte on main `bddbdea`) |
| `build_report_data.py` | rebuilds `report_data.json` from the two CSVs |

### survivors.csv columns

- `case, t, delta, L, d`: cell; d = degree.
- `Q` (descending, space-separated), `q1` = second coefficient, `q_last` = Q(0).
- `F0, LB, amgm_ratio`: AM-GM target / lower bound from `q_search.amgm_filter`; ratio = LB/F0.
- `inline_status, inline_method, inline_nodes, inline_sec`: inline check (method/nodes only in newest records, mostly B13 δ0 L6–L8).
- `tier`: 0 inline EMPTY · 1 recheck at 2M · 2 recheck at 20M (LLL) · 3 `astra_candidates` after LLL failed at 20M.
- `recheck_attempts, recheck_budgets_failed, settle_method, settle_budget, settle_bb_nodes, settle_sec, settle_astra_prefixes`: from `certificates/recert_results.jsonl`.
- `hard_set_status, hard_set_lll_nodes, probe_*, cand_*`: from `analysis/survivor_budgets/` (hard list, Astra probe at caps 2k and 200k, candidates run).
- `cloop_nodes, cloop_sec, cloop_leaves, cloop_budget`: Verifier C (`bb_walk.c`) test runs `bbd-110-c8x4` (2G, 103 settled) and `bbe-open7-20g` (20G, last 7). **Test runs, not ledger evidence.**

## Headline numbers

| t | survivors | T0 | T1 | T2 | T3 |
|---|---|---|---|---|---|
| 2–8 | 0 | | | | |
| 9 | 29 | 29 | | | |
| 10 | 220 | 220 | | | |
| 11 | 4,837 | 4,832 | 5 | | |
| 12 | 51,471 | 51,449 | 17 | 2 | 3 |
| 13 | 454,298 | 453,158 | 1,035 | 7 | 98 |

By case/δ: B1 417,627 · B0 91,325 · A1 1,624 · A0 279. Survivors concentrate at B, L = 4–6;
survivor density (survivors / Q lines) rises with L in case B (≈ 0.2 at L = 2 to ≈ 1.0 at the top L)
but falls with L in case A δ1 (A13 δ1: 0.18, 0.04, 0.014, 0.005, 0.0001 for L = 2–6).

## Findings so far (for Fable to test, not proven)

1. **Within a cell, hard survivors sit at the top of the q₁ window.** Let offset = (max q₁ among the
   cell's survivors) − q₁. Over the 14 cells that have any hard survivor:
   offset 0: 23/49 hard · 1: 44/243 · 2: 154/968 · 3: 722/4,171 · 4: 224/19,042 · **5–9: 0/303,346**.
   E.g. B13 δ1 L4: q₁ = −85 is 487/1,112 hard; q₁ ≤ −87 is 0/119,894.
2. Within a q₁ column, hard ones sit low in q₂ (553/41,549 in the lowest 5 values, 589/201,292 in the next 5, 25/83,554 above).
3. T3 survivors mostly have |Q(0)| = 1 (66/101); T0 survivors' common Q(0) are −5, −3, −2, −7.
4. AM-GM slack (LB/F0) does not separate tiers; correlation with log C-loop nodes over the 110 hardest is 0.17. Astra prefix count correlates −0.23.
5. Two kinds of hard: case B T1 (B13 δ1 L3–L4) only beat the old 50k inline budget. Case A δ1, L = 2–4 holds 98/101 T3; there LLL fails at 20M, the C loop needs 10⁶–10¹⁰ nodes (median 5.9e8 at L = 2, 1.0e8 at L = 3, 4.9e6 at L = 4).

## Questions

1. Why is the top of the q₁ window hard? (Is it where the ceiling/L-cap is tight, so the LLL box is badly shaped?)
2. Can q₁ offset, q₂-within-column and |Q(0)| predict tier well enough to route survivors straight to `astra_candidates` / the C loop?
3. Does this predict where and how many hard survivors t = 14 will have?
4. Is there a sharper exact condition for case A δ1, small L, top of q₁?
