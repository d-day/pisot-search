"""Tests for cluster/node/restore_cost_state.py: a node on a fresh disk gets its old spend back from its own status feed.

The aws command is replaced by a small script (PISOT_AWS_BIN), so nothing touches a network or a bucket.
  python3 -m unittest cluster.node.test_restore_cost_state -v
"""
import gzip
import json
import os
import stat
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
for p in (HERE, os.path.join(ROOT, 'cluster'), os.path.join(ROOT, 'muse-resume', 'pipeline')):
    if p not in sys.path:
        sys.path.insert(0, p)

import restore_cost_state as rcs  # noqa: E402


class FakeAws:
    """Writes a script that answers `aws s3 cp URI -` from files in a folder: body, then an exit code and a message.
    After can_put(), `aws s3api put-object` is a create-if-absent: 412 when `body` exists, else it writes `body` and
    clears `err` (the read now works). `put_err` makes it fail with that message; `put_lost` makes it work but report a
    failure. Without can_put() a put answers like any other call."""

    def __init__(self, tmp):
        self.dir = tmp
        self.path = os.path.join(tmp, 'aws')
        self.calls = os.path.join(tmp, 'calls')
        self.puts = os.path.join(tmp, 'puts')
        with open(self.path, 'w') as f:
            f.write('#!/bin/sh\nif [ "$2" = head-bucket ]; then [ -f "' + tmp + '/bucket_ok" ]; exit; fi\n'
                    'if [ "$2" = put-object ] && [ -f "' + tmp + '/can_put" ]; then\n'
                    '  echo "$*" >> "' + self.puts + '"; cd "' + tmp + '"\n'
                    '  if [ -f put_err ]; then cat put_err >&2; exit 254; fi\n'
                    '  if [ -f body ]; then echo "An error occurred (PreconditionFailed) when calling the PutObject '
                    'operation" >&2; exit 254; fi\n'
                    '  while [ "$1" != --body ]; do shift; done\n'
                    '  cp "$2" body; rm -f err\n'
                    '  if [ -f put_lost ]; then echo "Read timeout on endpoint URL" >&2; exit 255; fi\n'
                    '  exit 0\nfi\n'
                    'echo "$*" >> "%s"\n'
                    'n=$(wc -l < "%s")\n'
                    'if [ -f "%s/err.$n" ]; then cat "%s/err.$n" >&2; exit 1; fi\n'
                    'if [ -f "%s/err" ]; then cat "%s/err" >&2; exit 1; fi\n'
                    'cat "%s/body"\n' % ((self.calls, self.calls) + (tmp,) * 5))
        os.chmod(self.path, os.stat(self.path).st_mode | stat.S_IEXEC)

    def body(self, data):
        with open(os.path.join(self.dir, 'body'), 'wb') as f:
            f.write(data)

    def err(self, text, n=None):
        with open(os.path.join(self.dir, 'err' if n is None else f'err.{n}'), 'w') as f:
            f.write(text)

    def can_put(self):
        open(os.path.join(self.dir, 'can_put'), 'w').close()

    def put_err(self, text):
        with open(os.path.join(self.dir, 'put_err'), 'w') as f:
            f.write(text)

    def put_lost(self):
        open(os.path.join(self.dir, 'put_lost'), 'w').close()

    def put_calls(self):
        return open(self.puts).read().splitlines() if os.path.exists(self.puts) else []

    def stored(self):
        p = os.path.join(self.dir, 'body')
        return open(p, 'rb').read() if os.path.exists(p) else None

    def n_calls(self):
        return len(open(self.calls).read().splitlines()) if os.path.exists(self.calls) else 0


class RestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.aws = FakeAws(self.tmp)
        self.old = rcs.AWS
        rcs.AWS = self.aws.path
        self.cs = os.path.join(self.tmp, 'cost_state.json')

    def tearDown(self):
        rcs.AWS = self.old

    def run_restore(self, **kw):
        return rcs.restore('s3://b/status_x.json', self.cs, wait=0, sleep=lambda s: None, **kw)

    def test_present_reads_nothing(self):
        open(self.cs, 'w').write('{"cum_usd": 1.5}')
        self.assertEqual(self.run_restore()[0], 0)
        self.assertEqual(self.aws.n_calls(), 0)
        self.assertEqual(json.load(open(self.cs)), {'cum_usd': 1.5})

    # What aws-cli 2.44.5 really prints, for a missing object AND for a missing bucket.
    BARE_404 = ('download failed: s3://b/status_x.json to - An error occurred (404) when calling the HeadObject '
                'operation: Not Found')

    def test_a_new_node_starts_at_zero_when_the_bucket_is_there(self):
        self.aws.err(self.BARE_404)
        open(os.path.join(self.tmp, 'bucket_ok'), 'w').close()
        rc, msg = self.run_restore()
        self.assertEqual(rc, 0, msg)
        self.assertIn('none', msg)
        self.assertFalse(os.path.exists(self.cs))

    def test_the_same_404_without_the_bucket_is_not_zero(self):
        self.aws.err(self.BARE_404)
        self.assertEqual(self.run_restore()[0], 4)

    def test_feed_missing_is_zero(self):
        self.aws.err('An error occurred (404) when calling the HeadObject operation: Key does not exist')
        rc, msg = self.run_restore()
        self.assertEqual(rc, 0)
        self.assertIn('none', msg)
        self.assertFalse(os.path.exists(self.cs))
        self.assertEqual(self.aws.n_calls(), 1)   # a clear "no such object" is not retried

    def test_restored_from_feed(self):
        self.aws.body(json.dumps({'cum_usd': 3.25, 'cum_elapsed_sec': 7200, 'other': 1}).encode())
        rc, msg = self.run_restore()
        self.assertEqual(rc, 0)
        got = json.load(open(self.cs))
        self.assertEqual((got['cum_usd'], got['cum_elapsed_sec']), (3.25, 7200.0))
        self.assertIn('updated_ts', got)

    def test_gzip_feed(self):
        self.aws.body(gzip.compress(json.dumps({'cum_usd': 1, 'cum_elapsed_sec': 60}).encode()))
        self.assertEqual(self.run_restore()[0], 0)
        self.assertEqual(json.load(open(self.cs))['cum_usd'], 1)

    def test_unreadable_then_ok_is_retried(self):
        self.aws.err('Could not connect to the endpoint URL', n=1)
        self.aws.body(json.dumps({'cum_usd': 2, 'cum_elapsed_sec': 10}).encode())
        self.assertEqual(self.run_restore()[0], 0)
        self.assertEqual(self.aws.n_calls(), 2)
        self.assertEqual(json.load(open(self.cs))['cum_usd'], 2)

    def test_unreadable_is_not_zero(self):
        self.aws.err('Could not connect to the endpoint URL')
        rc, msg = self.run_restore(tries=3)
        self.assertEqual(rc, 4)
        self.assertIn('NOT assumed to be 0', msg)
        self.assertEqual(self.aws.n_calls(), 3)
        self.assertFalse(os.path.exists(self.cs))

    def test_access_denied_is_unreadable_not_missing(self):
        self.aws.err('An error occurred (AccessDenied) when calling the GetObject operation')
        self.assertEqual(self.run_restore(tries=2)[0], 4)

    # A node may not list the bucket, so S3 answers 403 for a feed that does not exist.
    BARE_403 = 'fatal error: An error occurred (403) when calling the HeadObject operation: Forbidden'

    def assert_not_zero(self, tries=1):
        rc, msg = self.run_restore(tries=tries)
        self.assertEqual(rc, 4, msg)
        self.assertIn('NOT assumed to be 0', msg)
        self.assertFalse(os.path.exists(self.cs))
        self.assertFalse(os.path.exists(self.cs + '.zero'))
        return msg

    def test_403_then_create_is_a_new_node(self):
        self.aws.can_put()
        for text in (self.BARE_403, 'An error occurred (AccessDenied) when calling the GetObject operation'):
            self.aws.err(text)
            rc, msg = self.run_restore()
            self.assertEqual(rc, 0, msg)
            self.assertIn('none (the read was refused', msg)
            self.assertFalse(os.path.exists(self.cs))
            self.assertFalse(os.path.exists(self.cs + '.zero'))
            self.assertEqual(json.loads(self.aws.stored()), {'cum_usd': 0, 'cum_elapsed_sec': 0})
            put = self.aws.put_calls()[-1]
            self.assertIn('--bucket b --key status_x.json ', put)
            self.assertIn('--content-type application/json', put)
            self.assertTrue(put.endswith('--if-none-match *'), put)
            os.remove(os.path.join(self.tmp, 'body'))

    def test_403_on_an_existing_feed_is_unreadable_and_not_overwritten(self):
        self.aws.can_put()
        feed = json.dumps({'cum_usd': 9, 'cum_elapsed_sec': 9}).encode()
        self.aws.body(feed)
        self.aws.err(self.BARE_403)
        self.assertIn('412', self.assert_not_zero(tries=2))
        self.assertEqual(len(self.aws.put_calls()), 2)
        self.assertEqual(self.aws.stored(), feed)

    def test_403_and_a_create_that_fails_is_unreadable(self):
        self.aws.can_put()
        self.aws.err(self.BARE_403)
        for text in ('An error occurred (AccessDenied) when calling the PutObject operation: Access Denied',
                     'An error occurred (403) when calling the PutObject operation: Forbidden',
                     'An error occurred (ConditionalRequestConflict) when calling the PutObject operation',
                     'An error occurred (NoSuchBucket) when calling the PutObject operation: The specified bucket does not exist',
                     'Unknown options: --if-none-match, *'):   # an aws CLI too old for the option
            self.aws.put_err(text)
            self.assert_not_zero()
            self.assertIsNone(self.aws.stored(), text)

    def test_create_whose_reply_is_lost_is_read_on_the_next_try(self):
        self.aws.can_put()
        self.aws.err(self.BARE_403)
        self.aws.put_lost()
        rc, msg = self.run_restore()
        self.assertEqual(rc, 0, msg)
        self.assertIn('restored cum_usd=0.000', msg)
        self.assertEqual(json.load(open(self.cs))['cum_usd'], 0)
        self.assertEqual(len(self.aws.put_calls()), 1)

    def test_only_a_403_tries_the_create(self):
        self.aws.can_put()
        for text in ('Could not connect to the endpoint URL', 'An error occurred (500) when calling the HeadObject operation',
                     'An error occurred (ExpiredToken) when calling the GetObject operation',
                     'An error occurred (NoSuchBucket) when calling the GetObject operation: The specified bucket does not exist',
                     self.BARE_404):
            self.aws.err(text)
            self.assert_not_zero()
        self.assertEqual(self.aws.put_calls(), [])

    def test_a_readable_feed_is_never_put(self):
        self.aws.can_put()
        self.aws.body(json.dumps({'cum_usd': 3, 'cum_elapsed_sec': 5}).encode())
        self.assertEqual(self.run_restore()[0], 0)
        self.assertEqual(json.load(open(self.cs))['cum_usd'], 3)
        self.assertEqual(self.aws.put_calls(), [])

    def test_bad_bodies_are_unreadable(self):
        for body in (b'not json', b'{}', b'{"cum_usd": "x", "cum_elapsed_sec": 1}', b'{"cum_usd": -1, "cum_elapsed_sec": 1}',
                     b'{"cum_usd": 1}', b'{"cum_usd": NaN, "cum_elapsed_sec": 1}'):
            self.aws.body(body)
            self.assertEqual(self.run_restore(tries=1)[0], 4, body)
            self.assertFalse(os.path.exists(self.cs))

    def test_missing_bucket_is_an_error_not_zero(self):
        for text in ('An error occurred (NoSuchBucket) when calling the GetObject operation: The specified bucket does not exist',
                     'An error occurred (404) when calling the HeadObject operation: Not Found',
                     'fatal error: The specified bucket does not exist'):
            self.aws.err(text)
            rc, msg = self.run_restore(tries=1)
            self.assertEqual(rc, 4, text)
            self.assertFalse(os.path.exists(self.cs))

    def test_missing_object_forms_are_zero(self):
        for text in ('An error occurred (404) when calling the HeadObject operation: Key "status_x.json" does not exist',
                     'An error occurred (NoSuchKey) when calling the GetObject operation: The specified key does not exist.'):
            self.aws.err(text)
            self.assertEqual(self.run_restore(tries=1)[0], 0, text)

    def test_no_uri_cannot_tell(self):
        rc, msg = rcs.restore('', self.cs, sleep=lambda s: None)
        self.assertEqual(rc, 4)
        self.assertIn('NOT assumed to be 0', msg)
        self.assertEqual(self.aws.n_calls(), 0)

    def test_readers_see_the_restored_value(self):
        """The budget guard and cost.py read the same file the restore writes."""
        self.aws.body(json.dumps({'cum_usd': 4.5, 'cum_elapsed_sec': 3600}).encode())
        self.assertEqual(self.run_restore()[0], 0)
        import gcp_budget_guard
        self.assertAlmostEqual(gcp_budget_guard._read_cost_state_usd(self.cs), 4.5)


if __name__ == '__main__':
    unittest.main()
