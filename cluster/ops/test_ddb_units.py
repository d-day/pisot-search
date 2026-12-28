"""Tests for cluster/ops/ddb_units.py and job.py's --ddb-units hook. Fakes only: no AWS, no S3, no machine."""
import argparse
import datetime
import io
import os
import sys
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'orchestrator'))
os.environ['PISOT_NO_BEHIND_CHECK'] = '1'
os.environ['OPS_NOTIFY'] = '0'
import ddb_units as du  # noqa: E402
import job as cli  # noqa: E402

CORES = {'big': 32, 'mid': 10, 'small': 8, 'tiny': 6}


class FakeDdb:
    def __init__(self, units=25, status='ACTIVE', billing=None, statuses=None):
        self.units, self.status, self.billing = units, status, billing
        self.statuses = list(statuses or [])
        self.updates, self.describes = [], 0

    def describe_table(self, TableName):
        self.describes += 1
        status = self.statuses.pop(0) if self.statuses else self.status
        doc = {'TableStatus': status, 'ProvisionedThroughput': {
            'ReadCapacityUnits': self.units, 'WriteCapacityUnits': self.units}}
        if self.billing:
            doc['BillingModeSummary'] = {'BillingMode': self.billing}
        return {'Table': doc}

    def update_table(self, **kw):
        self.updates.append(kw)


class Sizing(unittest.TestCase):
    def test_rung_for_cores(self):
        self.assertEqual([du.rung_for(c) for c in (0, 16, 17, 18, 66, 67, 133, 200, 400)],
                         [25, 25, 100, 100, 100, 200, 200, 300, 500])
        self.assertEqual(du.rung_for(10_000), 500)      # never above the top rung

    def test_ladder_matches_the_escalation_helper(self):
        import ddb_escalate        # the steps the relay and the dashboard pill already allow
        self.assertEqual(du.LADDER[0], du.FREE_UNITS)
        self.assertEqual(du.LADDER[1:], ddb_escalate.ALLOWED_TARGETS)

    def test_sized_from_pinned_nodes(self):
        self.assertEqual(du.sized(['mid', 'small'], CORES.get), (18, 100))        # the late-join pair: 18 cores
        self.assertEqual(du.sized(['big'] * 5, CORES.get), (160, 300))            # five 32-core nodes

    def test_no_nodes_or_unknown_cores_is_an_error_not_a_guess(self):
        with self.assertRaises(du.DdbUnitsError) as e:
            du.sized([], CORES.get)
        self.assertIn('--node', str(e.exception))
        with self.assertRaises(du.DdbUnitsError) as e:
            du.sized(['mid', 'ghost'], CORES.get)
        self.assertIn('ghost', str(e.exception))

    def test_parse_units(self):
        self.assertEqual(du.parse_units('auto'), 'auto')
        self.assertEqual(du.parse_units('200'), 200)
        for bad in ('25', '150', '600', 'lots', '0', ''):
            with self.assertRaises(du.DdbUnitsError, msg=bad):
                du.parse_units(bad)

    def test_cost_estimate_is_above_the_free_units_only(self):
        self.assertEqual(du.hourly_usd(25), 0)
        self.assertAlmostEqual(du.hourly_usd(200), 175 * 0.00078, places=6)


