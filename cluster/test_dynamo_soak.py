"""Tests for cluster/dynamo_soak.py on an in-memory table that charges write units
(1 per KB, rounded up) and answers throttling when its bank is empty.  No network,
no botocore.  The stages run in real time, so each lasts a fraction of a second.

Run:  python3 -m unittest cluster.test_dynamo_soak -v
"""
import io
import json
import math
import os
import signal
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dynamo_soak as ds  # noqa: E402
from test_piece_store_dynamo import FakeDynamo, store  # noqa: E402


class UnitTable(FakeDynamo):
    """A table with `rate` write units per second and a bank of `burst` units;
    a write of N KB costs N units.  Throttles when the bank cannot pay."""
    def __init__(self, rate, burst, **kw):
        super().__init__(**kw)
        self.rate, self.burst = float(rate), float(burst)
        self.tokens, self.t = float(burst), time.monotonic()
        self.cap_lock = threading.Lock()
        self.charged = 0

    def put_item(self, TableName, Item, ConditionExpression=None, **kw):
        size = (len(Item['pk']['S']) + len(Item['sk']['S']) + len('pk') + len('sk')
                + len('b') + len(Item['b']['B']))
        units = max(1, math.ceil(size / 1024))
        with self.cap_lock:
            now = time.monotonic()
            self.tokens = min(self.burst, self.tokens + (now - self.t) * self.rate)
            self.t = now
            ok = self.tokens >= units
            if ok:
                self.tokens -= units
                self.charged += units
        if not ok:
            self.put_script.append('throttle')
        return super().put_item(TableName, Item, ConditionExpression, **kw)


def plan_run(fake, plan, **kw):
    st, _ = store(fake, namespace='soak/r1')
    args = dict(item_kb=2, workers=4, max_units=10 ** 9, max_seconds=30, window=0.2)
    args.update(kw)
    rows = []
    res = ds.run_plan(st, 'r1', ds.parse_plan(plan), args['item_kb'], args['workers'],
                      args['max_units'], args['max_seconds'], args['window'], progress=rows.append)
    return res, rows, st


class Plan(unittest.TestCase):
    def test_good_plans(self):
        self.assertEqual(ds.parse_plan('burst:96,rate:25:120,rate:40.5:600'),
                         [('burst', 96), ('rate', 25.0, 120.0), ('rate', 40.5, 600.0)])
        self.assertEqual(ds.parse_plan(ds.DEFAULT_PLAN)[0], ('burst', 96))

    def test_bad_plans(self):
        for bad in ('', 'burst', 'burst:x', 'rate:25', 'rate:0:10', 'rate:5:-1', 'burst:0', 'fast:3', 'rate:1:2:3'):
            with self.subTest(bad), self.assertRaises(ValueError):
                ds.parse_plan(bad)

    def test_body_makes_the_item_cost_exactly_item_kb_units(self):
        st, _ = store(namespace='soak/r1')
        for kb in (1, 2, 20, 99, 300):
            for i in (0, 7, 123456):
                body = ds.make_body(st, 'r1', i, kb)
                self.assertEqual(ds.units_of(st, 'r1', i, body), kb, (kb, i))
        with self.assertRaises(ValueError):
            ds.make_body(st, 'r1', 0, 0)


