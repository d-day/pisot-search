"""Tests for the node's phone notices and its grace period before poweroff.

Covers muse-resume/pipeline/pisot_ntfy.py (topic, titles, requests),
cluster/node/wind_down.py (countdown, cost, budget cap, stay_up) and the budget
warnings in cluster/gcp_budget_guard.py. Nothing touches the network: senders
are replaced with recorders and time is simulated.
  python3 -m unittest cluster.node.test_notices -v
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
for p in (os.path.join(ROOT, 'muse-resume', 'pipeline'), HERE, os.path.join(ROOT, 'cluster')):
    if p not in sys.path:
        sys.path.insert(0, p)

import pisot_ntfy  # noqa: E402
import wind_down  # noqa: E402
import node_watch  # noqa: E402
import fleet_done  # noqa: E402
import gcp_budget_guard as guard  # noqa: E402
from s3_queue import S3WorkQueue  # noqa: E402
from test_s3_queue import Bucket  # noqa: E402


class FakeOpener:
    def __init__(self, fail=False):
        self.requests, self.fail = [], fail

    def __call__(self, req, timeout=None):
        if self.fail:
            raise OSError('network down')
        self.requests.append(req)
        return SimpleNamespace(read=lambda: b'')


class TestPisotNtfy(unittest.TestCase):
    def test_topic_comes_from_env_with_no_default(self):
        self.assertEqual(pisot_ntfy.topic({}), '')
        self.assertEqual(pisot_ntfy.topic({'NTFY_TOPIC': 'old'}), 'old')
        self.assertEqual(pisot_ntfy.topic({'NTFY_TOPIC': 'old', 'PISOT_NTFY_TOPIC': 'new'}), 'new')

    def test_no_topic_sends_nothing(self):
        op = FakeOpener()
        self.assertFalse(pisot_ntfy.send('x', 'y', env={}, opener=op))
        self.assertFalse(pisot_ntfy.send('x', 'y', env={'PISOT_NTFY_TOPIC': 't'}, opener=op, to=''))
        self.assertEqual(op.requests, [])

    def test_title_names_the_node(self):
        self.assertEqual(pisot_ntfy.title_for('job done', {'PISOT_NODE_NAME': 'aws-east2'}),
                         'aws-east2: job done')
        with mock.patch('socket.gethostname', return_value='ip-10-0-0-1'):
            self.assertEqual(pisot_ntfy.title_for('x', {}), 'ip-10-0-0-1: x')

    def test_request_shape(self):
        op = FakeOpener()
        env = {'PISOT_NTFY_TOPIC': 'a b', 'PISOT_NODE_NAME': 'n1'}
        self.assertTrue(pisot_ntfy.send('budget 50% \u2248', 'body \u2248', 'bogus', 'moneybag',
                                        env=env, opener=op))
        req = op.requests[0]
        self.assertEqual(req.full_url, 'https://ntfy.sh/a%20b')
        self.assertEqual(req.get_header('Title'), 'n1: budget 50% ?')   # ASCII-safe
        self.assertEqual(req.get_header('Priority'), 'default')        # unknown -> default
        self.assertEqual(req.get_header('Tags'), 'moneybag')
        self.assertEqual(req.data.decode('utf-8'), 'body \u2248')

    def test_failure_is_swallowed(self):
        self.assertFalse(pisot_ntfy.send('x', 'y', env={'PISOT_NTFY_TOPIC': 't'},
                                         opener=FakeOpener(fail=True)))


class Clock:
    """Simulated time. `at` maps a time offset to an action run once reached."""
    def __init__(self, t0=1_800_000_000.0, at=None):
        self.t0 = self.t = t0
        self.at = sorted((at or {}).items())

    def now(self):
        return self.t

    def sleep(self, dt):
        self.t += max(dt, 0.001)
        while self.at and self.t - self.t0 >= self.at[0][0]:
            self.at.pop(0)[1]()

    def elapsed_min(self):
        return (self.t - self.t0) / 60


class TestWindDown(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.stay = os.path.join(self.d, 'stay_up')
        self.hit = os.path.join(self.d, 'budget_hit')
        self.est = os.path.join(self.d, 'budget_est.json')
        self.cost = os.path.join(self.d, 'cost_state.json')
        self.sent = []

    def args(self, **kw):
        a = wind_down.parse(['--headline', 'job done', '--detail', 't=12..13 finished',
                             '--grace-min', '30', '--hourly-usd', '0.40', '--budget-usd', '15',
                             '--budget-est', self.est, '--cost-state', self.cost,
                             '--stay-file', self.stay, '--hit-file', self.hit])
        for k, v in kw.items():
            setattr(a, k, v)
        return a

    def notify(self, title, body, priority='default', tags=''):
        self.sent.append((title, body, priority))

    def run_wd(self, a, clock):
        return wind_down.run(a, now=clock.now, sleep=clock.sleep, notify=self.notify, log=lambda *_: None)

    def test_full_grace_one_notice_with_cost(self):
        with open(self.cost, 'w') as f:
            json.dump({'cum_usd': 9.29}, f)
        c = Clock()
        self.assertEqual(self.run_wd(self.args(), c), wind_down.EXIT_GRACE_OVER)
        self.assertAlmostEqual(c.elapsed_min(), 30, places=2)
        self.assertEqual(len(self.sent), 1)
        title, body, _ = self.sent[0]
        self.assertEqual(title, 'job done, off in 30m')
        for want in ('t=12..13 finished', 'Off at ', '30m buffer ~ $0.20', '(at $0.40/h)',
                     'Spent ~ $9.29 of $15.00', f'touch {self.stay}', 'sudo poweroff'):
            self.assertIn(want, body)

    def test_budget_cap_shortens_the_grace(self):
        c = Clock()
        with open(self.est, 'w') as f:   # 0.25 USD left at 0.54/h -> 27.7 min
            json.dump({'ts': c.now(), 'est_usd': 14.0, 'cap_usd': 14.25,
                       'rate_usd_h': 0.54, 'budget_usd': 15}, f)
        self.assertEqual(self.run_wd(self.args(), c), wind_down.EXIT_GRACE_OVER)
        self.assertAlmostEqual(c.elapsed_min(), 27, places=2)
        title, body, _ = self.sent[0]
        self.assertEqual(title, 'job done, off in 27m')
        self.assertIn('27m buffer ~ $0.18', body)
        self.assertIn('Cut short by budget cap', body)

    def test_stale_or_missing_estimate_is_ignored(self):
        c = Clock()
        with open(self.est, 'w') as f:
            json.dump({'ts': c.now() - 3600, 'est_usd': 14.2, 'cap_usd': 14.25,
                       'rate_usd_h': 0.54}, f)
        self.assertEqual(wind_down.plan(30, 0.4, wind_down.read_json(self.est), c.now())[0], 30)
        self.assertEqual(wind_down.plan(30, 0.4, None, c.now())[0], 30)
        self.assertEqual(wind_down.plan(30, 0.4, {'ts': 'x'}, c.now())[0], 30)

    def test_no_budget_left_means_off_now(self):
        c = Clock()
        with open(self.est, 'w') as f:
            json.dump({'ts': c.now(), 'est_usd': 14.3, 'cap_usd': 14.25, 'rate_usd_h': 0.54}, f)
        self.assertEqual(self.run_wd(self.args(), c), wind_down.EXIT_GRACE_OVER)
        self.assertEqual(c.elapsed_min(), 0)
        self.assertEqual(self.sent[0][0], 'job done, off now')

    def test_unknown_rate(self):
        self.run_wd(self.args(hourly_usd=0.0), Clock())
        self.assertIn('30m buffer: cost unknown', self.sent[0][1])

    def test_stay_up_pauses_then_removal_restarts(self):
        c = Clock(at={5 * 60: lambda: open(self.stay, 'w').close(),
                      65 * 60: lambda: os.remove(self.stay)})
        self.assertEqual(self.run_wd(self.args(), c), wind_down.EXIT_GRACE_OVER)
        self.assertEqual([s[0] for s in self.sent],
                         ['job done, off in 30m', 'staying up', 'off in 30m'])
        self.assertEqual(self.sent[1][2], 'low')
        self.assertAlmostEqual(c.elapsed_min(), 95, delta=0.5)

    def test_stay_up_already_present(self):
        open(self.stay, 'w').close()
        c = Clock(at={10 * 60: lambda: os.remove(self.stay)})
        self.run_wd(self.args(budget_usd=0.0), c)
        title, body, _ = self.sent[0]
        self.assertEqual(title, 'job done, staying up')
        self.assertIn('t=12..13 finished', body)
        self.assertIn('No budget cap here:', body)

    def test_budget_hit_during_grace(self):
        c = Clock(at={12 * 60: lambda: open(self.hit, 'w').close()})
        self.assertEqual(self.run_wd(self.args(), c), wind_down.EXIT_BUDGET_CAP)
        self.assertLess(c.elapsed_min(), 13)

    def test_budget_hit_while_staying_up(self):
        open(self.stay, 'w').close()
        c = Clock(at={40 * 60: lambda: open(self.hit, 'w').close()})
        self.assertEqual(self.run_wd(self.args(), c), wind_down.EXIT_BUDGET_CAP)


class StopLoop(Exception):
    pass


class TestBudgetGuard(unittest.TestCase):
    def test_warnings_due(self):
        self.assertEqual(guard.warnings_due(0.49, 15, {}), [])
        self.assertEqual(guard.warnings_due(0.50, 15, {}), [0.5])
        self.assertEqual(guard.warnings_due(0.85, 15, {}), [0.5, 0.8])
        self.assertEqual(guard.warnings_due(0.85, 15, {'15.00': [0.5]}), [0.8])
        self.assertEqual(guard.warnings_due(0.85, 15, {'15.00': [0.5, 0.8]}), [])
        self.assertEqual(guard.warnings_due(0.85, 20, {'15.00': [0.5, 0.8]}), [0.5, 0.8])

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d)
        self.cost = os.path.join(self.d, 'cost_state.json')
        self.alerts = os.path.join(self.d, 'budget_alerts.json')
        self.est = os.path.join(self.d, 'budget_est.json')
        self.hit = os.path.join(self.d, 'budget_hit')
        self.stay = os.path.join(self.d, 'stay_up')

    def set_cost(self, usd):
        with open(self.cost, 'w') as f:
            json.dump({'cum_usd': usd}, f)

    def watch(self, costs, worker_alive=True, idle_kill_min=0, on_tick=None, max_ticks=50):
        """Run watch_budget with simulated minutes. costs[i] is cost_state at tick i."""
        sent, runs, clock = [], [], {'t': 1_800_000_000.0, 'tick': 0}

        def fake_sleep(sec):
            if sec == 60:
                i = clock['tick']
                if i >= max_ticks:
                    raise StopLoop
                if i < len(costs):
                    self.set_cost(costs[i])
                if on_tick:
                    on_tick(i)
                clock['tick'] += 1
            clock['t'] += sec

        with mock.patch.object(guard.time, 'sleep', fake_sleep), \
             mock.patch.object(guard.time, 'time', lambda: clock['t']), \
             mock.patch.object(guard, '_worker_alive', lambda: worker_alive), \
             mock.patch.object(guard.subprocess, 'run', lambda cmd, **k: runs.append(cmd)), \
             mock.patch.object(guard.pisot_ntfy, 'send',
                               lambda text, body, **k: sent.append((text, k.get('to')))):
            try:
                guard.watch_budget('c7i.8xlarge', 15.0, 'topic', override_hourly=0.40,
                                   idle_kill_min=idle_kill_min, cost_state_path=self.cost,
                                   hit_file=self.hit, alert_state=self.alerts,
                                   est_file=self.est, stay_file=self.stay)
            except StopLoop:
                pass
        return sent, runs

    def test_warns_at_50_and_80_once_then_caps(self):
        self.set_cost(1.0)
        sent, runs = self.watch([7.6, 7.7, 12.1, 12.2, 14.3])
        self.assertEqual([s[0] for s in sent], ['budget 50%', 'budget 80%', 'budget cap, off now'])
        self.assertTrue(all(s[1] == 'topic' for s in sent))
        self.assertIn(['sudo', 'poweroff'], runs)
        self.assertTrue(os.path.exists(self.hit))
        with open(self.est) as f:
            est = json.load(f)
        self.assertAlmostEqual(est['cap_usd'], 14.25)
        self.assertAlmostEqual(est['rate_usd_h'], 0.54)
        # A restart with the same budget does not repeat the warnings.
        os.remove(self.hit)
        self.set_cost(1.0)
        sent, _ = self.watch([12.3, 12.4], max_ticks=2)
        self.assertEqual(sent, [])

    def test_already_past_80_sends_one_warning(self):
        self.set_cost(1.0)
        sent, _ = self.watch([12.5, 12.6], max_ticks=2)
        self.assertEqual([s[0] for s in sent], ['budget 80%'])

    def test_idle_backstop_waits_while_stay_file_exists(self):
        self.set_cost(1.0)
        open(self.stay, 'w').close()

        def on_tick(i):
            if i == 5 and os.path.exists(self.stay):
                os.remove(self.stay)
        sent, runs = self.watch([1.0] * 20, worker_alive=False, idle_kill_min=2, on_tick=on_tick)
        self.assertEqual([s[0] for s in sent], ['idle backstop, off now'])
        self.assertEqual(runs, [['sudo', 'poweroff']])

    def test_no_topic_default(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
             mock.patch.object(sys, 'argv', ['x', '--watch', '--machine-type', 'c4-highcpu-4',
                                             '--budget-usd', '5']), \
             mock.patch.object(guard, 'watch_budget') as wb:
            guard.main()
        self.assertEqual(wb.call_args[0][2], '')


class FakeMetadata:
    """Answers like a cloud metadata service. `routes` maps (method, url suffix)
    to a list of (status, body); the last entry repeats."""
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, method, url, headers=None, timeout=2.0):
        self.calls.append((method, url))
        for (m, suffix), answers in self.routes.items():
            if m == method and url.endswith(suffix):
                return answers.pop(0) if len(answers) > 1 else answers[0]
        return 0, ''


class NoDisk:
    def check(self):
        return None


class TestNodeWatch(unittest.TestCase):
    def watch(self, routes, loops=6):
        sent = []
        a = node_watch.parse(['--data', tempfile.gettempdir(), '--spot-every', '5'])
        cloud = node_watch.Cloud(FakeMetadata(routes))
        node_watch.run(a, cloud=cloud, disk=NoDisk(), sleep=lambda s: None,
                       notify=lambda t, b, **k: sent.append((t, b, k.get('priority'))),
                       max_loops=loops)
        return cloud, sent

    AWS_TOKEN = {('PUT', '/latest/api/token'): [(200, 'tok')]}

    def test_aws_stop(self):
        routes = dict(self.AWS_TOKEN)
        routes[('GET', '/spot/instance-action')] = [
            (404, ''), (404, ''), (200, '{"action": "stop", "time": "2026-12-22T14:35:00Z"}')]
        cloud, sent = self.watch(routes)
        self.assertEqual(cloud.kind, 'aws')
        self.assertEqual(len(sent), 1)   # once, though later polls still see it
        title, body, prio = sent[0]
        self.assertEqual((title, prio), ('spot interruption', 'high'))
        for want in ('AWS will stop it', 'at 14:35 UTC', 'restarts it when'):
            self.assertIn(want, body)

    def test_aws_terminate(self):
        routes = dict(self.AWS_TOKEN)
        routes[('GET', '/spot/instance-action')] = [
            (200, '{"action": "terminate", "time": "2026-12-22T14:35:00Z"}')]
        _, sent = self.watch(routes)
        self.assertIn('It will not come back', sent[0][1])

    def test_gcp_preempted(self):
        routes = {('GET', '/instance/id'): [(200, '123')],
                  ('GET', '/instance/preempted'): [(200, 'FALSE'), (200, 'TRUE')]}
        cloud, sent = self.watch(routes)
        self.assertEqual(cloud.kind, 'gcp')
        self.assertEqual([s[0] for s in sent], ['spot interruption'])
        self.assertIn('GCP is preempting it', sent[0][1])

    def test_no_cloud_no_spot_polling(self):
        meta = FakeMetadata({})
        cloud = node_watch.Cloud(meta)
        n = len(meta.calls)
        self.assertIsNone(cloud.kind)
        self.assertIsNone(cloud.interruption())
        self.assertEqual(len(meta.calls), n)

    def test_disk_warns_once_and_rearms(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        marker = os.path.join(d, 'disk_alert_sent')
        dw = node_watch.DiskWatch(d, 10, marker)
        use = lambda pct: (lambda path: SimpleNamespace(total=100 * 2**30, free=pct * 2**30))
        self.assertIsNone(dw.check(use(50)))
        title, body = dw.check(use(5))
        self.assertEqual(title, 'disk nearly full')
        self.assertIn('5.0 GB free (5%)', body)
        self.assertIsNone(dw.check(use(8)))      # still low: no repeat
        self.assertTrue(os.path.exists(marker))
        # a restart remembers it was sent
        self.assertIsNone(node_watch.DiskWatch(d, 10, marker).check(use(5)))
        self.assertIsNone(dw.check(use(20)))     # recovered: re-armed
        self.assertFalse(os.path.exists(marker))
        self.assertIsNotNone(dw.check(use(4)))


class TestFleetDone(unittest.TestCase):
    def test_first_node_wins(self):
        b = Bucket()
        for k in ('A_12_1_4', 'B_12_1_4', 'B_13_1_4'):
            b.objs[f'queue/t12-13/done/{k}.json'] = (b'{}', '"0"')
        q1 = S3WorkQueue('s3://bucket/queue/t12-13', client=b)
        q2 = S3WorkQueue('s3://bucket/queue/t12-13', client=b)
        self.assertEqual(fleet_done.claim(q1, 'aws-east2'), (True, 3))
        self.assertEqual(fleet_done.claim(q2, 'aws-west2'), (False, 3))
        body = json.loads(b.objs['queue/t12-13/fleet/finished.json'][0])
        self.assertEqual(body['node'], 'aws-east2')
        self.assertEqual(q1.list_done(), {'A_12_1_4', 'B_12_1_4', 'B_13_1_4'})  # not a task

    def test_errors_exit_2(self):
        with mock.patch.object(fleet_done, 'S3WorkQueue', side_effect=RuntimeError('no aws')):
            self.assertEqual(fleet_done.main(['--s3-queue', 's3://b/q']), 2)


if __name__ == '__main__':
    unittest.main()
