# Survivor characterisation, t ≤ 13 (trace −2): Fable's notes

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

*2026-12-22. Analysis only: no production code, ledger or branch was changed. Code read from
`origin/main` at `4f6624b`. Scripts, probe data and outputs are in `fable/`.*

**Independence.** This is a characterisation, not a review. Two things it touches were written by
Fable (the `astra_candidates` step, item 9 of `docs/FABLE_REVIEW.md`, and the energy bounds, item 6),
so the proposal in section 4 needs a reviewer from another model.

**Claim levels used below.** *Proven* = the argument is given here. *Measured* = counted on the
dataset or on a probe sample; sample sizes are stated. *Conjecture* = not established.

## Summary

1. **"Top of the q₁ window" is the same thing as "largest F0".** F0 = 2s/L² with
   s = q₁ + L·ceiling (proven, and checked on all 510,855 rows). Both verifiers get more expensive
   as F0 grows. The offset from the cell's largest q₁ is a proxy for this.
2. **The two kinds of hard survivor have different causes.**
   - *Case B:* a smooth cost distribution cut by two fixed budgets. A survivor was "hard" when the
     Astra walk needed more than 2,000 prefixes **and** LLL needed more than 50,000 nodes.
   - *Case A:* hard means "the Astra walk did not return EMPTY". On the probe sample this split is
     exact apart from 6 survivors. LLL is close to useless in case A δ1 whatever the tier.
3. **Tier 3 is an artefact of where the walk stops in case A.** The walk checks positivity for the
   first half of the coefficients only. Continued through the forced second half (as case B already
   does), it left 0 candidates on 91 of 91 hard case A survivors tried, against 1,808 before.
   Experiment on a scratch copy; soundness for case A is not reviewed.
4. **|Q(0)| = 1 is confounded with s in case A.** At fixed (L, s) it does not predict tier 3.
   In case B it has the opposite effect: |Q(0)| = 1 makes the walk easy and LLL hard.
5. **q₂ within a column does not predict** once the survivor is in the hard region.

## 1. Mechanism

### 1.1 q₁ and F0 (proven)

With a₁ = 2tL + q₁ + δL (`q_search.whole_lb`) and ceiling = (4t + 2δ − 2k′ − L)/2, where k′ = 2 in
case B and 3 in case A:

    F0 = 2a₁/L² − 2k′/L − 1 = 2(q₁ + L·ceiling)/L² = 2s/L²,   s := q₁ + L·ceiling = L·(ceiling − e₁).

s is the slack below the ceiling, a positive integer or half-integer. The largest q₁ in a cell is the
largest s and the largest F0. `fable/tiers_by_slack.py` asserts the identity on every row.

### 1.2 Why cost rises with F0

**Astra walk (proven bound, from `analysis/astra/verify.py`).** At level n the integer coefficient c
runs from ⌈base − L(hi + shift)⌉ to ⌊base − L(lo + shift)⌋ with hi − lo ≤ 2·mass and
mass = F0 − (fixed endpoint and cyclotomic floors) ≤ F0. So each path has at most

    ⌊2·L·mass⌋ + 1 ≤ 4s/L + 1

children per level, before the dual cuts and the Toeplitz test. L·F0 = 2s/L is therefore the natural
size parameter of the walk: the number of integer moment values that fit in the mass. This bounds the
branching; it does not prove the walk is large.

**Measured.** Recorded inline prefix counts, B13 δ0 L7, by s = 3.5 … 7.5: median 1, 3, 6, 12, 12 and
90th percentile 3, 12, 47, 170, 231 (`fable/settle_nodes.txt`). Probe, case B, 200 survivors: the walk
hit the 2,000 cap on 1 of 99 with L·F0 < 3 and on 57 of 101 with L·F0 ≥ 3.

**LLL branch and bound (measured only).** Probe of 956 case B survivors, LLL alone, budget 300,000
(`fable/probe_report.txt`). Median nodes per column, B13 δ1 L4, tier 0 rows, s = 2 … 10:
14, 364, 3,508, 13,092, 26,216, 25,760, 29,225, 44,126, 38,458.

- Nodes rise by a factor of 2 to 26 per step of s up to L·F0 ≈ 3, then level off for L ≥ 4. At
  L = 2–3 they keep rising past the 300,000 budget. I have no explanation for the plateau.
