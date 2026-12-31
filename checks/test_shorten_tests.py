"""checks/shorten_tests.py: selection, budget gate, assertion inventory, mutation and the mechanical gate.

No network: model calls are a fake `post` (streamed) or a fake `http` (Message Batches), and the real
network functions are replaced for the whole module so a missed fake fails instead of calling out.
The gate and profile tests build tiny throwaway repos.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shorten_tests as S  # noqa: E402


def _no_network(*a, **k):
    raise AssertionError('a test reached for the network')


def setUpModule():
    real = (S.http_post, S.http_request)
    S.http_post = _no_network
    S.http_request = _no_network
    for fn in (S.propose, S.tune):
        fn.__defaults__ = tuple(_no_network if any(d is r for r in real) else d for d in fn.__defaults__)

SLOW = '''import time, unittest
class T(unittest.TestCase):
    def test_a(self):
        for i in range(1000):
            time.sleep(0)
        self.assertEqual(1, 1)
        self.assertEqual(1, 1)
'''


class Selection(unittest.TestCase):
    def test_labels_map_to_files_and_pieces_add_up(self):
        w = {'analysis.test_x [1/2]': 10.0, 'analysis.test_x [2/2]': 5.0, 'analysis/test_y.py': 3.0}
        self.assertEqual(S.seconds_by_file(w), {'analysis/test_x.py': 15.0, 'analysis/test_y.py': 3.0})

    def _repo(self, files):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, 'analysis'))
        os.makedirs(os.path.join(d, 'checks'))
        for n, src in files.items():
            with open(os.path.join(d, 'analysis', n), 'w') as f:
                f.write(src)
        return d

    def test_picks_two_most_approachable_of_the_top_slowest_and_skips_processed_and_pinned(self):
        pin = 'H = "' + 'ab' * 32 + '"\n' + SLOW
        d = self._repo({'test_a.py': SLOW, 'test_b.py': 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertTrue(1)\n',
                        'test_c.py': pin, 'test_d.py': SLOW, 'test_e.py': SLOW})
        w = {'analysis/test_c.py': 100, 'analysis/test_a.py': 90, 'analysis/test_b.py': 80, 'analysis/test_d.py': 70,
             'analysis/test_e.py': 60}
        led = {'approved_usd': 5.0, 'halted': '', 'entries': {'analysis/test_a.py': {'usd': 1.0, 'status': 'rejected'}}}
        sel = S.select(repo=d, ledger=led, weights=w, top_n=3)
        paths = [r['path'] for r in sel['considered']]
        self.assertEqual(paths, ['analysis/test_b.py', 'analysis/test_d.py', 'analysis/test_e.py'])   # a processed, c pinned
        self.assertIn('analysis/test_c.py', sel['skipped'])
        self.assertEqual([r['path'] for r in sel['files']], ['analysis/test_d.py', 'analysis/test_e.py'])
        self.assertIn('sleep', sel['files'][0]['why'])

    def test_n_and_m_come_from_the_ledger_and_m_cannot_exceed_n(self):
        d = self._repo({'test_%s.py' % c: SLOW for c in 'abcde'})
        w = {'analysis/test_%s.py' % c: 100 - i for i, c in enumerate('abcde')}
        led = {'approved_usd': 5.0, 'top_n': 4, 'pick_m': 3, 'halted': '', 'entries': {}}
        sel = S.select(repo=d, ledger=led, weights=w)
        self.assertEqual((len(sel['considered']), len(sel['files'])), (4, 3))
        self.assertEqual((sel['top_n'], sel['pick_m']), (4, 3))
        self.assertEqual(len(S.select(repo=d, ledger=led, weights=w, top_n=5, pick_m=1)['files']), 1)
        with self.assertRaises(ValueError):
            S.select(repo=d, ledger=led, weights=w, top_n=2, pick_m=3)

    def test_no_selection_past_the_approval_line_or_when_halted(self):
        led = {'approved_usd': 5.0, 'halted': '', 'entries': {'x.py': {'usd': 5.0}}}
        self.assertIn('approved', S.select(ledger=led, weights={})['stop_reason'])
        led = {'approved_usd': 5.0, 'halted': 'inherent', 'entries': {}}
        self.assertIn('halted', S.select(ledger=led, weights={})['stop_reason'])


class Inventory(unittest.TestCase):
    OLD = 'import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(1, 1)\n        assert True\n'

    def test_same_assertions_with_smaller_inputs_pass(self):
        new = self.OLD.replace('1, 1', '2, 2')
        self.assertEqual(S.inventory_diff(self.OLD, new)[0], [])

    def test_a_removed_assertion_or_function_is_a_problem(self):
        no_assert = self.OLD.replace('        assert True\n', '')
        self.assertTrue(S.inventory_diff(self.OLD, no_assert)[0])
        self.assertTrue(S.inventory_diff(self.OLD, 'import unittest\n')[0])

    def test_a_weaker_kind_is_a_problem(self):
        self.assertTrue(S.inventory_diff(self.OLD, self.OLD.replace('self.assertEqual(1, 1)', 'pass'))[0])

    def test_added_assertions_are_only_a_note(self):
        probs, notes = S.inventory_diff(self.OLD, self.OLD + '        self.assertTrue(1)\n')
        self.assertEqual(probs, [])
        self.assertTrue(notes)


class Mutation(unittest.TestCase):
    SRC = 'def f(a, b):\n    if a < b:\n        return a + b\n    return 7\n'

    def test_every_site_gives_valid_different_code(self):
        sites = S.mutation_sites(self.SRC)
        self.assertGreaterEqual(len(sites), 4)
        for _, idx in sites:
            out = S.mutate(self.SRC, idx)
            compile(out, 'm', 'exec')
            self.assertNotEqual(out.strip(), S.ast.unparse(S.ast.parse(self.SRC)).strip())


class Budget(unittest.TestCase):
    ENV = {'ANTHROPIC_ACCESS_TOKEN': 'tok-for-test', 'FABLE_USD_PER_MTOK_IN': '10', 'FABLE_USD_PER_MTOK_OUT': '50'}

    def _repo(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, 'analysis'))
        os.makedirs(os.path.join(d, 'checks'))
        with open(os.path.join(d, 'analysis', 'test_a.py'), 'w') as f:
            f.write(SLOW)
        with open(os.path.join(d, 'checks', 'shard_weights.json'), 'w') as f:
            json.dump({'analysis/test_a.py': 50}, f)
        subprocess.run(['git', 'init', '-q'], cwd=d, check=True)
        subprocess.run(['git', 'add', '-A'], cwd=d, check=True)
        S._git_files = None
        return d

    def _post(self, calls):
        def post(url, headers, body):
            calls.append((url, headers, body))
            return {'usage': {'input_tokens': 1000, 'output_tokens': 2000}, 'stop_reason': 'end_turn',
                    'content': [{'type': 'text', 'text': '<edit>\n<old>\n        for i in range(1000):\n</old>\n'
                                 '<new>\n        for i in range(10):\n</new>\n</edit>\n<justifications>smaller loop</justifications>'}]}
        return post

    def test_a_call_counts_tokens_and_dollars_and_never_writes_the_token(self):
        d, out, calls = self._repo(), tempfile.mkdtemp(), []
        led = {'batch': False, 'approved_usd': 5.0, 'halted': '', 'entries': {}}
        rc = S.propose(['analysis/test_a.py'], out, repo=d, ledger=led, post=self._post(calls), env=self.ENV, say=lambda *_: None)
        self.assertEqual(rc, 0)
        meta = json.load(open(os.path.join(out, 'analysis__test_a.py.json')))
        self.assertEqual((meta['tokens_in'], meta['tokens_out']), (1000, 2000))
        self.assertAlmostEqual(meta['usd'], 0.11)
        self.assertEqual(calls[0][2]['model'], 'claude-fable-5-2')
        self.assertEqual(calls[0][2]['output_config'], {'effort': 'high'})
        self.assertEqual((meta['edits'], meta['problems']), (1, []))
        new = open(os.path.join(out, 'analysis__test_a.py.py')).read()
        self.assertEqual(new, SLOW.replace('range(1000)', 'range(10)'))

    def test_list_price_is_the_default_and_a_refusal_is_not_parsed(self):
        d, out = self._repo(), tempfile.mkdtemp()
        led = {'batch': False, 'approved_usd': 5.0, 'halted': '', 'entries': {}}
        def post(url, headers, body):
            return {'usage': {'input_tokens': 1000000, 'output_tokens': 0}, 'stop_reason': 'refusal',
                    'content': [{'type': 'text', 'text': '<edit><old>x</old><new>y</new></edit>'}]}
        env = {'ANTHROPIC_ACCESS_TOKEN': 't'}
        self.assertEqual(S.propose(['analysis/test_a.py'], out, repo=d, ledger=led, post=post, env=env, say=lambda *_: None), 0)
        meta = json.load(open(os.path.join(out, 'analysis__test_a.py.json')))
        self.assertAlmostEqual(meta['usd'], 8.0)
        self.assertFalse(meta['parsed'])
        self.assertFalse(os.path.exists(os.path.join(out, 'analysis__test_a.py.py')))
        for n in os.listdir(out):
            self.assertNotIn('tok-for-test', open(os.path.join(out, n)).read())

    def test_stops_at_the_approval_line_without_calling(self):
        d, calls = self._repo(), []
        led = {'batch': False, 'approved_usd': 5.0, 'halted': '', 'entries': {'x': {'usd': 5.0}}}
        rc = S.propose(['analysis/test_a.py'], tempfile.mkdtemp(), repo=d, ledger=led, post=self._post(calls), env=self.ENV, say=lambda *_: None)
        self.assertEqual((rc, calls), (3, []))

    def test_the_approval_line_counts_the_worst_case_of_the_next_call(self):
        # 3.00 spent + about 2.56 worst case (64,000 output tokens at 40 USD) passes the 5.00 line: no call.
        d, calls = self._repo(), []
        led = {'batch': False, 'approved_usd': 5.0, 'halted': '', 'entries': {'x': {'usd': 3.0}}}
        rc = S.propose(['analysis/test_a.py'], tempfile.mkdtemp(), repo=d, ledger=led, post=self._post(calls), env=self.ENV, say=lambda *_: None)
        self.assertEqual((rc, calls), (3, []))

    def test_hard_cap_counts_the_worst_case_of_the_next_call(self):
        # The approval line set above the cap still cannot pass the 30 USD hard cap.
        d, calls = self._repo(), []
        led = {'batch': False, 'approved_usd': 40.0, 'halted': '', 'entries': {'x': {'usd': 29.5}}}
        rc = S.propose(['analysis/test_a.py'], tempfile.mkdtemp(), repo=d, ledger=led, post=self._post(calls), env=self.ENV, say=lambda *_: None)
        self.assertEqual((rc, calls), (4, []))

    def test_missing_token_or_bad_price_fails_closed(self):
        d, calls = self._repo(), []
        led = {'batch': False, 'approved_usd': 5.0, 'halted': '', 'entries': {}}
        for env in ({k: v for k, v in self.ENV.items() if k != 'ANTHROPIC_ACCESS_TOKEN'},
                    dict(self.ENV, FABLE_USD_PER_MTOK_IN='abc')):
            rc = S.propose(['analysis/test_a.py'], tempfile.mkdtemp(), repo=d, ledger=led, post=self._post(calls), env=env, say=lambda *_: None)
            self.assertEqual(rc, 5)
        self.assertEqual(calls, [])

    def test_a_cut_off_answer_is_spend_but_the_file_stays_eligible_until_the_second_time(self):
        led = S.load_ledger(os.path.join(tempfile.mkdtemp(), 'none.json'))
        meta = {'file': 'a.py', 'tokens_in': 9, 'tokens_out': 64000, 'usd': 2.5, 'parsed': False, 'stop_reason': 'max_tokens'}
        S.record({}, {'a.py': meta}, ledger=led, today='2026-12-30')
        self.assertEqual((led['entries'], len(led['void_calls']), led['halted']), ({}, 1, ''))
        self.assertAlmostEqual(S.total_spend(led), 2.5)
        S.record({}, {'a.py': meta}, ledger=led, today='2026-12-30')
        self.assertEqual(led['entries']['a.py']['status'], 'rejected')
        self.assertAlmostEqual(S.total_spend(led), 5.0)

    def test_record_halts_when_a_batch_saves_under_ten_percent(self):
        led = {'batch': False, 'approved_usd': 5.0, 'halted': '', 'entries': {}}
        meta = {'tokens_in': 1, 'tokens_out': 1, 'usd': 0.5, 'parsed': True}
        res = {'ok': False, 'reasons': ['saves 2.0%'], 'saving': 0.02, 'before_s': 10, 'after_s': 9.8}
        S.record({'a.py': res}, {'a.py': meta}, ledger=led, today='2026-12-30')
        self.assertEqual(led['entries']['a.py']['status'], 'rejected')
        self.assertTrue(led['halted'])

    def test_recording_only_the_rejected_part_of_a_good_batch_does_not_halt(self):
        led = {'batch': False, 'approved_usd': 5.0, 'halted': '', 'entries': {}}
        meta = {'tokens_in': 1, 'tokens_out': 1, 'usd': 0.5, 'parsed': True}
        res = {'ok': False, 'reasons': ['saves 2.0%'], 'saving': 0.02, 'before_s': 10, 'after_s': 9.8}
        S.record({'a.py': res}, {'a.py': meta}, ledger=led, today='2026-12-30', batch_max_saving=0.75)
        self.assertEqual(led['halted'], '')

    def test_ledger_round_trip_one_entry_per_line(self):
        led = S.load_ledger(os.path.join(tempfile.mkdtemp(), 'none.json'))
        led.update(top_n=12, pick_m=3, min_saving=0.3, min_saved_s=8.0, tuned_at_files=1,
                   entries={'b.py': {'usd': 1.0}, 'a.py': {'usd': 2.0}}, tunes=[{'usd': 0.5}, {'usd': 0.25}])
        p = os.path.join(tempfile.mkdtemp(), 'l.json')
        S.save_ledger(led, p)
        self.assertEqual(S.load_ledger(p), led)
        self.assertEqual(sum(1 for ln in open(p) if ln.startswith('"a.py"') or ln.startswith('"b.py"')), 2)


class Edits(unittest.TestCase):
    SRC = 'a = 1\nb = 2\nb = 2\n'

    def test_edits_apply_in_order_when_each_old_text_occurs_once(self):
        edits, just = S.parse_edits('<edit>\n<old>\na = 1\n</old>\n<new>\na = 3\n</new>\n</edit><justifications>x</justifications>')
        self.assertEqual(S.apply_edits(self.SRC, edits), ('a = 3\nb = 2\nb = 2\n', []))
        self.assertEqual(just, 'x')

    def test_an_ambiguous_missing_or_incomplete_edit_rejects_the_answer(self):
        for text in ('<edit><old>b = 2</old><new>b = 3</new></edit>', '<edit><old>zzz</old><new>y</new></edit>',
                     '<edit><old>a = 1</old></edit>', 'no edits at all'):
            new, problems = S.apply_edits(self.SRC, S.parse_edits(text)[0])
            self.assertIsNone(new, text)
            self.assertTrue(problems, text)

    def test_imported_code_is_capped(self):
        a, b = '\u2460', '\u2461'     # characters the prompt's own wording never uses
        mods = [('m1.py', a * 20000), ('m2.py', b * 20000), ('m3.py', 'z' * 10)]
        p = S.build_prompt('t.py', 'src', 1.0, mods)
        self.assertEqual(S.GUARDED_CHARS, 30000)
        self.assertEqual(p.count(a), 20000)
        self.assertEqual(p.count(b), 10000)
        self.assertIn('cut at 10000 of 20000', p)
        self.assertIn('m3.py">(left out', p)

    def test_a_stream_folds_into_one_response(self):
        lines = ['event: message_start', 'data: {"type":"message_start","message":{"usage":{"input_tokens":12}}}', '',
                 'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":""}}',
                 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"<edit>"}}',
                 'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"</edit>"}}',
                 'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":34}}']
        r = S.fold_stream(lines)
        self.assertEqual((r['content'][0]['text'], r['stop_reason'], r['usage']['input_tokens'], r['usage']['output_tokens']),
                         ('<edit></edit>', 'end_turn', 12, 34))
        with self.assertRaises(RuntimeError):
            S.fold_stream(['data: {"type":"error","error":{"message":"overloaded"}}'])


FILE = """import unittest
class A(unittest.TestCase):
    def setUp(self):
        self.x = 1

    def test_slow(self):
        self.assertEqual(self.x, 1)

    def test_fast(self):
        y = 2
        self.assertEqual(y, 2)
