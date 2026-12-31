# A.6 track 1 — exact Toeplitz re-check: progress

- 2026-12-31: Read `docs/reviews/A6_astra_review.md` (finding 1, repair section) and `vb_levinson` in `muse-resume/pipeline/enum_q.c`.
- 2026-12-31: Chose the approach: a float rejection is a proposal; it prunes only when an integer vector `v` gives `v^T (L^n T_n) v < 0` in exact integer arithmetic. Otherwise the node is kept.
- 2026-12-31: Added `ENUM_Q_TZ_EXACT` (off by default), `tz_exact_infeasible`, checked power sums and the `tz_exact_*` counters to `enum_q.c`.
- 2026-12-31: Built in WSL (`gcc 15.2`, `-O2 -Wall -Wextra`, no warnings). Switch off equals the previous commit byte for byte on 5 small cells. Switch on: 222,593 proposals, all confirmed, same output.
- 2026-12-31: A first trial used cells that were too large for the laptop; stopped it and used the small cells of the existing tests.
- 2026-12-31: Wrote `analysis/test_tz_exact.py` (8 tests, about 9.5 s). Lowered the test builds to `-O1`/`-O0` because `-O2` alone compiles for about 9.5 s.
- 2026-12-31: Added `ENUM_Q_TZ_EXACT` to `RESEARCH_ENV` and the counter pattern in `q_search.py`, so proof work refuses the switch and test runs keep the counters.
- 2026-12-31: Five hand-made broken copies of the exact check all fail the test file.
- 2026-12-31: Timing on `B0 9 4 30 2`, on vs off: not resolved (laptop noise larger than the difference).
- 2026-12-31: Wrote `docs/reviews/A6_tz_exact_design.md`. Not run: full suites, any node job, any cell with `t > 9`.
