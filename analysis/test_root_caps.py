"""The root-bound caps are exactly what their certificates prove.

Runs the `witnesses` check of analysis/root_caps/check_caps.py: exact interval
arithmetic, standard library only, a few seconds. It fails if

  * any certificate is not negative,
  * a capped cell lacks one of the eight vanishing patterns or one admissible
    first coefficient,
  * the certified L do not join ASTRA's threshold without a hole, or
  * the result differs from ROOT_EXCL_L in worker.py.

The last four tests break the certificates on purpose and require a refusal.
"""
import copy
import os
import sys
import unittest

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'analysis', 'root_caps'))

import check_caps  # noqa: E402

CELL = (14, 'A1', 8)          # the one cell that lowers a threshold by two


class RootCaps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = check_caps.load()
        cls.cells = check_caps.excluded_cells(cls.rows)
        cls.astra = check_caps.worker_literal('ASTRA_EXCL_L')
        cls.one = [r for r in cls.rows if (r['t'], r['case'], r['L']) == CELL]

    def test_table_is_what_the_certificates_prove(self):
        table = check_caps.thresholds(self.cells, self.astra)
        self.assertEqual(table, check_caps.worker_literal('ROOT_EXCL_L'))
        for key, first in table.items():
            self.assertLess(first, self.astra[key], key)
        # 15 cells: 5, 4, 3 and 3 at t = 14, 15, 16 and 17
        self.assertEqual([sum(1 for t, _, _ in self.cells if t == want) for want in (14, 15, 16, 17)], [5, 4, 3, 3])

    def test_only_capped_cells_have_certificates(self):
        table = check_caps.worker_literal('ROOT_EXCL_L')
        want = {(t, f'{case}{delta}', L) for (t, case, delta), first in table.items()
                for L in range(first, self.astra[(t, case, delta)])}
        self.assertEqual(set(self.cells), want)

    def test_a_weakened_certificate_is_refused(self):
        rows = copy.deepcopy(self.one)
        rows[0]['P'] = []                     # without its squares the bound is not negative
        with self.assertRaisesRegex(AssertionError, 'certificate fails'):
            check_caps.excluded_cells(rows)

    def test_a_missing_mask_is_refused(self):
        rows = [r for r in self.one if r['mask'] != 5]
        with self.assertRaisesRegex(AssertionError, 'no certificate for mask'):
            check_caps.excluded_cells(rows)

    def test_an_uncovered_first_coefficient_is_refused(self):
        rows = copy.deepcopy(self.one)
        row = max((r for r in rows if r['mask'] == 0), key=lambda r: r['range'][1])
        row['range'][1] -= 1
        with self.assertRaisesRegex(AssertionError, 'first coefficients not covered'):
            check_caps.excluded_cells(rows)

    def test_a_hole_below_astra_is_refused(self):
        cells = {k: v for k, v in self.cells.items() if k != (14, 'A1', 9)}
        with self.assertRaisesRegex(AssertionError, 'do not reach'):
            check_caps.thresholds(cells, self.astra)


if __name__ == '__main__':
    unittest.main()