- Tier 0 and tier 1 are one distribution cut at 50,000: in B13 δ1 L4 at s = 7 the tier 0 sample has
  median 25,760 and the tier 1 sample 80,089.
- log(nodes) correlates 0.96 with log(`lat_vol`) and 0.98 with log(`lll_box`), against −0.27 for
  LB/F0 (B13 δ1, n = 697). `lat_vol` is the simplex volume in lattice units, which the solver
  computes before LLL. It is below 1 for all 956 case B survivors probed (10⁻¹⁰ to 0.75), and above 1
  for 17 of the 165 case A survivors probed (largest 18).

### 1.3 What was checked and not found

- **Not a ceiling or cap artefact.** The hard columns are the ones *farthest* from the ceiling
  (largest s). The ceiling side (s small, F0 near 0) is the easy side.
- **Root configuration near z = −1 or |z| = 1:** not examined directly. Large s means small root sum
  e₁, so the roots y_j are pushed toward y = 0 (z = −1). Whether that shapes the lattice badly beyond
  what `lat_vol` already captures is open.
- **Why the window ends at the top** (survivor counts fall 5 to 10 times per step of s): not derived.

### 1.4 Case A is a different mechanism (measured)

Probe of 681 case A survivors, including all 127 hard ones of t = 12–13 (`fable/probe_report.txt`):

| Walk outcome (cap 2,000 or 3,000) | n | T0 | T1 | T2 | T3 |
|---|---|---|---|---|---|
| EMPTY | 548 | 548 | 0 | 0 | 0 |
| finished, candidates left | 122 | 6 | 21 | 5 | 90 |
| cut at the cap | 11 | 0 | 0 | 0 | 11 |

LLL alone on 132 tier 0 case A δ1 survivors: 20 settled within 50,000 nodes, 86 were still running at
300,000. So tier 0 in case A δ1 was the walk's doing, and the old fallback to LLL failed because LLL
fails there in general, not because these survivors are special.

In case B the walk left candidates on 0 of 200 survivors.

## 2. Routing

### 2.1 Static rules, full dataset (`fable/rule_eval.txt`, `fable/predict_t14.txt`)

Target: tier ≥ 1 under the budgets the ledger was built with. 510,855 survivors, 1,167 hard.

| Rule | Flagged | TP | FP | FN |
|---|---|---|---|---|
| offset ≤ 4 (needs the whole cell first) | 94,527 | 1,167 | 93,360 | 0 |
| δ = 1, L ≤ 5, L·F0 ≥ 3 (B) or ≥ 2 (A) | 26,735 | 1,167 | 25,568 | 0 |
| Case B only: L·F0 ≥ 3 | 29,769 | 1,039 | 28,730 | 0 |
| Case B only: L·F0 ≥ 3 and L·(F0 − endpoint floor) ≥ 2 | 5,014 | 987 | 4,027 | 52 |
| Target tier 3: case A, δ = 1, L ≤ 4, L·F0 ≥ 2.3 | 782 | 101 | 681 | 0 |
| same and \|Q(0)\| = 1 | 250 | 66 | 184 | 35 |

The endpoint floor is 1/|Q(0)|, or 2/|Q(0)| when Q(0) is even (B δ1). These rules need only (case, δ,
L, q₁, Q(0)), so they work per survivor without seeing the rest of the cell. They say *where* hard
survivors are, with precision 4 to 20 percent. They do not say *which* ones.

q₂: inside the region, the hard fraction by q₂ quintile within a column is 0.10, 0.09, 0.10, 0.08,
0.07 for B13 δ1 L4. No signal.

|Q(0)| in case A at fixed (L, s): A13 δ1 L3 s = 5.5 has 27 of 69 tier 3 with |Q(0)| = 1 and 9 of 25
with |Q(0)| = 2. Same rate (`fable/q0_tables.txt`).

### 2.2 Recommended routing (measured on probe samples; small n where stated)

**Case A: never run LLL.** Walk, then test the candidates; if the walk is cut, raise the cap.
On the 681-survivor sample, the current code reaches LLL only for the 11 cut walks, and all 11 are
tier 3 (LLL failed at 20M). Predicted "LLL will not help": 11; correct: 11; wrong: 0. LLL would have
helped on none of the 548 + 122 others either, because the walk had already settled or bounded them.

