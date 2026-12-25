#!/usr/bin/env python3
"""Unit tests for cluster/gcp_budget_guard.py rate and cap calculations."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gcp_budget_guard as bg  # noqa: E402


class RateTest(unittest.TestCase):
    def test_known_paid_shape_uses_table_rate(self):
        self.assertEqual(bg.conservative_rate('c4-highcpu-32'), 0.44)

    def test_override_hourly_applies_buffer(self):
        self.assertAlmostEqual(bg.conservative_rate('VM.Standard.E2.1.Micro', 0.10), 0.135)

    def test_free_micro_does_not_fall_back_to_150(self):
        self.assertEqual(bg.conservative_rate('VM.Standard.E2.1.Micro', 0.0), 0.0)
        self.assertEqual(bg.calc_max_minutes('VM.Standard.E2.1.Micro', 2.0, 0.0), (0, 0.0))

    def test_unknown_paid_shape_keeps_conservative_fallback(self):
        self.assertEqual(bg.conservative_rate('unknown-shape', 0.0), 1.50)

    def test_ceiling_still_applies_to_free_shape(self):
        with self.assertRaises(SystemExit):
            bg.calc_max_minutes('VM.Standard.E2.1.Micro', bg.HARD_ACCOUNT_CEILING_USD + 1)


if __name__ == '__main__':
    unittest.main()
