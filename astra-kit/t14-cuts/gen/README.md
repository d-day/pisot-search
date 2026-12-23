# Generator and test scripts

Nothing in this folder is trusted. Certificates are accepted only if `../certify.py` passes them.

The scripts need numpy and scipy. Each takes as first argument a folder to put on `sys.path`
(use `.` if numpy and scipy are already importable).

| Script | Purpose |
|---|---|
| `pb.py` | float implementation of the bound (variants `old`, `circ`, `disc`) |
| `pbd.py` | same bound with the square-polynomial step solved on the primal side (NNLS); optimiser over (τ, λ) |
| `mkcert.py` | dual polynomial by spectral factorisation, rational rounding, certificate record |
| `drive.py` | root level: `python drive.py LIB out_prefix Ls [masks] [cases] [t]` |
| `retry.py` | multi-start second pass on kept root points |
| `tree.py` | levels below the root: `python tree.py LIB out_prefix alive.jsonl depth budget [Ls] [cases] [masks]` |
| `klp.py`, `k1.py` | LP-optimised kernels (float, exploratory, not certified) |
| `p1.py`, `p1batch.py` | search for point configurations that satisfy every inequality (primal side) |
| `leaf.py`, `leaf2.py` | leaf inequality with and without the identity on stored survivors (float) |
| `leafcheck.py` | the same leaf inequality on real Pisot units |
| `ident_check.py`, `ident_tools.py` | exact test of masses, F and the resultant identity on random Pisot units |
| `v0.py`, `v1.py`, `v2.py` | real Pisot units by mask; search for a witness that would exclude one |
| `c1.py` | `certify.py` against `pb.py` |
| `tailcheck.py` | the handoff's tail relation against moments from the roots (needs the handoff's `t14.py` saved as `t14_orig.py`) |
| `x1.py`, `x5.py`, `x6.py`, `x7.py`, `x8.py`, `x11.py`, `m1.py`, `explore.py` | earlier checks quoted in `../DERIVATION.md` |

`leaf.py` and `leaf2.py` read `muse-resume/pipeline/q_search_results.jsonl` and
`analysis/survivor_budgets/hard_survivors_2026-12-22.jsonl` as they are on `origin/main`. They run
no searcher and no verifier.
