# Looking Glass follow-up · Can one search use both sets of cuts?

**Stop here.** I see no credible tenfold win from a joint tree at `t = 14`.\
The best experiment, if reopened, keeps production branching and asks whether **any** integer companion prefix survives.\
I would spend the next mathematics review on the `t = 15` coverage gap.

**Kill rule, set before any new sampling.** Stop a design if even its optimistic remaining work exceeds one tenth of production.\
Advance only if the upper confidence limits for both node count and search time fall below one tenth on matching workloads.\
A noisy result stays undecided.

- **Fixed target.** Beat `10^11.65` nodes in the original case B band and compare against the unrounded baseline too.
- **Practical target.** Repeat the ratio on the remaining work after the same caps on both sides.\
  Count all partner trials, repeated prefixes, checking and setup time.
- **Safety.** A lost planted unit invalidates the design immediately.\
  An unfinished feasibility check keeps the prefix.

Proposal only, for trace −2 units.\
No new paths, proof exclusions, timings or independent review of this note.

## What the saved paths already tell us

The earlier model gave the companion the benefits of every original cut.\
Here each new cut starts with **zero credited savings**, including cuts with a proved companion inequality.

**Measured by sampling.** I summed the two [Phase 0](../analysis/root_coordinate_cuts/LOOKING_GLASS_P0.md) seed halves separately and averaged counts before taking logarithms.\
The columns are base-ten logs of nodes for `B0` plus `B1` at `t = 14`.

| Tree | `L=2..8` | `L=2..6` |
|---|---:|---:|
| Production | 12.6454 | 12.0251 |
| Raw `Q` | 18.6745 | 18.5765 |
| Raw companion | 15.2138 | 15.1811 |
| Tenfold target | 11.6454 | 11.0251 |

The right column models dropping `L = 7, 8` from the recorded samples under the [test caps](reviews/STEP0_root_coordinate_signoff.md).\
It gives neither side credit for finer coefficient windows.\
The two highest sampled values of `L` held 76.0% of sampled production nodes but only 7.3% of companion nodes.

- **Scope.** [`sounding_run.py`](../analysis/sounding_run.py) samples the upper 30% band of the first coefficient, with integer rounding, in separate quadrant modes.\
  Production can share `A1B0` in a real run.\
  Neither that shared cost nor a full row follows from this comparison.
- **Companion.** One trace slice per case, with every root strictly inside the interval.\
  The omitted top root can equal or exceed four even in case B.\
  Case A requires one above four.
- **Precision.** Phase 0 reports 3–5% relative standard errors for production and 45–81% for raw arms.\
  The extra digits reproduce arithmetic only.\
  The narrower band is a subtotal, with no fresh precision estimate.

### How early must a cut work?

A cut cannot save ancestors already visited.\
The files combine depth counts across cases, but they still bound the share that any late cut can reach.

Let $B_f$ be the sum of `B0` and `B1` in one file and $w_{fd}$ its all-case width at depth $d$. Even assigning **every** later node to case B leaves at least the following fraction through depth $j$ in the saved estimates.

$$
p_j=\frac{\sum_f\max(0,B_f-\sum_{d>j}w_{fd})}{\sum_f B_f}.
$$

| Tree | Through | At least |
|---|---:|---:|
| Companion | 8 | 74.2% |
| Production | 9 | 26.2% |
| Production | 10 | 75.5% |
| Production, `L ≤ 6` | 10 | 35.5% |

**Measured constraint on the sample.** The two seed halves give 71.9% and 75.1% for the companion through depth 8.\
For production through depth 9 they give 28.1% and 24.3%.

A new test starting at `Q` depth 10 misses the original target even at zero cost.\
The companion needs massive savings by depth 8.

These are inequalities about the saved estimates, without confidence guarantees for the true trees.\
Reproduce from [`data/lg_p0`](../analysis/root_coordinate_cuts/data/lg_p0) using `prod-{1,2}` or `comp-{1,2}`, one file per `L` and seed.\
Use `sampled.quadrants` and `sampled.width[j:]` for the tail.

## Ranked branching orders

The two polynomials determine each other's first few constraints cheaply.\
They do not determine each other's coefficients.