"""


class Profile(unittest.TestCase):
    def _repo(self, src):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, 'analysis'))
        with open(os.path.join(d, 'analysis', 'test_p.py'), 'w') as f:
            f.write(src)
        return d

    def test_the_runner_times_each_test_and_counts_sleeps(self):
        d = self._repo('import time, unittest\nfrom time import sleep\nclass A(unittest.TestCase):\n'
                       '    def test_sleeps(self):\n        sleep(0.3)\n        time.sleep(0.2)\n'
                       '    def test_quick(self):\n        self.assertTrue(True)\n')
        prof = S.run_profile('analysis/test_p.py', d)
        self.assertTrue(prof['ok'], prof)
        rows = {k.split('.')[-1]: v for k, v in prof['tests'].items()}
        self.assertGreaterEqual(rows['test_sleeps']['sleep'], 0.45)
        self.assertLess(rows['test_quick']['wall'], 0.2)
        self.assertGreaterEqual(prof['total']['sleep'], 0.45)

    def test_a_failing_file_does_not_pass(self):
        d = self._repo('import unittest\nclass A(unittest.TestCase):\n    def test_x(self):\n        self.fail()\n')
        ok, why, _ = S.precheck(S.run_profile('analysis/test_p.py', d))
        self.assertFalse(ok)
        self.assertIn('does not pass', why)

    def test_precheck_needs_cuttable_seconds_to_meet_the_bar(self):
        waiting = {'ok': True, 'total': {'wall': 100.0, 'sleep': 2.0, 'cpu': 10.0}}
        sleepy = {'ok': True, 'total': {'wall': 100.0, 'sleep': 20.0, 'cpu': 10.0}}
        self.assertFalse(S.precheck(waiting, 0.25, 5.0)[0])     # 12 s cuttable < 25 s bar
        self.assertTrue(S.precheck(sleepy, 0.25, 5.0)[0])       # 30 s cuttable >= 25 s bar
        self.assertFalse(S.precheck({'ok': True, 'total': {'wall': 8.0, 'sleep': 4.0, 'cpu': 0.0}}, 0.25, 5.0)[0])  # 5 s floor

    def test_profile_keeps_the_first_m_that_pass_and_records_the_rest(self):
        good = {'ok': True, 'total': {'wall': 60.0, 'sleep': 30.0, 'cpu': 1.0},
                'tests': {'m.A.test_slow': {'wall': 50.0, 'sleep': 30.0, 'cpu': 1.0}, 'm.A.test_fast': {'wall': 1.0, 'sleep': 0, 'cpu': 0}}}
        bad = {'ok': True, 'total': {'wall': 60.0, 'sleep': 0.0, 'cpu': 1.0}, 'tests': {}}
        runs = {'a.py': bad, 'b.py': good, 'c.py': good, 'd.py': good}
        seen = []
        led = {'min_saving': 0.25, 'min_saved_s': 5.0, 'pick_m': 2}
        sel = {'pick_m': 2, 'candidates': [{'path': p} for p in ('a.py', 'b.py', 'c.py', 'd.py')]}
        res = S.profile(sel, tempfile.mkdtemp(), ledger=led, run=lambda p, r: seen.append(p) or runs[p], say=lambda *_: None)
        self.assertEqual(res['files'], ['b.py', 'c.py'])
        self.assertEqual(seen, ['a.py', 'b.py', 'c.py'])          # stops once m files pass
        self.assertIn('a.py', res['skipped'])
        self.assertEqual(res['profiles']['b.py']['slow'][0][0], 'm.A.test_slow')

    def test_profile_off_passes_selection_through_without_running(self):
        led = {'min_saving': 0.25, 'min_saved_s': 5.0, 'precheck': False}
        sel = {'pick_m': 1, 'candidates': [{'path': 'a.py'}, {'path': 'b.py'}]}
        res = S.profile(sel, tempfile.mkdtemp(), ledger=led, run=_no_network, say=lambda *_: None)
        self.assertEqual((res['files'], res['skipped']), (['a.py'], {}))

    def test_skipped_files_cost_nothing_and_do_not_count_toward_a_tune(self):
        led = S.load_ledger(os.path.join(tempfile.mkdtemp(), 'none.json'))
        led['tune_every_files'] = 1
        S.record({}, {}, ledger=led, today='2026-12-30', skipped={'a.py': 'pre-check: waiting'})
        self.assertEqual((led['entries']['a.py']['status'], S.total_spend(led), led['halted']), ('skipped', 0.0, ''))
        self.assertFalse(S.tune_due(led))

    def test_the_prompt_shows_slow_tests_whole_and_stubs_the_rest(self):
        prof = {'why': 'w', 'slow': [['test_p.A.test_slow', {'wall': 9.0, 'sleep': 8.0, 'cpu': 0.5}]]}
        p = S.build_prompt('analysis/test_p.py', FILE, 10.0, [], prof)
        self.assertIn('self.assertEqual(self.x, 1)', p)
        self.assertNotIn('y = 2', p)
        self.assertIn('def test_fast(self):\n        ...  # fast test, not shown', p)
        self.assertIn('self.x = 1', p)                          # fixtures stay
        self.assertIn('test_p.A.test_slow: 9.0 s', p)
        # An edit copied from the excerpt still applies to the real file.
        new, problems = S.apply_edits(FILE, [('        self.assertEqual(self.x, 1)\n', '        self.assertEqual(self.x, 1)  # same\n')])
        self.assertEqual(problems, [])


class HiddenText(unittest.TestCase):
    DUP = """import unittest
