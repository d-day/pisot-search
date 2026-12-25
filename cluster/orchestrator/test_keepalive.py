"""Offline test of the micro's keep-alive (cluster/orchestrator/keepalive.py).

    python3 -m unittest cluster.orchestrator.test_keepalive -v

Nothing is touched: the `oci` call and the `job.py` call are replaced, and the settings and state files
live in a temporary folder. The one real file read is docs/fleet.json, whose idle rule the script uses.
"""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import keepalive  # noqa: E402

RULE = {'cpu_pct': 20.0, 'percentile': 95.0, 'days': 7.0}
DAY = 1440


class Completed:
    def __init__(self, rc=0, out='', err=''):
        self.returncode, self.stdout, self.stderr = rc, out, err


def oci_json(values):
    return json.dumps({'data': [{'aggregated-datapoints': [{'timestamp': 't', 'value': v} for v in values]}]})


class Judge(unittest.TestCase):
    def test_percentile_is_nearest_rank(self):
        v = list(range(1, 101))
        self.assertEqual(keepalive.percentile(v, 95), 95)
        self.assertEqual(keepalive.percentile(v, 50), 50)
        self.assertEqual(keepalive.percentile([7], 95), 7)

    def test_a_busy_machine_needs_nothing(self):
        got = keepalive.judge([60.0] * DAY, 24, RULE, 2)
        self.assertEqual((got['verdict'], got['short_minutes']), ('enough', 0))
        self.assertEqual(got['pct'], 60.0)

    def test_an_idle_machine_is_short_by_twice_what_the_rule_needs(self):
        got = keepalive.judge([1.0] * DAY, 24, RULE, 2)
        self.assertEqual(got['verdict'], 'short')
        self.assertEqual(got['short_minutes'], 146)          # the rule needs 73 of 1440 minutes; twice is 146

    def test_the_rule_boundary_without_margin(self):
        # Exactly 5% of the minutes (72 of 1440) is not enough: the 95th percentile is still a low minute.
        # It takes more than 5%: 73 minutes.
        at = [25.0] * 73 + [1.0] * (DAY - 73)
        self.assertEqual(keepalive.judge(at, 24, RULE, 1)['verdict'], 'enough')
        self.assertEqual(keepalive.percentile(at, 95), 25.0)  # the 95th percentile really is over 20%
        below = [25.0] * 72 + [1.0] * (DAY - 72)
        got = keepalive.judge(below, 24, RULE, 1)
        self.assertEqual((got['verdict'], got['short_minutes']), ('short', 1))
        self.assertLess(keepalive.percentile(below, 95), 20.0)

    def test_too_little_data_decides_nothing(self):
        for points in ([], [1.0] * 100):
            self.assertEqual(keepalive.judge(points, 24, RULE, 2)['verdict'], 'no_data')


class Rule(unittest.TestCase):
    def test_the_rule_comes_from_the_fleet_list(self):
        self.assertEqual(keepalive.load_rule(), RULE)

    def test_the_oracle_page_states_the_same_rule(self):
        with open(os.path.join(REPO, 'docs', 'ORACLE.md'), encoding='utf-8') as f:
            text = f.read()
        bullet = text[text.index('**Idle reclamation:**'):]
        bullet = bullet[:bullet.index('\n* ')]
        self.assertIn('7 days', bullet)
        self.assertIn('95th percentile', bullet)
        self.assertIn('20%', bullet)

    def test_a_missing_rule_is_a_setting_error(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'fleet.json')
            with open(p, 'w') as f:
                json.dump({'oracle': {'free_allowance': {}}}, f)
            with self.assertRaises(keepalive.Failure) as cm:
                keepalive.load_rule(p)
            self.assertEqual(cm.exception.code, keepalive.EXIT_SETTING)


class ReadCpu(unittest.TestCase):
    conf = {'KEEPALIVE_INSTANCE_ID': 'ocid1.instance.test', 'KEEPALIVE_COMPARTMENT_ID': 'ocid1.compartment.test',
            'OCI_AUTH': 'instance_principal'}

    def test_it_asks_for_this_machines_minutes_and_reads_the_values(self):
        with mock.patch.object(keepalive.subprocess, 'run', return_value=Completed(out=oci_json([1.5, 50.0]))) as run:
            self.assertEqual(keepalive.read_cpu(self.conf, 24), [1.5, 50.0])
        cmd = run.call_args[0][0]
        self.assertIn('CpuUtilization[1m]{resourceId = "ocid1.instance.test"}.mean()', cmd)
        self.assertEqual(cmd[cmd.index('--compartment-id') + 1], 'ocid1.compartment.test')
        self.assertEqual(cmd[cmd.index('--auth') + 1], 'instance_principal')

    def test_a_refusal_names_the_policy_to_add(self):
        err = '{"code": "NotAuthorizedOrNotFound", "status": 404}'
        with mock.patch.object(keepalive.subprocess, 'run', return_value=Completed(rc=1, err=err)):
            with self.assertRaises(keepalive.Failure) as cm:
                keepalive.read_cpu(self.conf, 24)
        self.assertEqual(cm.exception.code, keepalive.EXIT_DENIED)
        self.assertIn('read metrics', str(cm.exception))

    def test_another_failure_is_a_setting_error(self):
        with mock.patch.object(keepalive.subprocess, 'run', return_value=Completed(rc=1, err='boom')):
            with self.assertRaises(keepalive.Failure) as cm:
                keepalive.read_cpu(self.conf, 24)
        self.assertEqual(cm.exception.code, keepalive.EXIT_SETTING)