1. **Keep `Q` first.** Run all existing cuts unchanged, then test the existence of a short compatible companion prefix.\
   Start at depth 2 and stop the trial by depth 8.\
   Keep just one `Q` node if any partner survives.\
   This is the only design I would sample.
2. **Interleave only inside that feasibility test.** Try the next companion coefficient after each original coefficient, narrowing each side with the other.\
   Both families get their second moment after one free companion choice and `Q` depth 2.\
   A full paired tree pays for every surviving pair.
3. **Companion first.** At its fixed trace, retain all admissible original budgets.\
   Even after choosing a budget, each further original coefficient needs a range or a list.\
   Depth 2 allows both tests only after that extra work.

**Modelled comparison.** A true alternating tree reaches matched depth $j$ after $2j-1$ coefficient choices including the budget, since the companion trace is fixed.\
A limited search inside a `Q` node can quit on the first witness.\
Splitting the outer tree cannot take that shortcut.

## What must be mapped

Write $X=\tilde Q$ and $W=\tilde W$.\
A prefix of depth $j$ fixes coefficients through index $j$ after the leading term.\
These identities follow from [Theorems 2–4](../analysis/root_coordinate_cuts/DERIVATION2.md) and the [dual review](../analysis/root_coordinate_cuts/ASTRA_LG_REVIEW.md).

$$
X=y^\delta(y-4)^eQ,\quad m=t+e+\delta,\quad X_0=L,\quad w_0=2,\quad w_1=L+4-4m-2(e-\delta).
$$

$$
A=2tL-E_1-L(2+e-\delta)-L^2/2,\quad h=A/L,\quad M=A/2,\quad F=2A/L^2.
$$

Here $e=1$ in case A and zero in case B. The roots $x_i$ of $X$ and $v_i$ of $W$ interlace. For positive residues define $b_r=\sum_i\tau_i v_i^r$ and $a_r=\sum_i\rho_i x_i^r$. Multiplying the two series at infinity gives

$$
X_j=\tfrac L2 w_j+\sum_{\ell<j}w_\ell b_{j-1-\ell},\quad b_0=M,
$$

$$
w_j=\tfrac2L X_j-\sum_{\ell<j}X_\ell a_{j-1-\ell},\quad a_0=F,\qquad X_i\equiv w_{i+1}\pmod2.
$$

Set $w_{m+1}=0$ and use $X_j=q_j-4e q_{j-1}$ with missing coefficients zero. Thus recovering one fixed original coefficient costs constant work. Computing the new moment costs $O(j)$ per **trial**, since its multiplier is two or $-L$.

**First intersection.** For fixed budget the very first companion choice gives

$$
\tfrac L2 w_2+w_1M < X_2 < \tfrac L2 w_2+w_1M+2HM.
$$

Intersect this interval with the translated original `q_2` range in constant time per budget. Reject only budgets with empty intersection. At `w_3` the parity of `X_2` halves the grid density.

**The extra cost.** At companion depth $j$, parity fixes $X_{j-1}$ modulo two and leaves the next parity open.\
Let $P_j$ count live original prefixes over all budgets and $C_j$ count extensions examined.\
A mapped update costs $O(j C_j)$ plus each original test on surviving extensions, with state for $P_j$ prefixes.

One may instead bound the whole set and reject only if **all** completions fail.\
Intersecting unrelated best scores cannot certify that the same partner passes them all.\
Conversely, rejecting a node because one guessed partner fails is unsound.

### Why a cheap parity check is weak

The spacing between allowed companion integers is two.\
A simple bound shows when even many consecutive parity checks cannot fail.

**Proved for the stated relaxation**

For $r\ge1$ put $z_r(x)=T_r(x/2-1)$, where $T_r(\cos u)=\cos(ru)$. Then $2z_r$ is monic and ranges from −2 to 2 on the original interval. Given earlier moments, replacing $x^r$ by $2z_r$ adds a known offset.

Hence the coarse interval for $w_{r+1}$ has width $4LF=8h$ at **every** step. For $h>1/4$ it always contains an integer of the right parity. One can repeat this argument after any such choice if checking only those separate intervals.

