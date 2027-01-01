# elbowroom (A.6): ASTRA delta and price review of #958 at 9323cc17

> [!NOTE]
> **TL;DR** The renames preserve the research safeguards. More branches can survive, but the code changes do not explain the two exact runs' different totals. Proof use at `t = 14` remains blocked.

## Summary

The extra branches explain only part of the cost.\
The reported run spent **12.5 times as much core time per counted node**, including work on candidates discarded before they reach a node.

| Setting | Nodes | Core-seconds |
|---|---:|---:|
| Default | 196,751,175 | 1,699.7 |
| Exact | ≈277,800,000 | 30,084.7 |
| Ratio | 1.412× | 17.70× |

**Terms** help distinguish work done from results counted.

- **Prefix** means the coefficients chosen so far.
- **Node** counts an entry into the recursive search or a leaf that passes the final tests.
- **Confirmation** proves the same case impossible, possibly by a different inequality.
- **Parity** means agreement between the default search and the previous version on fresh inputs.

## What Changed

I checked the changes since `#984` and traced the paths that could affect the reported cost.\
Line numbers refer to `muse-resume/pipeline/enum_q.c` at `9323cc17` unless stated otherwise.

### 1. Switches and refusals

**Pass for research.** Any one of these four settings still enables all four checks and the direct Toeplitz test, which checks whether the prefix can represent real roots in the required interval (5173–5194).

- `ENUM_Q_EN_EXACT=1`
- `ENUM_Q_TZP_EXACT=1`
- `ENUM_Q_LAT_EXACT=1`
- `ENUM_Q_AM_EXACT=1`

Only the literal value `1` activates each switch.\
`ENUM_Q_ELBOWROOM_TZ_EXACT` aliases the separate direct guard `ENUM_Q_TZ_EXACT`, **not** the product check `ENUM_Q_TZP_EXACT`.\
The direct guard alone does not activate the set.

All 20 alias pairs agree between C and `q_search.py`.\
The new name wins even when empty.\
`worker.py:check_research_env` applies the same precedence before refusing research settings outside tests, and the four entries in `RESEARCH_ENV` are unchanged.

The active set still requires `CPC_FP_OK` and the arithmetic self-test in `a6x_init` (1664–1670, 5360, 5509–5513).\
Failure or active S-mode returns status `2`.\
Raw mode and disabled elbowroom bypass these checks and the corresponding cuts.

### 2a. Why more nodes can survive

**The direction is expected.** A floating rejection now needs confirmation.\
Failure to confirm can restore a whole coefficient range (1634–1659), retain a moment case (2289–2300) or keep a lattice branch after its work limit (2948–2956).

**Endpoint-first is my first suspect in B1.** With two to four coefficients left, the exact set skips a test that can remove entire subtrees (3173, 4608–4655).\
It cannot explain growth outside B1.

**Φ₃ is a weaker suspect for node growth.** Its forcing rule only fixes the last coefficient in eligible trace-two B1 slices (252–253, 4350–4359, 5656–5659).\
Extra trials that fail the leaf tests add time without adding nodes (4291–4297, 4959–4967).

Compare the existing totals by mode and depth first.\
If growth is broad, look first at unconfirmed range, moment and lattice cuts, including `lat_exact_budget`.

> [!CAUTION]
> `lat_exact_ep_refuse` and `en_exact_phi3_off` count skipped opportunities, not successful cuts or descendants saved. Compare with default `ep_prunes` and `phi3_forced_e1`. No supplied counter breakdown establishes a majority cause or predicts 41%.

### 2b. Why the two exact totals differ

**Undecided.** The count rose from 221.3 million to 277.8 million.\
I found no pruning or counting change that explains this gap under identical effective settings.

- **`cfe8ba36` and `c30f21aa`** changed tests, documentation and a Python docstring. The C source was identical to `fdaef447`.
- **`9323cc17`** introduced alias handling, including setting both endpoint-dual names during shadow sampling. The four exact names have no new aliases.

Compare `elbowroom-a6-exact-2` against the later run by cell, effective environment, build, split boundaries and completed attempts.\
`q_search.py` adds counts per outcome and can divide remaining work after an interruption (1853–1864, 1978–1986).\
Disabling cache reuse alone does not establish identical work.

### 2c. Where to look for savings

The reported totals imply **8.64 versus 108.30 core-microseconds per node**.\
These are whole-run averages.\
The following candidates need timing evidence before ranking.

- **Energy.** Reuse outward-rounded contributions from unchanged prefix terms in `a6x_energy_hi` (1406–1423). Power sums already have a cache. Keep the same member, case, arithmetic order and rounding bounds.
- **Toeplitz.** Check repeated determinant bounds for the same shifted moments (1731–1801), especially after a failed moment test. The unshifted bound already has a cache.
- **Tail and lattice.** Check repeated slack calculations and exact enumeration in `lat_confirm` (2948–2956). Reuse identical inputs only and keep every undecided case.
- **Endpoint-first.** Avoid preparing data used solely by the skipped test (2991, 3173–3291). Preserve shared tail and lattice inputs.

## Verification

I checked the source and recomputed the ratios from the supplied measurements.\
I used the earlier findings in `#972` and `#984` without repeating their mathematical reviews.

```powershell
git diff c30f21aa 9323cc17 -- muse-resume/pipeline/enum_q.c muse-resume/pipeline/q_search.py
git diff fdaef447 9323cc17 -- muse-resume/pipeline cluster/ops/job.py
python -B checks/check_docs.py --strict docs/reviews/A6_fix_first_astra_price_review.md
```

The supplied comparison reports 59 of 59 saved answers matched at `t = 9–10` on `oci-flex-3` with cache reuse off on 2027-01-01.\
I ran no grid jobs or nodes and did not inspect raw run logs or profiles.

## Risks

**Proof use at `t = 14` remains blocked** because leaf signs, non-leaf brackets, the upper root cutoff and small gaps can still discard branches.\
Default parity needs fresh comparisons and review of older rows.\
The renames and 59 matches leave the obligations in `#984` open.
