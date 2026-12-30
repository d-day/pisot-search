"""Tests for a job no node on now can take (docs/JOBS.md, "A job no node can take"): `job.py start` without --wake
refuses it unless --queue-only says the wait is meant, and `job.py wait` stops waiting for it.

On 2026-12-30 `intr-g-4` was started for `gcs-cent1` without --wake. The node had powered itself off 3.5 minutes
earlier, but its last report was under 15 minutes old, so start said "nodes that can take it: gcs-cent1"; nothing
started a node and `wait` watched "no node is working on it" for 2 hours. No network, no cloud, no S3: the job list
is a stand-in.

Run:  python3 -m unittest cluster.ops.test_start_needs_wake -v
"""
import contextlib
import io
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
os.environ['PISOT_NO_BEHIND_CHECK'] = '1'      # job.main() must not fetch in these tests
os.environ['OPS_NOTIFY'] = '0'                 # and must not send a phone notice
import job as cli  # noqa: E402
import jobs as J  # noqa: E402

NOW = 1_800_000_000
ABOUT = ['--what', 'A short search of one line is queued to see whether a job no node can take is refused.',
         '--learn', 'Whether start says so at once instead of leaving the job to wait for a node nobody starts.',
         '--series', 'This test stands alone, as part of the unit tests.']


def busy(age=30, job='other-1'):
    return {'ts': NOW - age, 'state': 'running', 'job': job, 'idle_poweroff': True, 'grace_sec': 45}


def idle(age, poweroff=True, **kw):
    return dict({'ts': NOW - age, 'state': 'idle', 'job': None, 'idle_poweroff': poweroff, 'grace_sec': 45}, **kw)


class Store:
    uri = 's3://b/queue/jobs'

    def __init__(self, reports=None, *jobs):
        self.specs = {j['id']: J.check(j) for j in jobs}
        self.reports = reports or {}

    def get(self, jid):
        return self.specs.get(jid)

    def jobs(self):
        return dict(self.specs), {}

    def add(self, j):
        self.specs[j['id']] = J.check(j)
        return True

    def change(self, jid, edit):
        self.specs[jid] = J.check(edit(self.specs[jid]) or self.specs[jid])
        return self.specs[jid]

    def nodes(self):
        if isinstance(self.reports, Exception):
            raise self.reports
        return dict(self.reports)

    def owner(self, jid):
        return None


def start(store, *args, jid='w-1'):
    """(the job as stored or None, what was printed, the error or None)"""
    out, err = io.StringIO(), None
    a = cli.parser().parse_args(['start', jid, '--pin', 'none', *args])
    with contextlib.redirect_stdout(out):
        try:
            cli.start(store, a, NOW)
        except (J.BadJob, SystemExit) as e:
            err = str(e)
    return store.specs.get(jid), out.getvalue(), err


class Awake(unittest.TestCase):
    def test_a_node_with_a_job_and_a_fresh_report_is_on(self):
        self.assertTrue(cli.awake(busy(), NOW))

    def test_a_report_older_than_15_minutes_is_off(self):
        self.assertFalse(cli.awake(busy(age=cli.FRESH_SEC), NOW))

    def test_an_idle_node_that_powers_off_is_gone_soon_after_its_grace(self):
        self.assertTrue(cli.awake(idle(60), NOW))          # inside 45 s grace + 30 s slack
        self.assertFalse(cli.awake(idle(258), NOW))        # intr-g-4: 4 min after the last report, under FRESH_SEC

    def test_a_grace_deadline_decides_when_the_node_gives_it(self):
        self.assertTrue(cli.awake(idle(200, grace_until=NOW + 10), NOW))
        self.assertFalse(cli.awake(idle(20, grace_until=NOW - 1), NOW))

    def test_a_node_that_stays_up_when_idle_is_on_while_its_report_is_fresh(self):
        self.assertTrue(cli.awake(idle(600, poweroff=False), NOW))
        self.assertTrue(cli.awake(idle(600, grace_stay=True), NOW))


