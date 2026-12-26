# C6 step 3: separate A1 / B0 trees vs the shared A1B0 tree (2026-12-23)

> **Archived 2026-12-26.**
> Historical record, not current truth.
> See `docs/INDEX.md` for the current map.

Test runs on aws-west2 (c7i.8xlarge, 32 workers), code `test/a1-mode-split` @ 77fa200 (test-only branch;
`PISOT_TEST_A1_MODE=1` runs case A delta 1 in mode A1). Both runs: answers match the committed ledger.

| Run | Cell | Mode | Nodes | Core-s | Q lines | Survivors |
|---|---|---|---|---|---|---|
| a1mode-t11-L6 | A11 d1 L6 | A1 | 326,589,349 | 1,144 | 0 | 0 |
| a1mode-t11-L6 | B11 d0 L6 | B0 (own tree) | 267,023,569 | 885 | 7 | 7 |
| a1b0-t11-L6 (baseline, flag off) | A11 d1 L6 | A1B0 | 547,270,771 | 2,364 | 7 | 0 |
| a1b0-t11-L6 | B11 d0 L6 | reads the A1B0 cache | 0 | 0 | 7 | 7 |

Separate trees: 593.6M nodes, 2,029 core-s. Shared: 547.3M nodes, 2,364 core-s.
=> 8.5% more nodes, 14% less time (a shared node evaluates both cases' bounds).
The pure A1 tree is NOT small here: 1,144 s = 48% of the shared tree (nodes 60%).
Ledger's 20,229 s for this cell was older code on other machines; not comparable.

Local single-thread enum_q, whole cell (WSL laptop), same direction:
t=9 L4: A1B0 722k nodes / 8.8 s; A1 544k / 5.2 s; B0 286k / 2.4 s.
t=9 L5: 1.34M / 16.4 s; 859k / 8.5 s; 551k / 4.8 s.
t=10 L5: 19.4M / 214 s; 14.0M / 124 s; 9.0M / 73 s  (sum 197 s, -8%).
Each separate tree's lines are a subset of the shared tree's lines in every case.
