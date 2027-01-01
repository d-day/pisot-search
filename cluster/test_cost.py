"""Tests for the cost ledger (cluster/cost.py): the node sidecar, the daily rows, the billed
figures and the report. No S3, no cloud: an in-memory fake stands in for the bucket.

Run:  python3 -m unittest cluster.test_cost -v
"""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cost  # noqa: E402
import example_nodes  # noqa: E402

T0 = 1_797_000_000 - (1_797_000_000 % 3600)         # a whole UTC hour
DAY = cost.day_of(T0)


try:
    from botocore.exceptions import ClientError as _ClientError
except Exception:                                   # no boto3: s3_queue treats any error as one
    _ClientError = None


def setUpModule():
    example_nodes.no_real_files(cost.node_facts)      # a laptop's real cluster files must not change an answer


def s3_error(text):
    return _ClientError({'Error': {'Code': text, 'Message': text}}, 'PutObject') if _ClientError else RuntimeError(text)


class FakeS3:
    """Just enough of the S3 client: put, get, list in pages, with If-None-Match."""

    def __init__(self, page=1000):
        self.objs, self.fail_puts, self.page = {}, False, page

    def put_object(self, Bucket, Key, Body, IfNoneMatch=None, IfMatch=None, **kw):
        if self.fail_puts:
            raise s3_error('S3 is down')
        if IfNoneMatch and Key in self.objs:
            raise s3_error('PreconditionFailed')
        self.objs[Key] = Body if isinstance(Body, bytes) else Body.encode()

    def get_object(self, Bucket, Key):
        if Key not in self.objs:
            raise RuntimeError('NoSuchKey')
        return {'Body': io.BytesIO(self.objs[Key])}

    def list_objects_v2(self, Bucket, Prefix, ContinuationToken=None):
        keys = [k for k in sorted(self.objs) if k.startswith(Prefix)]
        start = int(ContinuationToken or 0)
        more = start + self.page < len(keys)
        return {'Contents': [{'Key': k} for k in keys[start:start + self.page]], 'IsTruncated': more,
                'NextContinuationToken': str(start + self.page) if more else None}


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


def store_with(fake):
    return cost.CostStore('s3://bucket/cost', client=fake)


def records(path):
    with open(path) as f:
        return [json.loads(line) for line in f]


class Labels(unittest.TestCase):
    def test_known_kinds_and_ids(self):
        self.assertEqual(cost.label_parts('proof:bench-1'), ('proof', 'bench-1'))
        self.assertEqual(cost.label_parts('drain'), ('drain', ''))
        self.assertEqual(cost.label_parts('grace:out-of-work'), ('grace', 'out-of-work'))

    def test_unknown_kind_and_odd_characters(self):
        self.assertEqual(cost.label_parts('whatever:x'), ('other', 'x'))
        self.assertEqual(cost.label_parts('test:a b/../c')[1], 'ab..c')
        self.assertEqual(cost.label_parts('')[0], 'other')

    def test_hours_do_not_cross(self):
        self.assertEqual(list(cost.split_hours(T0 + 3500, T0 + 3700)), [(T0 + 3500, T0 + 3600), (T0 + 3600, T0 + 3700)])
        self.assertEqual(list(cost.split_hours(5, 5)), [])


class WatcherTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.fake = FakeS3()
        self.clock = Clock(T0 + 600)

    def watcher(self, uptime=300, store=True, rate=0.60):
        return cost.Watcher('n1', rate, self.dir, store_with(self.fake) if store else None,
                            clock=self.clock, uptime=lambda: uptime, sleep=lambda s: None)

    def label(self, text):
        with open(os.path.join(self.dir, cost.ACTIVITY_NAME), 'w') as f:
            f.write(text + '\n')

    def test_boot_then_activities_add_up(self):
        w = self.watcher(uptime=300)                # up since T0 + 300
        w.begin()
        self.label('proof:job-a')
        self.clock.now += 120
        w.step()
        self.label('drain')
        self.clock.now += 30
        w.step()
        recs = records(w.local.path)
        self.assertEqual([(r['kind'], r['id'], r['secs']) for r in recs],
                         [('boot', '', 300), ('proof', 'job-a', 120), ('drain', '', 30)])
        self.assertAlmostEqual(sum(r['usd'] for r in recs), 0.60 * 450 / 3600, places=5)

    def test_no_missing_time_between_records(self):
        w = self.watcher(uptime=100)
        w.begin()
        for _ in range(5):
            self.clock.now += 61
            w.step()
        recs = records(w.local.path)
        for a, b in zip(recs, recs[1:]):
            self.assertEqual(a['ts'] + a['secs'], b['ts'])

    def test_records_split_at_the_hour(self):
        self.clock.now = T0 + 3590
        w = self.watcher(uptime=0)
        w.begin()
        self.clock.now = T0 + 3700
        self.label('test:t1')
        w.step()
        recs = records(w.local.path)
        self.assertEqual([(cost.hour_key(r['ts']), r['secs']) for r in recs],
                         [(cost.hour_key(T0), 10), (cost.hour_key(T0 + 3600), 100)])

    def test_restart_in_the_same_boot_counts_the_gap(self):
        w = self.watcher(uptime=600)
        w.begin()
        self.clock.now += 60
        w.step()
        self.clock.now += 20                        # nothing ran for 20 s
        w2 = self.watcher(uptime=680)
        w2.begin()
        gap = records(w2.local.path)[-1]
        self.assertEqual((gap['kind'], gap['secs']), ('gap', 20))

    def test_a_new_boot_starts_at_the_boot_not_at_the_old_end(self):
        w = self.watcher(uptime=600)
        w.begin()
        self.clock.now += 3600                      # off for a while, then booted 100 s ago
        w2 = self.watcher(uptime=100)
        w2.begin()
        last = records(w2.local.path)[-1]
        self.assertEqual((last['kind'], last['secs']), ('boot', 100))

    def test_missing_label_is_other_not_a_crash(self):
        w = self.watcher(uptime=0)
        w.begin()
        self.clock.now += 60
        w.step()
        self.assertEqual(records(w.local.path)[-1]['kind'], 'other')

    def test_uploads_one_object_per_hour_and_retries(self):
        w = self.watcher(uptime=0)
        w.begin()
        self.fake.fail_puts = True
        self.label('proof')
        self.clock.now += 60
        w.step()
        self.assertEqual(self.fake.objs, {})
        self.assertTrue(w.dirty)                    # kept for the next try
        self.fake.fail_puts = False
        self.clock.now += 60
        w.step()
        key = f'cost/minutes/n1/{cost.hour_key(T0 + 600)}.jsonl'
        self.assertIn(key, self.fake.objs)
        self.assertEqual(len(self.fake.objs[key].decode().splitlines()), 2)
        self.assertFalse(w.dirty)

    def test_a_restart_uploads_what_an_outage_left(self):
        w = self.watcher(uptime=0)
        w.begin()
        self.fake.fail_puts = True
        self.clock.now += 60
        w.step()
        self.fake.fail_puts = False
        w2 = self.watcher(uptime=60)
        w2.step()
        self.assertTrue(any(k.startswith('cost/minutes/n1/') for k in self.fake.objs))

    def test_stopping_counts_the_partial_minute(self):
        w = self.watcher(uptime=0)
        ticks = {'n': 0}

        def sleep(_):
            ticks['n'] += 1
            self.clock.now += 1
            if ticks['n'] == 90:
                w.stopping = True
        w.sleep = sleep
        w.run()
        recs = records(w.local.path)
        self.assertEqual(sum(r['secs'] for r in recs), 90)
        self.assertEqual(recs[-1]['ts'] + recs[-1]['secs'], T0 + 600 + 90)

    def test_without_uptime_nothing_is_invented(self):
        w = cost.Watcher('n1', 0.6, self.dir, None, clock=self.clock, uptime=lambda: None, sleep=lambda s: None)
        w.begin()
        self.assertFalse(os.path.exists(w.local.path))

    def test_a_clock_that_goes_back_adds_nothing(self):
        w = self.watcher(uptime=0)
        w.begin()
        self.clock.now += 60
        w.step()
        self.clock.now -= 30
        w.step()
        self.assertEqual(sum(r['secs'] for r in records(w.local.path)), 60)

    def test_a_torn_last_line_is_not_glued_to_the_next_record(self):
        path = os.path.join(self.dir, cost.LEDGER_NAME)
        good = {'ts': T0, 'secs': 60, 'node': 'n1', 'kind': 'proof', 'id': '', 'rate': 0.6, 'usd': 0.01}
        with open(path, 'w') as f:
            f.write(json.dumps(good) + '\n' + '{"ts": 17970')              # power cut mid-line
            f.write('\n' + json.dumps({'no': 'ts'}))                       # and a line with no ts
        w = self.watcher(uptime=100)                                       # must start, not die
        w.begin()
        lines = open(path).read().splitlines()
        self.assertTrue(all(l.startswith('{') for l in lines))
        self.assertEqual(w.local.covered_until() >= T0 + 60, True)

    def test_an_outage_longer_than_the_memory_still_uploads_everything(self):
        w = self.watcher(uptime=0)
        w.begin()
        self.fake.fail_puts = True
        for _ in range(8 * 60):                                             # eight hours of minutes
            self.clock.now += 60
            w.step()
        self.assertEqual(self.fake.objs, {})
        w2 = self.watcher(uptime=3600)                                      # a restart in the middle of it
        self.fake.fail_puts = False
        w2.step()
        hours = {k.rsplit('/', 1)[1] for k in self.fake.objs if k.startswith('cost/minutes/n1/')}
        want = {cost.hour_key(T0 + 600 + k * 3600) + '.jsonl' for k in range(9)}
        self.assertTrue(want <= hours, sorted(want - hours))
        total = sum(len(v.decode().splitlines()) for v in self.fake.objs.values())
        self.assertEqual(total, len(records(w2.local.path)))

    def test_memory_is_bounded_once_hours_are_uploaded(self):
        w = self.watcher(uptime=0)
        w.begin()
        for _ in range(6 * 60):
            self.clock.now += 60
            w.step()
        self.assertLessEqual(len(w.local.hours), 2)                         # the current hour, at most one more
        marker = open(os.path.join(self.dir, cost.UPLOADED_NAME)).read()
        self.assertEqual(marker < cost.hour_key(self.clock.now), True)
        w2 = self.watcher(uptime=3600)
        self.assertLessEqual(len(w2.local.hours), 2)                        # a restart does not reload it all

    def test_local_only_keeps_one_hour_in_memory(self):
        w = self.watcher(uptime=0, store=False)
        w.begin()
        for _ in range(5 * 60):
            self.clock.now += 60
            w.step()
        self.assertLessEqual(len(w.local.hours), 2)

    def test_zero_rate_still_records_time(self):
        w = self.watcher(uptime=0, rate=0)
        w.begin()
        self.clock.now += 60
        w.step()
        self.assertEqual(records(w.local.path)[-1]['usd'], 0)


@unittest.skipIf(cost.fcntl is None, 'needs file locks (Linux)')
class LockTest(unittest.TestCase):
    def test_a_new_sidecar_waits_for_the_old_one_to_finish(self):
        import threading
        path = os.path.join(tempfile.mkdtemp(), 'l.lock')
        old = cost.take_lock(path, wait=1)
        self.assertIsNotNone(old)
        threading.Timer(0.6, old.close).start()                             # the old sidecar ends
        new = cost.take_lock(path, wait=5)
        self.assertIsNotNone(new)

    def test_gives_up_after_the_wait(self):
        path = os.path.join(tempfile.mkdtemp(), 'l.lock')
        old = cost.take_lock(path, wait=1)
        self.assertIsNone(cost.take_lock(path, wait=0.7))
        old.close()


