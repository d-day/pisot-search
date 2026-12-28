# Tree sampler

The sampler estimates how big a search cell is without enumerating it.\\
It walks random root-to-leaf paths under the trusted cuts.\\
Leaf verification is skipped, so survivors are priced separately.

## How it works

At each node the sampler counts the children that survive the cuts.\\
It picks one child at random and records the branching factor.\\
The product of branching factors to depth `d` estimates nodes at depth `d`.

Repeating paths gives a distribution, not one number.\\
`analysis/sampler.py` reports the mean, standard error and 95% range.\\
It also reports width by depth and the solution-leaf estimate.

## Running it

The sampler is off by default and needs a fixed `E1` slice:

```sh
ENUM_Q_MODE=B1 ENUM_Q_SAMPLE_PATHS=2000 ENUM_Q_SAMPLE_SEED=7 \
  ./enum_q 8 4 13 1 46 46 1 0 1 0 | python3 analysis/sampler.py aggregate
```

Sum the per-slice estimates to price a whole cell.\\
The seed makes a run exactly reproducible.\\
Sampling does not combine with S-mode, node caps or resume cursors.

## Validation

Cell `B1 t=8 L=4 E1=46` enumerates to exactly `11,015` nodes.\\
With `2,000` paths at seed `7` the sampler estimated `10,925 ± 570`.\\
Width by depth matched the exact widths at every level.

Normal enumeration output is unchanged when the sampler is off.\\
The exact run above still reports `nodes_total=11015`.

## What it cannot show

Sampling measures tree size, never cut safety.\\
A cut that prunes a real solution can look like a triumph here.\\
Safety still needs mathematics and known-survivor checks.

## Shadow cuts

`ENUM_Q_SHADOW=cube-pair,endpoint-dual` evaluates a cut without pruning.\\
The shadowed cut runs count-only, so the sampled tree excludes it.\\
The path continues into subtrees the cut would have pruned.

`analysis/sampler.py aggregate --shadow endpoint-dual` reports nodes saved.\\
It also reports evaluation cost per call and leave-one-out attribution.\\
Overlap between cuts is reported, not double counted.

On the validation slice, endpoint-dual shadow saved `36.8%` of nodes.\\
The implied with-cut size was `10,985`, against exact `11,015`.\\
Evaluation cost measured `66 ns` per call on that slice.

A shadow result is evidence about size only.\\
Before trusting a cut, check it prunes no known survivor.\\
Check the degree-38 witness path survives node by node too.
