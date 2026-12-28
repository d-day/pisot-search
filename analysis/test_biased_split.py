"""Checks for biased range splitting and geometric E2 initial chunks (Flowline 3/4).

Run: python3 -m unittest analysis.test_biased_split -v
"""
from fractions import Fraction
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
CC = shutil.which('gcc') or shutil.which('cc')

try:
    import q_search as q
    import worker
except ImportError as e:   # sympy / mpmath missing
    raise unittest.SkipTest(str(e))


class BiasedSplitUnitTest(unittest.TestCase):
    def test_settings_defaults_and_bounds(self):
        self.assertEqual(q.split_bias_pct({}), 50)
        for raw, want in (('10', 10), ('25', 25), ('50', 50), ('90', 90),
                          ('9', 50), ('91', 50), ('0', 50), ('-5', 50), ('abc', 50)):
            self.assertEqual(q.split_bias_pct({'PISOT_SPLIT_BIAS_PCT': raw}), want, raw)
        self.assertFalse(q.init_e2_geo_enabled({}))
        self.assertFalse(q.init_e2_geo_enabled({'PISOT_INIT_E2_GEO': '0'}))
        self.assertTrue(q.init_e2_geo_enabled({'PISOT_INIT_E2_GEO': '1'}))

    def test_biased_split_partitions_exact_intervals(self):
        ceil = Fraction(22)
        for bias in (10, 25, 33, 50, 75, 90):
            # Test across every width from 2 to 40, plus [1, 1000]
            for hi in list(range(2, 41)) + [1000]:
                spec = [[5, 5], [1, hi], [1, 4]]
                a, b = q._split_spec(spec, 12, 2, ceil, depth=6, bias_pct=bias)
                self.assertEqual(a[1][0], 1)
                self.assertEqual(b[1][1], hi)
                self.assertEqual(a[1][1] + 1, b[1][0])
                self.assertLessEqual(a[1][0], a[1][1])
                self.assertLessEqual(b[1][0], b[1][1])
            # Bias 25 cuts much lower than bias 50 on a wide range
            a25, _ = q._split_spec([[5, 5], [1, 1001], [1, 4]], 12, 2, ceil, depth=6, bias_pct=25)
            a50, _ = q._split_spec([[5, 5], [1, 1001], [1, 4]], 12, 2, ceil, depth=6, bias_pct=50)
            self.assertEqual(a25[1][1], 251)
            self.assertEqual(a50[1][1], 501)

    def test_e2_chunks_exact_partition_and_geo_shape(self):
        for e2max in (10, 64, 512, 4096):
            for e2_top in (1, 7, 16, 100, e2max):
                top = min(e2_top, e2max)
                for geo in (False, True):
                    chunks = q.e2_chunks(top, e2max, geo=geo)
                    pts = []
                    for lo, hi in chunks:
                        self.assertLessEqual(lo, hi)
                        pts.extend(range(lo, hi + 1))
                    self.assertEqual(pts, list(range(1, top + 1)))
        # Geometric chunks start narrower and grow monotonically, collapsing sparse top half
        geo_c = q.e2_chunks(4096, 4096, geo=True)
        uni_c = q.e2_chunks(4096, 4096, geo=False)
        self.assertLess(len(geo_c), len(uni_c))
        widths = [hi - lo + 1 for lo, hi in geo_c]
        self.assertLess(widths[0], uni_c[0][1] - uni_c[0][0] + 1)
        self.assertGreater(widths[-1], widths[0])

    def test_shared_run_env_guards_split_settings(self):
        class FakeQ:
            def __init__(self):
                self.blobs = {}
            def put_blob_once(self, name, body):
                if name in self.blobs:
                    return False
                self.blobs[name] = body
                return True
            def get_blob(self, name):
                return self.blobs.get(name)

        fq = FakeQ()
        self.assertIsNone(worker.check_shared_run_env(
            fq, 'r1', env={'PISOT_SPLIT_BIAS_PCT': '25', 'PISOT_INIT_E2_GEO': '1'}))
        # Same settings match
        self.assertIsNone(worker.check_shared_run_env(
            fq, 'r1', env={'PISOT_SPLIT_BIAS_PCT': '25', 'PISOT_INIT_E2_GEO': '1'}))
        # Mismatch refused
        err = worker.check_shared_run_env(fq, 'r1', env={})
        self.assertIsNotNone(err)
        self.assertIn('split_bias_pct', err)


@unittest.skipUnless(CC, 'needs a C compiler')
class BiasedSplitParityTest(unittest.TestCase):
    def test_biased_geo_matches_default_on_t9(self):
        with tempfile.TemporaryDirectory() as tmp:
            pipe = os.path.join(tmp, 'repo', 'muse-resume', 'pipeline')
            os.makedirs(pipe)
            for name in os.listdir(PIPE):
                if name.endswith(('.py', '.json', '.c')):
                    shutil.copy(os.path.join(PIPE, name), pipe)
            subprocess.run([CC, '-O2', '-o', os.path.join(pipe, 'enum_q'),
                            os.path.join(pipe, 'enum_q.c'), '-lm'], check=True)
            skip = [[c, 9, d, L] for c in 'AB' for d in (0, 1) for L in range(2, 61)
                    if (c, d, L) != ('B', 1, 4)]
            excl = os.path.join(tmp, 'exclusions.json')
            with open(excl, 'w') as f:
                json.dump({'version': 1, 'trace_k': 2, 'exclude': skip}, f)

            def _run(name, extra_env):
                d = os.path.join(tmp, name)
                os.makedirs(d)
                env = dict(os.environ, PISOT_RECERTIFY='0', PISOT_EXCLUSIONS=excl,
                           PISOT_SHADOW_LEDGER_PATH=os.path.join(d, 'shadow.jsonl'),
                           **extra_env)
                p = subprocess.run(
                    [sys.executable, 'worker.py', '--t-min', '9', '--t-max', '9',
                     '--caps-mode', 'certified', '--workers', '4',
                     '--ckpt-dir', os.path.join(d, 'ck'),
                     '--results-file', os.path.join(d, 'r.jsonl')],
                    env=env, cwd=pipe, capture_output=True, text=True, timeout=300)
                self.assertEqual(p.returncode, 0, (p.stdout + p.stderr)[-2000:])
                with open(os.path.join(d, 'r.jsonl')) as f:
                    rows = [json.loads(x) for x in f]
                with open(os.path.join(d, 'shadow.jsonl')) as f:
                    ev = [json.loads(x) for x in f]
                res = {(r['case'], r['t'], r['delta'], r['L']):
                       (r['Q_count'], r['stats'],
                        sorted(json.dumps(s['Q']) for s in r['survivors']))
                       for r in rows}
                return res, ev

            base, _ = _run('default', {})
            geo, ev = _run('biased_geo', {
                'PISOT_SPLIT_BIAS_PCT': '25',
                'PISOT_INIT_E2_GEO': '1',
            })
            self.assertEqual(geo, base)
            end = [e for e in ev if e['event'] == 'run_end'][-1]
            self.assertEqual(end.get('split_bias_pct'), 25)
            self.assertTrue(end.get('init_e2_geo'))


if __name__ == '__main__':
    unittest.main()