class StandingAndBilled(unittest.TestCase):
    def setUp(self):
        self.fake = FakeS3()
        self.store = store_with(self.fake)
        self.cfg = {'nodes': {'aws-east1': 'aws'},
                    'standing': [{'name': 'east1 disk', 'node': 'aws-east1', 'usd_per_month': 4.0},
                                 {'name': 'snapshot', 'cloud': 'aws', 'usd_per_month': 2.0}]}

    def test_daily_rows_are_written_once(self):
        today = cost.day_of(T0)
        first = cost.standing(self.store, self.cfg, 3, today=today)
        self.assertEqual(len(first), 3)
        self.cfg['standing'][0]['usd_per_month'] = 100.0
        self.assertEqual(cost.standing(self.store, self.cfg, 3, today=today), [])      # history is kept
        row = self.store.get_json(f'standing/{first[0]}.json')
        self.assertAlmostEqual(row['items'][0]['usd'], 4.0 / (365 / 12), places=4)
        self.assertEqual(row['items'][0]['cloud'], 'aws')

    def test_cost_explorer_answer_is_read(self):
        answer = {'ResultsByTime': [
            {'TimePeriod': {'Start': '2026-12-20', 'End': '2026-12-21'},
             'Groups': [{'Keys': ['Amazon EC2'], 'Metrics': {'UnblendedCost': {'Amount': '10.50'}}},
                        {'Keys': ['Amazon S3'], 'Metrics': {'UnblendedCost': {'Amount': '0.25'}}}]}]}

        class P:
            returncode, stdout, stderr = 0, json.dumps(answer), ''
        seen = {}

        def run(cmd, **kw):
            seen['cmd'] = cmd
            return P()
        out = cost.fetch_aws_billed('2026-12-20', '2026-12-21', run=run)
        self.assertEqual(out['2026-12-20']['usd'], 10.75)
        flt = json.loads(seen['cmd'][seen['cmd'].index('--filter') + 1])
        self.assertEqual(flt['Dimensions']['Values'], cost.CE_USAGE)                       # usage only
        self.assertNotIn('Credit', flt['Dimensions']['Values'])
        self.assertFalse(out['2026-12-20']['estimated'])

    def test_cost_explorer_pages_and_estimated_flag(self):
        pages = [{'ResultsByTime': [{'TimePeriod': {'Start': '2026-12-21'}, 'Estimated': True,
                                     'Groups': [{'Keys': ['Amazon EC2'], 'Metrics': {'UnblendedCost': {'Amount': '1'}}}]}],
                  'NextPageToken': 'p2'},
                 {'ResultsByTime': [{'TimePeriod': {'Start': '2026-12-21'}, 'Estimated': True,
                                     'Groups': [{'Keys': ['Amazon S3'], 'Metrics': {'UnblendedCost': {'Amount': '0.5'}}}]}]}]
        calls = []

        class P:
            returncode, stderr = 0, ''

            def __init__(self, body):
                self.stdout = json.dumps(body)

        def run(cmd, **kw):
            calls.append(cmd)
            return P(pages[len(calls) - 1])
        out = cost.fetch_aws_billed('2026-12-21', '2026-12-22', run=run)
        self.assertEqual(out['2026-12-21']['usd'], 1.5)
        self.assertTrue(out['2026-12-21']['estimated'])
        self.assertIn('p2', calls[1])

    def test_cost_explorer_groups_by_the_node_tag(self):
        g = lambda svc, tag, usd: {'Keys': [svc, f'pisot-cluster${tag}'], 'Metrics': {'UnblendedCost': {'Amount': str(usd)}}}  # noqa: E731
        answer = {'ResultsByTime': [
            {'TimePeriod': {'Start': '2026-12-26'}, 'Groups': [g('Amazon EC2', 'aws-east1', 8.0), g('Amazon EC2', 'aws-east2', 2.0),
                                                                g('Amazon EC2', 'aws-east1', 0.5), g('Amazon S3', '', 0.5)]},
            {'TimePeriod': {'Start': '2026-12-25'}, 'Groups': [g('Amazon EC2', '', 4.0)]}]}   # before the tag counted: nothing tagged

        class P:
            returncode, stdout, stderr = 0, json.dumps(answer), ''
        seen = {}

        def run(cmd, **kw):
            seen['cmd'] = cmd
            return P()
        out = cost.fetch_aws_billed('2026-12-25', '2026-12-27', run=run)
        self.assertIn('Type=TAG,Key=pisot-cluster', seen['cmd'])                           # one request: service and tag together
        self.assertEqual(out['2026-12-26']['by_node'], {'aws-east1': 8.5, 'aws-east2': 2.0})
        self.assertEqual(out['2026-12-26']['usd'], 11.0)                                   # the untagged $0.50 is still in the day
        self.assertNotIn('by_node', out['2026-12-25'])                                     # no tag data: not a day of zeros
        summary = cost.build_billed_summary(None, {'aws': ('ok', out)}, 1.0, '2026-12-01')
        rows = {r['date']: r for r in summary['clouds']['aws']['days']}
        self.assertEqual(rows['2026-12-26']['by_node'], {'aws-east1': 8.5, 'aws-east2': 2.0})
        self.assertNotIn('by_node', rows['2026-12-25'])
        self.assertNotIn('by_service', json.dumps(summary))                                # still no service breakdown

    def test_cost_explorer_failure_raises(self):
        class P:
            returncode, stdout, stderr = 255, '', 'AccessDenied'
        with self.assertRaises(OSError):
            cost.fetch_aws_billed('2026-12-20', '2026-12-21', run=lambda *a, **k: P())

    def test_a_figure_recorded_by_hand_says_so(self):
        self.assertTrue(cost.record_billed(self.store, 'gcp', '2026-12-20', 3.02, 'manual', 'console'))
        obj = self.store.get_json('billed/gcp/2026-12-20.json')
        self.assertEqual((obj['source'], obj['usd'], obj['note']), ('manual', 3.02, 'console'))


