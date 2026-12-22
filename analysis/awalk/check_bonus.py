#!/usr/bin/env python3
"""Bound the reference terminal adjustment that the C walk omits.

independent.verify_one accepts a completion when  sum <= h + adjustment(...).  The C walk
(astra_walk.h, aw_end) compares against h alone, so it is only as weak as the reference if
the adjustment is never meaningfully positive.  awalk_tables.py adds +1 (65536 units,
about 1.5e10 reference units) to every budget to cover it.  This script reports the
largest adjustment over a grid and exits 1 if any exceeds 1e9 reference units.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..',
                                'muse-resume', 'pipeline', 'awalk_ref'))
from fractions import Fraction as Q
from independent import adjustment
worst = None; n = 0
for t in (9, 10, 11, 12, 13, 14, 15, 16, 17, 19):
    for m in ('A0', 'A1', 'B0', 'B1'):
        e, d = int(m[0] == 'A'), int(m[1])
        for L in range(2, 8):
            for a in range(1, 2 * t * L + 1, max(1, (2 * t * L) // 16)):
                if Q(2 * (a + (d - e - 2) * L), L * L) - 1 <= 0:
                    continue
                for f in (0, 1):
                    for idx in (0, 3, 4, 6, 7, 9, 11, 13):
                        for x in (1, 2, 3, 4, 5, 6, 8, 12, 16, 32, 64, 256):
                            if m == 'B0' and x % 2:
                                continue
                            for y in ((0,) if f else (1, 2, 5)):
                                h = adjustment(t, m, L, a, f, idx, x, y)
                                if h is None:
                                    continue
                                n += 1
                                if worst is None or h > worst[0]:
                                    worst = (h, t, m, L, a, f, idx, x, y)
print(f'checked {n} cases; largest adjustment {worst[0]} reference units at {worst[1:]}')
sys.exit(1 if worst[0] > 10**9 else 0)
