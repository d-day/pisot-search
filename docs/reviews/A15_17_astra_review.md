# Independent review of the leaf bound, parity and shared tree

> [!CAUTION]
> **TL;DR** — A missing A1 output file can turn unfinished B0 work into a completed empty result.\
> I reproduced that path with synthetic files.\
> I found no lost Pisot unit.

| Item | Verdict | Reason |
| --- | --- | --- |
| 15 | Approve with conditions | Certify derivative products |
| 16 | Approve | Exact endpoint parity |
| 17 | Reject | Unverified cache coverage |

Item 15 approval covers the mathematical bound only.\
I would withhold proof credit for numerical rejections until checked.\
The shared-tree argument in item 17 works under the assumptions below.

I reviewed `1686e8dd0778f644cc52a2e25ccbe5a818655a66`.\
Bare line numbers refer to [`enum_q.c`](../../muse-resume/pipeline/enum_q.c).\
Python references are to [`q_search.py`](../../muse-resume/pipeline/q_search.py) and [`worker.py`](../../muse-resume/pipeline/worker.py).

## Scope and terms

The question is whether a valid polynomial could disappear before its own case is checked.

- **Leaf** means a complete integer polynomial $Q$. A prefix fixes only its first coefficients.
- **Mass** means the sum of positive contributions from the unit-circle roots in the residue formulation.
- **Block** means a group of roots whose contributions are bounded together by arithmetic–geometric mean (AM–GM).
- **Mask** means the bits recording which cases may still work.
- **Cache** means saved raw polynomial lines, before the case-specific filter.

I derived the identities in the [progress log](A15_17_astra_review.progress.md) before reading earlier reviews.\
I assume the unit-case reduction and simple interior roots.\
I did not audit the degree caps or the downstream solver.

### Proven identities

Write $P^*(z)=z^dP(1/z)$ for reversal, $a=1$ in A and $0$ in B, $k=1,2$ for trace $-k$, and $\delta=0,1$. Use $L>0$, $N=2t$ and

$$
Q(y)=L\prod_j(y-y_j),\quad 0<y_j<4,\quad
E_i=L e_i(y),\quad EW_i=L e_i(4-y).
$$

Here $e_i$ is the elementary symmetric sum. Set $x=E_t=|Q(0)|$, $w=EW_t=Q(4)$ and $S=E_1/L$. The lift and fixed polynomial are

$$
H=z^t Q(2+z+z^{-1}),\qquad A=(z+1)^\delta H,\qquad
D=P^*-P(0)P=
\begin{cases}z(z-1)A & \text{A},\\ -zA & \text{B}.\end{cases}
$$

The coefficient of $z$ in $A$ is $(N+\delta)L-E_1$. Substitution in `q_search.py:227–256,309–325` gives

$$
d=N+2+a+\delta,\qquad
F_0=\frac{2(N+\delta-k-a-S)}{L}-1>0.
$$

Thus A1 and B0 have the same strict ceiling $S<N-k-L/2$ and mass, despite different degrees. This is independent of the trace choice. I use the positive residue identity $r_\zeta=|P^*(\zeta)|/|D'(\zeta)|$, $\sum r_\zeta=F_0$ at nonzero roots of $D$. See `stage1.py:41–57` and the [derivation of the mass](elbowroom_A6_astra_review.md#proven--the-whole-polynomial-premise).

## 15 — Approve with conditions

Pooling the unsplit roots is safe in exact arithmetic.\
The final numerical test needs a separate check even with the certified discriminant.

### Proven bound

For an irreducible integral factor $g$ of $H$ of degree $e$ and leading coefficient $b>0$, the nonzero integer resultant with $P^*$ gives $\prod_g |P^*(\zeta)|\ge b^{-d}$. AM–GM therefore gives the block contribution

