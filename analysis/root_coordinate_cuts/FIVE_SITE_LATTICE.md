# The full five-site congruence test adds one bit

**Stop here for lower bounds on site values.**\
The full lattice rules out **none of the 27 archived configurations** by those bounds, including **none of the 25** left after `q11`.\
Every one has enough room at site `4` to absorb the extra condition.

**Decision rule.** Require at least `13/25` new branch closures and at least `2×` fewer enumeration nodes at `t=14 L=6`.\
Either shortfall ends the trial.\
The archived evidence gives no reason to fund a cluster run.

- **Proved below, awaiting review.** The pair tests miss exactly one binary choice.\
  Once the product at site `4` reaches `22` for even values there or `23` for odd ones, that choice cannot strengthen their lower bounds.
- **Computed exactly from printed decimals.** Even allowing each free root to move by one millionth, the smallest such product exceeds `30.93`.\
  Explicit signed integer vectors also fit all five sites together.
- **Undecided.** The original points are floating evidence.\
  No full branch search, proof replay or incremental node measurement was run.

This proposal concerns trace −2 Pisot units and the free polynomial in [`DERIVATION2.md` §§7–10 and 14](DERIVATION2.md).\
It leaves proof rules and code at `d5eeaea3` unchanged.\
The [joint search](https://github.com/d-day/pisot-search/pull/885) stays closed.

## Which lattice is complete?

The lattice is the set of five signed values an integer polynomial can take at consecutive integers.\
It captures every congruence among these values without other restrictions on the polynomial.

Remove the roots named by the mask $J$ and each monic auxiliary factor declared in state `q`. Write

$$
U(y)=Q(y)\Big/\left(\prod_{j\in J}(y-j)\prod_{q\text{ in state q}}q(y)\right),
\qquad u_j=U(j),\quad j=0,\ldots,4.
$$

The leading coefficient is $L>0$. Every $u_j$ is nonzero because the roots are simple and the mask is exact. The parity class $EO$ gives the parity at even and odd inputs, respectively. If $p_i$ is the parity of the number of free roots in $(i,i+1)$, then

$$
\epsilon_j=\operatorname{sign} u_j=(-1)^{\sum_{i=j}^3p_i}.
$$

Use only free roots. In particular, mask `2` removes the root at `2` and a `w` factor removes no root of $Q$. Require all three integer cuts before using the full sign string, or cover every missing sign choice.

### Necessity and sufficiency

The test is a short divisibility calculation.\
Let $\Delta u_i=u_{i+1}-u_i$ and write $(y)_k=y(y-1)\cdots(y-k+1)$, with $(y)_0=1$.

The polynomials $(y)_k$ form an integer basis by triangularity with diagonal one. At zero their successive differences extract $k!$ times the coefficient of $(y)_k$. Terms of degree above four vanish on all five sites in this basis. Thus the exact conditions and an interpolant are

$$
k!\mid\Delta^k u_0\quad(2\le k\le4),\qquad
R(y)=\sum_{k=0}^4\frac{\Delta^k u_0}{k!}(y)_k.
$$

Every other interpolant differs by $(y)_5 H(y)$ for an integer polynomial $H$, by monic division. The image has index $2!\,3!\,4!=288$ in $\mathbb Z^5$ because the difference transform has determinant one.

Even a prescribed leading prefix of $U$ through degree five leaves this value lattice unchanged. Choose the coefficients of $H$ from the top down to match those terms.

For a prefix ending below degree five, check the required remainder coefficients too. The interpolation makes no assertion about where the roots lie.

### The one missing bit

The existing pair rules use the two modulo-three relations and the endpoint relation modulo four.\
Here is the complete equivalent test after fixing parity.

$$
u_3\equiv u_0\pmod3,\qquad u_4\equiv u_1\pmod3,\qquad
u_0+u_4\equiv2u_2\pmod8.
$$

Indeed $\Delta^2$ gives $u_2\equiv u_0\bmod 2$. The even part of $\Delta^3$ then gives $u_3\equiv u_1\bmod2$, and its odd part gives the first congruence. In $\Delta^4$, reduction modulo three gives the second using the first.

Modulo eight, the term $-4(u_1+u_3)$ vanishes and $6u_2\equiv-2u_2$. Reduction modulo four recovers $u_4\equiv u_0$ because $u_2$ and $u_0$ have equal parity. This also forces $u_4$ to have that parity, and all the steps reverse.

Before fixing a class, the parity agreements have index eight. The two independent modulo-three tests multiply this by nine. The endpoint test modulo four doubles it to `144`.

The last bit doubles it to `288`. Halving a residue population says nothing about halving nodes.

## Why the new bit usually disappears here

The root search uses integer values as **lower bounds**.\
At a candidate point with free roots $x_i$, the available size at site $j$ is

$$
P_j=L\prod_i |j-x_i|.
$$

An integer vector $v$ fits if it has the prescribed signs and class, satisfies all congruences and has $1\le |v_j|\le P_j$. A fitting vector is enough to survive every split using only those lower bounds. It need not equal the five real products.

**Endpoint lemma.** Suppose a signed vector already fits the pair rules. Keep its first four entries. The last must satisfy

$$
v_4\equiv v_1\pmod3,\qquad v_4\equiv 2v_2-v_0\pmod8.
$$

The Chinese remainder theorem gives one residue modulo `24`. Take its representative in `1..24`, including `24` for residue zero. This preserves parity, the modulo-four rule and the positive endpoint sign, so the new vector fits when $P_4\ge24$.

The same argument works at site `0` with its prescribed sign. Alternatively choose the least positive magnitude of the right parity at site `2`, then increase it by two if necessary. This toggles the bit without changing either modulo-three condition or the endpoint pair.

**Sharp endpoint threshold.** Write $E=1$ for odd values at even sites, $E=0$ otherwise. A last magnitude of `24` is unnecessary because it forces $v_1$ to be divisible by three, hence $|v_1|\ge3$.

Decrease $|v_1|$ by two, keeping its sign, to get a nonzero residue modulo three. Either `8` or `16` has that residue and the same residue modulo eight as `24`. The symmetric argument works at site `0` by changing site `3`.

Thus an **incremental** rejection over all pair rules requires all three inequalities at the same point.

$$
P_0<22+E,\qquad P_4<22+E,\qquad P_2<4-E.
$$

The thresholds cannot be lowered uniformly.

In `0111/00`, cap the first four magnitudes at $(2,2,2,2)$. Their signed values are forced to $(-2,-2,2,-2)$. The pair rules allow endpoint `10`, but the full test needs `22`.

In `1111/11`, use caps $(3,1,1,3)$. The first and fourth entries have opposite signs and must agree modulo three. This forces $(3,-1,1,-3)$, giving `11` versus `23` at the last site.

These conditions are necessary for an extra rejection, never sufficient. They concern available lower bounds at a point, not an exclusion rule for a cell.

### What an exhaustive split would cost

Only the smallest absolute values in each coordinate matter for lower bounds.\
Delete a vector if another allowed vector is no larger in every coordinate.\
The remaining vectors form the minimal set.

The separate periods for magnitudes in site order are $(24,6,4,6,24)$. Subtracting a period while staying positive preserves every congruence, with the original signs restored. Consequently the following finite construction loses no case.

1. Choose magnitudes at `0,1,2` in `1..24`, `1..6` and `1..4` of the required parities.
2. Restore signs and take the unique magnitude at `3` in `1..6` matching the odd-site parity and $v_0$ modulo three.
3. Fill `4` by the endpoint lemma and remove dominated vectors.\
   For the pair-only comparison use periods $(12,6,2,6,12)$ and the endpoint rule modulo four instead.

This gives `12 × 3 × 2 = 72` full candidates per sign and class before reduction.\
The following counts sum over all `16` sign strings per class, with no frequency weighting.

| Class | Pair minima | Full minima |
|---|---:|---:|
| `00` | 52 | 130 |
| `01` | 68 | 132 |
| `10` | 78 | 140 |
| `11` | 80 | 159 |
| Total | 278 | 561 |

**Finite arithmetic check.** A second calculation enumerated the signed period box directly, testing the pair congruences and the fourth difference modulo `24`.\
The two minimal sets agreed in every one of the `64` cases for both rules.\
The largest full set has `17` vectors at `1111/11`.

### Two limits on the old survey

The [survey](README.md) reports `610` patterns, including `152` with string `0110` and `39` with `0000`.\
The strings alone cannot settle either group.

- **`0110/11`.** The pair minimum $(1,1,-1,1,1)$ fails the new bit.\
  Keeping the first four values and replacing the last by `13` works.\
  For `0110/00` the signed minimum $(2,2,-2,2,2)$ already works.
- **`0000`.** A constant works in classes `11` and `00`.\
  The old blanket statement in [§14](DERIVATION2.md) misses mixed classes.
- **Counterexample.** In `0000/01` the vector $(2,3,2,5,6)$ satisfies all pair rules and fails modulo eight.\
  No smaller vector fits the full rules.

For the last assertion, the bounds force $v_0=v_2=2$, then $v_3=5$. The endpoint congruence forces $v_4=2$ below the cap of six, but neither $v_1=1$ nor $3$ matches it modulo three. This is a genuine strengthening on abstract bounds, without a claim that this box occurs in the search.

## What happens to the 27 configurations?

All five lower bounds fit simultaneously for every [archived point](certs/witness_points_t14_L6.jsonl).\
The table counts point boxes eliminated, first before and then after the two `q11` wins.

| Case | Original | After `q11` |
|---|---:|---:|
| `A0` | 0/5 | 0/5 |
| `A1` | 0/15 | 0/13 |
| `B0` | 0/5 | 0/5 |
| `B1` | 0/2 | 0/2 |
| All | 0/27 | 0/25 |

Rows `14` and `17` account for the difference by reconciliation with the [archived root ranges](certs/gcs-cent1/claims_t14.jsonl).\
They are the two classes at `A1`, mask `2`, $A_1=36$.\
The [later report](certs/claims-t14-8/claims_report.txt) also covers row `9` by earlier work.

One feasible point anywhere in a branch suffices to defeat a valid exclusion of the whole branch.\
**Conditional result.** If the old constraints have a feasible point in each indicated box, adding these five-site lower bounds preserves such a point in each.\
This does not certify the premise.

In particular, the printed points predate enforcing an integral second coefficient.\
The [`153` open masked pairs](certs/gcs-cent1/collect_l2_t14_fixed.log) have no corresponding list of feasible points here.\
Do not transfer the result to all pairs or infer enumeration time from it.

### Signed vectors and exact margins

These small vectors make the calculation reproducible without a solver.\
Rows count JSON objects in file order, excluding the final text line.

| Rows | Signed values |
|---|---|
| `1–4,12–13` | `1,1,-1,1,13` |
| `5` | `1,-1,1,1,17` |
| `6–8,24–25` | `2,1,-2,-1,10` |
| `9–10` | `1,1,-1,-5,13` |
| `11` | `3,1,-1,-3,19` |
| `14–15` | `-2,-1,4,-5,2` |
| `16` | `-2,-1,2,1,14` |
| `17–19` | `-1,-1,1,-1,11` |
| `20` | `-1,-1,1,5,11` |
| `21–22` | `2,2,-2,-4,2` |
| `23` | `2,2,-2,2,2` |
| `26–27` | `1,2,-1,-2,5` |

For example, row `11` has little room at site `3`.\
Taking $v_0=3$ lets $v_3=-3$ work instead of $-5$.\
The interpolant is $3-2y+(y)_4$.

Use only the listed free roots `y`. The mask and state-`q` factors have already been stripped, including `c5` in row `5`.

For each printed value $y_i$ take the exact integer $b_i=10^6 y_i$. All distances to the five sites exceed one millionth.

For $|x_i-y_i|\le10^{-6}$, signs cannot change and the reverse triangle inequality gives the following bounds, using $n$ entries in `y`.

$$
P_j\ge B_j=\frac{6\prod_i (|10^6 j-b_i|-1)}{10^{6n}},\qquad
M=\min_{0\le j\le4}\frac{B_j}{|v_j|}-1.
$$

Positive $M$ proves fit throughout this box. The integer check is $6\prod_i(|10^6j-b_i|-1)>10^{6n}|v_j|$ at every site.

The smallest $B_4$ is in row `22` and exceeds `30.93`. The tightest ratio is instead at site `0` in row `24`.

The columns give row with case, mask and class, then $A_1$ with the four interval parities, then $M$ rounded down.\
These are fractional margins, separate from the floating log slack `s` in the archive.

| Record | Prefix/parities | Margin |
|---|---|---:|
| 1 `A0/0/11` | `39/0110` | 0.062807 |
| 2 `A0/0/11` | `40/0110` | 0.023696 |
| 3 `A0/0/11` | `41/0110` | 0.041945 |
| 4 `A0/0/11` | `42/0110` | 0.004141 |
| 5 `A0/0/11` | `43/1100` | 0.000612 |
| 6 `A1/0/01` | `36/0101` | 0.039880 |
| 7 `A1/0/01` | `37/0101` | 0.038846 |
| 8 `A1/0/01` | `38/0101` | 0.014144 |
| 9 `A1/0/11` | `35/0101` | 0.042307 |
| 10 `A1/0/11` | `36/0101` | 0.035310 |
| 11 `A1/0/11` | `37/0101` | 0.017458 |
| 12 `A1/0/11` | `38/0110` | 0.060363 |
| 13 `A1/0/11` | `39/0110` | 0.029290 |
| 14 `A1/2/01` | `36/0111` | 0.006453 |
| 15 `A1/2/01` | `37/0111` | 0.004143 |
| 16 `A1/2/01` | `38/0100` | 0.018545 |
| 17 `A1/2/11` | `36/0111` | 0.006638 |
| 18 `A1/2/11` | `37/0111` | 0.004459 |
| 19 `A1/2/11` | `38/0111` | 0.018536 |
| 20 `A1/2/11` | `39/0100` | 0.012323 |
| 21 `B0/0/00` | `34/0101` | 0.026661 |
| 22 `B0/0/00` | `35/0101` | 0.001514 |
| 23 `B0/0/00` | `36/0110` | 0.003568 |
| 24 `B0/0/01` | `36/0101` | 0.000366 |
| 25 `B0/0/01` | `37/0101` | 0.010872 |
| 26 `B1/0/10` | `31/0101` | 0.005600 |
| 27 `B1/0/10` | `32/0101` | 0.002095 |

The radius is a sensitivity choice, not a verified enclosure of an exact optimizer.\
The calculation uses rational products of archived decimals and does not recheck interlacing, trace equalities, auxiliary resultants or companion constraints.

## What the checker would need

The existing [Python checker](certify2.py) recognizes `m3a`, `m3b` and `m4`.\
The [generator](gen/rootgen.py) can skip a pair split when one child keeps the previous bounds.\
That shortcut cannot decide the full test, as `0110/11` shows.

**Proposed record.** Add a versioned split `site5` under the existing pattern key.\
Pin trace, unit scope, case, $t,L$, mask, current class, factor states, ordered cuts, free counts, companion positions and coefficient range.\
Identify each child by its five signed integers.

1. **Reconstruct.** Require known signs, then derive both signs and minimal vectors in the checker.\
   Start from parity alone.\
   Forbid mixing `site5` with earlier pair states on the same $U$, or explicitly rebuild the intersection.
2. **Interpret.** A child asserts only the five lower bounds $|U(j)|\ge|v_j|$.\
   It does not assert equality or the residues of the actual vector.\
   Children may overlap because coverage uses their union.
3. **Bound.** Replace the five `X` constants by the chosen magnitudes.\
   The old log concavity, rational tangent, strictness and interval coverage rules still apply.\
   A dominated vector needs no child because the smaller bounds include every point it could cover.
4. **Propagate.** Retain bounds under refinements preserving $U$.\
   When an auxiliary polynomial enters state `q`, clear all five bounds and rederive quotient classes, branching both ways where division loses parity.\
   Keep `B0` parity checks on the full $Q$.
5. **Cover.** Require every minimal child, every starting class and every pattern for a claim.\
   Missing children, stale pins, inconsistent duplicates, timeouts or arithmetic errors cannot close a range.\
   Check all eight masks before eliminating an enumerator prefix.

### Independent replay gate

Follow [`#710`](https://github.com/d-day/pisot-search/pull/710) with a fresh author implementing from the mathematics and record format.\
The two arithmetic counts above are a self-check, not independent review.

- **Rebuild.** Use raw finite differences and the full signed period box in the independent implementation.\
  Compare exact minimal sets for all `64` cases, including signs, period endpoints and zero residues.
- **Replay.** Preserve the old `1,296` claims and `12,170,024` primary certificates, with `83,875` later copies checked separately.\
  Pin input hashes, code, settings and winners.\
  Compare every resulting interval and all new certificates in both checkers.
- **Plant.** Use [`937` known units](data/units1.json) at their own traces, including the degree-38 path.\
  For every actual value vector require some child dominated by its absolute values.\
  Keep non-units out of scope.
- **Mutate.** Drop the endpoint-`13` child in `0110/11`, reverse a sign, replace a positive period by zero, omit a parity child, retain stale bounds after division and change the mask.
- **Require.** Zero failed valid records, uncovered claims, accepted invalid controls, lost units or disagreements.\
  Require completed replay and independent mathematical review before requesting proof approval.

## What savings should we budget?

Use **`1.00×`** for each of `t=14 L=5`, `t=14 L=6`, `t=15 L=5` and `t=15 L=6`.\
This is a zero-credit planning assumption.\
There is no measured incremental ratio or confidence interval.

Even the old pair splits closed `0/25` branches in the [reported trial](README.md).\
The full split can add certificate work, while the enumerator benefits only from extra covered prefixes.\
A twofold reduction requires removing at least half the baseline nodes, counting shared and already visited nodes once.

### Deferred dashboard proposal

Run nothing on the present evidence.\
The [searcher](../../rust/certsearch/src/pat.rs) lacks the full split, and [`sounding_job.py`](../sounding_job.py) lacks the matched prefix manifests.\
A separate harness PR would be needed for the comparison.

1. **First screen.** Recover the old class-specific results and identify pair-feasible points where all three necessary size conditions hold.\
   If `13` original branches have rigorously feasible points surviving the full test, stop.\
   Unfinished branches stay undecided.
2. **First trial.** Only if the screen warrants it, propose a separate certificate run over the original `25` at `t=14 L=6`.\
   Use identical factor sets, split budgets and earlier claims.\
   Compare full versus pair-only, and record the default without either as a control.
3. **Node trial.** Require `13` incremental branch closures before sampling.\
   Arm `A` uses checked pair-only coverage.\
   Arm `B` adds checked full-lattice coverage, keeping the same caps, production cuts and level-2 baseline.
4. **Sampling.** Use every eligible first-coefficient slice and the real production sharing mode.\
   Collect `20` independent batches of `100` paths per slice per arm with seeds paired by batch, cell, mode and slice.\
   Include empty slices.
5. **Cost accounting.** Recompute accepted child counts per arm and sum their successive products along each path.\
   Average paths per slice, then sum slices.\
   Report lookup, build, certificate and verification costs separately.

For batch node totals $X_b,Y_b$ in arms `A` and `B` use the ratio of means. The paired standard error accounts for covariance. For a positive denominator the approximate `95%` interval is

$$
R=\frac{\bar X}{\bar Y},\qquad
R\ \pm\ t_{0.975,19}\frac{\operatorname{sd}(X_b-RY_b)}{\sqrt{20}\,\bar Y}.
$$

Check seed halves, dominant path weights and a paired batch bootstrap.\
Stop if the upper endpoint is below `2×`.\
Advance only if the lower endpoint reaches `2×` and matched end-to-end time improves.

An unstable estimate or interval crossing the threshold remains undecided.\
Price all other bands separately with fresh approval.\
No level-2 pair percentage or [Looking Glass](LOOKING_GLASS_P0.md) result is a substitute for measured subtree weights.

### Placement and cost model

The read-only preview used the existing baseline sampler for `t=14 L=6`, with `2,000` paths per slice at `d5eeaea3`.\
`job.py status` reported `status_fleet`, age `109 s`, with `oci-e5-ad1` stopped and wakeable, eight cores.\
`job.py start five-site-cost-preview --pick-only` returned

`placement: no node is up that can take it; picked oci-e5-ad1 (cheapest eligible, $0.14/h)`

- **Modelled sampler only.** [Phase 0](LOOKING_GLASS_P0.md) took `75 s` per production pass over seven values of `L` on six cores.\
  Allow two such passes and double for full slices and instrumentation, a guess of `300 s`.
- **Power.** Add `84 s` cold start and `45 s` grace.\
  At `429 s` this is about `$0.017` compute or `$0.023` with the `1.35×` budget factor.\
  Exclude generation and replay, which need their own estimates.
- **Limit.** Propose `10 min` total and `$0.04` maximum for that sampler only.\
  Stop for a missing feed, bad pin, lost control or time limit.\
  Save partial batches as incomplete with no proof credit.

Before launch, reread [`TEST_RUNS.md`](../../docs/TEST_RUNS.md), refresh status and repeat `--pick-only` for the actual pinned job.\
Show Drew the new placement, cost, time and purpose for approval.\
No job was started.

Use `job.py start` with `--program`, `--code`, `--what`, `--learn`, `--series`, `--cell-feed yes` and `--wake auto`.\
Immediately use `job.py wait <id> --poll 5`.\
Record completed benchmarks via `analysis/bench_history.py`.

Show each cell `active` then `done` through `run.json`, `ckpt/`, `results.jsonl` and `stages.json`.\
Distinguish sampled, searched and verified cells.\
A failed feed invalidates the trial.

## How it would reach enumeration

The lattice belongs in certificate generation.\
At an early coefficient prefix the five site values are still unknown.

- **Generate offline.** Extend the [Rust searcher](../../rust/certsearch/src/pat.rs), [exact checker](../../rust/certcheck/src/rootmode.rs) and [fast checker](../../rust/certcheck-fast/src/rootmode.rs) only after approval.\
  Count attempted splits, minimal children, surviving children, new covered ranges and time.
- **Compile.** Intersect checked coverage over masks, preserving holes.\
  Use $E_1=2tL-A_1$ and $E_2=A_2-L\binom{2t}{2}+(2t-2)E_1$.\
  Avoid the shifted pipeline `a1`.
- **Apply.** Keep [`worker.py`](../../muse-resume/pipeline/worker.py) whole-cell gates unchanged.\
  `PISOT_TEST_COORD_CAPS=1` is test-only, with first excluded `L=7` at `t=14` and `L=8` at `t=15` except `B1` at `7`.
- **Share.** Pin identical interval tables in [`q_search.py`](../../muse-resume/pipeline/q_search.py), [`enum_q.c`](../../muse-resume/pipeline/enum_q.c), both sampler passes, caches and resumes.\
  Skip a shared `A1B0` subtree only when all live cases are excluded.\
  Missing coverage keeps the work.
- **Guard.** Check off-mode identity, interval boundaries, resumed output, shared cases and every baseline-only candidate.\
  Keep new paths off until reviewed.\
  Certificate changes, proof use and any `ENUM_Q_VERSION` change require Drew's approval.

## Ranked next steps

The obstacle is room to increase a weakly constrained value.\
More lower-bound splits on the same five values cannot remove the exhibited points.

1. **Measure existing prefix exclusions first.** Reconcile the two archive vintages and establish the node cost of open level-2 pairs on both rows.
2. **If pursuing new mathematics, study two-sided site bounds.** For a root box avoiding a site, the chord of $\log|j-x|$ lies below it.\
   Summing these chords gives a necessary linear inequality for an **upper** limit on the product.\
   A box touching the site needs refinement or no such bound.
3. **Reopen the five-site split only with new evidence.** Look for simultaneous small endpoint and middle capacities in the actual open-pair data.\
   The archived root points alone give no reason to implement it.
