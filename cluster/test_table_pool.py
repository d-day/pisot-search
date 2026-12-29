"""The two-table pool rule (cluster/table_pool.py): labels, holds and `choose_table`."""
import itertools
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import table_pool as tp  # noqa: E402

A, B = 'pisot-pieces', 'pisot-pieces-2'


def tab(units=25, dec=0, last=0):
    return {'units': units, 'decreases_today': dec, 'last_decrease': last}


def job(proof=False, expedite=False, pin=None):
    return {'proof': proof, 'expedite': expedite, 'pin': pin}


class Labels(unittest.TestCase):
    def test_hot_and_the_other_is_warm(self):
        self.assertEqual(tp.labels({A: tab(300), B: tab()}), {A: 'hot', B: 'warm'})

    def test_two_hot(self):
        self.assertEqual(tp.labels({A: tab(300), B: tab(50)}), {A: 'hot', B: 'hot'})

    def test_both_at_minimum_the_most_recently_lowered_is_cold(self):
        got = tp.labels({A: tab(dec=1, last=200), B: tab(dec=1, last=100)})
        self.assertEqual(got, {A: 'cold', B: 'warm'})

    def test_fewer_lowerings_today_is_warmer_than_a_later_lowering(self):
        got = tp.labels({A: tab(dec=5, last=100), B: tab(dec=0, last=0)})
        self.assertEqual(got, {A: 'cold', B: 'warm'})

    def test_one_table_is_warm_when_at_minimum(self):
        self.assertEqual(tp.labels({A: tab()}), {A: 'warm'})


class Known(unittest.TestCase):
    def test_default_and_setting(self):
        self.assertEqual(tp.known_tables({}), [(A, 'us-east-1'), (B, 'us-east-2')])
        self.assertEqual(tp.known_tables({'PISOT_POOL_TABLES': 'x:r1, y:r2'}), [('x', 'r1'), ('y', 'r2')])
        self.assertEqual(tp.region_of(B), 'us-east-2')
        self.assertIsNone(tp.region_of('other'))

    def test_a_bad_setting_is_an_error(self):
        for bad in ('x', 'x:', ':r'):
            with self.assertRaises(ValueError, msg=bad):
                tp.known_tables({'PISOT_POOL_TABLES': bad})


class Holds(unittest.TestCase):
    NOW = 10_000

    def holds(self, pool, jobs):
        return tp.live_holds(pool, jobs, self.NOW)

    def test_empty_slot_is_free(self):
        self.assertEqual(self.holds({A: None}, {}), {A: None})

    def test_running_job_holds_however_old(self):
        pool = {A: {'job': 'j', 'node': 'n', 'at': 0}}
        self.assertEqual(self.holds(pool, {'j': {'on': True, 'running': True}}), {A: 'test'})
        self.assertEqual(self.holds(pool, {'j': {'on': True, 'running': True, 'proof': True}}), {A: 'proof'})

    def test_a_fresh_hold_counts_before_a_node_reports(self):
        pool = {A: {'job': 'j', 'node': 'n', 'at': self.NOW - 60}}
        self.assertEqual(self.holds(pool, {'j': {'on': True, 'running': False}}), {A: 'test'})

    def test_an_old_hold_with_nothing_running_lapses(self):
        pool = {A: {'job': 'j', 'node': 'n', 'at': self.NOW - tp.HOLD_GRACE_SEC - 1}}
        self.assertEqual(self.holds(pool, {'j': {'on': True, 'running': False}}), {A: None})

    def test_a_job_that_is_off_or_gone_never_holds(self):
        pool = {A: {'job': 'j', 'node': 'n', 'at': self.NOW}}
        self.assertEqual(self.holds(pool, {'j': {'on': False, 'running': True}}), {A: None})
        self.assertEqual(self.holds(pool, {}), {A: None})