class RaiseTable(unittest.TestCase):
    NOW = datetime.datetime(2026, 12, 28, 12, 30, 5, tzinfo=datetime.timezone.utc)

    def test_raises_symmetrically_and_says_when(self):
        ddb = FakeDdb(units=25)
        res = du.raise_table(ddb, 'pisot-pieces', 100, now=self.NOW)
        self.assertEqual(res, {'action': 'raised', 'table': 'pisot-pieces', 'from': 25, 'to': 100, 'at': '12:30:05Z'})
        self.assertEqual(ddb.updates, [{'TableName': 'pisot-pieces', 'ProvisionedThroughput': {
            'ReadCapacityUnits': 100, 'WriteCapacityUnits': 100}}])

    def test_never_lowers_and_skips_when_already_there(self):
        for have in (100, 200):
            ddb = FakeDdb(units=have)
            res = du.raise_table(ddb, 't', 100)
            self.assertEqual((res['action'], res['from']), ('already', have))
            self.assertEqual(ddb.updates, [])

    def test_on_demand_table_is_left_alone(self):
        ddb = FakeDdb(billing='PAY_PER_REQUEST')
        self.assertEqual(du.raise_table(ddb, 't', 200)['action'], 'on_demand')
        self.assertEqual(ddb.updates, [])

    def test_waits_for_a_table_that_is_updating_then_raises(self):
        ddb = FakeDdb(statuses=['UPDATING', 'UPDATING'], status='ACTIVE')
        sleeps = []
        res = du.raise_table(ddb, 't', 200, sleep=sleeps.append)
        self.assertEqual(res['action'], 'raised')
        self.assertEqual(sleeps, [2.0, 2.0])

    def test_gives_up_on_a_table_that_stays_updating_and_changes_nothing(self):
        ddb = FakeDdb(status='UPDATING')
        clock = iter([0.0, 10.0, 70.0])
        with self.assertRaises(du.DdbUnitsError):
            du.raise_table(ddb, 't', 200, sleep=lambda s: None, monotonic=lambda: next(clock), wait_s=60)
        self.assertEqual(ddb.updates, [])

    def test_aws_errors_become_ddb_units_errors(self):
        class Broken(FakeDdb):
            def update_table(self, **kw):
                raise RuntimeError('AccessDenied')
        with self.assertRaises(du.DdbUnitsError) as e:
            du.raise_table(Broken(), 't', 100)
        self.assertIn('AccessDenied', str(e.exception))


def args(**kw):
    base = dict(id='late-1', ddb_units='auto', dry_run=False, pick_only=False)
    base.update(kw)
    return argparse.Namespace(**base)


class JobHook(unittest.TestCase):
    def run_hook(self, a, nodes, dry=False, client=None):
        out = io.StringIO()
        with redirect_stdout(out):
            res = cli.ddb_pre_raise(a, nodes, dry, client=client, vcpus_of=CORES.get)
        return res, out.getvalue()

    def test_off_without_the_flag(self):
        ddb = FakeDdb()
        res, out = self.run_hook(args(ddb_units=None), ['big'], client=ddb)
        self.assertIsNone(res)
        self.assertEqual((out, ddb.updates), ('', []))

    def test_auto_sizes_from_the_pinned_list_and_raises_before_the_job(self):
        ddb = FakeDdb(units=25)
        res, out = self.run_hook(args(), ['mid', 'small', 'tiny'], client=ddb)        # 24 cores -> 36 -> 100
        self.assertEqual((res['from'], res['to']), (25, 100))
        self.assertIn('24 cores on mid, small, tiny', out)
        self.assertEqual(ddb.updates[0]['ProvisionedThroughput']['WriteCapacityUnits'], 100)

    def test_a_number_is_used_as_given(self):
        ddb = FakeDdb(units=25)
        res, _ = self.run_hook(args(ddb_units='300'), [], client=ddb)
        self.assertEqual(res['to'], 300)

    def test_dry_run_and_pick_only_change_nothing(self):
        for kw, dry in (({'dry_run': True}, False), ({}, True)):
            ddb = FakeDdb()
            res, out = self.run_hook(args(**kw), ['big'], dry=dry, client=ddb)
            self.assertIsNone(res)
            self.assertIn('the table was not changed', out)
            self.assertEqual(ddb.updates, [])

    def test_unnamed_nodes_stop_the_start_with_nothing_changed(self):
        ddb = FakeDdb()
        with self.assertRaises(SystemExit) as e:
            self.run_hook(args(), [], client=ddb)
        self.assertIn('was not added', str(e.exception))
        self.assertEqual(ddb.updates, [])

    def test_parser_has_the_flag_off_by_default(self):
        p = cli.parser()
        self.assertIsNone(p.parse_args(['start', 'x-1']).ddb_units)
        self.assertEqual(p.parse_args(['start', 'x-1', '--ddb-units', 'auto']).ddb_units, 'auto')


if __name__ == '__main__':
    unittest.main()
