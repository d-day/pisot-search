# Attachments for the Astra prompt (issue #185)

These are the scratch-folder files behind the draft prompt in issue #185. This branch is not for merging. Nothing here is in the proof path, and nothing here has been reviewed.

## What is here

| Path | What |
|---|---|
| `t14-cuts/` | First cut project (the baseline). `README.md`, `DERIVATION.md` (the inequality and the exact resultant identity), `certify.py` (exact checker, standard library only), certificates for t = 13 to 17, per-mask tables, witness search in `gen/`. |
| `t14-cuts2/` | Second cut project (root-coordinate certificates, level 2, exact leaf test). `README.md`, `DERIVATION2.md`, `certify2.py`, `recheck.py`, tables, the 27 witness points at t = 14, L = 6, the 937 real units, generators in `gen/`, and `PORT_BRIEF.md`. |
| `survivor-stats/` | The t ≤ 13 survivor study. `FABLE_ANALYSIS.md`, `README.md`, `C6_STEP3.md` (a dead end), the walk-kill profile summary, and `data/cells.csv` (cost per cell, t = 11 to 13). |

## What is not here

- **Certificate files from t14-cuts2:** about 5.8 GB of JSON lines. They sit in four archives on Drew's machine with sha256 sums, listed in `t14-cuts2/README.md` section 4.
- **A small sample to re-check:** the one cell t = 14, L = 8 (8 MB, 10,272 certificates) is not in this branch either.
- **The survivor dataset:** `survivors.csv.gz` (510,855 rows) and the hard-survivor files.
- **Node scripts and the Rust ports:** not copied.
- **Files that are already in the repository on `main`:** the search tree is `muse-resume/pipeline/enum_q.c`, the exact verifier is `analysis/astra/verify.py`, and the production cuts are in `docs/CUTS_AND_EXCLUSIONS.md` and `docs/FABLE_REVIEW.md`.

## How to re-check

```
python t14-cuts/certify.py t14-cuts/certs/root_t14.jsonl t14-cuts/certs/level2_t14_L8.jsonl
python t14-cuts2/certify2.py <certificate files and claims>
```

The first command takes about 20 s and passes 488 certificates. The second needs certificate files that are not in this branch.
