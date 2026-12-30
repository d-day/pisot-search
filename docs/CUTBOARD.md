# Cutboard

Cutboard is the cut-status inventory: what is on, what is waiting, what failed.\\
It exists because finished cuts sat unused with nobody able to see them.\\
Cube-pair and the double tail penalty were that failure, fixed 2026-12-28.

## Statuses

Every cut carries one status and one next-action owner.\\
`active` means it prunes in production now.\\
`waiting-verify` means Drew decides whether to verify or turn it on.

`waiting-astra` means hand it back to Astra to finish or enable.\\
`proposed` and `shadow-evaluated` are pipeline stages, not proof.\\
`merged-off` means code exists and is switched off, sitting unused.

`failed` means a measured dead end; do not retry it unchanged.\\
A new proposal drops in as a data entry, with no code change.\\
Name, proposer, cells, status and shadow shrink are the entry fields.

## Short-text rule

Box text is capped so the board stays readable at a glance.\\
Names are at most `24` characters, rows at most `28`.\\
At most `3` rows and one note of at most `32` characters.

`analysis/sampler.py validate-boxes` enforces the caps loudly.\\
A box that breaks a cap fails validation; nothing is clipped in the UI.

## t=14 inventory

The question is whether the `t=14` row is ready to run whole.\\
It is not: `L=5-6` waits on prefix thinning, `L=7-8` on certificates.\\
`L=2-4` is ready to enumerate and `L>=9` is excluded or capped.

| Cut | Status | Next owner |
|---|---|---|
| Cube-pair | active, `B1`+`A1B0` (`v6`) | nobody |
| Double tail penalty | active, on Dec 28 | nobody |
| Endpoint-dual / first | active, reviewed | nobody |
| Mass-moment prune | active at `L>=7` | nobody |
| Root-bound caps | live, review requested | Astra |
| Root-coord certs | waiting-verify, closes `L=7-8` | Drew |
| Prefix exclusion L2 | shadow-evaluated, not in enum | Astra |
| Root-coord level 3 | waiting-astra, not started | Astra |
| Congruence lattice | waiting-astra, untested | Astra |
| ASTRA walk AWALK | waiting-verify, extend or kill | Drew |
| Soft Phi charges | proposed | Astra |
| Joint Q0-Q4 cap | proposed, cheap check | Astra |
| bb_walk C loop | merged-off, opt-in only | Drew |
| Pair congruences m3 | merged-off, cut `0/25` | nobody |
| Mass-moment `L<7` | failed, measured | nobody |

Cells affected and shrink evidence live in `docs/sampler_data.json`.\\
Shrink percentages say measured, sampled or illustrative in their row.\\
Grid heat and row progress stay illustrative until Sounding runs fill them.

## Pipeline for new cuts

A model proposes a cut for a cell or row, usually `t=15-17`.\\
Sampler shadow evaluation measures the shrink on sampled paths.\\
Verification is mathematical, plus known-survivor and witness checks.

Only then does a cut become `active`.\\
Failed proposals stay on the board as `failed`, with the reason.\\
Progress per row is orders of magnitude removed from the sampler baseline.

## Layout rule: the grid is anchored

The grid never moves and never changes geometry.\\
Panels collapse, modes switch and detail text changes around it.\\
Nothing above the grid may grow, shrink or appear.

The `t=14` verdict and row progress sit below the grid.\\
They live in a minimizable panel at the bottom of the page.\\
Minimizing is remembered on the page, per browser.

The strip above the grid is a fixed-height slot.\
Its height is exactly the current legend strip, `28px`.\
Any mode may put content there only if it fits that height.

Content that does not fit goes below the grid, minimizable.\
That budget is what keeps the grid still between pages.\
No mode gets a taller top, however good its reason.

## Rotation rule: settled cuts share one cell

Active cuts are settled, so they share a single rotating box.\
It cycles every `3` seconds, labelled `Active · i/N`.\
An explicit play/pause button controls it; hover also pauses.\
Dots and a thin progress bar show the position.

Failed cuts get the same trick in one `Failed · i/N` box.\
Each dead end shows why it closed, then rotates away.\
Neither rotating box puts a line on the chart by default.

Waiting, proposed and merged-off cuts keep permanent boxes.\
Those are the cuts that still need a decision from someone.\
Layout space goes to undecided things, not settled ones.
