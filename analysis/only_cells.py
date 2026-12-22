#!/usr/bin/env python3
"""Write a PISOT_EXCLUSIONS file that leaves only the named cells, for a test run.

    python3 analysis/only_cells.py --t-min 13 --t-max 13 B13.1.5 > only.json
    PISOT_EXCLUSIONS=only.json python3 muse-resume/pipeline/worker.py \\
        --test-run <id> --t-min 13 --t-max 13 --caps-mode certified ...

A cell is CASE T.DELTA.L (B13.1.5 is case B, t=13, delta 1, L=5). The file
excludes every other key with t in [t-min, t-max], so the worker plans only the
named cells; run.json then lists exactly those. Exclusions only apply in
--caps-mode certified or claimed.

For test runs only: never point a proof worker at this file. It would skip
every cell but these and still look like a finished search.
"""
import argparse
import json
import re
import sys

CELL_RE = re.compile(r'([AB])(\d+)\.([01])\.(\d+)')


def parse_cell(text):
    m = CELL_RE.fullmatch(text)
    if not m:
        raise argparse.ArgumentTypeError(
            f'{text!r}: expected CASE T.DELTA.L, for example B13.1.5')
    case, t, delta, L = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
    if not (1 <= t <= 17 and 2 <= L <= 60):
        raise argparse.ArgumentTypeError(f'{text!r}: t must be 1-17 and L 2-60')
    return (case, t, delta, L)


def exclusions(keep, t_min, t_max):
    keep = set(keep)
    outside = sorted(k for k in keep if not t_min <= k[1] <= t_max)
    if outside:
        raise ValueError(f'cells outside t {t_min}-{t_max}: {outside}')
    exclude = [[case, t, delta, L]
               for t in range(t_min, t_max + 1)
               for L in range(2, 61)
               for case in 'AB' for delta in (0, 1)
               if (case, t, delta, L) not in keep]
    return {'version': 1, 'trace_k': 2, 'exclude': exclude}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('cells', nargs='+', type=parse_cell)
    ap.add_argument('--t-min', type=int, required=True)
    ap.add_argument('--t-max', type=int, required=True)
    args = ap.parse_args(argv)
    try:
        data = exclusions(args.cells, args.t_min, args.t_max)
    except ValueError as e:
        ap.error(str(e))
    json.dump(data, sys.stdout)
    sys.stdout.write('\n')


if __name__ == '__main__':
    main()