**Case B: choose the first method from (L·F0, |Q(0)|).** 200 survivors probed both ways, laptop
seconds (`fable/route_B.txt`):

| Region | n | Walk cut at 2,000 | LLL over 300k | Walk first | LLL first |
|---|---|---|---|---|---|
| L·F0 < 3 | 99 | 1 | 0 | 25 s | 79 s |
| L·F0 ≥ 3, \|Q(0)\| = 1 | 18 | 1 | 17 | 40 s | 161 s |
| L·F0 ≥ 3, \|Q(0)\| ≥ 2 | 83 | 56 | 6 | 733 s | 243 s |

Rule: LLL first when L·F0 ≥ 3 and |Q(0)| ≥ 2, walk first otherwise. The sample is stratified by
column, not weighted by population, so the times are indicative.

**Budget from `lat_vol`.** On the 956 case B rows, `lat_vol ≥ 3·10⁻⁴` predicts more than 50,000 nodes
with TP 272, FP 114, FN 10, TN 560, and catches 104 of 104 that exceeded 300,000 (FP 282). It costs
one determinant, before LLL starts.

None of this changes what is certified. It only changes which exact method runs first.

## 3. Prediction for t = 14

Basis: region populations and tier counts for t = 11–13 (`fable/predict_t14.txt`), node growth
measured between B12 and B13 at fixed (L, s): 3 to 8 times per step of t, larger at larger s.
Three data points per series, so treat every number as a factor-of-3 estimate.

**Where.** δ = 1 only. Case B: L = 2–4, with L = 5 marginal and L = 6 starting. Case A: L = 2–5.
The frontier moved one L per step of t (B δ1: L2 at t = 11, L2–3 at t = 12, L2–5 at t = 13).

**Case B δ1, against the current budgets (inline LLL 1M, recheck 20M).**

| Cell | Survivors with L·F0 ≥ 3 at t = 13 | Est. at t = 14 | Est. over 1M inline |
|---|---|---|---|
| L2 | 38 | ~150 | 35–70 |
| L3 | 1,515 | ~7,500 | 500–1,100 |
| L4 | 7,175 | ~45,000 | 100–1,000 |
| L5 | 13,124 | ~105,000 | 0 to tens |

About 600 to 2,200 survivors needing the 20M recheck, and of the order of 5 to 15 (L2–L3) still open
after 20M. Against the old 50,000 budget the same cells would show tens of thousands of "tier 1".
Not included: survivors the walk settles first, which lowers these; tier 0 survivors whose LLL count
was never recorded, which could raise them.

**Case A δ1.** Survivors whose walk leaves candidates went 1 → 6 → 121. Estimate 1,500 to 2,500 at
t = 14 (range 800 to 4,000), mostly L3–L4, about 100 in L2. Walk sizes grow too (A δ1 L2 median 71 →
172 prefixes). At t = 13, 14 of the 101 with a recorded walk size exceeded 2,000 prefixes and none exceeded 20,000. Estimate 500 to
1,200 over the inline cap and 50 to 200 over the 20,000 recheck cap at t = 14. Those are the ones that
would need the late 200,000 cap or Verifier C.

## 4. Candidate sharper condition for case A δ1

### 4.1 Finish the positivity test in case A (experiment; conjecture that it is sound)

`verify.check` runs `for n in range(1, d//2 if case=="A" else d-2)`. In case B it continues through
the levels where symmetry forces the coefficient, still applying the range and Toeplitz tests. In
case A it stops at the half-way point and hands the leftover P to the root count.

What the leftovers look like (`fable/walk_profile.txt`, 10 tier 3 survivors): 5 to 14 roots outside
the circle, and values such as P(−1) = −22 where a Pisot P needs P(−1) > 0. They are far outside
the simplex; the first-half conditions simply cannot see it.

Experiment (`fable/ext_walk_test.py`, `fable/verify_ext_EXPERIMENT.py`: one line changed to
`range(1, d-2)`):

- `controls()` still passes: the planted case A Pisot polynomials of degree 16, 38, 72 are kept.
- 91 hard case A survivors (all those with ≤ 1,500 prefixes): candidates 1,808 → 0. The last path died
  at the first forced level on 63, within three levels on 82. On 5 survivors paths reached full depth
  and were then removed by the existing resultant(P, P*) test.
