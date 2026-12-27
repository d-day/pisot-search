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
import sys
import unittest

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


class EasySampleTest(unittest.TestCase):

    def test_reproduces(self):
        text, cells, n = make_easy_sample.build()
        with open(SAMPLE, newline='') as f:
            self.assertEqual(f.read(), text, 'run make_easy_sample.py to rebuild the sample')
        self.assertEqual((cells, n), (35, 2472))

    def test_lines_are_checkable(self):
        seen = set()
        per_cell = collections.Counter()
        rows = read()
        for r in rows:
            cell = (r['case'], r['t'], r['delta'], r['L'])
            self.assertIn(r['case'], 'AB', r)
            self.assertIn(r['t'], (12, 13), r)
            self.assertIn(r['delta'], (0, 1), r)
            self.assertEqual(len(r['Q']), r['t'] + 1, r)
            self.assertEqual(r['Q'][0], r['L'], r)
            self.assertEqual(r['status'], 'EMPTY', r)
            key = cell + (tuple(r['Q']),)
            self.assertNotIn(key, seen, f'listed twice: {key}')
            seen.add(key)
            per_cell[cell] += 1
        for r in rows:
            cell = (r['case'], r['t'], r['delta'], r['L'])
            self.assertEqual(per_cell[cell], min(r['cell_total'], make_easy_sample.PER_CELL), cell)

    def test_check_run_reads_it(self):
        import check_run
        items = check_run.load_survivors(SAMPLE)
        self.assertEqual(len(items), 2472)
        self.assertTrue(all(it['known'] == 'EMPTY' for it in items))
        self.assertLessEqual(len(check_run.load_survivors(SAMPLE, per_cell=4)), 4 * 35)


if __name__ == '__main__':
    unittest.main()
