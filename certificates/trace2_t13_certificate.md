# Trace −2 certificate bundle — t = 13

- **Tasks complete:** NO (10/28 certified tasks) — but undecided survivors remain, so this is not yet a closed proof for this t
- **Valid Pisots:** 0 · **Undecided survivors:** 1099
- **Survivors:** 140320 ({'BUDGET_EXCEEDED': 1099, 'EMPTY': 139221})
- **Q enumerated:** 183410 · **Nodes:** 8,005,619,623
- **Caps:** certified (`caps_version=de925b37bcbc`)
- **Ledger:** `muse-resume/pipeline/q_search_results.jsonl` sha256 `644a131e61616ec27f116e00c9f063800bd713ab5176ba6394013bc2a6be3798`
- **Git HEAD at bundling:** `a70fe820ca749e3f3db1be715c6cea99b9e983d8`

## Missing tasks

- `['A', 13, 0, 5]`
- `['A', 13, 0, 6]`
- `['A', 13, 0, 7]`
- `['A', 13, 0, 8]`
- `['A', 13, 1, 4]`
- `['A', 13, 1, 5]`
- `['A', 13, 1, 6]`
- `['A', 13, 1, 7]`
- `['A', 13, 1, 8]`
- `['B', 13, 0, 4]`
- `['B', 13, 0, 5]`
- `['B', 13, 0, 6]`
- `['B', 13, 0, 7]`
- `['B', 13, 0, 8]`
- `['B', 13, 1, 5]`
- `['B', 13, 1, 6]`
- `['B', 13, 1, 7]`
- `['B', 13, 1, 8]`

## Caveats

- Units |c0|=1, L>=2 enumeration; L=1 handled by proof.
- Conditional on certified Smyth LP L-caps + Astra whole-branch exclusions (caps_version above).
- enum_q is exploration-grade double precision with conservative margins; survivors are exact-checked.
- BUDGET_EXCEEDED/ERROR/missing LLL status = undecided, never counted as ruled out.
- Live PISOT_EXCLUSIONS runtime state is not baked into the universe; extra/missing lists make drift visible.