class ReportTest(unittest.TestCase):
    def rec(self, node, ts, secs, kind, ident='', rate=0.6):
        return {'ts': ts, 'secs': secs, 'node': node, 'kind': kind, 'id': ident, 'rate': rate,
                'usd': round(rate * secs / 3600, 6)}

    def test_totals_and_the_gap_over_billed_days_only(self):
        d1, d2 = DAY, cost.day_of(T0 + 86400)
        recs = [self.rec('a', T0, 3600, 'proof', 'j1'), self.rec('a', T0 + 3600, 1800, 'test', 't1'),
                self.rec('a', T0 + 86400, 3600, 'idle'),              # day 2 has no billed row
                self.rec('g', T0, 3600, 'hold', rate=0.45)]
        stand = [{'date': d1, 'items': [{'name': 'disk', 'node': 'a', 'cloud': 'aws', 'usd': 0.10}]}]
        billed = [{'cloud': 'aws', 'date': d1, 'usd': 1.50, 'source': 'cost-explorer', 'final': True}]
        rep = cost.build_report(recs, stand, billed, {'a': 'aws'}, d1, d2)
        self.assertAlmostEqual(rep['compute_usd'], 0.6 + 0.3 + 0.6 + 0.45, places=4)
        self.assertAlmostEqual(rep['standing_usd'], 0.10, places=4)
        aws = rep['billed']['aws']
        self.assertEqual(aws['days'], 1)
        self.assertAlmostEqual(aws['modelled'], 0.6 + 0.3 + 0.10, places=4)       # day 1 only, node a only
        self.assertAlmostEqual(aws['gap'], 1.50 - 1.00, places=4)
        self.assertEqual(rep['nodes_without_cloud'], ['g'])
        self.assertEqual(rep['by_job']['proof:j1'], 0.6)

    def test_zero_rate_and_provisional_days_are_flagged(self):
        recs = [self.rec('a', T0, 60, 'proof', rate=0)]
        billed = [{'cloud': 'aws', 'date': DAY, 'usd': 1.0, 'source': 'cost-explorer', 'final': False}]
        rep = cost.build_report(recs, [], billed, {'a': 'aws'}, DAY, DAY)
        self.assertEqual(rep['nodes_without_rate'], ['a'])
        self.assertEqual(rep['provisional_days'], [DAY])
        text = cost.format_report(rep)
        self.assertIn('no hourly rate', text)
        self.assertIn('still revised', text)

    def test_report_from_the_bucket_ignores_duplicates_and_other_days(self):
        fake = FakeS3()
        store = store_with(fake)
        line = json.dumps(self.rec('a', T0, 600, 'proof')) + '\n'
        fake.objs[f'cost/minutes/a/{cost.hour_key(T0)}.jsonl'] = (line * 2).encode()     # the same minute twice
        fake.objs[f'cost/minutes/a/{cost.hour_key(T0 - 86400)}.jsonl'] = line.encode()   # the day before
        rep = cost.report(store, {'nodes': {'a': 'aws'}, 'standing': []}, DAY, DAY)
        self.assertAlmostEqual(rep['compute_usd'], 0.6 * 600 / 3600, places=4)

    def test_the_report_reads_with_a_plain_boto3_client_not_the_aws_command(self):
        # On a host whose boto3 is too old for conditional writes, S3WorkQueue falls back to one `aws` call per
        # object; the report must hand CostStore a plain client so it never does (it loaded the orchestrator to
        # a load average of 46). Other commands are left as they were.
        seen = {}

        class Spy:
            def __init__(self, uri, client=None, quick=False):
                seen['client'] = client

        sentinel = object()
        with mock.patch.object(cost, 'CostStore', Spy), mock.patch.object(cost, 'reading_client', lambda: sentinel), \
                mock.patch.object(cost, 'report', lambda *a, **k: {}), \
                mock.patch.object(cost, 'format_report', lambda rep: ''), \
                mock.patch.object(cost, 'load_config', lambda p: {'nodes': {}, 'standing': []}):
            cost.main(['report', '--uri', 's3://b/cost'])
            self.assertIs(seen['client'], sentinel)
            seen.clear()
            with self.assertRaises(Exception):                      # the spy has no methods: the store was made, enough
                cost.main(['standing', '--uri', 's3://b/cost'])
        self.assertIsNone(seen.get('client', 'unset'))

    def test_reading_client_is_none_without_boto3(self):
        with mock.patch.dict(sys.modules, {'boto3': None}):
            self.assertIsNone(cost.reading_client())

    def test_warns_when_a_node_or_standing_rows_are_missing(self):
        recs = [self.rec('a', T0, 3600, 'proof')]                       # node b has no records that day
        billed = [{'cloud': 'aws', 'date': DAY, 'usd': 5.0, 'source': 'cost-explorer', 'final': True}]
        rep = cost.build_report(recs, [], billed, {'a': 'aws', 'b': 'aws'}, DAY, DAY)
        self.assertEqual(rep['nodes_missing_on_billed_days'], {'aws': {DAY: ['b']}})
        self.assertEqual(rep['billed_days_without_standing'], [DAY])
        text = cost.format_report(rep)
        self.assertIn('no ledger records', text)
        self.assertIn('standing', text)

    def test_two_different_records_for_one_minute_are_counted(self):
        fake = FakeS3()
        a, b = self.rec('a', T0, 60, 'proof'), self.rec('a', T0, 60, 'test')
        fake.objs[f'cost/minutes/a/{cost.hour_key(T0)}.jsonl'] = (json.dumps(a) + '\n' + json.dumps(b) + '\n').encode()
        recs, conflicts = cost.read_minutes(store_with(fake), DAY, DAY)
        self.assertEqual((len(recs), conflicts), (1, 1))

    def test_listing_goes_past_one_page(self):
        fake = FakeS3(page=2)
        for h in range(5):
            fake.objs[f'cost/minutes/a/{cost.hour_key(T0 + h * 3600)}.jsonl'] = b''
        self.assertEqual(len(store_with(fake).list('minutes')), 5)

    def test_no_bill_says_so(self):
        rep = cost.build_report([], [], [], {}, DAY, DAY)
        self.assertIn('No billed figures', cost.format_report(rep))