class Burst(unittest.TestCase):
    def test_burst_writes_every_item_once_and_charges_units(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        res, rows, st = plan_run(fake, 'burst:24', item_kb=3)
        s = res['stages'][0]
        self.assertTrue(res['ok'], res)
        self.assertEqual((s['items'], s['units'], s['not_written'], s['throttled']), (24, 72, 0, 0))
        self.assertEqual(len(fake.items), 24)
        self.assertEqual(len(set(fake.puts)), 24)
        self.assertEqual(fake.charged, 72)

    def test_burst_retries_a_throttled_write_and_still_lands_it(self):
        fake = UnitTable(rate=2000, burst=10)              # the bank pays 5 items of 2 KB, then refills fast
        res, _, _ = plan_run(fake, 'burst:20', item_kb=2)
        s = res['stages'][0]
        self.assertEqual((len(fake.items), s['not_written']), (20, 0))
        self.assertGreater(s['throttled'], 0)
        self.assertGreater(res['pushback'], 0)


class Rate(unittest.TestCase):
    def test_below_the_limit_nothing_is_throttled_and_the_target_is_met(self):
        fake = UnitTable(rate=400, burst=400)
        res, rows, _ = plan_run(fake, 'rate:100:1.5', item_kb=2, window=0.4)
        s = res['stages'][0]
        self.assertTrue(res['ok'])
        self.assertIsNone(res['stopped'])
        self.assertEqual((s['throttled'], s['pushback']), (0, 0))
        self.assertTrue(80 <= s['units_per_s'] <= 120, s)          # paced to about the target
        self.assertEqual(sum(r['units'] for r in rows), s['units'])  # no window lost, the last short one included
        self.assertEqual(res['total_units'], fake.charged)           # and every unit the table charged is counted

    def test_above_the_limit_the_run_stops_early_with_a_reason_and_skips_later_stages(self):
        fake = UnitTable(rate=40, burst=40)
        res, rows, _ = plan_run(fake, 'rate:400:20,rate:50:5', item_kb=2, max_seconds=60)
        self.assertTrue(res['ok'])
        self.assertIn('kept pushing back at 400', res['stopped'])
        self.assertEqual(len(res['stages']), 1)                      # the second stage never started
        self.assertLess(res['stages'][0]['seconds_run'], 5)          # asked for 20 s
        self.assertGreater(res['stages'][0]['throttled'], 0)
        self.assertTrue(any(r.get('bad') for r in rows))

    def test_one_bad_window_does_not_stop_the_run_two_in_a_row_do(self):
        bad, good = {'bad': True}, {'bad': False}
        n = 0
        for row in (bad, good, bad, good, bad):                      # never two in a row
            n = ds.next_bad_run(n, row)
            self.assertFalse(ds.stop_now(n))
        n = ds.next_bad_run(ds.next_bad_run(0, bad), bad)
        self.assertTrue(ds.stop_now(n))

    def test_a_window_is_bad_only_when_the_table_pushed_back_and_the_target_was_missed(self):
        def window(units, throttled):
            w = ds.Window(0.0)
            w.units, w.ok, w.throttled = units, 1, throttled
            return w
        # target 100 units/s over 10 s = 1000 units; half of it is 500
        self.assertTrue(ds.close_window(window(100, 5), 10.0, 100, 0)['bad'])       # pushed back, far below target
        self.assertTrue(ds.close_window(window(100, 0), 10.0, 100, 7)['bad'])       # hidden retries only
        self.assertFalse(ds.close_window(window(900, 5), 10.0, 100, 0)['bad'])      # pushed back but target nearly met
        self.assertFalse(ds.close_window(window(100, 0), 10.0, 100, 0)['bad'])      # slow but the table said nothing
        self.assertFalse(ds.close_window(window(500, 5), 10.0, 100, 0)['bad'])      # exactly half: not under half

    def test_hidden_retries_count_as_pushback(self):
        """botocore retries throttling inside the call; only pushback() shows it."""
        class Slow:
            counters = {}
            n = 0
            def __init__(self): self.lock = threading.Lock()
            def _key(self, name): return ('pieces/soak', 'out/x')
            def put_if_absent(self, name, body):
                time.sleep(0.05)
                with self.lock:
                    Slow.n += 1
                return 'written'
            def pushback(self): return Slow.n
        res = ds.run_plan(Slow(), 'r1', [('rate', 2000.0, 5.0)], 2, 1, 10 ** 9, 30, 0.2)
        self.assertIn('kept pushing back', res['stopped'] or '')

    def test_writes_are_never_repeated_across_threads(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        plan_run(fake, 'rate:300:1', item_kb=1, workers=8)
        self.assertEqual(len(fake.puts), len(set(fake.puts)))


class Limits(unittest.TestCase):
    def test_max_units_ends_the_run_between_stages(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        res, _, _ = plan_run(fake, 'burst:10,burst:10,burst:10', item_kb=2, max_units=25)
        self.assertEqual(len(res['stages']), 2)                      # 20 units, then 40 >= 25: stop
        self.assertIn('--max-units', res['stopped'])

    def test_max_seconds_ends_the_run(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        res, _, _ = plan_run(fake, 'rate:100:5,rate:100:5', item_kb=2, max_seconds=0.6)
        self.assertLess(res['total_seconds'], 3)
        self.assertEqual(len(res['stages']), 1)
        self.assertIn('--max-seconds', res['stopped'])

    def test_a_refused_write_ends_the_stage_and_marks_the_result_not_ok(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        fake.put_script = ['denied'] * 50
        res, _, _ = plan_run(fake, 'rate:100:3,rate:100:3', item_kb=2)
        self.assertFalse(res['ok'])
        self.assertIn('failed for good', res['stopped'])
        self.assertEqual(len(res['stages']), 1)

    def test_writes_made_before_a_hard_failure_are_still_counted(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        fake.put_script = [None, None, None] + ['denied'] * 50      # three writes land, then the table refuses
        res, rows, _ = plan_run(fake, 'rate:100:3', item_kb=2, workers=1)
        self.assertFalse(res['ok'])
        self.assertEqual(len(fake.items), 3)                         # three items of 2 KB landed
        self.assertEqual(res['total_units'], 6)                      # the last, shorter window is not lost
        self.assertEqual(sum(r['units'] for r in rows), 6)

    def test_max_units_is_kept_inside_a_burst_stage_and_a_rate_stage(self):
        for plan in ('burst:200', 'rate:5000:5'):
            fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
            res, rows, _ = plan_run(fake, plan, item_kb=2, max_units=50, workers=8)
            self.assertLessEqual(fake.charged, 50, plan)              # never past the limit, not even by a stage
            self.assertLessEqual(res['total_units'], 50, plan)
            self.assertGreaterEqual(res['total_units'], 46, plan)     # and it did use what it was allowed
            self.assertIn('--max-units', res['stopped'], plan)
        self.assertGreater(res['total_units'], 0)

    def test_a_burst_that_is_held_up_for_good_ends_at_the_time_limit(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        fake.put_script = ['throttle'] * 100000                       # the table never lets one through
        t0 = time.monotonic()
        res, _, _ = plan_run(fake, 'burst:40', item_kb=2, max_seconds=0.6, workers=4)
        self.assertLess(time.monotonic() - t0, 6)                     # not 50 retries of up to 2 s each
        self.assertIn('--max-seconds', res['stopped'])
        s = res['stages'][0]
        self.assertGreater(s['skipped_by_limit'], 0)
        self.assertEqual(s['not_written'], 0)                         # items cut by the limit are not "failed"
        self.assertTrue(res['ok'])

    def test_writes_with_a_lost_reply_count_as_spent_and_are_reported(self):
        for plan in ('burst:200', 'rate:5000:3'):
            fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
            fake.put_script = ['lost'] * 100000                      # every write lands, every reply is lost
            res, _, _ = plan_run(fake, plan, item_kb=2, max_units=50, workers=4)
            self.assertLessEqual(fake.charged, 50, plan)             # the limit holds although every reply is lost
            self.assertGreater(fake.charged, 0, plan)
            self.assertEqual(res['uncertain_units'], fake.charged, plan)   # and the result says what may have landed
            self.assertEqual(res['total_units_at_most'], fake.charged, plan)
            self.assertFalse(res['ok'], plan)                        # not a clean run

    def test_a_write_that_landed_but_was_reported_throttled_still_counts(self):
        """The client resends; the first send lands, its reply is lost, the resends are
        throttled, and the store says 'conflict' for a write that is in the table."""
        class LandsThenConflict:
            counters = {}

            def __init__(self):
                self.lock, self.charged, self.n = threading.Lock(), 0, 0

            def _key(self, name):
                return ('pieces/soak', 'out/x')

            def put_if_absent(self, name, body):
                with self.lock:
                    self.n += 1
                    self.charged += 2                                           # every call costs 2 units, every call lands
                    return 'conflict' if self.n % 3 == 0 else 'written'
        for plan in ('burst:200', 'rate:5000:3'):
            fake = LandsThenConflict()
            res = ds.run_plan(fake, 'r1', ds.parse_plan(plan), 2, 4, 50, 30, 0.2)
            self.assertLessEqual(fake.charged, 50, plan)                  # the cap holds although a third of the replies lie
            self.assertIn('--max-units', res['stopped'], plan)
            self.assertLessEqual(res['budget_used'], 50, plan)
            self.assertGreaterEqual(res['budget_used'], fake.charged, plan)   # the upper bound covers what the table took
            self.assertGreaterEqual(res['budget_used'], res['total_units'], plan)

    def test_a_failing_progress_file_stops_the_writers(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        st, _ = store(fake, namespace='soak/r1')
        calls = []

        def progress(row):
            calls.append(row)
            if len(calls) == 2:
                raise OSError('disk full')
        before = threading.active_count()
        t0 = time.monotonic()
        with self.assertRaises(OSError):
            ds.run_plan(st, 'r1', ds.parse_plan('rate:300:30'), 1, 4, 10 ** 9, 60, 0.2, progress=progress)
        self.assertLess(time.monotonic() - t0, 5)                    # the writers were told to stop, not left for 30 s
        n = len(fake.puts)
        time.sleep(0.5)
        self.assertEqual(len(fake.puts), n)                          # nobody writes on after the crash
        self.assertEqual(threading.active_count(), before)           # and no writer thread is left

    def test_a_stop_does_not_wait_for_a_long_pace(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        st, _ = store(fake, namespace='soak/r1')
        budget = ds.Budget(10 ** 9, 60, time.monotonic)
        threading.Timer(0.4, budget.stop, args=('stop now',)).start()
        t0 = time.monotonic()
        res = ds.run_plan(st, 'r1', ds.parse_plan('rate:1:30'), 5, 4, 10 ** 9, 60, 10.0, budget=budget)
        self.assertLess(time.monotonic() - t0, 4)                    # not 5 s per item, not a 10 s window
        self.assertEqual(res['stopped'], 'stop now')

    def test_a_burst_of_slow_writes_ends_at_the_time_limit(self):
        class Slow(UnitTable):
            def put_item(self, *a, **kw):
                time.sleep(0.05)
                return super().put_item(*a, **kw)
        fake = Slow(rate=10 ** 6, burst=10 ** 6)
        res, _, _ = plan_run(fake, 'burst:200', item_kb=1, max_seconds=0.4, workers=4)
        s = res['stages'][0]
        self.assertLess(len(fake.items), 100)                        # 200 would take 2.5 s
        self.assertGreater(s['skipped_by_limit'], 0)
        self.assertIn('--max-seconds', res['stopped'])

    def test_a_signal_ends_the_run_early_with_a_result(self):
        class Fake(UnitTable):
            n = 0
            def put_item(self, *a, **kw):
                Fake.n += 1
                if Fake.n == 3:
                    signal.getsignal(signal.SIGTERM)(signal.SIGTERM, None)   # what the OS would call
                return super().put_item(*a, **kw)
        with tempfile.TemporaryDirectory() as d:
            before = signal.getsignal(signal.SIGTERM)
            code, out, err, f = Main().run_main(
                [d, '4', '--go', '--plan', 'rate:50:30', '--item-kb', '1', '--window', '0.2'],
                fake=Fake(rate=10 ** 6, burst=10 ** 6))
            self.assertEqual(code, 0, err)
            self.assertIs(signal.getsignal(signal.SIGTERM), before)       # put back
            with open(os.path.join(d, 'soak.json')) as fh:
                res = json.load(fh)
            self.assertIn('SIGTERM', res['stopped'])
            self.assertLess(res['total_seconds'], 10)                     # not the 30 s asked for

    def test_the_signal_handler_takes_no_lock(self):
        budget = ds.Budget(10 ** 9, 60, time.monotonic)
        old = ds.install_signals(budget)
        try:
            handler = signal.getsignal(signal.SIGTERM)
            with budget.halt._cond:                                  # the interrupted thread already holds Event's lock
                th = threading.Thread(target=handler, args=(signal.SIGTERM, None))
                th.start()
                th.join(2)
                self.assertFalse(th.is_alive())                      # a handler that called halt.set() would wait here for ever
            deadline = time.monotonic() + 3
            while not budget.halt.is_set() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(budget.halt.is_set())                    # and the watcher still ends the run
            self.assertIn('SIGTERM', budget.reason)
        finally:
            budget.finished = True
            for sig, prev in old:
                signal.signal(sig, prev)

    def test_budget_never_hands_out_more_than_its_units(self):
        b = ds.Budget(100, 60, time.monotonic)
        got = []

        def grab():
            for _ in range(200):
                if b.reserve(3):
                    got.append(3)
        ts = [threading.Thread(target=grab) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertLessEqual(sum(got), 100)
        self.assertGreaterEqual(sum(got), 99 - 2)                         # 33 writes of 3
        self.assertIn('--max-units', b.reason)
        b2 = ds.Budget(10, 60, time.monotonic)
        self.assertTrue(b2.reserve(10))
        self.assertFalse(b2.reserve(1))                                   # nothing is given back: a throttled try is spent too

    def test_nothing_is_ever_deleted(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        self.assertFalse(hasattr(fake, 'delete_item'))
        plan_run(fake, 'burst:5,rate:50:0.5', item_kb=1)


class Summary(unittest.TestCase):
    def rows(self, spec):
        return [{'t': t, 'secs': 10.0, 'units': u * 10, 'units_per_s': u, 'throttled': th, 'pushback': 0, 'p95': 0.01}
                for t, (u, th) in zip(range(0, 10 * len(spec), 10), spec)]

    def test_tail_is_the_last_120_seconds_not_the_whole_stage(self):
        rows = self.rows([(40, 0)] * 6 + [(25, 3)] * 12)            # 60 s at 40, then 120 s at 25
        self.assertEqual(ds.tail_of(rows), (25.0, 120.0))
        self.assertEqual(ds.tail_of(rows[:3]), (40.0, 30.0))        # a short stage: all of it, and says so

    def test_summary_gives_first_pushback_and_the_bank_estimate(self):
        rows = self.rows([(40, 0)] * 6 + [(25, 3)] * 12)
        out = ds.rate_summary(rows, 40.0)
        self.assertEqual(out['tail_units_per_s'], 25.0)
        self.assertEqual(out['first_pushback_at_s'], 60)
        self.assertEqual(out['bank_estimate_units'], 900.0)         # (40 - 25) * 60 s
        self.assertEqual(len(out['rows']), 18)
        self.assertEqual(set(out['rows'][0]), {'t', 'secs', 'units_per_s', 'throttled', 'pushback', 'p95'})

    def test_no_pushback_means_no_bank_estimate(self):
        out = ds.rate_summary(self.rows([(25, 0)] * 5), 25.0)
        self.assertIsNone(out['first_pushback_at_s'])
        self.assertIsNone(out['bank_estimate_units'])

    def test_the_result_of_a_throttled_run_carries_the_summary(self):
        fake = UnitTable(rate=40, burst=40)
        res, _, _ = plan_run(fake, 'burst:5,rate:400:20', item_kb=2, max_seconds=60)
        burst, rate = res['stages']
        self.assertIn('client_units_per_s', burst)
        self.assertNotIn('units_per_s', burst)                      # not mistaken for the table's capacity
        self.assertIsNotNone(rate['first_pushback_at_s'])
        self.assertTrue(rate['rows'])


class ClockInfo(unittest.TestCase):
    def test_reads_the_first_lines_of_chronyc(self):
        calls = []

        def fake_run(cmd, **kw):
            calls.append(cmd)
            return mock.Mock(stdout='Reference ID : X\nSystem time : 0.000001 seconds fast of NTP time\n' + 'x\n' * 30,
                             stderr='', returncode=0)
        info = ds.clock_info(fake_run)
        self.assertEqual(calls, [['chronyc', 'tracking']])          # read-only: `tracking`, nothing that sets the clock
        self.assertEqual(len(info['chronyc']), 12)
        self.assertIn('System time', info['chronyc'][1])

    def test_a_missing_or_failing_chronyc_is_reported_not_raised(self):
        def missing(cmd, **kw): raise FileNotFoundError()
        def boom(cmd, **kw): raise OSError('no')
        self.assertIsNone(ds.clock_info(missing)['chronyc'])
        self.assertIn('not installed', ds.clock_info(missing)['note'])
        self.assertIn('failed', ds.clock_info(boom)['note'])


class Main(unittest.TestCase):
    def run_main(self, args, fake=None, **env):
        import piece_store_dynamo as pd
        real = pd.DynamoPieceStore
        f = fake or UnitTable(rate=10 ** 6, burst=10 ** 6)

        def make(**kw):
            self.seen_kw = dict(kw)
            for k in ('table', 'region', 'client', 'retries', 'backoff'):
                kw.pop(k, None)
            return real(client=f, backoff=0, **kw)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch('piece_store_dynamo.DynamoPieceStore', side_effect=make), \
                redirect_stdout(out), mock.patch('sys.stderr', err):
            code = ds.main(args)
        return code, out.getvalue(), err.getvalue(), f

    def test_the_soak_makes_one_send_per_attempt(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_main([d, '4', '--go', '--plan', 'burst:2', '--item-kb', '1'])
        self.assertEqual(self.seen_kw['max_attempts'], 1)           # botocore must not resend: a resend may land twice
        self.assertEqual(self.seen_kw['retries'], 1)

    def test_without_go_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as d, mock.patch('dynamo_soak.run_plan', side_effect=AssertionError('wrote')):
            code, out, err, f = self.run_main([d, '4'])
            self.assertEqual(code, 2)
            self.assertIn('--go', out)
            self.assertEqual(f.items, {})
            self.assertEqual(os.listdir(d), [])

    def test_a_run_writes_progress_and_a_whole_result(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err, f = self.run_main(
                [d, '4', '--go', '--plan', 'burst:6,rate:50:0.7', '--item-kb', '2', '--window', '0.2'],
                PISOT_NODE_NAME='n1')
            self.assertEqual(code, 0, err + out)
            self.assertEqual(sorted(os.listdir(d)), ['soak.json', 'soak_progress.jsonl', 'soak_started.json'])
            with open(os.path.join(d, 'soak.json')) as fh:
                res = json.load(fh)
            self.assertEqual((res['node'], res['table'], res['item_kb']), ('n1', 'pisot-pieces', 2))
            self.assertIn('clock', res)
            with open(os.path.join(d, 'soak_progress.jsonl')) as fh:
                rows = [json.loads(x) for x in fh]
            self.assertGreaterEqual(len(rows), 2)
            self.assertTrue(all(k in rows[0] for k in ('units', 'throttled', 'pushback', 'p95')))
            self.assertTrue(all(pk.startswith('soak/') for pk, _ in f.items))

    def test_a_throttled_stop_is_exit_0_so_the_runner_does_not_run_it_again(self):
        with tempfile.TemporaryDirectory() as d:
            code, out, err, f = self.run_main(
                [d, '4', '--go', '--plan', 'rate:400:20', '--item-kb', '2', '--window', '0.2'],
                fake=UnitTable(rate=40, burst=40))
            self.assertEqual(code, 0, err)
            with open(os.path.join(d, 'soak.json')) as fh:
                self.assertIn('pushing back', json.load(fh)['stopped'])

    def test_no_botocore_is_exit_2(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch('piece_store_dynamo.DynamoPieceStore', side_effect=ImportError('no botocore')):
            err = io.StringIO()
            with mock.patch('sys.stderr', err):
                self.assertEqual(ds.main([d, '4', '--go']), 2)
            self.assertIn('botocore', err.getvalue())

    def test_bad_arguments_are_exit_2(self):
        for args in (['--plan', 'rate:1'], ['--item-kb', '0'], ['--item-kb', '301'], ['--threads', '0'],
                     ['--max-units', '0'], ['--max-seconds', '0']):
            with tempfile.TemporaryDirectory() as d, mock.patch('sys.stderr', io.StringIO()):
                self.assertEqual(ds.main([d, '4', '--go'] + args), 2, args)

    def test_resume_with_a_result_does_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'soak.json'), 'w') as fh:
                fh.write('{"keep": 1}')
            code, out, err, f = self.run_main([d, '4', '--go'], PISOT_RESUME='1')
            self.assertEqual(code, 0)
            self.assertEqual(f.items, {})

    def test_a_refused_write_is_still_exit_0_with_ok_false(self):
        fake = UnitTable(rate=10 ** 6, burst=10 ** 6)
        fake.put_script = ['denied'] * 50
        with tempfile.TemporaryDirectory() as d:
            code, out, err, f = self.run_main(
                [d, '4', '--go', '--plan', 'rate:100:2', '--item-kb', '2', '--window', '0.2'], fake=fake)
            self.assertEqual(code, 0, err)                          # exit 1 would make the runner write it all again
            with open(os.path.join(d, 'soak.json')) as fh:
                res = json.load(fh)
            self.assertFalse(res['ok'])
            self.assertIn('failed for good', res['stopped'])

    def test_a_restart_after_writes_does_not_write_again(self):
        with tempfile.TemporaryDirectory() as d:
            code, *_ = self.run_main([d, '4', '--go', '--plan', 'rate:50:0.5', '--item-kb', '1', '--window', '0.2'])
            self.assertEqual(code, 0)
            os.remove(os.path.join(d, 'soak.json'))                 # as if the node died before the result
            with open(os.path.join(d, 'soak_progress.jsonl')) as fh:
                n = len(fh.readlines())
            code, out, err, f = self.run_main([d, '4', '--go', '--plan', 'rate:50:0.5'], PISOT_RESUME='1')
            self.assertEqual(code, 0, err)
            self.assertEqual(f.items, {})                           # nothing written by the restart
            self.assertEqual(f.puts, [])
            with open(os.path.join(d, 'soak.json')) as fh:
                res = json.load(fh)
            self.assertTrue(res['interrupted'] and res['partial'])
            self.assertFalse(res['ok'])
            self.assertEqual(len(res['rows']), n)
            self.assertEqual(res['units_may_be_up_to'], 40000)       # a burst records no row until it ends
            self.assertGreater(res['total_units'], 0)

    def test_a_restart_without_the_resume_flag_is_a_new_run(self):
        with tempfile.TemporaryDirectory() as d:
            self.run_main([d, '4', '--go', '--plan', 'burst:3', '--item-kb', '1'])
            os.remove(os.path.join(d, 'soak.json'))
            code, out, err, f = self.run_main([d, '4', '--go', '--plan', 'burst:3', '--item-kb', '1'])
            self.assertEqual(code, 0)
            self.assertEqual(len(f.items), 3)
            with open(os.path.join(d, 'soak.json')) as fh:
                self.assertNotIn('interrupted', json.load(fh))

    def test_a_new_run_does_not_keep_rows_of_an_old_one(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'soak_progress.jsonl'), 'w') as fh:
                fh.write('{"units": 999, "secs": 1.0, "old": true}\n')
            code, *_ = self.run_main([d, '4', '--go', '--plan', 'burst:3', '--item-kb', '1'])
            self.assertEqual(code, 0)
            with open(os.path.join(d, 'soak_progress.jsonl')) as fh:
                self.assertFalse(any('"old"' in line for line in fh))

    def test_a_crash_inside_the_run_still_writes_a_result_and_exits_0(self):
        def boom(store, run, plan, item_kb, workers, mu, ms, window, progress=None, budget=None):
            progress({'units': 7, 'secs': 1.0, 't': 0})
            budget.reserve(5)                                       # an attempt that was sent before the crash
            raise RuntimeError('kaput')
        with tempfile.TemporaryDirectory() as d, mock.patch('dynamo_soak.run_plan', side_effect=boom):
            code, out, err, f = self.run_main([d, '4', '--go', '--plan', 'burst:3'])
            self.assertEqual(code, 0, err)
            with open(os.path.join(d, 'soak.json')) as fh:
                res = json.load(fh)
            self.assertTrue(res['partial'])
            self.assertIn('kaput', res['error'])
            self.assertEqual(res['total_units'], 7)                 # what the progress file held
            self.assertEqual(res['budget_used'], 5)                 # the upper bound is known in this process, so it is kept
            self.assertFalse(res['ok'])

    def test_the_marker_is_written_before_the_first_write(self):
        seen = []
        with tempfile.TemporaryDirectory() as d:
            class Fake(UnitTable):
                def put_item(self, *a, **kw):
                    seen.append(os.path.exists(os.path.join(d, 'soak_started.json')))
                    return super().put_item(*a, **kw)
            self.run_main([d, '4', '--go', '--plan', 'burst:2', '--item-kb', '1'], fake=Fake(rate=10 ** 6, burst=10 ** 6))
        self.assertTrue(seen and all(seen))

    def test_the_documented_limits_are_the_defaults(self):
        self.assertEqual(ds.DEFAULT_PLAN, 'burst:96,rate:25:120,rate:40:600')
        self.assertEqual((ds.STOP_WINDOWS, ds.STOP_FRACTION), (2, 0.5))


if __name__ == '__main__':
    unittest.main()
