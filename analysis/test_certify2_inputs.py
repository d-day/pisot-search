"""certify2.py input checks: a record must be exactly one proof type, with exact integer fields.

Regression tests for the input defects found in ASTRA's checker-code review
(ASTRA's review report, which is not committed).  They need no certificate files.
Run: python3 -m unittest analysis.test_certify2_inputs
"""
import contextlib
import gzip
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


CLASSES = [[0, 0], [0, 1], [1, 0], [1, 1]]
LEAF = {'t': 16, 'case': 'B1', 'L': 2, 'mask': 0, 'type': 'leaf', 'cls': [0, 0], 'gst': {}, 'cuts': [],
        'counts': [16], 'wpos': {}, 'den': 1, 'lden': 1, 'x': [0] * 33, 'lam': {}, 'nu': [0, 0], 'range': [5, 5]}
GOOD_LEAVES = [dict(LEAF, cls=c, range=[65, 65], nu=[-1, 0], kap={'0': 1}) for c in CLASSES]


def rec(**kw):
    r = dict(CLAIM)
    r.update(kw)
    return r


class Integers(unittest.TestCase):
    def test_exact_integers_only(self):
        self.assertEqual(certify2.integer(7), 7)
        for bad in (1.0, True, '1', None, 2 ** 0.5):
            with self.assertRaisesRegex(ValueError, 'expected integer', msg=repr(bad)):
                certify2.integer(bad)

    def test_mask_is_three_bits(self):
        self.assertEqual(certify2.sites_of(0), [])
        self.assertEqual(certify2.sites_of(7), [1, 2, 3])
        for bad, why in ((8, 'invalid mask'), (-1, 'invalid mask'), (True, 'expected integer'), (1.0, 'expected integer')):
            with self.assertRaisesRegex(ValueError, why, msg=repr(bad)):
                certify2.sites_of(bad)


class RecordTypes(unittest.TestCase):
    def test_plain_claim_is_accepted(self):
        self.assertEqual(certify2.record_type(CLAIM), 'claim')

    def test_second_moment_fields_need_leaf2(self):
        for k in ('a2', 'mu2', 'sg2'):
            with self.assertRaisesRegex(ValueError, 'require leaf2', msg=k):
                certify2.record_type(rec(type='leaf', **{k: [1, 1] if k == 'a2' else 1}))

    def test_leaf2_needs_one_a1_and_an_a2_range(self):
        with self.assertRaisesRegex(ValueError, 'leaf2 needs one A_1'):
            certify2.record_type(rec(type='leaf2'))
        with self.assertRaisesRegex(ValueError, 'leaf2 needs one A_1'):
            certify2.record_type(rec(type='leaf2', a2=[1, 2], range=[3, 4]))
        self.assertEqual(certify2.record_type(rec(type='leaf2', a2=[1, 2], range=[3, 3])), 'leaf2')

    def test_known_q_fields_do_not_mix_with_root_records(self):
        with self.assertRaisesRegex(ValueError, 'invalid root record'):
            certify2.record_type(rec(type='leaf', Q=[1, -2, 1]))
        with self.assertRaisesRegex(ValueError, 'expected a known-Q record'):
            certify2.record_type({'type': 'qleaf', 'Q': [1, -2, 1], 'mask': 0})

    def test_a1_belongs_to_claim2(self):
        with self.assertRaisesRegex(ValueError, 'A1 belongs to claim2'):
            certify2.record_type(rec(A1=3))
        with self.assertRaises(ValueError):
            certify2.record_type(rec(type='claim2'))

    def test_ranges_are_ordered_integers(self):
        with self.assertRaisesRegex(ValueError, 'reversed range'):
            certify2.record_type(rec(range=[6, 5]))
        with self.assertRaisesRegex(ValueError, 'expected integer'):
            certify2.record_type(rec(range=[5.0, 5]))
        with self.assertRaisesRegex(ValueError, 'invalid mask'):
            certify2.record_type(rec(mask=8))