In reverse, on $[0,H]$ the monic polynomial is $2(H/4)^rT_r(2y/H-1)$. The coarse width for $X_{r+1}$ is $8M(H/4)^r$, before endpoint divisibility. An integer list of that width can be large even with parity.

**Sharper screen.** Let $D_X^*$ bound the squared product of root gaps of $X$ from above, and $R_0$ be a fixed lower bound on the absolute resultant.\
The resultant measures a product of values of one polynomial at roots of the other.

$$
G=\left(\frac{D_X^*(2A/m)^m}{R_0}\right)^{1/m},\quad
p_i=\rho_i/F,\quad \bar z_r=m^{-1}\sum_i z_r(x_i).
$$

The identity $R=L^{2m}D_X\prod_i\rho_i$ gives $(\prod_i p_i)^{1/m}\ge1/(mG)$. If $G<1$ the original bound already fails. Otherwise apply the arithmetic–geometric mean inequality to $p_i(s\pm z_r(x_i))$ for $s>1$ and bound the logarithm by its chord from below.

$$
s\pm\sum_i p_i z_r(x_i)\ \ge\
G^{-1}(s+1)^{(1\pm\bar z_r)/2}(s-1)^{(1\mp\bar z_r)/2}.
$$

These tests still admit the whole interval $\bar z_r/G\ \pm(1-1/G)$ for the weighted mean. Indeed, the weighted geometric mean on the right is at most $(s\pm\bar z_r)/G$, and the remaining term is at least $(1-1/G)(s-1)$.

Therefore **even all these chord bounds together** cannot miss the parity grid at any step of this prefix if

$$
8h(1-1/G)>2.
$$

Use the same $G$ to retest all earlier moments at this prefix. This says nothing about simultaneous positivity, actual root support, site values or endpoint constraints. A stronger test must exploit that missing information.

**Example.** At the measured peak `B14.1.5`, `E_1 = 116` gives $h=1.3$.\
The coarse interval spans 10.4 units, or five to six choices.\
Even the chord test is guaranteed to have a choice when $G>26/21$.\
The distribution of $G$ is unknown.

## The seven cuts in companion order

The numbering follows the [earlier review](../analysis/root_coordinate_cuts/ASTRA_LG_REVIEW.md), grouping the two tail tests.\
I checked the gates against [`enum_q.c`](../muse-resume/pipeline/enum_q.c) at `d5eeaea3`.\
The formulas are necessary conditions in exact arithmetic, conditional on the cited theorems.

**Reading the estimates.** Depth 1 is a slice test.\
Depth 2 is the earliest distinction between siblings because `w_1` is fixed.\
Every strength comparison below is **modelled**, with no measured companion rejection rate.

Costs count arithmetic operations for one new companion node with cached parent state.\
Add the mapping cost above for running the literal original test.\
A guessed `Q` prefix at depth $k$ can run its own depth-$k$ cuts even if the companion has a different depth.

### Common lower bound

This puts every allowed top root on a safe interval.\
Widening the interval can severely weaken a circle bound.

For $U=W$ of degree $m$ let $D(U)$ denote the squared product of all unordered root gaps and $p_a(U)=|U(a)|/2$. Write $t'=t-[\mathrm{B0}]$. By the dual residue product,