- Extra prefixes visited: 2,106 in total.

Effect if adopted: tier 3 survivors settle as `astra_exact`, with no dependence on the root count or
the 60-digit root test. It does **not** shorten the branching half of the walk.

Soundness status: **conjecture.** The argument would be that the level-n conditions are necessary
conditions on a positive measure's moments at every order, and case B already uses the same code past
the half-way point. I have not verified the moment bookkeeping for case A at n ≥ d/2 (the pole at
z = 1 and the sign in the symmetry closure). Needed before use: an independent review, `planted_check.py`
run against the extended walk, and agreement with every case A survivor already settled.

### 4.2 Support-aware positivity during the walk (conjecture, untested)

Every cut the walk uses is a certificate that is non-negative on the whole circle. The measure is
supported on known points: the roots of Q plus the endpoints. Any polynomial g with g(y_j) ≥ 0 at
those points gives a valid inequality ∫g dμ ≥ 0, even if g is negative between them. Example: g(y) =
(y − a)(y − b) with rationals a < b inside one gap between consecutive roots. That g ≥ 0 at every atom
is exact to check (signs of Q at a and b, plus a root count), and the inequality is linear in the
first two moments. Products of such factors give higher levels.

This is aimed at the mid-walk width, which is what will grow at t = 14. Validity of each inequality
is elementary; whether the family prunes enough to matter is unknown. No experiment was run.

## 5. Other observations

- **Case B walk versus LLL are complementary** (section 2.2): |Q(0)| = 1 makes the endpoint floor
  1/|Q(0)| eat most of F0, so the walk is trivial, while LLL has no such shortcut.
- **B δ1 has no survivors with |Q(0)| = 2** in the hard region; the parity rule removes them.
- **On five case A survivors some P passes every level of the extended walk** and is removed only
  because it shares a factor with P* (section 4.1). So emptiness there rests on the resultant test, not
  on positivity alone. This fits `lat_vol` above 1 in the top columns of A13 δ1 L2–L3.
- **B δ0 has too few survivors at L·F0 ≥ 3 (13 in all)** to say whether δ = 0 is easier in itself.

## 6. Not checked

- The plateau of LLL nodes above L·F0 ≈ 3, and why the window ends at the top.
- Root geometry of A near z = −1 for the hard survivors.
- Verifier C (`bb_walk.c`) was not read; `cloop_*` columns were not analysed beyond the README.
- The t = 14 numbers rest on three values of t and on laptop probes of 200 to 956 survivors.
- The LLL probe budget was 300,000, so node counts above that are censored.
- A11 δ1 L2 and B11 δ1 L2 hard survivors (5) were not in the probe sample.

## 7. Proposed test runs (not run: each is over a few minutes)

1. Extended walk (4.1) on all 1,903 case A survivors plus `planted_check.py`, compared with the
   ledger answers. About an hour on a laptop.
2. The extended walk on the 36 hard case A survivors with more than 1,500 prefixes.
3. Case B routing rule (2.2) on a population-weighted sample of a few thousand, on a node, to get
   real core-hours saved.
4. LLL alone at budget 20M on a sample of B13 δ1 L2–L3 at L·F0 ≥ 4, to uncensor the node distribution
   that the t = 14 estimate depends on.

## Files in `fable/`

| File | What |
|---|---|
| `load.py` | dataset loader |
| `columns_by_q1.py`, `tiers_by_slack.py`, `q0_tables.py`, `settle_nodes.py`, `rule_eval.py`, `predict_t14.py` | dataset tables (stdlib), each with a `.txt` output |
| `make_sample.py`, `probe_worker.py` | stratified sample and the WSL probe (calls the production solver, read-only) |
| `probe_A_*.jsonl`, `probe_B_*.jsonl`, `probe_report.py/.txt`, `route_B.py/.txt` | probe data and tables |
| `walk_profile.py/.txt` | walk width per level and leftover candidates |
| `verify_ext_EXPERIMENT.py`, `ext_walk_test.py`, `ext_walk_test_run*.txt` | the extended-walk experiment (section 4.1), added in the stacked draft PR *Extended case A walk*. **Not production, not reviewed.** |

