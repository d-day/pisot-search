"""cluster/orchestrator/ddb_lower.py: lowering a piece table only after the phone has confirmed.

No network: the relay and Bark are fakes.  The token, expiry and replay rules are the CI desk's and are
tested in test_ci_limits.py; here: what is asked, what is sent on, and what a refusal looks like.
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ci_limits  # noqa: E402
import ddb_lower  # noqa: E402

ID, TOKEN = '0123456789abcdef', 'T' * 32


class TestLower(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.now, self.poll, self.calls, self.barks = 1_800_000_000.0, {}, [], []
        self.reply = (200, {'ok': True})
        self.desk = ddb_lower.Desk('https://relay.test', 'rt', 'https://pages.test/d.html', None,
                                   lambda *a: self.barks.append(a), os.path.join(tmp.name, 's.json'),
                                   clock=lambda: self.now, rand=lambda n: TOKEN, http=self.http, log=lambda m: None)

    def http(self, method, url, token, body=None):
        self.assertEqual(token, 'rt')
        if method == 'GET':
            self.assertEqual(url, 'https://relay.test/ddb-lower/poll')
            return 200, self.poll
        self.calls.append((url.split('relay.test')[1], body))
        return self.reply if url.endswith('/ddb/lower') else (200, {'ok': True})

    def ask(self, **kw):
        self.poll = {'id': ID, 'state': 'new', 'table': 'pisot-pieces', 'target': 100, 'current': 500, **kw}
        self.desk.tick()

    def confirm(self, token=TOKEN, **kw):
        self.poll = {'id': ID, 'state': 'confirming', 'token': token, **kw}
        self.desk.tick()

    def lowered(self):
        return [b for u, b in self.calls if u == '/ddb/lower']

    def test_asking_only_buzzes_the_phone(self):
        self.ask()
        title, body, url = self.barks[0]
        self.assertIn('pisot-pieces from 500 to 100', body)
        self.assertEqual(url, 'https://pages.test/d.html#ddb-lower=%s.%s' % (ID, TOKEN))
        self.assertEqual(self.lowered(), [])

    def test_confirming_lowers_once_with_the_kept_numbers(self):
        self.ask()
        self.confirm(target=25, table='other-table')      # the relay's copy must not matter
        self.assertEqual(self.lowered(), [{'target': 100, 'current': 500, 'table': 'pisot-pieces'}])
        self.assertTrue(self.calls[-1][1]['ok'])
        self.confirm()                                    # a replay
        self.assertEqual(len(self.lowered()), 1)

    def test_a_wrong_or_late_token_lowers_nothing(self):
        self.ask()
        self.confirm(token='W' * 32)
        self.now += ci_limits.TOKEN_TTL_SEC + 1
        self.confirm()
        self.assertEqual(self.lowered(), [])

    def test_the_reason_for_a_refusal_reaches_the_page(self):
        self.ask()
        self.reply = (429, {'ok': False, 'error': 'no more lowerings right now'})
        self.confirm()
        self.assertEqual(self.calls[-1][1], {'id': ID, 'ok': False, 'retry': True, 'error': 'no more lowerings right now'})

    def test_bad_requests_are_ignored(self):
        for bad in ({'target': 200}, {'target': True}, {'current': 100}, {'current': 701}, {'table': '../x'}, {'table': None}):
            self.ask(**bad)
        self.assertEqual((self.barks, self.calls), ([], []))

    def test_the_notice_carries_the_fire_icon(self):
        seen = []

        class R:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return b''
        with mock.patch('urllib.request.urlopen', lambda req, timeout=None: (seen.append(req), R())[1]):
            ci_limits.bark_post('https://b.test', 'k', 't', 'b', 'u', group='ddb-lower', icon=ddb_lower.ICON)
        sent = json.loads(seen[0].data)
        self.assertTrue(sent['icon'].endswith('/icons/fire.png'))
        self.assertEqual(sent['group'], 'ddb-lower')
        here = os.path.dirname(os.path.abspath(__file__))
        self.assertTrue(os.path.exists(os.path.join(here, '..', '..', 'docs', 'icons', 'fire.png')))


if __name__ == '__main__':
    unittest.main()
