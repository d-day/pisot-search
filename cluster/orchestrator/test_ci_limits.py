"""cluster/orchestrator/ci_limits.py: the Bark-confirmed change of the CI run-time lines.

No network: the relay, Bark and the bucket are fakes.  The cases that matter are the security ones:
a wrong, expired, replayed or relay-altered request never writes anything.
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, '..', '..', 'checks'))
import ci_limits as L  # noqa: E402
import ci_run_time  # noqa: E402

ID = '0123456789abcdef'
TOKEN = 'T' * 32


class Rig:
    def __init__(self, tmp, now=1_800_000_000.0):
        self.now = now
        self.poll = {}                    # what the relay hands out next
        self.posts = []                   # (op, body) sent to the relay
        self.barks = []                   # (title, body, url)
        self.writes = []
        self.bark_error = None
        self.write_error = None
        self.state = os.path.join(tmp, 'ci_limits_pending.json')
        self.logs = []
        self.desk = self.make()

    def make(self):
        return L.Desk('https://relay.test', 'rt', 'https://pages.test/page', self._write, self._bark,
                      self.state, clock=lambda: self.now, rand=lambda n: TOKEN, http=self._http, log=self.logs.append)

    def _http(self, method, url, token, body=None):
        assert token == 'rt'
        op = url.rsplit('/', 1)[-1]
        if method == 'GET':
            return 200, self.poll
        self.posts.append((op, body))
        return 200, {'ok': True}

    def _bark(self, title, body, url):
        if self.bark_error:
            raise self.bark_error
        self.barks.append((title, body, url))

    def _write(self, text):
        if self.write_error:
            raise self.write_error
        self.writes.append(json.loads(text))

    def request(self, pr=200, full=320, rid=ID):
        self.poll = {'id': rid, 'state': 'new', 'pr': pr, 'full': full}
        return self.desk.tick()

    def confirm(self, token=TOKEN, pr=200, full=320, rid=ID):
        self.poll = {'id': rid, 'state': 'confirming', 'pr': pr, 'full': full, 'token': token}
        return self.desk.tick()


class Desk(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.r = Rig(self.tmp.name)

    def test_range_matches_the_ci_check(self):
        self.assertEqual((float(L.MIN_SEC), float(L.MAX_SEC)), ci_run_time.LIMIT_RANGE)

    def test_new_request_sends_a_link_with_the_token_and_keeps_only_its_hash(self):
        r = self.r
        self.assertEqual(r.request(), 'new')
        self.assertEqual(len(r.barks), 1)
        self.assertEqual(r.barks[0][2], 'https://pages.test/page#confirm=%s.%s' % (ID, TOKEN))
        self.assertIn('200 s', r.barks[0][1])
        op, body = r.posts[-1]
        self.assertEqual((op, body['id'], body['exp']), ('notified', ID, int((r.now + L.TOKEN_TTL_SEC) * 1000)))
        with open(r.state, encoding='utf-8') as f:
            saved = f.read()
        self.assertNotIn(TOKEN, saved)
        self.assertIn(L.sha(TOKEN), saved)

    def test_right_token_writes_the_kept_numbers_once(self):
        r = self.r
        r.request(200, 320)
        r.now += 30
        r.confirm(pr=999, full=1)              # the relay's copy of the numbers must not matter
        self.assertEqual([(w['pr'], w['full']) for w in r.writes], [(200, 320)])
        self.assertEqual(r.posts[-1], ('result', {'id': ID, 'ok': True, 'retry': False}))
        r.confirm()                            # a replay of the same link
        self.assertEqual(len(r.writes), 1)
        self.assertEqual(r.posts[-1][1]['ok'], False)
        self.assertFalse(os.path.exists(r.state))

    def test_wrong_token_writes_nothing_and_asks_for_a_retry(self):
        r = self.r
        r.request()
        r.confirm(token='W' * 32)
        self.assertEqual(r.writes, [])
        self.assertEqual(r.posts[-1], ('result', {'id': ID, 'ok': False, 'retry': True}))
        r.confirm()                            # the real one still works afterwards
        self.assertEqual(len(r.writes), 1)

    def test_an_expired_link_writes_nothing(self):
        r = self.r
        r.request()
        r.now += L.TOKEN_TTL_SEC + 1
        r.confirm()
        self.assertEqual(r.writes, [])
        self.assertEqual(r.posts[-1][1]['retry'], False)

    def test_a_token_for_an_unknown_request_is_refused(self):
        r = self.r
        r.confirm()                            # nothing pending (for example the orchestrator restarted without state)
        self.assertEqual(r.writes, [])
        r.request()
        r.confirm(rid='ffffffffffffffff')
        self.assertEqual(r.writes, [])

    def test_a_failed_write_lets_the_same_link_try_again(self):
        r = self.r
        r.request()
        r.write_error = OSError('s3 down')
        r.confirm()
        self.assertEqual(r.posts[-1][1], {'id': ID, 'ok': False, 'retry': True})
        r.write_error = None
        r.confirm()
        self.assertEqual(len(r.writes), 1)

    def test_bad_numbers_are_ignored(self):
        r = self.r
        for pr, full in [(59, 320), (200, 1801), (200.5, 320), ('200', 320), (True, 320)]:
            r.request(pr, full)
        self.assertEqual((r.barks, r.posts), ([], []))

    def test_a_notice_that_will_not_send_is_given_up_on(self):
        r = self.r
        r.bark_error = OSError('bark down')
        for _ in range(L.BARK_TRIES + 2):
            r.now += L.BARK_GAP_SEC + 1
            r.request()
        self.assertEqual(r.desk.counts['bark_failed'], L.BARK_TRIES)
        self.assertEqual(r.posts, [])
        self.assertIsNone(r.desk.pending)

    def test_at_most_one_notice_a_minute(self):
        r = self.r
        r.request(rid=ID)
        r.now += 5
        r.request(rid='1111111111111111')
        self.assertEqual(len(r.barks), 1)
        r.now += L.BARK_GAP_SEC
        r.request(rid='1111111111111111')
        self.assertEqual(len(r.barks), 2)

    def test_a_repeat_of_a_notified_request_does_not_buzz_again(self):
        r = self.r
        r.request()
        r.request()
        self.assertEqual(len(r.barks), 1)
        self.assertEqual([p[0] for p in r.posts], ['notified', 'notified'])

    def test_a_link_already_sent_survives_a_restart(self):
        r = self.r
        r.request()
        r.desk = r.make()                      # a new process, the same state file
        r.confirm()
        self.assertEqual(len(r.writes), 1)

    def test_a_dead_relay_never_raises(self):
        r = self.r

        def boom(*a, **k):
            raise OSError('no route')
        r.desk.http = boom
        self.assertEqual(r.desk.tick(), '')
        self.assertTrue(any('poll failed' in m for m in r.logs))


class ClientName(unittest.TestCase):
    """Cloudflare refuses Python's default client name with a 403, so the desk must send its own."""

    def sent(self, call):
        import urllib.request
        seen = []

        class R:
            status = 200

            def read(self):
                return b'{}'

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        real = urllib.request.urlopen
        urllib.request.urlopen = lambda req, timeout=None: (seen.append(req), R())[1]
        try:
            call()
        finally:
            urllib.request.urlopen = real
        return seen[0]

    def test_relay_calls_name_the_client(self):
        req = self.sent(lambda: L.http_json('GET', 'https://relay.test/ci-limits/poll', 'tok'))
        self.assertEqual(req.get_header('User-agent'), L.USER_AGENT)

    def test_bark_push_names_the_client(self):
        req = self.sent(lambda: L.bark_post('https://bark.test', 'k', 't', 'b', 'https://page.test'))
        self.assertEqual(req.get_header('User-agent'), L.USER_AGENT)


if __name__ == '__main__':
    unittest.main()