class Start(unittest.TestCase):
    def test_the_intr_g_4_case_is_refused_and_nothing_is_added(self):
        store = Store({'gcs-cent1': idle(258)})
        job, out, err = start(store, '--t', '9', '--node', 'gcs-cent1', *ABOUT)
        self.assertIsNone(job)
        self.assertIn('no node that may take w-1 is on (gcs-cent1', err)
        self.assertIn('--wake auto', err)
        self.assertIn('--queue-only', err)
        self.assertIn('Nothing was added', err)

    def test_queue_only_adds_it_and_says_no_node_can_take_it_now(self):
        store = Store({'gcs-cent1': idle(258)})
        job, out, err = start(store, '--t', '9', '--node', 'gcs-cent1', '--queue-only', *ABOUT)
        self.assertIsNone(err)
        self.assertEqual(job['state'], 'on')
        self.assertIn('no node that can take it is on now', out)
        self.assertNotIn('nodes that can take it: gcs-cent1', out)

    def test_a_node_that_is_on_lets_it_through_as_before(self):
        store = Store({'gcs-cent1': busy()})
        job, out, err = start(store, '--t', '9', '--node', 'gcs-cent1', *ABOUT)
        self.assertIsNone(err)
        self.assertIn('nodes that can take it: gcs-cent1', out)

    def test_only_the_nodes_the_job_may_use_count(self):
        store = Store({'aws-east1': busy(), 'gcs-cent1': idle(258)})
        self.assertIn('(gcs-cent1', start(store, '--t', '9', '--node', 'gcs-cent1', *ABOUT)[2])
        self.assertIsNone(start(store, '--t', '9', *ABOUT, jid='w-2')[2])     # any node: aws-east1 is on

    def test_starting_a_stopped_job_again_is_refused_the_same_way(self):
        store = Store({'gcs-cent1': busy()})
        start(store, '--t', '9', '--node', 'gcs-cent1', *ABOUT)
        store.specs['w-1'] = dict(store.specs['w-1'], state='stopped')
        store.reports = {'gcs-cent1': idle(258)}
        job, out, err = start(store)
        self.assertIn('Nothing was changed', err)
        self.assertEqual(job['state'], 'stopped')
        self.assertEqual(start(store, '--queue-only')[0]['state'], 'on')

    def test_a_dry_run_and_a_pick_only_are_never_refused(self):
        store = Store({'gcs-cent1': idle(258)})
        self.assertIsNone(start(store, '--t', '9', '--node', 'gcs-cent1', '--dry-run', *ABOUT)[2])
        self.assertEqual(store.specs, {})

    def test_reports_that_cannot_be_read_are_not_a_reason_to_refuse(self):
        store = Store(J.S3Transient('slow'))
        job, out, err = start(store, '--t', '9', *ABOUT)
        self.assertIsNone(err)
        self.assertIn('whether a node is on to take it is not checked', out)


class Wait(unittest.TestCase):
    def run_wait(self, store, jid, steps=None):
        t = [float(NOW)]
        calls = [0]

        def sleep(sec):
            t[0] += sec
            calls[0] += 1
            if steps:
                steps(calls[0], store)
            if calls[0] > 10_000:
                raise AssertionError('wait never ended')
        out = io.StringIO()
        a = cli.parser().parse_args(['wait', jid, '--poll', '5'])
        with contextlib.redirect_stdout(out):
            rc = cli.wait(store, a, sleep=sleep, clock=lambda: t[0])
        return rc, out.getvalue(), t[0] - NOW

    def test_it_stops_waiting_when_no_node_that_may_take_it_is_on(self):
        store = Store({'gcs-cent1': idle(258)})
        start(store, '--t', '9', '--node', 'gcs-cent1', '--queue-only', *ABOUT)
        rc, out, waited = self.run_wait(store, 'w-1')
        self.assertEqual(rc, 1)
        self.assertIn('no node that may take it is on, and nothing starts one by itself', out)
        self.assertIn('stopped waiting', out)
        self.assertAlmostEqual(waited, cli.NOBODY_ON_SEC, delta=10)
        self.assertEqual(store.specs['w-1']['state'], 'on')        # wait only watches; the job is left as it is

    def test_a_node_that_is_on_but_busy_elsewhere_is_still_waited_for(self):
        store = Store({'gcs-cent1': busy()})
        start(store, '--t', '9', '--node', 'gcs-cent1', '--no-copy-results', *ABOUT)   # no S3 read at the end

        def steps(n, s):            # the node keeps reporting; after 10 minutes the job is stopped by hand
            s.reports = {'gcs-cent1': busy(age=-5 * n)}
            if n == 120:
                s.specs['w-1'] = dict(s.specs['w-1'], state='stopped')
        rc, out, waited = self.run_wait(store, 'w-1', steps)
        self.assertNotIn('stopped waiting', out)
        self.assertIn('no node is working on it', out)
        self.assertGreater(waited, cli.NOBODY_ON_SEC)


if __name__ == '__main__':
    unittest.main()
