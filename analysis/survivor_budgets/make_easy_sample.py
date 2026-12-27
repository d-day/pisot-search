#!/usr/bin/env python3
"""Build the easy-survivor sample for checker runs (docs/TEST_RUNS.md).

Easy means the search's own inline check settled the survivor as EMPTY (tier 0 in
analysis/survivor_stats/data/survivors.csv.gz). The hard survivors, which need
rechecks, are in recert_results_2026-12-22.jsonl.

The sample takes up to PER_CELL survivors from every cell of t = 12 and 13, in
cases A and B, chosen at random with a fixed seed. Each line is one survivor in
the format check_run.py reads, plus `cell_total`, the number of easy survivors in
its cell, so a timing per cell can be scaled up to the whole cell.

  python3 analysis/survivor_budgets/make_easy_sample.py            # rewrites the file
  python3 analysis/survivor_budgets/make_easy_sample.py --check    # exits 1 if it would change

Data only: nothing here changes the search, the ledger or what is certified.
"""
import argparse
import collections
import csv
import gzip
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, '..', 'survivor_stats', 'data', 'survivors.csv.gz')
OUT = os.path.join(HERE, 'easy_sample_2026-12-26.jsonl')
SEED = 20261226
PER_CELL = 100
T_VALUES = ('12', '13')


def build():
    cells = collections.defaultdict(list)
    with gzip.open(SOURCE, 'rt', newline='') as f:
        for r in csv.DictReader(f):
            if r['tier'] == '0' and r['t'] in T_VALUES:
                key = (r['case'], int(r['t']), int(r['delta']), int(r['L']))
                cells[key].append([int(x) for x in r['Q'].split()])
    rng = random.Random(SEED)
    lines = []
    for key in sorted(cells):
        pool = sorted(cells[key])
        take = sorted(rng.sample(pool, min(PER_CELL, len(pool))))
        for q in take:
            lines.append(json.dumps({'case': key[0], 't': key[1], 'delta': key[2], 'L': key[3],
                                     'Q': q, 'status': 'EMPTY', 'cell_total': len(pool)},
                                    separators=(',', ':')))
    return '\n'.join(lines) + '\n', len(cells), len(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--check', action='store_true', help='fail if the file on disk differs')
    args = ap.parse_args()
    text, cells, n = build()
    if args.check:
        with open(OUT, newline='') as f:
            same = f.read() == text
        print(f'{os.path.basename(OUT)}: {"up to date" if same else "DIFFERS"} ({n} survivors, {cells} cells)')
        sys.exit(0 if same else 1)
    with open(OUT, 'w', newline='\n') as f:
        f.write(text)
    print(f'wrote {OUT}: {n} survivors from {cells} cells')


if __name__ == '__main__':
    main()
