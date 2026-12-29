"""Offline test of the Fable observatory publisher (cluster/orchestrator/fable_observatory.py).

    python3 -m unittest cluster.orchestrator.test_fable_observatory -v

No network and no money: the API call and the aws upload are replaced, and every file lives in a temporary folder.
"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fable_observatory as fo  # noqa: E402

PRICES = {'FABLE_PRICE_IN': '10', 'FABLE_PRICE_OUT': '50'}
NOW = dt.datetime(2026, 12, 23, 12, 0, tzinfo=dt.timezone.utc)      # a Wednesday: day 3 of the week

RESULTS = [
    {'case': 'A', 't': 14, 'delta': 0, 'L': 6, 'd': 31, 'Q_count': 5, 'elapsed': 2.0,
     'survivors': [{'lll_status': 'EMPTY'}, {'lll_status': 'BUDGET_EXCEEDED'}]},
    {'case': 'B', 't': 14, 'delta': 0, 'L': 6, 'd': 31, 'Q_count': 1, 'elapsed': 1.0, 'survivors': []},
    {'case': 'A', 't': 13, 'delta': 0, 'L': 5, 'd': 29, 'Q_count': 0, 'elapsed': 0.5, 'survivors': []},
]


def settings(tmp, **extra):
    env = dict(PRICES, ANTHROPIC_API_KEY='sk-test', FABLE_STATUS_S3_URI='s3://bucket', FABLE_ENABLED='1',
               FABLE_LEDGER=os.path.join(tmp, 'ledger.jsonl'), FABLE_STATE=os.path.join(tmp, 'state.json'), **extra)
    return fo.Settings(env=env, path=os.path.join(tmp, 'none.env'))


class Transport:
    def __init__(self, text='A short note.', usage=None, fail=False):
        self.calls, self.text, self.fail = [], text, fail
        self.usage = usage or {'input_tokens': 1000, 'output_tokens': 100}

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, json.loads(body)))
        if self.fail:
            raise fo.ApiError('HTTP 529: overloaded')
        return {'content': [{'type': 'text', 'text': self.text}], 'usage': self.usage}


class Money(unittest.TestCase):
    def test_week_starts_monday_utc(self):
        self.assertEqual(fo.week_start(NOW).strftime('%Y-%m-%d %H:%M'), '2026-12-21 00:00')
        sunday = dt.datetime(2026, 12, 27, 23, 59, tzinfo=dt.timezone.utc)
        self.assertEqual(fo.week_start(sunday).strftime('%Y-%m-%d'), '2026-12-21')

    def test_cost_counts_cache_at_its_own_rates(self):
        p = fo.Settings(env=dict(PRICES), path='/nonexistent').prices()
        usd = fo.cost_usd({'input_tokens': 1_000_000, 'output_tokens': 1_000_000,
                           'cache_read_input_tokens': 1_000_000, 'cache_creation_input_tokens': 1_000_000}, p)
        self.assertAlmostEqual(usd, 10 + 50 + 1 + 12.5)

    def test_missing_price_means_no_prices_and_a_problem(self):
        s = fo.Settings(env={'ANTHROPIC_API_KEY': 'k', 'FABLE_STATUS_S3_URI': 's3://b'}, path='/nonexistent')
        self.assertIsNone(s.prices())
        self.assertTrue(any('FABLE_PRICE_IN' in p for p in s.problems()))

    def test_pace_limits_the_early_week_and_the_hard_stop_ends_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = settings(tmp)
            daily = (95 - 16) / 7
            b = fo.budget(s, NOW, [])
            self.assertAlmostEqual(b['pace_usd_today'], daily * 3, places=1)
            self.assertEqual(b['state'], 'ok')
            spent = [{'ts': NOW.timestamp() - 60, 'usd': b['pace_usd_today']}]
            self.assertEqual(fo.budget(s, NOW, spent)['state'], 'paced')
            self.assertEqual(fo.budget(s, NOW, [{'ts': NOW.timestamp() - 60, 'usd': 95.0}])['state'], 'stopped')

    def test_last_weeks_spend_does_not_count(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = NOW.timestamp() - 8 * 86400
            self.assertEqual(fo.budget(settings(tmp), NOW, [{'ts': old, 'usd': 90.0}])['spent_usd'], 0)


class Facts(unittest.TestCase):
    def test_counts_survivors_and_marks_budget_exceeded_undecided(self):
        f = fo.cell_facts(RESULTS, {13: True})
        c = f[(14, 6)]
        self.assertEqual(c['quadrants_recorded'], 2)
        self.assertEqual(c['candidates_enumerated'], 6)
        self.assertEqual(c['survivors_by_status'], {'BUDGET_EXCEEDED': 1, 'EMPTY': 1})
        self.assertEqual(c['survivors_undecided'], 1)
        self.assertFalse(c['row_certified'])
        self.assertTrue(f[(13, 5)]['row_certified'])

    def test_hash_changes_with_the_facts(self):
        a = fo.cell_facts(RESULTS, {})[(14, 6)]
        b = fo.cell_facts(RESULTS + [dict(RESULTS[1], Q_count=9)], {})[(14, 6)]
        self.assertNotEqual(fo.facts_hash(a), fo.facts_hash(b))


class PlainEnglish(unittest.TestCase):
    """A note is plain text, and a note written under an older prompt is written again."""

    def test_markdown_the_model_slips_in_is_removed(self):
        raw = '**Cell t = 12, L = 6**\n\n## Heading\n- first point\n* second point\n1. numbered\nSome `code` and __bold__ text.'
        out = fo.clean_note(raw)
        for mark in ('**', '__', '`', '##', '\n- ', '\n* ', '1. '):
            self.assertNotIn(mark, out)
        self.assertIn('Some code and bold text.', out)
        self.assertEqual(fo.clean_note(None), '')

    def test_the_prompt_asks_for_plain_text_and_no_jargon(self):
        low = fo.SYSTEM.lower()
        for needle in ('no markdown', 'no asterisks', 'search pieces', 'checked, nothing found', 'still undecided',
                       'never print status codes', 'hours or days'):
            self.assertIn(needle, low)

    def test_the_note_is_stored_clean_with_its_prompt_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Transport(text='**Bold start.** A plain sentence.')
            (status, dossiers), code = fo.run(settings(tmp), NOW, t, RESULTS, {}, log=lambda *_: None)
            self.assertEqual(dossiers['cells']['14-6']['narrative'], 'Bold start. A plain sentence.')
            state = fo.load_state(settings(tmp).state_path())
            self.assertEqual({c['prompt'] for c in state['cells'].values()}, {fo.PROMPT_VERSION})

    def test_notes_from_an_older_prompt_are_due_again_after_the_new_cells(self):
        facts = fo.cell_facts(RESULTS, {})
        old_h = {f'{k[0]}-{k[1]}': {'facts_hash': fo.facts_hash(f), 'prompt': fo.PROMPT_VERSION - 1}
                 for k, f in facts.items()}
        none_old = fo.pick_cells(facts, {'cells': {k: dict(v, prompt=fo.PROMPT_VERSION) for k, v in old_h.items()}}, 10)
        self.assertEqual(none_old, [])                                    # current prompt, same counts: nothing due
        due = fo.pick_cells(facts, {'cells': old_h}, 10)
        self.assertEqual(sorted(k for k, _ in due), sorted(facts))        # older prompt: every cell is due again
        state = {'cells': {'14-6': old_h['14-6']}}                         # 13-5 was never written
        first = fo.pick_cells(facts, state, 1)
        self.assertEqual(first[0][0], (13, 5))                             # never-written cells come first


class Streaming(unittest.TestCase):
    """The results ledger is 60 MB; the service has a 200 MB limit on a 1 GB machine. It must be streamed."""

    def write(self, tmp, lines):
        path = os.path.join(tmp, 'results.jsonl')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(''.join(lines))
        return path

    def test_rows_come_one_at_a_time_and_match_the_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, [json.dumps(r) + '\n' for r in RESULTS] + ['\n'])
            rows = fo.iter_results(path)
            self.assertFalse(isinstance(rows, list))
            self.assertEqual(next(rows), RESULTS[0])                       # one row read, not the file
            self.assertEqual([RESULTS[0]] + list(rows), RESULTS)
            self.assertEqual(fo.load_results(path), RESULTS)

    def test_the_facts_are_the_same_from_a_stream_as_from_a_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, [json.dumps(r) + '\n' for r in RESULTS])
            self.assertEqual(fo.cell_facts(fo.iter_results(path), {13: True}), fo.cell_facts(RESULTS, {13: True}))

    def test_a_missing_file_is_no_rows(self):
        self.assertEqual(list(fo.iter_results('/nonexistent/results.jsonl')), [])

    def test_a_run_without_given_results_reads_the_stream(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(fo, 'iter_results', side_effect=lambda **kw: iter(RESULTS)) as it:
                (status, _), code = fo.run(settings(tmp), NOW, Transport(), None, {}, dry_run=True,
                                           log=lambda *_: None)
            it.assert_called_once_with(lean=True)
            self.assertEqual((code, status['last_run']['considered']), (0, 2))

    def test_lean_rows_give_the_same_facts_as_whole_rows(self):
        odd = [
            {'case': 'A', 't': 12, 'delta': 1, 'L': 2, 'd': 27, 'Q_count': 3, 'elapsed': 1.5,
             'survivors': [{'lll_status': 'FOUND', 'poly': [1, 2, 3]}, {'poly': [4]}, {'lll_status': None},
                           {'lll_status': 'BUDGET_EXCEEDED', 'x': {'lll_status': 'nested'}}]},
            {'case': 'B', 't': 12, 'delta': 1, 'L': 2, 'd': 27, 'Q_count': 2, 'survivors': None},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, [json.dumps(r) + '\n' for r in RESULTS + odd])
            whole = fo.cell_facts(fo.iter_results(path), {})
            lean = fo.cell_facts(fo.iter_results(path, lean=True), {})
            self.assertEqual(lean, whole)
            self.assertEqual(whole[(12, 2)]['survivors_by_status'], {'BUDGET_EXCEEDED': 1, 'FOUND': 1, 'UNKNOWN': 2})
            row = next(fo.iter_results(path, lean=True))
            self.assertEqual(row['survivors'], ['EMPTY', 'BUDGET_EXCEEDED'])      # the bare statuses


class Run(unittest.TestCase):
    def go(self, tmp, transport, **kw):
        return fo.run(settings(tmp, **kw.pop('env', {})), NOW, transport, RESULTS, {}, log=lambda *_: None, **kw)

    def test_writes_dossiers_and_pays_the_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Transport()
            (status, dossiers), code = self.go(tmp, t)
            self.assertEqual(code, 0)
            self.assertEqual(len(t.calls), 2)                    # two cells in RESULTS
            self.assertEqual(t.calls[0][1]['x-api-key'], 'sk-test')
            self.assertEqual(t.calls[0][2]['system'][0]['cache_control'], {'type': 'ephemeral'})
            self.assertEqual(status['last_run']['written'], 2)
            self.assertAlmostEqual(status['week']['spent_usd'], 2 * (1000 * 10 + 100 * 50) / 1e6, places=5)
            self.assertTrue(dossiers['ai_written'] and not dossiers['reviewed'])
            self.assertEqual(dossiers['cells']['14-6']['narrative'], 'A short note.')
            self.assertEqual(dossiers['cells']['14-6']['facts']['survivors_undecided'], 1)

    def test_unchanged_cells_cost_nothing_on_the_next_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.go(tmp, Transport())
            t = Transport()
            (status, _), _ = self.go(tmp, t)
            self.assertEqual(t.calls, [])
            self.assertEqual(status['last_run']['unchanged'], 2)

    def test_a_changed_cell_is_rewritten_and_marked_stale_until_then(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.go(tmp, Transport())
            s = settings(tmp)
            more = RESULTS + [dict(RESULTS[1], Q_count=9)]
            t = Transport()
            fo.run(s, NOW, t, more, {}, log=lambda *_: None)
            self.assertEqual(len(t.calls), 1)

    def test_over_the_room_makes_no_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            fo.append_ledger(os.path.join(tmp, 'ledger.jsonl'), {'ts': NOW.timestamp() - 5, 'usd': 94.99})
            t = Transport()
            (status, _), code = self.go(tmp, t)
            self.assertEqual((t.calls, code), ([], 0))
            self.assertEqual(status['last_run']['skipped_budget'], 2)
            self.assertEqual(status['week']['state'], 'paced')

    def test_an_api_failure_stops_the_run_and_exits_3_without_spending(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Transport(fail=True)
            (status, _), code = self.go(tmp, t)
            self.assertEqual(code, fo.EXIT_API)
            self.assertEqual(len(t.calls), 1)                    # it stopped after the first failure
            self.assertEqual(status['week']['spent_usd'], 0)

    def test_dry_run_calls_nothing_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Transport()
            self.go(tmp, t, dry_run=True)
            self.assertEqual(t.calls, [])
            self.assertFalse(os.path.exists(os.path.join(tmp, 'state.json')))
            self.assertFalse(os.path.exists(os.path.join(tmp, 'ledger.jsonl')))

    def test_public_files_hold_no_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            (status, dossiers), _ = self.go(tmp, Transport())
            blob = json.dumps([status, dossiers])
            self.assertNotIn('sk-test', blob)
            self.assertNotIn('s3://', blob)


class Publish(unittest.TestCase):
    def test_uploads_both_files_gzipped_to_the_status_bucket(self):
        seen = []

        class R:
            returncode, stderr = 0, b''

        def runner(cmd, **kw):
            seen.append((cmd, kw['input']))
            return R()

        with tempfile.TemporaryDirectory() as tmp:
            err = fo.publish(settings(tmp), {'status_fable.json': {'a': 1}, 'status_fable_dossiers.json': {}}, runner)
        self.assertIsNone(err)
        self.assertEqual([c[0][4] for c in seen], ['s3://bucket/status_fable.json', 's3://bucket/status_fable_dossiers.json'])
        self.assertEqual(seen[0][1][:2], b'\x1f\x8b')

    def test_a_failed_upload_is_reported(self):
        class R:
            returncode, stderr = 1, b'denied\nAccessDenied'

        with tempfile.TemporaryDirectory() as tmp:
            err = fo.publish(settings(tmp), {'status_fable.json': {}}, lambda *a, **k: R())
        self.assertIn('AccessDenied', err)


class Off(unittest.TestCase):
    def test_main_does_nothing_without_the_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ['PISOT_FABLE_ENV'] = os.path.join(tmp, 'absent.env')
            try:
                fo.CONF = os.environ['PISOT_FABLE_ENV']
                for k in ('FABLE_ENABLED',):
                    os.environ.pop(k, None)
                self.assertEqual(fo.main(['run']), 0)
            finally:
                del os.environ['PISOT_FABLE_ENV']


class StateMachineRegressions(unittest.TestCase):
    """Regressions for SM-BUG-32 in fable_observatory.py."""

    def test_state_is_saved_after_each_cell_before_next_api_call(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = settings(tmp)
            calls = {'n': 0}

            def crash_on_second(url, headers, body):
                calls['n'] += 1
                if calls['n'] == 1:
                    return {'content': [{'text': 'Cell one note.'}],
                            'usage': {'input_tokens': 100, 'output_tokens': 50}}
                raise RuntimeError('simulated crash on cell 2')

            with self.assertRaises(RuntimeError):
                fo.run(s, NOW, crash_on_second, RESULTS, {}, log=lambda *_: None)
            # Cell 1 must already be persisted in state.json alongside ledger.jsonl.
            saved = fo.load_state(s.state_path())
            self.assertEqual(len(saved.get('cells') or {}), 1)

    def test_worst_case_usd_accounts_for_cache_write_rate(self):
        prices = {'in': 10.0, 'out': 50.0, 'cache_read': 1.0, 'cache_write': 12.5}
        bound = fo.worst_case_usd(3000, 100, prices)
        expected = (1000 * 12.5 + 100 * 50.0) / 1e6
        self.assertAlmostEqual(bound, expected, places=9)


if __name__ == '__main__':
    unittest.main()
