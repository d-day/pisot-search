# How the witnesses were found

These scripts search for witnesses in floating point. Nothing they produce is trusted: a witness counts only after `certify.py` accepts it in exact arithmetic. They are kept so the search can be repeated or extended.

They need numpy and scipy. The first argument is the folder that holds `certify.py`.

| Script | What it does |
|---|---|
| `pb.py` | The bound of [DERIVATION.md](../DERIVATION.md) in floating point |
| `pbd.py` | The same bound with the best squares found by a least-squares solve |
| `mkcert.py` | Rounds a floating-point witness to rationals and checks it with `certify.py` |
| `drive.py` | Covers the whole range of the first coefficient for each cell and vanishing pattern |
| `retry.py` | A second, wider search at the first coefficients `drive.py` could not cover |

## Repeating the search

```
python3 analysis/root_caps/gen/drive.py analysis/root_caps OUT 9,8 0,1,2,3,4,5,6,7 A0,A1,B0,B1 14
python3 analysis/root_caps/gen/retry.py analysis/root_caps OUT_summary.jsonl OUT_certs.jsonl OUT_retry.jsonl all
```

- **Arguments of `drive.py`:** an output prefix, the values of L, the vanishing patterns, the cases, and t.
- **Output:** `OUT_certs.jsonl` holds the certificates. `OUT_summary.jsonl` lists, per cell and pattern, the first coefficients left uncovered.
- **Time:** four to ten minutes of processor time per cell.

The search is a bound calculation only. It does not run `enum_q` or the verifier.

## From the search output to the committed file

`caps_witnesses.jsonl` holds the certificates of the fifteen cells that came out fully covered, with the search's bookkeeping fields removed. A cell with any first coefficient left uncovered is not capped and has no certificates there.
