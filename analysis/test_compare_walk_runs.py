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

    def test_files_and_seconds_do_not_count_as_differences(self):
        ref = [line([4, -1, 2])]
        a = self.write('ref', ref)
        b = self.write('fast', [fast(ref[0], sec=9.0)])
        rep = cw.compare(os.path.join(a, 'survivors.jsonl'), b)
        self.assertTrue(rep['ok'], rep)
        self.assertEqual(rep['duplicates'], [0, 0])


def bad_json(p, text):
    with open(p, 'w') as f:
        f.write(text)


class StrictChecks(unittest.TestCase):
    """Each way a comparison used to pass by omission now fails, and says which check failed."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.ref = [line([4, -1, 2]), line([4, -1, 3])]

    def write(self, name, rows):
        os.makedirs(os.path.join(self.d, name))
        with open(os.path.join(self.d, name, 'survivors.jsonl'), 'w') as f:
            for r in rows:
                f.write(json.dumps(r) + '\n')
        return os.path.join(self.d, name)

    def manifest(self, rows, name='manifest.jsonl'):
        p = os.path.join(self.d, name)
        with open(p, 'w') as f:
            for r in rows:
                f.write(json.dumps({k: r[k] for k in ('case', 't', 'delta', 'L', 'Q')}) + '\n')
        return p

    def run_main(self, args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cw.main(args)
        return rc, buf.getvalue()

    def pair(self, ref_rows=None, fast_rows=None):
        ref_rows = self.ref if ref_rows is None else ref_rows
        fast_rows = [fast(r) for r in self.ref] if fast_rows is None else fast_rows
        return self.write('ref', ref_rows), self.write('fast', fast_rows)

    def assert_fails(self, a, b, name, extra=(), count=None):
        rc, out = self.run_main([a, b, *extra])
        self.assertEqual(rc, 1, out)
        rep = cw.compare(a, b, *([extra[1]] if extra and extra[0] == '--manifest' else []))
        self.assertIn(name, rep['failures'], rep['failures'])
        if count is not None:
            self.assertEqual(rep['failures'][name], count)
        self.assertIn('DIFFERENT', out)
        self.assertIn(name, out)
        return rep

    # ---- the passing case ----
    def test_complete_matching_runs_pass_with_and_without_manifest(self):
        a, b = self.pair()
        rc, out = self.run_main([a, b])
        self.assertEqual(rc, 0, out)
        self.assertIn('coverage was NOT checked', out)              # said loudly when no manifest is given
        m = self.manifest(self.ref)
        rc, out = self.run_main([a, b, '--manifest', m])
        self.assertEqual(rc, 0, out)
        self.assertNotIn('coverage was NOT checked', out)
        self.assertEqual(cw.compare(a, b, m)['failures'], {})

    def test_a_reference_line_with_a_python_walk_block_is_fine(self):
        a, b = self.pair([dict(r, walk={'engine': 'python'}) for r in self.ref])
        self.assertEqual(self.run_main([a, b])[0], 0)

    def test_a_trace_with_a_raised_entry_is_well_formed(self):
        raised = [{'cap': 2000, 'raised': ['ValueError', 'boom']}] + TRACE
        ref = [line([4, -1, 2], walk_trace=raised)]
        # the fast walk counts the raising call too, but adds no prefixes for it
        fr = [fast(ref[0], walk={'engine': 'fast', 'calls': 2, 'fallbacks': 0, 'prefixes': 2001, 'sec': 0.2})]
        a, b = self.pair(ref, fr)
        self.assertEqual(self.run_main([a, b])[0], 0)

    # ---- walk_trace ----
    def test_a_missing_trace_on_one_side_fails(self):
        for side in ('ref', 'fast'):
            ref = [dict(self.ref[0]), self.ref[1]]
            fr = [fast(r) for r in self.ref]
            (ref if side == 'ref' else fr)[0].pop('walk_trace')
            d = tempfile.mkdtemp()
            self.d = d
            a, b = self.pair(ref, fr)
            rep = self.assert_fails(a, b, 'trace_problems', count=1)
            self.assertEqual(len(rep['trace_problems'][side]), 1)
            self.assertIn('walk_trace', rep['differences'][0]['fields'])   # and it is a difference too

    def test_missing_traces_on_both_sides_fail_unless_allowed(self):
        ref = [{k: v for k, v in r.items() if k != 'walk_trace'} for r in self.ref]
        fr = [fast(r) for r in ref]
        a, b = self.pair(ref, fr)
        rep = self.assert_fails(a, b, 'trace_problems', count=4)
        self.assertEqual(rep['differences'], [])                       # the fields agree: only the strict check fails
        rc, out = self.run_main([a, b, '--allow-missing-trace'])
        self.assertEqual(rc, 0, out)
        self.assertIn('Not acceptable for a proof-grade comparison', out)

    def test_an_empty_trace_fails(self):
        ref = [dict(r, walk_trace=[]) for r in self.ref]
        empty_walk = {'engine': 'fast', 'calls': 0, 'fallbacks': 0, 'prefixes': 0, 'sec': 0.0}
        a, b = self.pair(ref, [fast(r, walk=empty_walk) for r in ref])
        rep = self.assert_fails(a, b, 'trace_problems', count=4)
        self.assertIn('empty', rep['trace_problems']['ref'][0]['problems'][0])
        self.assertEqual(self.run_main([a, b, '--allow-missing-trace'])[0], 0)

    def test_a_trace_error_entry_fails(self):
        bad = [dict(TRACE[0], trace_error="KeyError('x')")]
        ref = [dict(r, walk_trace=bad) for r in self.ref]
        a, b = self.pair(ref, [fast(r) for r in ref])
        rep = self.assert_fails(a, b, 'trace_problems', count=4)
        self.assertIn('trace_error', rep['trace_problems']['fast'][0]['problems'][0])

    def test_malformed_entries_fail(self):
        cases = {'not a list': 'nope', 'entry not an object': [1],
                 'no ret': [{'cap': 2000, 'complete': False, 'candidates': None, 'candidates_sha256': None}],
                 'ret as text': [dict(TRACE[0], ret='(1, 2)')],
                 'ret too short': [dict(TRACE[0], ret=[1, 2])],
                 'no cap': [{k: v for k, v in TRACE[0].items() if k != 'cap'}],
                 'bad hash': [dict(TRACE[0], candidates=3, candidates_sha256='abc')],
                 'count without hash': [dict(TRACE[0], candidates=3)],
                 'raised not a pair': [{'cap': 2000, 'raised': 'boom'}]}
        for name, tr in cases.items():
            self.d = tempfile.mkdtemp()
            ref = [dict(self.ref[0], walk_trace=tr)]
            a, b = self.pair(ref, [fast(r) for r in ref])
            with self.subTest(name):
                self.assert_fails(a, b, 'trace_problems', count=2)

    # ---- engines ----
    def test_a_reference_line_that_ran_the_fast_walk_fails(self):
        ref = [dict(self.ref[0], walk={'engine': 'fast', 'calls': 1, 'fallbacks': 0, 'prefixes': 2001, 'sec': 0.1}),
               self.ref[1]]
        a, b = self.pair(ref)
        rep = self.assert_fails(a, b, 'ref_wrong_engine', count=1)
        self.assertEqual(rep['ref_wrong_engine'][0]['engine'], 'fast')

    def test_a_fast_line_with_fallbacks_or_another_engine_fails(self):
        fr = [fast(r) for r in self.ref]
        fr[0]['walk'] = dict(fr[0]['walk'], fallbacks=2)
        a, b = self.pair(fast_rows=fr)
        self.assert_fails(a, b, 'fallbacks', count=1)
        fr = [fast(r) for r in self.ref]
        fr[1]['walk'] = dict(fr[1]['walk'], engine='python')
        self.d = tempfile.mkdtemp()
        a, b = self.pair(fast_rows=fr)
        self.assert_fails(a, b, 'fast_not_fast', count=1)
        fr = [fast(r) for r in self.ref]
        del fr[0]['walk']['fallbacks']                                 # an absent counter proves nothing
        self.d = tempfile.mkdtemp()
        a, b = self.pair(fast_rows=fr)
        self.assert_fails(a, b, 'fallbacks', count=1)

    # ---- keys ----
    def test_duplicate_keys_fail_on_either_side(self):
        a, b = self.pair(self.ref + [dict(self.ref[0], status='ERROR')])
        rep = self.assert_fails(a, b, 'duplicate_keys')
        self.assertEqual(rep['duplicates'], [1, 0])
        self.assertEqual(rep['duplicate_keys']['ref'], [['B', 13, 1, 4, [4, -1, 2]]])
        self.d = tempfile.mkdtemp()
        fr = [fast(r) for r in self.ref]
        a, b = self.pair(fast_rows=fr + [fr[1]])
        rep = self.assert_fails(a, b, 'duplicate_keys')
        self.assertEqual(rep['duplicates'], [0, 1])

    def test_a_key_on_one_side_only_fails_either_way(self):
        a, b = self.pair(fast_rows=[fast(self.ref[0])])
        self.assert_fails(a, b, 'only_in_ref', count=1)
        self.d = tempfile.mkdtemp()
        a, b = self.pair(self.ref[:1])
        self.assert_fails(a, b, 'only_in_fast', count=1)

    def test_error_lines_fail_even_when_both_sides_agree(self):
        ref = [dict(r, status='ERROR') for r in self.ref]
        a, b = self.pair(ref, [fast(r) for r in ref])
        rep = self.assert_fails(a, b, 'error_lines', count=4)
        self.assertEqual(rep['differences'], [])

    def test_a_lost_control_fails_even_when_both_walks_agree(self):
        # known FOUND, both walks say EMPTY: the comparison alone would call that SAME.
        ref = [dict(self.ref[0], known='FOUND'), self.ref[1]]
        a, b = self.pair(ref, [fast(r) for r in ref])
        rep = self.assert_fails(a, b, 'known_answer', count=2)
        self.assertEqual(rep['differences'], [])

    def test_known_found_that_is_still_undecided_fails(self):
        ref = [dict(self.ref[0], known='FOUND', status='BUDGET_EXCEEDED'), self.ref[1]]
        a, b = self.pair(ref, [fast(r) for r in ref])
        self.assert_fails(a, b, 'known_answer', count=2)

    def test_known_empty_that_is_found_fails_on_one_side(self):
        fr = [fast(self.ref[0], status='FOUND'), fast(self.ref[1])]
        a, b = self.pair(fast_rows=fr)
        rep = self.assert_fails(a, b, 'known_answer', count=1)
        self.assertEqual(rep['known_answer']['ref'], [])

    def test_known_empty_that_stays_undecided_is_not_a_failure(self):
        ref = [dict(r, status='BUDGET_EXCEEDED') for r in self.ref]
        a, b = self.pair(ref, [fast(r) for r in ref])
        self.assertTrue(cw.compare(a, b)['ok'])

    def test_a_found_control_that_is_found_by_both_passes(self):
        ref = [dict(r, known='FOUND', status='FOUND') for r in self.ref]
        a, b = self.pair(ref, [fast(r) for r in ref])
        self.assertTrue(cw.compare(a, b)['ok'])

    # ---- compared fields ----
    def test_search_complete_is_compared(self):
        fr = [fast(self.ref[0]), fast(self.ref[1], search_complete=False)]
        a, b = self.pair(fast_rows=fr)
        rep = self.assert_fails(a, b, 'differences', count=1)
        self.assertEqual(rep['differences'][0]['fields'], {'search_complete': [True, False]})

    # ---- manifest ----
    def test_manifest_with_a_key_missing_from_both_runs_fails(self):
        a, b = self.pair()
        m = self.manifest(self.ref + [line([4, -1, 9])])
        rep = self.assert_fails(a, b, 'manifest', extra=('--manifest', m), count=2)
        self.assertEqual(rep['manifest']['missing'], {'ref': [['B', 13, 1, 4, [4, -1, 9]]],
                                                      'fast': [['B', 13, 1, 4, [4, -1, 9]]]})

    def test_manifest_missing_a_key_both_runs_have_fails(self):
        a, b = self.pair()
        m = self.manifest(self.ref[:1])
        rep = self.assert_fails(a, b, 'manifest', extra=('--manifest', m), count=2)
        self.assertEqual(rep['manifest']['extra']['ref'], [['B', 13, 1, 4, [4, -1, 3]]])

    def test_manifest_with_repeated_lines_counts_them_once(self):
        a, b = self.pair()
        m = self.manifest(self.ref + self.ref[:1])          # as recert_results_2026-12-22.jsonl does
        rep = cw.compare(a, b, m)
        self.assertEqual(rep['failures'], {})
        self.assertEqual((rep['manifest']['keys'], rep['manifest']['repeated_lines']), (2, 1))

    def test_a_bad_survivor_line_names_the_file_and_line(self):
        a, b = self.pair()
        p = os.path.join(self.d, 'bad.jsonl')
        bad_json(p, json.dumps(line([4, -1, 2])) + '\n{"case": "B"}\n')
        with self.assertRaises(SystemExit) as cm:
            cw.compare(a, b, p)
        self.assertIn('line 2', str(cm.exception))

    # ---- cross-checks ----
    def test_walk_calls_that_do_not_match_the_trace_fail(self):
        fr = [fast(r) for r in self.ref]
        fr[0]['walk'] = dict(fr[0]['walk'], calls=2)
        a, b = self.pair(fast_rows=fr)
        rep = self.assert_fails(a, b, 'cross_check', count=1)
        self.assertEqual(rep['cross_check'][0]['side'], 'fast')
        self.assertIn('walk.calls 2 != 1', rep['cross_check'][0]['problems'][0])

    def test_walk_prefixes_that_do_not_match_the_trace_fail(self):
        fr = [fast(r) for r in self.ref]
        fr[1]['walk'] = dict(fr[1]['walk'], prefixes=7)
        a, b = self.pair(fast_rows=fr)
        rep = self.assert_fails(a, b, 'cross_check', count=1)
        self.assertIn('walk.prefixes 7 != trace prefix sum 2001', rep['cross_check'][0]['problems'][0])

    def test_the_line_prefixes_must_match_the_last_trace_entry_on_both_sides(self):
        ok = [line([4, -1, 2], prefixes=2001)]
        a, b = self.pair(ok, [fast(r) for r in ok])
        self.assertEqual(self.run_main([a, b])[0], 0)
        self.d = tempfile.mkdtemp()
        bad = [line([4, -1, 2], prefixes=5)]                           # both sides agree, both are inconsistent
        a, b = self.pair(bad, [fast(r) for r in bad])
        rep = self.assert_fails(a, b, 'cross_check', count=2)
        self.assertEqual(sorted(c['side'] for c in rep['cross_check']), ['fast', 'ref'])


if __name__ == '__main__':
    unittest.main()
