"""Regression tests for numerical safeguards in pisot_solver._lll_certify (A.19)."""
from fractions import Fraction
import math
import os
import sys
import unittest

import mpmath as mp

PIPELINE = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'muse-resume', 'pipeline'))
if PIPELINE not in sys.path:
    sys.path.insert(0, PIPELINE)

import pisot_solver as ps


class TestLLLSafeguards(unittest.TestCase):
    def setUp(self):
        mp.mp.dps = 60
        mp.iv.dps = 60

    def test_exact_floor_ceil_preserves_huge_integer_endpoint(self):
        """Regression for ASTRA blocking finding 1: a = 10**50 with tiny padding."""
        a = 10 ** 50
        lo_iv = mp.iv.mpf(a) - ps._iv_from_fraction(Fraction(1, 10 ** 13))
        hi_iv = mp.iv.mpf(a) + ps._iv_from_fraction(Fraction(1, 4))
        ilo = ps._mpf_tuple_floor(lo_iv._mpi_[0]) + 1
        ihi = ps._mpf_tuple_ceil(hi_iv._mpi_[1]) - 1
        self.assertEqual((ilo, ihi), (a, a))

    def test_exact_floor_ceil_negative_and_exact_integers(self):
        for n in (-1000, -1, 0, 1, 1000):
            iv = mp.iv.mpf(n)
            self.assertEqual(ps._mpf_tuple_floor(iv._mpi_[0]), n)
            self.assertEqual(ps._mpf_tuple_ceil(iv._mpi_[1]), n)
        neg_frac = ps._iv_from_fraction(Fraction(-3, 2))
        self.assertEqual(ps._mpf_tuple_floor(neg_frac._mpi_[0]), -2)
        self.assertEqual(ps._mpf_tuple_ceil(neg_frac._mpi_[1]), -1)

    def test_prune_error_budget_rejects_astra_counterexample(self):
        """Regression for ASTRA blocking finding 2: exact mass 1e-7 pruned at -1.5258e-5."""
        M = 100000000003
        c0_f = Fraction(1, 10 ** 7) - Fraction(7, 10) * M
        c1_f = Fraction(1, 10)
        c2_f = Fraction(1, 2) - c0_f - c1_f
        c_iv = [ps._iv_from_fraction(c0_f), ps._iv_from_fraction(c1_f), ps._iv_from_fraction(c2_f)]
        g_fracs = [
            [Fraction(0), Fraction(7, 10)],
            [Fraction(7, 10), Fraction(0)],
            [Fraction(-7, 10), Fraction(-7, 10)],
        ]
        G_iv = [[ps._iv_from_fraction(x) for x in row] for row in g_fracs]
        c_flt = [float(c0_f), float(c1_f), float(c2_f)]
        G_flt = [[float(x) for x in row] for row in g_fracs]
        ord_ranges = [(0, 0), (M, M)]
        ok, max_e, reason = ps._certified_prune_error_ok(2, ord_ranges, c_iv, G_iv, c_flt, G_flt)
        self.assertFalse(ok)
        self.assertEqual(reason, 'prune_error_exceeds_cutoff')
        self.assertGreater(max_e, 1e-6)

    def test_prune_error_budget_accepts_well_conditioned_table(self):
        c_f = [Fraction(1, 4), Fraction(1, 2), Fraction(1, 4)]
        g_f = [[Fraction(1, 10)], [Fraction(-1, 10)], [Fraction(0)]]
        c_iv = [ps._iv_from_fraction(x) for x in c_f]
        G_iv = [[ps._iv_from_fraction(x) for x in row] for row in g_f]
        ok, max_e, reason = ps._certified_prune_error_ok(
            1, [(-5, 5)], c_iv, G_iv, [float(x) for x in c_f], [[float(x) for x in row] for row in g_f])
        self.assertTrue(ok)
        self.assertIsNone(reason)
        self.assertLess(max_e, 1e-6)

    def test_prune_error_budget_rejects_range_and_nonfinite(self):
        c_iv = [mp.iv.mpf(1), mp.iv.mpf(0)]
        G_iv = [[mp.iv.mpf(1)], [mp.iv.mpf(-1)]]
        ok, _, reason = ps._certified_prune_error_ok(1, [(0, (1 << 52) + 1)], c_iv, G_iv, [1.0, 0.0], [[1.0], [-1.0]])
        self.assertFalse(ok)
        self.assertEqual(reason, 'range_exceeds_2p52')
        ok2, _, reason2 = ps._certified_prune_error_ok(1, [(0, 1)], c_iv, G_iv, [math.inf, 0.0], [[1.0], [-1.0]])
        self.assertFalse(ok2)
        self.assertEqual(reason2, 'nonfinite_c')

    def test_nonfinite_interval_raises(self):
        with self.assertRaises(ValueError):
            ps._mpf_tuple_floor(mp.mpf('inf')._mpf_)
        with self.assertRaises(ValueError):
            ps._mpf_tuple_ceil(mp.mpf('-inf')._mpf_)

    def test_mp_noconvergence_returns_undecided_not_attribute_error(self):
        """Regression for ASTRA r2 blocker: mp.NoConvergence does not exist in mpmath 1.3.0."""
        self.assertTrue(hasattr(mp.mp, 'NoConvergence'))
        Q_d16 = ps._poly_mul(ps._poly_mul(ps._y_poly_phi(3), ps._y_poly_phi(5)), ps._y_poly_phi(7))
        orig = mp.polyroots
        try:
            mp.polyroots = lambda *a, **kw: (_ for _ in ()).throw(mp.mp.NoConvergence('boom'))
            r = ps.certify_Q_simplex('A', 1, Q_d16, trace_k=1, use_astra=False, bb_engine='python', max_nodes=200000)
        finally:
            mp.polyroots = orig
        self.assertEqual(r['status'], 'BUDGET_EXCEEDED')
        self.assertFalse(r['search_complete'])
        self.assertGreater(r['uncertain_leaves'], 0)

    def test_unverified_non_pisot_roots_at_interior_leaf_never_return_empty(self):
        """Regression for ASTRA r2 blocker: bogus polyroots output cannot yield EMPTY."""
        Q_d16 = ps._poly_mul(ps._poly_mul(ps._y_poly_phi(3), ps._y_poly_phi(5)), ps._y_poly_phi(7))
        orig = mp.polyroots
        try:
            mp.polyroots = lambda coeffs, *a, **kw: [mp.mpf('0.25')] * (len(coeffs) - 1)
            r = ps.certify_Q_simplex('A', 1, Q_d16, trace_k=1, use_astra=False, bb_engine='python', max_nodes=200000)
        finally:
            mp.polyroots = orig
        self.assertEqual(r['status'], 'BUDGET_EXCEEDED')
        self.assertFalse(r['search_complete'])
        self.assertEqual(r['simplex_points'], 1)
        self.assertEqual(r['uncertain_leaves'], 1)


if __name__ == '__main__':
    unittest.main()
