# Looking-glass Phase 0: companion tree against the Q tree at `t = 14`

**Status: measured. The modelled gain in [T16_T17_CUT_PROPOSALS.md](../../docs/T16_T17_CUT_PROPOSALS.md) did not hold.**\
The companion search, as it stands, is about `10^2.6` times larger than today's production search on case-B cells.\
Nothing here changes the proof path, and nothing was switched on.

## In plain English

This run tested an idea for making the `t = 15` to `t = 17` rows affordable.\
The idea was to search a related polynomial, the companion, whose leading coefficient is always `2`.

- **The geometry was right:** with only the everyday prunes on both sides, the companion tree is about `3,000` times (`10^3.5`) smaller than the Q tree.
  The model said `10^3.2`.
- **The comparison was wrong:** production's cuts already make the Q tree about `10^6` times smaller.
  None of those cuts has a companion version, so the companion tree ends up larger than production's.
- **Why the model missed it:** it priced a companion cell as a production `L = 2` cell.
  A production cell already includes every production cut, so the model gave the companion those cuts for free.
- **What stays true:** the dual corollary, D1 to D4 and the root-sum formula are proved and checked on `937` units ([dual_check.py](gen/dual_check.py)).
  Only one of those units has trace `−2`; the identities do not depend on the trace.

## What ran

Six sampler jobs ran on one node on 2026-12-30, from code `5ea0681d` (PR `#867`).\
Each sampled `t = 14`, `L = 2..8`, all four cases, and showed its cells on the dashboard as sampled cells.

| Job | Tree | Seed base |
|---|---|---|
| `lg-p0-prod-1` | production | `1000` |
| `lg-p0-prod-2` | production | `500000` |
| `lg-p0-raw-1` | raw Q | `1000` |
| `lg-p0-raw-2` | raw Q | `500000` |
| `lg-p0-comp-1` | companion | `1000` |
| `lg-p0-comp-2` | companion | `500000` |

- **Production (arm C):** `enum_q` v7 with every cut, `2,000` paths per slice, `75 s` wall.
- **Raw Q (arm A):** `ENUM_Q_MODE=RAW`, which keeps only the prunes that hold in every case, `2,000` paths per slice, `206 s` wall.
- **Companion (arm B):** degree `m = t + e + δ`, leading coefficient `2`, `w_1` from D1, also `RAW`, `40,000` paths per slice, `381 s` wall.
- **Cost:** about `26 min` of a 6-core node at `$0.13` an hour, about `$0.06` (modelled, not checked against billing).
- **Data:** the cell files and summaries are in [data/lg_p0](data/lg_p0).

## Results

Totals over `L = 2..8`, in `log10` sampled search nodes, as the mean of the two seed halves.\
Case B is the test, because a case-A companion may have a top root above `4`, which the `RAW` mode does not allow for.

| Tree | Case B | Case A |
|---|---|---|
| production | `12.65` | `12.66` |
| raw Q | `18.67` | `18.33` |
| companion | `15.21` | `17.24` |

- **Raw Q over companion, case B:** `10^3.46`.
- **Companion over production, case B:** `10^2.57`.
- **Companion over production, case A:** `10^4.58`.
- **By cell:** the companion gains most at high `L` (raw over companion `10^4.3` at `L = 8`) and loses at `L = 2` (`10^-0.8`).
  It is above production at every `L`, by `10^7.4` at `L = 2` down to `10^0.8` at `L = 8`.
- **Check on production:** the all-case production total, `10^12.95`, matches the committed `sampler-1` value `10^12.94`.

## Kill rules

These rules were set before the run, in the proposal Drew approved.

| Rule | Measured | Verdict |
|---|---|---|
| raw / companion ≥ `100` | `10^3.46` | passes |
| companion < production / `10` | `10^2.57` above | **kills** |
| halves within `2` SE | `≤ 1.7` SE | decided |

- **Error bars:** relative standard errors are `3%` to `5%` for production and `45%` to `81%` for the two `RAW` arms.
  The `RAW` estimates have heavy tails, so they are good to about half an order of magnitude.
  The gaps that decide the rules are `2.6` to `3.5` orders of magnitude.
- **A floor:** the companion arm keeps every root in `(0, 4)`, so the real companion tree is at least this big.
  A better count cannot rescue rule 2.

## Claim levels

This section keeps what is proved apart from what is measured or still open.

- **Proved:** the dual corollary and D1 to D4, with the exact check on `937` units.
- **Measured:** the companion switch is worth `10^3.5` like for like at `t = 14`, case B, and is worth nothing over production without companion cuts.
- **Not measured:** `t = 15` to `t = 17`, the outer loop over `A_1`, and the case-A tree above `4`.
- **Open question:** whether strong cuts can be rebuilt on the companion side.
  That is mathematics, not measurement, and needs a mathematician before any new code.

## Independent review

ASTRA (`gpt-6.3-astra`, high effort) reviewed this result and the corollary on 2026-12-30; the full report is [ASTRA_LG_REVIEW.md](ASTRA_LG_REVIEW.md).\
It is one review, read but not rechecked line by line here.

- **Companion cuts:** all seven production cuts have companion forms as inequalities; their strength is unmeasured, and about `3,700` times is needed in case B.
- **Companion facts as extra cuts on Q:** D2 and D4 reject nothing more in the real relaxation; only integrality and parity can add.
  One production bound, `calc_whole_lb`, could tighten by about `1.18` on one term at `t = 14`, a tail item.
- **Corollary:** holds in scope; D2's upper bound is `≤`, not `<`, and case B has no general ceiling of `4`.
- **Checked here:** the `A0` counterexample of trace `+2` and the count of trace `−2` units.

## Reproduce

```
python analysis/root_coordinate_cuts/gen/lg_p0_analyse.py
python analysis/root_coordinate_cuts/gen/lg_p0_analyse.py --json
```

The script reads [data/lg_p0](data/lg_p0) only and visits no cells.\
To rerun the jobs, use `analysis/sounding_job.py` as a `job.py start --program` job with `--arm prod|raw|companion`, `--seed-base 1000|500000`, `--t-min 14 --t-max 14 --l-min 2 --l-max 8`, and `--paths-per-slice 2000` (`40000` for the companion).
