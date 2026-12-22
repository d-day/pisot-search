# Non-unit expansion plan (trace −2): covering |c0| ≥ 2 without redoing the unit search

Status: **plan / decision document, not implementation.** Written 2026-12-22 at
Drew's request. Fable decides between the options in §6; nothing here changes
the running search.

## 1. The question

For trace −1, the $D(1)=16$ result splits in two (README claim table):

- $d \le 15$: all negative traces, **units and non-units**, cleared by the
  draft proof in `docs/trace-minus-1-proof/`.
- Uniqueness of $P_1$ at $d=16$: a **unit certificate**
  (`certificates/trace1_d16_certificate.json`, 290 unconditional unit tasks).
  Non-units ($|c_0| \ge 2$) at $d=16$ are explicitly separate.

The trace −2 search now running is likewise **units only** ($|c_0|=1$).
Drew's question: what change, made now while the search is still running,
means that by the time we reach $P_2$ (degree 38) the *whole* space —
non-units included — is already covered, without redoing searches? His
suspect was extending to the $t=18$ row.

## 2. Short answer: $t=18$ does not cover non-units

No. The $t$ rows are not a degree dial that eventually reaches non-units;
they are a parametrization of the unit problem only.

- `degree_d(case, t, delta) = 2t + delta + (3 if case A else 2)`
  (`muse-resume/pipeline/q_search.py`). Case A is $c_0=+1$, case B is
  $c_0=-1$. Every cell in every row enumerates half-forms $Q$ for
  $D = P^* \mp P$ with $|c_0|=1$ baked into the ceiling, the energy budget
  $F_0$, and the reconstruction.
- $t=17$ already reaches the witness: **A17 δ1 L1 has
  $d = 2\cdot17+1+3 = 38$**, which is where $P_2$ lives. The unit search
  through $t=17$ is exactly "no unit below degree 38, $P_2$ at 38."
- $t=18$ would enumerate unit degrees 38–40. That buys unit *uniqueness at
  $d=38$* (and exclusion at 39–40), which may be worth having on its own —
  but it says nothing about any polynomial with $|c_0| \ge 2$, at any degree.
  A non-unit of degree 30 is not in the $t=18$ row, or any row.

So expanding now is not "extend the unit grid." It is **starting the
parallel non-unit branch** (§4) alongside the unit search, reusing the
fleet, queue, dashboard, and certificate machinery, so both finish together
instead of the non-unit branch starting from zero after the unit proof
closes. Nothing already computed is redone either way: unit results neither
help nor are invalidated by non-unit work — the two branches partition the
space by $|c_0|=1$ vs $|c_0|\ge2$, disjointly.

## 3. What the current unit search already covers

- Trace −2, units, `caps_mode=certified`: $t \le 11$ closed (254/254 tasks,
  5,086/5,086 survivors excluded) = all unit degrees $d \le 25$ plus A11δ1
  at $d=26$; $t=12$ cells recorded, 22 `BUDGET_EXCEEDED` undecided;
  $t=13$–$17$ in progress on the fleet (README table is the ledger of
  record; check `docs/certified_rows.json` for what is certificate-closed
  vs merely task-complete).
- $L=1$ (monic units) is settled separately and completely for $d \le 38$:
  uniquely $P_2$ (Astra Round 2 §3, `cyclo2.py`; README claim table).
- The remaining unit work is $L \ge 2$, $t=12$–$17$, peak band $L=4$–$7$.
- Analytic bound covering **all** Pisot numbers, units and non-units
  (Astra results §3): $d > k^2/(2\log(k+1))$, which for $k=2$, $d \le 37$
  gives **$\beta < 12$ and $|P(0)| \le 11$**. This is what makes the
  non-unit branch finite and small in $c_0$: only
  $c_0 \in \{\pm2,\dots,\pm11\}$ need searching at $d \le 37$ (and the
  negative side may prune further, §5).

