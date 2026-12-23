# Walk profile, B13 δ0 L7–L8 (test run wkp-b13d0-L7L8, 2026-12-23)

aws-east2, code `test/walk-kill-profile` @ e9c24e9 (test-only branch), case B walk cap 20,000.
6,600 of 6,600 EMPTY, all by `astra_exact`; all agree with the ledger. Wall 7 s, 166 s on all cores, ~$0.001.
Test-run evidence only. `survivors.jsonl` has `walk_profile` per survivor.

Every walk ended with no paths left (none hit the cap, none left candidates, no early mass exit).

Level at which the last path died (L7, n = 6,597): 1: 2,936 · 2: 1,033 · 3: 569 · 4: 314 · 5: 224 ·
6: 284 · 7: 172 · 8: 165 · 9–12: 443 · 13: 454 · 14: 3. L8 (3): levels 1, 1, 2.

Test that removed the last paths: no integer in the coefficient range at levels 1–6 (4,960, of which 2,938 at
level 1); Toeplitz at levels 4–12 (~1,000); symmetry at level 13, the first forced level (448).

Totals per level (paths in / paths with empty range / children in range / Toeplitz rejects / kept):
level 1: 6,600 / 2,938 / 3,870 / 0 / 3,870; level 2: 3,870 / 1,028 / 3,148 / 54 / 3,094; ...
level 12: 3,069 / 4 / 5,322 / 2,554 / 2,768; level 13: 2,768 paths, 4,809 of 4,818 children fail symmetry.

Prefixes visited: median 2, p90 12, max 662. Largest width at any level: median 1, max 155.

Is a level-1 death decided by the first Q coefficients? No (measured): grouping by the first k coefficients
(q0..q(k-1)), groups containing both level-1 deaths and later deaths still hold 5,993 survivors at k = 3,
3,531 at k = 5 and 1,571 at k = 6.
