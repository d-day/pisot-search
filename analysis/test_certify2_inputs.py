"""certify2.py input checks: a record must be exactly one proof type, with exact integer fields.

Regression tests for the input defects found in ASTRA's checker-code review
(docs/reviews/B_checkers_code_astra.md).  They need no certificate files.
Run: python3 -m unittest analysis.test_certify2_inputs
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CUTS = os.path.join(HERE, 'root_coordinate_cuts')
sys.path.insert(0, CUTS)
import certify2  # noqa: E402

CLAIM = {'type': 'claim', 't': 16, 'case': 'B1', 'L': 2, 'mask': 0, 'range': [5, 5]}


def rec(**kw):
    r = dict(CLAIM)
    r.update(kw)
    return r


class Integers(unittest.TestCase):
    def test_exact_integers_only(self):
        self.assertEqual(certify2.integer(7), 7)
        for bad in (1.0, True, '1', None, 2 ** 0.5):
            with self.assertRaises(ValueError, msg=repr(bad)):
                certify2.integer(bad)

    def test_mask_is_three_bits(self):
        self.assertEqual(certify2.sites_of(0), [])
        self.assertEqual(certify2.sites_of(7), [1, 2, 3])
        for bad in (8, -1, True, 1.0):
            with self.assertRaises(ValueError, msg=repr(bad)):
                certify2.sites_of(bad)


class RecordTypes(unittest.TestCase):
    def test_plain_claim_is_accepted(self):
        self.assertEqual(certify2.record_type(CLAIM), 'claim')

    def test_second_moment_fields_need_leaf2(self):
        for k in ('a2', 'mu2', 'sg2'):
            with self.assertRaises(ValueError, msg=k):
                certify2.record_type(rec(type='leaf', **{k: [1, 1] if k == 'a2' else 1}))

    def test_leaf2_needs_one_a1_and_an_a2_range(self):
        with self.assertRaises(ValueError):
            certify2.record_type(rec(type='leaf2'))
        with self.assertRaises(ValueError):
            certify2.record_type(rec(type='leaf2', a2=[1, 2], range=[3, 4]))
        self.assertEqual(certify2.record_type(rec(type='leaf2', a2=[1, 2], range=[3, 3])), 'leaf2')

    def test_known_q_fields_do_not_mix_with_root_records(self):
        with self.assertRaises(ValueError):
            certify2.record_type(rec(type='leaf', Q=[1, -2, 1]))
        with self.assertRaises(ValueError):
            certify2.record_type({'type': 'qleaf', 'Q': [1, -2, 1], 'mask': 0})

    def test_a1_belongs_to_claim2(self):
        with self.assertRaises(ValueError):
            certify2.record_type(rec(A1=3))
        with self.assertRaises(ValueError):
            certify2.record_type(rec(type='claim2'))

    def test_ranges_are_ordered_integers(self):
        with self.assertRaises(ValueError):
            certify2.record_type(rec(range=[6, 5]))
        with self.assertRaises(ValueError):
            certify2.record_type(rec(range=[5.0, 5]))
        with self.assertRaises(ValueError):
            certify2.record_type(rec(mask=8))


class WholeRun(unittest.TestCase):
    def run_main(self, rows):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'x.jsonl')
            with open(p, 'w') as fh:
                for r in rows:
                    fh.write(json.dumps(r) + '\n')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = certify2.main([p])
        return rc, out.getvalue()

    def test_reversed_claim_fails_the_run(self):
        rc, out = self.run_main([rec(range=[6, 5])])
        self.assertEqual(rc, 1, out)

    def test_refuses_to_run_with_assertions_disabled(self):
        r = subprocess.run([sys.executable, '-O', '-c', 'import certify2'], cwd=CUTS, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('assertions', r.stderr)


if __name__ == '__main__':
    unittest.main()
