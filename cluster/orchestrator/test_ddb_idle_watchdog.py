"""Unit tests for cluster/orchestrator/ddb_idle_watchdog.py."""
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ddb_idle_watchdog as wd  # noqa: E402


class FakeDdb:
    def __init__(self, rcu=200, wcu=200, status='ACTIVE', billing=None,
                 dec_today=0, last_dec=None):
        self.table = {
            'TableStatus': status,
            'ProvisionedThroughput': {
                'ReadCapacityUnits': rcu,
                'WriteCapacityUnits': wcu,
                'NumberOfDecreasesToday': dec_today,
            },
        }
        if last_dec is not None:
            self.table['ProvisionedThroughput']['LastDecreaseDateTime'] = last_dec
        if billing:
            self.table['BillingModeSummary'] = {'BillingMode': billing}
        self.updates = []

    def describe_table(self, TableName):
        return {'Table': self.table}

    def update_table(self, **kw):
        self.updates.append(kw)


class FakeCw:
    def __init__(self, w_max=0.0, r_max=0.0):
        self.w_max = w_max
        self.r_max = r_max

    def get_metric_statistics(self, MetricName, **kw):
        val = self.w_max if 'Write' in MetricName else self.r_max
        return {'Datapoints': [{'Sum': val}]} if val else {'Datapoints': []}


class WatchdogTests(unittest.TestCase):
    def test_noop_when_already_at_base(self):
        ddb = FakeDdb(rcu=25, wcu=25)
        res = wd.check_and_lower(ddb=ddb, cw=FakeCw())
        self.assertEqual(res['action'], 'noop')
        self.assertEqual(ddb.updates, [])

    def test_skip_when_updating_or_on_demand(self):
        ddb1 = FakeDdb(status='UPDATING')
        self.assertEqual(wd.check_and_lower(ddb=ddb1, cw=FakeCw())['reason'], 'status_UPDATING')
        ddb2 = FakeDdb(billing='PAY_PER_REQUEST')
        self.assertEqual(wd.check_and_lower(ddb=ddb2, cw=FakeCw())['reason'], 'on_demand')
        self.assertEqual(ddb1.updates + ddb2.updates, [])

    def test_skip_on_post_4_decrease_cooldown(self):
        now = datetime.datetime(2026, 12, 28, 8, 0, tzinfo=datetime.timezone.utc)
        last_dec = now - datetime.timedelta(minutes=20)
        ddb = FakeDdb(rcu=200, wcu=200, dec_today=5, last_dec=last_dec)
        res = wd.check_and_lower(ddb=ddb, cw=FakeCw(), now=now)
        self.assertEqual(res['action'], 'skip')
        self.assertEqual(res['reason'], 'decrease_cooldown')
        self.assertEqual(ddb.updates, [])

    def test_skip_when_active(self):
        ddb = FakeDdb(rcu=200, wcu=200)
        res = wd.check_and_lower(ddb=ddb, cw=FakeCw(w_max=12.0), idle_minutes=20)
        self.assertEqual(res['action'], 'skip')
        self.assertEqual(res['reason'], 'active')
        self.assertEqual(ddb.updates, [])

    def test_lowers_directly_to_25_when_idle_and_cooldown_clear(self):
        now = datetime.datetime(2026, 12, 28, 8, 0, tzinfo=datetime.timezone.utc)
        last_dec = now - datetime.timedelta(hours=2)
        ddb = FakeDdb(rcu=200, wcu=200, dec_today=5, last_dec=last_dec)
        res = wd.check_and_lower(ddb=ddb, cw=FakeCw(w_max=0.0, r_max=0.0), now=now)
        self.assertEqual(res['action'], 'lowered')
        self.assertEqual(res['to'], 25)
        self.assertEqual(ddb.updates, [{
            'TableName': 'pisot-pieces',
            'ProvisionedThroughput': {'ReadCapacityUnits': 25, 'WriteCapacityUnits': 25},
        }])

    def test_publishes_status_ddb_json_when_s3_configured(self):
        import json as _json
        puts = []

        class FakeS3:
            def put_object(self, **kw):
                puts.append(kw)

        now = datetime.datetime(2026, 12, 28, 9, 0, tzinfo=datetime.timezone.utc)
        last_dec = now - datetime.timedelta(hours=2)
        ddb = FakeDdb(rcu=400, wcu=400, dec_today=5, last_dec=last_dec)
        res = wd.check_and_lower(
            ddb=ddb, cw=FakeCw(w_max=0.0, r_max=0.0),
            s3=FakeS3(), status_bucket='example-status', status_key='status_ddb.json',
            now=now,
        )
        self.assertEqual(res['action'], 'lowered')
        self.assertEqual(len(puts), 1)
        doc = _json.loads(puts[0]['Body'].decode('utf-8'))
        self.assertEqual(puts[0]['Bucket'], 'example-status')
        self.assertEqual(puts[0]['Key'], 'status_ddb.json')
        self.assertEqual(doc['actual'], 25)
        self.assertEqual(doc['max'], 500)
        self.assertEqual(doc['action'], 'lowered')

    def test_skip_when_recently_raised_during_cloudwatch_lag(self):
        """Regression (SM-BUG-16): must not undo a fresh raise before idle_minutes have elapsed."""
        now = datetime.datetime(2026, 12, 28, 9, 0, tzinfo=datetime.timezone.utc)
        ddb = FakeDdb(rcu=200, wcu=200)
        ddb.table['ProvisionedThroughput']['LastIncreaseDateTime'] = now - datetime.timedelta(seconds=45)
        res = wd.check_and_lower(ddb=ddb, cw=FakeCw(w_max=0.0, r_max=0.0), idle_minutes=20, now=now)
        self.assertEqual(res['action'], 'skip')
        self.assertEqual(res['reason'], 'recently_raised')
        self.assertEqual(ddb.updates, [])

    def test_update_table_resource_in_use_skips_cleanly(self):
        class BusyError(Exception):
            response = {'Error': {'Code': 'ResourceInUseException'}}

        class BusyDdb(FakeDdb):
            def update_table(self, **kw):
                raise BusyError('in use')

        now = datetime.datetime(2026, 12, 28, 9, 0, tzinfo=datetime.timezone.utc)
        res = wd.check_and_lower(ddb=BusyDdb(rcu=200, wcu=200), cw=FakeCw(0.0, 0.0), now=now)
        self.assertEqual(res['action'], 'skip')
        self.assertEqual(res['reason'], 'updating')


if __name__ == '__main__':
    unittest.main()
