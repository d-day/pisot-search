#!/usr/bin/env python3
"""Write the lists of survivors a full walk comparison must cover (docs/TEST_RUNS.md).

  python3 analysis/survivor_budgets/make_walk_manifests.py --out FOLDER [--parts 4]

Each file is for `compare_walk_runs.py --manifest`: one survivor per line, {"case","t","delta","L","Q"}
and "k" where the trace is not -2.

  easy_<i>of<n>.jsonl   what --set PISOT_TEST_SURVIVORS_TIER=easy --set PISOT_TEST_SURVIVORS_PART=<i>/<n> checks
  controls.jsonl        the rows of walk_controls_2026-12-27.jsonl

This script reads survivors.csv.gz itself and never calls check_run.load_survivors: the run reads its
input through that function, so a mistake there would otherwise be in the list too and stay unseen.
The files are always the same, byte for byte, and are big (a quarter is about 15 MB), so make them when
they are needed instead of committing them.

Before writing it checks, and exits 1 with nothing written if any of these fails:

  - no survivor is in the population twice;
  - the parts are disjoint, and together are exactly the easy rows (tier 0) of the population;
  - the other rows are exactly the hard survivors of recert_results_2026-12-22.jsonl;
  - so easy plus hard is the population, with nothing in both.
"""
import argparse
import csv
import gzip
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(HERE, '..', 'survivor_stats', 'data', 'survivors.csv.gz')
HARD = os.path.join(HERE, 'recert_results_2026-12-22.jsonl')
CONTROLS = os.path.join(HERE, 'walk_controls_2026-12-27.jsonl')


class Wrong(Exception):
    pass


def population(path=SOURCE):
    """(easy, hard): survivors as (case, t, delta, L, Q), in file order."""
    easy, hard = [], []
    with gzip.open(path, 'rt', encoding='utf-8', newline='') as f:
        for r in csv.DictReader(f):
            key = (r['case'], int(r['t']), int(r['delta']), int(r['L']), tuple(map(int, r['Q'].split(' '))))
            (easy if r['tier'] == '0' else hard).append(key)
    return easy, hard


def json_keys(path):
    """The survivors of a .jsonl file in file order, each once; k is a sixth element unless it is 2."""
    out = {}
    with open(path) as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                k = r.get('k', 2)
                out[(r['case'], r['t'], r['delta'], r['L'], tuple(r['Q'])) + ((k,) if k != 2 else ())] = None
    return list(out)


def cut(easy, parts):
    """Row m (0, 1, ...) of the easy rows goes to part m mod parts + 1."""
    out = [[] for _ in range(parts)]
    for m, key in enumerate(easy):
        out[m % parts].append(key)
    return out


def verify(easy, hard, parts, hard_file):
    """Raise Wrong unless the parts and the hard file add up to the population."""
    everything = easy + hard
    if len(set(everything)) != len(everything):
        raise Wrong(f'{len(everything) - len(set(everything))} survivors are in the population twice')
    union = set()
    for i, part in enumerate(parts, 1):
        keys = set(part)
        if len(keys) != len(part):
            raise Wrong(f'part {i} has a survivor twice')
        if union & keys:
            raise Wrong(f'part {i} shares {len(union & keys)} survivors with an earlier part')
        union |= keys
    if union != set(easy):
        raise Wrong(f'the parts miss {len(set(easy) - union)} easy survivors and have {len(union - set(easy))} others')
    if set(hard) != set(hard_file):
        raise Wrong(f'the hard rows of the population and of {os.path.basename(HARD)} differ: '
                    f'{len(set(hard) - set(hard_file))} only in the first, {len(set(hard_file) - set(hard))} only in the second')


def text(keys):
    return ''.join(json.dumps({'case': k[0], 't': k[1], 'delta': k[2], 'L': k[3], 'Q': list(k[4]),
                               **({'k': k[5]} if len(k) > 5 else {})}, separators=(',', ':')) + '\n' for k in keys)


def write(folder, name, keys):
    data = text(keys).encode()
    path = os.path.join(folder, name)
    with open(path, 'wb') as f:
        f.write(data)
    print(f'{name}: {len(keys):,} survivors, {len(data):,} bytes, sha256 {hashlib.sha256(data).hexdigest()}')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--out', required=True, help='folder for the files (made if missing)')
    ap.add_argument('--parts', type=int, default=4)
    a = ap.parse_args(argv)
    if not 1 <= a.parts <= 99:
        ap.error('--parts must be 1 to 99')
    easy, hard = population()
    parts = cut(easy, a.parts)
    try:
        verify(easy, hard, parts, json_keys(HARD))
    except Wrong as e:
        print(f'ERROR: {e}. Nothing was written.', file=sys.stderr)
        return 1
    print(f'checked: {len(easy):,} easy in {a.parts} disjoint parts + {len(hard):,} hard = '
          f'{len(easy) + len(hard):,} survivors, none twice')
    os.makedirs(a.out, exist_ok=True)
    for i, part in enumerate(parts, 1):
        write(a.out, f'easy_{i}of{a.parts}.jsonl', part)
    write(a.out, 'controls.jsonl', json_keys(CONTROLS))
    return 0


if __name__ == '__main__':
    sys.exit(main())
