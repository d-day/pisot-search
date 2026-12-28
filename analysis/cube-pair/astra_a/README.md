# Cube-pair prefix examples

The shared `A1B0` tree can test four possibilities at once.\
The separate `A0` tree needs two.\
This research changes no search behavior.

- [`kernel_a.md`](kernel_a.md) derives the inequalities requested in [`A1B0_PLAN.md`](../A1B0_PLAN.md).
- [`check_a.py`](check_a.py) checks the arithmetic and exports the fixed examples without running a search.

## Replay

Run from the repository root with Python 3.10 or later, assertions enabled.\
The second command prints JSON with the coefficients of $G$, exact Newton sums as strings starting at $k=1$, and a mask for each depth.

```sh
python -I analysis/cube-pair/astra_a/check_a.py
python -I analysis/cube-pair/astra_a/check_a.py --dump
```

Each fixture copies indices zero through twelve of `Q` and `A_coeffs_asc` from `survivors[0]` in the corresponding [archived row](../../../muse-resume/pipeline/ledger/t13/).\
For example, `A13.1.5` comes from `A_13_d1_L5.json.gz`.\
The checker reconstructs $G$ before computing the sums.

## Results and limits

All six bits were checked at depths one through twelve with four charge pairs each.\
A set bit means the bound still permits that possibility.\
Each polynomial uses the low bit of its pair for a nonzero $Q(1)$ and the high bit for zero.

| Cell | Depths | Masks |
|---|---|---|
| `A13.1.5` | 1–12 | 15 |
| `A13.1.6` | 1–12 | 15 |
| `A13.0.5` | 1–10, 11–12 | 3, 1 |
| `A13.0.6` | 1–9, 10–12 | 3, 1 |

The shared mask puts `A1` before `B0`, starting at bit zero.\
No archived example lost all its bits.\
Separate algebraic examples check the positive endpoint and show both shared alternatives can fail without a fourth-root split.

These are rational checks on fixed prefixes, not a trace comparison.\
The charge choices are guesses.\
Production hit rates, independent proof review and floating-point certification remain open.

An independent review by `math-fable` is in [`REVIEW.md`](REVIEW.md), with its scripts in `review/`.