class OciFetchTest(unittest.TestCase):
    """fetch_oci_billed: Oracle's usage API, tested with the CLI's answer shape (not yet seen with real rows)."""
    TEN = 'ocid1.tenancy.oc1..aaaaaaaaexampleexampleexample'

    @staticmethod
    def row(day, svc, amount):
        return {'time-usage-started': f'{day}T00:00:00+00:00', 'service': svc, 'computed-amount': amount,
                'currency': 'USD'}

    def runner(self, pages, rc=0, err=''):
        self.cmds = []
        queue = list(pages)

        def run(cmd, **kw):
            self.cmds.append((cmd, kw))
            body = queue.pop(0) if queue else {'data': {'items': []}}
            return subprocess.CompletedProcess(cmd, rc, json.dumps(body) if isinstance(body, dict) else body, err)
        return run

    def test_daily_rows_are_summed_per_day_and_the_newest_day_is_estimated(self):
        page = {'data': {'items': [self.row('2026-12-23', 'COMPUTE', 1.0), self.row('2026-12-23', 'BLOCK_STORAGE', 0.25),
                                   self.row('2026-12-24', 'COMPUTE', 0.4), self.row('2026-12-24', 'NETWORK', None)]}}
        out = cost.fetch_oci_billed(self.TEN, '2026-12-01', '2026-12-25', run=self.runner([page]))
        self.assertEqual(out['2026-12-23'], {'usd': 1.25, 'by_service': {'COMPUTE': 1.0, 'BLOCK_STORAGE': 0.25},
                                             'estimated': False})
        self.assertEqual((out['2026-12-24']['usd'], out['2026-12-24']['estimated']), (0.4, True))

    def test_it_follows_pages_and_asks_for_what_it_should(self):
        pages = [{'data': {'items': [self.row('2026-12-22', 'COMPUTE', 1.0)]}, 'opc-next-page': 'P2'},
                 {'data': {'items': [self.row('2026-12-22', 'COMPUTE', 2.0)]}}]
        out = cost.fetch_oci_billed(self.TEN, '2026-12-01', '2026-12-25', profile='DEFAULT', run=self.runner(pages))
        self.assertEqual(out['2026-12-22']['usd'], 3.0)
        first, second = self.cmds[0][0], self.cmds[1][0]
        self.assertNotIn('--page', first)
        self.assertEqual(second[second.index('--page') + 1], 'P2')
        self.assertIn('COST', first)                       # costs, not quantities
        self.assertIn('2026-12-01T00:00:00Z', first)
        self.assertEqual(first[first.index('--profile') + 1], 'DEFAULT')
        self.assertIs(self.cmds[0][1]['stdin'], subprocess.DEVNULL)   # a bad profile must not wait for a prompt

    def test_no_rows_is_an_empty_answer_not_zero_dollars(self):
        self.assertEqual(cost.fetch_oci_billed(self.TEN, '2026-12-01', '2026-12-25', run=self.runner([])), {})

    def test_failures_are_errors(self):
        with self.assertRaises(OSError) as c:
            cost.fetch_oci_billed(self.TEN, '2026-12-01', '2026-12-25', run=self.runner([{}], rc=1, err='NotAuthenticated'))
        self.assertIn('NotAuthenticated', str(c.exception))
        with self.assertRaises(OSError):
            cost.fetch_oci_billed(self.TEN, '2026-12-01', '2026-12-25', run=self.runner(['<html>'], rc=0))
        forever = [{'data': {'items': []}, 'opc-next-page': 'again'}] * (cost.OCI_MAX_PAGES + 1)
        with self.assertRaises(OSError):
            cost.fetch_oci_billed(self.TEN, '2026-12-01', '2026-12-25', run=self.runner(forever))

    def test_odd_tenancy_and_profile_names_are_refused(self):
        for bad in ('', 'ocid1.user.oc1..x', "ocid1.tenancy.oc1..aaaaaaaaaaa; rm -rf /"):
            with self.assertRaises(ValueError):
                cost.fetch_oci_billed(bad, '2026-12-01', '2026-12-25', run=self.runner([]))
        with self.assertRaises(ValueError):
            cost.fetch_oci_billed(self.TEN, '2026-12-01', '2026-12-25', profile='a b; x', run=self.runner([]))
        with self.assertRaises(ValueError):
            cost.fetch_oci_billed(self.TEN, '2026-12-01', '2026-12-25', auth='bad auth; x', run=self.runner([]))

    def test_instance_principal_auth_is_passed_through(self):
        page = {'data': {'items': [self.row('2026-12-24', 'COMPUTE', 0.4)]}}
        out = cost.fetch_oci_billed(self.TEN, '2026-12-01', '2026-12-25',
                                    run=self.runner([page]), auth='instance_principal')
        self.assertEqual(out['2026-12-24']['usd'], 0.4)
        cmd = self.cmds[0][0]
        self.assertEqual(cmd[cmd.index('--auth') + 1], 'instance_principal')