What is *not* covered by anything running today: trace −2 non-units,
$18 \le d \le 37$ (degrees $\le 17$ are not the issue — the $d\le15$ proof
plus small-degree checks leave $d=16,17$ non-units as part of the same
branch; see §5 on where the branch should start), and non-unit uniqueness
at $d=38$ if that is wanted.

## 4. The non-unit branch: what has to be built

Non-units need a different $D$ and a different enumerator. From
`docs/CLAUDE_PRUNING_PROPOSALS.md` §1–2 (proved there, with random checks;
unrefereed):

- **Sign choice.** Enumerate the half-form of $D = P^* - \operatorname{sign}(c_0)\,P$,
  leading coefficient $|c_0|-1$ (vs $|c_0|+1$ for the sign `branch_b.py`
  currently assumes). Corrected estimate: this is **not** a large speedup —
  the off-circle root range grows by the same factor, candidate-count ratio
  between signs modelled at 0.5–2.3 at $t=17$. What the sign choice does
  buy: a fixed mass identity $W + 2a = -(m+1)/(m-1)$ ($m=|c_0|$, pair mass
  $a<0$), pair location $x<-1$ (proved in two of four sign/parity cases,
  600/600 numerically in all), and for $|c_0|=2$ a **monic** $D$.
- **The enumerator gap.** Either sign needs half-forms with **one root
  below 0** (the reciprocal pair $x, 1/x$, $x<-1$, maps to
  $y_0 = x + 1/x + 2 < 0$) and the rest in $(0,4)$. `enum_q` enumerates
  roots in $(0,4)$ only; it does not have this mode. This is the main
  build: an `enum_q`-style tree for one-root-below-0 half-forms with the
  charged-energy prune adapted to the negative pair mass. The unit
  search's pruning stack (CK bank, tail penalty, integer-lattice tail)
  is the template, not a drop-in.
- **$|c_0|=2$ structure.** $D$ monic $\Rightarrow$ $D$ = cyclotomic factors
  × one Salem factor (or reciprocal quadratic), every Taylor coefficient
  of $P^*/D$ integral, component masses integral. But the Salem factor
  ranges to $|x| \approx 2\beta < 24$; raw monic half-form domain is
  Monte-Carlo-estimated at $\sim 10^{24}$ at half-degree 17 before mass
  pruning. It is **not** a cheap sieve; it needs the same energy pruning
  as the unit search. Suggested build (proposals §2): enumerate the Salem
  trace polynomial $R(y)$ (monic, one root $<0$, rest in $(0,4)$), run the
  cyclotomic-subset sieve (`cyclo2.py`) per $R$, survivors to Stage 1.

## 5. Task quantification: what `branch_b.py` already says

`muse-resume/pipeline/branch_b.py` is a pilot task generator, not a search.
What it encodes today:

- **Windows:** $c_1$ windows at $d=37$ for $c_0 \in \{2,\dots,11\} \cup
  \{-2,\dots,-9\}$ (18 values; $c_0=-10,-11$ already dropped by a claimed
  kill). Widths 5–33 per $c_0$; total **387 $(c_0,c_1)$ pairs at $d=37$**.
- **Task count:** reusing those windows for every $18 \le d \le 37$ gives
  **7,740 conditional tasks** (5,220 `Q_S` for $c_0\ge2$, 2,520 `Q_T` for
  $c_0\le-2$). For scale, the whole unit grid $t\le11$ was 254 tasks and
  $t=12$–$17$ is ~180 cells — but task *count* is not cost; each non-unit
  task is an enumeration tree whose size is currently unmeasured (§7).
- **Parity:** both parities of $d$ occur for every $c_0$; the half-degree
  is $m = \lfloor d/2 \rfloor$ ($c_0\ge2$) or $\lfloor (d-1)/2 \rfloor$
  ($c_0\le-2$) in the pilot's parametrization, i.e. up to $m=18$ at
  $d=37$ — one half-degree *beyond* the unit peak, which is where node
  counts grow 10–14× per step on the unit side. Expect the top degrees
  ($d=34$–$37$) to dominate cost, as they do for units.
