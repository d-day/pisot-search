"""Unit tests for cluster/orchestrator/ddb_idle_watchdog.py."""
import datetime
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ddb_idle_watchdog as wd  # noqa: E402


class FakeDdb:
    def __init__(self, rcu=200, wcu=200, status='ACTIVE', billing=None,
                 dec_today=0, last_dec=None, last_inc=None):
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
        if last_inc is not None:
            self.table['ProvisionedThroughput']['LastIncreaseDateTime'] = last_inc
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


class FakeCwByMetric:
    """Per-metric Sum per minute; unknown metrics return no datapoints."""

    def __init__(self, **sums):
        self.sums = sums

    def get_metric_statistics(self, MetricName, **kw):
        val = self.sums.get(MetricName, 0.0)
        return {'Datapoints': [{'Sum': val}]} if val else {'Datapoints': []}


def per_min(cap, fraction):
    """The per-minute Sum that uses `fraction` of `cap` units a second."""
    return cap * 60.0 * fraction


class AutoRaiseTests(unittest.TestCase):
    def run_raise(self, cap, cw, **kw):
        ddb = FakeDdb(rcu=cap, wcu=cap)
        res = wd.check_and_lower(ddb=ddb, cw=cw, auto_raise=True, **kw)
        return ddb, res

    def test_off_by_default(self):
        ddb = FakeDdb(rcu=25, wcu=25)
        res = wd.check_and_lower(ddb=ddb, cw=FakeCwByMetric(ConsumedWriteCapacityUnits=per_min(25, 0.8)))
        self.assertEqual(res['action'], 'noop')
        self.assertEqual(ddb.updates, [])

    def test_saturated_fleet_raises_one_rung(self):
        # Workers stop at 80% of the table, so 0.8 is what "wants more" looks like.
        for cap, target in ((25, 100), (100, 200), (200, 300), (300, 400), (400, 500)):
            ddb, res = self.run_raise(cap, FakeCwByMetric(ConsumedReadCapacityUnits=per_min(cap, 0.8)))
            self.assertEqual((res['action'], res['from'], res['to']), ('raised', cap, target))
            self.assertEqual(ddb.updates, [{
                'TableName': 'pisot-pieces',
                'ProvisionedThroughput': {'ReadCapacityUnits': target, 'WriteCapacityUnits': target},
            }])

    def test_throttle_events_alone_raise(self):
        ddb, res = self.run_raise(100, FakeCwByMetric(WriteThrottleEvents=3.0))
        self.assertEqual((res['action'], res['to'], res['throttle_events']), ('raised', 200, 3))

    def test_moderate_use_does_not_raise(self):
        ddb, res = self.run_raise(100, FakeCwByMetric(ConsumedWriteCapacityUnits=per_min(100, 0.5)))
        self.assertEqual(res['action'], 'skip')
        self.assertEqual(res['reason'], 'active')
        self.assertEqual(ddb.updates, [])

    def test_stops_at_ceiling(self):
        busy = FakeCwByMetric(ConsumedWriteCapacityUnits=per_min(500, 0.8))
        ddb, res = self.run_raise(500, busy)
        self.assertEqual((res['action'], res['reason']), ('skip', 'at_raise_ceiling'))
        ddb, res = self.run_raise(200, FakeCwByMetric(ConsumedWriteCapacityUnits=per_min(200, 0.8)), raise_max=200)
        self.assertEqual((res['action'], res['reason']), ('skip', 'at_raise_ceiling'))
        self.assertEqual(ddb.updates, [])

    def test_no_raise_while_table_updating_or_asymmetric(self):
        busy = FakeCwByMetric(ConsumedWriteCapacityUnits=per_min(100, 0.9))
        ddb = FakeDdb(rcu=100, wcu=100, status='UPDATING')
        res = wd.check_and_lower(ddb=ddb, cw=busy, auto_raise=True)
        self.assertEqual(res['reason'], 'status_UPDATING')
        ddb = FakeDdb(rcu=100, wcu=50)
        res = wd.check_and_lower(ddb=ddb, cw=busy, auto_raise=True)
        self.assertNotEqual(res['action'], 'raised')
        self.assertEqual(ddb.updates, [])

    def test_utilization_is_against_the_current_cap(self):
        # Just after 25 -> 100 the old traffic (20/s) is 20% of the new table: no second step.
        ddb, res = self.run_raise(100, FakeCwByMetric(ConsumedWriteCapacityUnits=per_min(25, 0.8)))
        self.assertNotEqual(res['action'], 'raised')
        self.assertEqual(ddb.updates, [])

    def test_data_from_before_the_last_increase_is_ignored(self):
        now = datetime.datetime(2026, 12, 28, 10, 0, tzinfo=datetime.timezone.utc)
        starts = []

        class SpyCw(FakeCwByMetric):
            def get_metric_statistics(self, MetricName, **kw):
                starts.append(kw['StartTime'])
                return super().get_metric_statistics(MetricName, **kw)

        busy = SpyCw(WriteThrottleEvents=4.0)
        # Raised 30 s ago: under a minute of new data, so no second step yet.
        ddb = FakeDdb(rcu=100, wcu=100, last_inc=now - datetime.timedelta(seconds=30))
        res = wd.check_and_lower(ddb=ddb, cw=busy, auto_raise=True, now=now)
        self.assertEqual((res['action'], res['reason']), ('skip', 'raise_settling'))
        self.assertEqual(ddb.updates, [])
        # Raised 100 s ago: the lookback starts one minute after the raise, not 3 min back.
        last_inc = now - datetime.timedelta(seconds=100)
        ddb = FakeDdb(rcu=100, wcu=100, last_inc=last_inc)
        res = wd.check_and_lower(ddb=ddb, cw=busy, auto_raise=True, now=now)
        self.assertEqual(res['action'], 'raised')
        self.assertTrue(starts and all(t == last_inc + datetime.timedelta(minutes=1) for t in starts[-4:]))
        # Raised long ago: normal 3-minute lookback.
        starts.clear()
        ddb = FakeDdb(rcu=100, wcu=100, last_inc=now - datetime.timedelta(hours=1))
        wd.check_and_lower(ddb=ddb, cw=busy, auto_raise=True, now=now)
        self.assertTrue(all(t == now - datetime.timedelta(minutes=3) for t in starts))

    def test_publishes_new_capacity_after_raise(self):
        import json as _json
        puts = []

        class FakeS3:
            def put_object(self, **kw):
                puts.append(kw)

        ddb = FakeDdb(rcu=25, wcu=25)
        wd.check_and_lower(ddb=ddb, cw=FakeCwByMetric(ConsumedWriteCapacityUnits=per_min(25, 0.8)),
                           s3=FakeS3(), status_bucket='b', auto_raise=True)
        doc = _json.loads(puts[0]['Body'].decode('utf-8'))
        self.assertEqual((doc['actual'], doc['action']), (100, 'raised'))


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


if __name__ == '__main__':
    unittest.main()
