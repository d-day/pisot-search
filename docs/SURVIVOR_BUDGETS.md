# Survivor certification budgets: data and open problem

*Data gathered 2026-12-22 on aws-east2 from the S3 done records, the committed
ledger, every recheck attempt in `recert_results.jsonl`, and a probe of
Astra's exact check.\
Raw data: `analysis/survivor_budgets/`.*

Every AM-GM survivor must be settled (EMPTY or FOUND) before its row can be
certified (`cluster/certify_rows.py`).\
Settling happens in up to three steps:

1. **Inline**, inside the search: `pisot_solver.certify_Q_simplex` with a node
   budget (was 50k).\
   Astra's exact residue-moment check runs first (capped at
   2,000 prefixes), then exact LLL branch-and-bound.
2. **Recheck** (`recertify.py`): the same call with a larger budget (was 2M,
   then 20M).
3. Anything still undecided blocks its row.

## 1. What budget each survivor needed (t = 9..13)

This counts how much effort it took to settle each candidate.

| Settled by | t=9 | t=10 | t=11 | t=12 | t=13 | Total |
|---|---|---|---|---|---|---|
| Inline (≤50k) | 29 | 220 | 4,832 | 51,449 | 414,332 | 470,862 (99.76%) |
| Recheck at 2M | – | – | 5 | 17 | 1,035 | 1,057 |
| Recheck at 20M | – | – | – | 2 | 3 | 5 |
| **Undecided after 20M** | – | – | – | **3** | **20** | **23** |
| Waiting for the 20M pass | – | – | – | – | 82 | 82 |

No survivor has been FOUND.

Nodes the successful rechecks actually used:

| Nodes used | Survivors | Median s | p90 s | Max s |
|---|---|---|---|---|
| < 50k | 5 | 0.1 | 1.1 | 1.1 |
| 50k–200k | 809 | 6.1 | 6.8 | 84 |
| 200k–1M | 219 | 7.1 | 9.0 | 12 |
| 1M–2M | 24 | 13 | 16 | 21 |
| 2M–20M | 5 | 99 | 128 | 128 |

* 97% of survivors the inline check missed settle under 1M nodes, and time is
  dominated by a ~6 s fixed cost, not node count.
* At 20M, 5 of 28 attempts settled (18%), ~3 min each.\
  More budget mostly
  buys a slower failure.

Where the hard ones are (survivors that needed a recheck):

| Cell | ≤2M | ≤20M | Undecided >20M | Waiting |
|---|---|---|---|---|
| **A12 δ1 L2** | – | – | **3** | – |
| A12 δ1 L3 | 1 | 2 | – | – |
| **A13 δ1 L2** | – | – | **19** | – |
| A13 δ1 L3 | – | 1 | 1 | 67 |
| A13 δ1 L4 | 15 | – | – | 11 |
| A13 δ1 L5 | 5 | 2 | – | – |
| B13 δ1 L2–L5 | 1,015 | – | – | 4 |
| A11, B11, B12 | 21 | – | – | – |

Case A, δ = 1, small L is where LLL fails.\
Every A δ1 L2 survivor failed at 20M.

## 2. Probe of Astra's exact check (`astra_probe.py`)

This tries a second checking method on a sample of hard candidates.

121 of 147 probed survivors, caps 2k → 20k → 200k prefixes:

| Group | n | Settled by exact | Finished under the 2k cap | Hit the 2k cap | Unresolved (median/max) | Prefixes (median/max) |
|---|---|---|---|---|---|---|
| Control: LLL settled ≤2M (case B, A11) | 11 | **11** | 1 | 10 | 0 / 0 | 5,049 / 22,193 |
| LLL settled at 20M (case A) | 5 | 0 | 5 | 0 | 1 / 6 | 31 / 63 |
| Waiting for 20M (mostly A13 δ1 L3) | 82 | 4 | 67 | 15 | 5 / 736 | 186 / 86,634 |
| **Undecided after 20M (A δ1 L2)** | 23 | **0** | 19 | 4 | 8 / 4,175 | 156 / 9,589 |

Two regimes:

