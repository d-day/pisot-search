# Root-bound caps for `t = 14` to `17`

This folder holds exact certificates excluding 15 cells just below ASTRA's whole-branch $L$-caps for trace −2.\
Status: **computed, not reviewed.**

The certificates pass exact arithmetic checks, but nobody has independently reviewed the inequality behind them.\
Fable wrote both the inequality and `certify.py`, so do not call these cells proved empty; `muse-resume/pipeline/worker.py` skips them via `ROOT_EXCL_L`.

## Terms

These words explain the certificate types and bounds described below.

| Term | Meaning |
| :--- | :--- |
| Cell | One `(t, case, L)` search unit. |
| Vanishing pattern | Which of the 8 subsets of `Q(1), Q(2), Q(3)` equal zero. |
| Witness | Rational multipliers ($\tau, \lambda_0 \dots \lambda_4$) and integer polynomials $P_i$ checked directly by `certify.py`. |
| `old` / `circ` / `disc` | Certificate variants: baseline ASTRA steps (`old`), plus the resultant-square identity (`circ`), plus pair-reduced energy (`disc`). |

## What changes

ASTRA's caps exclude every $L$ from a threshold upwards.\
These certificates lower that threshold on 14 `(t, case)` rows, shrinking the `t = 12..17` task list from 185 cells to 170 (`t = 16`, `B0`, `L = 10` is not excluded in full).

| `t` | Case | ASTRA's first excluded `L` | With these certificates | Cells removed |
| :--- | :--- | :--- | :--- | :--- |
| `14` | `A0` | `10` | `9` | `L = 9` |
| `14` | `A1` | `10` | `8` | `L = 8` and `9` |
| `14` | `B0` | `10` | `9` | `L = 9` |
| `14` | `B1` | `10` | `9` | `L = 9` |
| `15` | `A0` | `11` | `10` | `L = 10` |
| `15` | `A1` | `10` | `9` | `L = 9` |
| `15` | `B0` | `11` | `10` | `L = 10` |
| `15` | `B1` | `10` | `9` | `L = 9` |
| `16` | `A0` | `11` | `10` | `L = 10` |
| `16` | `A1` | `11` | `10` | `L = 10` |
| `16` | `B1` | `11` | `10` | `L = 10` |
| `17` | `A0` | `12` | `11` | `L = 11` |
| `17` | `B0` | `12` | `11` | `L = 11` |
| `17` | `B1` | `11` | `10` | `L = 10` |

On the exclusion map ([`docs/EXCLUSION_LIBRARY.md`](../../docs/EXCLUSION_LIBRARY.md)), the 15 newly capped squares are ringed:

![The map with the root-bound caps ringed](../../docs/images/exclusions/root-caps.png)

## How to check

Run these commands to verify the certificates, kernel enclosures, and premises.\
Saved outputs of the first three commands are in [`check_caps_run.txt`](check_caps_run.txt).

```bash
python3 analysis/root_caps/check_caps.py witnesses   # ~5 s, standard library only
python3 analysis/root_caps/check_caps.py kernel      # < 1 min, needs mpmath
python3 analysis/root_caps/check_caps.py premises    # ~25 min, needs mpmath
python3 -m unittest analysis/test_root_caps.py       # part of make test
```

| Check | What it verifies |
| :--- | :--- |
| `witnesses` | Checks all 140 certificates in exact arithmetic, verifies all 8 vanishing patterns and every first coefficient `A_1`, checks contiguous join to ASTRA's caps, and matches `ROOT_EXCL_L`. |
| `kernel` | Builds the kernel from definition at 120 digits and confirms every constant lies inside the checker's enclosures. |
| `premises` | Tests every inequality step on real Pisot unit polynomials of any trace. |
| `analysis/test_root_caps.py` | Repeats the table check and confirms four broken inputs fail: weakened certificate, missing pattern, uncovered `A_1`, and a hole below ASTRA's cap. |

## What a certificate says

Each certificate extends ASTRA's whole-branch energy inequality ([`DERIVATION.md`](DERIVATION.md)).\
Because the upper bound $\mathcal B$ is a concave quadratic in $A_1$, one witness excludes a whole range of first coefficients when $\mathcal B < 0$.

| Component | Role |
| :--- | :--- |
| Node | One cell, one of 8 vanishing patterns for `Q(1), Q(2), Q(3)`, and an interval of the first coefficient $A_1$ of $H_0$. |
| Witness | Rational $\tau, \lambda_0 \dots \lambda_4$ and integer polynomials $P_i$ (search code is untrusted). |
| Check | `certify.py` proves $\mathcal B < 0$ for a quantity that is $\ge 0$ whenever a Pisot unit exists in the node. |

