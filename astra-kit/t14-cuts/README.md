# t = 14 candidate cuts: evaluation, strengthened reductions, certificates

**Status: computed, unreviewed.** Nothing here is in the proof path. No repository file, cap or
certificate rule was changed, and no searcher or verifier was run. Every exclusion below has a
rational certificate that `certify.py` re-checks in exact arithmetic, but the inequality itself
(`DERIVATION.md`) has not been reviewed by a human.

**Update, 2026-12-22:** the 15 whole-cell exclusions at t = 14 to 17 are now proposed in
[PR #146](https://github.com/d-day/pisot-search/pull/146) (`analysis/root_caps/` and
`ROOT_EXCL_L` in `worker.py`). Merging that PR switches them on. The windows, the level-2
certificates and the t = 13 certificates are still only in this folder.

## Result in brief

Both proposals in the handoff are mathematically sound. Their numbers are far too weak, because
the optimiser that produced them (160 Adam steps, degree 12) had not converged.

With converged witnesses, two new ingredients and an exact checker:

- **L = 9 is excluded in all four cases, and L = 8 in case A1**, at the root, for every value of
  the first coefficient and every vanishing pattern. That is 5 of the 32 open t = 14 cells.
- In the other 27 cells the first coefficient is confined to **5–16 certified values** (the
  handoff's windows were 28–53 values). 105 of the 192 (case, L, mask) branches at L = 4…9 die
  outright (the handoff flagged 28).
- A new exact identity for the resultant removes **66% of the 200,956 stored leaf survivors**
  of t = 9…13 when used in the leaf inequality (float evaluation, section 4).

**The search space is not reduced by 100%, and this method cannot do it.** For A0 at L = 8 and
for most cells at L ≤ 7 I found explicit point configurations that satisfy every inequality the
method uses (section 5). The cells at L = 4…7 keep windows of 10–16 values per case.

**In practice** (section 4, last part): by production's own t = 13 records, the cells this
method removes are the expensive ones at the top of the L range. The estimate for t = 14 is
about a third of the compute, almost all from L = 9. It is an extrapolation, not a measurement.

## 1. What was evaluated

I read the handoff as two proposals:

1. **Root caps:** per-mask exclusions and first-coefficient windows (`A1_keep`, `E1`) from the
   charged energy bound with no prefix.
2. **Prefix cuts:** the same bound at deeper nodes, with the affine tail coupling for
   $n\ge7$ and the mass-path options `--mu` / `--tilt`.

## 2. Verdict on the two proposals

### Proposal 1, root caps

- **The inequality is correct.** I re-derived every step and my independent implementation
  agrees with the handoff's `score` at its own witnesses (96 records, equal up to its 100-term
  kernel truncation, about $10^{-5}$).
- **The numbers are not.** At my converged witness for B1, L = 9, mask 0, $A_1=86$ the handoff's
  own `score` returns −71.5, where its optimiser reported about +10. Its estimate for that mask
  was +16.5 with window 50…100; the certified value is negative on all of 50…251.
- **It contains no certificates**, as its own review boundary says: floats, a truncated kernel
  series and sign tolerances. `certify.py` replaces all three.
- Every one of its 28 flagged masks is confirmed dead by a certificate.

### Proposal 2, prefix cuts

