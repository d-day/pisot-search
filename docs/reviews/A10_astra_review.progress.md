# A.10 independent review log

**TL;DR** This records the order of the independent checks on `5bfccde8764fdf2aa24d2ac958ad9eedf05fd9de`.

1. Fetched `origin/main` and created `review-a10` on Windows.

2. Read the worker, polynomial definitions, witness JSON and optimiser encoding before opening the existing checker or any review.

3. Identified 40 worker branches, 79 ordinary records and two records splitting the remaining case by `g4`.

4. Derived the encoding from the signed reciprocal difference. Reflecting the roots leaves the case A root in the free set, so `n = 2t + [A]` and `d = delta`.

5. Derived the resultant and weighted residue bound, the Hermite majorant via discrete Fourier coefficients, and a tangent in the first moment. The final log coefficient is the degree plus absent weights. Both the value and derivative at the threshold must be bounded above.

6. Read the rules in `docs/TEST_RUNS.md`. The requested local check evaluates a fixed list of rational inequalities and compares table entries. It runs no search or grid jobs.

7. Completed `analysis/astra/review_a10.py` independently. The first replay passed all 81 records and 40 branch comparisons in 0.56 s on Windows, before reading `caps_check.py` or any review.

8. The replay uses a 12-term lower bound for the positive Fourier weights, a two-sided constant bound from the integral test, and 13-term log intervals after binary scaling.

9. Compared the completed derivation with `caps_check.py`, A.1 and item 10. The existing `low` replay passed all 40 branches under WSL in 1.10 s.

10. Tested malformed weights in memory. Negating the weight alone in row 9 failed the value test. A synthetic split at B2.0 failed the slope test at 2, then passed at 3 with a negative absent-site weight. No input file changed.

11. Counted 546 eligible static skips from interval lengths. The independent replay bounded the largest value by −0.060466 and the largest slope by −0.043279.

12. Drafted the report with its 40 rows generated from the replay. The first strict docs check flagged 12 source anchors and 13 long paragraphs.

13. Kept line references in the link text and split the paragraphs. Strict docs lint passed with zero warnings. Inspected the rendered Markdown tables and findings.