class BilledSyncTest(unittest.TestCase):
    """cost.py sync: what the dashboard's billed card is fed from (docs/BILLED_COST.md)."""
    AWS = {'2026-12-20': {'usd': 12.46, 'estimated': False}, '2026-12-22': {'usd': 4.88, 'estimated': True}}
    GCP = {'2026-12-21': {'usd': 3.0, 'estimated': False}}

    OCI = {'2026-12-23': {'usd': 1.25, 'estimated': False}, '2026-12-24': {'usd': 0.4, 'estimated': True}}
    TENANCY = 'ocid1.tenancy.oc1..aaaaaaaaexampleexampleexample'

    def sync(self, prev=None, now=T0, aws_run=True, table='p.d.t', aws=None, gcp=None, caps=None,
             tenancy='', oci=None):
        def fa(start, end, run=None):
            self.asked = getattr(self, 'asked', 0) + 1
            self.window = (start, end)
            if isinstance(aws, Exception):
                raise aws
            return self.AWS if aws is None else aws

        def fg(t, since, project='', run=None):
            if isinstance(gcp, Exception):
                raise gcp
            return self.GCP if gcp is None else gcp
        def fo(t, start, end, profile='', run=None):
            self.oci_asked = getattr(self, 'oci_asked', 0) + 1
            self.oci_window = (start, end)
            if isinstance(oci, Exception):
                raise oci
            return self.OCI if oci is None else oci
        return cost.sync_billed(prev, now, '2026-12-01', aws_run, table, caps=caps,
                                fetch_aws=fa, fetch_gcp=fg, oci_tenancy=tenancy, fetch_oci=fo)

    def test_both_clouds_are_totalled_before_credits(self):
        summary, _ = self.sync(caps={'aws': 200.0, 'gcp': 300.0})
        aws, gcp = summary['clouds']['aws'], summary['clouds']['gcp']
        self.assertEqual((aws['state'], aws['total_usd'], aws['through']), ('ok', 17.34, '2026-12-22'))
        self.assertEqual(aws['days'][1], {'date': '2026-12-22', 'usd': 4.88, 'final': False})
        self.assertEqual((gcp['total_usd'], aws['cap_usd'], gcp['cap_usd']), (3.0, 200.0, 300.0))
        self.assertIn('before credits', summary['basis'])

    def test_aws_window_includes_today(self):
        self.sync()
        self.assertEqual(self.window, ('2026-12-01', cost.day_of(T0 + 86400)))

    def test_nothing_private_is_published(self):
        summary, _ = self.sync()
        text = json.dumps(summary)
        self.assertNotIn('by_service', text)
        self.assertNotIn('p.d.t', text)

    def test_a_failing_cloud_keeps_its_last_figure_and_says_stale(self):
        first, _ = self.sync()
        second, notes = self.sync(prev=first, now=T0 + 7200, aws=OSError('Cost Explorer call failed'))
        aws = second['clouds']['aws']
        self.assertEqual((aws['state'], aws['total_usd'], aws['fetched_ts']), ('stale', 17.34, T0))
        self.assertIn('Cost Explorer', aws['error'])
        self.assertEqual(second['clouds']['gcp']['state'], 'ok')       # the other cloud still updates
        self.assertTrue(any('aws:' in n for n in notes))

    def test_a_cloud_that_never_worked_is_not_zero_dollars(self):
        summary, _ = self.sync(aws=OSError('no credentials'))
        aws = summary['clouds']['aws']
        self.assertEqual((aws['state'], aws['days']), ('error', []))

    def test_google_without_a_table_is_not_set_up(self):
        summary, notes = self.sync(table='')
        self.assertEqual(summary['clouds']['gcp']['state'], 'not_set_up')
        self.assertIn('docs/BILLED_COST.md', summary['clouds']['gcp']['error'])

    def test_google_table_not_found_and_empty_export_are_not_set_up(self):
        for gcp in (OSError('Not found: Table p:d.t'), {}):
            summary, _ = self.sync(gcp=gcp)
            self.assertEqual(summary['clouds']['gcp']['state'], 'not_set_up')
            self.assertEqual(summary['clouds']['gcp']['total_usd'], 0.0)

    def test_cost_explorer_is_not_asked_twice_in_an_hour(self):
        first, _ = self.sync()
        self.assertEqual(self.asked, 1)
        again, notes = self.sync(prev=first, now=T0 + 1800)
        self.assertEqual(self.asked, 1)
        self.assertEqual(again['clouds']['aws'], first['clouds']['aws'])
        self.sync(prev=first, now=T0 + 3700)
        self.assertEqual(self.asked, 2)

    def test_without_run_aws_is_not_asked(self):
        summary, _ = self.sync(aws_run=False)
        self.assertEqual(getattr(self, 'asked', 0), 0)
        self.assertEqual(summary['clouds']['aws']['state'], 'not_set_up')

    def test_oracle_is_left_out_unless_a_tenancy_is_given(self):
        summary, notes = self.sync()
        self.assertNotIn('oci', summary['clouds'])
        self.assertEqual(getattr(self, 'oci_asked', 0), 0)
        self.assertFalse(any(n.startswith('oci') for n in notes))

    def test_oracle_usage_is_totalled_before_credits_and_capped(self):
        summary, _ = self.sync(tenancy=self.TENANCY, caps={'oci': 300.0})
        oci = summary['clouds']['oci']
        self.assertEqual((oci['state'], oci['total_usd'], oci['through'], oci['cap_usd']), ('ok', 1.65, '2026-12-24', 300.0))
        self.assertEqual(oci['days'][1], {'date': '2026-12-24', 'usd': 0.4, 'final': False})
        self.assertEqual(self.oci_window, ('2026-12-01', cost.day_of(T0 + 86400)))

    def test_oracle_with_no_usage_yet_is_not_zero_dollars(self):
        summary, notes = self.sync(tenancy=self.TENANCY, oci={})
        oci = summary['clouds']['oci']
        self.assertEqual((oci['state'], oci['total_usd'], oci['days']), ('not_set_up', 0.0, []))
        self.assertIn('no usage', oci['error'])

    def test_a_failing_oracle_call_keeps_the_last_figure_and_says_stale(self):
        first, _ = self.sync(tenancy=self.TENANCY)
        second, notes = self.sync(prev=first, now=T0 + 7200, tenancy=self.TENANCY, oci=OSError('NotAuthenticated'))
        oci = second['clouds']['oci']
        self.assertEqual((oci['state'], oci['total_usd']), ('stale', 1.65))
        self.assertIn('NotAuthenticated', oci['error'])
        self.assertEqual(second['clouds']['gcp']['state'], 'ok')       # the other clouds still update
        self.assertTrue(any(n.startswith('oci:') for n in notes))

    def test_the_tenancy_id_is_not_published(self):
        summary, _ = self.sync(tenancy=self.TENANCY)
        self.assertNotIn(self.TENANCY, json.dumps(summary))
        self.assertNotIn('by_service', json.dumps(summary))

    def test_sync_billed_forwards_oci_auth(self):
        seen = {}

        def fo(t, start, end, profile='', run=None, auth=''):
            seen['auth'] = auth
            return self.OCI
        summary, _ = cost.sync_billed(None, T0, '2026-12-01', False, '', oci_tenancy=self.TENANCY,
                                      oci_auth='instance_principal', fetch_oci=fo)
        self.assertEqual(seen['auth'], 'instance_principal')
        self.assertEqual(summary['clouds']['oci']['total_usd'], 1.65)

    def test_the_query_checks_what_goes_into_it(self):
        sql = cost.gcp_query('proj.ds.gcp_billing_export_v1_X', '2026-12-01', 'my-proj-123')
        self.assertIn("project.id = 'my-proj-123'", sql)
        self.assertIn("DATE(usage_start_time, 'UTC')", sql)
        self.assertNotIn('credits', sql)
        for bad in (("t`; DROP", '2026-12-01', ''), ('t', "2026-12-01' OR 1=1", ''), ('t', '2026-12-01', "x' OR '1")):
            with self.assertRaises(ValueError):
                cost.gcp_query(*bad)

    def test_bq_answer_is_read_and_failure_raises(self):
        class P:
            returncode, stderr = 0, ''
            stdout = json.dumps([{'day': '2026-12-21', 'usd': '3.02'}, {'day': '2026-12-22', 'usd': '1.5'}])
        seen = {}

        def run(cmd, **kw):
            seen['cmd'] = cmd
            return P()
        out = cost.fetch_gcp_billed('p.d.t', '2026-12-01', run=run)
        self.assertEqual(out['2026-12-21']['usd'], 3.02)
        self.assertEqual(seen['cmd'][0], 'bq')

        class Bad:
            returncode, stdout, stderr = 1, '', 'Not found: Table'
        with self.assertRaises(OSError):
            cost.fetch_gcp_billed('p.d.t', '2026-12-01', run=lambda *a, **k: Bad())

    def test_published_summary_round_trips_through_the_bucket(self):
        fake = FakeS3()
        q = cost.S3WorkQueue('s3://bucket', client=fake)
        summary, _ = self.sync()
        q.put_blob(cost.BILLED_NAME, json.dumps(summary).encode(), 'application/json')
        self.assertEqual(json.loads(q.get_blob(cost.BILLED_NAME))['clouds']['aws']['total_usd'], 17.34)


