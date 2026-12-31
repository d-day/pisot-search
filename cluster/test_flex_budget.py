"""Tests for cluster/flex_budget.py: the flex limits at their edges, unreadable spend, the start lock. No cloud, no S3."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import flex_budget as FB  # noqa: E402

S = FB.settings({})
NOON = 1798804800            # 2027-01-01 12:00:00 UTC: 12 hours left in the UTC day
MIDNIGHT = 1798761600        # 2027-01-01 00:00:00 UTC


def state(today=0.0, total=0.0, up=(), error=None):
    return {'spent_today': today, 'spent_total': total, 'error': error, 'up': list(up)}


def new(vcpus=(32,), exposure=1.0):
    return {'name': 'n', 'vcpus': list(vcpus), 'exposure': exposure}


def up(n, vcpus=32, exposure=1.0):
    return [{'name': f'u{i}', 'vcpus': vcpus, 'exposure': exposure} for i in range(n)]


class Settings(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual((S['day_usd'], S['total_usd'], S['max_nodes'], S['max_big'], S['big_vcpus']),
                         (80.0, 250.0, 6, 2, 64))

    def test_a_broken_or_negative_value_never_raises_a_limit(self):
        for bad in ('', 'abc', '-5', 'nan', 'inf', None):
            self.assertEqual(FB.settings({FB.ENV_DAY: bad})['day_usd'], 80.0, bad)
        self.assertEqual(FB.settings({FB.ENV_DAY: '0'})['day_usd'], 0.0)        # zero means none may start
        self.assertEqual(FB.settings({FB.ENV_NODES: '3.9'})['max_nodes'], 3)

    def test_the_automatic_launch_is_off_unless_it_says_so(self):
        self.assertFalse(FB.auto_start_on({}))
        for off in ('', '0', 'no', 'off', 'maybe'):
            self.assertFalse(FB.auto_start_on({FB.ENV_AUTO: off}), off)
        for on in ('1', 'on', 'YES', 'true'):
            self.assertTrue(FB.auto_start_on({FB.ENV_AUTO: on}), on)


class Exposure(unittest.TestCase):
    def test_the_day_is_utc(self):
        self.assertAlmostEqual(FB.hours_left_today(NOON), 12.0)
        self.assertAlmostEqual(FB.hours_left_today(MIDNIGHT), 24.0)
        self.assertEqual(FB.utc_day(MIDNIGHT + 86399), '2027-01-01')
        self.assertEqual(FB.utc_day(MIDNIGHT + 86400), '2027-01-02')

    def test_exposure_is_the_rest_of_the_day_at_the_highest_price_but_never_more_than_the_cap_room(self):
        self.assertAlmostEqual(FB.exposure_usd(0.70, 100.0, NOON), 8.4)
        self.assertAlmostEqual(FB.exposure_usd(0.70, 3.0, NOON), 3.0)
        self.assertEqual(FB.exposure_usd(0.70, 0.0, NOON), 0.0)
        self.assertEqual(FB.exposure_usd(0.0, 50.0, NOON), 0.0)


class Limits(unittest.TestCase):
    def test_the_sixth_node_may_start_and_the_seventh_may_not(self):
        self.assertTrue(FB.check_start(state(up=up(5)), new(), S)[0])
        ok, why, _ = FB.check_start(state(up=up(6)), new(), S)
        self.assertFalse(ok)
        self.assertIn('at most 6', why)

    def test_two_nodes_at_64_vcpu_then_the_third_is_narrowed_to_32(self):
        ok, why, sizes = FB.check_start(state(up=up(2, vcpus=64)), new(vcpus=(64, 32)), S)
        self.assertEqual((ok, sizes), (True, [32]))
        self.assertTrue(FB.check_start(state(up=up(1, vcpus=64)), new(vcpus=(64, 32)), S)[2] == [64, 32])

    def test_a_third_big_node_with_no_small_size_is_refused(self):
        ok, why, sizes = FB.check_start(state(up=up(2, vcpus=64)), new(vcpus=(64,)), S)
        self.assertEqual((ok, sizes), (False, []))
        self.assertIn('no smaller size', why)

    def test_a_node_of_unknown_size_counts_as_big(self):
        ok, _, sizes = FB.check_start(state(up=up(2, vcpus=None)), new(vcpus=(64, 32)), S)
        self.assertEqual((ok, sizes), (True, [32]))
        self.assertFalse(FB.check_start(state(up=up(1, vcpus=None) + up(1, vcpus=64)), new(vcpus=(64,)), S)[0])

    def test_the_day_limit_at_its_edge(self):
        # 78 spent + 1 already-running exposure + 1 for this start = 80: allowed; one cent more is not
        self.assertTrue(FB.check_start(state(today=78.0, up=up(1, exposure=1.0)), new(exposure=1.0), S)[0])
        ok, why, _ = FB.check_start(state(today=78.01, up=up(1, exposure=1.0)), new(exposure=1.0), S)
        self.assertFalse(ok)
        self.assertIn('day limit', why)

    def test_the_total_limit_at_its_edge(self):
        self.assertTrue(FB.check_start(state(today=0, total=248.0, up=up(1, exposure=1.0)), new(exposure=1.0), S)[0])
        ok, why, _ = FB.check_start(state(today=0, total=248.01, up=up(1, exposure=1.0)), new(exposure=1.0), S)
        self.assertFalse(ok)
        self.assertIn('total limit', why)

    def test_unreadable_spend_refuses(self):
        ok, why, _ = FB.check_start(state(error='the cost ledger cannot be read'), new(), S)
        self.assertFalse(ok)
        self.assertIn('cannot be read', why)

    def test_a_limit_of_zero_allows_no_start(self):
        self.assertFalse(FB.check_start(state(), new(exposure=0.0), FB.settings({FB.ENV_NODES: '0'}))[0])
        self.assertFalse(FB.check_start(state(), new(exposure=0.01), FB.settings({FB.ENV_DAY: '0'}))[0])


class Spend(unittest.TestCase):
    def c(self, how, feed=None, name='f'):
        return {'name': name, 'node': name, 'feed_read': how, 'feed': feed}

    def test_total_sums_the_feeds_and_a_missing_feed_is_zero(self):
        got = FB.spent_total([self.c('ok', {'cum_usd': 3.5}), self.c('ok', {'est_usd': 1.0}, 'g'), self.c('missing', None, 'h')])
        self.assertEqual(got, 4.5)

    def test_a_feed_that_could_not_be_read_is_not_zero(self):
        for bad in (self.c('error'), self.c('ok', None), self.c('ok', {'cum_usd': 'x'}), self.c('ok', {'cum_usd': -1})):
            with self.assertRaises(FB.Unreadable):
                FB.spent_total([bad])

    def test_without_a_ledger_today_is_the_total(self):
        f = FB.facts([self.c('ok', {'cum_usd': 5.0})], NOON, environ={})
        self.assertEqual((f['spent_total'], f['spent_today'], f['error']), (5.0, 5.0, None))
        self.assertIn('no cost ledger', f['how'])

    def test_with_a_ledger_today_is_what_it_says_and_a_failed_read_refuses(self):
        env = {'PISOT_COST_LEDGER': 's3://b/cost'}
        f = FB.facts([self.c('ok', {'cum_usd': 5.0})], NOON, environ=env, ledger_reader=lambda u, n, t: 1.25)
        self.assertEqual((f['spent_today'], f['spent_total']), (1.25, 5.0))

        def broken(*a):
            raise FB.Unreadable('the cost ledger cannot be read (boom)')
        f = FB.facts([self.c('ok', {'cum_usd': 5.0})], NOON, environ=env, ledger_reader=broken)
        self.assertIsNone(f['spent_today'])
        self.assertIn('ledger', f['error'])

    def test_an_unreadable_feed_makes_facts_an_error_not_a_zero(self):
        f = FB.facts([self.c('error')], NOON, environ={})
        self.assertIsNone(f['spent_total'])
        self.assertIn('cannot be read', f['error'])


class Lock(unittest.TestCase):
    def test_a_second_start_waits_and_then_gives_up(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'flex.lock')
            with FB.start_lock(path):
                ticks = iter(range(100))
                with self.assertRaises(TimeoutError):
                    with FB.start_lock(path, wait=3, sleep=lambda s: None, clock=lambda: next(ticks)):
                        self.fail('two starts held the lock at once')
            with FB.start_lock(path, wait=0):       # released: free again
                pass


if __name__ == '__main__':
    unittest.main()
