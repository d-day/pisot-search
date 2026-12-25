"""Tests for the end of a readiness run (cluster/ops/readiness.py: finish, collect) with fakes:
no cloud, no SSH, no machine is started."""
import argparse
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import readiness as R  # noqa: E402


class FakeCloud:
    """Answers the lib.sh snippets the end of a run sends, per node."""

    def __init__(self, state, answers, collects=True):
        self.state, self.answers, self.collects = state, answers, collects
        self.calls = []

    def lib(self, node, script, timeout=1200):
        self.calls.append((node, script))
        if script == 'node_state':
            return self.state[node]
        if script.startswith('node_ssh true'):
            return 'yes' if self.answers.get(node, True) else ''
        if script.startswith('node_stop_cloud'):
            self.state[node] = 'stopped'
            return ''
        if 'tar -C' in script:
            return 'COLLECTED' if self.collects else ''
        return ''


def make_ops(root, fake):
    a = argparse.Namespace(run_id='t-1', nodes=['n1', 'n2'], roles=('steady', 'crash'), dry_run=False,
                           role_of={'n1': 'steady', 'n2': 'crash'}, runs_dir=root, jobs=None, budget=4.0,
                           lease_ttl=R.LEASE_TTL, preempt_at=10, preempt_for=5, stop_at=30, crash_at=20)
    ops = R.Ops(a)
    ops.lib = fake.lib
    ops.started = []
    ops.start = lambda n, wait=True: (ops.started.append(n), fake.state.__setitem__(n, 'running'))
    ops.ops = lambda *args, **kw: 0
    ops.store = lambda: mock.Mock(nodes=lambda: {})
    return ops


def run_finish(state, answers, collects=True):
    fake = FakeCloud(dict(state), answers, collects)
    with tempfile.TemporaryDirectory() as root, \
            mock.patch.object(R.time, 'sleep'), \
            mock.patch.object(R.subprocess, 'run', return_value=mock.Mock(returncode=0)):
        ops = make_ops(root, fake)
        ops.finish(0, done=True)
        return ops, fake


class FinishTest(unittest.TestCase):
    def test_healthy_nodes_are_not_powered_on_again(self):
        ops, _ = run_finish({'n1': 'running', 'n2': 'running'}, {})
        self.assertEqual(ops.started, [])
        self.assertEqual(ops.plan.get('failed_steps', []), [])

    def test_a_stopped_node_is_powered_on(self):
        ops, _ = run_finish({'n1': 'running', 'n2': 'stopped'}, {'n1': True, 'n2': True})
        self.assertEqual(ops.started, ['n2'])

    def test_a_node_the_cloud_calls_running_but_that_does_not_answer_is_stopped_then_started(self):
        # ready-5: the crashed node was still 'running' to the cloud, so nothing was powered on
        # and its folder was never copied.
        ops, fake = run_finish({'n1': 'running', 'n2': 'running'}, {'n2': False})
        self.assertEqual(ops.started, ['n2'])
        self.assertTrue(any(c[0] == 'n2' and c[1].startswith('node_stop_cloud') for c in fake.calls))

    def test_a_folder_that_cannot_be_copied_fails_the_run_instead_of_passing_silently(self):
        ops, _ = run_finish({'n1': 'running', 'n2': 'running'}, {}, collects=False)
        steps = ops.plan['failed_steps']
        self.assertEqual({(s['step'], s['node']) for s in steps}, {('collect', 'n1'), ('collect', 'n2')})


if __name__ == '__main__':
    unittest.main()
