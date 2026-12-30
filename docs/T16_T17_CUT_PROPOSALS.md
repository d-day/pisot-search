# Cut proposals for the t = 16 and t = 17 rows

**Status: a proposal only.\
Nothing here has run on the cluster, nothing is switched on, and nothing is reviewed.**

**Author: Fable, 2026-12-30.\
Fable also wrote the root-coordinate certificates, so this is not an independent view of them.**

## In short

The rows `t = 16` and `t = 17` are too big for any cut that only thins them.\
This page ranks what could make them feasible, and says what each idea rests on.

- **The size of the problem (measured):** the sampled `t = 17` row holds about `10^16.6` search nodes, about `$1.4M` of compute at today's speed (modelled).
- **Low `L` is not where the work is (measured):** the cells `L = 2..5` hold `1.0%` of the sampled `t = 17` nodes.
  A perfect cut there saves `1%`.
- **Closing cells from the right is needed but not enough (measured):** closing every `L >= 8` at `t = 17` leaves `28%` of the sampled nodes.
- **One idea has the right size (modelled):** search for the companion polynomial instead of `Q`.
  Its leading coefficient is `2` in every cell, so its tree should not grow with `L`.
- **Modelled gain of that idea:** `10^3.2` at `t = 14` rising to `10^5.6` at `t = 17`.
  The identity behind it is proved below; the gain is a model and needs one sampler run to confirm or kill.
- **Measured at `t = 14`, the model fails (2026-12-30):** the companion tree is `10^3.5` below the raw Q tree but `10^2.6` above production on case-B cells.
  The model priced a companion cell as a production cell, so it counted production's cuts as free; see [LOOKING_GLASS_P0.md](../analysis/root_coordinate_cuts/LOOKING_GLASS_P0.md).

## Words used here

These terms recur below.\
Each is defined once here.

- **`Q`:** the polynomial the search builds, with leading coefficient `L` and `t` real roots in `(0, 4)`.
- **Companion polynomial `W~`:** the second integer polynomial of `DERIVATION2.md` §3, written $\tilde W$ in formulas.
  Its roots interlace the roots of `Q`.
- **`A_1`:** the first coefficient the certificates split on (`T14_FABLE_PLAN.md` gives the map to `E_1`).
- **Budget `A`:** the number $A = A_1 - L(k+e-\delta) - L^2/2$, which is positive in every admissible branch.
- **Closed cell:** a `(t, case, L)` where checked certificates cover every `A_1` in all 8 masks.
- **Wall:** the cells where the certificate family stops because real points satisfy every one of its constraints.
- **Sampled:** estimated by the tree sampler ([SAMPLER.md](SAMPLER.md)); it measures tree size, never cut safety.

## What the samples say

This section gives the measured sizes that the ranking rests on.\
It matters because a cut is worth only the nodes of the cells it removes.

The numbers come from the high-precision sample `2026-12-30-v6-hp-merged` (local commit `48ac6572`, branch `hanna/samples-v6-hp-merged`, not pushed).\
It samples `L = 2..8` under `enum_q` version 6 alone, with no whole-cell exclusion applied.

| Row | Nodes (`log10`) | Relative SE |
|---|---|---|
| `t = 14` | `12.98` | `0.5%` |
| `t = 15` | `14.21` | `0.9%` |
| `t = 16` | `15.44` | `1.1%` |
| `t = 17` | `16.84` | `1.9%` |

- **In scope at `t = 17`:** case `A1` has degree 38 and is outside the search target, so the in-scope row is `10^16.62`.
- **A floor, not the row:** `L = 9` and `L = 10` are open in production at `t = 16` and `t = 17` and are not sampled.
- **Band:** the sampler covers the `E_1` band `[0.70, 1.00)` only.
  The one whole cell that was run (`B14.1.5`, `173.4B` nodes) is `2.5` times its sampled size.

### Where the nodes are