$$
R=|\mathrm{Res}(X,W)|\ge R_0=2^{t'}|W(0)|^\delta|W(4)|^e,\qquad
D(W)\ge C=\frac{R_0}{4^m}(m/M)^m.
$$

Replace required nonzero integer site factors by one if unknown and use the largest valid $M$ when pooling budgets. On the strictly interior branch use $H=4$. Otherwise take $H>4+h$, using the maximum gap if pooled, and set $\sigma=4/H$.

Lift each root to the pair of circle points satisfying $z+1/z=\sigma v_i-2$. With $N=2m$ and $c_k$ the sum of powers of order $k$, the squared circle distance product obeys

$$
\Delta=\sigma^{2m^2}D(W)^2p_0(W)p_H(W)\ge
\Delta_0=\sigma^{2m^2} C^2\,\underline p_0\,\underline p_H .
$$

Use $\underline p_0=1/2$, and $\underline p_H=1/2$ for the interior branch or $(H-4-h)^m$ for the wider one. At $H=5$ and $m=15$ the scale factor alone costs about 43.6 decimal orders in the floor. This is a sensitivity calculation, not a node estimate.

### 1. Energy LP

This limits how far apart the circle points can be.\
It is the most useful early original test to retain.

For each degree-$d$ majorant $K$ of log distance with nonpositive cosine coefficients $\kappa_k$ for $k>0$, sum over ordered distinct pairs and drop the unseen nonpositive terms. A necessary inequality is

$$
\log\Delta_0\le H_j(K)=N^2\kappa_0-NK(0)+
\sum_{k=1}^{\min(j,d)}\kappa_k |c_k|^2.
$$

A charge is a nonnegative weight on a fixed circle point. Add twice its weight times the log distance product to the left. Include the fixed points in the moments and total mass on the right, subtracting all fixed-to-fixed kernel interactions.

- **Depth.** 1 for a budget, 2 for narrowing `w_2`.\
  The next moment is affine in the next coefficient.
- **Work.** $O(j)$ for the new moment, then $O(K_b)$ for $K_b$ cached kernel sums per charge pattern.\
  A mapped `Q` test repeats the bank for each trial, retaining the original scale.
- **Strength.** Potentially strong inside four, much weaker on the widened interval.\
  Pooling budgets weakens the floor further.\
  Never apply the interior cutoff to the entire cell.

### 2. Toeplitz

This checks whether the known sums can come from circle points.\
It also bounds the same distance product, so its savings overlap energy.

Let $T_j=(c_{a-b})_{0\le a,b\le j}$ with negative indices conjugated. Write $\beta_j=\det T_j/\det T_{j-1}$. The powers of distinct points give a positive Gram matrix, and their successive squared prediction errors cannot increase. Thus for $j<N$,

$$
T_j\succ0,\qquad \Delta_0\le\det T_j\,\beta_j^{N-1-j}.
$$

- **Depth.** 1 algebraically, 2 for variation within the slice.
- **Work.** $O(j)$ per trial by the Levinson recurrence after sharing the moment.\
  An original trial needs its own recurrence state.
- **Strength.** Similar feasibility test on the interior branch, weaker determinant comparison when widened.\
  A root at four repeats a point on the unscaled circle.

### 3. Endpoint dual

The original `B1` bound charges the endpoint at zero.\
The reciprocal gives a different constraint there.

Put $a=|W(0)|$ and choose $b\le |X(0)|$, zero for $\delta=1$ and two in `B0`. Evaluate $X/W$ at zero and apply the arithmetic–geometric mean inequality to $\tau_i/v_i$.

$$
0<\sum_i\tau_i/v_i\le L/2-b/a,\qquad
D(W)a\ge\frac{2R_0}{4^m}\left(\frac m{L/2-b/a}\right)^m .
$$

For unknown $a$ and $b>0$, include $b/(\lambda a)$ with weight $\lambda>0$ in that mean. This gives a form suitable for a fixed charge.

$$
D(W)a^{1+\lambda}\ge
\frac{2R_0}{4^m}(b/\lambda)^\lambda
\left((m+\lambda)/(L/2)\right)^{m+\lambda}.
$$

- **Depth.** 1 with site bounds, 2 for changing prefixes, $m$ for the exact endpoint unless pinned.
- **Work.** $O(K_b n_\lambda)$ for a bank of $n_\lambda$ charges or $O(1)$ with actual values and a gap bound.\
  Mapped `B1` uses the original 11 weights.
- **Strength.** Expect less in `B1` because $b=0$.\
  `B0` gains a possible new constraint.\
  At four the terms have mixed signs when the top root exceeds four.

### 4. Cube pair

The two primitive cube roots correspond to the site one in the original lift.\
Try both possibilities for that site and keep any surviving case.

If $W(1)\ne0$ require $|W(1)|\ge1$, or at least two when $Q(1)=0$ by parity and strict interlacing. Charge the points over one, moving them with the scale. If $W(1)=0$, remove it, put $U=W/(y-1)$, $r=m-1$ and $a=|U(1)|$.

The removed residue is at least $2/a$ since $X(1)$ is even and nonzero. The remaining resultant is at least $2^{r-1}$ by $X=yW+2J$ with integral $J$. The weighted mean argument in the [review](../analysis/root_coordinate_cuts/ASTRA_LG_REVIEW.md) gives

$$
D(U)a^{1+\lambda}\ge
\frac{2^{r-1}}{4^r}(2/\lambda)^\lambda
\left((r+\lambda)/M\right)^{r+\lambda},\qquad \lambda>0.
$$

- **Depth.** 1 for either branch, 2 for changing masks.\
  Reject the node only when every compatible site state fails.
- **Work.** Subtract the known pair from each new moment in constant time, then $O(K_b n_c)$ for $n_c$ charge choices.\
  Carry masks separately for original partners.
- **Strength.** Useful when either polynomial forces a site, uncertain otherwise.\
  The shared `A1B0` tree has no direct companion equivalent because the degrees differ.\
  The Phase 0 standalone `B0` mode never ran that shared cut.

### 5. Forcing the factor `Φ₃`

This is a consequence of the nonzero test above.\
Count only any additional work it saves.

$$
\text{nonzero branch impossible}\quad\Longrightarrow\quad
W(1)=0,\qquad w_m=-\sum_{i=0}^{m-1}w_i,\qquad |Q(1)|\ge2.
$$

- **Depth.** 1 to force, immediately useful if the original zero branch is also forced.\
  Otherwise the coefficient is fixed only at depth $m$.
- **Work.** $O(1)$ with the charge result and running coefficient sum.\
  Map the implication to the original site flag, never to an assumed original zero.
- **Strength.** Little standalone tree saving expected.\
  Production's `phi3_forces_q1_zero` fixes the original constant at depth $t$.

### 6. ASTRA moments

This is where the two coefficient grids meet directly.\
It is also where trying every integer can become expensive.

Use the series for $X_j$ above. Retain only integers giving positive-measure moments $b_r$ on $[0,H]$. For any polynomial $g$ nonnegative there, using only moments already known and an upper bound $D^*$ on $D(W)$, require

$$
\sum_i\tau_i g(v_i)\ge
m\left(\frac{R_0\prod_i g(v_i)}{4^m D^*}\right)^{1/m}.
$$

Use zero if there is no better product floor. Taking squares and squares times $y$ or $H-y$ gives positive semidefinite moment matrices. The reverse direction uses $a_r$ on $[0,4]$.

- **Depth.** 2 for the first new moment.\
  At 3 the first variance test applies and parity for $X_2$ arrives.
- **Work.** $O(j)$ per trial for a fixed number of moment bounds, up to $O(j^2)$ for updating a dense matrix factor.\
  There can be exponentially many trials.
- **Strength.** Best source of new early information if the interval is narrow.\
  [`astra_dfs`](../muse-resume/pipeline/enum_q.c) already tries related integers at `L ≥ 7` with default budget 32.\
  The lower band avoids this overlap but has wider choices in some slices.

### 7. Integer tail and endpoint-first

These test the final few coefficients together.\
A tail is the vector $u$ of still unknown integers.

Let $q_k$ denote the fixed charge moments here and $S_j$ the charged energy upper bound minus its required floor. A necessary condition is

$$
\min_{u\in\mathbb Z^{m-j}}
\sum_{k=j+1}^{\min(2j+1,d)}(-\kappa_k)|c_k(u)+q_k|^2\le S_j .
$$

The unknown part of the reversed series starts at order $j+1$, so its square enters only at $2j+2$. The displayed moments are affine. Endpoint-first fixes $W(0)$ to each admissible integer in turn and uses its own floor, with parity from the actual case.

- **Depth.** Copying the production gates, the real projection starts at 8 in `B0` and 9 in `B1`.\
  The integer test starts at 10 and 11 respectively, with two to four unknowns.\
  Original `B1` endpoint-first starts at 10.
- **Work.** For $u_0=m-j$ unknowns, $O(K_b j u_0^2)$ for dense least squares after building the rows, then data-dependent integer search or a one-dimensional endpoint scan.\
  Rebuild for each original parent unless its state is shared.
- **Strength.** Too late to carry the companion tree alone.\
  A smaller coefficient grid may help near leaves, but survivors and node savings are different outcomes.

**Code differences.** [`CUTS_AUDIT.md`](CUTS_AUDIT.md) lists three unknowns.\
[`q_search.py`](../muse-resume/pipeline/q_search.py) and `lat_max_u` default to four.\
The earlier [partner objection](CLAUDE_PRUNING_PROPOSALS.md) concerns circle masses, while the positive budget in $y$ still requires a choice of original first coefficient.

## What a tenfold win costs

The companion starts 370.2 times above production in the recorded comparison.\
After dropping the two high columns it starts 1,432.1 times above.

**Modelled requirements.** Let $f_i$ be the before/after ratio of total nodes when adding cut $i$ **after** all earlier cuts, in a fixed order. Let $c$ be average cost per retained node relative to production, including failed trials and setup. The joint requirement is

$$
\prod_i f_i\ \ge\ 10\max(1,c)\,\frac{N_{\rm start}}{N_{\rm production}} .
$$

This telescopes without assuming independence.\
If a design duplicates prefixes across budgets, include that multiplicity in the starting count or in cost, once.\
The table assumes equal costs and equal conditional factors for illustration.

| Start | Seven cuts | Three cuts |
|---|---:|---:|
| Companion | 3.23× each | 15.47× each |
| Companion, `L ≤ 6` | 3.92× each | 24.28× each |
| Production | 1.39× each | 2.15× each |

- **Companion.** Need 3,702× overall or 14,321× on the narrower band, before adding missing shapes.\
  With double cost and four effective cuts, the first number becomes 7,404× or 9.28× per cut.
- **Original.** Need 90% of nodes removed at equal cost, 95% at double cost.\
  Even eliminating every `B1` node saves only 25.7% in the original sample and 23.1% after caps.
- **Interleaved.** If four partner states cost one original visit each per surviving original node, at most 2.5% of original nodes may remain.\
  This is a scenario, not an estimate of multiplicity.

### Would switching only the best cells help?

Yes, but this still requires a large unmeasured gain.\
The companion deficit ranges from 1.49× at `B14.0.7` to over 30 million at `B14.0.2` in these noisy samples.

**Modelled sensitivity.** Give an ideal selector the cheaper tree in each cell $k$, with two-seed means $Q_k,W_k$.\
What common companion reduction $g$ would reach the target with no setup cost and equal time per node?

$$
\sum_k\min(Q_k,W_k/g)\le 0.1\sum_k Q_k.
$$

The break-even $g$ is about 583 across the band and 2,219 after caps.\
Even at 100×, 17.7% and 44.4% remain respectively.\
This is a threshold calculation, with no claim that cuts scale alike across cells.

**Why stop.** The two discriminant tests reuse one product floor.\
The site tests overlap, and the integer tail comes after most sampled companion work.\
No evidence supports several independent large early gains.

On the original side, interlacing and the companion discriminant alone add no rejection to the matched real relaxation. Equal original residues maximize the resultant for fixed roots and total mass, and give a real companion satisfying both tests. This argument leaves integer, site-dependent and nonuniform restrictions open.

The [review's projected resultant](../analysis/root_coordinate_cuts/ASTRA_LG_REVIEW.md) can improve one original lower bound.\
A factor of 1.18 on that term in one example gives no estimate of rejected nodes.\
The earlier [audit](CUTS_AUDIT.md) also reports a wider mass search losing time at `L < 7`.

## Cheapest experiment if reopened

**Defer.** Run one paired, count-only sampler on unchanged production paths.\
A shadow test records where a branch would have ended while the sampler continues down it.\
This tests rank 1 only.

### Which answers we know

There is one complete ledger control at `t = 14` on `d5eeaea3`.\
Four more case B cells have separate certificate evidence for units.

- **Ledger.** `B14.1.5` has 173,387,423,511 nodes and 1,782,510 survivors.\
  The [archive summary](../muse-resume/pipeline/ledger/t14/B_14_d1_L5.compact.json) has 1,782,434 inline empty results.\
  All 76 outstanding keys match `EMPTY` in [`recert_results.jsonl`](../certificates/recert_results.jsonl).
- **Certificates.** Use `B14.0.7`, `B14.1.7`, `B14.0.8` and `B14.1.8` as separately labelled [checked unit closures](reviews/STEP0_root_coordinate_signoff.md).\
  Run the uncapped comparator on these controls.\
  Do not count them again in a capped projection.
- **Coverage.** I checked [the line ledger](../muse-resume/pipeline/q_search_results.jsonl), the archive inventory and [the row summary](certified_rows.json).\
  The older audit predates the `t = 14` import.\
  [`measure-cut`](EVALUATE.md) has no matching default reference set.

The controls cover 77.6% of the historical sample and only 6.65% after caps.\
`B14.0.6` alone then accounts for 57.1%.\
No result restricted to known controls can establish a post-cap win.

### What each arm does

Use the same surviving children and random path for both estimates.\
Keep the result separate from proof work and from the main sample library.

- **A.** Unmodified `v7` per-quadrant production settings and the exact [Phase 0 band](../analysis/sounding_run.py).\
  Do not shadow or disable any existing cut.
- **B.** At each surviving `Q` prefix of depths 2 through 8, try compatible `W` prefixes through the same depth.\
  Use the parity intervals, chord bounds with $s=2,4,8$, and derivative interlacing below.\
  Record projected-resultant failures separately.
- **Limits.** Try nearest the uniform-residue choice first.\
  Stop at one witness or 32 trial extensions per original prefix.\
  A limit, numerical doubt or missing bound keeps the node and increments a counter.

For a reproducible $D_X^*$, multiply an upper bound on $D(Q)$ by $p_0^{2\delta}p_4^{2e}16^{e\delta}$ using upper bounds on $p_a=|Q(a)|/L$. Divide an uncharged original circle-product upper bound by lower bounds for $p_0p_4$ and take the square root for $D(Q)$. Use $R_0=2^{t'}$ for the cheap pass.

For a trial of length $j$, differentiate both polynomials $m-j$ times. The missing coefficients vanish. The [derivative argument](../analysis/root_coordinate_cuts/ASTRA_LG_REVIEW.md) requires strict alternating roots, starting with the original, with total gap $jh/m$.

Check the signs of the companion derivative at the ordered original derivative roots. These must alternate and end negative because the leading coefficient is positive. This permits a top root above four.

There is a cheaper way to test all siblings. Let $u_1<\dots<u_j$ be these original derivative roots and $V$ the companion derivative with $w_j$ set to zero. The omitted coefficient contributes just a constant, so require

$$
(-1)^{j-i+1}\big(V(u_i)+(m-j)!\,w_j\big)>0,\qquad 1\le i\le j.
$$

Intersect the resulting upper and lower bounds with the moment interval and parity grid. With cached roots this costs $O(j^2)$ once per parent, then constant work per proposed integer. Count the cost of finding the original derivative roots too, since the endpoint factors change them.

**Cheapest stop.** Shadow B on the five controls first.\
Sample A across the band for the denominator, assigning **zero** remaining nodes to every untested cell in the optimistic numerator.\
If even that ratio exceeds 0.10 with confidence, stop.

At the historical weights this requires saving at least 87.1% on controls even for a chance.\
Otherwise report undecided outside the controls.\
A separate approved sample on open cells, especially `B14.0.6`, would be necessary to establish a gain.

### Estimation and error bars

Count saved descendants once, at the first rejection.\
A hit percentage among visited prefixes is the wrong quantity.

With surviving child counts $b_d$ and first failed depth $h_0$ on a path, set $h_0=\infty$ for no failure. Following [`sampler.py`](../analysis/sampler.py), estimate

$$
P_d=\prod_{i\le d} b_i,\qquad
A_p=\sum_d P_d,\qquad B_p=\sum_{d<h_0} P_d,\qquad
\hat r=\frac{\sum_s\overline B_s}{\sum_s\overline A_s}.
$$

Index $s$ runs over case, `L` and `E_1` slices. For the remaining fraction use all A slices and only tested B slices for the optimistic bound. Also report the ratio on matched controls alone.

1. **Paths.** Use 16 independent blocks of 250 paths per slice, eight in each seed half.\
   Derive distinct streams from block and full slice identity, keeping A and B paired.\
   [`sounding_run.py`](../analysis/sounding_run.py) currently seeds by base plus `E_1` alone.
2. **Errors.** Compute a paired standard error from the 16 block totals of $B-\hat r A$, divided by $\sqrt{16}\,\bar A$.\
   Report a 95% interval by inverting the paired Student test on $B-rA$ with 15 degrees of freedom.
3. **Stability.** Report both halves, maximum block share and leave-one-block-out ratios.\
   Treat an unbounded interval, disagreement over two combined standard errors, or a verdict changed by one block as undecided.\
   Heavy tails can defeat nominal coverage.
4. **Time.** Weight parent expansion and candidate costs by the probability correction $P_{d-1}$ for reaching the parent, with $P_0=1$.\
   Include the rejecting test, exclude replay for reservoir sampling, and charge descendants only while live.\
   Use the same paired interval for work.
5. **Diagnostics.** Save first failures by test and depth, conditional node savings, trials per prefix, budget hits and nanoseconds per call.\
   Log within-slice and summed counts.\
   Raw sampler wall time cannot establish a production speedup.

**Safety checks.** Before trusting a result, replay compatible prefixes including the degree-38 trace −2 witness and endpoint exceptions as a separate safety check.\
A sampled empty cell cannot establish correctness.\
Matching the ledger would need a separate complete answer check and independent mathematics review before proof use.

### Placement and modelled cost

The [sampler](SAMPLER.md) supports only two existing shadows.\
Neither a paired joint test nor the control selection and block accounting above exists.\
This is `MISSING-HARNESS` and would need a separate small, default-off sampler PR.

**Planning estimate only.** Phase 0 used about 75 seconds per 2,000-path production pass on six cores at `$0.13` per hour.\
Allow two passes at one to five times that cost and about 130 seconds for cold start and grace.\
That gives roughly 5–15 minutes and `$0.01–$0.04` modelled, excluding development.

The multiplier is a sensitivity assumption.\
Cap at 15 minutes elapsed or `$0.05`, whichever comes first.\
Save each finished block and stop incomplete on a feed fault, invalid control, or cap.\
No extension and no proof credit.

**Future dry-run template only.** `--joint-controls` below is proposed syntax for this fixed design.\
After wiring, follow [`TEST_RUNS.md`](TEST_RUNS.md) and quote live status, age, actual pick, hourly rate and total before asking for a go.

```bash
python3 cluster/ops/job.py status
python3 cluster/ops/job.py start lg-joint-1 --code "$reviewed_ref" \
    --workdir analysis --cell-feed yes --budget 0.05 \
    --program "sounding_job.py {out} --workers {workers} --t-min 14 --t-max 14 --l-min 2 --l-max 8 --paths-per-slice 4000 --joint-controls" \
    --what "Compare original paths with a count-only companion check" \
    --learn "Can known controls alone rule out a tenfold saving?" \
    --series "Looking Glass joint search" --pick-only
```

Only after approval use `--wake auto` and immediately `job.py wait lg-joint-1 --poll 5`.\
The dashboard must mark each sampled cell `active` then `done`, keep it distinct from coverage and copy the report.\
No placement preview or job was requested here.

## Better use of the next mathematics review

**First, the `t = 15` gap.** Check all 72 expected mask windows against the independent formula and the actual claim coverage, especially `B1` at `L = 7`.\
The [window review](reviews/T15_windows_astra.md) records the outstanding condition.

The driver and table are already proposed in [`#882`](https://github.com/d-day/pisot-search/pull/882) and [`#883`](https://github.com/d-day/pisot-search/pull/883).\
Check exact-range versus union coverage and isolate the nine intended cells from the three open groups.\
Do not duplicate that implementation.

1. **Next mathematical target.** On the remaining row, target the [level-two gap](T14_FABLE_PLAN.md) at `A0`, `L = 7`, `A_1 = 50` and measure surviving prefix weight before level 3.
2. **Then level 3.** Pursue only where enough work sits in surviving pairs.\
   A fraction of the Newton box is not a fraction of production nodes.
3. **Then congruences.** Combine integer site values with upper bounds on both polynomials.\
   Lower bounds alone miss even patterns.
4. **Central root.** Keep for ordering an example hunt.\
   Its absence cannot exclude a unit.

This ranking is judgment about the next review.\
It makes no new closure claim and gives none of these alternatives a projected speedup.
