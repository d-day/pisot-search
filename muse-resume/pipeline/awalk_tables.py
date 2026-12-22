#!/usr/bin/env python3
"""Generate ASTRA walk tables for enum_q's opt-in ENUM_Q_AWALK cut.

    python3 -O0 awalk_tables.py t MODE L OUT       (MODE: A0 A1 B0 B1 A1B0)

The rows come from awalk_ref/independent.py (ASTRA batch 1 reference, unchanged;
SHA-256 in awalk_ref/README.md), reduced exactly as ASTRA's prepare.table():
the 8 grid rows {0,3,4,6,7,9,11,13} of each kernel order M in (2t+2, 4t),
budget rounded up and weights rounded down from 10^15 to 65536 units, and the
shift divided by L^i (exact, asserted).

One deliberate change: every budget gets +1 (in 65536 units).  The C walk does
not add the reference checker's terminal endpoint adjustment.  That adjustment
is <= 1e-15 in reference units (see test_awalk.py), and +1 unit here is about
1.5e10 reference units, so the C test stays weaker than the reference test.

File format (text, whitespace separated):
    AWALK 1 t L MODE
    then per bank:  t submode L A1 f count
    then count rows: z  w[0..2t-1]  s[0..2t-1]
An empty bank (nonpositive pole mass) is not written; enum_q retains on a
missing bank.
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'awalk_ref'))
from fractions import Fraction
from independent import constants
from proof import SCALE

KEEP = (0, 3, 4, 6, 7, 9, 11, 13)
SUBMODES = {'A0': ('A0',), 'A1': ('A1',), 'B0': ('B0',), 'B1': ('B1',), 'A1B0': ('A1', 'B0')}


def table(t, b, L, a, f):
    rows = []
    for idx, (z, w, s) in enumerate(constants(t, b, L, a, f)):
        if idx % 16 not in KEEP:
            continue
        zz = -((-z * 65536) // SCALE) + 1
        ww = [W0 * 65536 // SCALE for W0 in w]
        for i in range(2 * t):
            assert s[i] % L**i == 0, (t, b, L, a, f, idx, i)
        ss = [s[i] // L**i for i in range(2 * t)]
        rows.append([zz, *ww, *ss])
    return rows


def main():
    if len(sys.argv) != 5:
        sys.exit(__doc__)
    t, mode, L, out = int(sys.argv[1]), sys.argv[2], int(sys.argv[3]), sys.argv[4]
    if mode not in SUBMODES or not (2 <= t <= 19) or not (2 <= L <= 7):
        sys.exit('unsupported t/mode/L (need 2<=t<=19, 2<=L<=7)')
    nb = 0
    tmp = out + '.tmp'
    with open(tmp, 'w') as fh:
        print('AWALK', 1, t, L, mode, file=fh)
        for b in SUBMODES[mode]:
            for a in range(1, 2 * t * L + 1):
                for f in (0, 1):
                    rows = table(t, b, L, a, f)
                    if not rows:
                        continue
                    assert len(rows) == 16
                    print(t, b, L, a, f, len(rows), file=fh)
                    for r in rows:
                        print(*r, file=fh)
                    nb += 1
    os.replace(tmp, out)
    print(f'wrote {nb} banks to {out}', file=sys.stderr)


if __name__ == '__main__':
    main()