class A(unittest.TestCase):
    def test_slow(self):
        x = 1
        self.assertEqual(x, 1)

    def test_fast(self):
        x = 1
        self.assertEqual(x, 1)
"""
    KEEP = {('A', 'test_slow')}

    def test_text_repeated_only_inside_a_stubbed_test_still_matches_once(self):
        # The model saw test_slow only; "x = 1" also sits inside the stubbed test_fast.
        hidden = S.hidden_spans(self.DUP, self.KEEP)
        new, problems = S.apply_edits(self.DUP, [('        x = 1\n', '        x = 2\n')], hidden)
        self.assertEqual(problems, [])
        self.assertEqual(new.count('x = 2'), 1)
        self.assertLess(new.index('x = 2'), new.index('def test_fast'))
        # Without the hidden ranges the same edit is ambiguous, as before.
        self.assertIsNone(S.apply_edits(self.DUP, [('        x = 1\n', '        x = 2\n')])[0])

    def test_text_repeated_in_the_shown_part_is_still_rejected(self):
        both = self.DUP.replace('        self.assertEqual(x, 1)\n\n    def test_fast', '        x = 1\n        self.assertEqual(x, 1)\n\n    def test_fast', 1)
        new, problems = S.apply_edits(both, [('        x = 1\n', '        x = 2\n')], S.hidden_spans(both, self.KEEP))
        self.assertIsNone(new)
        self.assertIn('2 times in the text shown', problems[0])

    def test_hidden_ranges_move_with_earlier_edits(self):
        hidden = S.hidden_spans(self.DUP, self.KEEP)
        edits = [('import unittest\n', 'import unittest\nimport os  # a longer first line\n'),
                 ('        x = 1\n', '        x = 2\n')]
        new, problems = S.apply_edits(self.DUP, edits, hidden)
        self.assertEqual(problems, [])
        self.assertLess(new.index('x = 2'), new.index('def test_fast'))

    def test_an_answer_whose_edits_do_not_apply_is_a_retry_and_never_halts(self):
        led = S.load_ledger(os.path.join(tempfile.mkdtemp(), 'none.json'))
        meta = {'file': 'a.py', 'tokens_in': 9, 'tokens_out': 99, 'usd': 0.4, 'parsed': False, 'stop_reason': 'end_turn',
                'problems': ['edit 4: <old> occurs 2 times in the text shown, not once']}
        S.record({}, {'a.py': meta}, ledger=led, today='2026-12-30')
        self.assertEqual((led['entries'], len(led['void_calls']), led['halted']), ({}, 1, ''))
        S.record({}, {'a.py': meta}, ledger=led, today='2026-12-30')
        self.assertEqual((led['entries']['a.py']['status'], led['halted']), ('rejected', ''))
        self.assertAlmostEqual(S.total_spend(led), 0.8)


class Batches(unittest.TestCase):
    ENV = {'ANTHROPIC_ACCESS_TOKEN': 'tok-for-test'}

    def _repo(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, 'analysis'))
        os.makedirs(os.path.join(d, 'checks'))
        with open(os.path.join(d, 'analysis', 'test_a.py'), 'w') as f:
            f.write(SLOW)
        with open(os.path.join(d, 'checks', 'shard_weights.json'), 'w') as f:
            json.dump({'analysis/test_a.py': 50}, f)
        subprocess.run(['git', 'init', '-q'], cwd=d, check=True)
        subprocess.run(['git', 'add', '-A'], cwd=d, check=True)
        S._git_files = None
        return d

    ANSWER = ('<edit>\n<old>\n        for i in range(1000):\n</old>\n<new>\n        for i in range(10):\n</new>\n</edit>\n'
              '<justifications>smaller loop</justifications>')

    def _http(self, calls, polls=1):
        state = {'n': 0}

        def http(method, url, headers, body=None):
            calls.append((method, url, body))
            if method == 'POST':
                return {'id': 'msgbatch_x', 'processing_status': 'in_progress'}
            if url.endswith('/results'):
                msg = {'usage': {'input_tokens': 1000000, 'output_tokens': 100000}, 'stop_reason': 'end_turn',
                       'content': [{'type': 'thinking', 'thinking': ''}, {'type': 'text', 'text': self.ANSWER}]}
                return json.dumps({'custom_id': 'f0', 'result': {'type': 'succeeded', 'message': msg}}) + '\n'
            state['n'] += 1
            done = state['n'] >= polls
            return {'id': 'msgbatch_x', 'processing_status': 'ended' if done else 'in_progress',
                    'results_url': 'https://api.anthropic.com/v1/messages/batches/msgbatch_x/results'}
        return http

    def test_a_batched_call_costs_half_and_leaves_its_batch_id(self):
        d, out, calls, slept = self._repo(), tempfile.mkdtemp(), [], []
        led = {'approved_usd': 30.0, 'halted': '', 'entries': {}}
        rc = S.propose(['analysis/test_a.py'], out, repo=d, ledger=led, post=_no_network, env=self.ENV, say=lambda *_: None,
                       http=self._http(calls, polls=2), sleep=slept.append)
        self.assertEqual(rc, 0)
        meta = json.load(open(os.path.join(out, 'analysis__test_a.py.json')))
        self.assertAlmostEqual(meta['usd'], 0.5 * (8.0 + 4.0))          # 1M in at 8 USD, 100k out at 40 USD, halved
        self.assertTrue(meta['batched'])
        self.assertEqual((meta['edits'], meta['problems']), (1, []))
        self.assertEqual(slept, [S.BATCH_POLL_S, S.BATCH_POLL_S])
        body = calls[0][2]['requests'][0]['params']
        self.assertEqual((body['model'], body['output_config'], 'stream' in body), ('claude-fable-5-2', {'effort': 'high'}, False))
        self.assertIn('msgbatch_x', open(os.path.join(out, 'batch.txt')).read())
        for n in os.listdir(out):
            self.assertNotIn('tok-for-test', open(os.path.join(out, n)).read())

    def test_opus_and_medium_change_the_request_and_the_price(self):
        d, out, calls = self._repo(), tempfile.mkdtemp(), []
        led = {'approved_usd': 30.0, 'halted': '', 'entries': {}, 'model': 'claude-opus-5-6', 'effort': 'medium'}
        S.propose(['analysis/test_a.py'], out, repo=d, ledger=led, post=_no_network, env=self.ENV, say=lambda *_: None,
                  http=self._http(calls), sleep=lambda s: None)
        body = calls[0][2]['requests'][0]['params']
        self.assertEqual((body['model'], body['output_config']), ('claude-opus-5-6', {'effort': 'medium'}))
        meta = json.load(open(os.path.join(out, 'analysis__test_a.py.json')))
        self.assertAlmostEqual(meta['usd'], 0.5 * (4.0 + 2.0))

    def test_unknown_model_or_effort_fails_closed_without_calling(self):
        d = self._repo()
        for bad in ({'model': 'claude-haiku-5-5'}, {'effort': 'low'}, {'batch': 'yes'}):
            led = dict({'approved_usd': 30.0, 'halted': '', 'entries': {}}, **bad)
            rc = S.propose(['analysis/test_a.py'], tempfile.mkdtemp(), repo=d, ledger=led, post=_no_network, env=self.ENV,
                           say=lambda *_: None, http=_no_network)
            self.assertEqual(rc, 5, bad)

    def test_the_fable_price_override_does_not_reprice_opus(self):
        env = dict(self.ENV, FABLE_USD_PER_MTOK_IN='99', FABLE_USD_PER_MTOK_OUT='99')
        self.assertEqual(S._prices_and_token(env, lambda *_: None, 'claude-opus-5-6')[:2], (4.0, 20.0))
        self.assertEqual(S._prices_and_token(env, lambda *_: None, 'claude-fable-5-2')[:2], (99.0, 99.0))

    def test_the_approval_line_uses_the_batched_worst_case(self):
        # 3.00 spent + about 1.28 batched worst case fits under 5.00; streamed (about 2.56) would not.
        d = self._repo()
        led = {'approved_usd': 5.0, 'halted': '', 'entries': {'x': {'usd': 3.0}}}
        rc = S.propose(['analysis/test_a.py'], tempfile.mkdtemp(), repo=d, ledger=led, post=_no_network, env=self.ENV,
                       say=lambda *_: None, http=self._http([]), sleep=lambda s: None)
        self.assertEqual(rc, 0)

    def test_an_errored_request_is_not_recorded_as_spend(self):
        d, out = self._repo(), tempfile.mkdtemp()

        def http(method, url, headers, body=None):
            if method == 'POST':
                return {'id': 'b', 'processing_status': 'ended', 'results_url': 'u/results'}
            return json.dumps({'custom_id': 'f0', 'result': {'type': 'errored', 'error': {'type': 'overloaded'}}})
        led = {'approved_usd': 30.0, 'halted': '', 'entries': {}}
        self.assertEqual(S.propose(['analysis/test_a.py'], out, repo=d, ledger=led, post=_no_network, env=self.ENV,
                                   say=lambda *_: None, http=http), 0)
        self.assertEqual(sorted(os.listdir(out)), ['batch.txt'])


class Notices(unittest.TestCase):
    def test_a_notice_is_one_bark_push_titled_and_grouped_shorten_tests(self):
        sent = []

        class R:
            def read(self):
                return b'{}'

        def opener(req, timeout):
            sent.append(json.loads(req.data))
            return R()
        ok = S.notify('batch sent', '1 file(s)', 'hourglass', notice_id='x1', env={'PISOT_BARK_KEY': 'k'}, opener=opener)
        self.assertTrue(ok)
        p = sent[0]
        self.assertEqual((p['title'], p['group'], p['level'], p['id'], p['subtitle']),
                         ('shorten-tests', 'node:shorten-tests', 'active', 'x1', 'BATCH SENT'))
        self.assertTrue(p['icon'].endswith('/hourglass.png'))

    def test_no_key_means_no_notice(self):
        self.assertFalse(S.notify('x', env={}, opener=_no_network))

    def test_a_failed_send_never_raises(self):
        def opener(req, timeout):
            raise OSError('offline')
        self.assertFalse(S.notify('x', env={'PISOT_BARK_KEY': 'k'}, opener=opener, say=lambda *_: None))

    def test_propose_notices_the_batch_and_a_stop_at_the_approval_line(self):
        b = Batches()
        d, seen = b._repo(), []
        note = lambda text, body='', tags='', notice_id=None: seen.append((text, notice_id))
        led = {'approved_usd': 30.0, 'halted': '', 'entries': {}}
        S.propose(['analysis/test_a.py'], tempfile.mkdtemp(), repo=d, ledger=led, post=_no_network, env=b.ENV,
                  say=lambda *_: None, http=b._http([]), sleep=lambda s: None, notice=note)
        self.assertEqual(seen, [('batch sent', None)])
        seen.clear()
        led = {'approved_usd': 5.0, 'halted': '', 'entries': {'x': {'usd': 4.9}}}
        rc = S.propose(['analysis/test_a.py'], tempfile.mkdtemp(), repo=d, ledger=led, post=_no_network, env=b.ENV,
                       say=lambda *_: None, http=_no_network, notice=note)
        self.assertEqual((rc, seen), (3, [('approval line reached', 'shorten-tests-budget-stop')]))


class Tune(unittest.TestCase):
    ENV = {'ANTHROPIC_ACCESS_TOKEN': 'tok-for-test'}

    def _ledger(self, n_files, tuned_at=0, **kw):
        led = S.load_ledger(os.path.join(tempfile.mkdtemp(), 'none.json'))
        led['entries'] = {'f%d.py' % i: {'usd': 0.1, 'status': 'rejected'} for i in range(n_files)}
        led['tuned_at_files'] = tuned_at
        led.update(kw)
        return led

    def _post(self, text, calls, stop='end_turn'):
        def post(url, headers, body):
            calls.append(body)
            return {'usage': {'input_tokens': 2000, 'output_tokens': 1000}, 'stop_reason': stop,
                    'content': [{'type': 'thinking', 'thinking': ''}, {'type': 'text', 'text': text}]}
        return post

    def test_due_after_tune_every_files_new_files_and_only_when_on(self):
        self.assertFalse(S.tune_due(self._ledger(5)))
        self.assertTrue(S.tune_due(self._ledger(6)))
        self.assertFalse(S.tune_due(self._ledger(8, tuned_at=6)))
        self.assertFalse(S.tune_due(self._ledger(6, tune_enabled=False)))

    def test_a_due_tune_replaces_the_batch(self):
        sel = S.select(ledger=self._ledger(6), weights={'analysis/test_bench_history.py': 9})
        self.assertTrue(sel['tune_due'])
        self.assertEqual(sel['files'], [])

    def test_validation_rejects_unknown_missing_out_of_range_and_m_over_n(self):
        ok = {'top_n': 12, 'pick_m': 3, 'min_saving': 0.3, 'min_saved_s': 10}
        self.assertEqual(S.validate_params(ok), ({'top_n': 12, 'pick_m': 3, 'min_saving': 0.3, 'min_saved_s': 10.0}, []))
        for bad in (dict(ok, approved_usd=30), {'top_n': 12}, dict(ok, min_saving=0.01), dict(ok, top_n=2.5),
                    dict(ok, pick_m=True), dict(ok, top_n=3, pick_m=4), dict(ok, pick_m=9)):
            params, problems = S.validate_params(bad)
            self.assertIsNone(params, bad)
            self.assertTrue(problems, bad)

    def test_a_valid_tune_changes_settings_and_its_cost_counts(self):
        led, out, calls = self._ledger(6), tempfile.mkdtemp(), []
        text = '<reasoning>sleep files saved most</reasoning><params>{"top_n": 15, "pick_m": 3, "min_saving": 0.3, "min_saved_s": 8}</params>'
        self.assertEqual(S.tune(out, ledger=led, post=self._post(text, calls), env=self.ENV, say=lambda *_: None), 0)
        res = json.load(open(os.path.join(out, 'tune.json')))
        self.assertEqual(res['proposed']['top_n'], 15)
        self.assertNotIn('tok-for-test', open(os.path.join(out, 'tune.json')).read())
        before = S.total_spend(led)
        S.apply_tune(res, led, today='2026-12-30')
        self.assertEqual((led['top_n'], led['pick_m'], led['min_saving'], led['min_saved_s']), (15, 3, 0.3, 8.0))
        self.assertAlmostEqual(S.total_spend(led) - before, 0.056)
        self.assertEqual(led['tuned_at_files'], 6)
        self.assertFalse(S.tune_due(led))
        self.assertIn('`top_n`: `10` -> `15`', S.tune_report(res, before))

    def test_an_invalid_tune_records_its_cost_and_changes_nothing(self):
        led, out, calls = self._ledger(6), tempfile.mkdtemp(), []
        text = '<params>{"top_n": 15, "pick_m": 3, "min_saving": 0.3, "min_saved_s": 8, "approved_usd": 30}</params>'
        S.tune(out, ledger=led, post=self._post(text, calls), env=self.ENV, say=lambda *_: None)
        res = json.load(open(os.path.join(out, 'tune.json')))
        self.assertIsNone(res['proposed'])
        S.apply_tune(res, led, today='2026-12-30')
        self.assertEqual((led['top_n'], led['approved_usd']), (10, 5.0))
        self.assertEqual(len(led['tunes']), 1)
        self.assertIn('not tunable: approved_usd', S.tune_report(res, 0.6))

    def test_tune_obeys_the_approval_line(self):
        calls = []
        led = self._ledger(6)
        led['entries']['f0.py']['usd'] = 5.0
        rc = S.tune(tempfile.mkdtemp(), ledger=led, post=self._post('', calls), env=self.ENV, say=lambda *_: None)
        self.assertEqual((rc, calls), (3, []))


class Gate(unittest.TestCase):
    """A throwaway repo: a module, a test with a slow loop, a faithful shortening and an unfaithful one."""
    MOD = 'def total(n):\n    s = 0\n    for i in range(n):\n        s = s + i\n    return s\n\ndef big(n):\n    if n > 5:\n        return n * 2\n    return n + 3\n'
    TEST = ('import os, sys, time, unittest\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\nimport mod\n'
            'class T(unittest.TestCase):\n    def test_total(self):\n        time.sleep(DELAY)\n        self.assertEqual(mod.total(300), 300 * 299 // 2)\n'
            '    def test_big(self):\n        self.assertEqual(mod.big(9), 18)\n        self.assertEqual(mod.big(1), 4)\n')

    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, 'analysis'))
        S._git_files = None
        self.test = os.path.join(self.d, 'analysis', 'test_m.py')
        with open(os.path.join(self.d, 'analysis', 'mod.py'), 'w') as f:
            f.write(self.MOD)
        self._write(self.TEST.replace('DELAY', '0.8'))
        subprocess.run(['git', 'init', '-q'], cwd=self.d, check=True)
        subprocess.run(['git', 'add', '-A'], cwd=self.d, check=True)

    def _write(self, src):
        with open(self.test, 'w') as f:
            f.write(src)

    def _new(self, src):
        p = os.path.join(tempfile.mkdtemp(), 'new.py')
        with open(p, 'w') as f:
            f.write(src)
        return p

    def test_faithful_shortening_is_accepted_and_the_tree_is_restored(self):
        before = open(self.test).read()
        # The toy file saves about 0.8 s, so the seconds floor is lowered here; the share bar stays at its default.
        res = S.gate('analysis/test_m.py', self._new(self.TEST.replace('DELAY', '0')), repo=self.d, say=lambda *_: None,
                     min_saved_s=0.3)
        self.assertTrue(res['ok'], res['reasons'])
        self.assertGreater(res['saving'], 0.1)
        self.assertEqual(open(self.test).read(), before)
        self.assertFalse([n for n in os.listdir(os.path.join(self.d, 'analysis')) if n.startswith('test__orig')])

    def test_a_real_saving_under_the_seconds_floor_is_rejected(self):
        res = S.gate('analysis/test_m.py', self._new(self.TEST.replace('DELAY', '0')), repo=self.d, say=lambda *_: None)
        self.assertFalse(res['ok'])
        self.assertGreater(res['saving'], S.MIN_SAVING)        # a large share ...
        self.assertIn('the bar is 25% and 5.0 s', res['reasons'][0])   # ... but under 5 s

    def test_a_shortening_that_drops_an_assertion_is_rejected_before_running(self):
        weak = self.TEST.replace('DELAY', '0').replace('        self.assertEqual(mod.big(1), 4)\n', '')
        res = S.gate('analysis/test_m.py', self._new(weak), repo=self.d, say=lambda *_: None)
        self.assertFalse(res['ok'])
        self.assertIn('inventory', res['reasons'][0])

    def test_a_shortening_that_stops_catching_breakage_is_rejected(self):
        # Same assertion count, but the compared value no longer depends on the guarded code.
        blind = (self.TEST.replace('DELAY', '0').replace('mod.big(9), 18', 'mod.big(9) * 0, 0').replace('mod.big(1), 4', 'mod.big(1) * 0, 0')
                 .replace('mod.total(300), 300 * 299 // 2', 'mod.total(300) * 0, 0'))
        res = S.gate('analysis/test_m.py', self._new(blind), repo=self.d, say=lambda *_: None, min_saved_s=0.3)
        self.assertFalse(res['ok'])
        self.assertTrue(any('mutant survives' in r for r in res['reasons']), res['reasons'])


if __name__ == '__main__':
    unittest.main()
