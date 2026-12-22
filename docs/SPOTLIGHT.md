# SPOTLIGHT mode

SPOTLIGHT is a research mode. It searches only the small part of $t = 17$ where a trace $-2$ Pisot polynomial is most likely, and uses at most one millionth of the work of the whole row. It proves nothing and its results never count toward the proof.

**Status: proposal, unreviewed.** The code is in place and off by default, and no SPOTLIGHT run has been made on $t = 17$. Every number below marked "estimate" is not measured.

## The idea

The proof search covers every cell and hopes to find nothing. SPOTLIGHT is the opposite: it looks only where finding something is most likely, and accepts that it skips almost everything.

"Most likely" needs a measure. SPOTLIGHT uses the **margin** of a candidate $Q$: the mass budget $F_0$ minus the AM-GM lower bound $LB$ that the pipeline already computes.

A Pisot polynomial needs its mass to fit under $F_0$. A $Q$ with a large margin has room for that, and a $Q$ with a small margin has almost none.

The three known negative-trace Pisot units all have a large margin. Almost none of the recorded near-misses do. A near-miss here is a survivor: a candidate that passes every filter and needs the final check.

| Polynomial | Cell | $F_0$ | $LB$ | Margin |
|---|---|---|---|---|
| $P_1$ (trace $-1$, degree 16) | A, $\delta = 1$, $t = 6$, $L = 1$ | 3 | 2.8286 | 0.171 |
| $P_2$ (trace $-2$, degree 38) | A, $\delta = 1$, $t = 17$, $L = 1$ | 5 | 4.6560 | 0.344 |
| the degree-17 trace $-1$ unit | B, $\delta = 1$, $t = 7$, $L = 2$ | 1.5 | 1.0913 | 0.409 |

Reproduce the table with `python3 analysis/spotlight.py margin --case A --delta 1` (arithmetic only).

## The two beams

### Beam 0: $L = 1$, exact

For $L = 1$ every root of $Q$ is real and lies in $(0, 4)$, so by Kronecker's theorem $Q$ is a product of the cyclotomic polynomials $h_m$ in $y$. The whole $L = 1$ space at $t = 17$ is therefore a finite list of 21,427 squarefree products.

`spotlight.py cyclotomic` lists it in exact integer arithmetic, with no searcher.

After the mass budget, the mod-2 rule and the pipeline's AM-GM filter, one candidate is left in all four cells: $Q = h_3 h_5 h_7 h_{11} h_{13}$ in case A, $\delta = 1$. That is $P_2$, at degree 38. No candidate is left at degree 37 or below.

| Cell at $t = 17$ | Degree | Mass budget positive | Left after the filters |
|---|---|---|---|
| A, $\delta = 0$ | 37 | 141 | 0 |
| A, $\delta = 1$ | 38 | 936 | 1 ($P_2$) |
| B, $\delta = 0$ | 36 | 936 | 0 |
| B, $\delta = 1$ | 37 | 3,377 | 0 |

The same command at $t = 6$, trace $-1$, returns $P_1$ and nothing else.

The candidate is saved in `analysis/spotlight_t17_L1.jsonl`. It goes to a checker run (`docs/TEST_RUNS.md`), which should answer FOUND with $P_2$. That run is the positive control for the rest of SPOTLIGHT.

### The margin beam: $L \ge 2$

Here the searcher runs as a test run with three research switches.

- `ENUM_Q_SPOT_MARGIN=σ`: every test against the mass budget uses $F_0 - \sigma$. Only $Q$ with a margin of at least $\sigma$ stay in the tree, and the final filter drops a candidate with less.
- `ENUM_Q_SPOT_LMAX=n`: a cell with $L > n$ is dark. Nothing in it is searched.
- `ENUM_Q_SPOT_NODES=N`: the run stops taking new pieces once it has used $N$ searcher nodes.

The rungs go from brightest to widest. Each margin sits just under the margin of a known unit, so that unit would be found at its rung.

| Rung | Margin | $L$ up to | Why |
|---|---|---|---|
| r1 | 0.40 | 2 | just under the degree-17 unit (0.409), which has $L = 2$ |
| r2 | 0.34 | 3 | just under $P_2$ (0.344) |
| r3 | 0.25 | 3 | between $P_2$ and $P_1$ |
| r4 | 0.17 | 4 | just under $P_1$ (0.171), the smallest of the three |
| r5 | 0.10 | 4 | the widest rung |

$L$ grows as the margin drops because the near-misses with a large margin all have small $L$. At $t = 13$ the share of near-misses with margin at least 0.15 is:

- 22.6% at $L = 2$ and 17.4% at $L = 3$;
- 5.2% at $L = 4$ and 0.64% at $L = 5$;
- none at $L = 7$ and $L = 8$, where the largest margin recorded is 0.036.

## The trim

All of $t = 17$ is about $3.5 \times 10^{15}$ searcher nodes. This is an estimate: nobody has run the row. It is the dashboard's own table ($35 \times 10^{12}$ at $t = 15$, about ten times more per step of $t$).

