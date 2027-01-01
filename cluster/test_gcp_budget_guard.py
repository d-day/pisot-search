#!/usr/bin/env python3
"""Unit tests for cluster/gcp_budget_guard.py rate and cap calculations."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gcp_budget_guard as bg  # noqa: E402


class RateTest(unittest.TestCase):
    def test_known_paid_shape_uses_table_rate(self):
        self.assertEqual(bg.conservative_rate('c4-highcpu-32'), 0.44)

    def test_override_hourly_applies_buffer(self):
        self.assertAlmostEqual(bg.conservative_rate('VM.Standard.E2.1.Micro', 0.10), 0.135)

    def test_free_micro_does_not_fall_back_to_150(self):
        self.assertEqual(bg.conservative_rate('VM.Standard.E2.1.Micro', 0.0), 0.0)
        self.assertEqual(bg.calc_max_minutes('VM.Standard.E2.1.Micro', 2.0, 0.0), (0, 0.0))

    def test_unknown_paid_shape_keeps_conservative_fallback(self):
        self.assertEqual(bg.conservative_rate('unknown-shape', 0.0), 1.50)

    def test_ceiling_still_applies_to_free_shape(self):
        with self.assertRaises(SystemExit):
            bg.calc_max_minutes('VM.Standard.E2.1.Micro', bg.HARD_ACCOUNT_CEILING_USD + 1)

    def test_watch_budget_uses_monotonic_clock_and_retries_failed_poweroff(self):
        """Regression (SM-BUG-33): wall clock jump must not trigger cap; failed poweroff must not exit."""
        from unittest import mock

        class StopTest(Exception):
            pass

        mono_vals = iter([100.0, 160.0, 220.0])  # only 60s elapsed
        wall_vals = iter([1000.0, 1000.0 + 360000.0, 1000.0 + 360000.0])  # huge NTP jump forward
        sleep_calls = {'n': 0}

        def fake_sleep(_s):
            sleep_calls['n'] += 1
            if sleep_calls['n'] >= 2:
                raise StopTest()

        with mock.patch.object(bg.time, 'monotonic', side_effect=lambda: next(mono_vals)), \
                mock.patch.object(bg.time, 'time', side_effect=lambda: next(wall_vals)), \
                mock.patch.object(bg.time, 'sleep', side_effect=fake_sleep), \
                mock.patch.object(bg, '_worker_alive', return_value=True), \
                mock.patch.object(bg, '_ntfy', return_value=True), \
                mock.patch.object(bg.subprocess, 'run') as mock_run:
            with self.assertRaises(StopTest):
                bg.watch_budget('c4-highcpu-32', 10.0, '', idle_kill_min=0)
            mock_run.assert_not_called()

        # Failed sudo poweroff must retry rather than returning 0 silently.
        poweroff_calls = {'n': 0}

        def fake_sub(cmd, **kw):
            if cmd == ['sudo', 'poweroff']:
                poweroff_calls['n'] += 1
                return mock.Mock(returncode=1 if poweroff_calls['n'] == 1 else 0)
            return mock.Mock(returncode=0)

        mono_cap = iter([0.0, 360000.0, 360060.0])
        with mock.patch.object(bg.time, 'monotonic', side_effect=lambda: next(mono_cap)), \
                mock.patch.object(bg.time, 'sleep', lambda _s: None), \
                mock.patch.object(bg, '_worker_alive', return_value=False), \
                mock.patch.object(bg, '_signal_main_workers'), \
                mock.patch.object(bg, '_cloud_stop', lambda: None), \
                mock.patch.object(bg, '_ntfy', return_value=True), \
                mock.patch.object(bg.subprocess, 'run', side_effect=fake_sub):
            bg.watch_budget('c4-highcpu-32', 1.0, '', idle_kill_min=0)
        self.assertEqual(poweroff_calls['n'], 2)

    def watch(self, values_per_minute, budget=10.0, env=None):
        """Run watch_budget for one loop per entry (the live values in force then, None for none).
        Returns (the caps written to the estimate file, the printed text)."""
        import contextlib, io, json, tempfile, time
        from unittest import mock

        class StopTest(Exception):
            pass

        with tempfile.TemporaryDirectory() as d:
            live = os.path.join(d, bg.live_settings.NAME)

            def put(value):
                if value is not None:
                    with open(live, 'w') as f:
                        json.dump(bg.live_settings.state({'PISOT_BUDGET_USD': value}, {'PISOT_BUDGET_USD': 'node'},
                                                         {}, {}, now=time.time()), f)
            todo, caps = list(values_per_minute), []

            def fake_sleep(_s):
                if not todo:
                    raise StopTest()
                put(todo.pop(0))

            out = io.StringIO()
            with mock.patch.dict(os.environ, dict({'PISOT_DATA': d}, **(env or {}))), \
                    mock.patch.object(bg.time, 'sleep', side_effect=fake_sleep), \
                    mock.patch.object(bg, '_write_json', lambda p, o: caps.append(o['budget_usd']) if p == 'est' else None), \
                    mock.patch.object(bg, '_worker_alive', return_value=True), \
                    mock.patch.object(bg, '_ntfy', return_value=True), \
                    contextlib.redirect_stdout(out), self.assertRaises(StopTest):
                if env is None:
                    os.environ.pop('PISOT_TEST_OVERLAY', None)
                    os.environ.pop('PISOT_LIVE_SETTINGS', None)
                bg.watch_budget('c4-highcpu-32', budget, '', idle_kill_min=0, est_file='est')
            return caps, out.getvalue()

    def test_a_live_budget_reaches_a_running_guard_and_is_logged_once(self):
        caps, out = self.watch([None, 90, 90])
        self.assertEqual(caps, [10.0, 10.0, 90.0, 90.0])
        self.assertEqual(out.count('budget cap changed'), 1)
        self.assertIn('budget cap changed: $10.00 -> $90.00 (live setting (node))', out)

    def test_no_live_budget_changes_nothing(self):
        self.assertEqual(self.watch([None, None], budget=33.75), ([33.75] * 3, ''))

    def test_a_value_over_the_ceiling_or_an_opted_out_node_keeps_its_own(self):
        self.assertEqual(self.watch([999]), ([10.0, 10.0], ''))
        self.assertEqual(self.watch([90], env={'PISOT_LIVE_SETTINGS': '0'}), ([10.0, 10.0], ''))
        self.assertEqual(self.watch([90], env={'PISOT_TEST_OVERLAY': '1'}), ([10.0, 10.0], ''))


if __name__ == '__main__':
    unittest.main()