- **Prefix moments** (Newton's identities): correct. The level-2 certificates in `certs/` use
  them.
- **Tail coupling for $n\ge7$:** the affine relation is correct. I checked 3,326 moments against
  moments computed from the roots (worst relative difference $7\times10^{-12}$). It only acts at
  late nodes, and production's v0.8 integer-lattice tail is the integer version of the same
  relation, so I expect overlap. It is not in my checker.
- **`--mu` / `--tilt`:** not usable in the $Q$ tree as proposed. The mass moments are not
  functions of the $Q$ prefix: $\mu_1$ depends on the unknown coefficient $a_2$ of $P$, $\mu_2$
  on $a_3$, and so on. Using them means branching on those integers, which is the mass-moment
  DFS that history records as a dead end below L = 7. I did not verify the tilt algebra.
- **The bound does not decay with depth.** For a fixed witness the bound at depth $n$ is the root
  value minus $\sum_{k\le n}w_k(m_k-m_k^*)^2$. So the surviving prefixes fill an ellipsoid whose
  squared radius is the root slack $S$, with about $2L\sqrt{S/n}$ children at level $n$. Prefix
  cuts of this family only bite where the root slack is already small.

## 3. What I added

1. **Converged witnesses.** The square-polynomial step is solved exactly on the primal side
   (non-negative least squares), then the dual polynomial is recovered by spectral factorisation.
2. **Exact resultant identity (new).**
   $|\mathrm{Res}(H_0,P^*)|=|P(1)|^{1-e}|P(-1)|^{1-\delta}n^2$ with
   $n=\prod_{i<j}(1-\alpha_i\alpha_j)\in\mathbb Z_{\ge1}$. Production and both proposals use the
   lower bound 1. In B1 the true value is at least $|Q(4)|$, in A0 at least $|Q(0)|$, in B0 at
   least $|Q(0)Q(4)|/4$. Proof in `DERIVATION.md` §4; exact test on 1,413 random Pisot units.
3. **Pair-reduced energy (new).** The conjugate pairs contribute exactly $X_0X_4/L^2$, which
   cancels the factors from the identity. This is worth 7–9 units in cases B0 and B1 at the root.
4. **Parity bonus.** In B1 and A0 the endpoint pole has mass numerator at least 2 when $Q(0)$ is
   even.
5. **Exact checker** (`certify.py`, standard library only) and a certificate format in which one
   witness covers a whole range of the last coefficient, open-ended ranges included.

## 4. Certified results

`python certify.py certs/root_t14.jsonl certs/level2_t14_L8.jsonl` re-checks the root and level-2
results of this section in about 20 s (488 certificates, 0 failures; `logs/`).

### Root: first-coefficient windows at t = 14

$A_1$ is the second coefficient of $H_0$; in `enum_q` terms $E_1=28L-A_1$. Each entry is the
union over the masks still alive; the full per-mask table is `results/root_t14.md`.

| L | A0 | A1 | B0 | B1 |
|---|---|---|---|---|
| 9 | **excluded** | **excluded** | **excluded** | **excluded** |
| 8 | 60…66 (7) | **excluded** | 52…60 (9) | 49…53 (5) |
| 7 | 48…58 (11) | 43…54 (12) | 41…52 (12) | 36…49 (14) |
| 6 | 38…49 (12) | 33…47 (15) | 32…44 (13) | 27…42 (16) |
| 5 | 29…41 (13) | 25…40 (16) | 24…35 (12) | 20…34 (15) |
| 4 | 22…32 (11) | 18…32 (15) | 18…27 (10) | 14…27 (14) |
| 3 | 15…23 (9) | 12…23 (12) | 12…19 (8) | 9…20 (12) |
| 2 | 9…13 (5) | 7…14 (8) | 7…12 (6) | 5…13 (9) |

Of 3,984 admissible values of $A_1$ over these 32 cells, 301 remain (7.6%). That baseline is
too generous: the worker already drops the upper end with an AM–GM floor on $E_1$, so its
initial queue holds 1,808 values, of which 301 remain (16.6%). 430 certificates; the least
negative proved bound is $-0.0003$.

Masks that die at the root for every $A_1$ (so the pattern can never occur):

| L | A0 alive | A1 alive | B0 alive | B1 alive |
|---|---|---|---|---|
| 8 | 0 | – | 0, 2 | 0 |
| 7 | 0, 1, 2 | 0, 2 | 0, 2 | 0, 4 |
| 6 | 0, 1, 2 | all | 0–3 | 0, 1, 2, 4, 5 |
| 5 | 0–3 | all | 0–4 | all |
| 4, 3 | 0, 1, 2, 3, 5 | all | all | all |
| 2 | 0, 1, 2, 3, 5 | all | 0–3 | all |

For example, in B1 at L = 7 and 8 these certificates say $Q(1)\ne0$ and $Q(2)\ne0$.

### Level 2 at L = 8

Every integer $A_2$ under each surviving $A_1$ is either certified dead or kept
(`certs/level2_t14_L8.jsonl`, 58 certificates with open-ended ranges).

| cell | surviving $A_1$ | surviving $(A_1,A_2)$ pairs |
|---|---|---|
| B1, mask 0 | 5 | 48 |
| A0, mask 0 | 7 | 100 |
| B0, mask 0 | 9 | 139 |
| B0, mask 2 | 8 | 106 |

### Leaf survivors with the identity (float, not a certificate)

`gen/leaf.py` evaluates the whole-polynomial AM–GM inequality on every survivor stored in
`muse-resume/pipeline/q_search_results.jsonl` at `origin/main`, once with resultant ≥ 1 and once
with the identity. It runs no searcher and no verifier.

| t | stored | pass with resultant ≥ 1 | pass with the identity |
|---|---|---|---|
| 9–11 | 5,086 | 3,209 | 385 |
| 12 | 55,550 | 55,550 | 10,564 |
| 13 (rows on main) | 140,320 | 140,320 | 56,712 |
| total | 200,956 | 199,079 | 67,661 |

The gain is in case B: for example B1, t = 13, L = 4 goes from 127,069 to 48,765, and B0/B1 at
L = 6, t = 12 go to zero. Case A1 gains nothing, because there the identity only says the
resultant is a perfect square. **It does not help the hard-survivor problem** in
`docs/SURVIVOR_BUDGETS.md`: all 110 hard survivors pass.

The same inequality on 786 real Pisot units of every mask rejects none (`gen/leafcheck.py`). 621 of
them have a numerator larger than 1, and the smallest slack among those is 0.45 (numerator 5).
The units with slack exactly 0 all have numerator 1, so they test the rest of the inequality
but not the new factor. The identity itself was tested in exact integers on 1,413 units.

### By-product: t = 15, 16, 17

The same root method, run only at the one or two values of L just below the existing caps
(`certs/root_t15_17.jsonl`, 211 certificates, all pass; tables in `results/root_t15_17.md`).
This is outside the t = 14 request and carries the same status.

| t | newly excluded at the root | first excluded L now → with these certificates |
|---|---|---|
| 15 | A0 and B0 at L = 10; A1 and B1 at L = 9 | B0 11 → 10, B1 10 → 9, A0 11 → 10, A1 10 → 9 |
| 16 | A0, A1, B1 at L = 10 | B1 11 → 10, A0 11 → 10, A1 11 → 10 (B0 stays 11) |
| 17 | A0 and B0 at L = 11; B1 at L = 10 | B0 12 → 11, B1 11 → 10, A0 12 → 11 |

That would remove 10 further tasks. Lower values of L were not tried at these half-degrees.

### What this is worth in practice (estimate, not a measurement)

No t = 14 run exists in the repository, so there is no t = 14 baseline to measure against.
The nearest evidence is production's finished t = 13 ledger at `origin/main`
(`muse-resume/pipeline/ledger/t13/` and the results file; 26 of the 28 cells, A1 and B0 at
L = 7 are not there). It records 1,265.5 hours of search time and $6.3\times10^{11}$ nodes.

| t = 13 cell | recorded hours | nodes | polynomials found |
|---|---|---|---|
| A0, L = 8 | 53.1 | $3.2\times10^{10}$ | 0 |
| A1, L = 8 (joint tree, also serves B0) | 356.5 | $1.7\times10^{11}$ | 3 |
| B1, L = 8 | 72.9 | $3.1\times10^{10}$ | 0 |
| all three | 482.6 (38.1%) | $2.3\times10^{11}$ (37.1%) | |

The same root method at t = 13 (`certs/root_t13_L7_8.jsonl`, 98 certificates, all pass)
excludes A0, A1 and B1 at L = 8 for every first coefficient and every mask. B0 at L = 8 keeps
one value ($A_1=55$, mask 0).

- **Certain part at t = 13:** A0 and B1 at L = 8, 126.0 hours, 10.0% of the recorded time.
- **Uncertain part:** the joint A1/B0 tree at L = 8 (356.5 hours) would be replaced by the
  standalone B0 tree on one value of $E_1$. That cost is not measured. With it at zero the
  total is 38.1%.
- **Transfer to t = 14:** there all four cases are excluded at L = 9, B0 included, so the
  joint tree at L = 9 goes with no remainder. If t = 14 spreads its cost over L as t = 13
  did, the removed cells are roughly a third of the t = 14 compute. The two missing t = 13
  cells would lower the 38.1% share somewhat.
- **A1 at L = 8, t = 14:** the L = 8 tree then runs as standalone B0, not as the joint tree.
  At t = 13 the standalone B0 tree cost about half the joint one (13.5 against 19.8 hours at
  L = 4, 36.2 against 85.5 at L = 5, 100.5 against 206.0 at L = 6).
- **Inside the 27 remaining cells:** the clamp cuts the queue from 1,391 first-coefficient
  values to 301. I expect little node saving from this. Production's subtasks are bimodal
  (`analysis/cube-pair/README.md`: under 10k nodes or over 30 s), the removed values are on
  the side its own bounds already kill, and the heavy subtasks recorded for B1, t = 13,
  L = 7 ($E_1=139,140$, so $A_1=42,43$) lie inside the certified window 38…45.

## 5. Why not 100%, and what would be needed

- **Root.** A local search over point configurations (14 angles, first moment fixed, $X_j\ge1$
  real, AM–GM with the identity) found configurations with value ≥ 0, so no witness of this
  family can exclude them: A0 L = 8 (+1.1); A0 L = 7 (+8.3); B1 L = 7 (+7.2); A0, A1, B0 at L = 6
  (+9.8…+15.6); A0, A1, B1 at L = 5 (+16.8…+21.5); and all four cases at L = 4 (+12.4…+27.3).
  For the other cells the search was inconclusive. This is evidence, not proof: the search is
  local and treats the $X_j$ as real.
- **Better kernels.** Optimising the majorant kernel by linear programming (float, uncertified)
  gains 0.1–1.7 at the L = 8 peaks and saturates: B1 at $A_1=51$ goes from +1.69 to +0.20 at degree
  94, B0 at $A_1=55$ from +7.21 to +5.53, A0 at $A_1=63$ from +5.50 to +5.43. Over the B1 window
  $A_1=49,\dots,53$ the LP values are −0.08, +0.16, +0.20, −0.01, −0.92. So a better kernel
  would cut the B1 window from five values to two, but closes no L = 8 cell at the root.
- **Depth.** With slack $S$ the number of surviving prefixes at level $n$ is about
  $V_{n-1}(SL^2)^{(n-1)/2}/\sqrt{n!}$, where $V_m$ is the volume of the unit ball. The formula
  matches the measured tree (6 and 23 nodes at levels 2 and 3 under B1, L = 8, $A_1=53$). For B1
  L = 8 ($S=1.7$) it gives of order $10^7$ complete candidates; with an LP kernel ($S=0.2$) about
  50. For $S\ge5$ it is hopeless without the
  information production uses at late levels.

So closing B1 at L = 8 looks feasible with certified LP kernels plus an exact leaf test. Closing
L ≤ 7 needs the tree.

## 6. History: what worked, what did not, and where this sits

Read from the docs at `origin/main` (92256a8).

| Earlier attempt | Outcome there | Relation to this work |
|---|---|---|
| ASTRA whole-branch L caps (`ASTRA_EXCL_L`, 48 rational witnesses, 78 of 263 tasks) | worked; listed as not reviewed | Same kind of object. Site charges, the mask split, the identity and exact coverage of $A_1$ move the t = 14 threshold from L ≥ 10 to L ≥ 9 (L ≥ 8 for A1). |
| ASTRA-early B1 endpoint dual (4.3–6.4× fewer nodes) | worked | The endpoint charge $\lambda_0$ here is the same idea, at all five sites. |
| MUSE $\Phi_3$ forced $Q(1)=0$ at depth 1 (B1) | worked | The mask tables above are the general form: which vanishing patterns survive, per $A_1$. |
| Fable v0.4 energy-LP, v0.5 tail penalty, v0.8 integer-lattice tail | worked (about 45×, 2–3×, −22…−39% nodes) | Proposal 2's tail coupling is the real-valued relaxation of v0.8. |
| Cube-pair cut (float, −37% nodes on windows) | experimental, uncertified | Same family at one site; `certify.py` is a possible route to certify it. |
| Fixed-factor (S-mode) branching in the tree | no node reduction, worse | Consistent: at L = 4…7 most masks stay alive with similar windows. The mask kills here cost no branching. |
| Mass-moment DFS below L = 7 | dead end | This is what `--tilt` needs. |
| Dual-basis clipping, bottom-up $Q(1+v)$, congruence filters on $Q$ | no gain | Consistent with the ellipsoid picture: early coefficients do not see the thin directions. |
| Naive $\lvert Q(1)\rvert=1$ gate | false (A11 δ1 L2 has $Q(1)=0$) | Consistent: mask 1 stays alive for A1 at small L. |

What worked before was a stronger inequality at a place where it bites. What failed was
branching on information the early coefficients do not determine. The identity is of the first
kind: it strengthens every bound in case B without branching.

## 7. What was not done

- No `enum_q` or `worker.py` run, so no measured node or time saving. The comparison with
  production in section 4 uses its stored t = 13 records and its queue formula only.
- No exact-integer version of the leaf test; `leaf.py` is float.
- No certificate for LP kernels, the tail coupling or the tilt.
- The majorant property of $K_M$ is taken from Cohn–Kumar and only sampled numerically.
- No human review.

## 8. Decisions for Drew

1. **Review.** `DERIVATION.md` §4 (identity) and §5 (pair-reduced energy) are the new mathematics.
2. **Caps (proof-path change, not applied).** If accepted, the certificates support
   `ASTRA_EXCL_L[(14,'B',0)] = 9`, `(14,'B',1) = 9`, `(14,'A',0) = 9`, `(14,'A',1) = 8`, which
   removes 5 tasks, and a depth-1 $E_1$ clamp from the table in section 4. The t = 15–17
   by-product would remove 10 more.
3. **Identity in production (proof-path change, not applied).** Use the exact numerator in the
   leaf AM–GM filter, and the pair-reduced form in the in-tree bound for cases B0 and B1.
4. **Test runs (not started).** Any measurement needs a test run that you choose.

## Files

| Path | Content |
|---|---|
| `DERIVATION.md` | the inequality, the identity with proof, what the checker computes, tests |
| `certify.py` | exact checker (standard library); `python certify.py FILE [FILE ...]` |
| `tables.py` | rebuilds the result tables from a certificate file via the checker |
| `certs/root_t14.jsonl` | 430 root certificates, all cells L = 2…9 |
| `certs/level2_t14_L8.jsonl` | 58 level-2 certificates for L = 8 |
| `certs/root_t15_17.jsonl` | by-product certificates for t = 15, 16, 17 |
| `certs/root_t13_L7_8.jsonl` | 98 root certificates for t = 13, L = 7 and 8 (comparison with production's records) |
| `results/` | per-mask tables and window files |
| `gen/` | witness search and all test scripts (need numpy and scipy; nothing here is trusted); see `gen/README.md` |
| `logs/` | outputs of the runs quoted above |
