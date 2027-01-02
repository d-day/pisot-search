"""Tests for test_run_report.py: python3 -m unittest analysis.test_test_run_report"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_run_report as trr  # noqa: E402


def write(d, name, rows):
    with open(os.path.join(d, name), 'w') as f:
        if isinstance(rows, list):
            f.writelines(json.dumps(r) + '\n' for r in rows)
        else:
            json.dump(rows, f)


class Report(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def checker_run(self, name, stages, sec):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        write(d, 'run.json', {'run_id': name, 'work': 'survivors', 't_min': 13, 't_max': 13, 'workers': 4,
                              'kind': 'verification', 'by': 'Drew', 'started_ts': 1797931061,
                              'survivors': 'x.jsonl', 'max_nodes': 20, 'walk_caps': {'A': 20000, 'B': 0},
                              'cells': [['B', 13, 1, 3]]})
        write(d, 'stages.json', stages)
        write(d, 'results.jsonl', [{'case': 'B', 't': 13, 'delta': 1, 'L': 3, 'survivors': []}])
        write(d, 'shadow_ledger.jsonl', [
            {'event': 'run_start', 'ts_wall': '2026-12-22T09:00:00Z', 'host': 'secret-host', 'cpu_model': 'cpu', 'vcpus': 4},
            {'event': 'survivor_check', 'ts_wall': '2026-12-22T09:00:05Z', 'case': 'B', 't': 13, 'delta': 1, 'L': 3,
             'elapsed': sec},
            {'event': 'run_end', 'ts_wall': '2026-12-22T09:00:06Z'}])
        open(os.path.join(d, 'finished'), 'w').close()
        write(d, 'cost_start.json', {'cum_usd': 0.5})
        return d

    def test_checker_run(self):
        good = {'total': 1, 'cells': 1, 'done': 1, 'empty': 1, 'found': 0, 'open': 0, 'agree': 1, 'disagree': 0,
                'lll': {'entered': 1, 'settled': 1, 'now': 0, 'sec': 2.0}}
        old = self.checker_run('old', good, 8.0)
        new = self.checker_run('new', good, 2.0)
        hist = os.path.join(self.tmp, 'history.jsonl')
        import bench_history as bh
        bh.main(['add', '--run-dir', old, '--history', hist])
        cost = os.path.join(self.tmp, 'cost.json')
        write(self.tmp, 'cost.json', {'cum_usd': 0.62})
        text, ok = trr.report(new, cost, hist)
        self.assertTrue(ok)
        for want in ('# Test run new', '**FINISHED** · checker run', 'started by Drew', '1 of 1 (1 EMPTY',
                     '1 agree, 0 disagree', '| LLL | 1 | 1 | 2.0 |', "{'A': 20000, 'B': 0}",
                     'Against old', '(4.0x less)', 'About $0.120'):
            self.assertIn(want, text)
        self.assertNotIn('secret-host', text)
        bad = dict(good, empty=0, found=1, agree=0, disagree=1)
        text, ok = trr.report(self.checker_run('bad', bad, 1.0), None, hist)
        self.assertFalse(ok)
        self.assertIn('FOUND to be a valid Pisot', text)
        self.assertIn('differ from the known ones', text)

    def test_profiled_checker_run(self):
        good = {'total': 1, 'cells': 1, 'done': 1, 'empty': 1, 'found': 0, 'open': 0, 'agree': 1, 'disagree': 0}
        d = self.checker_run('prof', good, 2.0)
        text, _ = trr.report(d, None, os.path.join(self.tmp, 'none.jsonl'))
        self.assertNotIn('Profiled', text)
        run = json.load(open(os.path.join(d, 'run.json')))
        write(d, 'run.json', dict(run, profile=True))
        text, _ = trr.report(d, None, os.path.join(self.tmp, 'none.jsonl'))
        self.assertIn('Profiled: the walk ran under `cProfile`', text)

    def test_cert_fast_path_line(self):
        line = ('fast path: 39846 accepted, 9 left to the exact function; '
                'disagreements (CERTCHECK_MODE=both): 0; largest fast-exact gap (scaled by lden): 0e0')
        base = {'work': 'certs', 'done': 13, 'total': 13, 'result': 'passed', 'fast_path': line}
        fast, good = trr._answers_certs(dict(base, mode='fast'))
        self.assertTrue(good)
        self.assertIn('* fast path: 39846 accepted, 9 left to the exact function; largest', '\n'.join(fast))
        self.assertNotIn('disagreements', '\n'.join(fast))
        both, _ = trr._answers_certs(dict(base, mode='both'))
        self.assertIn('disagreements (CERTCHECK_MODE=both): 0', '\n'.join(both))

    def test_watch_only_run(self):
        d = os.path.join(self.tmp, 'watch-x')
        os.makedirs(d)
        write(d, 'run.json', {'run_id': 'watch-x', 'work': 'foreign', 'kind': 'watch', 'by': 'Drew', 'cells': [],
                              'started_ts': 1797931061, 'program': 'p1kit-runner@*.service'})
        write(d, 'stages.json', {'work': 'foreign', 'result': 'ended', 'sec': 3600, 'watching_sec': 3700,
                                 'peak_cores': 23.9, 'cpu_sec': 72000, 'done': 7586, 'total': 7624})
        write(d, 'watch.json', {'pattern': 'p1kit-runner@*.service', 'units': [], 'last_unit': 'x', 'log': ''})
        text = trr.report(d)
        for want in ('ENDED', 'watch-only', 'p1kit-runner@*.service', 'started outside the harness', '23.9 cores',
                     '20.0 core-hours', '7,586 of 7,624', 'how it ended is unknown', 'counts toward nothing'):
            self.assertIn(want, text)
        for never in ('FINISHED', 'Answers match', 'committed ledger', 'Cells finished'):
            self.assertNotIn(never, text)       # a watch has no answers and proves nothing
        write(d, 'stages.json', {'work': 'foreign', 'result': 'ended', 'unit_result': 'exit-code', 'exit_status': 3})
        self.assertIn('result `exit-code`, exit status 3', trr.report(d))

    def search_answers(self, ledger_rows, fault=False):
        """(lines, ok) of _answers_search for a one-cell run (A13 d1 L5) against a ledger file
        holding ledger_rows; fault: the result records cpc_cert_fail=1."""
        import functools
        from unittest import mock
        import check_test_run as ctr
        d = tempfile.mkdtemp(dir=self.tmp)
        row = {'case': 'A', 't': 13, 'delta': 1, 'L': 5, 'survivors': []}
        write(d, 'run.json', {'run_id': 'r', 'cells': [['A', 13, 1, 5]]})
        write(d, 'results.jsonl', [dict(row, research_counters={'cpc_cert_fail': 1}) if fault else row])
        ledger = os.path.join(d, 'ledger.jsonl')
        write(d, 'ledger.jsonl', ledger_rows)
        with mock.patch.object(ctr, 'check', functools.partial(ctr.check, ledger=ledger)):
            return trr._answers_search(d, partial=False)

    def test_bouncer_counts_each_completed_cell_once(self):
        from unittest import mock
        d = self.tmp
        write(d, 'run.json', {'run_id': 'b', 't_min': 12, 't_max': 12, 'started_ts': 1,
                              'cells': [['A', 12, 1, 3], ['A', 12, 1, 4]]})
        row = {'case': 'A', 't': 12, 'delta': 1, 'L': 3, 'survivors': []}
        counted = dict(row, stats={'bouncer_proposed': 7, 'bouncer_confirmed': 5, 'bouncer_refused': 2})
        write(d, 'results.jsonl', [counted, counted, dict(row, L=4)])
        with mock.patch.object(trr, '_answers_search', return_value=([], True)):
            text, _ = trr.report(d, history=os.path.join(d, 'history.jsonl'))
        self.assertIn('Bouncer counted 1 of 2 completed cells', text)
        self.assertIn('7 proposals, 5 confirmed, 2 refused', text)

    def test_search_answers_without_a_ledger_row_are_not_compared(self):
        lines, ok = self.search_answers([])
        text = '\n'.join(lines)
        self.assertIn('Answers not compared (no ledger row): A13 d1 L5.', text)
        self.assertNotIn('Answers match', text)
        self.assertTrue(ok)

    def test_search_answers_with_a_ledger_row_match(self):
        lines, ok = self.search_answers([{'case': 'A', 't': 13, 'delta': 1, 'L': 5, 'survivors': []}])
        text = '\n'.join(lines)
        self.assertIn('Answers match the committed ledger on the 1 compared cell(s).', text)
        self.assertNotIn('not compared', text)
        self.assertTrue(ok)

    def test_a_cut_fault_is_not_a_ledger_difference(self):
        for ledger in ([], [{'case': 'A', 't': 13, 'delta': 1, 'L': 5, 'survivors': []}]):
            with self.subTest(ledger_rows=len(ledger)):
                lines, ok = self.search_answers(ledger, fault=True)
                text = '\n'.join(lines)
                self.assertIn('1 cut fault(s): not a clean run', text)
                self.assertIn('cpc_cert_fail=1', text)
                self.assertNotIn('difference', text)
                self.assertFalse(ok)

    def test_change_words(self):
        self.assertEqual(trr._change(10, 5, 'more', 'less'), '2.0x less')
        self.assertEqual(trr._change(5, 10, 'more', 'less'), '2.0x more')
        self.assertEqual(trr._change(0, 10, 'more', 'less'), 'n/a')


if __name__ == '__main__':
    unittest.main()
