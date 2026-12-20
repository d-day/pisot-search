# Trace −2 certificate bundle — t = 12

- **Tasks complete:** yes (26/26 certified tasks) — but undecided survivors remain, so this is not yet a closed proof for this t
- **Valid Pisots:** 0 · **Undecided survivors:** 22
- **Survivors:** 55550 ({'BUDGET_EXCEEDED': 22, 'EMPTY': 55528})
- **Q enumerated:** 86309 · **Nodes:** 54,806,549,241
- **Caps:** certified (`caps_version=de925b37bcbc`)
- **Ledger:** `muse-resume/pipeline/q_search_results.jsonl` sha256 `644a131e61616ec27f116e00c9f063800bd713ab5176ba6394013bc2a6be3798`
- **Git HEAD at bundling:** `a70fe820ca749e3f3db1be715c6cea99b9e983d8`

## Rows outside the certified universe

- `['A', 12, 0, 9]`
- `['B', 12, 0, 10]`
- `['B', 12, 0, 11]`
- `['B', 12, 0, 12]`
- `['B', 12, 1, 9]`
- `['B', 12, 1, 10]`
- `['B', 12, 1, 11]`
- `['B', 12, 1, 12]`

## Caveats

- Units |c0|=1, L>=2 enumeration; L=1 handled by proof.
- Conditional on certified Smyth LP L-caps + Astra whole-branch exclusions (caps_version above).
- enum_q is exploration-grade double precision with conservative margins; survivors are exact-checked.
- BUDGET_EXCEEDED/ERROR/missing LLL status = undecided, never counted as ruled out.
- Live PISOT_EXCLUSIONS runtime state is not baked into the universe; extra/missing lists make drift visible.