## 8. Candidate cuts (follow-up, 2026-12-22)

*Question: does this data point to new exclusions at enumeration time? Short answer: the survivor
rows mostly do not; the cell table points to one place. Nothing here was tested. I did not read the
in-tree ASTRA moment prune (`astra_*` in `enum_q.c`, review A8), so overlap with it is unchecked.*

**Why the survivor rows are weak evidence for cuts.** A survivor is a leaf that passed AM-GM. Cuts
save internal nodes. The dataset has no per-prefix node counts and no rejected leaves, so it cannot
show where the tree is wasteful, except through `cells.csv`.

**Measured from `cells.csv` (t = 13).** Case A δ1 cells account for 64% of the recorded core-seconds
(3.89M of 6.03M). A13 δ1 L6, L7, L8 alone take 3.50M (58%) and yield 5, 0, 0 survivors. L7 and L8 have
the same Q counts as B13 δ0 L7 and L8 (6,724 and 3), so I read them as the shared A1/B0 tree
(inferred, not checked in the logs). That tree visits 1.7·10¹¹ nodes per cell: 25 million nodes per
leaf at L7, 57 billion per leaf at L8. Every one of those leaves is then settled by the Astra walk in
a median of 1 to 12 prefixes (recorded inline counts, B13 δ0 L7).

### C1. Prefix form of the walk's first levels, for high-L B δ0 / A δ1 (plausible; untested)

The leaf walk kills these Q within a few levels, while the tree spends 10⁷ to 10¹⁰ nodes reaching each
one. The walk's level-n test needs q₁…q₍ₙ₊₁₎ exactly, plus leaf-only quantities (resultants of Q with
2s ± Tₙ, the discriminant term, Q(0)). A prefix version replaces the leaf-only quantities by certified
bounds from the prefix, which is what the energy-LP machinery already produces. Sound if the bounds
are certified in the right direction: plausible, since the walk conditions are necessary conditions
(item A.2) and only the bounding step is new. What it could cut: up to the 3.5M core-seconds above at
t = 13, and the corresponding cells at t = 14 (B14 δ0 L7–8, A14 δ1 L6–7). To establish: (1) for the
6,727 leaves of B13 δ0 L7–8, record the level and the test that kills each; (2) check which inputs of
that test are prefix-determined; (3) compare with what the in-tree ASTRA prune already does and at
what budget; (4) derive and review the bound. Step 1 is minutes of compute.

### C2. Whole-cell cap for the top L of each row (plausible as a target; no certificate)

B13 δ0 L8 has 3 Q lines, B12 δ0 L7 has 1, and all are EMPTY. A cap would remove the most expensive
cell of each row. The data only shows the cell is empty of Pisot polynomials after search; a cap needs
a certificate over the whole window, which is the same mathematics as C1 applied at depth 0–1. The
existing cap certificates evidently did not reach these cells.

### C3. A bound in s that cuts the top q₁ columns (doubtful)

I do not believe one exists beyond what the tree already applies. The top columns are populated by Q
that pass AM-GM, so excluding them needs lattice information about P, not an inequality in s. The
window's upper end is where AM-GM itself fails, and the tree already enforces that from the first
coefficient. A walk-style integrality argument is exact from the prefix alone only when 4s/L < 1, and
no survivor lives in such a column.

### C4. Tighter in-tree bound for case A δ1 at L = 4–6 (sound family; gain unknown)

A13 δ1 L4, L5, L6 emit 54,554, 53,769 and 36,900 Q lines, of which 1.4%, 0.5% and 0.01% pass the leaf
AM-GM filter. The leaf test is far stronger than whatever let those lines through. Closing that gap in
the tree uses the same proven AM-GM family, so soundness is not the issue; whether it removes nodes or
only leaves is unknown. To establish: dump the rejected leaves with their LB/F0 margin and the depth at
which the in-tree bound was last below F0.

### C5. Extended case A walk (4.1) and support-aware cuts (4.2) as enumeration prunes (no)

