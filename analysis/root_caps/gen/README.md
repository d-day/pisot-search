# How the witnesses were found

These scripts search for root-bound cap witnesses in floating point so the search can be repeated or extended.\
Nothing they produce is trusted: a witness counts only after `certify.py` accepts it in exact arithmetic.

They require `numpy` and `scipy`, and take the folder holding `certify.py` as their first argument.

## Scripts

This table describes each generator script in `analysis/root_caps/gen/`.

| Script | Role |
| :--- | :--- |
| `pb.py` | Evaluates the bound from [`DERIVATION.md`](../DERIVATION.md) in floating point. |
| `pbd.py` | Same bound with optimal squares chosen by a least-squares solve. |
| `mkcert.py` | Rounds a floating-point witness to rationals and verifies it with `certify.py`. |
| `drive.py` | Sweeps the full first-coefficient (`A_1`) range for each cell and vanishing pattern. |
| `retry.py` | Runs a second, wider search on any `A_1` values that `drive.py` left uncovered. |

## Repeating the search

This runs a bound calculation only; it never invokes `enum_q` or the survivor verifier.

```bash
python3 analysis/root_caps/gen/drive.py analysis/root_caps OUT 9,8 0,1,2,3,4,5,6,7 A0,A1,B0,B1 14
python3 analysis/root_caps/gen/retry.py analysis/root_caps OUT_summary.jsonl OUT_certs.jsonl OUT_retry.jsonl all
```

| Parameter / output | Detail |
| :--- | :--- |
| `drive.py` arguments | Folder with `certify.py`, output prefix (`OUT`), comma-separated `L` values, vanishing patterns (`0..7`), cases (`A0,A1,B0,B1`), and `t`. |
| `OUT_certs.jsonl` | Accepted exact certificates. |
| `OUT_summary.jsonl` | Uncovered `A_1` values per cell and vanishing pattern. |
| Runtime | 4 to 10 minutes of CPU time per cell. |

## From search output to the committed file

`caps_witnesses.jsonl` holds the certificates of the 15 fully covered cells with search bookkeeping fields stripped.\
Any cell with even one uncovered `A_1` is not capped and has no entries in `caps_witnesses.jsonl`.
