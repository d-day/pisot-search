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

For t = 14 (L = 7, 8, all cases) the values are checked against the windows recorded in
analysis/test_coord_caps.py from data/windows_t14_6.json.

Run:  python claims_table.py OUT.json [--t 14]   (standard library only; default t = 15)
"""
import json
import sys
from fractions import Fraction

TRACE_K = 2
E_DELTA = {'A0': (1, 0), 'A1': (1, 1), 'B0': (0, 0), 'B1': (0, 1)}
MASKS = range(8)

# The t = 15 cells closed by root-coordinate claims alone (Step 0 page, gap 4).
CLOSED_T15 = [(15, c, L) for L in (8, 9) for c in ('A0', 'A1', 'B0', 'B1')] + [(15, 'B1', 7)]

# The t = 14 cells closed by root-coordinate claims (Step 0 page, "What Step 2 would use").
CLOSED_T14 = [(14, c, L) for L in (7, 8) for c in ('A0', 'A1', 'B0', 'B1')]

# t = 14 windows as recorded from data/windows_t14_6.json (analysis/test_coord_caps.py).
RECORDED_T14 = {
    (14, 'A0', 7): (46, 195), (14, 'A1', 7): (39, 195), (14, 'B0', 7): (39, 195), (14, 'B1', 7): (32, 195),
    (14, 'A0', 8): (57, 223), (14, 'A1', 8): (49, 223), (14, 'B0', 8): (49, 223), (14, 'B1', 8): (41, 223),
}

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
    for key, want in list(ASTRA.items()) + list(RECORDED_T14.items()):
        got = window(*key)
        if got != want:
            raise SystemExit('window %r is %r, the recorded value is %r' % (key, got, want))


CLOSED = {14: CLOSED_T14, 15: CLOSED_T15}


def main(argv):
    if len(argv) == 2:
        t = 15
    elif len(argv) == 4 and argv[2] == '--t' and argv[3] in ('14', '15'):
        t = int(argv[3])
    else:
        raise SystemExit('usage: python claims_table.py OUT.json [--t 14]')
    check_against_astra()
    cells = CLOSED[t]
    table = rows(cells)
    with open(argv[1], 'w', encoding='utf-8', newline='\n') as f:
        f.write('[\n' + ',\n'.join(json.dumps(r) for r in table) + '\n]\n')
    print('%d rows for %d cells written to %s' % (len(table), len(cells), argv[1]))


if __name__ == '__main__':
    main(sys.argv)
