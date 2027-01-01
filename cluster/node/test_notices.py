"""Tests for the node's phone notices and its grace period before poweroff.

Covers muse-resume/pipeline/pisot_ntfy.py (topic, titles, requests, the
wording and layout of every notice, and that run.sh/update.sh call it right),
cluster/node/wind_down.py (countdown, cost, budget cap, stay_up) and the budget
warnings in cluster/gcp_budget_guard.py. Nothing touches the network: senders
are replaced with recorders and time is simulated.
  python3 -m unittest cluster.node.test_notices -v
"""
import contextlib
import io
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


def setUpModule():
    sys.path.insert(0, os.path.join(ROOT, 'cluster', 'orchestrator'))
    import example_nodes
    import watchdog
    example_nodes.no_real_files(watchdog)      # a laptop's real cluster files must not change an answer


class FakeOpener:
    def __init__(self, fail=False, fail_hosts=()):
        self.requests, self.fail, self.fail_hosts = [], fail, fail_hosts

    def __call__(self, req, timeout=None):
        if self.fail or any(h in req.full_url for h in self.fail_hosts):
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

    def test_title_is_the_node(self):
        self.assertEqual(pisot_ntfy.node_name({'PISOT_NODE_NAME': 'aws-east2'}), 'aws-east2')
        with mock.patch('socket.gethostname', return_value='ip-10-0-0-1'):
            self.assertEqual(pisot_ntfy.node_name({}), 'ip-10-0-0-1')

    def test_emoji_then_headline_then_details(self):
        self.assertEqual(pisot_ntfy.layout('Fleet done', '263 cells', 'tada'),
                         '\U0001F389\nFLEET DONE\n263 cells')

    def test_blank_line_between_number_rows_and_word_rows(self):
        self.assertEqual(
            pisot_ntfy.space_out('30 s until restart\nlog has details\nfree\n$09.00 spent\n\n5 left'),
            '30 s until restart\n\nlog has details\nfree\n\n$09.00 spent\n\n5 left')
        hashes = 'a09135f new version\n14c0979 old version'     # hashes are not numbers
        self.assertEqual(pisot_ntfy.space_out(hashes), hashes)

    def test_request_shape(self):
        op = FakeOpener()
        env = {'PISOT_NTFY_TOPIC': 'a b', 'PISOT_NODE_NAME': 'n1 \u2248'}
        self.assertTrue(pisot_ntfy.send('spot interruption', 'body \u2248', 'bogus', 'warning',
                                        env=env, opener=op))
        req = op.requests[0]
        self.assertEqual(req.full_url, 'https://ntfy.sh/a%20b')
        self.assertEqual(req.get_header('Title'), 'n1 ?')           # ASCII-safe
        self.assertEqual(req.get_header('Priority'), 'default')    # unknown -> default
        self.assertIsNone(req.get_header('Tags'))     # would put the emoji in the title
        self.assertEqual(req.data.decode('utf-8'),
                         '\u26a0\ufe0f\nSPOT INTERRUPTION\nbody \u2248')

    def test_failure_is_swallowed(self):
        self.assertFalse(pisot_ntfy.send('x', 'y', env={'PISOT_NTFY_TOPIC': 't'},
                                         opener=FakeOpener(fail=True)))

    def test_bark_request_shape(self):
        op = FakeOpener()
        env = {'PISOT_BARK_KEY': 'k', 'PISOT_NODE_NAME': 'aws-east2'}
        self.assertTrue(pisot_ntfy.send('valid Pisot found', '1 result', 'urgent',
                                        'rotating_light', env=env, opener=op))
        req = op.requests[0]
        self.assertEqual(req.full_url, 'https://api.day.app/push')
        payload = json.loads(req.data.decode('utf-8'))
        self.assertEqual(payload['device_key'], 'k')
        self.assertEqual(payload['title'], 'aws-east2')
        self.assertEqual(payload['subtitle'], 'VALID PISOT FOUND')
        self.assertEqual(payload['body'], '1 result')          # no emoji line
        self.assertEqual(payload['group'], 'event:valid-pisot-found')   # a finding groups by event
        self.assertEqual(payload['level'], 'critical')
        self.assertEqual(payload['icon'],
                         'https://d-day.github.io/pisot-search/icons/rotating_light.png')
        # Split so checks/test_classify_paths.py does not take this test for one that reads the page file.
        self.assertTrue(payload['url'].endswith('/dashboard' + '.html'))

    def test_bark_body_is_simple_ntfy_body_is_detailed(self):
        body = '$24.10 spent so far (est.)\n$30.00 will stop here\n\n~1.4h until it stops'
        op = FakeOpener()
        env = {'PISOT_NTFY_TOPIC': 't', 'PISOT_BARK_KEY': 'k',
               'PISOT_NODE_NAME': 'gcp-cent1'}
        self.assertTrue(pisot_ntfy.send('80% budget alert', body, 'default',
                                        'heavy_dollar_sign', env=env, opener=op))
        ntfy_req, bark_req = op.requests
        self.assertEqual(ntfy_req.data.decode('utf-8'),
                         '\U0001F4B2\n80% BUDGET ALERT\n' + pisot_ntfy.space_out(body))
        payload = json.loads(bark_req.data.decode('utf-8'))
        self.assertEqual(payload['subtitle'], '80% BUDGET ALERT')
        self.assertEqual(payload['body'], '$24.10 spent so far (est.)')

    def test_bark_groups_lifecycle_by_node_and_faults_by_event(self):
        # State/lifecycle (below high): one stack per node, whatever the event.
        lifecycle = [('node starting', 'arrow_forward'), ('started', 'rocket'),
                     ('job started', 'clipboard'), ('80% budget alert', 'heavy_dollar_sign'),
                     ('job done', 'hourglass'), ('powered off', 'zzz'),
                     ('staying up', 'pause_button'), ('code updated', 'arrows_counterclockwise')]
        for node in ('aws-east2', 'gcp-cent1'):
            groups = set()
            for text, tag in lifecycle:
                op = FakeOpener()
                env = {'PISOT_BARK_KEY': 'k', 'PISOT_NODE_NAME': node}
                self.assertTrue(pisot_ntfy.send(text, 'detail', 'default', tag,
                                                env=env, opener=op))
                payload = json.loads(op.requests[0].data.decode('utf-8'))
                self.assertEqual(payload['title'], node)   # title stays the node
                groups.add(payload['group'])
            self.assertEqual(groups, {f'node:{node}'})     # one lifecycle stack per node
        # Faults/findings (high/urgent): one stack per event, across nodes,
        # and distinct faults sharing the warning icon do not stack together.
        faults = [('worker crashed', 'high'), ('crash loop', 'high'),
                  ('spot interruption', 'high'), ('budget cap', 'high'),
                  ('FLEET DONE', 'high'), ('node deleted', 'high'),
                  ('valid Pisot found', 'urgent')]
        groups = {}
        for text, priority in faults:
            for node in ('aws-east2', 'gcp-cent1'):
                op = FakeOpener()
                env = {'PISOT_BARK_KEY': 'k', 'PISOT_NODE_NAME': node}
                pisot_ntfy.send(text, 'detail', priority, 'warning', env=env, opener=op)
                groups.setdefault(text, set()).add(
                    json.loads(op.requests[0].data.decode('utf-8'))['group'])
        for text, _ in faults:
            self.assertEqual(len(groups[text]), 1, text)    # same event, one stack
            self.assertTrue(next(iter(groups[text])).startswith('event:'), text)
        self.assertEqual(len({next(iter(g)) for g in groups.values()}), len(faults))
        self.assertEqual(pisot_ntfy.bark_group('80% budget alert', node='n1'), 'node:n1')
        self.assertEqual(pisot_ntfy.bark_group('started', 'rocket', node='n1'), 'node:n1')
        self.assertEqual(pisot_ntfy.bark_group('', priority='high'), 'event:notice')
        self.assertEqual(pisot_ntfy.bark_group('started'), 'node:unknown')

    def test_bark_body_caps_a_long_first_line(self):
        long_line = 'x' * 200
        self.assertEqual(pisot_ntfy.bark_body(long_line + '\nsecond line'),
                         'x' * (pisot_ntfy.BARK_BODY_MAX - 1) + '…')
        self.assertEqual(pisot_ntfy.bark_body('\n\n  first real line  \nsecond'),
                         'first real line')
        self.assertEqual(pisot_ntfy.bark_body('', 'headline'), 'headline')
        self.assertEqual(pisot_ntfy.bark_body('\n\n', 'headline'), 'headline')

    def test_bark_levels_and_server(self):
        for priority, level in [('urgent', 'critical'), ('high', 'timeSensitive'),
                                ('default', 'active'), ('low', 'passive'),
                                ('min', 'passive'), ('bogus', 'active')]:
            op = FakeOpener()
            env = {'PISOT_BARK_KEY': 'k', 'PISOT_BARK_SERVER': 'https://bark.example/'}
            pisot_ntfy.send('x', 'y', priority, env=env, opener=op)
            self.assertEqual(op.requests[0].full_url, 'https://bark.example/push')
            self.assertEqual(json.loads(op.requests[0].data)['level'], level)

    def test_bark_icon_per_tag(self):
        for tag in pisot_ntfy.EMOJI:
            self.assertTrue(pisot_ntfy.bark_icon(tag).endswith(f'/icons/{tag}.png'))
            self.assertTrue(os.path.exists(os.path.join(ROOT, 'docs', 'icons', f'{tag}.png')),
                            tag)
        self.assertEqual(pisot_ntfy.bark_icon('nope'), '')
        self.assertEqual(pisot_ntfy.bark_icon(''), '')

    def test_bark_auto_delete_non_errors_only(self):
        scheduled = []
        scheduler = lambda nid, ttl, env: scheduled.append((nid, ttl))
        env = {'PISOT_BARK_KEY': 'k', 'PISOT_NODE_NAME': 'aws-east2'}
        for priority in ('min', 'low', 'default', 'bogus'):
            op = FakeOpener()
            self.assertTrue(pisot_ntfy.send('started', 'proof', priority, 'rocket',
                                            env=env, opener=op,
                                            bark_scheduler=scheduler))
            payload = json.loads(op.requests[0].data.decode('utf-8'))
            self.assertTrue(payload['id'])                    # unique id on the push
            self.assertEqual(scheduled[-1], (payload['id'], 10.0))  # delete in 10s
        self.assertEqual(len({nid for nid, _ in scheduled}), 4)     # ids are unique
        for priority in ('high', 'urgent'):                  # errors/critical stay
            op = FakeOpener()
            before = len(scheduled)
            self.assertTrue(pisot_ntfy.send('worker crashed', 'rc=1', priority,
                                            'warning', env=env, opener=op,
                                            bark_scheduler=scheduler))
            self.assertTrue(json.loads(op.requests[0].data)['id'])
            self.assertEqual(len(scheduled), before)          # no delete scheduled

    def test_bark_ttl_env_and_zero_disables(self):
        scheduled = []
        scheduler = lambda nid, ttl, env: scheduled.append((nid, ttl))
        for ttl_env, expected in [('30', 30.0), ('0', None), ('-5', None),
                                  ('junk', 10.0)]:
            op = FakeOpener()
            env = {'PISOT_BARK_KEY': 'k', 'PISOT_BARK_TTL_SEC': ttl_env}
            self.assertTrue(pisot_ntfy.send('started', 'proof', 'default', 'rocket',
                                            env=env, opener=op,
                                            bark_scheduler=scheduler))
            if expected is None:
                self.assertEqual(scheduled, [])
            else:
                self.assertEqual(scheduled[-1][1], expected)
                scheduled.clear()
        self.assertEqual(pisot_ntfy.bark_ttl({}), 10.0)       # default 10s

    def test_bark_delete_payload(self):
        op = FakeOpener()
        self.assertTrue(pisot_ntfy.bark_delete(
            'abc123', 0, env={'PISOT_BARK_KEY': 'k'}, opener=op))
        self.assertEqual(op.requests[0].full_url, 'https://api.day.app/push')
        self.assertEqual(json.loads(op.requests[0].data),
                         {'device_key': 'k', 'id': 'abc123', 'delete': 1})
        self.assertFalse(pisot_ntfy.bark_delete('abc123', 0, env={}, opener=op))

    def test_node_sender_registers_for_orchestrator_delete_never_local_child(self):
        registered, scheduled = [], []
        env = {'PISOT_BARK_KEY': 'k', 'PISOT_NODE_NAME': 'aws-east2',
               'PISOT_BARK_SENDER': 'node', 'PISOT_STATUS_S3_URI': 's3://bkt/status_aws.json'}
        cases = [('started', 'a09135f code version', 'default', 'rocket', 'healthy'),
                 ('powered off', 'grace period over', 'default', 'zzz', 'off'),
                 ('job done', 'powering off now', 'default', 'zzz', 'off'),
                 ('80% budget alert', '$09.81 spent', 'default', 'heavy_dollar_sign', 'ttl'),
                 ('job done', 't=12..13 finished', 'default', 'hourglass', 'ttl'),
                 ('staying up', 'stay_up file found', 'low', 'pause_button', 'ttl')]
        for text, body, priority, tag, verify in cases:
            op = FakeOpener()
            self.assertTrue(pisot_ntfy.send(
                text, body, priority, tag, env=env, opener=op,
                bark_scheduler=lambda *a: scheduled.append(a),
                bark_registrar=lambda record, e: registered.append(record) or True))
            payload = json.loads(op.requests[0].data.decode('utf-8'))
            record = registered[-1]
            self.assertEqual(record['bark_id'], payload['id'])
            self.assertEqual((record['node'], record['event'], record['verify']),
                             ('aws-east2', text, verify))
            self.assertEqual(record['group'], payload['group'])
            self.assertEqual(record['ttl'], 10.0)
            self.assertGreater(record['sent_at'], 0)
        self.assertEqual(scheduled, [])                    # no local delete child on a node
        # Kept priorities register nothing.
        for priority in ('high', 'urgent'):
            before = len(registered)
            pisot_ntfy.send('worker crashed', 'rc=1', priority, 'warning', env=env,
                            opener=FakeOpener(),
                            bark_registrar=lambda record, e: registered.append(record) or True)
            self.assertEqual(len(registered), before)

    def test_laptop_sender_keeps_the_local_delete_child(self):
        registered, scheduled = [], []
        env = {'PISOT_BARK_KEY': 'k', 'PISOT_NODE_NAME': 'aws-east2',
               'PISOT_BARK_SENDER': 'laptop'}
        pisot_ntfy.send('node starting', 'the machine is being powered on', 'default',
                        'arrow_forward', env=env, opener=FakeOpener(),
                        bark_scheduler=lambda nid, ttl, e: scheduled.append((nid, ttl)),
                        bark_registrar=lambda record, e: registered.append(record) or True)
        self.assertEqual(len(scheduled), 1)
        self.assertEqual(registered, [])

    def test_register_bark_delete_writes_the_registry_object(self):
        calls = []

        def runner(cmd, input=None, capture_output=None, timeout=None):
            calls.append((cmd, json.loads(input.decode('utf-8'))))
            return SimpleNamespace(returncode=0, stderr=b'')
        record = {'bark_id': 'abc123', 'node': 'aws-east2', 'event': 'powered off',
                  'sent_at': 123, 'ttl': 10.0, 'verify': 'off'}
        env = {'PISOT_STATUS_S3_URI': 's3://bkt/status_aws.json'}
        self.assertTrue(pisot_ntfy.register_bark_delete(record, env=env, runner=runner))
        cmd, payload = calls[0]
        self.assertEqual(cmd[:4], ['aws', 's3', 'cp', '-'])
        self.assertEqual(cmd[4], 's3://bkt/queue/bark/aws-east2/abc123.json')
        self.assertEqual(payload, record)
        # The bucket can also come from the jobs or queue address.
        self.assertEqual(pisot_ntfy.bark_registry_uri(
            {'PISOT_JOBS': 's3://jb/queue/jobs'}, 'n1', 'x'),
            's3://jb/queue/bark/n1/x.json')
        self.assertEqual(pisot_ntfy.bark_registry_uri(
            {'PISOT_BARK_REGISTRY_URI': 's3://rb/custom/'}, 'n1', 'x'),
            's3://rb/custom/n1/x.json')
        # No bucket, or a failed write: logged, False, and no local fallback.
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertFalse(pisot_ntfy.register_bark_delete(record, env={}, runner=runner))
        self.assertIn('will linger', err.getvalue())
        fail = lambda *a, **k: SimpleNamespace(returncode=1, stderr=b'AccessDenied\n')
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertFalse(pisot_ntfy.register_bark_delete(record, env=env, runner=fail))
        self.assertIn('AccessDenied', err.getvalue())

    def test_delete_failures_are_logged_to_a_file_not_devnull(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        log = os.path.join(d, 'bark.log')
        env = {'PISOT_BARK_KEY': 'k', 'PISOT_BARK_LOG': log}
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(pisot_ntfy.bark_delete(
                'abc123', 0, env=env, opener=FakeOpener(fail=True)))
        with open(log) as f:
            self.assertIn('delete failed for notice abc123', f.read())
        # The detached child's stderr is that file, never DEVNULL.
        seen = {}
        with mock.patch.object(pisot_ntfy.subprocess, 'Popen',
                               lambda cmd, **kw: seen.update(kw)):
            self.assertTrue(pisot_ntfy.schedule_bark_delete('abc123', 10, env=env))
        self.assertNotEqual(seen['stderr'], pisot_ntfy.subprocess.DEVNULL)
        self.assertEqual(seen['stderr'].name, log)

    def test_channels_alone_together_and_isolated(self):
        both = {'PISOT_NTFY_TOPIC': 't', 'PISOT_BARK_KEY': 'k'}
        op = FakeOpener()
        self.assertTrue(pisot_ntfy.send('x', 'y', env=both, opener=op))
        self.assertEqual(len(op.requests), 2)
        for fail_hosts in [('ntfy.sh',), ('api.day.app',)]:   # one down, other still sends
            op = FakeOpener(fail_hosts=fail_hosts)
            self.assertTrue(pisot_ntfy.send('x', 'y', env=both, opener=op))
            self.assertEqual(len(op.requests), 1)
        op = FakeOpener()                                     # to='' turns ntfy off only
        self.assertTrue(pisot_ntfy.send('x', 'y', env=both, opener=op, to=''))
        self.assertEqual([r.full_url for r in op.requests], ['https://api.day.app/push'])
        self.assertFalse(pisot_ntfy.send('x', 'y', env={}, opener=FakeOpener()))


class TestCatalog(unittest.TestCase):
    """The wording and layout of every notice (pisot_ntfy's builders)."""

    def test_usd_pads_amounts_to_one_width(self):
        self.assertEqual(pisot_ntfy.usd([(9.81, 'spent'), (14.25, 'cap'), (None, 'x')]),
                         ['$09.81 spent', '$14.25 cap'])
        self.assertEqual(pisot_ntfy.usd([(0.2, 'wait'), (115, 'budget')]),
                         ['$000.20 wait', '$115.00 budget'])
        self.assertEqual(pisot_ntfy.usd([(None, 'x')]), [])

    def test_body_drops_none_and_extra_blank_lines(self):
        self.assertEqual(pisot_ntfy.body('', 'a', None, '', '', ['b', None], '', ''), 'a\n\nb')

    def test_every_example_is_left_aligned_value_first(self):
        for label, n in pisot_ntfy.EXAMPLES:
            with self.subTest(label):
                self.assertTrue(n.body)
                self.assertEqual(n.text, n.text.encode('ascii').decode())    # titles are ASCII
                self.assertIn(n.priority, pisot_ntfy.PRIORITIES)
                for tag in n.tags.split(','):
                    self.assertIn(tag, pisot_ntfy.EMOJI)
                for line in n.body.splitlines():
                    self.assertEqual(line, line.strip())                     # no indents
                    self.assertNotIn('None', line)
                    self.assertNotIn('?', line)
                    self.assertNotRegex(line, r'^\$[0-9.]+$')                # $ always explained
                    if line.startswith('$') and '/h' not in line.split(' ')[0]:
                        self.assertRegex(line, r'^\$\d+\.\d\d ')

    def test_dollar_amounts_in_a_block_line_up(self):
        for label, n in pisot_ntfy.EXAMPLES:
            for block in n.body.split('\n\n'):
                widths = {len(l.split(' ')[0]) for l in block.splitlines()
                          if l.startswith('$') and '/h' not in l.split(' ')[0]}
                with self.subTest(label):
                    self.assertLessEqual(len(widths), 1, block)

    def test_started_keeps_only_the_measured_speed(self):
        bench = ('Bench (32 cores, 2.8s): 6.51M nodes/s (0.20M/vCPU) | '
                 'ETA ~4.48d | est ~$43.00 (@ $0.40/hr)')
        n = pisot_ntfy.started('a09135f', 'proof', 12, 13, 32, 'c7i.8xlarge', '0.40', '9.8', '15', bench)
        self.assertIn('6.51M nodes/s speed test (32 cores, 2.8 s)', n.body)
        self.assertIn('$09.80 spent so far (est.)', n.body)
        self.assertNotIn('ETA', n.body)
        self.assertNotIn('43', n.body)
        self.assertIn('speed test failed', pisot_ntfy.started('x', 'proof', 1, 0, 4, bench='failed').body)
        self.assertNotIn('speed test', pisot_ntfy.started('x', 'proof', 1, 0, 4).body)

    def test_update_held_without_inflight(self):
        n = pisot_ntfy.update_held('aaaaaaa', 'bbbbbbb', 'edited', '')
        self.assertIn('tracked files were edited on the node', n.body)
        self.assertNotIn('drain', n.body)
        self.assertIn('3 tasks in flight', pisot_ntfy.update_held('a', 'b', 'version', '3').body)

    def test_cli_sends_from_key_value_args(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        with open(os.path.join(d, 'cost_state.json'), 'w') as f:
            json.dump({'cum_usd': 9.494}, f)
        sent = []
        with mock.patch.object(pisot_ntfy, 'send_notice', sent.append):
            self.assertEqual(pisot_ntfy.main(['powered_off', 'reason=grace period over',
                                              f'data={d}', 'budget=15']), 0)
            self.assertEqual(pisot_ntfy.main(['no_such_kind']), 2)
            self.assertEqual(pisot_ntfy.main(['worker_crashed', 'rc=9']), 2)   # missing args
        [n] = sent
        self.assertEqual(n.text, 'powered off')
        self.assertIn('$09.49 spent so far (est.)', n.body)
        now = pisot_ntfy.powered_off('t=1..2 finished', headline='job done, off now')
        self.assertEqual(now.text, 'job done')
        self.assertIn('powering off now', now.body)

    def test_cli_still_takes_the_old_form(self):
        # A node's old update.sh calls the new file once, right after the checkout.
        sent = []
        with mock.patch.object(pisot_ntfy, 'send', lambda *a, **k: sent.append(a)):
            self.assertEqual(pisot_ntfy.main(['--title', 'code updated', '--priority', 'low',
                                              '--tags', 'x', 'a -> b']), 0)
        self.assertEqual(sent, [('code updated', 'a -> b', 'low', 'x')])

    def test_spent_prefers_a_fresh_guard_estimate(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        with open(os.path.join(d, 'cost_state.json'), 'w') as f:
            json.dump({'cum_usd': 9.0}, f)
        self.assertEqual(pisot_ntfy.spent_so_far(d), 9.0)
        with open(os.path.join(d, 'budget_est.json'), 'w') as f:
            json.dump({'ts': 1000, 'est_usd': 11.0}, f)
        self.assertEqual(pisot_ntfy.spent_so_far(d, now=1100), 11.0)
        self.assertEqual(pisot_ntfy.spent_so_far(d, now=5000), 9.0)   # stale estimate
        self.assertIsNone(pisot_ntfy.spent_so_far(os.path.join(d, 'none')))

    def test_shell_callers_match_the_catalog(self):
        """Every `notify KIND key=...` in run.sh and update.sh names a builder and
        only its parameters (plus data=, which fills in the spend)."""
        import inspect
        import re
        found = 0
        for rel in ('cluster/node/run.sh', 'cluster/node/update.sh', 'cluster/ops/lib.sh', 'cluster/ops/deploy.sh',
                    'cluster/ops/update.sh', 'cluster/ops/release.sh', 'cluster/ops/set_env.sh', 'cluster/ops/test.sh'):
            with open(os.path.join(ROOT, rel)) as f:
                text = f.read().replace('\\\n', ' ')
            for kind, rest in re.findall(r'(?m)^[ \t]*notify ([a-z_]+)(.*)$', text):
                found += 1
                with self.subTest(f'{rel}: {kind}'):
                    self.assertIn(kind, pisot_ntfy.KINDS)
                    params = set(inspect.signature(pisot_ntfy.KINDS[kind]).parameters)
                    for key in re.findall(r'(?:^|\s)([a-z_]+)=', rest):
                        self.assertIn(key, params | {'data'})
        self.assertGreaterEqual(found, 7 + 8)       # run.sh and update.sh, then the ops scripts

    def test_docs_show_every_example(self):
        with open(os.path.join(ROOT, 'docs', 'NOTIFICATIONS.md'), encoding='utf-8') as f:
            docs = f.read()
        for label, n in pisot_ntfy.EXAMPLES:
            with self.subTest(label):
                self.assertIn(pisot_ntfy.render(n), docs)

    def test_truth_table_covers_every_kind_and_matches_the_docs(self):
        # Every catalog example has exactly one truth-table row, and the docs
        # hold the generated table verbatim, so neither can drift.
        self.assertEqual({label for label, _ in pisot_ntfy.EXAMPLES},
                         set(pisot_ntfy.CATALOG_INFO))
        rows = pisot_ntfy.truth_table_rows()
        self.assertEqual(len(rows), len(pisot_ntfy.EXAMPLES) + len(pisot_ntfy.EXTRA_TRUTH_ROWS))
        by_label = {row[0]: row for row in rows}
        for label, n in pisot_ntfy.EXAMPLES:
            row = by_label[label]
            with self.subTest(label):
                self.assertEqual(row[2], f'{n.priority}/{pisot_ntfy.BARK_LEVELS[n.priority]}')
                self.assertEqual(row[4], n.tags.split(',')[0])          # icon
                self.assertEqual(row[5], pisot_ntfy.bark_body(n.body, n.text))
                if n.priority in pisot_ntfy.BARK_KEPT_PRIORITIES:
                    self.assertEqual(row[6], 'kept')
                    self.assertTrue(row[3].startswith('event:'), row)   # faults by event
                else:
                    self.assertTrue(row[3].startswith('node:'), row)    # lifecycle by node
                    self.assertNotEqual(row[6], 'kept')
        self.assertEqual(by_label['powered off'][6], 'orchestrator-verified')
        self.assertEqual(by_label['1. started'][6], 'orchestrator-verified')
        self.assertEqual(by_label['status snapshot'][6], 'never sent')
        with open(os.path.join(ROOT, 'docs', 'NOTIFICATIONS.md'), encoding='utf-8') as f:
            docs = f.read()
        self.assertIn(pisot_ntfy.render_truth_table(), docs)

    def test_status_snapshots_are_off_and_launchers_force_alerts_only(self):
        import watch_status
        self.assertFalse(watch_status.should_send_notice(False, False))
        self.assertTrue(watch_status.should_send_notice(True, False))
        self.assertTrue(watch_status.should_send_notice(False, True))
        with open(os.path.join(ROOT, 'muse-resume', 'pipeline', 'watch_status.py')) as f:
            src = f.read()
        self.assertNotIn('status {time', src)              # no snapshot headline
        self.assertNotIn('notify_gate', src)               # no periodic gate
        with open(os.path.join(ROOT, 'cluster', 'node', 'run.sh')) as f:
            run = f.read()
        self.assertIn('--ntfy-alerts-only', run)
        self.assertNotIn('${PISOT_BARK_KEY:+--ntfy-alerts-only}', run)   # unconditional
        self.assertIn('PISOT_BARK_SENDER=node', run)


KEY = 'PISOT_NTFY_' + 'TOPIC'     # the name of the setting; the scan for literal topics must not see a value here


class TestChangesFromOutside(unittest.TestCase):
    """Notices for changes made to a node by the ops scripts, the orchestrator and job.py."""

    def test_node_action_says_what_happened_and_who_asked(self):
        n = pisot_ntfy.node_action('delete', 'teardown.sh')
        self.assertEqual((n.text, n.priority), ('node deleted', 'high'))
        self.assertIn('teardown.sh asked for it', n.body)
        n = pisot_ntfy.node_action('restart', 'release.sh', 'the hold was lifted')
        self.assertEqual(n.body.splitlines()[-1], 'the hold was lifted')
        for action in pisot_ntfy.NODE_ACTIONS:
            self.assertIn('asked for it', pisot_ntfy.node_action(action, 'orchestrator').body)

    def test_unknown_actions_are_refused_by_the_cli(self):
        with mock.patch.object(pisot_ntfy, 'send_notice') as send:
            self.assertEqual(pisot_ntfy.main(['node_action', 'action=explode', 'by=x']), 2)
            self.assertEqual(pisot_ntfy.main(['job_action', 'action=explode', 'job=a']), 2)
            send.assert_not_called()

    def test_cli_sends_a_node_action_from_the_ops_scripts_arguments(self):
        sent = []
        with mock.patch.object(pisot_ntfy, 'send_notice', sent.append):
            self.assertEqual(pisot_ntfy.main(['node_action', 'action=restart', 'by=update.sh',
                                              'detail=update to the latest code']), 0)
        [n] = sent
        self.assertEqual(n.text, 'node service restarting')
        self.assertIn('update to the latest code', n.body)

    def test_topic_from_cluster_files(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.assertEqual(pisot_ntfy.topic_from_files(d), '')
        self.assertEqual(pisot_ntfy.topic_from_files(os.path.join(d, 'none')), '')
        with open(os.path.join(d, 'a.env'), 'w') as f:
            f.write(f'PROVIDER=aws\n# {KEY}=commented-out\n')
        with open(os.path.join(d, 'b.env'), 'w') as f:
            f.write(f'PROVIDER=gcp\n{KEY}=secret-topic   # the phone\n')
        self.assertEqual(pisot_ntfy.topic_from_files(d), 'secret-topic')
        with open(os.path.join(d, 'a.env'), 'a') as f:
            f.write(f'export {KEY}="first-topic"\n')
        self.assertEqual(pisot_ntfy.topic_from_files(d), 'first-topic')

    def _cli(self):
        for sub in ('ops', 'node'):
            p = os.path.join(ROOT, 'cluster', sub)
            if p not in sys.path:
                sys.path.insert(0, p)
        import job
        return job

    def test_job_tell_titles_the_notice_jobs_and_uses_the_topic(self):
        job = self._cli()
        sent = []
        env = {k: v for k, v in os.environ.items() if k not in ('PISOT_NTFY_TOPIC', 'NTFY_TOPIC', 'OPS_NOTIFY')}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.dict(os.environ, {'PISOT_NTFY_TOPIC': 'my-topic'}), \
                mock.patch.object(pisot_ntfy, 'send', lambda *a, **k: sent.append((a, k)) or True):
            job.tell('start', 'bench-1', 'test job, t=9', by='drew')
        [(args, kw)] = sent
        self.assertEqual(args[0], 'job started')
        self.assertIn('drew asked for it', args[1])
        self.assertEqual(pisot_ntfy.node_name(kw['env']), 'jobs')
        self.assertEqual(pisot_ntfy.topic(kw['env']), 'my-topic')

    def test_job_tell_falls_back_to_the_cluster_files_and_obeys_the_off_switch(self):
        job = self._cli()
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        with open(os.path.join(d, 'x.env'), 'w') as f:
            f.write(f'{KEY}=from-file\n')
        sent = []
        env = {k: v for k, v in os.environ.items() if k not in ('PISOT_NTFY_TOPIC', 'NTFY_TOPIC', 'OPS_NOTIFY')}
        fake = lambda *a, **k: sent.append(pisot_ntfy.topic(k['env'])) or True    # noqa: E731
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(pisot_ntfy, 'send', fake), \
                mock.patch.object(job.wake.W, 'clusters_dir', lambda: d):
            job.tell('stop', 'bench-1')
            with mock.patch.dict(os.environ, {'OPS_NOTIFY': '0'}):
                job.tell('stop', 'bench-1')
        self.assertEqual(sent, ['from-file'])           # the second call was switched off

    def test_a_job_stop_is_announced_once_and_a_stopped_job_stays_quiet(self):
        job = self._cli()

        class Store:
            def __init__(self, state):
                self.spec = {'id': 'a', 'state': state, 'proof': False, 't_min': 9, 't_max': 9, 'watch': None}

            def get(self, jid):
                return dict(self.spec)

            def change(self, jid, edit):
                self.spec = edit(self.spec) or self.spec
                return dict(self.spec)
        told = []
        with mock.patch.object(job, 'tell', lambda *a, **k: told.append(a)), \
                contextlib.redirect_stdout(io.StringIO()):
            job.stop(Store('on'), SimpleNamespace(id='a'))
            job.stop(Store('stopped'), SimpleNamespace(id='a'))
        self.assertEqual(told, [('stop', 'a', 'test job, t=9')])

    def test_main_announces_a_start_but_not_a_dry_run(self):
        job = self._cli()

        class Store:
            def __init__(self):
                self.spec = job.J.check({'id': 'a', 't_min': 9, 't_max': 9, 'created_ts': 1, 'started_ts': 1,
                                         'state': 'stopped', 'by': 'drew',
                                         'about': {'what': 'A short search is run on one node to try out the start notice.',
                                                   'learn': 'Whether starting a described job sends exactly one phone notice.',
                                                   'series': 'This test stands alone, as part of the unit tests.'}})

            def get(self, jid):
                return dict(self.spec)

            def change(self, jid, edit):
                self.spec = edit(self.spec) or self.spec
                return dict(self.spec)

            def nodes(self):
                return {}
        told = []
        for extra, expected in (([], 1), (['--dry-run'], 0)):
            with mock.patch.object(job, 'tell', lambda *a, **k: told.append((a, k))), \
                    mock.patch.object(job, 'jobs_uri', lambda arg: 's3://b/queue/jobs'), \
                    mock.patch.object(job.J, 'JobStore', lambda *a, **k: Store()), \
                    contextlib.redirect_stdout(io.StringIO()):
                told.clear()
                # --queue-only: the stand-in list has no nodes (docs/JOBS.md, "A job no node can take")
                self.assertEqual(job.main(['start', 'a', '--by', 'drew', '--queue-only', *extra]), 0)
            self.assertEqual(len(told), expected, extra)
        with mock.patch.object(job, 'tell', lambda *a, **k: told.append((a, k))), \
                mock.patch.object(job, 'jobs_uri', lambda arg: 's3://b/queue/jobs'), \
                mock.patch.object(job.J, 'JobStore', lambda *a, **k: Store()), \
                contextlib.redirect_stdout(io.StringIO()):
            told.clear()
            job.main(['start', 'a', '--by', 'drew', '--queue-only'])
        self.assertEqual(told, [(('start', 'a', 'test job, t=9'), {'by': 'drew'})])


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
                             '--grace-sec', '1800', '--hourly-usd', '0.40', '--budget-usd', '15',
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
        self.assertEqual(title, 'job done')
        self.assertIn('30m until power-off', body)
        for want in ('t=12..13 finished', ' UTC power-off time',
                     '$00.20 for the 30-minute wait at $0.40/h', '$09.29 spent so far (est.)',
                     '$15.00 total budget', f'touch {self.stay} keeps it up',
                     'sudo poweroff powers off now'):
            self.assertIn(want, body)
        self.assertEqual(body.splitlines()[0], 't=12..13 finished')

    def test_the_default_grace_is_45_seconds_and_says_so_in_seconds(self):
        with open(self.cost, 'w') as f:
            json.dump({'cum_usd': 9.29}, f)
        c = Clock()
        self.assertEqual(self.run_wd(self.args(grace_sec=45), c), wind_down.EXIT_GRACE_OVER)
        self.assertAlmostEqual(c.elapsed_min() * 60, 45, places=1)
        self.assertEqual(len(self.sent), 1)
        body = self.sent[0][1]
        self.assertIn('45s until power-off', body)
        self.assertRegex(body, r'\d\d:\d\d:\d\d UTC power-off time')     # to the second: it is under a minute away
        self.assertIn('for the 45-second wait at $0.40/h', body)
        self.assertEqual(wind_down.parse(['--stay-file', 'x']).grace_sec, 45)

    def test_odd_lengths_are_written_out(self):
        self.assertEqual([pisot_ntfy._span(n) for n in (0, 45, 60, 90, 1800)], ['0s', '45s', '1m', '1m 30s', '30m'])
        self.assertEqual([pisot_ntfy._wait_name(n) for n in (45, 60, 90, 1800)], ['45-second', '1-minute', '1m 30s', '30-minute'])
        self.assertIn('starts a 45-second countdown', pisot_ntfy.staying_up(None, '/x/stay_up', 45).body)

    def test_a_cap_under_a_minute_away_is_kept_to_the_second(self):
        est = {'ts': 1000, 'est_usd': 14.2425, 'cap_usd': 14.25, 'rate_usd_h': 0.72}   # 0.0075 USD left = 37.5 s
        self.assertEqual(wind_down.plan(45, 0.4, est, 1000)[::2], (37, True))
        est = {'ts': 1000, 'est_usd': 14.0, 'cap_usd': 14.25, 'rate_usd_h': 0.54}      # 27.7 min: whole minutes
        self.assertEqual(wind_down.plan(1800, 0.4, est, 1000)[::2], (27 * 60, True))

    def test_budget_cap_shortens_the_grace(self):
        c = Clock()
        with open(self.est, 'w') as f:   # 0.25 USD left at 0.54/h -> 27.7 min
            json.dump({'ts': c.now(), 'est_usd': 14.0, 'cap_usd': 14.25,
                       'rate_usd_h': 0.54, 'budget_usd': 15}, f)
        self.assertEqual(self.run_wd(self.args(), c), wind_down.EXIT_GRACE_OVER)
        self.assertAlmostEqual(c.elapsed_min(), 27, places=2)
        title, body, _ = self.sent[0]
        self.assertEqual(title, 'job done')
        self.assertIn('27m until power-off', body)
        self.assertIn('$00.18 for the 27-minute wait at $0.40/h', body)
        self.assertIn('$14.00 spent so far (est.)', body)   # the guard's figure
        self.assertIn('cut short by the budget cap', body)

    def test_stale_or_missing_estimate_is_ignored(self):
        c = Clock()
        with open(self.est, 'w') as f:
            json.dump({'ts': c.now() - 3600, 'est_usd': 14.2, 'cap_usd': 14.25,
                       'rate_usd_h': 0.54}, f)
        self.assertEqual(wind_down.plan(1800, 0.4, wind_down.read_json(self.est), c.now())[0], 1800)
        self.assertEqual(wind_down.plan(1800, 0.4, None, c.now())[0], 1800)
        self.assertEqual(wind_down.plan(1800, 0.4, {'ts': 'x'}, c.now())[0], 1800)

    def test_no_budget_left_means_off_now(self):
        c = Clock()
        with open(self.est, 'w') as f:
            json.dump({'ts': c.now(), 'est_usd': 14.3, 'cap_usd': 14.25, 'rate_usd_h': 0.54}, f)
        self.assertEqual(self.run_wd(self.args(), c), wind_down.EXIT_GRACE_OVER)
        self.assertEqual(c.elapsed_min(), 0)
        self.assertEqual(self.sent[0][0], 'job done')
        self.assertIn('powering off now', self.sent[0][1])

    def test_unknown_rate(self):
        self.run_wd(self.args(hourly_usd=0.0), Clock())
        self.assertIn('30-minute wait: cost unknown', self.sent[0][1])

    def test_stay_up_pauses_then_removal_restarts(self):
        c = Clock(at={5 * 60: lambda: open(self.stay, 'w').close(),
                      65 * 60: lambda: os.remove(self.stay)})
        self.assertEqual(self.run_wd(self.args(), c), wind_down.EXIT_GRACE_OVER)
        self.assertEqual([s[0] for s in self.sent],
                         ['job done', 'staying up', 'powering off'])
        self.assertEqual(self.sent[1][2], 'low')
        self.assertAlmostEqual(c.elapsed_min(), 95, delta=0.5)

    def test_stay_up_already_present(self):
        open(self.stay, 'w').close()
        c = Clock(at={10 * 60: lambda: os.remove(self.stay)})
        self.run_wd(self.args(budget_usd=0.0), c)
        title, body, _ = self.sent[0]
        self.assertEqual(title, 'staying up')
        self.assertIn('job done', body)
        self.assertIn('t=12..13 finished', body)
        self.assertIn('no budget guard: power off by hand', body)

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
        self.signalled = 0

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
             mock.patch.object(guard.time, 'monotonic', lambda: clock['t']), \
             mock.patch.object(guard, '_worker_alive', lambda: worker_alive), \
             mock.patch.object(guard, '_signal_main_workers', self.count_signal), \
             mock.patch.object(guard.subprocess, 'run', lambda cmd, **k: runs.append(cmd)), \
             mock.patch.object(guard.pisot_ntfy, 'send',
                               lambda text, body, *a, **k: sent.append((text, k.get('to')))):
            try:
                guard.watch_budget('c7i.8xlarge', 15.0, 'topic', override_hourly=0.40,
                                   idle_kill_min=idle_kill_min, cost_state_path=self.cost,
                                   hit_file=self.hit, alert_state=self.alerts,
                                   est_file=self.est, stay_file=self.stay)
            except StopLoop:
                pass
        return sent, runs

    def count_signal(self):
        """Stands in for gcp_budget_guard._signal_main_workers. The real one reads /proc and SIGTERMs every
        top-level process on the machine whose command line names worker.py, check_run.py, program_job.py or
        foreign_watch.py: it must never run in a test, or it kills whatever else is running (a stub worker of
        test_run.sh in a parallel suite; a real worker on a laptop)."""
        self.signalled += 1

    def test_a_cap_tells_the_workers_to_stop_and_a_test_never_does_it_for_real(self):
        import subprocess
        import sys
        import time
        if not os.path.isdir('/proc'):
            self.skipTest('/proc: the real call reads it, so only Linux can show the harm')
        bystander = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', 'worker.py'])
        self.addCleanup(bystander.wait)       # cleanups run last-in first-out: kill it, then wait for it
        self.addCleanup(bystander.kill)
        time.sleep(0.2)
        self.set_cost(1.0)
        self.watch([14.3])
        self.assertGreaterEqual(self.signalled, 1, 'the cap must ask the workers to stop')
        time.sleep(0.3)
        self.assertIsNone(bystander.poll(), 'a process whose command line names worker.py was signalled by a test')

    def test_every_kind_of_worker_counts_as_busy(self):
        import re
        busy = ('python3 -u worker.py --queue s3://b/q', 'python3 -u /opt/pisot/src/muse-resume/pipeline/check_run.py',
                'python3 -u /opt/pisot/src/cluster/node/program_job.py --run-dir /x',
                'python3 -u /opt/pisot/src/muse-resume/pipeline/certcheck_run.py --certs /x')
        idle = ('python3 -u /opt/pisot/src/cluster/gcp_budget_guard.py --watch', 'python3 -u job_loop.py',
                'python3 -u watch_status.py -i 1', 'python3 -u /opt/pisot/src/cluster/cost.py watch')
        for cmd in busy:
            self.assertTrue(re.search(guard.WORKER_PATTERN, cmd), cmd)
        for cmd in idle:
            self.assertFalse(re.search(guard.WORKER_PATTERN, cmd), cmd)

    def test_warns_at_50_and_80_once_then_caps(self):
        self.set_cost(1.0)
        sent, runs = self.watch([7.6, 7.7, 12.1, 12.2, 14.3])
        self.assertEqual([s[0] for s in sent],
                         ['50% budget alert', '80% budget alert', 'budget cap'])
        self.assertTrue(all(s[1] == 'topic' for s in sent))
        self.assertIn(['sudo', 'poweroff'], runs)
        self.assertTrue(runs.index(['sudo', 'poweroff']) > 0 and runs[runs.index(['sudo', 'poweroff']) - 1][-1].endswith('cloud_stop.py'),
                        'the cloud stop comes right before the poweroff')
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
        self.assertEqual([s[0] for s in sent], ['80% budget alert'])

    def test_idle_backstop_waits_while_stay_file_exists(self):
        self.set_cost(1.0)
        open(self.stay, 'w').close()

        def on_tick(i):
            if i == 5 and os.path.exists(self.stay):
                os.remove(self.stay)
        sent, runs = self.watch([1.0] * 20, worker_alive=False, idle_kill_min=2, on_tick=on_tick)
        self.assertEqual([s[0] for s in sent], ['idle backstop'])
        # The guard asks the cloud to end billing (cloud_stop.py; a no-op on most clouds) right before the poweroff.
        self.assertEqual(runs, [[sys.executable, os.path.join(os.path.dirname(os.path.abspath(guard.__file__)), 'node', 'cloud_stop.py')],
                                ['sudo', 'poweroff']])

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
        for want in ('14:35 UTC AWS stops it', 'progress is saved',
                     'AWS restarts it when capacity returns'):
            self.assertIn(want, body)

    def test_aws_terminate(self):
        routes = dict(self.AWS_TOKEN)
        routes[('GET', '/spot/instance-action')] = [
            (200, '{"action": "terminate", "time": "2026-12-22T14:35:00Z"}')]
        _, sent = self.watch(routes)
        self.assertIn('it will not come back', sent[0][1])

    def test_gcp_preempted(self):
        routes = {('GET', '/instance/id'): [(200, '123')],
                  ('GET', '/instance/preempted'): [(200, 'FALSE'), (200, 'TRUE')]}
        cloud, sent = self.watch(routes)
        self.assertEqual(cloud.kind, 'gcp')
        self.assertEqual([s[0] for s in sent], ['spot interruption'])
        self.assertIn('now GCP preempts it', sent[0][1])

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
        n = dw.check(use(5))
        self.assertEqual(n.text, 'disk nearly full')
        self.assertIn('5.0 GB free (5%)', n.body)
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
