#!/usr/bin/env python3
"""The easy-survivor sample (analysis/survivor_budgets/easy_sample_2026-12-26.jsonl).

* It is exactly what make_easy_sample.py builds from survivors.csv.gz.
* Every line is a survivor check_run.py can read: Q has t + 1 coefficients, its
  first is L, and its answer is EMPTY.
* No survivor appears twice, and no cell has more lines than its cell_total or than
  the cap.
* check_run.load_survivors reads all of it.
"""
import collections
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BUDGETS = os.path.join(HERE, 'survivor_budgets')
SAMPLE = os.path.join(BUDGETS, 'easy_sample_2026-12-26.jsonl')
sys.path.insert(0, BUDGETS)
sys.path.insert(0, os.path.join(REPO, 'muse-resume', 'pipeline'))

import make_easy_sample  # noqa: E402


def read():
    with open(SAMPLE) as f:
        return [json.loads(line) for line in f if line.strip()]


def test_reproduces():
    text, cells, n = make_easy_sample.build()
    with open(SAMPLE, newline='') as f:
        assert f.read() == text, 'run make_easy_sample.py to rebuild the sample'
    assert (cells, n) == (35, 2472), (cells, n)
    r = subprocess.run([sys.executable, os.path.join(BUDGETS, 'make_easy_sample.py'), '--check'],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    print('[ok] the file is what make_easy_sample.py builds (35 cells, 2,472 survivors)')


def test_lines_are_checkable():
    seen = set()
    per_cell = collections.Counter()
    for r in read():
        cell = (r['case'], r['t'], r['delta'], r['L'])
        assert r['case'] in 'AB' and r['t'] in (12, 13) and r['delta'] in (0, 1), r
        assert len(r['Q']) == r['t'] + 1 and r['Q'][0] == r['L'], r
        assert r['status'] == 'EMPTY', r
        key = cell + (tuple(r['Q']),)
        assert key not in seen, f'listed twice: {key}'
        seen.add(key)
        per_cell[cell] += 1
        assert per_cell[cell] <= min(r['cell_total'], make_easy_sample.PER_CELL), cell
    for r in read():
        cell = (r['case'], r['t'], r['delta'], r['L'])
        assert per_cell[cell] == min(r['cell_total'], make_easy_sample.PER_CELL), cell
    print(f'[ok] {len(seen)} distinct survivors, each readable, none over the cap')


def test_check_run_reads_it():
    import check_run
    items = check_run.load_survivors(SAMPLE)
    assert len(items) == 2472, len(items)
    assert all(it['known'] == 'EMPTY' for it in items)
    assert len(check_run.load_survivors(SAMPLE, per_cell=4)) <= 4 * 35
    print('[ok] check_run.load_survivors reads all 2,472, with known answer EMPTY')


if __name__ == '__main__':
    test_reproduces()
    test_lines_are_checkable()
    test_check_run_reads_it()
