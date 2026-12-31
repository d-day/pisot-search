"""Tests for the Function URL entry point of the DynamoDB step-up Lambda.

Run: python3 -m unittest cluster.orchestrator.test_ddb_escalate_lambda -v
The real rules in `ddb_escalate.py` run in every test; only the DynamoDB client is a fake.
"""
import base64
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ddb_escalate as de  # noqa: E402
import ddb_escalate_lambda as lam  # noqa: E402


class FakeDdb:
    def __init__(self, live=25, status='ACTIVE', fail=None):
        self.calls = []
        self.live = live
        self.status = status
        self.fail = fail

    def describe_table(self, TableName):
        return {'Table': {'TableStatus': self.status, 'ProvisionedThroughput': {
            'ReadCapacityUnits': self.live, 'WriteCapacityUnits': self.live}}}

    def update_table(self, **kwargs):
        if self.fail:
            raise self.fail
        self.calls.append(kwargs)
        return {}


def event(body, token='tok', method='POST', b64=False, headers=None):
    raw = body if isinstance(body, str) else json.dumps(body)
    if b64:
        raw = base64.b64encode(raw.encode()).decode()
    h = {'Authorization': 'Bearer ' + token} if token is not None else {}
    h.update(headers or {})
    return {'headers': h, 'body': raw, 'isBase64Encoded': b64,
            'requestContext': {'http': {'method': method}}}


class TestHandler(unittest.TestCase):
    def setUp(self):
        self.ddb = FakeDdb()
        real = de.escalate_table
        patcher = mock.patch.object(
            lam, 'escalate_table',
            lambda t, c, **kw: real(t, c, client=self.ddb, table_name='pisot-pieces', **kw))
        patcher.start()
        self.addCleanup(patcher.stop)
        lower = de.lower_table
        low = mock.patch.object(
            lam, 'lower_table',
            lambda t, **kw: lower(t, client=self.ddb, table_name='pisot-pieces', **kw))
        low.start()
        self.addCleanup(low.stop)
        env = mock.patch.dict(os.environ, {lam.TOKEN_ENV: 'tok'})
        env.start()
        self.addCleanup(env.stop)

    def call(self, ev):
        out = lam.handler(ev, None)
        return out['statusCode'], json.loads(out['body'])

    def test_raise_works_with_the_relays_body(self):
        status, body = self.call(event({'target': 100, 'current': 25,
                                        'read_capacity_units': 100, 'write_capacity_units': 100}))
        self.assertEqual(status, 200)
        self.assertTrue(body['ok'])
        self.assertEqual(body['actual'], 100)
        self.assertEqual(self.ddb.calls[0]['ProvisionedThroughput'],
                         {'ReadCapacityUnits': 100, 'WriteCapacityUnits': 100})

    def test_lowercase_header_name_and_base64_body(self):
        ev = event({'target': 200, 'current': 100}, token=None, b64=True,
                   headers={'authorization': 'Bearer tok'})
        self.ddb.live = 100
        status, body = self.call(ev)
        self.assertEqual(status, 200)
        self.assertEqual(body['actual'], 200)

    def test_wrong_or_missing_token_is_401_and_changes_nothing(self):
        for tok in ('nope', None):
            status, body = self.call(event({'target': 100, 'current': 25}, token=tok))
            self.assertEqual(status, 401)
            self.assertFalse(body['ok'])
        self.assertEqual(self.ddb.calls, [])

    def test_no_token_setting_means_disabled(self):
        with mock.patch.dict(os.environ, {lam.TOKEN_ENV: ''}):
            status, _ = self.call(event({'target': 100, 'current': 25}))
        self.assertEqual(status, 503)
        self.assertEqual(self.ddb.calls, [])

    def test_bad_target_is_400(self):
        for target in (150, 800, 25, True, None, '100'):
            status, body = self.call(event({'target': target, 'current': 25}))
            self.assertEqual(status, 400, target)
            self.assertFalse(body['ok'])
        self.assertEqual(self.ddb.calls, [])

    def test_target_not_above_live_cap_is_400(self):
        self.ddb.live = 200
        status, _ = self.call(event({'target': 100, 'current': 25}))
        self.assertEqual(status, 400)
        self.assertEqual(self.ddb.calls, [])

    def test_lower_goes_to_100_or_25(self):
        for target in (100, 25):
            self.ddb.live = 500
            status, body = self.call(event({'action': 'lower', 'target': target, 'current': 500}))
            self.assertEqual((status, body['actual']), (200, target))
        self.assertEqual([c['ProvisionedThroughput']['WriteCapacityUnits'] for c in self.ddb.calls], [100, 25])

    def test_lower_refusals(self):
        cases = ((500, 200, 'tok', 400), (500, True, 'tok', 400), (100, 100, 'tok', 400), (25, 100, 'tok', 400),
                 (500, 100, 'wrong', 401))
        for live, target, token, want in cases:
            self.ddb.live = live
            status, _ = self.call(event({'action': 'lower', 'target': target, 'current': 700}, token=token))
            self.assertEqual(status, want, (live, target))
        self.ddb.live, self.ddb.status = 500, 'UPDATING'
        self.assertEqual(self.call(event({'action': 'lower', 'target': 100}))[0], 409)
        self.assertEqual(self.call(event({'action': 'sideways', 'target': 100}))[0], 400)
        self.assertEqual(self.ddb.calls, [])

    def test_lower_never_guesses_the_live_size(self):
        with mock.patch.object(self.ddb, 'describe_table', side_effect=RuntimeError('denied')):
            self.assertEqual(self.call(event({'action': 'lower', 'target': 100, 'current': 500}))[0], 502)
        self.assertEqual(self.ddb.calls, [])

    def test_no_lowerings_left_is_429_in_plain_words(self):
        self.ddb.live, self.ddb.fail = 500, RuntimeError('limit')
        self.ddb.fail.response = {'Error': {'Code': 'LimitExceededException'}}
        status, body = self.call(event({'action': 'lower', 'target': 100, 'current': 500}))
        self.assertEqual(status, 429)
        self.assertIn('no more lowerings', body['error'])

    def test_table_updating_is_409(self):
        self.ddb.status = 'UPDATING'
        status, _ = self.call(event({'target': 100, 'current': 25}))
        self.assertEqual(status, 409)

    def test_bad_json_and_non_object_are_400(self):
        for raw in ('{not json', '[1, 2]', '"x"'):
            status, body = self.call(event(raw))
            self.assertEqual(status, 400, raw)
            self.assertFalse(body['ok'])

    def test_empty_body_is_refused_not_a_crash(self):
        status, _ = self.call(event(''))
        self.assertEqual(status, 400)

    def test_only_post(self):
        status, _ = self.call(event({'target': 100, 'current': 25}, method='GET'))
        self.assertEqual(status, 405)
        self.assertEqual(self.ddb.calls, [])

    def test_aws_failure_is_500_with_a_json_body(self):
        self.ddb.fail = RuntimeError('throttled')
        out = lam.handler(event({'target': 100, 'current': 25}), None)
        self.assertEqual(out['statusCode'], 500)
        body = json.loads(out['body'])
        self.assertFalse(body['ok'])
        self.assertIn('RuntimeError', body['error'])
        self.assertEqual(out['headers']['content-type'], 'application/json')

    def test_handler_exists_under_the_name_the_function_is_set_to(self):
        # the deployed Lambda calls lambda_function.handler; a file without it fails every request with a 502
        self.assertTrue(callable(getattr(lam, 'handler', None)))
        self.assertEqual(lam.TOKEN_ENV, 'DDB_UPDATE_TOKEN')


if __name__ == '__main__':
    unittest.main()