- **Proved vs unverified in the pilot** (its own header): proved —
  $c_1$ one-sided bounds ($c_0\le-2 \Rightarrow c_1 \le -|c_0|(|c_0|+2)$;
  $c_0\ge2 \Rightarrow c_1 \ge c_0(c_0+2)$), $Q_S/Q_T$ algebra, $Q_S$ root
  location. **Unverified** — the $\beta$ ceiling / $|c_0|\le11$ as used
  there, the $c_0\le-10$ kill, $c_1$ far endpoints (Smyth LP, no
  certificate), $Q_T$ root location for even $d$ (the proposals doc §1
  now settles the pair-location part; the windows still need redoing).
  Windows are claimed only at $d=37$ and reused as conditional outer
  windows below that.
- **Sign mismatch:** the pilot's windows are written for the
  $|c_0|+1$ sign. Adopting $D = P^* - \operatorname{sign}(c_0)P$ means
  redoing the $c_1$ windows and $\beta$ ceiling for the new $D$
  (proposals §6.2) — they were flagged unverified anyway, so this is
  redoing unproved work, not discarding proved work.

Also open: where the branch starts. $d \le 15$ is covered for all traces;
$d=16,17$ trace −2 non-units are cheap by analogy with unit $t\le8$
(0 survivors) but are not, to this doc's knowledge, explicitly closed.
The branch should start at $d=16$ (or prove $16,17$ analytically) so the
partition has no seam. And if uniqueness at $d=38$ is a goal, non-units at
$d=38$ join the branch (with $|c_0|$ bound recomputed at $d=38$) — that
plus unit $t=18$ is the full uniqueness statement; neither half alone is.

## 6. Options for Fable to decide

| Option | What happens | Cost / risk |
| :--- | :--- | :--- |
| **A. Parallel branch now** | Build one-root-below-0 enumerator + redo windows for chosen sign; run non-units $d\le37$ on spare fleet capacity alongside unit $t=13$–$17$; same queue/dashboard/certificates, new task kind | Enumerator build is the critical path; unknown node counts until measured (§7). Finishes with the unit proof; no redo. Competes for fleet budget caps (per-service) with the unit peak |
| **B. After unit proof closes** | Finish units first, then build and run non-units | Zero interference with the running proof; but $D(2)=38$ stays open-ended after the unit certificate lands, and the enumerator build starts cold. Total wall time is unit + non-unit serially |
| **C. Analytic exclusion** | Try to prove non-units impossible at $d\le37$ (mass identity, $|c_0|=2$ integrality, Blaschke/resultant bounds) instead of enumerating | Proposals §5.5: global analytic bounds currently reach $d\gtrsim11$ at $\beta=3$ — far from 38. No known route closes this; high risk of spending the time and still needing A/B |
| **D. Speculative-mode scout first** | Run the non-unit enumerator prototype in speculative mode on small $d$ / sampled top-$d$ tasks to measure node counts before committing proof fleet | Cheap measurement, de-risks A's unknown cost; results prove nothing until rerun in proof mode with certified windows. Fits the existing two-mode design |

Recommendation embedded for Fable to overturn: **D then A** — measure first
(both signs, per proposals §6.1), then run parallel. C as a background
attempt only, never as the plan of record.

## 7. Cost unknowns (what nobody has measured)

- Node counts for one-root-below-0 enumeration at any $(d, c_0, c_1)$ —
  the enumerator does not exist, so there are no measured trees. All size
  figures above are Monte Carlo on the raw domain or analogy with units.
- Whether the charged-energy prune adapted to negative pair mass prunes
  as hard as the unit version; the mass identity gives a fixed budget,
  which is encouraging but untested in-tree.
- Survivor volume into Stage 1, and whether the exact verifier / LLL
  fallback handles non-unit survivors unchanged (reconstruction of $P$
  from $D$ differs; Stage 1 inputs need checking).