Both need the complete Q (its roots, or P's forced second half). They are leaf tests. They cannot
prune a prefix, so they stay verifier steps.

### For t = 14

The pattern predicts that A14 δ1 L6–7 and B14 δ0 L7–8 dominate the row's cost while producing almost
no case A survivors. C1 is the only candidate here aimed at that cost.

### 8.1 After the walk-kill profile (test run wkp-b13d0-L7L8, 2026-12-23)

*Input: `walk_profile_run/SUMMARY.md`. Test-run evidence only. No new computation here.*

**C1 is weakened to low priority; C2 gets no support.**

- 2,938 of 6,600 leaves die at level 1 by an empty integer range. Without the dual cuts the level-1
  range has width 2·L·mass ≈ 2 to 4.3 at L = 7, so it always holds an integer (proven from the code's
  range formula). The deaths therefore come from the dual narrowing, which uses the leaf's exact
  resultants and discriminant term. That is a sharpened AM-GM, not a new kind of condition.
- A prefix version is possible in principle: every input can be bounded from a prefix (discriminant
  term from above by the energy LP; resultants with 2s ± T_n for s ≥ 2 are smooth in the moments; for
  s = 1 they are Q(0) and Q(4), where only the integrality floor is available). But the range has to
  shrink from 2–4 to below 1, which needs near-exact values. The same looseness is why the in-tree
  AM-GM bound cannot prune these nodes already. Measured: level-1 death is not decided by the first
  6 coefficients (1,571 survivors still in mixed groups). Soundness plausible, effectiveness doubtful.
- The other 55% die at levels 2–13 along integer paths for P. A prefix form of those is harder still.
- C2: the three L8 lines die at levels 1, 1, 2 by the same leaf tests. Nothing suggests a certificate
  over the whole window that is cheaper than the tree.

**The shared-tree reading, checked in the code (not in run logs).** `q_search._enum_q_mode` sends
A δ1 to mode `A1B0`, which prunes only when min(lb_A1, lb_B0) > F0; B δ0 can then read that cache.
So the 1.48M core-seconds booked to A13 δ1 L7 are the cost of a tree kept alive by case B δ0, in a
cell where every one of its 6,724 lines fails the case A filter.

**New candidate C6: do not share the tree where it costs more than two separate trees (no new
mathematics; saving is a conjecture).**

- Proven (monotonicity): a tree pruned when lb_A1 > F0 is no larger than the A1B0 tree, and likewise
  for B0, other prunes equal.
- Measured (`cells.csv`, t = 13): standalone B0 took 49k, 130k, 362k core-seconds at L = 4, 5, 6 where
  the A1B0 tree took 71k, 308k, 742k. So B0 alone is about half the shared tree at L = 5–6.
- Unknown: the size of a pure A1 tree. If it is small, as 0 to 5 case A survivors per cell suggest,
  separate runs would save roughly half of A13 δ1 L7–L8, about 1.4M of the 6.0M core-seconds of
  t = 13, and more at t = 14.
- Needed: (1) confirm in the done records that B13 δ0 L7–L8 read the A1B0 cache; (2) confirm mode
  `A1` exists as a production-grade mode with the same reviewed prunes (it is listed in `enum_q.c`;
  I have not checked how it is exercised); (3) run one small cell in modes A1, B0 and A1B0 and compare
  node counts, for example t = 11, L = 6 (shared run: 20,229 core-seconds, so at most about 11
  core-hours for the two extra runs, probably far less).

### 8.2 C6 measured: dead end (2026-12-23, recorded by Drew's decision)

*Added by the main session, not by Fable.* Step 1: the ledger confirms B13 δ0 L7–L8 read the A1B0 cache
(`qcache_hit`, 0 own nodes); at L4–L6 B13 δ0 built its own B0 tree as well. Step 2: mode `A1` is implemented at
every prune site of `enum_q.c` and its tests already run as half of every `A1B0` decision, but the search never
selects it, and its own |Q(0)|, |Q(4)| floor (⌊0.5/F0⌋ + 1, capped at 2 in `A1B0`) has never run on proof work.
Step 3 (test runs on one node, same code): t = 11 L6 separate trees took 2,029 core-s against 2,364 for the
shared tree (−14%, with 8.5% more nodes); the pure `A1` tree alone took 1,144 core-s with 0 lines, so the premise
that it is small fails. Numbers: `C6_STEP3.md`. Drew stopped C6 here as a dead end; the result is kept in `C6_STEP3.md`.
