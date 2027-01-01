"""Tests for analysis/frontier.py: live frontier summary, filtering, and JSON output."""
import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import frontier as F  # noqa: E402


class Frontier(unittest.TestCase):
    def test_row_summary_matches_certified_rows(self):
        data = F.build_frontier(2, 17)
        by_t = {r['t']: r for r in data['rows']}
        for t in range(2, 14):
            self.assertTrue(by_t[t]['certified'], f't={t} should be certified')
            self.assertEqual(by_t[t]['open'], 0, f't={t} should have 0 open cells')
        for t in range(14, 18):
            self.assertFalse(by_t[t]['certified'], f't={t} should not be certified')
            self.assertGreater(by_t[t]['open'], 0, f't={t} should have open cells')

    def test_t14_cells_include_a1_bounds_and_proposed_flags(self):
        data = F.build_frontier(14, 14)
        # 27 before the root-coordinate closures joined the proof universe (approved 2026-12-31)
        self.assertEqual(len(data['cells']), 20)
        by_cell = {c['cell']: c for c in data['cells']}
        self.assertNotIn('A14.0.8', by_cell)          # closed: was open with a proposed flag
        self.assertIn('A14.0.6', by_cell)
        c = by_cell['A14.0.6']
        self.assertEqual(c['d'], 31)
        self.assertEqual(c['status'], 'open')
        self.assertLess(c['a1_range'][0], c['a1_range'][1])
        self.assertNotIn('root-coord', c['proposed_exclusions'])
        self.assertGreater(len(c['cuts']), 0)
        # root-coordinate cells outside t = 14, 15 are still only proposed
        t16 = {c['cell']: c for c in F.build_frontier(16, 16)['cells']}
        self.assertIn('root-coord', t16['A16.0.9']['proposed_exclusions'])

    def test_cli_open_only_cells_arg_and_json(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = F.main(['--t', '14', '--open-only', '--cells-arg'])
        self.assertEqual(rc, 0)
        names = buf.getvalue().strip().split(',')
        # 20 cells in the row (27 before the root-coordinate closures). B14.1.5's record (PR #579) is
        # reference-only since 2026-12-31 (ledger/reference_only.json), so all 20 are open.
        self.assertEqual(len(names), 20)
        self.assertIn('B14.1.5', names)
        self.assertIn('B14.1.6', names)
        self.assertNotIn('B14.1.7', names)

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = F.main(['--t', '14', '--open-only', '--json'])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertEqual(payload['t_range'], [14, 14])
        self.assertEqual(len(payload['cells']), 20)

    def test_parse_t_range_validation(self):
        self.assertEqual(F.parse_t_range('14'), (14, 14))
        self.assertEqual(F.parse_t_range('14-16'), (14, 16))
        with self.assertRaises(Exception):
            F.parse_t_range('16-14')
        with self.assertRaises(Exception):
            F.parse_t_range('99')


if __name__ == '__main__':
    unittest.main()
