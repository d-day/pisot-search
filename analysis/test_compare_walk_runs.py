"""Tests for analysis/astra/compare_walk_runs.py: python3 -m unittest discover -s analysis -p test_compare_walk_runs.py"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'astra'))
import compare_walk_runs as cw  # noqa: E402

TRACE = [{'cap': 2000, 'ret': [1, 2001, 12], 'complete': False, 'candidates': None, 'candidates_sha256': None}]


def line(Q, **kw):
    r = {'case': 'B', 't': 13, 'delta': 1, 'L': 4, 'Q': Q, 'known': 'EMPTY', 'status': 'EMPTY', 'method': 'lll',
         'bb_nodes': 100, 'leaves': 0, 'search_complete': True, 'prefixes': None, 'pisot_solutions': [],
         'sec': 2.0, 'stage_sec': {'walk': 1.0, 'lll': 1.0}, 'walk_trace': TRACE}
    r.update(kw)
    return r


def fast(r, **kw):
    out = dict(r, walk={'engine': 'fast', 'calls': 1, 'fallbacks': 0, 'prefixes': 2001, 'sec': 0.2})
    out['stage_sec'] = {'walk': 0.25, 'lll': 1.0}
    out['sec'] = 1.25
    out.update(kw)
    return out


class CompareRuns(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def write(self, name, rows):
        os.makedirs(os.path.join(self.d, name))
        with open(os.path.join(self.d, name, 'survivors.jsonl'), 'w') as f:
            for r in rows:
                f.write(json.dumps(r) + '\n')
        return os.path.join(self.d, name)

    def run_main(self, a, b):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cw.main([a, b])
        return rc, buf.getvalue()

    def test_identical_runs_pass_and_give_the_speed(self):
        ref = [line([4, -1, 2]), line([4, -1, 3], case='A', stage_sec={'walk': 3.0})]
        a = self.write('ref', ref)
        b = self.write('fast', [fast(r) for r in ref])
        rc, out = self.run_main(a, b)
        self.assertEqual(rc, 0, out)
        self.assertIn('SAME', out)
        rep = cw.compare(a, b)
        self.assertEqual(rep['speed']['walk_sec'], [4.0, 0.5])
        self.assertEqual(rep['speed']['walk_ratio'], 8.0)
        self.assertEqual(rep['speed']['per_survivor_walk_ratio'], {'n': 2, 'median': 12.0, 'p95': 12.0})
        self.assertEqual(sorted(rep['speed']['cells']), ['A13.1.4', 'B13.1.4'])

    def test_one_differing_field_fails(self):
        ref = [line([4, -1, 2]), line([4, -1, 3])]
        other = dict(TRACE[0], candidates_sha256='0' * 64)
        a = self.write('ref', ref)
        b = self.write('fast', [fast(ref[0]), fast(ref[1], walk_trace=[other])])
        rc, out = self.run_main(a, b)
        self.assertEqual(rc, 1)
        rep = cw.compare(a, b)
        self.assertEqual([sorted(d['fields']) for d in rep['differences']], [['walk_trace']])
        self.assertIn('DIFFERENT', out)

    def test_a_missing_key_fails(self):
        ref = [line([4, -1, 2]), line([4, -1, 3])]
        a = self.write('ref', ref)
        b = self.write('fast', [fast(ref[0])])
        self.assertEqual(self.run_main(a, b)[0], 1)
        rep = cw.compare(a, b)
        self.assertEqual(rep['only_in_ref'], [['B', 13, 1, 4, [4, -1, 3]]])
        self.assertEqual(rep['only_in_fast'], [])

    def test_a_fallback_or_the_wrong_engine_fails(self):
        ref = [line([4, -1, 2])]
        a = self.write('ref', ref)
        r = fast(ref[0])
        r['walk'] = dict(r['walk'], fallbacks=1)
        self.assertEqual(self.run_main(a, self.write('fb', [r]))[0], 1)
        self.assertEqual(len(cw.compare(a, os.path.join(self.d, 'fb'))['fallbacks']), 1)
        self.assertEqual(self.run_main(a, self.write('py', ref))[0], 1)       # no 'walk': not the fast walk
        self.assertEqual(len(cw.compare(a, os.path.join(self.d, 'py'))['fast_not_fast']), 1)

    def test_files_duplicates_and_seconds_do_not_count_as_differences(self):
        ref = [line([4, -1, 2]), line([4, -1, 2], status='ERROR')]      # a resumed run: the first line counts
        a = self.write('ref', ref)
        b = self.write('fast', [fast(ref[0], sec=9.0)])
        rep = cw.compare(os.path.join(a, 'survivors.jsonl'), b)
        self.assertTrue(rep['ok'], rep)
        self.assertEqual(rep['duplicates'], [1, 0])


if __name__ == '__main__':
    unittest.main()