class BilledSyncScriptTest(unittest.TestCase):
    """cluster/ops/billed_sync.sh also publishes the ledger's summary as status_cost.json, but
    only when both COST_* settings are given. A stub `python3` records what the script runs."""
    SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ops', 'billed_sync.sh')

    def run_script(self, extra_env=None, args=(), report_rc=0):
        d = tempfile.mkdtemp()
        log = os.path.join(d, 'calls.log')
        stub = os.path.join(d, 'bin')
        os.mkdir(stub)
        with open(os.path.join(stub, 'python3'), 'w', newline='\n') as f:
            f.write('#!/bin/bash\necho "${@:2}" >> "%s"\n[ "$2" = report ] && exit %d\nexit 0\n' % (log, report_rc))
        os.chmod(os.path.join(stub, 'python3'), 0o755)
        env = {'PATH': stub + os.pathsep + os.environ['PATH'], 'HOME': d, 'PISOT_BILLED_ENV': os.path.join(d, 'none'),
               'BILLED_PUBLISH_URI': 's3://b/status_billed.json'}
        env.update(extra_env or {})
        p = subprocess.run(['bash', self.SCRIPT, *args], env=env, capture_output=True, text=True)
        calls = open(log).read().splitlines() if os.path.exists(log) else []
        return p.returncode, calls, p.stderr

    BOTH = {'COST_PUBLISH_URI': 's3://b/status_cost.json', 'COST_LEDGER_URI': 's3://b/cost'}

    def test_off_without_the_settings(self):
        rc, calls, _ = self.run_script()
        self.assertEqual(rc, 0)
        self.assertEqual([c.split()[0] for c in calls], ['sync'])
        rc, calls, _ = self.run_script({'COST_PUBLISH_URI': 's3://b/status_cost.json'})   # one setting is not enough
        self.assertEqual([c.split()[0] for c in calls], ['sync'])

    def test_off_is_said_not_silent(self):
        # status_cost.json went stale for two days on the orchestrator because this step skipped without a word.
        rc, calls, err = self.run_script()
        self.assertEqual(rc, 0)                                # still a green run: the summary is optional
        self.assertIn('cost summary NOT published', err)
        self.assertIn('COST_PUBLISH_URI and COST_LEDGER_URI', err)
        rc, calls, err = self.run_script(self.BOTH)
        self.assertNotIn('NOT published', err)                 # nothing to say when it is on

    def test_publishes_the_summary_after_the_sync(self):
        rc, calls, _ = self.run_script(self.BOTH)
        self.assertEqual(rc, 0)
        self.assertEqual([c.split()[0] for c in calls], ['sync', 'report'])
        self.assertIn('--uri s3://b/cost', calls[1])
        self.assertIn('--publish s3://b/status_cost.json', calls[1])
        self.assertIn('--billed-uri s3://b/status_billed.json', calls[1])     # so the report can share the bill out to nodes

    def test_dry_run_writes_nothing(self):
        rc, calls, _ = self.run_script(self.BOTH, args=('--dry-run',))
        self.assertEqual([c.split()[0] for c in calls], ['sync'])

    def test_a_failed_publish_fails_the_run(self):
        rc, calls, err = self.run_script(self.BOTH, report_rc=1)
        self.assertEqual(rc, 1)
        self.assertIn('could not publish the cost summary', err)


class CompareTest(unittest.TestCase):
    def test_ledger_against_cost_state(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, 'l.jsonl'), 'w') as f:
            f.write(json.dumps({'usd': 0.10}) + '\n' + json.dumps({'usd': 0.05}) + '\n' + 'torn')
        for name, v in (('start.json', 1.0), ('end.json', 1.15)):
            with open(os.path.join(d, name), 'w') as f:
                json.dump({'cum_usd': v}, f)
        led, old = cost.compare(os.path.join(d, 'l.jsonl'), os.path.join(d, 'end.json'), os.path.join(d, 'start.json'))
        self.assertEqual((led, old), (0.15, 0.15))


