# ASTRA batch 1 | Production cost and certified prefix cuts

**Port the 16-row known-moment screen first, with a switch for a 48-visit integer walk.** Use depth 6 for the first C benchmark. Only the most restrictive row per factor state enters recursion. The single offline pivot was cheaper to prepare but lost enough pruning that the larger table generally paid for itself. Preserve the existing depth-6 lookahead on t12 B1 L2. Nothing here matches its measured 75.69% node reduction.

## Depth 6, 48-visit walk

| Task | Prefixes % | At depth % | Total nodes saved % | Large subtree % | CPU us/call |
|---|---:|---:|---:|---:|---:|
| t12 A0 L3 |84.58|67.60|55.16|54.54|1.75|
| t12 A1/B0 L2 |73.82|49.70|37.68|35.16|2.73|
| t12 B0 L3 |90.18|65.95|57.60|54.70|1.36|
| t12 B1 L2 |53.79|25.20|19.21|10.87|4.40|
| t12 B1 L3 |49.09|17.60|15.27|7.69|5.00|
| t13 A0 L2 |87.67|70.45|62.01|56.85|1.53|
| t13 A1/B0 L2 |74.93|42.00|38.18|28.85|2.77|
| t13 B0 L2 |93.09|80.00|72.62|67.14|1.14|
| t13 B1 L2 |47.10|20.45|18.72|6.12|3.96|

These rows are estimates. At t13 B0 the depth estimate has a 1.98 percentage point design standard error. On t13 shared and B1 the larger gross savings at depth 7 come with many more calls. Depth 6 looks better after charging for calls at 10 us per worker node. CPU numbers are compiled C# process times in this environment. The C header has not been compiled or integrated. Tables are warm and per-call figures exclude setup. Native measurements on the workers could change the ranking.

## Attribution and cost

- The depth-6 known-moment screen alone saves an estimated 70.11% of all t13 B0 nodes and 59.48% on t13 A0. At t12 B1 L2 it saves 16.89%. Adding the 48-step walk gains 0.60 to 2.53 percentage points over the nine tasks there. The historical lookahead starts from a different, stronger intersection. Its gain should not be attributed to this walk.
- At t12 B1 L2 depth 6 a single preselected pivot per state saves 10.35% at cap 48 and 13.57% at 512. The latter costs 30.79 us against a 12.90 us break-even estimate. All 45 adaptive walk48 group means were below 7 us on the uniform or census records. Caps bound work, not elapsed time.
- The terminal Schur interval screen added no cuts at cap 48. The in-walk Toeplitz predictor added at most 2.14 percentage points to walk48 across all groups at the same cap. At t12 B1 L2 depth 6 it cost 38.49 us total against a 18.98 us break-even. Spend that budget elsewhere.
- Joint projection added up to 13.49 points beyond walk48 at t12 B0 L3 depth 7, but the Python implementation is expensive. Splitting 4/5/7 beyond joint added at most 0.71 points. The 64-mask A2 known-moment test added under 0.002 points beyond walk48. It includes the 11 and 13 sites. These are measured variants, not bounds on every possible optimization. No radial test was used.
- The shared task requires independent rejection by both modes. The only variant hitting any recorded Q lines was pivot512. At the census it crossed t12 shared source lines 25026 and 25105 and t13 shared line 121949, zero-based. They pass the exclusion checker as ordinary unit impossibilities. **Do not deploy pivot512 if the Q stream must be unchanged.** Absence of hits elsewhere is not a guarantee on unobserved rows.

## Expensive region

The certified outer windows for the first lift coefficient are below. Every integer in a window is retained by this specific bound. No production L=5..7 tree appears in this pack.

| t | mode | L5 | L6 | L7 |
|---:|---|---|---|---|
|12|B1|20..38|27..46|35..54|
|12|A1/B0|24..44|32..53|41..61|
|13|B1|19..40|26..49|35..57|
|13|A1/B0|24..46|32..56|41..65|

frontier.csv enumerates retained coefficients through t=16. For smaller A1 the pole mass must be positive, so A1 > L^2/2 + (2+e-d)L. The trivial upper bound is 2tL by the first moment. For each omitted integer between those bounds the known moment exhausts the budget for both cube states in each relevant mode. These are outer bounds. The worker may already enforce stronger conditions. There is no new whole-case closure or worker-hour estimate here.

## Reading and checking the files

- scores.csv has all 45 task/depth pairs. For each stage, plain_pct uses uniform records, depth_pct is 100 times sum of subtree_nodes / incl_prob over exclusions divided by the recorded depth total. se_pp uses the square root of sum (1-p)(nodes/p)^2 with the same denominator and scaling. total_saved_pct subtracts the already entered node per excluded prefix before weighting and divides by whole-task nodes. The t-8 level uses the exact census. Deeper levels use PPS. Percentages across depths overlap.
- top_threshold is the empirical 90th percentile from the uniform sample or census. top_depth_pct is the ratio of weighted excluded node mass to all weighted node mass at or above that threshold, including ties. This estimates a large-subtree group, not exact top-decile membership. cpu_us uses uniform/census calls, pps_us uses PPS calls. break_even_us is 10 times estimated saved nodes divided by all prefixes at the depth. Timing resolution is limited and Python timings are not directly comparable to compiled timings.
- increment.csv measures the extra exclusion set at the same depth by source ID. The joint and sites tests require 2j+1 >= t and at least three unknowns. Missing rows indicate deferral. general.py accepts arbitrary t and depth, returning retain at depth zero or unsupported stages. It offers arbitrary precision reference tests. Its walk can intersect four forms, unlike the measured one-row recursion. Interval tests here are a derivative stability test and a predictor, not a reproduction of the old box subdivision.
- PORT.md gives arithmetic, proof details and the integration contract. Use Python 3.10+ with assertions enabled. From a clean extraction run **python verify_all.py**. It checks file integrity, independently proves the recorded exclusions, reruns the corrected prior verifier and regenerates the numerical tables. Only a successful final PASS counts. A failure, timeout or incomplete replay means retain. The three proof families use exact arithmetic. The measured CPU times are observations, not mathematical claims.
- Each TSV proof record contains task, unknowns, sample, group count, stage, cap, CPU ticks, repeats, overflow count, then comma-separated zero-based input line IDs. Stages 0 through 7 follow report.LABEL. Each .proj record contains unknowns, sample, local stage (0 joint, 1 sites), count, seconds and IDs. For overlapping claims a single sufficient proof per excluded input within a proof family is replayed. The checker certifies impossibility, not every internal path of the producer. The pack is pinned by SHA-256. Timing reruns change the files, so use a separate scratch copy.
- **Prior correction.** The older independent.py terminal reflection omitted the last L in endpoint tests. The corrected line is G=A+(a,)+A[::-1]. Use the included replacement with the prior bundle. Its full stream passed again after correction. The prior discovery code computed endpoints directly. No worker code was changed.
