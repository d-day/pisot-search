"""Tests for analysis/job_start_latency.py: how a job's wait is classed."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import job_start_latency as m  # noqa: E402


def data(specs, where, ledger):
    return {'specs': {j: {'id': j, 'created_ts': c, 'started_ts': s} for j, (c, s) in specs.items()},
            'where': [{'job': j, 'node': n, 'first_ts': f} for j, n, f in where],
            'ledger': [{'ts': t, 'secs': s, 'node': n, 'kind': k, 'id': i} for n, t, s, k, i in ledger]}


class Classify(unittest.TestCase):
    def one(self, ledger, first=1013, created=1000):
        rows = m.classify(data({'job': (created, created)}, [('job', 'n1', first)], ledger))
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_node_in_grace_is_already_on(self):
        r = self.one([('n1', 900, 60, 'grace', 'out-of-work'), ('n1', 960, 60, 'grace', 'out-of-work'),
                      ('n1', 1020, 60, 'test', 'job')])
        self.assertEqual((r['cls'], r['wait']), ('already on', 13))

    def test_no_record_is_powered_off(self):
        r = self.one([('n1', 5000, 60, 'test', 'other')], first=1100)
        self.assertEqual(r['cls'], 'powered off')

    def test_boot_at_creation_is_powered_off(self):
        r = self.one([('n1', 995, 20, 'boot', ''), ('n1', 1015, 60, 'test', 'job')], first=1030)
        self.assertEqual(r['cls'], 'powered off')

    def test_over_60s_on_another_job_is_behind(self):
        r = self.one([('n1', 900, 400, 'test', 'earlier'), ('n1', 1300, 60, 'test', 'job')], first=1300)
        self.assertEqual((r['cls'], r['wait']), ('behind another job', 300))

    def test_up_to_60s_on_another_job_is_not_behind(self):
        r = self.one([('n1', 1000, 60, 'test', 'earlier'), ('n1', 1060, 60, 'test', 'job')], first=1060)
        self.assertEqual(r['cls'], 'already on')

    def test_restarted_job_is_left_out(self):
        rows = m.classify(data({'job': (1000, 2000)}, [('job', 'n1', 2010)], [('n1', 900, 60, 'grace', 'x')]))
        self.assertEqual(rows, [])

    def test_node_without_ledger_is_left_out(self):
        rows = m.classify(data({'job': (1000, 1000)}, [('job', 'n1', 1010)], [('n2', 900, 60, 'grace', 'x')]))
        self.assertEqual(rows, [])

    def test_earliest_node_counts(self):
        d = data({'job': (1000, 1000)}, [('job', 'n2', 1500), ('job', 'n1', 1010)],
                 [('n1', 900, 200, 'grace', 'x'), ('n2', 900, 200, 'grace', 'x')])
        self.assertEqual(m.classify(d)[0]['node'], 'n1')


class Era(unittest.TestCase):
    LEDGER = [('n1', 100, 400, 'grace', 'out-of-work'), ('n1', 500, 60, 'test', 'job')]

    def era(self, created, with_note):
        d = data({'job': (created, created)}, [('job', 'n1', created + 10)] if with_note else [], self.LEDGER)
        if not with_note:
            d['ledger'] = [r for r in d['ledger'] if r['kind'] != 'test'] + [
                {'ts': created + 10, 'secs': 60, 'node': 'n1', 'kind': 'test', 'id': 'job'}]
        return m.classify(d)[0]

    def test_job_with_a_note_is_the_new_system(self):
        r = self.era(m.POLL_CHANGE_TS + 5 * 86400, True)
        self.assertEqual((r['src'], r['era']), ('note', 'new'))

    def test_ledger_dated_job_before_the_change_is_old(self):
        r = self.era(m.POLL_CHANGE_TS - 86400, False)
        self.assertEqual((r['src'], r['era']), ('ledger', 'old'))

    def test_ledger_dated_job_after_the_change_is_left_in_between(self):
        self.assertEqual(self.era(m.POLL_CHANGE_TS + 3600, False)['era'], 'transition')


class Report(unittest.TestCase):
    def test_stats_and_chart(self):
        rows = [{'id': str(i), 'node': 'n', 'wait': 10 + i, 'cls': 'already on', 'created': 0} for i in range(10)]
        table = m.stats(rows)
        self.assertEqual((table['already on']['n'], table['already on']['p50']), (10, 14))
        self.assertIn('<polyline', m.svg(rows, table))

    def test_fmt(self):
        self.assertEqual((m.fmt(13), m.fmt(300), m.fmt(7200 * 2)), ('13 s', '5.0 min', '4.0 h'))


if __name__ == '__main__':
    unittest.main()
