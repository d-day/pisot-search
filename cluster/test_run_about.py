"""Every test run must say in plain English what it is for (run_about.py).

Run:  python3 -m unittest cluster.test_run_about -v
"""
import json, os, sys, tempfile, unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import run_about as R

GOOD = {
    'what': 'The t=9 row is searched again with half as many searches at once. It takes a few minutes.',
    'learn': 'Whether fewer searches at once finish the same work faster. If so, we can rent smaller machines.',
    'series': 'Run 2 of 3. The first used all processors, and the last will use a quarter of them.',
}


class RunAbout(unittest.TestCase):
    def bad(self, want, **change):
        found = R.problems(dict(GOOD, **change))
        self.assertTrue(any(want in p for p in found), (want, found))

    def test_plain_english_passes_and_survives_the_trip(self):
        self.assertEqual(R.problems(GOOD), [])
        about = dict(GOOD, learn=GOOD['learn'] + " Drew's \"PC\" is about 12 times slower – we think.")
        value = R.encode(R.check(about))
        self.assertRegex(value, r'^[A-Za-z0-9+/=]+$')
        self.assertEqual(R.decode(value), about)
        for junk in (None, '', 'x', '!!', R.base64.b64encode(b'[1]').decode()):
            self.assertIsNone(R.decode(junk))

    def test_what_is_refused(self):
        self.bad('missing', learn='')
        self.bad('missing', series=None)
        self.bad('characters', what='A test.')
        self.bad('characters', what='Word word. ' * 60 + 'End.')
        self.bad('full sentences', what=GOOD['what'].rstrip('.'))
        self.bad('words (at most', learn='Whether ' + 'it is so and ' * 9 + 'done.')
        self.bad('one line', what=GOOD['what'] + '\nMore.')
        for code in ('enum_q', 'PISOT_REF', 'check_run.py', '--sub-timeout', 'd89a671', 'A12 d1 L2', 'L=3', '<b>'):
            self.bad('say it in words', what=f'{GOOD["what"]} It uses {code} here.')
        for word in ('survivors', 'the ledger', 'LLL', 'subtask'):
            self.bad('is jargon', learn=f'{GOOD["learn"]} It counts {word} too.')
        self.bad('must differ', learn=GOOD['what'])
        self.assertTrue(R.problems([]) and R.problems(dict(GOOD, extra='x')))

    def test_text_of_another_run_is_refused(self):
        self.assertIn('run old', R.problems(GOOD, [('old', GOOD)])[0])
        self.assertEqual(R.problems(GOOD, [('old', dict(GOOD, what='Something else.'))]), [])

    def test_worker_refuses_a_new_run_without_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'run.json')
            self.assertIn('plain-English', R.refusal(path, 'r', {}))
            self.assertIn('jargon', R.refusal(path, 'r', {R.ENV: R.encode(
                dict(GOOD, learn=GOOD['learn'] + ' It counts survivors.'))}))
            self.assertIsNone(R.refusal(path, 'r', {R.ENV: R.encode(GOOD)}))
            # The node's own power-on self-test, in the shape run.sh starts it (cluster/node/run.sh).
            self.assertIsNone(R.refusal(path, 'post-fast-n1-1735000000', {'PISOT_TEST_KIND': 'post-fast'}))
            # Anything else that only calls itself that is a run like any other.
            for run_id, env in (('r', {'PISOT_TEST_KIND': 'post-fast'}),
                                ('post-x', {'PISOT_TEST_KIND': 'post-x', 'PISOT_JOB_ID': 'j'}),
                                ('post-x', {'PISOT_TEST_KIND': 'post-x', 'PISOT_TEST_PROGRAM': '["a.py"]'}),
                                ('post-x', {'PISOT_TEST_KIND': 'post-x', 'PISOT_TEST_FOREIGN': 'x.service'}),
                                ('post-x', {'PISOT_TEST_KIND': 'verification'})):
                self.assertIn('plain-English', R.refusal(path, run_id, env), (run_id, env))
            with open(path, 'w') as f:
                json.dump({'run_id': 'r'}, f)
            self.assertIsNone(R.refusal(path, 'r', {}))      # began before the rule: goes on
            self.assertIn('plain-English', R.refusal(path, 'other', {}))

    def test_notes_file(self):
        self.assertEqual(R.check_notes(), [])
        self.assertEqual(set(R.load_notes()['self_tests']), {'post-fast', 'post-long'})


if __name__ == '__main__':
    unittest.main()
