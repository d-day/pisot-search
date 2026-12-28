"""Unit tests for authenticated DynamoDB symmetric capacity step-up helper.

Run: python3 cluster/orchestrator/test_ddb_escalate.py
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ddb_escalate as de  # noqa: E402


class FakeDdb:
    def __init__(self):
        self.calls = []

    def update_table(self, **kwargs):
        self.calls.append(kwargs)
        return {}


class TestDdbEscalate(unittest.TestCase):
    def test_disabled_without_secret(self):
        with self.assertRaises(de.EscalationError) as ctx:
            de.escalate_table(100, 25, auth_header='Bearer x', secret='', table_name='t', client=FakeDdb())
        self.assertEqual(ctx.exception.status, 503)

    def test_auth_rejected(self):
        for hdr in (None, '', 'Basic abc', 'Bearer wrong'):
            with self.assertRaises(de.EscalationError) as ctx:
                de.escalate_table(100, 25, auth_header=hdr, secret='tok', table_name='t', client=FakeDdb())
            self.assertEqual(ctx.exception.status, 401)

    def test_invalid_targets_and_bounds(self):
        for target, current in (
            (0, 0), (25, 0), (50, 25), (150, 100), (501, 100), (600, 25),
            (True, 0), ('100', 25), (100, 100), (100, 150), (200, 200), (500, 500), (100, -1),
        ):
            with self.assertRaises(de.EscalationError) as ctx:
                de.escalate_table(target, current, auth_header='Bearer tok', secret='tok',
                                  table_name='t', client=FakeDdb())
            self.assertEqual(ctx.exception.status, 400, (target, current))

    def test_symmetric_update_25_to_100_and_100_to_200(self):
        fake = FakeDdb()
        res1 = de.escalate_table(100, 25, auth_header='Bearer tok', secret='tok',
                                 table_name='pisot-pieces', client=fake)
        res2 = de.escalate_table(200, 100, auth_header='Bearer tok', secret='tok',
                                 table_name='pisot-pieces', client=fake)
        res3 = de.escalate_table(300, 200, auth_header='Bearer tok', secret='tok',
                                 table_name='pisot-pieces', client=fake)
        res4 = de.escalate_table(400, 300, auth_header='Bearer tok', secret='tok',
                                 table_name='pisot-pieces', client=fake)
        res5 = de.escalate_table(500, 400, auth_header='Bearer tok', secret='tok',
                                 table_name='pisot-pieces', client=fake)
        self.assertEqual([r['actual'] for r in (res1, res2, res3, res4, res5)], [100, 200, 300, 400, 500])
        self.assertEqual(fake.calls, [
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 100, 'WriteCapacityUnits': 100}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 200, 'WriteCapacityUnits': 200}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 300, 'WriteCapacityUnits': 300}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 400, 'WriteCapacityUnits': 400}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 500, 'WriteCapacityUnits': 500}},
        ])

    def test_unconfigured_table_returns_501(self):
        with self.assertRaises(de.EscalationError) as ctx:
            de.escalate_table(100, 25, auth_header='Bearer tok', secret='tok', table_name='', client=None)
        self.assertEqual(ctx.exception.status, 501)


if __name__ == '__main__':
    unittest.main()
