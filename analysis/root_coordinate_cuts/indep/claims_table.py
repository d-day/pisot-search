"""Write the claims table that replay_folder.py --claims-table checks against.

The table lists, for each closed cell (t, case, L) and each of the 8 masks, the whole A_1 window
that the claims of that mask must cover.  It is built from the window bound alone, never from
claim files, so the replay compares the claims with something they did not produce.

Window bound (ASTRA's review A2, docs/reviews/T15_windows_astra.md), for P = z^d + 2 z^(d-1) + ...:

    L (2 + e - delta) + L^2 / 2  <  A_1  <  2 t L

with (e, delta) = (1, 0) for A0, (1, 1) for A1, (0, 0) for B0, (0, 1) for B1.  The bounds are
strict, so the integer window is  floor(L (2 + e - delta) + L^2 / 2) + 1 .. 2 t L - 1.

The values are checked against the windows ASTRA wrote down (A2 for L = 8, 9; its follow-up of
2026-12-31 for B1 L = 7) before anything is written.

Run:  python claims_table.py OUT.json            (standard library only)
"""
import json
import sys
from fractions import Fraction

TRACE_K = 2
E_DELTA = {'A0': (1, 0), 'A1': (1, 1), 'B0': (0, 0), 'B1': (0, 1)}
MASKS = range(8)

# The t = 15 cells closed by root-coordinate claims alone (Step 0 page, gap 4).
CLOSED_T15 = [(15, c, L) for L in (8, 9) for c in ('A0', 'A1', 'B0', 'B1')] + [(15, 'B1', 7)]

# Windows as ASTRA computed them by hand, independent of this code.
ASTRA = {
    (15, 'A0', 8): (57, 239), (15, 'A1', 8): (49, 239), (15, 'B0', 8): (49, 239), (15, 'B1', 8): (41, 239),
    (15, 'A0', 9): (68, 269), (15, 'A1', 9): (59, 269), (15, 'B0', 9): (59, 269), (15, 'B1', 9): (50, 269),
    (15, 'B1', 7): (32, 209),
}


def window(t, case, L):
    """The integer A_1 values strictly inside the bound, as (lo, hi)."""
    e, delta = E_DELTA[case]
    low = Fraction(L * (TRACE_K + e - delta)) + Fraction(L * L, 2)
    lo = low.numerator // low.denominator + 1          # smallest integer above `low`
    hi = 2 * t * L - 1                                  # largest integer below 2tL
    if lo > hi:
        raise ValueError('empty window for %r' % ((t, case, L),))
    return lo, hi


def rows(cells):
    out = []
    for t, case, L in cells:
        lo, hi = window(t, case, L)
        for mask in MASKS:
            out.append({'t': t, 'case': case, 'L': L, 'mask': mask, 'range': [lo, hi]})
    return out


def check_against_astra():
    for key, want in ASTRA.items():
        got = window(*key)
        if got != want:
            raise SystemExit('window %r is %r, ASTRA wrote %r' % (key, got, want))


def main(argv):
    if len(argv) != 2:
        raise SystemExit('usage: python claims_table.py OUT.json')
    check_against_astra()
    table = rows(CLOSED_T15)
    with open(argv[1], 'w', encoding='utf-8', newline='\n') as f:
        f.write('[\n' + ',\n'.join(json.dumps(r) for r in table) + '\n]\n')
    print('%d rows for %d cells written to %s' % (len(table), len(CLOSED_T15), argv[1]))


if __name__ == '__main__':
    main(sys.argv)