$$
e\left(b^{-d}/\prod_g|D'(\zeta)|\right)^{1/e}.
$$

Differentiating the lift gives $|z\,dy/dz|^2=y(4-y)$ at the pair over $y$. Also $|z+1|^2=y$ and $|z-1|^2=4-y$. Multiplying over the pair gives $Q'(y)^2y^{1+\delta}(4-y)^{1+a}$. Since $\prod Q'(y_j)^2=L^{4-2t}\operatorname{disc}(Q)^2$, the total pair product is

$$
P_{\rm pair}=\operatorname{disc}(Q)^2 x^{1+\delta}w^{1+a} L^{4-d}.
$$

For each monic $h_m\mid Q$, its lift is $\Phi_m$. Write $e_m=2\deg h_m$ and let $P_m$ be that block's derivative product. The remaining factors have product of leading coefficients at most $L$, allowing for content. Weighted AM–GM on them, with weights their degrees, gives the lower bound

$$
\sum_m e_m P_m^{-1/e_m}
+ b_{\rm end}
+ R\left(\frac{\prod_m P_m}{L^d P_{\rm pair}}\right)^{1/R},
\qquad R=N-\sum_m e_m .
$$

Omit the last term at $R=0$. The endpoint minimum is $\delta/(2^a x)+a/(2^\delta w)$, with an extra $1/x$ in B1 when $x$ is even. Indeed $2P(1)=-2Q(4)$ in B1, so $P(-1)\equiv P(1)\equiv Q(0)\pmod 2$ and $P(-1)\ne0$. Compare `q_search.py:339–362`. The comparison is to the exact bound with this parity improvement. The Python implementation also rounds roots down at scale $10^{30}$ and may strengthen the $\Phi_3$ term. An ordering of the two rounded outputs does not follow from AM–GM alone.

### Code and numerical gap

Lines `2384–2408` perform monic division on descending coefficients.\
Lines `2417–2450` implement the formula, including the empty pool and the minimum over surviving cases.\
The ordinary leaf path at `3070–3144` excludes fixed-factor mode.

**Computer-assisted.** The [local check](../../analysis/astra/a15_17_review_check.py) verifies the eleven integer lifts by recursively dividing the polynomials $z^m-1$ by their lower cyclotomic factors. For $t\le17,L\le60$, every initial coefficient of $Q$ or $Q'$ is bounded by $17\cdot60\cdot5^{17}$ from $\prod(1+y_j)$. Each division step increases the maximum by at most $1+\max |h_i|$. The check bounds all products and updates by less than $2^{127}$ for each intended divisor. This assumes the intended table, and does not cover the entire CLI range at `3298–3303`.

**High — derivative cancellation.** At `3470–3484` coefficients are rounded from cosines. Proximity to an integer does not establish its identity. At `2409–2416` a computed magnitude below $10^{-9}$ keeps the leaf, but larger values need not have small relative error. Lines `2311–2358,3142–3144` retry with the discriminant upper bound and the same derivative calculation. That protects only the pooled denominator. Underestimating a block product inflates its own term, while overestimating it inflates the pool. Either can dominate near a decision threshold.

**Exact arithmetic stress check.** Take $h=y^3-5y^2+6y-1$ and $Q=h(2y^{14}+h)$. Then $Q'\bmod h=28957318y^2-50764404y+8918556$. The absolute product at the three roots is $2^3\cdot49=392$, since their product is one and the discriminant of $h$ is 49. Rounding each isolated root and each Horner operation to 64 significant binary bits gives relative product error $+0.0003015724$ with all three values above the cutoff. That would change the pool by a factor $(1.0003015724)^{2/28}$, about $1+2.15\cdot10^{-5}$, before combining terms.

> [!IMPORTANT]
> This example tests the guard alone.\
> The odd-degree polynomial has positive constant and cannot have all roots positive.\
> It demonstrates neither a reachable rejection nor a measurement of the host's `cosl`.

**Repair.** Use the eleven fixed integer polynomials. With $r=Q'\bmod h$, evaluate the determinant of multiplication by $r$ modulo $h$ using checked or arbitrary-width integers. Its size is at most three by three. Then use

$$
P_m=|\operatorname{Res}(h,r)|^2 |h(0)|^{1+\delta}|h(4)|^{1+a}.
$$

Use a lower enclosure of each positive term, an upper enclosure of $F_0$ and the certified upper discriminant for the pool. Retain uncertain or overflowing cases. A bounded integer fallback can round each radical down by testing integer powers, as in `q_search.py:339–348`.

## 16 — Approve

The parity rule applies to the full B0 polynomial for either trace.\
There is a sign correction to the wording of the claim.

### Proven parity and implementation

In B0, $d=2t+2$ is even, so $P^*(\pm1)=P(\pm1)$. Substituting in $-zH=P^*+P$ gives

$$
(-1)^t Q(0)=2P(-1),\qquad Q(4)=-2P(1).
$$

Both values on the left are positive by the root interval. Thus $E_t,EW_t\ge2$ are even. For odd $t$ the signed $Q(0)$ is negative. Also $Q(4)\equiv Q(0)\pmod4$ by integrality. This agrees with [section 4 of the supplied proof](../../muse-resume/handoff_verify2/caps/REPORT.md#4-mod-2-resultant-theorem-true-plus-bonus).

- **C** — `3423,3675–3678,3691–3692` set both floors. Lines `2658–2663,2875–2884` expand $4-y$ exactly. The parity skips at `2523,2780,2883` use integer low bits. Even the sum of absolute expansion terms is bounded by $60\cdot9^{17}$ in scope.
- **Fixed factors** — `3407–3423` disable standalone parity for nonempty fixed sets. Dividing $(y-1)(y-2)(y-3)$ by $h_4=y-2$ leaves odd endpoints despite even full endpoints.
- **Python** — `q_search.py:515–520,998–1001` check the signed constant modulo two only for even-degree B. One endpoint suffices. The initial floor is at `1443–1448`.
- **Shared tree** — `2523–2535,2770–2780,2878–2894` remove only B0 on odd endpoints. A live A1 retains its own floor. With masks disabled, the shared mode leaves parity to Python.

**Boundary of approval.** These parity decisions are exact. The subsequent floating estimates of attainable endpoint sizes are separate. For example an upward error crossing an integer before `ceil` at `3727–3730` could skip an entire slice. Compare $E_1^t$ and $(tL)^t q/L$ as integers for floor $q$, and do likewise for $EW_1$. This also removes the dependence on `pow` in Python.

## 17 — Reject unconditional reuse

The case logic preserves the union if each individual exclusion is sound.\
The saved file also has to cover the whole enumeration.\
I found a concrete failure of that second requirement.

### High — missing parts can certify an empty cache

[`cluster/ckpt_sync.py:159–205`](../../cluster/ckpt_sync.py) checks the survivor sidecar but skips unreadable raw parts at `199–203`. A restored split can therefore remember a completed piece without its lines. At `q_search.py:1406–1427` recovery checks survivor counts, which cannot recover a line that failed A1 but could pass B0.

For example, let a completed A1 piece contain the only B0 candidate. Lose that part while another empty part survives. On completion, `q_search.py:1936–1949` concatenates whatever `.txt` files exist. It publishes an empty file even though A1 had raw output. At `worker.py:1618–1642` and `q_search.py:1504–1537` existence is sufficient. The empty check clears the B0 queue and records completion. A completely absent parts directory instead skips publication.

The [check script](../../analysis/astra/a15_17_review_check.py) executes the real assembler and cache-hit branch with a temporary directory, stub state and empty filter. It reproduces `cache_complete` with zero lines. It does not simulate a cloud transfer or supply a genuine B0 survivor.

**Repair.** Persist each completed piece's identity, bounds, continuation, line count and digest with split state. Verify coverage and matching contents at export, restore, assembly and consumption. Publish an atomic manifest tied to the output. On mismatch, keep B0 queued for independent enumeration. Raw totals alone miss a duplicate replacing a different piece.

Also check the expected length of each pending slice. At `q_search.py:1729–1753,1823–1836` a truncated file yields a short Python slice. Finishing that shorter slice removes the full pending chunk. Requeue its source on mismatch.

### High impact outside the normal split path — partial one-shot output

`_get_Q_lines` inherits `ENUM_Q_RESUME` and `ENUM_Q_MAX_SEC` at `q_search.py:935–959`. A cursor past the last possible first coefficient skips the entire prefix range at `3366–3377,3680–3683`. A timed stop prints `RESUME_CURSOR` and returns zero at `3911–3916`. Either way `run_case` can publish a partial A1B0 file under the ordinary key. A later split worker can accept it.

The mocked child returned a cursor and exit zero. The second call returned `qcache_hit`. By contrast `_run_enum_q` at `q_search.py:1258–1292` removes an inherited resume position and parses returned cursors. The split path queues continuations at `1585–1588,1795–1805,1912–1927`.

**Repair.** Remove inherited stop and resume controls for one-shot runs and refuse publication on any cursor. Bind `run_case` progress to the trace, version, mode and exact line digest. At `820–821,985–993` a different same-length list with the same walk can otherwise resume at an old index and skip its first lines. The split filter already fingerprints its input at `711–728`.

### Proven conditional union

Assume a case bit can be cleared only when a necessary condition fails. The induction invariant is that every actual completion retains its own bit. The common floor is the smaller of the two necessary floors. B0 needs two. Each A1 endpoint term is strictly below the available mass because other positive terms remain. Thus the A1 floor is

$$
q_A=\left\lfloor\frac1{2F_0}\right\rfloor+1.
$$

The relaxed divisor at `3717–3724` can weaken the exact floor. With exact arithmetic it cannot strengthen it. A common range must contain the union of the two ranges. Intersecting it with any shared necessary condition remains safe. Each deletion below is local to one candidate or to the whole prefix that justified it. Induction therefore proves the conditional statement for either trace, including an A1-only or B0-only subtree.

### Source audit of the case choices

These references describe which cases can be removed.\
The numerical qualifications follow separately.

- **Root and split ranges** — `q_search.py:842–847,1062–1067,1085–1108,1190–1235,1443–1469` use the common ceiling and start A1 with floor one. Exact fixed-prefix siblings and the resumed subtree partition the remaining lexicographic range. At `3675–3743,3767–3794` the root starts with both bits, applies each endpoint test separately and assigns charged variant 1 to A1 and plain variant 0 to B0.
- **Ordinary roots** — `2528–2578,2646–2708,2863–2926,3132–3141,3170–3275` use interlacing, Newton and Maclaurin inequalities on roots and reflected roots, variance, and absolute coefficient and tail bounds after shifting by two. At level two the variance and interval discriminant caps depend only on the prefix. Products use the nonincreasing ratios of normalized symmetric sums. At `2769,3275` each sibling starts with a fresh local mask and passes it by value.
- **Energy and Toeplitz** — `3522–3538,3607–3658` construct the plain and charged moment bounds. Lines `1455–1507,2583–2643,2770–2775` keep the outer span, then enforce each case's interval separately when both survive. Lines `1054–1214,2931–2967` use the plain sum for B0, and both the charged and endpoint-adjusted plain estimates for A1. B0 alone need not advance the charged sum. A1 never reappears below that node. The positive-moment feasibility test at `1027–1050` concerns their common roots.
- **Tail and lattice** — `1666–1675,2711–2733` reset readiness and map compact slots to actual variants and bits, including B0 alone in slot zero. Lines `2789–2813,2945–2963` require every active alternative to fail. Lines `2133–2179` retain live cases on an unavailable bound, excessive slack or successful completion. Nonfinite checks and exhausted budgets at `2083–2127` keep the branch. The zero-budget return is conservative.
- **Mass moments** — `1232–1401,1426–1449,2968–2970,3399–3400` use each case's own degree, endpoints, floors and fixed polynomial. A feasible A1 can short-circuit without testing B0. A failed A1 still leaves B0 its own attempt. Budget exhaustion returns possible. This path defaults on at $L\ge7$.

### Additional cuts and release gates

The newer cuts have different activation rules.\
None supplied a reason to impose A1 alone on B0.

- **Cube pair** — `518–552,669–701,742–800,822–851,2944,3800` track both possibilities for $Q(1)=0$ versus nonzero for each case. Bits `0x3` cover A1 and `0xC` cover B0. The four-bit mask starts at `0x0F` independently of the two live bits. All four must disappear for a real cut. Keeping an already impossible case here can only delay pruning.
- **Scope** — The real gate requires trace $-2$, ordinary A1B0 and the 18 listed pairs at $t=13$ through $16$. It excludes $t=17$ and trace $-1$. The sign-adjusted moment is $(-1)^j c_j+a(-1)^j+(\delta+\lambda)/2+(\mu/2-f)\cos(j\pi/3)$, matching [the kernel](../../analysis/cube-pair/astra_a/kernel_a.md#2-keep-the-positive-endpoint). The constant uses $N+a-2f$ remaining points. Certification or checked overflow failure disables this cut at `797–800,944–987`. I rely on the [published error budget](../../analysis/cube-pair/ERROR_BUDGET_A.md), including its compiler and environment conditions. I did not replay its constant checks.
- **Other modes** — B1 endpoint dual, forced $\Phi_3$, B1 cube pairs and endpoint-first are gated out at `208–209,227–228,294–297,1675,1855,3687,3811`. Fixed-factor mode excludes A1B0 at `3410`. With live masks disabled, the two-case bounds use a minimum, interval hull or both-fail rule at `1120–1152,1443–1481,2207–2214,2726,2973–3028`. Sampling and test-only hooks do not supply proof output.
- **Whole and factored leaf** — `3070–3126` recompute a proposed joint rejection using the analytic cap and, if available, the certified discriminant. When only one bit fails the preliminary test, `3108–3109` preserve the original mask. The factored check at `2425–2450,3142–3144` then uses precisely the remaining alternatives, subject to item 15.
- **Consumption** — `worker.py:781–783,982–1002,1468–1490` skip A1 at $t=17$ under the ordinary degree-37 limit since its degree is 38. B0 normally runs alone there. The split cache key includes $t,L$, ceiling, mode, trace and version at `q_search.py:814–818`. The shared lines are raw. Lines `490–560,1514–1529` run B0 parity, its whole bound, reconstruction with $\delta=0$, factored filter and optional solver. Solver errors and undecided survivors must remain visible.

### High — inherited numerical conditions

A valid union argument cannot repair an incorrect deletion by an individual bound.\
These are failure scenarios, not observed lost solutions.

- **Derivative ranges** — `2557–2563` round inward. If a true strict upper bound is $m+5\cdot10^{-8}$ for an integer $m$, the code caps it at $m-1$. Near-zero extrema at `3137–3141` or near-coincident derivative roots at `3262–3265` can also fail before a certified discriminant helps. Use outward intervals and exact sign or root isolation on ambiguity. See [A.14](backbone_A14_derivative_chain_prunes_review.md).
- **Energy and Toeplitz** — `1496–1504` can drop a case on a rounded negative budget before interval padding. At `1032–1039` an accumulated error making $1-\alpha^2<-10^{-9}$ rejects before the small-pivot fallback. Enclose the running sums and pivots, including previous recursion errors. Keep ambiguous cases. The generic signed products at `1003–1009` also precede the size check. Use checked multiplication for all modes.
- **Tail and lattice** — `1780–1810,1832–1839,2118–2125,2150–2169` charge both a boxed residual and projected integer costs. If the residual direction overlaps the projection, the same energy can be charged twice. Bound their joint Gram matrix or use a checked quadratic completion. The separate Newton test at `2055–2076` needs propagated rounding bounds. See [A.6](elbowroom_A6_astra_review.md) for a concrete overlapping-direction example and the scope of the signed-integer analysis.
- **Mass and whole bounds** — Cancellation in `1299–1307` can move the last feasible integer outside the rounded moment interval. At `1359–1368` an overestimated endpoint charge can leave an apparently nonpositive budget. Propagate intervals through the moment recurrence, logarithms and exponentials. Retry uncertain comparisons exactly or keep the branch. The Python prefilter at `q_search.py:437–456` uses exact powers only inside its relative margin. Extend that comparison to every tentative rejection unless a library error bound is established.

## Evidence and next checks

I ran one non-grid file with Windows Python.\
It uses exact fractions for rounding and synthetic files for cache behaviour.

```powershell
python analysis/astra/a15_17_review_check.py
```

**Computer-assisted** — Eleven lifts and range bounds passed, as did the signed endpoint example. The synthetic norm error and both cache witnesses reproduced.\
**Measured** — No cell searches, timing comparisons, production binary replays or ledger checks were run. No statement about completed rows follows from this review.

### Node proposals only

These are proposed tests after the harness can record the required comparisons.\
Use the dashboard with a live cell feed and isolated non-proof results.\
Obtain placement, price and a time estimate with `job.py start … --pick-only` before requesting approval.

1. **Leaf replay** — Compare every proposed factored rejection with the exact block products and rational radical bounds. Cover both traces and all four cases, including cubic divisors and an empty pool. Save discrepancies and minimum margins.
2. **Union and recovery** — Compare A1 and B0 survivors separately with the same cases filtered from complete shared output. Include a cell inside the cube-pair gate, one outside it, a lattice-active prefix and a trace $-1$ control. Repeat after cursor resume and a simulated missing part in an isolated fixture. Require fallback on missing data.

Stop on the first disagreement, missing feed or unaccounted cursor.\
Save partial diagnostics and count no interrupted run toward proof.\
Matching samples would provide measured evidence only.
