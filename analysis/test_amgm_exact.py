"""Regression tests for exact rational amgm_filter and phi3_integrality_lb (FABLE_REVIEW item 18)."""
from fractions import Fraction
from math import prod
import os
import sys
import unittest

import mpmath as mp
from sympy import Poly, ZZ

PIPELINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'muse-resume', 'pipeline'))
if PIPELINE not in sys.path:
    sys.path.insert(0, PIPELINE)

import q_search as q


class TestAMGMExact(unittest.TestCase):
    def test_int_nth_root_floor_exact(self):
        for n in (0, 1, 2, 7, 8, 9, 26, 27, 28, 10 ** 30 - 1, 10 ** 30, 10 ** 30 + 1):
            for k in (1, 2, 3, 5, 17):
                r = q._int_nth_root_floor(n, k)
                self.assertLessEqual(r ** k, n)
                self.assertGreater((r + 1) ** k, n)

    def test_astra_deg90_equality_survives_at_all_precisions(self):
        """Regression for ASTRA item 18 blocker: exact bound == 2 must stay kept at dps=15 and 60."""
        S = (2, 3, 11, 17, 59)
        A = Poly(2, q.z, domain=ZZ)
        for p in S:
            A *= Poly([1] * p, q.z, domain=ZZ)
        self.assertEqual(int(A.eval(1)), 2 * prod(S))
        self.assertEqual(sum(Fraction(p - 1, 2 * p) for p in S) + Fraction(1, 2 * prod(S)), 2)
        for digits in (15, 60, 120):
            with mp.workdps(digits):
                F0, lb, keep = q.amgm_filter('A', A, 90, 2, trace_k=1)
                self.assertTrue(keep, (digits, F0, lb))
                self.assertEqual(F0, 2.0)

    def test_strict_rejection_known_d16_in_case_B(self):
        # Trace -1 known degree-16 example: Case A survives, Case B is strictly rejected.
        from stage1 import A_poly
        A1 = A_poly([2, 3, 5, 7])
        F0_a, _, keep_a = q.amgm_filter('A', A1, 16, 1, trace_k=1)
        F0_b, _, keep_b = q.amgm_filter('B', A1, 15, 1, trace_k=1)
        self.assertTrue(keep_a, F0_a)
        self.assertFalse(keep_b, F0_b)

    def test_phi3_integrality_lb_returns_exact_fraction(self):
        # A = (z^2 + z + 1) * (z + 1) in Case B, D = -z*A
        A = Poly([1, 1, 1], q.z, domain=ZZ) * Poly([1, 1], q.z, domain=ZZ)
        ac = [int(c) for c in A.all_coeffs()[::-1]]
        dc = [0] * (len(ac) + 1)
        for i, c in enumerate(ac):
            dc[i + 1] -= c
        D = Poly.from_list(dc[::-1], q.z, domain=ZZ)
        val = q.phi3_integrality_lb('B', A, D, _verified_div=True)
        self.assertIsInstance(val, Fraction)
        self.assertGreater(val, 0)


if __name__ == '__main__':
    unittest.main()
