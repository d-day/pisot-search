# Does the third coefficient close enough branches?

**Defer level 3 and try the full congruence lattice next.**\
The third moment alone closes **zero** of the `153` archived masked pairs at `t=14, L=6`.\
Even when the square and cube must agree on a distribution inside each original root interval, the old points leave room for integer triples.

**Stop rule.** Drop level 3 if it closes fewer than `13/25` original parity branches or saves less than half the level-2 nodes at `t=14, L=6`.\
A branch must lose every allowed second and third coefficient across all its patterns.\
Count no earlier wins.

- **Proved here, subject to review.** Every archived pair admits at least six integral third coefficients for the real-root and mask conditions alone.
- **Evidence.** The new moment inequalities fit all `27` printed configurations after a tiny first-moment correction.\
  For `24/25` post-`q11` configurations the constructed second coefficient is also on the archived open list.
- **Unknown.** No full level-3 branch decision or incremental node ratio has been measured.\
  Finer splits could change the result.\
  The evidence misses the investment threshold, but does not prove the full method fails it.

This is a proposal for trace −2 Pisot **units** only, based on `d5eeaea3`.\
No new exclusions, joint tree, deployment or proof credit.\
The [joint search](https://github.com/d-day/pisot-search/pull/885) stays closed.

## Which branches count?

A mask records which of `1,2,3` are roots of $Q$.\
A class gives the even-site and odd-site parities of the remaining polynomial.\
A masked pair counts once per mask, even when two masks lead to the same enumerator prefix.

| Case | Classes | Masked pairs |
|---|---:|---:|
| `A0` | 5 → 5 | 789 → 60 |
| `A1` | 15 → 13 | 1,274 → 68 |
| `B0` | 5 → 5 | 640 → 21 |
| `B1` | 2 → 2 | 324 → 4 |
| All | 27 → 25 | 3,027 → 153 |

The middle column tracks the [stored points](certs/witness_points_t14_L6.jsonl) through the [two reported `q11` wins](README.md).\
Rows `14` and `17` are the two classes of `A1`, mask `2`, $A_1=36$, absent from the [final root list](certs/gcs-cent1/claims_t14.jsonl).\
This identifies the rows by reconciliation, without replaying the retries.

The right column comes from the [corrected level-2 log](certs/gcs-cent1/collect_l2_t14_fixed.log).\
There are `19` distinct (case, mask, first coefficient) branches.\
The `19` open mask-`2` pairs duplicate mask-`0` pairs, leaving `134` case-specific prefixes and `127` if `A1B0` shares the seven common pairs.

**Keep vintages separate.** The [later report](certs/claims-t14-8/claims_report.txt) also covers `A1`, mask `0`, $A_1=35$ (row `9`, formerly `16` pairs).\
It gives aggregate level-2 counts, not a replacement pair list.\
Freeze the old cohort for comparison and rebuild the deployment denominator from pinned claims.

## From three coefficients to three sums

The prefix fixes the first three sums of powers of the roots.\
Use the positive leading coefficient convention of [`DERIVATION2.md` §§2, 13](DERIVATION2.md) in each of `A0`, `A1`, `B0` and `B1`.

For $t\ge3$ let $Q(y)=\sum_{j=0}^t(-1)^j E_j y^{t-j}$ with $E_0=L>0$. Write $A_j$ for the coefficient of $z^{2t-j}$ in $z^tQ(2+z+1/z)$. Expanding $z^j(1+z)^{2t-2j}$ gives

$$
\begin{aligned}
A_1&=2tL-E_1,\\
A_2&=L\binom{2t}{2}-(2t-2)E_1+E_2,\\
A_3&=L\binom{2t}{3}-\binom{2t-2}{2}E_1+(2t-4)E_2-E_3.
\end{aligned}
$$

The diagonal entries are ±1, so each integer prefix has exactly one integer image. Never insert the pipeline's shifted `a1`. Newton's identities give $p_j=\sum_i y_i^j$ as

$$
p_1=E_1/L,\qquad p_2=p_1^2-2E_2/L,\qquad
p_3=p_1^3-3p_1 E_2/L+3E_3/L.
$$

At fixed $A_1,A_2$ increasing $A_3$ by one decreases $p_3$ by $3/L$. At fixed $A_1$ it is affine jointly in $A_2,A_3$, but the admissible third range moves with the second. One interval spanning a gap such as `A0`, $A_1=43$, would lose information.

### An exact finite range

Subtract the contributions $F_j$ of the mask and all factors declared to divide $Q$.\
Use $s_j=p_j-F_j$ for the $n$ remaining roots.

For a monic factor with next coefficients $b_1,b_2,b_3$ (pad with zeros), its cube sum is $-b_1^3+3b_1b_2-3b_3$. Include each root once.

A factor fixed only in the companion contributes nothing here. The companion trace remains (5) of `DERIVATION2.md`. Its next coefficients are still unknown.

For $n>0$ require $0<s_1<4n$ and $s_1^2/n\le s_2<4s_1$. Apply Cauchy–Schwarz first with weights $y_i$ and then with weights $4-y_i$ to the values $y_i$. This gives

$$
s_2^2/s_1\ \le\ s_3\ \le\
4s_2-\frac{(4s_1-s_2)^2}{4n-s_1}.
$$

Both inequalities are strict for distinct roots when $n>1$. With one root require $s_j=s_1^j$ for $j=2,3$. With none require all three sums zero.

Use the mask alone for the starting range, then recompute after each factor declaration.

If $p_3=K-3A_3/L$ and $D,U$ are the displayed lower and upper bounds plus $F_3$, the open case gives the inclusive integer range

$$
\left[\left\lfloor L(K-U)/3\right\rfloor+1,\
      \left\lceil L(K-D)/3\right\rceil-1\right].
$$

Use exact fractions even for negative endpoints. An empty range closes just that pattern. For fixed $E_1,E_2$ the order reverses when converting an $A_3$ interval to $E_3$.

### What carries over from level 2

On each free interval $[l_i,h_i]\subseteq[0,4]$ use rational outward bounds.\
The cube is convex there, so its negative is concave and its chord lies above it.

$$
\begin{aligned}
C_-&=s_3-\sum_i y_i^3\ge0,\\
C_+&=\sum_i[(l_i^2+l_ih_i+h_i^2)y_i-l_ih_i(l_i+h_i)]-s_3\ge0.
\end{aligned}
$$

At a unit $C_-=0$. Add $\mu_3 C_-+\sigma_3 C_+$ to the level-2 function, with nonnegative rational multipliers. The new gradient component is $-3\mu_3 y_i^2+\sigma_3(l_i^2+l_ih_i+h_i^2)$.

The tangent inequality still holds because the new diagonal Hessian entries are $-6\mu_3 y_i\le0$. Require the tangent point in the nonnegative sign domain.

At a fixed rational tangent point only $(\mu_3-\sigma_3)p_3$ varies with $A_3$. Check both ends with the same witness and box. The upper bound must be negative, or zero with a positively weighted, independently strict slack.

The opposite exact cubic inequality is convex and cannot simply be added. The coordinates $y-2$ can also be negative, so the same argument fails for their cubes.

The chord loses $(y-l)(h-y)(y+l+h)$ per root, at most $3(h-l)^2$. Even with exact second moments the two separate chords can admit incompatible errors.

If the summed loss reaches $3/L$, its closed interval contains a grid point irrespective of phase. Other constraints can still reject that point.

A uniform width below $1/\sqrt{nL}$ suffices to make the total loss smaller than one step. That is about `0.109` at `n=14, L=6`.

A narrower interval can still contain an integer. Split the largest losses first at reduced rationals whose denominators do not divide $L$, only for free $Q$ roots, as in §13.

## An exact limit on what three moments can do

All `153` pairs admit simple real roots in the right interval with the right mask and at least six different integral $A_3$ values.\
This claim imposes no interlacing, parity, resultant or integrality of the remaining coefficients.

These rectangles contain the [archived ranges](certs/gcs-cent1/collect_l2_t14_fixed.log), including their holes.\
Mask `0` applies except where marked.

| Case | $A_1$ | $A_2$ |
|---|---:|---:|
| `A0` | 39–41 | 131–155 |
| `A0` | 42–43 | 149–167 |
| `A1` | 35–36 | 101–124 |
| `A1` | 37–39 | 123–143 |
| `A1` mask `2` | 37–39 | 123–142 |
| `B0` | 34–37 | 99–121 |
| `B1` | 31–32 | 86–93 |

Put $j=1$ if the fixed root $2$ is present and zero otherwise. Let $n=14-j$, $m=n-j$. The free mean and sum of squared deviations are

$$
u=2-\frac{A_1}{6n},\qquad
V=28+(1-1/n)(A_1/6)^2-A_2/3.
$$

Taking opposite corners of each rectangle gives $125/84\le u\le137/84$, $V>31/2$ and $V/m\le13/6$. Place $m/2$ roots each at $u-d$ and $u+d$, plus one at $u$ if $j=1$. Replace two upper roots by $u+d\pm a$, where

$$
0<a<3/4,\qquad d=\sqrt{(V-2a^2)/m}.
$$

The first two sums are unchanged. We have $1<d\le\sqrt{13/6}<125/84$ and $137/84+\sqrt{13/6}+3/4<4$. All free roots are interior.

The variable part of the cube sum is the third central sum $6da^2$, continuous from zero to more than $27/8$.

Trim $3/16$ from each end. The remaining length exceeds three, enough for at least six points at spacing $1/2$ in every phase. For each point there are at least four distinct free values, including the two separated upper roots.

To remove coincidences, the Jacobian of the three sums on any three distinct coordinates is an invertible scaled Vandermonde matrix. Even after removing any one coordinate there remain three distinct values. Thus any free coordinate can move locally at fixed sums, by adjusting three others.

For equal coordinates, moving them oppositely is tangent to this smooth level set and separates them. Each unwanted equality or integer site therefore cuts out a set with empty interior locally. Avoid their finite union while staying inside $(0,4)$.

## How much room do the saved configurations leave?

The archive reports approximate feasible points from a continuous problem before level 2.\
Testing whether their printed cubes happen to be integral would reject rounding error and ignore all nearby roots.

**Static arithmetic.** Each row admits the indicated triple even when both moments must come from the same distribution in each box.\
The decimal inputs were treated as fractions.\
No optimization, cell search or checker replay enters these numbers.

| Case | Fits¹ | Min margin |
|---|---:|---:|
| `A0` | 4/5 | 0.882 |
| `A1` | 13/13 | 0.069 |
| `B0` | 5/5 | 0.188 |
| `B1` | 2/2 | 0.346 |

¹ After `q11`, requiring the displayed $A_2$ to occur in the old open mask list.\
Membership is aggregated over classes.\
It does not establish which class, if any, has an actual feasible point at that pair.

**Exception.** Row `5` has $A_2^*\approx166.721$ before rounding.\
Its old list is `158..163,167`.\
The chord permits at most about `2.118` steps downward, too few to reach `163`, and cannot go upward to `167`.

This is a mismatch at that point already at level 2.\
Credit level 3 with **zero established branch kills** in every case.\
The combined search remains undecided for all `25`, including row `5`.

### How to reproduce each margin

The calculation measures distance to the nearer edge of an explicit interval of third coefficients, in units of one integer step.\
It is separate from the file's floating log slack `s`, which ranges from `0.000058` to `0.050378`.

Read the `27` JSON objects in [file order](certs/witness_points_t14_L6.jsonl), skipping the trailing text count. Use the free `y` list. Restore $(F_1,F_2,F_3)=(2,4,8)$ for mask `2` or $(3,7,18)$ for row `5` (`c5` divides $Q$), and zeros otherwise. Translate every free value by the same amount

$$
x_i=y_i+(p_1-F_1-\sum y_i)/n.
$$

The total absolute correction per list is at most $2\cdot10^{-6}$. For this diagnostic only, use the integer knots `0..4` and all roots of $y^2-3y+1$ and $y^3-5y^2+6y-1$. Taking extra knots only tightens the interpolation.

For rational endpoints, bracket those five roots by consecutive millionths starting at the following numerators, in order. Direct substitution gives opposite signs at each bracket's ends.

$$
198062,\quad381966,\quad1554958,\quad2618033,\quad3246979.
$$

For each $x_i$ take $l_i$ at the **upper** end of the bracket below and $h_i$ at the **lower** end of the one above, treating integers as exact. These inward intervals construct examples inside the true boxes. Never use inward boxes to prove exclusion.

Let $b$ solve the second-moment identity using $F_2+\sum x_i^2$ in place of $p_2$. Fix $B=A_2$ from the table. Let $c$ solve the third identity at this **integer** $B$ using $F_3+\sum x_i^3$. In these rows $E=168-A_1$ and

$$
\begin{aligned}
b&=2268-26E+E^2/12-3(F_2+\sum x_i^2),\\
E_2&=B-2268+26E,\\
c&=19656-325E+24E_2+E^3/108-EE_2/6-2(F_3+\sum x_i^3).
\end{aligned}
$$

Replace a fraction of the mass at $x_i$ by endpoint masses in proportions $(h_i-x_i):(x_i-l_i)$. This preserves its mean.

At full replacement, the square increases by $d_i=(x_i-l_i)(h_i-x_i)$ and the cube by $d_i(x_i+l_i+h_i)$. Thus the independent chords and the exact support bounds above both hold for these moments.

Group the coordinates below and above `2` separately. For each group $g$ set $D_g=3\sum_g d_i$ and $H_g=2\sum_g d_i(x_i+l_i+h_i)$. A common replacement fraction $r_g\in[0,1]$ in each group gives

$$
D_0r_0+D_1r_1=b-B,\qquad A_3=c-H_0r_0-H_1r_1.
$$

Use the two endpoints of the first line segment inside the unit square. Their images under the second formula bound a whole interval by interpolation. The displayed margin is the smaller distance of the listed $A_3$ to its endpoints, rounded **down** to three decimals.

For example, row `7` gives an interval about `[304.9306,305.9092]`.\
The integer `305` has at least `0.069` steps of clearance.\
The table key is row number followed by case, mask and parity class.

| Record | $A_1,A_2,A_3$ | Margin |
|---|---|---:|
| 1 `A0/0/11` | `39, 135, 327` | 1.012 |
| 2 `A0/0/11` | `40, 142, 353` | 1.412 |
| 3 `A0/0/11` | `41, 150, 386` | 0.927 |
| 4 `A0/0/11` | `42, 158, 420` | 0.882 |
| 5 `A0/0/11` | `43, 166, 452` | 1.269 |
| 6 `A1/0/01` | `36, 119, 279` | 1.719 |
| 7 `A1/0/01` | `37, 126, 305` | 0.069 |
| 8 `A1/0/01` | `38, 132, 326` | 1.616 |
| 9 `A1/0/11` | `35, 114, 264` | 1.303 |
| 10 `A1/0/11` | `36, 120, 284` | 1.747 |
| 11 `A1/0/11` | `37, 126, 304` | 1.816 |
| 12 `A1/0/11` | `38, 133, 332` | 0.833 |
| 13 `A1/0/11` | `39, 140, 360` | 0.510 |
| 14 `A1/2/01` | `36, 119, 276` | 0.551 |
| 15 `A1/2/01` | `37, 126, 302` | 0.371 |
| 16 `A1/2/01` | `38, 133, 330` | 2.063 |
| 17 `A1/2/11` | `36, 119, 276` | 0.476 |
| 18 `A1/2/11` | `37, 126, 302` | 0.109 |
| 19 `A1/2/11` | `38, 131, 316` | 0.531 |
| 20 `A1/2/11` | `39, 138, 343` | 0.497 |
| 21 `B0/0/00` | `34, 102, 210` | 0.952 |
| 22 `B0/0/00` | `35, 107, 223` | 1.209 |
| 23 `B0/0/00` | `36, 115, 254` | 0.188 |
| 24 `B0/0/01` | `36, 114, 248` | 1.084 |
| 25 `B0/0/01` | `37, 119, 260` | 1.519 |
| 26 `B1/0/10` | `31, 86, 161` | 1.384 |
| 27 `B1/0/10` | `32, 92, 181` | 0.346 |

**Limits.** A distribution can put mass on different values where a real polynomial needs one root.\
Splitting a box can break this construction.\
The adjusted coordinates and companion were never jointly certified against the log inequalities, `q11`, finer rational splits or all class-specific level-2 leaves.

## What would count as a certificate?

Extend the [level-2 rules](DERIVATION2.md) with a separate version and reject unknown formats.\
The generator can use floating point to suggest witnesses.\
Only independent exact replay could justify consuming one.

- **Header.** Pin the schema, unit scope, trace, case, $t,L$, mask, factor table, parent claims and input hashes.\
  Store normalized integer fractions, including tangent coordinates.
- **`leaf3`.** Store one pattern, its current class, $A_1,A_2$, a closed integer $A_3$ interval, the level-2 multipliers and the two new weights.\
  Rebuild all signs, fixed sums, boxes, gradients and strictness.\
  Recompute log upper bounds with certified remainders.
- **`claim3`.** Name a mask, fixed pair and third interval.\
  At each pattern union valid leaf ranges with the intersection over **all** children of each complete split.\
  A checked ancestor exclusion covers its descendants.
- **Coverage.** Intersect over every initial pattern and all four initial classes.\
  Generate children independently, including both quotient parities when division loses information.\
  Drop residue states when the free polynomial changes.
- **Completeness.** Enforce rational-root denominator checks, no rational companion split, and strict site nonvanishing where required.\
  Reject cycles, missing children, noncanonical integers and inconsistent copies.\
  Gaps, errors and budget stops stay open.

### Independent replay before use

Follow [`#710`](https://github.com/d-day/pisot-search/pull/710) with a fresh author working from the mathematics and wire format.\
Share no implementation of patterns, bounds, coefficient conversion, interval unions or coverage with the generator.

1. **Reference corpus.** Reproduce `claims-t14-8`, with `580` root and `716` level-2 claims.\
   Reconcile `12,170,024` primary certificates plus `83,875` later copies separately.\
   Copies cannot support a missing winner.
2. **New corpus.** Replay every new witness and split, including retries, empty ranges and groups without claims.\
   Compare per-key covered integer sets and the final enumerator tables against a second exact implementation.\
   Pin manifests, tool revisions, settings and winning file hashes.
3. **Positive controls.** Use all `937` units at their own trace for identities where defined, with triples only for $t\ge3$.\
   Preserve the degree-38 trace −2 path.\
   Require trace, scope and small-degree guards on all others.
4. **Negative controls.** Mutate the $E_3$ sign, a fixed cube, chord direction, class, missing child, interval endpoint, strictness flag and shared-case bit.\
   Include the `A0` hole, divisible denominators, zero free roots and a non-unit.
5. **Gate.** Require zero failed valid certificates, uncovered claims, unexplained discrepancies, accepted invalid controls or lost units.\
   Incomplete replay cannot pass.\
   Independent mathematical review and Drew's proof approval remain separate.

## What shrink should we budget?

Budget **`1.00×` incremental node shrink in each band** until an A/B result exists.\
This conservative allowance is a model, not a forecast that no triples will fall.\
Confidence intervals for the new ratio are unavailable.

The [saved sampler summary](../../docs/sampler_data.json) gives a scale for old work and illustrates sampling noise.\
These are rounded base-ten log node estimates and relative standard errors on the old upper band, before matching the two new arms.

| Band | Log nodes | Rel. SE |
|---|---:|---:|
| `t=14 L=5` | 11.70 | 8.5% |
| `t=14 L=6` | 12.26 | 11.5% |
| `t=15 L=5` | 12.84 | 24.3% |
| `t=15 L=6` | 13.46 | 21.5% |

The [old driver](../sounding_run.py) samples the upper `30%` with separate cases.\
It has no joint distribution of third coefficients and subtree sizes.\
In [`B14.1.5`](../../docs/T14_FABLE_PLAN.md), just seven first coefficients held `70.3%` of measured nodes.

At `t=14 L=5` the old `657/9,352` result covers `70/74` branches.\
At `t=15 L=5,6` the later root ranges do not supply matching level-2 tables.\
Keep incomplete coverage in the workload and report it separately.

Let $f$ be the fraction of baseline nodes in subtrees reachable by this table, and $r$ the share of those nodes removed, counted once. The modelled ratio is

$$
R=\frac{1}{1-fr},\qquad R\ge 2\ \Longleftrightarrow\ fr\ge 1/2.
$$

Even removing `60%` of reachable nodes gives only `1.82×` if coverage by node weight is `75%`.\
At `90%` coverage the same removal gives `2.17×`.\
Neither parameter follows from the level-2 pair fraction or from another row.

### A paired sampler that could change the decision

Start with `t=14 L=6` only after the branch gate.\
Use the same pinned binary, workload, caps, sharing, production cuts, trace and pair manifest in both arms.

1. **Stratify.** Use every eligible `E_1` slice in each actual production mode, including zero-work slices.\
   Count shared `A1B0` once.\
   Record separate diagnostic cases without adding them to that total.
2. **Pair.** Arm `A` uses levels 1 and 2.\
   Arm `B` adds level 3 only.\
   Start with `20` independent batches of `100` paths per slice, using distinct seeds keyed by batch, mode, cell and slice, paired across arms.
3. **Measure.** In the first design, drop a shared node only when both cases are covered.\
   Mark the first deleted child on each baseline path, then follow that same path to the end.\
   Count lookup time and check versus a second, actively filtered arm.
4. **Avoid bias.** A one-sided case deletion that changes downstream bounds requires actual sampling of both trees.\
   Couple random choices by prefix, recompute each arm's branching factors and keep all unchanged ancestors.\
   Never impute the other case's cost.
5. **Report.** Save per-batch paired totals by slice, case and depth, path weights, largest contributions, hits, unknowns, build time and elapsed time.\
   Report separate ratios for each band and a ratio of sums for any combined workload.

For one path, let $w_1=1$ for a visited fixed slice and $w_d$ be the product of the accepted child counts through depth $d$, zero after termination. For a pure subtree deletion before visiting depth $h$, the two contributions are

$$
X=\sum_d w_d,\qquad Y=\sum_{d<h} w_d
$$

with $Y=X$ for no hit. If the implementation counts a rejected child as visited, include that depth. Average within slice then sum slices for each batch.

Form $R=\bar X/\bar Y$ from batch totals. Use paired residuals $Z_b=X_b-RY_b$ and the approximate `95%` interval

$$
R\ \pm\ t_{0.975,19}\frac{\operatorname{sd}(Z_b)}{\sqrt{20}\,\bar Y}.
$$

Cross-check by resampling whole paired batches and comparing seed halves.\
A zero denominator, dominant path, unstable halves, or an interval straddling `2×` leaves the result undecided.\
No optional extra batches under the same approval.

Stop if the upper endpoint is below `2×`.\
Advance only if the lower endpoint reaches `2×` and matched timing including setup improves.\
Price verification separately because [sampling](../../docs/SAMPLER.md) skips it.

### Modelled pilot cost and missing harness

**Defer this pilot.** The [search driver](../../rust/certsearch/src/main.rs) has no level-3 mode.\
The [sampler](../sounding_job.py) has no matched prefix tables or third-coefficient shadow.\
A small, separate harness PR would have to expose the new inputs and feed before proposing a real run.

Only a **placement preview** was possible for the existing production sampler.\
`job.py status` reported `status_fleet`, age `166 s`, `STOPPED_WAKEABLE`, six cores.\
`job.py start l3-cost-preview --pick-only` at program pin `d5eeaea3` returned

`placement: no node is up that can take it; picked oci-s3-ad1 (cheapest eligible, $0.13/h)`

- **Basis.** [Phase 0](LOOKING_GLASS_P0.md) took `75 s` for one production pass across seven values of `L` at `2,000` paths per sampled slice.\
  Allow two full `75 s` passes for one band, then double for wider coverage and instrumentation.\
  This is a guess.
- **Estimate.** Allow `300 s` for sampling plus `84 s` cold start and `45 s` grace.\
  That is `429 s` or about `$0.016` compute, `$0.021` at the `1.35×` budget rate.\
  This excludes certificate generation, replay, other bands and verification.
- **Limit.** Propose a `10 min` total ceiling and `$0.04` cap, subject to a fresh placement and approval.\
  Stop on missing feed, lost control, pin mismatch or time limit.\
  Save partial batches as incomplete with zero proof credit.

Before any launch, reread [`TEST_RUNS.md`](../../docs/TEST_RUNS.md), refresh status and preview the actual pinned program with `--pick-only`.\
Show Drew the new pick, estimate and cap for one decision.\
No launch or spending is authorized here.

Use `job.py start` with `--program`, `--code`, `--what`, `--learn`, `--series`, `--cell-feed yes` and `--wake auto` only after approval.\
Immediately use `job.py wait <id> --poll 5`.\
Record the benchmark via `analysis/bench_history.py`.

Every sampled cell must go `active` then `done` in `run.json`, `ckpt/`, `results.jsonl` and `stages.json`.\
Require `sampled: true` and distinct search and verification feeds.\
Fail the pilot if writes fail, even though the current sampler tolerates feed errors.

## What would have to change in enumeration?

Keep all new behavior off by default.\
The current whole-cell cap and the proposed prefix exclusion operate at different stages.

1. **Select work.** [`worker.py`](../../muse-resume/pipeline/worker.py) applies `COORD_EXCL_L` only with `PISOT_TEST_COORD_CAPS=1`, `--test-run`, trace −2 and `claimed` or `certified` caps.\
   First excluded `L` is `7` at `t=14`, and `8` at `t=15` except `B1` at `7`.\
   Leave these gates untouched.
2. **Compile exclusions.** For each case and prefix, intersect coverage over all eight masks, allowing checked ancestor claims and exact impossibility.\
   Store sorted disjoint integer intervals keyed by `t,L,case,E_1,E_2`.\
   Convert with checked wide arithmetic and preserve holes.
3. **Transport.** Pass the same pinned manifest through worker, [`q_search.py`](../../muse-resume/pipeline/q_search.py), caches, split tasks and resume cursors.\
   Reject mismatched pins before resuming.\
   A missing entry keeps work, and a corrupt manifest invalidates the run.
4. **Filter.** In [`enum_q.c`](../../muse-resume/pipeline/enum_q.c), handle level 1 at the slice and levels 2 and 3 inside `rec` after `E_[n]=E` and cursor handling, before expensive child work.\
   Use identical eligibility on both sampler passes and for incoming fixed prefixes.
5. **Share safely.** Initially skip only when all live cases agree.\
   With reviewed case propagation, clear only the covered bit of `cm`.\
   Without that propagation, retain a shared subtree whenever either case remains possible.
6. **Audit.** Record lookup, hit, gap, disabled, retained-shared and dropped-subtree counts by depth and case.\
   Check off-mode identity, resumed versus unsplit results, boundaries, known units and all baseline-only outputs against replayed exclusions.\
   A valid exclusion can remove spurious candidates.
7. **Approve separately.** Keep unsupported modes, non-units and other traces outside the feature.\
   Require explicit review and Drew's approval for certificate rules, proof use and any `ENUM_Q_VERSION` change.

## Ranked next steps

The moments alone miss the branch target.\
Prioritize information that the continuous root boxes have discarded.

1. **Investigate the full congruence lattice.** Use simultaneous finite differences of the free polynomial at `0..4`, as in [§14](DERIVATION2.md).\
   The three pair relations scored `0/25`.\
   Test the simultaneous constraints $k!\mid\Delta^k U(0)$ for $k=2,3,4$.\
   First isolate sign patterns where even the all-ones vector passes.
2. **Reconcile prefix coverage.** Recover class-specific level-2 winners for both rows and compare the two archive vintages.\
   Establish the level-2 node baseline before pricing any third-level benefit.
3. **Only if revisited, test finer boxes.** In a separately approved dashboard run, retain all old constraints and split until the third interval is narrow or the budget is exhausted.\
   Publish per-class witnesses or complete covers.\
   Stop once `13` branches demonstrably survive the chosen method.\
   A timeout is insufficient.
4. **Only after both gates, consider activation.** Extend the pilot to `t=14 L=5`, then `t=15 L=6,5` with separate approvals.\
   No result transfers automatically between bands.