* **Case B: the cap is the only obstacle.**\
  Every control survivor hit the
  2,000-prefix cap and then settled exactly at 20,000 (one at 200,000), in
  seconds to about a minute.
* **Case A δ1, small L: the cap is irrelevant.**\
  The exact check usually
  finishes on its own, with 1 to 4,000+ prefixes its necessary conditions
  cannot rule out.\
  LLL then restarts on the whole simplex and runs out of budget.

## 3. Changes in this PR

These changes give each candidate more effort before it is set aside.

* `q_search.INLINE_LLL_NODES`, default **1M** (env `PISOT_INLINE_LLL_NODES`),
  replacing the hard-coded 50k in both inline call sites.\
  A failure costs
  ~10–15 s inside a 110 s search piece; across t=13 that is a few core-hours.
* Inline survivors now record `lll_method`, `lll_nodes` and `lll_sec`, so
  future tuning uses all survivors, not only the ~0.25% that reach a recheck.\
  A survivor checked with another walk than the reference also has `astra_walk` ([ASTRA_WALK_FAST.md](ASTRA_WALK_FAST.md)).
* `recertify.py` default budgets: **one pass at 20M** (was 2M then 20M).\
  A
  budget is a ceiling, so easy survivors still stop early; the 2M step only
  wasted an attempt on the hard ones.

None of this changes what counts as settled: EMPTY at any budget is EMPTY,
and certification still requires every survivor settled.

## 4. Requested of Fable

The ladder cannot certify t=12 or t=13 as it stands: 3 survivors in A12 δ1 L2
block t=12, and A13 δ1 L2/L3 hold most of t=13's undecided survivors.\
Fable,
please:

1. **Settle the hard survivors.**\
   `analysis/survivor_budgets/hard_survivors_2026-12-22.jsonl`
   lists all 110 (status `open: >20M`, `pending 20M pass`, `recheck ≤20M`).\
   The 3 in A12 δ1 L2 come first: they alone block certifying t=12.
2. **Hand Astra's unresolved prefixes to LLL** instead of restarting LLL on the
   whole simplex, or find a stronger exact condition for case A δ1 at small L.\
   The probe shows the exact check already narrows these to a few to a few
   thousand prefixes.
3. **Use the case B finding:** decide whether the inline Astra cap should rise
   from 2,000 (for example to 20,000) or adapt to the case, and what that costs
   in the search's hot path.
4. **Review the budget changes in this PR** against search throughput,
   especially the 1M inline budget.

Requirements for any new method:

* **Sound:** it may only return EMPTY when no Pisot polynomial is in the simplex.\
  Explain why in the PR, and cross-check it against LLL on every survivor LLL has
  settled (at least the 1,062 in `analysis/survivor_budgets/recert_results_2026-12-22.jsonl` and the 11 probe controls),
  with zero disagreements.
* It reports a distinct `method` name, so recheck records show how each survivor
  was settled.
* It plugs into `pisot_solver.certify_Q_simplex` or `recertify.py`, so its results
  flow into `recert_results.jsonl` and `cluster/certify_rows.py` unchanged.

## 5. Answer (2026-12-22): test Astra's leftover candidates directly

*Measured on a laptop (8 threads, WSL), which is slower than the nodes.\
Results:
`analysis/survivor_budgets/candidates_*.jsonl`.\
Tool: `candidates_crosscheck.py`.*

**All 110 hard survivors are EMPTY by the new method, including the 3 in
A12 δ1 L2 and the 23 that LLL left undecided at 20M.\
None is FOUND.**\
These
answers are not in the ledger yet: `recertify.py` has to be run where the
ledger lives (see "To do").

### The idea

When Astra's walk runs to full depth, each "unresolved prefix" is not a region
of the simplex.\
It is one complete polynomial P: `verify.check` already builds
it, to test `resultant(P, P*)`.\
The old code threw that list away and restarted
LLL on the whole simplex.\
The new code tests each P directly.

### Why it is sound

This argues that the new method cannot wrongly rule a candidate out.