### Three steps beyond ASTRA's caps

The last two steps are new and are the primary target for independent mathematical review.

| Extension | Idea | Variant breakdown |
| :--- | :--- | :--- |
| Five sites & 8 patterns | Uses all $|Q(0)| \dots |Q(4)|$ with parity rules and separate witnesses per vanishing pattern. | `old`: 45 in Case `A` (note: `t=14 A1 L=8` uses only `old`). |
| Resultant identity (`circ`) | $|\mathrm{Res}(H_0, P^*)|$ equals a known factor times a nonzero square $n^2$ (ASTRA uses $\ge 1$). | `circ`: 33 in Case `A`. |
| Pair-reduced energy (`disc`) | Product over conjugate root pairs equals $|Q(0)Q(4)|/L^2$, removing those pairs from the energy sum. | `disc`: 57 of 58 in Case `B` (all 7 `B` cells rely on both new steps) and 4 in Case `A`. |

## Evidence

These checks support the certificates so far, all run by the same author.

| Check | Measured result |
| :--- | :--- |
| Exact witness check | All 140 negative; tightest margin is `−0.0037` (`t=15 A1 L=9`), leaving zero room for constant errors. |
| Kernel enclosures | Every size used (`M = 44..60`) falls inside the checker's enclosures. |
| Premises on real units | 3,343 Pisot units (1,379 of degree 21–38), 0 failures. |
| Resultant identity | Holds in exact integers on all 3,343; `n^2 > 1` on 3,004 of them. |
| Bound decomposition | Across 79,032 trials, checker value matches nonnegative base + 6 slacks to within `2e-10` (all slacks $\ge 0$ to `3e-14`). |
| Tight unit | For $z^8 - z^7 - z^6 + z^2 - 1$, bound equals `0` within `3e-6` in `old` and `circ`, confirming constants are not undersized. |

## What is not shown

Keep these five limits in mind when citing these caps.

| Gap | Detail |
| :--- | :--- |
| No independent review | Same author derived, coded, and tested everything; needs another model or human reviewer ([`docs/FABLE_REVIEW.md`](../../docs/FABLE_REVIEW.md)). |
| No `enum_q` cross-check | No `t = 14..17` search results exist for these capped cells. |
| Indirect trace testing | Trace −2 units are too rare, so premise tests parameterize the trace (same as item `A.1`). |
| Domain gap in test units | Test units have `L = 1..5` (only 5 negative-trace), whereas capped cells have `L = 8..11`. |
| Kernel majorant | Taken from item `A.1`'s review and only sampled here. |

## What it is worth

No `t = 14` run exists yet, so this is a projection from production's `t = 13` ledger (1,265 hours across 26 of 28 cells).

| Estimate item | Basis |
| :--- | :--- |
| Top `t = 13` cells | `A0`, `A1`, and `B1` at `L = 8` took 483 hours (38% of total). |
| Projected `t = 14` saving | If cost spreads similarly over `L`, removing the four `L = 9` cells saves roughly one-third of `t = 14` compute. |
| Split of `t = 14`, `B0`, `L = 8` | `A1` and `B0` normally share a tree; capping `A1` lets `B0` run alone (~46–50% of joint nodes at `t = 13`, `L = 4..6`). |

## What is not included

These adjacent opportunities are outside this folder.

| Item | Reason left out |
| :--- | :--- |
| Open-cell `A_1` windows | Restricting `A_1` inside open cells needs queue changes. |
| `t = 13` (`A0`, `A1`, `B1`, `L = 8`) | Already searched in production, so no cap added. |
| Lower `L` at `t = 15..17` | Only 1–2 values of `L` just below ASTRA's caps were attempted. |

## Files

| File | Role |
| :--- | :--- |
| `caps_witnesses.jsonl` | The 140 exact certificates, one per line. |
| `certify.py` | Exact interval-arithmetic checker (standard library only). |
| `check_caps.py` | Runs the `witnesses`, `kernel`, and `premises` checks. |
| `check_caps_run.txt` | Saved output of those three checks. |
| `tight_unit.jsonl` | Witnesses for the tight degree-8 unit. |
| `DERIVATION.md` | Step-by-step mathematical derivation. |
| `gen/` | Untrusted float search scripts that found the witnesses ([`gen/README.md`](gen/README.md)). |