The share of each row's sampled nodes, by `L`, decides which side of the grid matters.\
The left share is `L <= 5` and the top share is `L = 8`; the left side is small in every row.

| Row | Left share | Top share |
|---|---|---|
| `t = 14` | `7.3%` | `42%` |
| `t = 15` | `4.3%` | `51%` |
| `t = 16` | `2.5%` | `58%` |
| `t = 17` | `1.0%` | `68%` |

- **`L <= 4`:** `1.2%`, `0.5%`, `0.2%` and `0.06%` of the four rows.
- **Cell precision:** the cells `L = 5..8` have relative SE `0.6%` to `3.6%`; `L = 3` and `L = 4` at `t = 17` have `22%` and `10%`.
- **Consequence:** no cut that acts only at `L = 2..5` can save more than the first column, whatever its mathematics.

### What closing from the right can save

Closing whole cells from high `L` downward is the existing direction.\
These are its ceilings on the sampled band: the factor saved if every cell from `L = 8` up closes, and from `L = 7` up.

| Row | From 8 | From 7 |
|---|---|---|
| `t = 14` | `1.7` | `3.9` |
| `t = 15` | `2.0` | `5.3` |
| `t = 16` | `2.4` | `7.3` |
| `t = 17` | `3.6` | `15` |

- **Real gain is larger:** closures also remove the unsampled `L = 9` and `L = 10` cells, which are probably the largest.
- **Still not enough:** after closing every `L >= 7` at `t = 17`, `10^15.4` sampled nodes remain, about `$90k` (modelled).

### Modelled cost today

These dollar figures are modelled, not billed.\
They use the speed and price of the measured run `e1prof-b14-1` (`107,174` nodes per core-second, `$0.0129` per core-hour).

| Row | Core-hours | Cost |
|---|---|---|
| `t = 14` | `25,000` | `$320` |
| `t = 15` | `421,000` | `$5,400` |
| `t = 16` | `7.2M` | `$93,000` |
| `t = 17` | `108M` | `$1.39M` |

The figures cover the sampled band only, so the true cost is higher.

## The scaling law in the samples

This section reports one pattern in the measured tree widths.\
It is the evidence that the leading coefficient, not the mathematics of each cell, drives the cost.

The sampler records the tree width at each depth `j`.\
Divide the width of a cell by $(L/2)^j$, and all seven cells of a row fall on nearly one curve.\
The table shows four cells of `t = 17`.

| Cell | Peak width | Divided peak |
|---|---|---|
| `L = 2` | `10^9.44` | `10^9.44` |
| `L = 4` | `10^13.26` | `10^9.65` |
| `L = 6` | `10^15.15` | `10^9.40` |
| `L = 8` | `10^16.25` | `10^9.07` |

- **How tight:** at `t = 17` the divided widths of the seven cells span at most `0.3` in `log10` at each depth from 1 to 9, and at most `0.65` up to depth 12.
- **The same at `t = 14`:** divided peaks run from `10^7.01` to `10^7.78` while raw peaks run from `10^7.59` to `10^12.31`.
- **Reading:** the region of root configurations the search explores barely depends on `L`.
  The count of integer polynomials inside it grows like `L` per coefficient.
- **Claim level:** measured on the sample; the reading is an inference.
- **Reproduce:** `width_log10` of each cell in the sample file, minus `j * log10(L/2)`.

## Ranked proposals

This table orders the proposals by the size of the gain, since only a very large gain makes the rows feasible.\
Each has its own section below.

| Rank | Proposal | Gain |
|---|---|---|
| 1 | Companion-side search | `10^3` to `10^5.6` (modelled) |
| 2 | Finish `t = 16, 17` closures | up to `15` (measured ceiling) |
| 3 | Sample `L = 9, 10` | none; removes a blind spot |
| 4 | Two-sided value pinning | under `1.08` alone |
| 5 | Field-discriminant bound | under `1.02` alone |
| 6 | Missing self-resultant | none at the wall |
| 7 | Level 3, congruence lattice | under `1.08` alone |
| 8 | Central-root test | not a cut |