class Fields(unittest.TestCase):
    def test_unknown_fields_are_refused(self):
        for k in ('kapp', 'foo', 'Mask'):
            with self.assertRaisesRegex(ValueError, 'unknown field', msg=k):
                certify2.record_type(rec(**{k: 1}))

    def test_every_integer_in_lists_and_dicts_is_checked(self):
        for k, bad in (('cls', [0.0, 0]), ('cls', [False, False]), ('counts', [1.5]), ('x', [None]), ('nu', ['1', 0])):
            with self.assertRaisesRegex(ValueError, 'expected integer', msg=k):
                certify2.record_type(rec(type='leaf', **{k: bad}))
        for k in ('wpos', 'lam', 'kap'):
            with self.assertRaisesRegex(ValueError, 'expected integer', msg=k):
                certify2.record_type(rec(type='leaf', **{k: {'1': 1.0}}))
        with self.assertRaisesRegex(ValueError, 'expected integer'):
            certify2.record_type({'type': 'qleaf', 'Q': [1, 1.5], 't': 2})


class Reading(unittest.TestCase):
    """gzip files are read as the Rust checkers read them: whole members only."""

    def lines(self, data, name='x.jsonl.gz'):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, name)
            with open(p, 'wb') as fh:
                fh.write(data)
            return list(certify2.strict_lines(p))

    def test_plain_and_concatenated_members_are_read(self):
        a, b = gzip.compress(b'one\ntwo\n'), gzip.compress(b'three')
        self.assertEqual(self.lines(a), ['one\n', 'two\n'])
        self.assertEqual(self.lines(a + b), ['one\n', 'two\n', 'three'])
        self.assertEqual(self.lines(b''), [])

    def test_trailing_bytes_and_truncation_are_errors(self):
        a = gzip.compress(b'one\n')
        for name, data in (('zeros', a + b'\0\0\0'), ('garbage', a + b'junk'), ('truncated', a[:-5]),
                           ('cut', gzip.compress(b'one\n' * 1000)[:20])):
            with self.assertRaises(ValueError, msg=name):
                self.lines(data)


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
        self.assertIn('reversed range', out)

    def test_good_leaves_and_their_claim_pass_the_run(self):
        rc, out = self.run_main(GOOD_LEAVES + [rec(range=[65, 65])])
        self.assertEqual(rc, 0, out)
        self.assertIn('all certificates passed', out)

    def test_edge_leaf_fails_the_run(self):
        # nu_y * b1 = -2^63: not a certificate for A1 = 5, so the claim must stay uncovered
        edge = [dict(LEAF, cls=c, nu=[-(1 << 58), 0], kap={'1': 1 << 58}) for c in CLASSES]
        rc, out = self.run_main(GOOD_LEAVES + edge + [rec()])
        self.assertEqual(rc, 1, out)
        self.assertIn('4 failed', out)
        self.assertNotIn('all certificates passed', out)

    def test_empty_record_file_fails_the_run(self):
        rc, out = self.run_main([])
        self.assertEqual(rc, 1, out)
        self.assertIn('NOTHING CHECKED', out)
        self.assertNotIn('all certificates passed', out)

    def test_a_leaf_with_an_unknown_field_fails_the_run(self):
        rc, out = self.run_main(GOOD_LEAVES + [dict(LEAF, cls=[0, 0], kapp={'0': 1}), rec(range=[65, 65])])
        self.assertEqual(rc, 1, out)
        self.assertIn('unknown field', out)

    def test_leaf_with_float_field_fails_the_run(self):
        rc, out = self.run_main([dict(LEAF, den=1.0)])
        self.assertEqual(rc, 1, out)
        self.assertIn('FAIL', out)

    def test_recheck_of_an_empty_folder_fails(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, os.path.join(CUTS, 'recheck.py'), d, '1'], cwd=CUTS,
                               capture_output=True, text=True)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('NOTHING CHECKED', r.stdout)
        self.assertNotIn('all certificates passed', r.stdout)

    def test_refuses_to_run_with_assertions_disabled(self):
        r = subprocess.run([sys.executable, '-O', '-c', 'import certify2'], cwd=CUTS, capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('assertions', r.stderr)


if __name__ == '__main__':
    unittest.main()