The ledger gives a second estimate. It records $6.3 \times 10^{11}$ nodes at $t = 13$, and the same rule from there gives $6.3 \times 10^{15}$. SPOTLIGHT uses the smaller figure, which makes the beam smaller.

One millionth of $3.5 \times 10^{15}$ is $3.5 \times 10^{9}$ nodes. That is the budget for all rungs together, a trim of 99.9999%. `python3 analysis/spotlight.py budget` prints it.

The budget is enforced, not hoped for. A rung is started with `ENUM_Q_SPOT_NODES` set to the budget, less what earlier rungs used, less a 10% reserve. When the count reaches that number the worker starts no new piece, and the run ends on the dashboard as "node budget".

Pieces that are already running finish, so a run can go a little over its number. A rung runs with `--sub-timeout 20`, which makes a piece stop itself after 10 seconds.

A 32-core cloud node was reporting about $9 \times 10^{6}$ nodes per second on $t = 12$ cells on 2026-12-22. At that rate 32 workers add at most $10^{8}$ nodes, about 3% of the budget, and the whole budget is about seven minutes of search. The rate at $t = 17$ is not measured.

`spotlight.py report` adds up what the runs really used and says plainly if the total is over budget.

## What the evidence says, and does not say

The margin separates the known units from the near-misses. The figures below are for the near-misses recorded at $t = 13$.

| Margin at least | Share of $t = 13$ near-misses |
|---|---|
| 0.10 | 9.0% |
| 0.17 | 1.6% |
| 0.20 | 0.76% |
| 0.30 | 0.07% |
| 0.34 | 0.024% |

The median near-miss has a margin of 0.027, and the largest is 0.471. Of the 508,464 near-misses in the whole ledger, 507,297 are ruled out and 1,163 are undecided. None was found to be a Pisot polynomial.

These points limit what a SPOTLIGHT result means.

- **Three polynomials set the rungs.** That is all the calibration there is at large degree. A fourth Pisot polynomial could have a margin below 0.10 and SPOTLIGHT would not see it.
- **Small degrees show the margin is no guarantee.** In an unreviewed side computation of 1,091 Pisot units of degree 7 and 8 with coefficients up to 2 in size, the margin ranged from 0 to 2. One in ten was below 0.24, and at $L = 4$ the median was 0.21. That script is not in the repository.
- **How many rungs fit in the budget is not known.** The margin's effect on the node count at $t = 17$ has not been measured. Rung r1 may use the whole budget without finishing.
- **$P_2$'s own cell is covered by beam 0 only.** Degree 38 and $L = 1$ are outside the cells the worker searches, so the margin beam covers degree 37 and below, $L \ge 2$.
- **A rung that finds nothing rules nothing out.** It says that no Pisot polynomial was found in the part it searched. Every cell still needs its full proof search.

## Kept out of the proof

SPOTLIGHT narrows the search on purpose, so its output is not a complete enumeration. Four things keep it away from proof work.

- All three switches are research switches (`q_search.RESEARCH_ENV`). The worker refuses to start proof work while one is set.
- A proof job cannot carry a searcher switch (`cluster/jobs.py`).
- Without the switches the searcher prints the same candidates, node counts and summary as before. `analysis/test_spotlight.py` checks this.
- A test run writes to its own folder and never to the results ledger.

The node budget counts the nodes of one machine. The worker refuses it on a run shared through a queue, so a rung is one test run on one node.

## Running it

Every step that runs the searcher or the verifier is a test run on the dashboard, chosen by Drew from a proposal (`AGENTS.md`). The commands below only print or do arithmetic.

```bash
python3 analysis/spotlight.py cyclotomic --t 17 --out analysis/spotlight_t17_L1.jsonl   # beam 0: the list for a checker run
python3 analysis/spotlight.py plan --cluster local-pc                     # the rungs, as test-run commands
python3 analysis/spotlight.py report ~/.pisot/data/speculative/spot-t17-r1   # nodes used, against the budget
python3 analysis/spotlight.py plan --used 1200000000                      # the next rung gets what is left
```

`plan` prints each rung as a `cluster/ops/test.sh` command and as a one-node job for `cluster/ops/job.py`. The order of work is:

1. The checker run on beam 0's candidate. It should answer FOUND with $P_2$.
2. A calibration run on a row the ledger already covers, to measure what the margin does to the node count.
3. Rung r1 at $t = 17$, then the next rung with what is left of the budget.

## What is not in this version

- **The $t = 14$ candidate cuts.** That tool scores slices of the $t = 14$ search and proposes rejections that are still awaiting review. SPOTLIGHT may use unreviewed cuts, since it proves nothing, so they could become a second lens. They are written for $t = 14$ only and would first need a $t = 17$ form.
- **A lens by case or by $E_1$.** The degree-17 unit is in case B, $\delta = 1$. One example is too little to prefer that cell.
- **Degree 38 at $L \ge 2$.** Reaching it needs the worker's cell list to change, which is a proof-path change.