class JobCommand(unittest.TestCase):
    def test_the_job_is_a_low_priority_checker_run_on_one_node(self):
        job_id, cmd = keepalive.job_command({}, now=0)
        self.assertEqual(job_id, 'keepalive-19700101-0000')
        pairs = {cmd[i]: cmd[i + 1] for i in range(len(cmd) - 1) if cmd[i].startswith('--')}
        self.assertEqual(pairs['--node'], 'oci-free-micro')
        self.assertEqual(pairs['--per-cell'], '1')
        self.assertEqual(pairs['--kind'], 'verification')
        self.assertIn('--priority=-10', cmd)
        self.assertTrue(os.path.exists(os.path.join(REPO, pairs['--survivors'])), 'the survivors file exists')
        self.assertNotIn('--proof', cmd)                      # a test: it counts toward nothing
        self.assertTrue(all(pairs[k].strip() for k in ('--what', '--learn', '--series')))

    def test_every_flag_it_uses_is_one_job_py_accepts(self):
        with open(os.path.join(REPO, 'cluster', 'ops', 'job.py'), encoding='utf-8') as f:
            source = f.read()
        known = set(re.findall(r"add_argument\(\s*'(--[a-z-]+)'", source))
        used = {re.sub(r'=.*', '', c) for c in keepalive.job_command({})[1] if c.startswith('--')}
        self.assertEqual(used - known, set(), 'job.py no longer has these flags')


class Main(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, 'state.json')
        env = {'KEEPALIVE_STATE': self.state, 'PISOT_ORCH_ENV': os.path.join(self.tmp.name, 'none.env'),
               'KEEPALIVE_INSTANCE_ID': 'i', 'KEEPALIVE_COMPARTMENT_ID': 'c'}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.job_calls = []

    def run_main(self, points, *argv, job_rc=0):
        def fake_run(cmd, **kw):
            self.job_calls.append(cmd)
            return Completed(rc=job_rc, out='queued')
        out = io.StringIO()
        with mock.patch.object(keepalive, 'read_cpu', return_value=points), \
                mock.patch.object(keepalive.subprocess, 'run', side_effect=fake_run), \
                contextlib.redirect_stdout(out):
            rc = keepalive.main(list(argv))
        return rc, out.getvalue()

    def saved(self):
        with open(self.state, encoding='utf-8') as f:
            return json.load(f)

    def test_measure_and_plan_never_queue(self):
        for mode in ('measure', 'plan'):
            rc, out = self.run_main([1.0] * DAY, mode)
            self.assertEqual(rc, 0, out)
        self.assertEqual(self.job_calls, [])
        self.assertEqual(self.saved()['last_decision']['action'], 'planned')

    def test_run_without_submit_queues_nothing(self):
        rc, out = self.run_main([1.0] * DAY, 'run')
        self.assertEqual((rc, self.job_calls), (0, []))
        self.assertIn('add --submit', out)

    def test_a_busy_machine_queues_nothing_even_with_submit(self):
        rc, out = self.run_main([60.0] * DAY, 'run', '--submit')
        self.assertEqual((rc, self.job_calls), (0, []))
        self.assertIn('nothing queued', out)
        self.assertEqual(self.saved()['last_decision']['why'], 'enough')

    def test_too_little_data_queues_nothing_and_says_so(self):
        rc, out = self.run_main([1.0] * 30, 'run', '--submit')
        self.assertEqual((rc, self.job_calls), (keepalive.EXIT_DATA, []))
        self.assertIn('too little data', out)

    def test_an_idle_machine_queues_one_job_and_then_waits(self):
        rc, _ = self.run_main([1.0] * DAY, 'run', '--submit')
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.job_calls), 1)
        cmd = self.job_calls[0]
        self.assertIn('start', cmd)
        self.assertIn('oci-free-micro', cmd)
        job = self.saved()['last_submit']['job']
        self.assertTrue(job.startswith('keepalive-'))
        rc, out = self.run_main([1.0] * DAY, 'run', '--submit')           # inside the 6 hour gap
        self.assertEqual((rc, len(self.job_calls)), (0, 1))
        self.assertIn('waiting', out)
        with mock.patch.dict(os.environ, {'KEEPALIVE_MIN_GAP_H': '0'}):    # gap over: another one
            self.run_main([1.0] * DAY, 'run', '--submit')
        self.assertEqual(len(self.job_calls), 2)

    def test_a_failed_queue_call_is_reported_and_not_remembered(self):
        rc, out = self.run_main([1.0] * DAY, 'run', '--submit', job_rc=1)
        self.assertEqual(rc, keepalive.EXIT_QUEUE)
        self.assertIn('nothing was queued', out)
        self.assertNotIn('last_submit', self.saved())
        self.assertEqual(self.saved()['last_decision']['action'], 'failed')

    def test_the_numbers_are_kept_for_looking_at_later(self):
        self.run_main([30.0] * DAY, 'measure', '--json')
        last = self.saved()['last_measure']
        self.assertEqual((last['verdict'], last['minutes_seen']), ('enough', DAY))


if __name__ == '__main__':
    unittest.main()
