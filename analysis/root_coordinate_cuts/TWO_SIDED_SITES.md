# Two-sided site bounds need tighter root intervals

**Defer an enumeration change.**\
Exact site values exclude neighborhoods of all `27` saved points at `t=14 L=6`.\
The simple upper bounds on the original intervals miss every one of those points, even after tightening distances once.

**Stop rule.** Require at least `13/25` new branch closures after `q11` and at least `2×` fewer enumeration nodes at `t=14 L=6`.\
A point is one configuration of roots.\
Closing a branch requires excluding all its configurations.

| Case | Local exclusions | Coarse exclusions |
|---|---:|---:|
| `A0` | 5/5 | 0/5 |
| `A1` | 15/15 | 0/15 |
| `B0` | 5/5 | 0/5 |
| `B1` | 2/2 | 0/2 |
| After `q11` | 25/25 | 0/25 |

- **Exact arithmetic on the archive.** Site `1` alone excludes a box of radius at least `0.000037` around each printed point.\
  All five coarse chord tests together admit integer targets throughout each box of radius `0.000001`.
- **Evidence only.** The archive reports floating solutions to earlier constraints.\
  The calculations below check the new inequalities, without certifying those old solutions.
- **Unknown.** Full branch closures, benefits on integral second-coefficient prefixes and node savings remain unmeasured.\
  No grid job, proof change or independent review.