- **Ranks 4 to 7** act at `L <= 5` or thin branches, so the first table caps them.
  They matter more after rank 1, because the companion polynomial behaves like an `L = 2` polynomial in every cell.
- **Scope of everything here:** Pisot units of trace `−2` only.
  Theorems 1 to 4 of `DERIVATION2.md` use $P(0)=\pm1$; I prove nothing for non-units.

## 1. Search for the companion polynomial

The search today builds `Q`, whose leading coefficient is `L`.\
The companion polynomial of the same candidate has leading coefficient `2` whatever `L` is, so the proposal is to build that one instead.

### Claim

Every Pisot unit of a cell gives a companion polynomial with integer coefficients, leading coefficient `2`, a trace fixed by `L` alone, and a fixed positive budget.\
So a search over companion polynomials is complete, and its tree has no factor `L` per coefficient.

The notation is that of `DERIVATION2.md`: $\tilde Q=y^\delta(y-4)^eQ$ with roots $\tilde y_1<\dots<\tilde y_m$, $m=t+e+\delta$, and $\tilde W=2y^m+w_1y^{m-1}+\dots$ with roots $v_1<\dots<v_m$.

**Corollary of Theorem 2 (dual form).**

$$\frac{\tilde Q(y)}{\tilde W(y)}=\frac L2+\sum_{k=1}^m\frac{\tau_k}{y-v_k},\qquad \tau_k=\frac{\tilde Q(v_k)}{\tilde W'(v_k)}>0,\qquad \sum_{k=1}^m\tau_k=\frac{L^2F}{4}=\frac A2 .$$

> *Proof.* Theorem 2 gives $T=\tilde W/\tilde Q=2/L+\sum_i\rho_i/(\tilde y_i-y)$ with all $\rho_i>0$, so $T'>0$ away from the poles, and $T$ has the $m$ simple zeros $v_k$. Hence $1/T$ has exactly the simple poles $v_k$, with residues $1/T'(v_k)>0$, and it tends to $L/2$ at infinity. The difference of the two sides is a rational function without poles that vanishes at infinity, so it is zero. Expanding at infinity, $\tilde Q/\tilde W=\tfrac L2+(\tilde q_1/2-Lw_1/4)\,y^{-1}+\dots$, and with $\sum\tilde y_i=-\tilde q_1/L$, $\sum v_k=-w_1/2$ the coefficient is $\tfrac L2(\sum v_k-\sum\tilde y_i)$. Equations (4) and (5) give $\sum v_k-\sum\tilde y_i=LF/2$. $\square$

Four exact consequences, each used by the search below:

- **D1, the trace:** $w_1=L+2k-4m-2(e-\delta)$, from (5).
  It does not depend on `A_1`.
- **D2, the roots:** $v_1,\dots,v_{m-1}\in(0,4)$ and $\tilde y_m<v_m\le4+A/L$.
  The upper bound is strict when $m>1$; equality needs a single pole at `4` ([ASTRA review](../analysis/root_coordinate_cuts/ASTRA_LG_REVIEW.md)).
- **D3, the poles:** if $\delta=1$ then $\sum_k\tau_k/v_k=L/2$; if $e=1$ then $\sum_k\tau_k/(v_k-4)=L/2$.
- **D4, the energy bound:** $|\mathrm{disc}\,\tilde W|\ \ge\ 2^{t'-2}\,n\,|\tilde W(0)|^\delta|\tilde W(4)|^e\,(2m/A)^m$, with $n\ge1$ the integer of Theorem 4.

> *Proofs.* D2: by (3) the first $m-1$ roots lie between roots of $\tilde Q$; if $v_m>4$ then $T(v_m)=0$ reads $2/L=\sum_i\rho_i/(v_m-\tilde y_i)\le F/(v_m-4)$, so $v_m\le4+LF/2=4+A/L$. D3: put $y=0$, respectively $y=4$, in the corollary, where $\tilde Q$ vanishes. D4: $\prod_k\tilde Q(v_k)=\mathrm{Res}(\tilde W,\tilde Q)/2^m$ and $\prod_k\tilde W'(v_k)=\pm\,\mathrm{disc}\,\tilde W/2^{m-2}$, so $\prod_k\tau_k=|\mathrm{Res}(\tilde Q,\tilde W)|/(4\,|\mathrm{disc}\,\tilde W|)$; the arithmetic–geometric mean inequality gives $A/(2m)\ge(\prod_k\tau_k)^{1/m}$; and $|\mathrm{Res}(\tilde Q,\tilde W)|=2^{t'}n\,|\tilde W(0)|^\delta|\tilde W(4)|^e$ by Theorem 4 and the product rule for resultants. $\square$

- **Checked so far:** at all 27 saved points of `certs/witness_points_t14_L6.jsonl`, the corollary and D2 to D4 hold: $\sum\tau_k=A/2$ to 4 decimals, every $\tau_k>0$, both pole sums equal `3.0`.
  That is arithmetic on stored points, run on the laptop in a second; it is not a search and not a proof.
- **Checked on real units:** all 937 units of `data/units1.json` (traces `−2` to `3`, degree up to 38) pass, with 0 failures.
  Only one of the 937 has trace `−2` (`A1`, `L = 1`, `t = 17`); the identities do not depend on the trace, but the check is not a sample of the target row.
  D1 and $\sum\tau_k=A/2$ were compared in exact integers; positivity, D2, D3 and D4 in floating point (laptop, `0.3 s`).
- **Not checked:** positivity and D2 to D4 in exact arithmetic, and the script is not in the repository yet.

### Why the tree should be small

The same root configurations are explored on both sides.\
Only the spacing of the integer grid differs.

In root coordinates D4 reads $\prod_{k\ne l}|v_k-v_l|\ge|\mathrm{Res}(\tilde Q,\tilde W)|\,(m/2A)^m$.\
The search over `Q` obeys the same bound with the $\tilde y_i$ in place of the $v_k$.\
The two root sets interlace and their sums differ by $A/L$.

- **Grid of `Q`:** its `j`-th coefficient is `L` times a symmetric function of the roots, so prefixes of length `j` number about $L^j$ times a volume.
- **Grid of the companion:** the same with `2` in place of `L`.
- **So the model is:** a companion cell costs about what an `L = 2` cell of the same degree costs.
  The scaling law above is the measured half of this; the equal-volume half is an argument, not a measurement.

### Scope

Units of trace `−2`, the same cells as the current search.\
The companion search needs an upper bound for the budget `A` in each cell.

- **Where the bound comes from:** the checked root-coordinate claims, which leave a short band of `A_1` in each open cell.
  In `claims-t14-8` the largest surviving budget is between `3` and `15` over all open cells of `t = 14` and `t = 15`.
- **What that makes it:** a search that rests on the certificates, so it is a proof-path change (`PROOF-PATH`).
- **Not covered:** `t = 16` and `t = 17` at `L = 2..6`, where no root-level certificate search has run (proposal 2 supplies them).
- **Earlier verdict:** [CLAUDE_PRUNING_PROPOSALS.md](CLAUDE_PRUNING_PROPOSALS.md) §5.4 and [CUTS_AUDIT.md](CUTS_AUDIT.md) §5.1 list the companion side as dead, because "it loses the fixed budget".
  The corollary is the new mechanism: in the `y` coordinate the budget is fixed and every mass is positive.

### Modelled gain

**Superseded by measurement at `t = 14`:** see [LOOKING_GLASS_P0.md](../analysis/root_coordinate_cuts/LOOKING_GLASS_P0.md).\
The figures below are kept as the record of the model and should not be quoted as a gain.

This is a model, labelled as such.\
It replaces each sampled cell by the sampled `L = 2` cell of the same row and case, raised by the measured growth per degree for the `e + δ` extra coefficients.

| Row | Companion row | Modelled gain |
|---|---|---|
| `t = 14` | `10^9.8` | `10^3.2` |
| `t = 15` | `10^10.5` | `10^3.7` |
| `t = 16` | `10^11.1` | `10^4.4` |
| `t = 17` | `10^11.0` | `10^5.6` |

- **A second model agrees:** dividing each cell's own width profile by $(L/2)^j$ gives the same totals within `0.1` in `log10`.
- **In core-hours:** about `17`, `77`, `300` and `270` for the four rows, against `25,000` to `108M` today.
- **Error bar:** I cannot give a measured one.
  My judgement is a factor `30` either way; even `1,000` times worse leaves `t = 17` under `$5,000`.
- **Why it could be worse:** the top root may lie up to $A/L\le4$ above `4`; the budget is known only as a bound; none of `enum_q`'s special cuts has a companion form yet.
- **The flaw found later:** the sampled `L = 2` cell already includes every production cut.
  At `t = 14`, case B, those cuts are worth about `10^6.6` at `L = 2`, so the error was about `10^6`, not a factor `30`.
- **Why it could be better:** a companion cell is one trace value, while an `L = 2` cell sums about 15 of them.

### Evidence needed before it counts

A new search direction changes what the proof enumerates.\
These are the obligations, in the order they would be met.

1. **Review of the corollary and D1 to D4** by `ASTRA` or another non-Fable reviewer.
2. **A companion mode of the enumerator,** off by default, with the planted-unit test: the companion polynomial of every known unit must survive node by node.
3. **A companion verifier:** for a surviving companion, decide exactly whether an integer $\tilde Q=\tfrac L2\tilde W+\sum_k\tau_k\tilde W/(y-v_k)$ exists with all $\tau_k>0$, $\tilde Q\equiv y\tilde W \pmod 2$ and $y^\delta(y-4)^e\mid\tilde Q$.
   This is the mirror of the existing exact residue verifier.
4. **Parity on certified rows:** the companion search must find no unit at `t = 8..13`, and must recover every unit of the trace `−1` gate.
5. **Checked claims for the budget bound** in every cell it runs on.

### Cheapest decisive experiment

One sampler comparison settles whether the model is right to within a factor `100`.\
It needs new code first, so it is a `MISSING-HARNESS` item with its own small PR.

- **Build (Smith work):** a sampler-only companion mode that enumerates $w_2,\dots,w_m$ with `w_1` from D1.
  It keeps a prefix only if real roots as in D2 are still possible and D4 can still hold with $A=A_{\max}$ and $n=1$.
- **Run:** the tree sampler on that mode for `t = 14` and `t = 16`, `L = 2..8`, all four cases, as a `sounding_job.py` program job with the cell feed.
- **Measure:** sampled companion row total with its standard error, against the row totals above.
- **Abandon rule:** if the companion row at `t = 16` is not at least `100` times below `10^15.44`, stop and record the idea as failed.
- **Cost (modelled):** under `$1` of node time for the sampling, by the `36` minutes the 20,000-path sample took; the cost is the Smith's time.
- **Cheaper still, and first:** put the 937-unit check in the repository as a unit test with exact arithmetic throughout (laptop, seconds).

### What would falsify it cheaply

Three outcomes would end the proposal early.\
Each costs cents.

- **A unit whose companion breaks D1 to D4** in the exact check.
- **A planted companion that the prototype prunes.**
- **A sampled companion tree that keeps the factor `L` per level,** which would mean the equal-volume argument is wrong.

## 2. Finish the closures at t = 16 and t = 17

The root-coordinate certificates already cover parts of both rows, from the Python search of 2026-12-23.\
This proposal says what is closed, what is only reduced, and what evidence is still missing.

### What the existing certificates give

These counts are from `analysis/root_coordinate_cuts/README.md` §3.\
Every certificate was re-checked by `certify2.py` and by the Rust checker; none has been through `claims.py` or ASTRA's independent checker.\
The last column names the cases that production does not exclude today.

| Cell | Result | New cases |
|---|---|---|
| `t = 16`, `L = 10` | closed, all cases | `B0` |
| `t = 16`, `L = 9` | `A0`, `B0` closed | both |
| `t = 16`, `L = 8` | `B1` closed | yes |
| `t = 17`, `L = 10` | `A0`, `B0` closed | both |

- **Only reduced at `t = 16`:** `L = 9` keeps 3 branches (`A1`: `A_1 = 59, 62`; `B1`: `50`); `L = 8` keeps 13; `L = 7` keeps 96.
- **Only reduced at `t = 17`, in scope:** `L = 9` keeps 12 branches and `L = 8` keeps 61.
- **Never searched:** `L = 2..6` in both rows, and most of `L = 7` at `t = 17`.
- **Four odd survivors at `t = 17`:** `A_1 = 306`, `308`, `275` and `230` sit alone near the top of their windows.
  They were never looked at and are counted as alive.

### What "outside the table range" means for t = 17, A1

Case `A1` at `t = 17` has degree 38, the degree of the known example.\
The theorem under proof is about degree 37 and below, so this quadrant needs no closure.

- **The machinery covers it anyway:** the certificate search ran there (`L = 11` closed, `L = 10` one branch).
- **Use it as a control:** the known degree-38 unit lies in `t = 17`, `A1`, `L = 1`.
  No valid claim may cover its `A_1`, so a claims run over that cell must leave it open.

### Why the line rises with t, and where it should stop

The line is the smallest `L` closed in all four cases: `7` at `t = 14`, `8` at `t = 15`, `10` at `t = 16`.\
The companion view explains the direction and suggests the last step is a search artefact.

By D1 the companion's roots have total $2m-(k-e+\delta+L/2)$.\
So each step of `L` lowers the mean root by $1/(2m)$, while the constraints on a leading-coefficient-`2` polynomial do not change with `L`.\
A cell closes when the mean falls below what such polynomials allow.

- **Model:** the allowed mean is roughly constant, so the closing `L` grows linearly in `t` with slope under `1`.
- **Data at `t = 14` and `15`:** case `A0` moves from `7` to `8`; case `B1` stays at `7`.
- **Guess, not a result:** the true line of this family is `8` or `9` at `t = 16` and `9` or `10` at `t = 17`.
- **Why the table may understate it:** the Python search stalled where the Rust search later closed branches (`t = 14`, `A0`, `L = 7`, `A_1 = 46`).

### Evidence needed

A closure counts only after a checker accepts a claim for it.\
For these two rows the chain is not yet complete.

1. **Claims:** build claim records from the `t = 16` and `t = 17` result files with `claims.py` and have the checker accept them, as `claims-t14-8` did for `t = 14` and `15`.
2. **Independent replay:** ASTRA's checker over the same certificates, as it did for `claims-t14-8`.
3. **Approval:** using any closure as a cap is a `PROOF-PATH` decision for Drew.

### Cheapest decisive experiment

A Rust sweep of the open branches decides the 89 nearly-closed branches and fills the unsearched cells.\
The harness exists: it is the sweep suite of `rust/certsearch`, one shard file per node.

- **Step A:** the 3 + 13 branches of `t = 16`, `L = 9, 8` and the 12 + 61 in-scope branches of `t = 17`, `L = 9, 8`, with the polynomial sets of stage 2.
- **Step B:** whole-window root cells for `t = 16` and `t = 17` at `L = 2..7`.
  These give the budget bounds that proposal 1 needs.
- **Step C:** the claims check over A, B and the saved archives.
- **Measure:** branches left per cell, and for each newly closed cell its sampled node share.
- **Cost (modelled):** `$2` to `$5` in all.
  Stage 1b ran 20 whole-window cells of `t = 15` in four jobs of 9 to 11 minutes; stage 2 cost about `$7` for 96 cells; a claims check cost `$0.71`.
- **Abandon rule:** stop a cell that passes twice the time of the slowest `t = 15` cell of the same `L`, and split it by `A_1`.

## 3. Sample the cells that were never sampled

The sample stops at `L = 8`, and the open cells at `L = 9` and `L = 10` are probably the largest of their rows.\
Without them no node-weighted gain for `t = 16` or `t = 17` can be stated.

- **Run:** `sounding_job.py` with `--l-min 9 --l-max 10` for `t = 15..17`, at the path counts of the high-precision sample.
- **Measure:** `log10` nodes and relative SE per quadrant, added to the sample library.
- **Cost (modelled):** under `$1`.
- **What it changes:** the measured value of the closures in proposal 2, which today has no number.

## 4. Cuts from the left: where the wall stops them

The task asked whether a different family bites at low `L`, where the root-coordinate family stops.\
The short answer: some do, but the left side holds too few nodes for any of them to matter alone.

### What the wall is

The wall is an integrality gap, not a missing inequality of the same kind.\
The certificate family uses about a dozen consequences of "`Q` and its companion have integer coefficients", each of the form "a non-zero integer is at least 1".

I read the 27 saved points of `t = 14`, `L = 6` to see what they look like.

- **They are thin:** the largest margin is `0.05` in logarithm and the smallest `0.00006`.
- **They are not integer:** site values such as $Q(2)=-1.57$ and $\tilde W(1)=0.29$ appear, where a real unit has integers.
- **They lean on small factors:** in 22 of the 27 the polynomial $y^2-3y+1$ divides the companion.
- **So a new family must use integrality from both sides,** or arithmetic of the number field, or enumerate.

### Two-sided value pinning (joint projection)

The family bounds each site value from below only.\
Pinning a value to each admissible integer in turn uses the upper side as well.

- **Derivation sketch:** $\log|U(j)|=\log c$ is an equality; its convex side is bounded on small boxes by chords, as (S+) does at level 2.
  The full congruence lattice $\Delta^kU(0)\equiv0\pmod{k!}$ keeps one value vector in 288, so it sets how many cases there are.
- **Cells:** every open cell; strongest where values sit at their bounds, which is the wall.
- **Expected shrink:** unknown.
  The pinned face is still part of the feasible set, so a kill is not automatic.
- **Proof obligations:** completeness of the value split; the chord bound; the lattice index.
- **Cheap falsifier:** a float screen on the surviving branches of `t = 14`, `L = 2..6`: add the pinned equalities and count branches that stay feasible.

### Field-discriminant bound

The discriminant of an irreducible `Q` is at least the smallest discriminant of a totally real field of degree `t`.\
That published bound is far above `1`, and it bites exactly when `L` is small.

- **Derivation sketch:** $L^{2t-2}\prod_{i\ne j}|y_i-y_j|\ge d_{\min}(t)$ is concave in the ordered roots, so it enters the certificates as one more constraint.
- **Why low `L`:** the left factor is $18$ in logarithm at `L = 2`, `t = 14` and $47$ at `L = 6`, against a field bound near $39$.
  At the 27 saved points the root part is between `2` and `18`, so the bound would hold at `L = 6`, and fail at `L = 2` and mostly at `L = 3` for the same shapes.
- **Cells:** `L = 2..4`, which hold `1.2%` of `t = 14` and `0.06%` of `t = 17`.
- **Proof obligations:** a split on the factor type of `Q`, since a product of small factors has a small discriminant; and a published table as an outside premise, new for this proof.
- **Not verified:** the field bounds here are from memory (about `17` per degree at degree 14).
  Take them from the published tables before any use.
- **Where it matters more:** on the companion polynomial, whose leading coefficient is `2` in every cell.
  At the saved `B1` points its root discriminant is `15.5`, near the bound for degree 13.

### The self-resultant that is not used

When an auxiliary polynomial $q$ divides `Q`, the resultant of $q$ and $Q/q$ is a non-zero integer, because `Q` has simple roots.\
`rules()` in `certify2.py` lists no constraint for that state, and none for the companion's.

- **Status:** sound and free to add; one line per state.
- **Measured at the wall:** at the 27 saved points these resultants are between `1.8` and `7.8`, so the constraint excludes none of them.
- **A refinement:** such a resultant is a norm from the field of $q$; for $y^2-3y+1$ it cannot be `2` or `3`.
  That is again a two-sided statement and falls under value pinning.

### Level 3 and the congruence lattice

Both are already on the Cutboard as waiting.\
Neither changes the picture above.

- **Level 3:** sound by the convexity of $y^3$; it thins `(A_1, A_2)` branches and closes none so far at level 2.
- **Congruence lattice alone:** it raises lower bounds only, and cannot touch patterns whose four interval counts are all even.
- **Ceiling for both:** the `L <= 5` share of the first table, unless they run inside a companion search.

### Central-root test

ASTRA's central-root test asks whether a real conjugate lies in $[-1/2,1/2]$.\
It orders a hunt for an example; it cannot close a cell.

- **Why:** a unit need not have such a root, so its absence excludes nothing.
- **In root coordinates:** the Pisot root itself is the one solution of $T(y)=1/\sqrt{y(y-4)}$ above the top root, and it exists for every interlacing pair.
  So it adds no constraint.
- **Use:** scheduling only.

## Approvals this would need

These are Drew's decisions, not an agent's.\
None has been asked for yet.

- each cluster run above, with its placement and price from `--pick-only`;
- the companion-mode prototype as its own PR;
- any use of a closure or of the companion search toward the proof (`PROOF-PATH`).

## Not checked

This lists what I did not read, run or verify, so a gap is not taken for a pass.

- **No cluster run:** every number marked modelled is a model; no placement was previewed.
- **The dual corollary in exact arithmetic:** D1 and the sum are exact on the 937 units; positivity and D2 to D4 are floating point there and at the 27 saved points.
- **The equal-volume argument** behind the modelled gain.
- **Field-discriminant constants:** from memory.
- **`enum_q.c`:** I did not read how its cuts would carry over to a companion mode.
- **The sample:** read from a local commit that is not on `main`; three of its cells miss the 3% target, and its report says heavy tails may make stated errors too small.
- **The `t = 16` and `t = 17` archives:** I used the README tables, not the files.

## Mismatches found

These are places where two records disagree.

- **Companion side "dead":** `CUTS_AUDIT.md` §5.1 and `CLAUDE_PRUNING_PROPOSALS.md` §5.4 against the corollary here.
  Neither file is changed by this page.
- **Sample name:** the task named a 200,000-path version 7 sample; the one found is version 6, with 200,000 and 400,000 paths.

## Related documents

These cover the same rows from other angles.

- [T14_FABLE_PLAN.md](T14_FABLE_PLAN.md): the `t = 14` plan and the index map.
- [T14_T15_MULTINODE_PLAN.md](T14_T15_MULTINODE_PLAN.md): the sweep stages and what they cost.
- [CUTS_AUDIT.md](CUTS_AUDIT.md): active cuts, proposals and dead ends.
- [SAMPLER.md](SAMPLER.md) and [SOUNDING.md](SOUNDING.md): how tree sizes are sampled.
- [`analysis/root_coordinate_cuts/DERIVATION2.md`](../analysis/root_coordinate_cuts/DERIVATION2.md): Theorems 1 to 4.
