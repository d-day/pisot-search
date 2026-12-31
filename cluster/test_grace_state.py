"""The grace period is a visible state: the countdown file, the orchestrator's label and `job.py status`.

    python3 -m unittest cluster.test_grace_state -v

The node writes `$DATA/grace_until` while it waits to power off (cluster/grace_state.py). The status feed,
the job report, the orchestrator feed and the fleet table read it. The dashboard page and the status feed
have their own checks in analysis/test_dashboard_poweringoff.py.
"""
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, 'orchestrator'))
sys.path.insert(0, os.path.join(HERE, 'node'))
sys.path.insert(0, os.path.join(HERE, 'ops'))
os.environ['PISOT_NO_BEHIND_CHECK'] = '1'

import grace_state  # noqa: E402
import watchdog  # noqa: E402
import wake  # noqa: E402
import wind_down  # noqa: E402


class CountdownFile(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, 'grace_until')

    def test_a_future_deadline_is_a_grace_period(self):
        grace_state.write(self.path, until=1100)
        self.assertEqual(grace_state.read(self.path, now=1000), (1100, False))

    def test_a_deadline_that_has_passed_is_not(self):
        grace_state.write(self.path, until=1100)
        self.assertEqual(grace_state.read(self.path, now=1100), (None, False))
        self.assertEqual(grace_state.read(self.path, now=5000), (None, False))

    def test_a_deadline_too_far_away_was_not_made_by_this_code(self):
        grace_state.write(self.path, until=1000 + grace_state.MAX_AHEAD_SEC + 10)
        self.assertEqual(grace_state.read(self.path, now=1000), (None, False))

    def test_a_missing_or_broken_file_is_no_grace_period(self):
        self.assertEqual(grace_state.read(self.path), (None, False))
        for text in ('', 'x', '[]', '{"until": "soon"}', '{"until": true}', '{"until": null, "stay": false}'):
            with open(self.path, 'w') as f:
                f.write(text)
            self.assertEqual(grace_state.read(self.path, now=1000), (None, False), text)
        self.assertEqual(grace_state.read('', now=1000), (None, False))
        grace_state.write('', until=1)                  # no path: nothing happens, nothing raises
        grace_state.clear('')

    def test_a_paused_countdown_is_told_from_a_leftover_by_the_age_of_the_file(self):
        grace_state.write(self.path, stay=True)
        mtime = os.path.getmtime(self.path)
        self.assertEqual(grace_state.read(self.path, now=mtime + 10), (None, True))
        self.assertEqual(grace_state.read(self.path, now=mtime + grace_state.STAY_MAX_AGE_SEC + 5), (None, False))

    def test_clear_removes_it_and_is_quiet_when_there_is_none(self):
        grace_state.write(self.path, until=time.time() + 60)
        grace_state.clear(self.path)
        self.assertFalse(os.path.exists(self.path))
        grace_state.clear(self.path)


class WindDownWritesIt(unittest.TestCase):
    """wind_down.run keeps the file true while it counts down and removes it however it ends."""

    def args(self, **kw):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        a = wind_down.parse(['--stay-file', os.path.join(d.name, 'stay_up'), '--grace-sec', '120',
                             '--hit-file', os.path.join(d.name, 'hit'), '--until-file', os.path.join(d.name, 'grace_until')])
        for k, v in kw.items():
            setattr(a, k, v)
        return a

    def clock(self):
        t = [1000.0]
        return t, (lambda: t[0]), (lambda s: t.__setitem__(0, t[0] + s))

    def test_the_file_holds_the_deadline_while_it_waits_and_is_gone_after(self):
        a = self.args()
        t, now, sleep = self.clock()
        seen = []

        def watching_sleep(s):
            seen.append(grace_state.read(a.until_file, now=t[0]))
            sleep(s)
        rc = wind_down.run(a, now=now, sleep=watching_sleep, notify=lambda *x, **k: None, log=lambda *x: None)
        self.assertEqual(rc, wind_down.EXIT_GRACE_OVER)
        self.assertTrue(seen and all(s == (1120, False) for s in seen), seen)   # 2 minutes from the start
        self.assertFalse(os.path.exists(a.until_file))

    def test_a_stay_file_pauses_it_and_removing_the_file_starts_a_new_countdown(self):
        a = self.args()
        t, now, sleep = self.clock()
        open(a.stay_file, 'w').close()
        seen = []

        def stepping_sleep(s):
            seen.append(grace_state.read(a.until_file, now=t[0]))
            sleep(s)
            if len(seen) == 2:
                os.remove(a.stay_file)
        rc = wind_down.run(a, now=now, sleep=stepping_sleep, notify=lambda *x, **k: None, log=lambda *x: None)
        self.assertEqual(rc, wind_down.EXIT_GRACE_OVER)
        self.assertEqual(seen[:2], [(None, True), (None, True)])
        self.assertTrue(all(s[0] is not None for s in seen[2:]), seen)
        self.assertFalse(os.path.exists(a.until_file))

    def test_a_stay_file_made_during_the_last_sleep_still_holds_the_node(self):
        a = self.args(grace_sec=45)
        t, now, sleep = self.clock()
        calls = []

        def late_sleep(s):
            calls.append(t[0])
            sleep(s)
            if t[0] >= 1045 and not os.path.exists(a.stay_file) and len(calls) < 40:
                open(a.stay_file, 'w').close()          # made in the last moments of the wait
            elif len(calls) > 12 and os.path.exists(a.stay_file):
                os.remove(a.stay_file)
        rc = wind_down.run(a, now=now, sleep=late_sleep, notify=lambda *x, **k: None, log=lambda *x: None)
        self.assertEqual(rc, wind_down.EXIT_GRACE_OVER)
        self.assertGreater(t[0], 1045 + 5, 'it powered off at the first deadline instead of pausing')

    def test_it_looks_at_the_stay_file_every_few_seconds(self):
        self.assertLessEqual(wind_down.POLL_SEC, 5)

    def test_the_budget_cap_ends_it_and_the_file_goes(self):
        a = self.args()
        t, now, sleep = self.clock()

        def hitting_sleep(s):
            open(a.hit_file, 'w').close()
            sleep(s)
        rc = wind_down.run(a, now=now, sleep=hitting_sleep, notify=lambda *x, **k: None, log=lambda *x: None)
        self.assertEqual(rc, wind_down.EXIT_BUDGET_CAP)
        self.assertFalse(os.path.exists(a.until_file))

    def test_without_an_until_file_nothing_is_written(self):
        a = self.args(until_file='')
        t, now, sleep = self.clock()
        rc = wind_down.run(a, now=now, sleep=sleep, notify=lambda *x, **k: None, log=lambda *x: None)
        self.assertEqual(rc, wind_down.EXIT_GRACE_OVER)


