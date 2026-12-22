# Degree-16 extension of the D(1) = 16 proof (degree-9 pair test)

**Status: computation complete. Conditions and code are not reviewed.**

## In plain English

The D(1) = 16 proof ([`docs/trace-minus-1-proof/pisot-minimum.pdf`](../../docs/trace-minus-1-proof/pisot-minimum.pdf)) pads a Pisot polynomial P to degree 17. That only works for degree d ≤ 15. Padding to degree 19 turns the paper's octic pair (a, b) into nonics. The same method then covers every negative trace at d ≤ 17, units and non-units together.

This folder holds the code, the exact candidate lists and the results of running that degree-9 version. The conditions it relies on are item C.1 in [`docs/FABLE_REVIEW.md`](../../docs/FABLE_REVIEW.md) (added in [PR #118](https://github.com/d-day/pisot-search/pull/118)). Nobody has reviewed them yet.

## Result (2026-12-22)

- Degree-9 lists: A_S is empty for S ≤ 14. |A_15| = 36, |A_16| = 850, |B_17| = 12,147, |B_18| = 124,365.
- Parity-matched pairs: 832,197 (6,167 at S_a = 15, 826,030 at S_a = 16).
- Pair tests (exact gcd, certified root order, certified unit-circle count of the rebuilt P):

| S_a | pairs | common factor | bad root order | survivors | undecided | errors |
| --: | --: | --: | --: | --: | --: | --: |
| 15 | 6,167 | 6,159 | 8 | 0 | 0 | 0 |
| 16 | 826,030 | 779,073 | 46,955 | 2 | 0 | 0 |

- The two survivors rebuild to:
  1. **P₁** = x^16 + x^15 − x^14 − 4x^13 − 6x^12 − 7x^11 − 7x^10 − 7x^9 − 6x^8 − 4x^7 − 2x^6 − x^5 + x^3 + 2x^2 + 2x + 1, θ = 2.01556058558598…
  2. **P17** = x^17 + x^16 − 2x^15 − 7x^14 − 10x^13 − 10x^12 − 7x^11 − 3x^10 + x^8 + x^7 − x^6 − 4x^5 − 6x^4 − 6x^3 − 5x^2 − 3x − 1. It is irreducible over Z (FLINT), a trace −1 Pisot unit of degree 17, with θ = 2.3457267151343228… and every other root of modulus at most 0.99816. It was found by this run. Whether it appears in the literature is being checked separately.
- Conditional consequence: if the C.1 conditions and this code are right, P₁ is the only negative-trace Pisot number of degree 16 (units and non-units) and P17 is the only one of degree 17.

Details: [`results/survivors.txt`](results/survivors.txt), [`results/summary_deg9.json`](results/summary_deg9.json), [`results/run.log`](results/run.log).
The pair test ran on a cloud machine (c4-highcpu-32, 32 workers, 60 s for S_a = 16) in test mode. It is separate from the trace −2 proof ledger.

## Is P17 new? (literature check, 2026-12-22)

P17 is a degree-17 Pisot unit of trace −1 (θ ≈ 2.3457267151).
A literature search (McKee–Smyth 2012, McKee 2000, LMFDB, web search) found no mention of a negative-trace Pisot number of degree 17.
McKee and Smyth (Canad. J. Math. 64 (2012), 345–367, arXiv 1008.0731) wrote that the smallest degree of a negative-trace Pisot number ("perhaps 16?") remains a challenge.
No refereed proof of that minimality, or of the uniqueness of P₁, was found.
Not every source could be read in full. So P17 is described as not found in the literature, not as proven new.

To settle it: read McKee–Smyth §9 and its follow-ups, and search LMFDB for the polynomial.

## What is not proved yet

- The degree-9 conditions (C.1) are unreviewed.
- The code is unreviewed. Its only validation is that, at degree 8, it reproduces the paper's output byte for byte (lists 10 / 227 / 2,792 / 25,338, pair counts 722 / 82,315, and the paper's Test 2 and Test 3 numbers).
- `enumN.c` uses `long double` with widened intervals, like the paper's `enum.c`. Its lists are a superset. The filter and the pair tests are exact or certified.
- The paper had two independent programs and three tests. This run has one program and two tests (Test 2 and Test 3). Independent replication is wanted.

## Files

| File | What it does |
| :-- | :-- |
| `enumN.c` | Degree-generic enumerator (port of the paper's `enum.c`). |
| `filtN.py` | Exact filter (port of `filt.py`): writes `exact_degN_S*.txt` and `exactB_degN_S*.txt`. |
| `pairsN.py` | Pair tests: exact gcd, certified root order (Test 2), certified unit-circle count of P (Test 3). |
| `pairs_count.py` | Counts parity-matched pairs only. |
| `witness9.py` | Builds P₁'s pair (a, b) and checks the C.1 conditions and list membership. |
| `inspect_survivors.py` | Rebuilds P from each survivor pair and describes it exactly. |
| `lists/*.txt.gz` | The four exact degree-9 lists, gzipped with `gzip -n`. `lists/SHA256SUMS` has the hashes of the **uncompressed** files. |
| `results/` | Summary, run log, enumeration timing log, trimmed notes, survivors. |

`results/notes_deg9_Sa*.jsonl` omit the `test3_circle?` lines. Those are 779,073 pairs that have a common factor anyway. The counts in `summary_deg9.json` are unchanged.

## Reproduce

Needs gcc, python3 and [python-flint](https://pypi.org/project/python-flint/). Run from this folder.

```sh
# 1. Check and unpack the lists
mkdir lists_raw
for f in lists/*.gz; do gunzip -c "$f" > "lists_raw/$(basename "$f" .gz)"; done
(cd lists_raw && sha256sum -c ../lists/SHA256SUMS)

# 2. Pair tests (S_a = 15: ~10 s on 6 workers; S_a = 16: ~1 min on 32 workers)
python3 pairsN.py 9 lists_raw out 15 16 --workers 6
python3 inspect_survivors.py out/notes_deg9_Sa16.jsonl

# 3. (Optional) Rebuild the lists from scratch: about 3.8 core-hours, S = 18 alone ~9,500 s
gcc -O2 -o enumN enumN.c -lm
mkdir raw
for S in 15 16 17 18; do ./enumN 9 $S $S raw; done    # writes raw/deg9_S$S.txt
python3 filtN.py 9 raw/deg9_S15.txt raw/deg9_S16.txt raw/deg9_S17.txt raw/deg9_S18.txt
python3 pairs_count.py 9 raw 15 16                    # expect 832,197 pairs in total
python3 witness9.py raw                               # P_1's pair is in the lists
```

For degree 8 (to check the port against the paper), use `N = 8`, S = 9 … 15 and compare with `docs/trace-minus-1-proof/enum.txt`.

Local re-check before this PR: `pairsN.py 9` on S_a = 15 from the committed lists gave 6,167 pairs, 6,159 common factor, 8 bad order, 0 survivors, 0 undecided, matching `summary_deg9.json`.