class AttributeBilledTest(unittest.TestCase):
    """What each node cost, from what its cloud billed (cost.attribute_billed)."""
    D1, D2 = '2026-12-20', '2026-12-21'

    def rec(self, node, day, usd):
        return {'ts': cost.day_start(day) + 3600, 'secs': 3600, 'node': node, 'kind': 'proof', 'id': '', 'rate': usd,
                'usd': usd}

    def clouds(self):
        days = lambda *rows: {'days': [{'date': d, 'usd': u, 'final': True} for d, u in rows]}  # noqa: E731
        return {'aws': days((self.D1, 10.0), (self.D2, 6.0)), 'gcp': days((self.D1, 4.0), (self.D2, 5.0)),
                'oci': days((self.D1, 1.0))}

    CLOUD = {'a1': 'aws', 'a2': 'aws', 'g1': 'gcp', 'o1': 'oci', 'o2': 'oci', 'pc': 'local'}

    def test_a_cloud_with_one_node_gives_it_the_whole_bill(self):
        out = cost.attribute_billed([], self.clouds(), self.CLOUD)       # no ledger needed
        self.assertEqual(out['nodes']['g1'], {'usd': 9.0, 'basis': 'billed', 'days': 2, 'cloud': 'gcp'})

    def test_a_shared_cloud_splits_each_day_by_modelled_time_and_adds_up(self):
        recs = [self.rec('a1', self.D1, 3.0), self.rec('a2', self.D1, 1.0),       # day 1: 75% / 25%
                self.rec('a1', self.D2, 1.0), self.rec('a2', self.D2, 1.0)]       # day 2: 50% / 50%
        out = cost.attribute_billed(recs, self.clouds(), self.CLOUD)
        self.assertEqual(out['nodes']['a1']['basis'], 'est.')
        self.assertAlmostEqual(out['nodes']['a1']['usd'], 10 * .75 + 6 * .5, places=4)
        self.assertAlmostEqual(out['nodes']['a2']['usd'], 10 * .25 + 6 * .5, places=4)
        self.assertAlmostEqual(out['nodes']['a1']['usd'] + out['nodes']['a2']['usd'], 16.0, places=4)
        self.assertEqual(out['unattributed'], {'oci': 1.0})             # oracle had no ledger time: said, not spread

    def test_a_billed_day_with_no_ledger_time_is_not_spread(self):
        recs = [self.rec('a1', self.D1, 2.0)]                           # day 2 has no records at all
        out = cost.attribute_billed(recs, self.clouds(), self.CLOUD)
        self.assertAlmostEqual(out['nodes']['a1']['usd'], 10.0, places=4)
        self.assertEqual(out['unattributed']['aws'], 6.0)
        self.assertNotIn('a2', out['nodes'])

    def test_unknown_and_local_nodes_and_unbilled_clouds_are_ignored(self):
        recs = [self.rec('pc', self.D1, 5.0), self.rec('mystery', self.D1, 5.0)]
        out = cost.attribute_billed(recs, {'aws': {'days': []}}, self.CLOUD)
        self.assertEqual(out, {'nodes': {}, 'unattributed': {}, 'through': {}})

    def tagged(self, **by_node):
        return {'aws': {'days': [
            {'date': self.D1, 'usd': 10.0, 'final': True},                                   # before the tag counted
            {'date': self.D2, 'usd': 6.0, 'final': True, 'by_node': by_node}]}}

    def test_the_cloud_naming_a_node_beats_the_share(self):
        out = cost.attribute_billed([self.rec('a1', self.D1, 1.0), self.rec('a2', self.D1, 1.0)],
                                    self.tagged(a1=4.0, a2=1.0), self.CLOUD)
        a1, a2 = out['nodes']['a1'], out['nodes']['a2']
        self.assertEqual((a1['billed_usd'], a2['billed_usd']), (4.0, 1.0))
        self.assertAlmostEqual(a1['usd'], 5.0 + 4.0, places=4)          # day 1 half of $10 (est.) + day 2 tagged $4
        self.assertEqual((a1['basis'], a1['days']), ('est.', 2))        # a share is in the total, so it says est.
        self.assertEqual(out['unattributed'], {'aws': 1.0})             # $6 - $5 tagged: S3, address, old disks

    def test_only_the_clouds_own_figures_make_a_node_billed(self):
        c = {'aws': {'days': [{'date': self.D2, 'usd': 6.0, 'final': True, 'by_node': {'a1': 4.0, 'a2': 1.0}}]}}
        out = cost.attribute_billed([], c, self.CLOUD)
        self.assertEqual(out['nodes']['a1'], {'usd': 4.0, 'basis': 'billed', 'days': 1, 'cloud': 'aws', 'billed_usd': 4.0})

    def test_a_tag_value_that_is_not_a_node_of_that_cloud_is_unattributed(self):
        c = {'aws': {'days': [{'date': self.D2, 'usd': 6.0, 'final': True, 'by_node': {'a1': 4.0, 'ghost': 1.5, 'g1': 0.5}}]}}
        out = cost.attribute_billed([], c, self.CLOUD)
        self.assertEqual(sorted(out['nodes']), ['a1'])
        self.assertEqual(out['unattributed'], {'aws': 2.0})             # ghost and a Google node's tag on an AWS bill

    def test_through_names_the_last_billed_day(self):
        self.assertEqual(cost.attribute_billed([], self.clouds(), self.CLOUD)['through']['gcp'], self.D2)

    def test_the_cluster_files_map_every_node_to_a_cloud(self):
        with example_nodes.only(cost.node_facts):
            m = cost.fleet_clouds()
        self.assertEqual(m.get('gcs-cent1'), 'gcp')
        self.assertEqual(m.get('aws-east1'), 'aws')
        self.assertEqual(cost.fleet_clouds('/no/such/file.json'), {})


if __name__ == '__main__':
    unittest.main()
