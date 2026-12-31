"""Synthetic folders for check_indep_outputs.py: one that passes and one per failure."""
import contextlib
import gzip
import io
import json
from pathlib import Path
import tempfile
import unittest

import check_indep_outputs as check

CERT = 'root_t15_A0_L7_m0_c00_1_2.jsonl'
CERT2 = 'root_t15_B1_L9_m3_c00_1_2.jsonl.gz'


def lines(*rows):
    return ''.join(json.dumps(r) + '\n' for r in rows).encode()


def claim(case='A0', L=7, mask=0, t=15):
    return dict(type='claim', t=t, case=case, L=L, mask=mask, range=[1, 2])


def detail(case='A0', L=7, mask=0, **change):
    d = dict(key=[15, case, L, mask], checked=2, claims=1, files=1, failed=0,
             uncovered=0, errors=[], complete=True)
    d.update(change)
    return d


class Check(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / 'data'
        self.out = Path(tmp.name) / 'out'
        self.data.mkdir()
        self.out.mkdir()
        certs = lines({'type': 'split'}, {'type': 'leaf'}, {'type': 'leaf2'})
        (self.data / CERT).write_bytes(certs)
        (self.data / CERT2).write_bytes(gzip.compress(certs))
        self.claims(claim(), claim('B1', 9, 3))
        self.detail(detail())
        self.detail(detail('B1', 9, 3))

    def claims(self, *rows):
        (self.data / 'claims.jsonl').write_bytes(lines(*rows))

    def detail(self, d):
        (self.out / ('detail-%s-%s-%s-%s.json' % tuple(d['key']))).write_text(json.dumps(d))

    def run_check(self, *extra):
        text = io.StringIO()
        with contextlib.redirect_stdout(text):
            code = check.main(['--out', str(self.out), '--data', str(self.data), '--t', '15',
                               '--expect-claims', '2', '--expect-groups', '2',
                               '--expect-certs', '4', *extra])
        return code, text.getvalue()

    def fails(self, name):
        code, text = self.run_check()
        self.assertEqual(code, 1, text)
        self.assertIn('FAIL %s:' % name, text)
        self.assertTrue(text.endswith('RESULT: FAIL\n'), text)

    def test_pass(self):
        code, text = self.run_check()
        self.assertEqual(code, 0, text)
        self.assertTrue(text.endswith('RESULT: PASS\n'), text)
        self.assertEqual(text.count('SHA256 '), 5)

    def test_pass_in_one_subfolder(self):
        sub = self.data / 'sub'
        sub.mkdir()
        for p in list(self.data.iterdir()):
            if p != sub:
                p.rename(sub / p.name)
        code, text = self.run_check()
        self.assertEqual(code, 0, text)

    def test_missing_claims(self):
        self.claims(claim())
        self.fails('data-claims')

    def test_claim_moved_between_groups(self):
        self.claims(claim(), dict(claim(), range=[3, 4]))
        self.fails('group-claims')

    def test_duplicate_claim_row(self):
        self.claims(claim(), claim())
        self.fails('data-claims')

    def test_gz_claim_file(self):
        (self.data / 'claims2.jsonl.gz').write_bytes(gzip.compress(lines(claim())))
        self.fails('data-claims')

    def test_subfolder_claims(self):
        (self.data / 'sub').mkdir()
        (self.data / 'sub' / 'claims.jsonl').write_bytes(lines(claim()))
        self.fails('data-claims')

    def test_string_t(self):
        self.claims(claim(), claim('B1', 9, 3), claim(t='15'))
        self.fails('data-claims')

    def test_duplicate_stem(self):
        (self.data / (CERT + '.gz')).write_bytes(gzip.compress((self.data / CERT).read_bytes()))
        self.fails('duplicate-stems')

    def test_zero_groups(self):
        for p in self.out.iterdir():
            p.unlink()
        self.fails('group-count')

    def test_uncovered(self):
        self.detail(detail(uncovered=1))
        self.fails('details')

    def test_group_without_claims(self):
        self.detail(detail(claims=0))
        self.fails('details')

    def test_missing_certificate(self):
        (self.data / CERT).write_bytes(lines({'type': 'leaf'}))
        self.fails('data-certs')

    def test_outputs_only(self):
        (self.data / CERT).unlink()
        code, text = self.run_check('--outputs-only')
        self.assertEqual(code, 0, text)
        self.assertIn('NOT checked', text)


if __name__ == '__main__':
    unittest.main()