Scope is trace −2 Pisot units at `d5eeaea3`.\
This follows the [five-site analysis in `#887`](https://github.com/d-day/pisot-search/pull/887).\
The [joint search](https://github.com/d-day/pisot-search/pull/885) stays closed.

## What the integer condition adds

The existing [`X` constraints](DERIVATION2.md) put lower bounds on five products.\
An actual polynomial must hit integers exactly, so large products cannot simply stand in for smaller allowed values.

As in §§7–10 of the derivation, strip the mask roots and every auxiliary factor declared in state `q`. Call the remaining polynomial $U$ and its $n$ free roots $x_i$. Its leading coefficient is $L>0$. For $j=0,\ldots,4$ write

$$
d_{ij}=|x_i-j|,\qquad P_j=L\prod_i d_{ij},\qquad
U(j)=\epsilon_j P_j,\quad \epsilon_j=(-1)^{\#\{i:x_i>j\}}.
$$

The sites are nonzero for $U$, including stripped sites, because the roots are simple. The current class gives the even-input and odd-input parity bits.

Take all signs from free-root counts, splitting at missing integer sites first. A state `w` factor belongs to the companion only.

For a box with outward distance intervals $[a_{ij},b_{ij}]$, a necessary condition is a **single** signed integer vector $v$ of that class and signs satisfying

$$
\left\lceil L\prod_i a_{ij}\right\rceil
\le m_j=|v_j|\le
\left\lfloor L\prod_i b_{ij}\right\rfloor,\qquad m_j\ge1.
$$

Require $k!\mid\Delta^k v_0$ for $k=2,3,4$, where $\Delta v_i=v_{i+1}-v_i$. These are necessary by expanding in falling factorials. They suffice for integer interpolation on the five sites by the same expansion, without imposing any root conditions.

With parity fixed they reduce to

$$
v_3\equiv v_0\pmod3,\qquad v_4\equiv v_1\pmod3,\qquad
v_4+v_0\equiv2v_2\pmod8.
$$

The coordinate periods are $(24,6,4,6,24)$. For each of the `72` compatible residue tuples, intersect **each** magnitude interval with its arithmetic progression. There are `12 × 3 × 2` choices at the first three sites, then one residue at each remaining site.

Discard a tuple only if some progression is empty. Retaining a smaller vector and discarding every larger one, valid for lower bounds alone, fails now. For example, the all-ones vector cannot replace $(1,1,1,1,25)$ when the last interval starts at `25`.

After the interval test, if a progression has several values, bisect by integer index and carry the first and last allowed magnitudes $A,B$ of each part. This avoids a separate branch per large endpoint value. A singleton has $A=B=m_j$.

## A sound upper bound for the existing certificates

The old tangent method needs concave inequalities that are nonnegative at a solution.\
Negating the sum of logarithms gives a convex function, so it cannot serve directly.

For a fixed site and sign each distance is affine. The lower condition is the existing concave expression $\log(L/A)+\sum_i\log d_i\ge0$. The same lower bound gives a positive distance floor even when an endpoint touches the site.

$$
a_i\gets\max\left(a_i,\frac{A}{L\prod_{k\ne i}b_k}\right).
$$

Reject a zero upper distance or an empty interval first. For $0<a_i<b_i$, let $c_i$ be the straight line joining the two endpoint values of the logarithm. At a fixed positive distance use the constant logarithm. Then

$$
c_i(d)=\frac{b_i-d}{b_i-a_i}\log a_i+
\frac{d-a_i}{b_i-a_i}\log b_i,\qquad
\log(B/L)-\sum_i c_i(d_i)\ge0.
$$

Indeed $c_i(d)\le\log d$, and the true product is at most $B$. Add the affine inequality to the old tangent proof with its own nonnegative multiplier. For $n=0$ test the constant $U=L$ directly.

**Outward rounding.** Enclose $\log(B/L)$ from above and both endpoint logs from below, then interpolate the lower enclosures. The interpolation weights are nonnegative on the box.

Form rational slopes only after enclosing the endpoint logs. Rounding a slope alone need not preserve the direction.

Restrict the tangent box to the tightened distances or retain them as explicit linear slacks and use the affine extension. Do not take a logarithm of zero. The proof needs a negative upper bound, or zero with an independently strict positively weighted slack.

### A refinement using the second coefficient

An exact square sum can recover some of the gap between the logarithm and its chord.\
This is available only on a fixed second-coefficient slice or with a certified bound on that sum.

Let $[l_i,h_i]$ be the corresponding root intervals at this site. Since $(\log d)''=-1/d^2$, subtracting a quadratic with curvature $-1/b_i^2$ leaves a concave function. Thus for a common $0\le\lambda\le\min_i 1/(2b_i^2)$,

$$
\sum_i\log d_i\ge\sum_i c_i(d_i)+
\lambda\left[\sum_i((l_i+h_i)x_i-l_i h_i)-\sum_i x_i^2\right].
$$

Use the exact free square sum from [§13](DERIVATION2.md), subtracting all fixed roots, or an **upper** bound on it. The resulting right side is affine.

Using different weights inside the sum would require more than the unweighted square sum. The coarse result below excludes this strengthening.

## Exact neighborhoods removed by site 1

The smallest allowed magnitude at odd inputs is $m=1$ for odd parity and $m=2$ for even parity.\
Every archived product at site `1` lies strictly above $m$ and below $m+2$.

Read the free `y` coordinates as decimal fractions from the [`27` JSON records](certs/witness_points_t14_L6.jsonl), ignoring the final text line. Set $d_i=|1-y_i|$, $p=6\prod_i d_i$ and $S=\sum_i1/d_i$. The table gives the following radius in millionths.

$$
r=10^{-6}\left\lfloor10^6(1-m/p)/S\right\rfloor.
$$

If $|x_i-y_i|\le r$ then $rS<1$. Multiplying the factors $1-r/d_i$ gives strictly more than $1-rS$ because at least two terms are positive perturbations. Also $1+r/d_i\le1/(1-r/d_i)$. Hence

$$
m\le p(1-rS)<P_1\le p/(1-rS)\le p^2/m<m+2.
$$

The last comparison follows from $1<p<1.539$ in odd classes and $2<p<2.061$ in even classes. This excludes that entire box in the stated class, regardless of the companion. No logarithm or solver tolerance enters the comparison.

### Row evidence

The first column gives row, case, mask, class and $A_1$.\
The signed targets in the middle are for the **coarse relaxation** below.\
The radius in the last column is for the **exact site test** above.

| Record | Signed targets | Millionths |
|---|---|---:|
| 1 `A0/0/11/39` | `1,1,-1,31,34933` | 3492 |
| 2 `A0/0/11/40` | `1,1,-1,109,48781` | 2498 |
| 3 `A0/0/11/41` | `1,1,-1,163,72517` | 2447 |
| 4 `A0/0/11/42` | `1,1,-1,169,112621` | 256 |
| 5 `A0/0/11/43` | `1,-1,1,517,20417` | 37 |
| 6 `A1/0/01/36` | `2,1,-2,-37,34690` | 1967 |
| 7 `A1/0/01/37` | `2,1,-2,-25,45874` | 1928 |
| 8 `A1/0/01/38` | `2,1,-2,-7,60898` | 721 |
| 9 `A1/0/11/35` | `1,1,-1,-47,31237` | 3151 |
| 10 `A1/0/11/36` | `1,1,-1,-23,36853` | 1762 |
| 11 `A1/0/11/37` | `3,1,-1,-3,46051` | 890 |
| 12 `A1/0/11/38` | `1,1,-1,13,65005` | 2969 |
| 13 `A1/0/11/39` | `1,1,-1,19,85381` | 1487 |
| 14 `A1/2/01/36` | `-2,-1,8,-83,11114` | 350 |
| 15 `A1/2/01/37` | `-2,-1,4,-29,16202` | 228 |
| 16 `A1/2/01/38` | `-2,-1,2,19,28214` | 1013 |
| 17 `A1/2/11/36` | `-1,-1,5,-79,11051` | 360 |
| 18 `A1/2/11/37` | `-1,-1,5,-31,15851` | 245 |
| 19 `A1/2/11/38` | `-1,-1,5,-1,16475` | 1007 |
| 20 `A1/2/11/39` | `-1,-1,5,23,23411` | 677 |
| 21 `B0/0/00/34` | `2,2,-2,-52,170` | 1572 |
| 22 `B0/0/00/35` | `2,2,-2,-4,26` | 87 |
| 23 `B0/0/00/36` | `2,2,-2,32,482` | 242 |
| 24 `B0/0/01/36` | `2,1,-2,-13,34` | 18264 |
| 25 `B0/0/01/37` | `2,1,-2,-277,298` | 10575 |
| 26 `B1/0/10/31` | `1,2,-1,-506,101` | 301 |
| 27 `B1/0/10/32` | `1,2,-1,-500,77` | 114 |

Rows `14` and `17` are the two `q11` wins inferred from the [old ranges](certs/gcs-cent1/claims_t14.jsonl).\
The [later report](certs/claims-t14-8/claims_report.txt) also covers row `9`.\
Do not credit these earlier exclusions to the new test.

The [`153` open masked pairs](certs/gcs-cent1/collect_l2_t14_fixed.log) have no corresponding point list here.\
A local exclusion does not close a pattern, parity branch or pair.

## Why the coarse chords miss all 27

The original root intervals leave enough error in a **single logarithm per site** to hide the gap to an admissible integer.\
This section gives a reproducible arithmetic bound on that error using the printed data.

Use the roots of `c5` and `c7` and all integer cuts, adding `3` where missing.\
Use the indicated singleton targets, apply the distance floors simultaneously **once** from the original upper distances, then take the chords.\
Keep the rest of the root pattern unchanged.

The following statements apply throughout the coordinate boxes of radius $h=10^{-6}$ about the printed roots. They concern only the new site inequalities. The boxes do not certify the earlier log constraints, the two traces or any later splits.

### Check the targets

For each row the signed targets satisfy the class, signs and three congruences above.\
The products can be enclosed by integer multiplication without root finding.

Put $D_{ij}=|10^6j-10^6y_i|$. The exact decimal inputs give

$$
1\le\frac{6\prod_i(D_{ij}-1)}{10^{6n}m_j}
\le\frac{P_j}{m_j}\le
\frac{6\prod_i(D_{ij}+1)}{10^{6n}m_j}\le Q_*,
$$

where $Q_*$ is in the table below. Thus all five lower bounds hold throughout the small box. They also imply every individual distance floor.

For example, the last two magnitudes can be increased from a lower-bound vector by multiples of `6` and `24` until the left inequality would fail.

### Bound the error with one distance

Use the first root for site `0`, the first above `1` for site `1`, the last below `2` for site `2`, the nearest to `3` for site `3` and the last for site `4`.\
All choices refer to free roots.

Write $b_i$ for the original upper distance at the selected site. For a selected interval touching the site, the tightened interval contains $[b_i/K,b_i]$ as soon as

$$
6\prod_k b_k /m_j\ge K.
$$

Indeed the floor is $b_i/(6\prod_k b_k/m_j)$. No other site tightens this interval in the first pass.

Each original interval touches at most one site, and at every non-touching site the near-to-far distance ratio is above $1/9$. All original product ratios on the left are at least nine.

For rows `5,26,27` at site `3` the chosen interval does not touch the site. Its distances run from about `0.247` to `1` before tightening.

The original product ratio there exceeds `11`. Even after the site-`4` floor, the interval contains $[1/4,3/4]$.

Take $b=b_i$ in the touching case and $b=3/4$ in the exception. On $[b/K,b]$ put $z=d/b$. The chord on this smaller interval lies at least as high as the actual chord by concavity. The ratio between the true distance and the exponential of the smaller interval's chord is

$$
F_K(z)=zK^{(1-z)/(1-1/K)}.
$$

The logarithm of $F_K$ is concave, so its minimum on the listed $z$ range is at an endpoint. At **both** endpoints $F_K(z)>Q_*$. The selected term alone therefore reduces the chord product below $m_j$, and all other terms only reduce it further.

In particular a singleton upper bound passes even though the true product at site `1` is strictly too large. The same targets pass all five coarse tests at once. This does not say that a common polynomial realizes the targets.

### Arithmetic for the group bounds

The first column gives the site and row numbers.\
The second gives $K$ and an outward range for $z$.\
The third is an upper bound for the real product divided by its target magnitude.

| Site/rows | $K$/$z$ | $Q_*$ |
|---|---|---:|
| `0 / 1-5,21-25` | `28 / .38–.54` | 1.07 |
| `0 / 6-8,11-13` | `96 / .44–.53` | 2.88 |
| `0 / 9-10` | `190 / .47–.54` | 5.06 |
| `0 / 14-20` | `34 / .47–.61` | 2.20 |
| `0 / 26-27` | `230 / .55–.565` | 5.98 |
| `1 / 1-23,26-27` | `10 / .43–.70` | 1.076 |
| `1 / 24-25` | `23 / .46–.52` | 1.54 |
| `2 / 1-13,21-27` | `30 / .32–.64` | 1.84 |
| `2 / 14-15,17-20` | `13 / .48–.52` | 1.77 |
| `2 / 16` | `44 / .50–.52` | 2.60 |
| `3 / 1-4,6-7,9-10,14-15,17-18,21,23` | `27 / .05–.32` | 1.251 |
| `3 / 8,11-13,16,20,24` | `210 / .012–.057` | 1.36 |
| `3 / 19` | `3800 / .009–.010` | 4.26 |
| `3 / 22` | `1000 / .017–.018` | 1.96 |
| `3 / 25` | `14 / .52–.53` | 1.02 |
| `3 / 5,26-27` | `3 / .44–.59` | 1.012 |
| `4 / 1-20` | `9 / .13–.37` | 1.002 |
| `4 / 21,23,25-27` | `2000 / .001–.0032` | 1.19 |
| `4 / 22,24` | `21000 / .00029–.00038` | 1.522 |

To reconstruct the intervals, bracket the five roots of $y^2-3y+1$ and $y^3-5y^2+6y-1$ by consecutive millionths. The left numerators in ascending order are

$$
198062,\quad381966,\quad1554958,\quad2618033,\quad3246979.
$$

Opposite signs at each bracket's ends and the degrees suffice. Insert `0,1,2,3,4` as exact knots. Use the neighboring knots enclosing each free coordinate.

For a lower bound on $6\prod b_i/m_j$, replacing each far distance by the distance to its nearest-thousandth rounded knot minus `0.001` suffices.

For $z$ bound the numerator by the printed distance plus or minus $h$ and the denominator by the knot brackets. To check all `38` endpoint comparisons with integers, let $e=\lfloor1000(1-z)K/(K-1)\rfloor$ and clear denominators in

$$
z^{1000}K^e>Q_*^{1000}.
$$

Rounding the exponent down weakens the lower bound and still passes. The argument also applies to outward enclosures of the original boxes, since these can only loosen the floor and chord. Repeated propagation, finer boxes and the square correction are outside this comparison.

## Which refinement is worth testing?

Target small products at site `1` first.\
The original intervals miss the exclusions, while splitting a large value at site `4` into thousands of integers can be expensive.

For $0<a_i\le d_i\le b_i$ the chord error is at most $(b_i-a_i)^2/(8a_i^2)$ by the second derivative bound. At a point with product $p>B$, the following inequality guarantees that the upper chord rejects that point.

$$
\sum_i\frac{(b_i-a_i)^2}{8a_i^2}<\log(p/B).
$$

For row `5` the site-`1` ratio exceeds `1.00061` even in the millionth box. With `12` terms, relative widths $(b_i-a_i)/a_i\le0.019$ give total error at most `0.0005415`, below $0.00061/1.00061\le\log(1.00061)$. This is sufficient precision at the point, not an estimate of the number of splits.

Try the exact product interval before any chord.\
If still open, use the square correction when available and prioritize the greatest error term.\
Split free roots at reduced rationals with denominator not dividing $L$, preserving every distribution as in [§13](DERIVATION2.md).

For a child confined to an exclusion neighborhood, the direct product calculation can finish earlier than the uniform width rule.\
A point on a subdivision boundary must remain covered.\
A split budget exhausted elsewhere leaves the branch open.

## Certificate and independent checker

The [current checker](certify2.py) records lower constants in `xmin`.\
A two-sided certificate needs the actual progression or value, the interval bounds and how each bound was obtained.

1. **Scope.** Version the new records separately.\
   Pin unit scope, trace, $t,L$, case, mask, quotient class, factor states, cut order, counts, companion positions, coefficient ranges and parent hashes.
2. **Split.** A proposed `site_range` names the signed residue tuple and inclusive progression indices at each site.\
   Reconstruct signs, all initial tuples and the entire partition independently.\
   Reject missing children, false emptiness and incompatible earlier residue states.
3. **Propagate.** Record every tightening in order with its input box and certified premises.\
   On a new state `q` discard stale site bounds, regenerate quotient parities and cover both choices where division loses parity.\
   Reapply the existing `B0` restriction to the full $Q$.
4. **Leaf.** Store exact fractions for multipliers, tangent coordinates, endpoint enclosures and optional square weight.\
   Rebuild the product test, distance signs, chord and strictness.\
   Never treat a numerical optimizer's residual as a certificate.
5. **Aggregate.** Union checked leaf ranges and intersect over every child of a complete split.\
   Intersect over starting patterns, classes and all eight masks before exporting any prefix.\
   A missing or timed-out child grants no exclusion.

Follow [`#710`](https://github.com/d-day/pisot-search/pull/710) with a fresh implementation from this specification.\
Share no code for signs, propagation, log enclosures, pattern children or interval coverage with the generator.

- **Replay.** Reconcile the old `1,296` claims, `12,170,024` primary certificates and `83,875` later copies separately.\
  Pin winners and input hashes.\
  Compare every new covered interval and the final prefix manifests.
- **Plant.** At each of the [`937` units](data/units1.json) use its own trace, actual site magnitudes and quotient factors.\
  Preserve the degree-38 unit, exact endpoints, constant quotients and both signs.\
  Reject out-of-scope non-unit use.
- **Mutate.** Reverse a chord inequality, round an endpoint inward, subtract the wrong fixed square, drop a residue, substitute a smaller value, reuse a parent floor or lose a shared case.
- **Gate.** Require zero failed valid records, uncovered claims, unexplained differences, accepted invalid controls and lost units.\
  Incomplete replay fails the gate.\
  Require independent mathematical review and Drew's separate proof approval.

## Expected savings and cluster proposal

Budget **`1.00×` incremental shrink** in each of `t=14 L=5`, `t=14 L=6`, `t=15 L=5` and `t=15 L=6`.\
This model credits no measured savings.\
Neither point counts nor earlier pair percentages determine subtree weights.

If $f$ is the fraction of baseline nodes reachable by new exclusions and $r$ the fraction of that work removed, the ratio is $1/(1-fr)$. Twofold shrink requires $fr\ge1/2$. No confidence interval for the actual ratio exists yet.

**Defer the pilot.** The [searcher](../../rust/certsearch/src/pat.rs) lacks upper site states and the [sampler](../sounding_job.py) lacks matched prefix manifests.\
First propose the dashboard wiring in a separate small PR.\
The old [Looking Glass comparison](LOOKING_GLASS_P0.md) supplies no inherited cut strength.

### Design if reopened

Test whether the new bounds close whole branches before paying to sample enumeration.\
Start only at `t=14 L=6`.

1. **Certificate trial.** Freeze the original `25` branches and a separate current workload.\
   Compare lower-only with two-sided bounds using the same lattice, factors, caps and budgets.\
   Report direct-product, chord and square-correction hits, propagation rounds, peak children, setup time and undecided cases.
2. **Decision.** Require `13` new complete closures versus the matched baseline.\
   Stop if `13` branches demonstrably survive.\
   An unfinished trial gives no estimate of complete closures.
3. **Sampler.** Keep all production cuts, earlier prefix tables and whole-cell caps identical in arms `A` and `B`.\
   Add only the new checked intervals to `B`.\
   Include every eligible first-coefficient slice and count the shared tree once.
4. **Pairing.** Use `20` independent batches of `100` paths per slice and arm, pairing random choices by batch, mode, cell, slice and prefix.\
   Recompute child counts for each arm, retain visited ancestors and record empty slices.
5. **Weights.** For each path sum the successive products of accepted branching counts, including the visited slice root.\
   Average within each slice, then sum slices per batch.\
   Report search, certificate, compilation and verification times separately.

For paired batch totals $X_b,Y_b$ with positive mean denominator, use the ratio of means and approximate `95%` interval

$$
R=\bar X/\bar Y,\qquad
R\ \pm\ t_{0.975,19}\frac{\operatorname{sd}(X_b-RY_b)}{\sqrt{20}\,\bar Y}.
$$

Cross-check by paired batch bootstrap, seed halves and largest path contributions.\
Stop below `2×` if the upper endpoint is below it.\
Advance only if the lower endpoint reaches `2×` and matched elapsed time improves.

An unstable estimate or interval crossing the threshold remains undecided.\
Obtain separate approvals for other bands.\
Never pool their ratios with equal weights.

### Modelled sampler cost

Only the existing production baseline was previewed at `d5eeaea3`, `2,000` paths per slice.\
`job.py status` reported `status_fleet`, age `130 s`, `oci-e5-ad1` stopped and wakeable, eight cores.\
`job.py start two-sided-cost-preview --pick-only` returned

`placement: no node is up that can take it; picked oci-e5-ad1 (cheapest eligible, $0.14/h)`

- **Time.** [Phase 0](LOOKING_GLASS_P0.md) used `75 s` per production pass over seven values of `L` on six cores.\
  Allow two such passes and double for full slices and instrumentation, a guess of `300 s`.
- **Cost.** Add `84 s` cold start and `45 s` grace.\
  The `429 s` estimate costs about `$0.017` or `$0.023` with the `1.35×` budget factor.\
  Generation and replay need separate estimates.
- **Limit.** Propose `10 min` total and `$0.04` maximum for the sampler alone.\
  Stop at the limit, feed loss, pin mismatch or lost control.\
  Save incomplete batches with no proof credit.

Before launch reread [`TEST_RUNS.md`](../../docs/TEST_RUNS.md), refresh status and repeat `--pick-only` for the actual pinned job.\
Show Drew the new placement, price and purpose for approval.\
Nothing was launched here.

Use `job.py start` with `--program`, `--code`, `--what`, `--learn`, `--series`, `--cell-feed yes` and `--wake auto` only after approval.\
Immediately run `job.py wait <id> --poll 5`.\
Record benchmarks via `analysis/bench_history.py`.

Write `active` and `done` per cell through `run.json`, `ckpt/`, `results.jsonl` and `stages.json`.\
Distinguish sampling, certificate search and verification.\
A missing feed invalidates the trial.

## Enumeration and ranked next steps

Site products depend on the unknown tail of $Q$.\
Use them offline to generate checked prefix exclusions and keep all new behavior off by default.

- **Caps.** Leave the [`worker.py`](../../muse-resume/pipeline/worker.py) test-only `PISOT_TEST_COORD_CAPS=1` gates unchanged.\
  First excluded `L` is `7` at `t=14` and `8` at `t=15` except `B1` at `7`.
- **Compile.** Preserve holes and convert with $E_1=2tL-A_1$ and $E_2=A_2-L\binom{2t}{2}+(2t-2)E_1$.\
  Avoid the shifted `a1`.\
  Pin tables in [`q_search.py`](../../muse-resume/pipeline/q_search.py), [`enum_q.c`](../../muse-resume/pipeline/enum_q.c), caches, both sampler passes and resumes.
- **Share.** Skip a shared `A1B0` prefix only when every live case is covered.\
  Missing coverage keeps work.\
  Count lookups, gaps, hits, shared retentions and skipped subtrees.
- **Guard.** Check off-mode identity, boundary and resume equivalence, known units and every baseline-only candidate.\
  Require approval for certificate changes, proof use and any `ENUM_Q_VERSION` change.

The next work should determine whether the narrow local exclusions join up to cover whole branches.

1. **Recover the actual level-2 intervals.** Reconcile the archive vintages and identify the open pairs with narrow root boxes at site `1`.
2. **Prioritize the direct integer interval and square correction.** Price that certificate trial separately before building an enumeration adapter.
3. **Defer broad subdivision and sampling.** Revisit only after complete coverage results warrant their cost.