class OrchestratorLabel(unittest.TestCase):
    ca = staticmethod(watchdog.compute_availability)

    def test_a_node_waiting_to_power_off_is_in_grace(self):
        self.assertEqual(self.ca('running', grace_until=1100, now=1000, report_age_sec=5), 'RUNNING_GRACE')
        self.assertEqual(self.ca('running', grace_stay=True, report_age_sec=5), 'RUNNING_GRACE')

    def test_a_deadline_that_has_passed_is_idle_again(self):
        self.assertEqual(self.ca('running', grace_until=1000, now=1000, report_age_sec=5), 'RUNNING_IDLE')

    def test_a_job_wins_over_a_leftover_deadline(self):
        self.assertEqual(self.ca('running', job='a', grace_until=1100, now=1000, report_age_sec=5), 'RUNNING_BUSY')

    def test_a_silent_node_stays_silent(self):
        self.assertEqual(self.ca('running', grace_until=1100, now=1000, report_age_sec=2000), 'RUNNING_SILENT')

    def test_a_stopped_node_is_not_in_grace(self):
        self.assertEqual(self.ca('stopped', grace_until=1100, now=1000, wake='auto'), 'STOPPED_WAKEABLE')

    def test_the_label_is_listed(self):
        with open(os.path.join(HERE, 'orchestrator', 'watchdog.py'), encoding='utf-8') as f:
            self.assertIn('RUNNING_GRACE', f.read().split("'availability':")[-1])


class StatusTable(unittest.TestCase):
    def row(self, **kw):
        r = {'cluster': 'n1', 'node': 'n1', 'provider': 'aws', 'state': 'running', 'availability': 'RUNNING_GRACE',
             'workers': 8, 'cpu_pct': 0.0, 'hourly_usd': 0.4, 'budget_usd': 50.0, 'spent_usd': 1.0, 'wake': 'auto',
             'job': None, 'disk_free_gb': 40, 'disk_total_gb': 47, 'source': 'status_fleet', 'grace_until': 1030}
        r.update(kw)
        return r

    def test_the_countdown_is_counted_from_now(self):
        self.assertEqual(wake.grace_label(self.row(), now=1000), 'GRACE 0:30 left')
        self.assertEqual(wake.grace_label(self.row(grace_until=1000 + 75), now=1000), 'GRACE 1:15 left')

    def test_a_feed_older_than_the_grace_period_says_so_instead_of_guessing(self):
        self.assertEqual(wake.grace_label(self.row(), now=1100), 'GRACE over?')
        self.assertIsNone(wake.grace_label(self.row(availability='RUNNING_IDLE'), now=1100))

    def test_a_paused_countdown(self):
        self.assertEqual(wake.grace_label(self.row(grace_until=None, grace_stay=True), now=1000), 'GRACE paused')

    def test_a_node_with_a_job_or_that_is_off_has_no_grace_label(self):
        self.assertIsNone(wake.grace_label(self.row(job='a'), now=1000))
        self.assertIsNone(wake.grace_label(self.row(state='stopped'), now=1000))
        self.assertIsNone(wake.grace_label(self.row(grace_until=None), now=1000))
        self.assertIsNone(wake.grace_label(self.row(grace_until='soon'), now=1000))

    def test_the_fleet_table_prints_it(self):
        real = time.time
        wake.time.time = lambda: 1000
        try:
            out = wake.format_fleet([self.row()])
        finally:
            wake.time.time = real
        self.assertIn('GRACE 0:30 left', out)
        self.assertNotIn('RUNNING_GRACE', out)


if __name__ == '__main__':
    unittest.main()
