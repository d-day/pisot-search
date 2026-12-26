"""Regression tests for certificate record types in the Python checker."""
import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

CUTS = os.path.join(os.path.dirname(__file__), 'root_coordinate_cuts')
sys.path.insert(0, CUTS)
import certify2  # noqa: E402


class CertificateRecordTypes(unittest.TestCase):
    def setUp(self):
        self.level2 = dict(
            type='leaf2', t=4, case='A0', L=1, mask=0, cls=[1, 1],
            cuts=['s1'], counts=[4, 0], gst={}, wpos={}, range=[5, 5],
            a2=[12, 12], den=1, lden=1, lam={}, nu=[0, 0], x=[0] * 9,
            mu2=0, sg2=1,
        )

    def test_level2_cannot_be_relabelled_as_level1(self):
        self.assertLess(certify2.check_leaf(self.level2), 0)
        widened = copy.deepcopy(self.level2)
        widened['a2'] = [12, 13]
        with self.assertRaises(AssertionError):
            certify2.check_leaf(widened)
        self.level2['type'] = 'leaf'
        with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False) as f:
            json.dump(self.level2, f)
            f.write('\n')
            path = f.name
        try:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(certify2.main([path]), 1)
            self.assertIn('level-2 fields require leaf2', output.getvalue())
        finally:
            os.unlink(path)

    def test_mixed_modes_and_missing_fields_are_rejected(self):
        for changes in (
            {'type': 'leaf', 'Q': [1, 2]},
            {'type': 'leaf2', 'Q': [1, 2]},
            {'type': 'qleaf'},
            {'type': 'qleaf', 'Q': [1, 2]},
        ):
            record = dict(self.level2, **changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                certify2.leaf_bound(record)
        record = dict(self.level2)
        del record['mu2']
        with self.assertRaises(ValueError):
            certify2.leaf_bound(record)

    def test_relabelled_level2_records_cannot_cover_a_claim(self):
        records = []
        for i in range(2):
            for j in range(2):
                records.append(dict(
                    type='leaf', t=4, case='A0', L=1, mask=4, cls=[i, j],
                    cuts=['s3'], counts=[3, 0], gst={}, wpos={}, range=[4, 4],
                    a2=[8, 8], den=1, lden=1, lam={}, nu=[0, 0],
                    x=[0] * 8, mu2=1, sg2=0,
                ))
        records.append(dict(type='claim', t=4, case='A0', L=1, mask=4, range=[4, 4]))
        with tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False) as f:
            for record in records:
                f.write(json.dumps(record) + '\n')
            path = f.name
        try:
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(certify2.main([path]), 1)
            self.assertIn('4 failed', output.getvalue())
            self.assertIn('UNCOVERED', output.getvalue())
        finally:
            os.unlink(path)

    def test_optimized_python_refuses_to_check(self):
        result = subprocess.run(
            [sys.executable, '-O', os.path.join(CUTS, 'certify2.py'), 'unused'],
            capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('requires assertions', result.stdout)


if __name__ == '__main__':
    unittest.main()