- Sign choice effect in practice (modelled 0.5–2.3×; measure both).
- Fleet budget interaction: per-service caps mean non-unit work either
  waits for unit cells or slows them; sizing needs the D-option numbers.

## 8. Piggyback vs redo

**Piggybacks for free / cheap:** fleet, S3 queue, claims/leases, dashboard
(new row kind), shadow ledger, certificate bundling, Stage 1 verifier
(subject to §7 check), speculative-mode quarantine for scouting,
trace −3 piggyback logic by analogy (subset argument does not transfer
automatically — non-unit ceilings differ; Fable to check).

**Must be built/redone:** one-root-below-0 enumerator mode; $c_1$ windows
and $\beta$ ceiling for the chosen sign, with certificates (not Smyth-LP
assertions); $c_0\le-10$ kill proof or reinstatement; dashboard heatmap
semantics for non-unit rows (do not silently reuse unit $t$ rows);
certificate schema extension so a non-unit cell's exclusion is replayable.

**Not redone:** any unit cell, $L=1$ uniqueness, $d\le15$ proof. The
partition by $|c_0|$ means the branches are independent; starting
non-units late wastes wall time, starting them now wastes nothing except
fleet contention.

## 9. Verification requirements before non-unit results count as proof

1. Windows and $|c_0|$ bound proved with replayable certificates
   (the analytic $\beta<12$, $|c_0|\le11$ bound is already a proof draft;
   the $c_1$ far endpoints and $c_0\le-10$ kill are not).
2. Enumerator parity: RAW vs pruned enumeration agreement on small
   $(d,c_0)$ where brute force over $P$ coefficients is feasible;
   known non-unit Pisot polynomials (random constructions from proposals
   §1 tests) recovered, none missed.
3. Pair-location proof completed for all four sign/parity cases, or the
   enumerator accepts both root configurations (proposals §1 notes
   completeness is preserved either way if the domain allows all-roots-on-
   circle as the degenerate case — verify this in the implementation).
4. Survivor exclusion replayable by the independent checker, same
   standard as unit certificates; `BUDGET_EXCEEDED` undecideds tracked,
   not silently dropped.
5. Dashboard/labels honest about scope: a "certified" row must say
   units, non-units, or both — the trace −1 $d=16$ unit-only certificate
   is the cautionary example.

## 10. Questions for Fable

1. Option A, B, C, or D→A? If A, what fleet share vs unit $t=13$–$17$?
2. Sign choice: measure both, or commit to $D=P^*-\operatorname{sign}(c_0)P$
   for the mass identity / monic $|c_0|=2$?
3. Is $d=38$ non-unit uniqueness in scope, or is $D(2)=38$ (minimality)
   the only target? (Determines branch top degree and whether unit $t=18$
   is also wanted.)
4. Can the $c_1$ windows be certified cheaply, or is a window-free
   parametrization (root-sum / ceiling style, like units) better?
5. Any analytic cut that kills a whole $c_0$ value (especially
   $|c_0|=2$, the monic/Salem case) before enumeration?
6. Does the trace −3 piggyback subset argument extend to non-units, so
   this branch also covers trace −3 non-units at $d\le37$ for free?

## References

- `README.md` claim table and scope notes (unit-only certificate at
  trace −1 $d=16$; non-units a separate branch; $\beta<12$, $|P(0)|\le11$).
- `docs/CLAUDE_PRUNING_PROPOSALS.md` §1–2, §5.5, §6 (sign choice, pair
  mass identity, $|c_0|=2$ Salem structure, analytic-bound dead end,
  measure-both-signs recommendation).
- `docs/ASTRA_ROUND2_BRIEF.md` (non-unit counterexample hunt framing).
- `muse-resume/pipeline/branch_b.py` (pilot windows/tasks; proved vs
  unverified split in its header).
- `muse-resume/pipeline/q_search.py` `degree_d` (unit parametrization;
  A17δ1L1 $\Rightarrow d=38$ witness cell).
