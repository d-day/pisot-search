"""Checks for claims_table.py.  Run: python -m unittest test_claims_table  (standard library only)"""
import json
import os
import tempfile
import unittest

import claims_table as ct


class Windows(unittest.TestCase):
    def test_matches_astra_for_t15(self):
        for key, want in ct.ASTRA.items():
            self.assertEqual(ct.window(*key), want, key)

    def test_matches_the_recorded_t14_windows(self):
        """Windows recorded in analysis/test_coord_caps.py from data/windows_t14_6.json (t = 14)."""
        recorded = {('A0', 7): (46, 195), ('A1', 7): (39, 195), ('B0', 7): (39, 195), ('B1', 7): (32, 195),
                    ('A0', 8): (57, 223), ('A1', 8): (49, 223), ('B0', 8): (49, 223), ('B1', 8): (41, 223)}
        for (case, L), want in recorded.items():
            self.assertEqual(ct.window(14, case, L), want, (case, L))

    def test_bounds_are_strict(self):
        """Odd L: the lower bound is a half-integer; even L: an integer that is itself excluded."""
        self.assertEqual(ct.window(15, 'B1', 7)[0], 7 * 1 + 24 + 1)     # 7 + 24.5 -> 32
        self.assertEqual(ct.window(15, 'B1', 8)[0], 8 * 1 + 32 + 1)     # 40 excluded -> 41
        self.assertEqual(ct.window(15, 'A0', 9)[1], 2 * 15 * 9 - 1)


class Table(unittest.TestCase):
    def test_every_closed_cell_has_all_8_masks(self):
        table = ct.rows(ct.CLOSED_T15)
        self.assertEqual(len(table), 9 * 8)
        keys = {(r['t'], r['case'], r['L'], r['mask']) for r in table}
        self.assertEqual(len(keys), 72)
        for t, case, L in ct.CLOSED_T15:
            self.assertEqual({m for (tt, c, l, m) in keys if (tt, c, l) == (t, case, L)}, set(range(8)))

    def test_written_file_is_the_rows(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'table.json')
            ct.main(['claims_table.py', path])
            with open(path, encoding='utf-8') as f:
                self.assertEqual(json.load(f), ct.rows(ct.CLOSED_T15))

    def test_committed_table_is_the_rows(self):
        """claims_table_t15.json in the repository is exactly what the generator writes."""
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, 'claims_table_t15.json'), 'rb') as f:
            committed = f.read()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'table.json')
            ct.main(['claims_table.py', path])
            with open(path, 'rb') as f:
                written = f.read()
        self.assertEqual(committed, written)    # byte for byte: line endings and layout too

    def test_t14_every_closed_cell_has_all_8_masks(self):
        table = ct.rows(ct.CLOSED_T14)
        self.assertEqual(len(table), 8 * 8)
        keys = {(r['t'], r['case'], r['L'], r['mask']) for r in table}
        self.assertEqual(len(keys), 64)
        for t, case, L in ct.CLOSED_T14:
            self.assertEqual({m for (tt, c, l, m) in keys if (tt, c, l) == (t, case, L)}, set(range(8)))
            for r in table:
                if (r['case'], r['L']) == (case, L):
                    self.assertEqual(tuple(r['range']), ct.RECORDED_T14[(t, case, L)], r)

    def test_committed_t14_table_is_the_rows(self):
        """claims_table_t14.json in the repository is exactly what the generator writes for --t 14."""
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, 'claims_table_t14.json'), 'rb') as f:
            committed = f.read()
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'table.json')
            ct.main(['claims_table.py', path, '--t', '14'])
            with open(path, 'rb') as f:
                written = f.read()
        self.assertEqual(committed, written)

    def test_a_wrong_window_stops_the_write(self):
        saved = dict(ct.ASTRA)
        try:
            ct.ASTRA[(15, 'B1', 7)] = (33, 209)
            with tempfile.TemporaryDirectory() as d:
                path = os.path.join(d, 'table.json')
                with self.assertRaises(SystemExit):
                    ct.main(['claims_table.py', path])
                self.assertFalse(os.path.exists(path))
        finally:
            ct.ASTRA.clear()
            ct.ASTRA.update(saved)


if __name__ == '__main__':
    unittest.main()
