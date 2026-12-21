# ASTRA batch 1 and the t=14–16 frontier

The t=12 and t=13 production samples suggest that the adaptive energy screen and capped integer walk merit testing at larger t. Their benefit at t=14–16 remains unmeasured. Subtree sizes, existing worker cuts, arithmetic cost and walk-cap exhaustion may all change the outcome.

## Observations from batch 1

The following estimates use production-tree samples at depth 6. The numerator is estimated saved descendant nodes, excluding the prefix already entered. Percentages at different depths overlap.

| Task | Estimated total nodes saved | Compiled C# CPU per call |
| --- | ---: | ---: |
| t12 A1/B0 L2 | 37.68% | 2.73 µs |
| t13 A1/B0 L2 | 38.18% | 2.77 µs |
| t12 B1 L2 | 19.21% | 4.40 µs |
| t13 B1 L2 | 18.72% | 3.96 µs |
| t13 B0 L2 | 72.62% | 1.14 µs |
| t13 A0 L2 | 62.01% | 1.53 µs |

These figures describe sample estimates, not complete-task native C timings. The only directly comparable pairs here are shared A1/B0 and B1 at L=2. Two t values do not establish a scaling trend. Keep the existing t12 B1 L2 depth-6 lookahead, whose measured complete-task reduction was 4.1×.

The batch included no L=5–7 production trees. No projected savings for those tasks are supported by this sample. Three Q lines were crossed by the separate fixed-pivot, 512-visit experiment. The 48-visit adaptive walk crossed none in the recorded sample, which does not establish output parity for other tasks.

## Arithmetic coverage

The experimental C draft returns retain outside its supported range, including when `L^(2t-1) > 2^72`.

| t | L4 | L5 | L6 | L7 |
| --- | --- | --- | --- | --- |
| 14 | supported | supported | supported | retain |
| 15 | supported | supported | retain | retain |
| 16 | supported | supported | retain | retain |
| 17 | supported | retain | retain | retain |

These entries describe this bound alone. Input, table and other implementation checks also apply. The draft has not been compiled or integrated into the worker, and C# measurements cannot establish its native C performance.

## Recommended next measurements

1. Compile and independently test the draft with overflow checks and positive controls. Prove any extension of arithmetic coverage before enabling exclusions.
2. Run on actual t=14–16 production prefixes, including expensive B1 and shared A1/B0 L=5–7 tasks. Test depths 5–9 and report each cell separately.
3. Measure node savings with inclusion probabilities, call cost and actual wall time. Compare against the existing production prunes and lookahead on identical work.
4. Check complete Q output where feasible and retain every prefix on errors, unsupported inputs, caps or timeouts. Shared A1/B0 prefixes require exclusion in both modes.
5. Investigate incremental maintenance of parent energy budgets, and validate any new implementation independently before production use.

The supplied batch includes exact replay material and a correction to an earlier checker’s reflected coefficient. The old certificate stream was replayed after that correction. These observations cover ordinary unit trace −2 cases; nonunits need separate treatment.