class Rule(unittest.TestCase):
    def pick(self, j, hot=(), held=None, tables=None):
        t = tables or {A: tab(300 if A in hot else 25), B: tab(300 if B in hot else 25)}
        return tp.choose_table(j, t, {A: None, B: None, **(held or {})})[0]

    def test_nothing_in_use_takes_the_warm_table(self):
        self.assertEqual(self.pick(job(), tables={A: tab(dec=5, last=9), B: tab()}), B)

    def test_a_job_reuses_the_hot_table_instead_of_heating_the_other(self):
        self.assertEqual(self.pick(job(), hot=[A]), A)
        self.assertEqual(self.pick(job(), hot=[B]), B)

    def test_a_job_waits_when_the_hot_table_is_held_by_a_test(self):
        self.assertIsNone(self.pick(job(), hot=[A], held={A: 'test'}))

    def test_an_expedited_job_heats_the_other_table_then(self):
        self.assertEqual(self.pick(job(expedite=True), hot=[A], held={A: 'test'}), B)

    def test_both_hot_and_held_even_an_expedited_job_waits(self):
        self.assertIsNone(self.pick(job(expedite=True), hot=[A, B], held={A: 'test', B: 'test'}))

    def test_a_proof_run_keeps_its_table_and_tests_use_the_other(self):
        self.assertEqual(self.pick(job(), hot=[A], held={A: 'proof'}), B)
        self.assertIsNone(self.pick(job(), held={A: 'proof', B: 'proof'}))

    def test_a_second_proof_run_waits(self):
        self.assertIsNone(self.pick(job(proof=True), held={A: 'proof'}))

    def test_a_pinned_job_takes_its_own_table_or_waits(self):
        self.assertEqual(self.pick(job(pin=B), hot=[A]), B)
        self.assertIsNone(self.pick(job(pin=B), held={B: 'test'}))

    def test_the_reason_says_why_it_waits(self):
        t = {A: tab(300), B: tab(300)}
        _, why = tp.choose_table(job(), t, {A: 'test', B: 'proof'})
        self.assertIn('waits', why)

    def test_every_input_obeys_the_rules(self):
        """The same exhaustive check as the model that was run before this was written."""
        n = 0
        for heat in itertools.product((False, True), repeat=2):
            for held_in in itertools.product((None, 'test', 'proof'), repeat=2):
                for dec in ((0, 1), (1, 0)):
                    tables = {A: tab(300 if heat[0] else 25, dec[0]), B: tab(300 if heat[1] else 25, dec[1])}
                    held = {A: held_in[0], B: held_in[1]}
                    for proof, exp, pin in itertools.product((False, True), (False, True), (None, A, B)):
                        n += 1
                        got = tp.choose_table(job(proof, exp, pin), tables, held)[0]
                        self.check(got, job(proof, exp, pin), tables, held)
        self.assertEqual(n, 864)

    def check(self, got, j, tables, held):
        if got is not None:
            self.assertIsNone(held[got], 'a held table was chosen')
        if j['pin']:
            self.assertIn(got, (j['pin'], None))
            self.assertEqual(got is None, held[j['pin']] is not None)
            return
        if j['proof'] and 'proof' in held.values():
            self.assertIsNone(got)
            return
        usable = [n for n in (A, B) if held[n] != 'proof']
        hot_free = [n for n in usable if tp.is_hot(tables[n]) and held[n] is None]
        in_use = [n for n in usable if held[n] == 'test']
        if hot_free:
            self.assertIn(got, hot_free)
        elif not usable:
            self.assertIsNone(got)
        elif not in_use:
            self.assertEqual(got, min(usable, key=lambda n: tp._key(n, tables[n])))
        else:
            self.assertEqual(got is not None, j['expedite'] and len(usable) == 2 and len(in_use) == 1)
        if not any(held.values()):
            self.assertIsNotNone(got, 'nothing is held: never wait')


if __name__ == '__main__':
    unittest.main()