* It adds no mathematical premise.\
  `astra_exact` already returns EMPTY when the
  finished walk leaves no polynomial, which relies on the walk being complete:
  every Pisot polynomial in the simplex passes its necessary conditions.\
  The
  new method relies on exactly that, and then examines the polynomials left.\
  (Premise `A.2` of `docs/FABLE_REVIEW.md`: no gap found, second reviewer wanted.)
* Each P left has no root on the unit circle, because Astra keeps it only when
  `resultant(P, P*) ≠ 0`.\
  So P is Pisot exactly when it has one root outside
  the circle.
* The roots outside are counted exactly, in integer arithmetic, by the
  Schur–Cohn recursion (`verify.outside`, applied to (2z+1)·P to break the tie
  every unit polynomial has).\
  A count other than 1 rules P out.
* A count of 1, or a tie the recursion cannot break, goes to the same 60-digit
  root test the LLL leaf uses.\
  If the two tests disagree, or a root is within
  10⁻⁹ of the circle, the method gives no answer and LLL runs as before.
* A walk stopped by its cap gives no answer either.

### Results

All the hard candidates were settled.

| Set | n | Result |
|---|---|---|
| Hard survivors (section 4) | 110 | **110 EMPTY.**<br>Median 1 s, slowest 211 s, 32 core-minutes in all. 17,192 polynomials tested |
| of which LLL undecided at 20M | 23 | 23 EMPTY |
| Case A survivors LLL had settled | 27 | 27 agree (26 through leftover polynomials, 1 with none left) |
| Case B survivors LLL had settled | 1,035 | 57 answered (4 at the 2,000 cap, 53 at 200,000), all agree.<br>The rest hit the cap, so LLL decides them as before |
| Disagreements with LLL | | **0** of 1,167 survivors run |

Limits of this evidence:

* Only **26** LLL-settled survivors exercise the new step, because LLL settles
  few case A δ1 survivors.\
  The 200,000-cap run over case B was stopped after 53
  (it needs hours on a laptop).
* The exact root count agreed with the 60-digit root test on all 662
  polynomials compared, every one of them not Pisot.\
  The positive case is the
  solver self-test: the known degree-16 Pisot polynomial is now FOUND through
  this method.

### Caps (question 3)

Do not raise the inline cap for case B. Astra's walk is slow there and LLL is
fast: the 1,031 case B survivors that hit the 2,000 cap spent a median 12 s in
the walk on this laptop, and most t=12–13 walks that finish need 15 to 260 s.\
LLL settled those survivors in a median 6 s on a node.\
Case A is the reverse:
every case A walk finished within 9,589 prefixes.

* **Search (inline):** unchanged at 2,000 for both cases (`PISOT_ASTRA_CAP`).\
  Case A survivors whose walk finishes now settle there, with no LLL.
* **Recheck:** 20,000 for case A and 2,000 for case B before LLL.\
  If LLL runs
  out, the walk is repeated up to 200,000 (`--astra-late-cap`).

### Inline budget (question 4)

The 1M inline LLL budget was not measured again.\
It now matters less: the case
A δ1 survivors that used to burn the whole budget and fail mostly settle in
the walk first.\
Whether 1M is still right for case B needs node data.

### Changes

* `analysis/astra/verify.py`: `check(..., info=)` reports the leftover
  polynomials and whether the walk finished.\
  No change to what it computes.
* `pisot_solver.py`: method `astra_candidates`; `astra_cap` and
  `astra_late_cap` arguments.
* `recertify.py`: the caps above.\
  Records carry `solver: 2`, and attempts made
  by an older solver no longer count as tried, so the survivors that failed at
  20M are picked up again on the next run.

### To do

This is what was still left to do when this was written.

1. Run `recertify.py` against the live ledger, so the answers reach
   `recert_results.jsonl` and `cluster/certify_rows.py`.\
   Nodes pick the new
   solver up when their service restarts.
2. Review of Astra's walk (PR #74 item A.2) now carries more weight: t=12 and
   t=13 would be certified through it.
3. Finish the 200,000-cap comparison on case B on a node.
4. Measure how often the inline case B walk is wasted (hits the cap, then LLL
   settles it), on all survivors and not only the rechecked ones.
