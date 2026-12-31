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
            (0, 0), (25, 0), (50, 25), (150, 100), (701, 100), (800, 25),
            (True, 0), ('100', 25), (100, 100), (100, 150), (200, 200), (700, 700), (100, -1),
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
        res6 = de.escalate_table(600, 500, auth_header='Bearer tok', secret='tok',
                                 table_name='pisot-pieces', client=fake)
        res7 = de.escalate_table(700, 600, auth_header='Bearer tok', secret='tok',
                                 table_name='pisot-pieces', client=fake)
        self.assertEqual([r['actual'] for r in (res1, res2, res3, res4, res5, res6, res7)],
                         [100, 200, 300, 400, 500, 600, 700])
        self.assertEqual(fake.calls, [
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 100, 'WriteCapacityUnits': 100}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 200, 'WriteCapacityUnits': 200}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 300, 'WriteCapacityUnits': 300}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 400, 'WriteCapacityUnits': 400}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 500, 'WriteCapacityUnits': 500}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 600, 'WriteCapacityUnits': 600}},
            {'TableName': 'pisot-pieces', 'ProvisionedThroughput': {'ReadCapacityUnits': 700, 'WriteCapacityUnits': 700}},
        ])

    def test_unconfigured_table_returns_501(self):
        with self.assertRaises(de.EscalationError) as ctx:
            de.escalate_table(100, 25, auth_header='Bearer tok', secret='tok', table_name='', client=None)
        self.assertEqual(ctx.exception.status, 501)

    def test_describe_table_blocks_downgrade_from_stale_caller(self):
        """Regression (SM-BUG-15): stale current=25 must never downgrade a live 300-unit table."""
        class LiveDdb(FakeDdb):
            def __init__(self, rcu=300, wcu=300, status='ACTIVE'):
                super().__init__()
                self.rcu, self.wcu, self.status = rcu, wcu, status

            def describe_table(self, TableName):
                return {'Table': {
                    'TableStatus': self.status,
                    'ProvisionedThroughput': {'ReadCapacityUnits': self.rcu, 'WriteCapacityUnits': self.wcu},
                }}

        live = LiveDdb(rcu=300, wcu=300)
        with self.assertRaises(de.EscalationError) as ctx:
            de.escalate_table(100, 25, auth_header='Bearer tok', secret='tok',
                              table_name='pisot-pieces', client=live)
        self.assertEqual(ctx.exception.status, 400)
        self.assertEqual(live.calls, [])

        updating = LiveDdb(rcu=100, wcu=100, status='UPDATING')
        with self.assertRaises(de.EscalationError) as ctx:
            de.escalate_table(200, 100, auth_header='Bearer tok', secret='tok',
                              table_name='pisot-pieces', client=updating)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(updating.calls, [])

        # Stepping above live 300 succeeds cleanly.
        res = de.escalate_table(400, 25, auth_header='Bearer tok', secret='tok',
                                table_name='pisot-pieces', client=live)
        self.assertEqual(res['actual'], 400)
        self.assertEqual(len(live.calls), 1)

    def test_resource_in_use_mapped_to_409(self):
        class BusyError(Exception):
            response = {'Error': {'Code': 'ResourceInUseException'}}

        class BusyDdb:
            def update_table(self, **kw):
                raise BusyError('updating')

        with self.assertRaises(de.EscalationError) as ctx:
            de.escalate_table(100, 25, auth_header='Bearer tok', secret='tok',
                              table_name='pisot-pieces', client=BusyDdb())
        self.assertEqual(ctx.exception.status, 409)

    def test_describe_table_access_denied_falls_back_to_current(self):
        class DeniedError(Exception):
            response = {'Error': {'Code': 'AccessDeniedException'}}

        class UpdateOnlyDdb(FakeDdb):
            def describe_table(self, TableName):
                raise DeniedError('not authorized to perform dynamodb:DescribeTable')

        ddb = UpdateOnlyDdb()
        res = de.escalate_table(100, 25, auth_header='Bearer tok', secret='tok',
                                table_name='pisot-pieces', client=ddb)
        self.assertEqual(res['actual'], 100)
        self.assertEqual(len(ddb.calls), 1)


class TestPoolTable(unittest.TestCase):
    """A request may name one of the pool tables (PISOT_DDB_TABLES); any other name is refused."""
    POOL = 'main-table:us-east-1,second-table:us-east-2'

    def raise_it(self, **kw):
        ddb = FakeDdb()
        out = de.escalate_table(100, 25, auth_header='Bearer tok', secret='tok', table_name='main-table',
                                client=ddb, tables=self.POOL, **kw)
        return out, ddb

    def test_no_table_raises_the_default_as_before(self):
        out, ddb = self.raise_it()
        self.assertEqual((out['table'], ddb.calls[0]['TableName']), ('main-table', 'main-table'))

    def test_a_pool_table_is_raised_by_name(self):
        out, ddb = self.raise_it(table='second-table')
        self.assertEqual((out['table'], ddb.calls[0]['TableName']), ('second-table', 'second-table'))

    def test_the_default_may_be_named_too(self):
        out, _ = self.raise_it(table='main-table')
        self.assertEqual(out['table'], 'main-table')

    def test_other_names_are_refused_and_nothing_is_updated(self):
        for bad in ('other-table', 7, ['second-table']):
            ddb = FakeDdb()
            with self.assertRaises(de.EscalationError) as ctx:
                de.escalate_table(100, 25, auth_header='Bearer tok', secret='tok', table_name='main-table',
                                  client=ddb, tables=self.POOL, table=bad)
            self.assertEqual(ctx.exception.status, 400)
            self.assertEqual(ddb.calls, [])

    def test_without_a_pool_setting_only_the_default_is_served(self):
        with self.assertRaises(de.EscalationError):
            de.escalate_table(100, 25, auth_header='Bearer tok', secret='tok', table_name='main-table',
                              client=FakeDdb(), tables='', table='second-table')

    def test_serves_parses_the_setting(self):
        self.assertEqual(de.serves(self.POOL), {'main-table': 'us-east-1', 'second-table': 'us-east-2'})
        self.assertEqual(de.serves(''), {})
        self.assertEqual(de.serves('x'), {})


if __name__ == '__main__':
    unittest.main()
