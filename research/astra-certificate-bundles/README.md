# ASTRA research and certificate bundles

This directory stores the requested historical research archives and replay inputs directly in Git. Larger archives are split into numbered parts because the upload interface limits request size.

Run `python restore.py` to reconstruct and verify every archive in `restored/`, or pass an output directory. Python 3 and a full checkout are required. The manifest records the original byte lengths and SHA-256 digests. A partial checkout, a failed checksum, an exception, an exhausted cap or timeout does not establish an exclusion.

| Archive | Contents |
| --- | --- |
| T19-empty.zip | Standalone proof and checker for the supplied t=19 B1 L=2 Q completion |
| ASTRA-production.zip | Whole-case patterns, earlier cuts, proof stream, sample data and t=19 witness |
| ASTRA-batch1.zip | Production sample, recorded exclusion sets, independent checkers and benchmarks for the Opus handoff |
| ASTRA-t17-interval.zip | Earlier t=17 interval certificates |
| ASTRA-t17-higher.zip | Earlier t=17 higher-tree certificates |
| ASTRA-t17-refined.zip | Earlier refined t=17 certificates |
| ASTRA-projection.zip | Quadratic projection certificates |
| ASTRA-A2.zip | A2 cyclotomic certificates |
| Trace-2-factors.zip | Factor-pattern certificates |
| Trace-2-457.zip | [4][5][7] certificates |

Extract each archive in its own scratch directory and follow its README. For the standalone witness run `python simplex.py` inside T19-empty.zip; it verifies the supplied Q only. For the batch run `python verify_all.py` inside ASTRA-batch1.zip. Allow for substantial replay time.

## Important correction

The earlier ASTRA-production.zip contains an older independent.py whose terminal reflection omitted the final L in its endpoint calculation. The corrected checker is included in ASTRA-batch1.zip. The previous certificate stream was replayed with that correction. Use the corrected file when reviewing the earlier stream, and independently evaluate the premises before production use. These historical artifacts are provided for review, not deployed proof-path code.

The user asked to set Pacman aside. This collection does not add the separate Pacman bundle. Earlier proof artifacts may include background on it.

PR #66 contains the C implementation handoff. This PR supplies its full archive and the remaining certificate bundles directly on GitHub.
