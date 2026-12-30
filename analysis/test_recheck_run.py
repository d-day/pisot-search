"""Tests for the recheck test run: its runner (muse-resume/pipeline/recheck_run.py), the report
and the ledger check. They use made-up results; the real checker is exercised by the one-mask
end-to-end trial described in docs/TEST_RUNS.md, not here.

    python3 -m unittest analysis.test_recheck_run -v
"""
import contextlib
import gzip
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
for p in (HERE, os.path.join(REPO, 'muse-resume', 'pipeline'), os.path.join(REPO, 'analysis', 'root_coordinate_cuts')):
    if p not in sys.path:
        sys.path.insert(0, p)
import check_test_run as ctr  # noqa: E402
import recheck  # noqa: E402
import recheck_run as rr  # noqa: E402
import test_run_report as trr  # noqa: E402


def result(rc=0, certs=10, bad_certs=0, claims=1, table=None, sec=1.0):
    return {'rc': rc, 'leaves': [certs, bad_certs], 'claims': [claims, 0], 'qclaims': [0, 0], 'worst': -0.1,
            'sec': sec, 'l2': [0, 0, 0, 0], 'bad': [], 'table': table or []}


def touch(folder, name, text='{}\n'):
    path = os.path.join(folder, name)
    op = gzip.open if name.endswith('.gz') else open
    with op(path, 'wt') as f:
        f.write(text)
    return path


class Mapping(unittest.TestCase):
    def test_root_group_is_a_cell(self):
        self.assertEqual(rr.cell_of((14, 'A0', 8, 3), []), ('A', 14, 0, 8))
        self.assertEqual(rr.cell_of((17, 'B1', 10, 0), []), ('B', 17, 1, 10))

    def test_leaf_group_reads_its_first_record(self):
        with tempfile.TemporaryDirectory() as d:
            ok = touch(d, 'hard_x.jsonl', json.dumps({'t': 13, 'case': 'B1', 'L': 7}) + '\n')
            gz = touch(d, 'hard_y.jsonl.gz', '\n' + json.dumps({'t': 12, 'case': 'A0', 'L': 5}) + '\n')
            no = touch(d, 'hard_z.jsonl', json.dumps({'type': 'qleaf'}) + '\n')
            self.assertEqual(rr.cell_of(('leaf', 'hard_x.jsonl'), [ok]), ('B', 13, 1, 7))
            self.assertEqual(rr.cell_of(('leaf', 'hard_y.jsonl.gz'), [gz]), ('A', 12, 0, 5))
            # a file that does not say which cell it is for is refused, never guessed
            self.assertIsNone(rr.cell_of(('leaf', 'hard_z.jsonl'), [no]))
            self.assertIsNone(rr.cell_of(('leaf', 'missing.jsonl'), [os.path.join(d, 'missing.jsonl')]))


class Planning(unittest.TestCase):
    def test_plan_groups_like_the_command_line(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as tmp:
            touch(d, 'root_t14_A0_L8_m0_c00_57_59.jsonl')
            touch(d, 'root_t14_A0_L8_m0_c01_57_59.jsonl')
            touch(d, 'fb_t14_A0_L8_m1_x.jsonl.gz')
            touch(d, 'leaf_t13_B1_L7_0000.jsonl')
            touch(d, 'claims_t14.jsonl', '\n'.join(json.dumps(
                {'type': 'claim', 't': 14, 'case': 'A0', 'L': 8, 'mask': m, 'range': [57, 59]}) for m in (0, 5)) + '\n')
            planned, orphan = recheck.plan(d, tmp)
            keys = [k for k, _ in planned]
            self.assertEqual(sorted(keys, key=str), keys)
            self.assertIn((14, 'A0', 8, 0), keys)
            self.assertIn((14, 'A0', 8, 1), keys)
            self.assertIn(('leaf', 'leaf_t13_B1_L7_0000.jsonl'), keys)
            files = dict(planned)
            self.assertEqual(len(files[(14, 'A0', 8, 0)]), 3)       # two certificate files and its claim
            self.assertEqual(orphan, [(14, 'A0', 8, 5)])            # a claim with no certificate files


class Inputs(unittest.TestCase):
    def test_digest_follows_the_content(self):
        with tempfile.TemporaryDirectory() as d:
            a = touch(d, 'root_t14_A0_L8_m0_x.jsonl', 'one\n')
            touch(d, 'claims.jsonl', 'c\n')
            h1, lines = rr.inputs_digest(rr.input_hashes(d))
            self.assertEqual(len(lines), 2)                         # certificate and claim files are both hashed
            self.assertEqual(h1, rr.inputs_digest(rr.input_hashes(d))[0])
            with open(a, 'w') as f:
                f.write('two\n')
            self.assertNotEqual(h1, rr.inputs_digest(rr.input_hashes(d))[0])

    def test_the_hashed_inputs_are_the_files_plan_reads(self):
        with tempfile.TemporaryDirectory() as top:
            d = os.path.join(top, 'run[1]')                         # a glob pattern would read this name as a class
            os.mkdir(d)
            touch(d, 'root_t14_A0_L8_m0_x.jsonl', 'one\n')
            touch(d, '.hidden.jsonl', 'two\n')                     # plan() reads dot files, so they are hashed too
            touch(d, 'notes.txt', 'not read\n')
            hashes = rr.input_hashes(d)
            self.assertEqual(sorted(os.path.basename(f) for f in hashes), ['.hidden.jsonl', 'root_t14_A0_L8_m0_x.jsonl'])
            with tempfile.TemporaryDirectory() as tmp:
                planned, _ = recheck.plan(d, tmp)
            self.assertEqual(sorted(hashes), sorted(f for _, files in planned for f in files))
            _, lines = rr.inputs_digest(hashes)
            self.assertEqual(len(lines), 2)
            self.assertTrue(lines[0].startswith('.hidden.jsonl '), lines)


class FolderChecks(unittest.TestCase):
    def test_a_folder_with_a_subfolder_is_refused_before_anything_is_checked(self):
        import worker
        about = types.SimpleNamespace(refusal=lambda *a: None)
        with tempfile.TemporaryDirectory() as top:
            d, rd = os.path.join(top, 'certs'), os.path.join(top, 'r1')
            os.makedirs(d)
            os.makedirs(rd)
            touch(d, 'root_t14_A0_L8_m0_x.jsonl')
            touch(d, 'notes.txt')
            os.mkdir(os.path.join(d, 'more'))                       # it may hold certificates that plan() does not read
            out = io.StringIO()
            with mock.patch.object(worker, 'check_test_run_args', return_value=None), \
                    mock.patch.object(worker, '_run_about', return_value=about), \
                    mock.patch.object(recheck, 'plan', side_effect=AssertionError('planned a refused folder')), \
                    contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as cm:
                rr.main(['--test-run', 'r1', '--run-dir', rd, '--dir', d])
            self.assertIn('SUBFOLDERS NOT CHECKED', str(cm.exception))
            self.assertIn("'more'", str(cm.exception))
            self.assertIn("IGNORED: 1 entries are not certificate files and were not read: 'notes.txt'", out.getvalue())
            self.assertFalse(os.path.exists(os.path.join(rd, 'inputs.txt')))


class State(unittest.TestCase):
    def make(self, d, run_dir, checker='sha-a', write=True, recheck_sha='r1'):
        os.makedirs(os.path.join(run_dir, 'ckpt'), exist_ok=True)
        files = []
        for m in range(3):
            name = 'root_t14_A0_L8_m%d_x.jsonl' % m
            files.append([touch(d, name, 'x' * (m + 1)) if write else os.path.join(d, name)])
        planned = [((14, 'A0', 8, m), files[m]) for m in range(3)]
        cells = [('A', 14, 0, 8)] * 3
        return rr.Run(run_dir, planned, cells, None, checker, None, recheck_sha)

    def test_cell_finishes_when_all_groups_pass_and_never_reports_a_find(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as rd:
            run = self.make(d, rd)
            cell = ('A', 14, 0, 8)
            run.open_cell(cell)
            run.finish(0, result()); run.finish(1, result()); run.write(3)
            self.assertFalse(os.path.exists(os.path.join(rd, 'results.jsonl')))
            ck = json.load(open(os.path.join(rd, 'ckpt', 'split_A_14_0_8.json')))
            self.assertEqual((ck['subtasks_done'], len(ck['queue']), ck['dead_pisots'], ck['valid_pisots']), (2, 1, 0, 0))
            self.assertEqual(ck['surv_count'], 0)                   # running groups are not pending survivors
            run.finish(2, result()); run.write(3)
            row = json.loads(open(os.path.join(rd, 'results.jsonl')).read())
            self.assertEqual((row['case'], row['t'], row['delta'], row['L'], row['survivors']), ('A', 14, 0, 8, []))
            self.assertEqual(row['recheck']['failed_groups'], 0)
            self.assertFalse(os.path.exists(os.path.join(rd, 'ckpt', 'split_A_14_0_8.json')))
            tot = json.load(open(os.path.join(rd, 'stages.json')))
            self.assertEqual((tot['found'], tot['groups_failed'], tot['certificates_failed']), (0, 0, 0))
            self.assertEqual((tot['total'], tot['done']), (3, 3))   # test.sh wait reads these two

    def test_stages_carry_what_the_dashboard_draws_and_the_verdict_only_at_the_end(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as rd:
            run = self.make(d, rd)
            run.expected = {'certificates': 30, 'claims': 3}
            cell = ('A', 14, 0, 8)
            run.open_cell(cell)
            run.finish(0, result(certs=10)); run.finish(1, result(rc=1, certs=10, bad_certs=2)); run.write(3)
            s = json.load(open(os.path.join(rd, 'stages.json')))
            self.assertEqual(s['work'], 'recheck')
            self.assertNotIn('result', s)                         # never worked out from the counts
            self.assertEqual((s['checker_sha256'], s['expected_certificates'], s['expected_claims']), ('sha-a', 30, 3))
            self.assertEqual((s['bytes'], s['bytes_done']), (1 + 2 + 3, 1 + 2))
            self.assertEqual(s['failed_cells'], [])               # the cell is not complete yet
            run.finish(2, result(certs=10)); run.write(3, 'FAILED')
            s = json.load(open(os.path.join(rd, 'stages.json')))
            self.assertEqual((s['failed_cells'], s['result'], s['groups_failed']), (['A|14|0|8'], 'FAILED', 1))
            self.assertFalse(os.path.exists(os.path.join(rd, 'results.jsonl')))

    def test_no_earlier_answer_means_no_expected_counts(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as rd:
            run = self.make(d, rd)
            run.write(3)
            s = json.load(open(os.path.join(rd, 'stages.json')))
            self.assertNotIn('expected_certificates', s)
            self.assertNotIn('expected_claims', s)
        self.assertEqual(rr.expected_counts('t14cuts2/out/root'), {'certificates': 3573077, 'claims': 530})
        self.assertEqual(rr.expected_counts('t14cuts2/out/hard'), {})
        self.assertEqual(rr.expected_counts(None), {})
        self.assertEqual(rr.expected_counts('x', path='/no/such/file'), {})

    def test_a_cell_with_a_failed_group_is_never_shown_as_done(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as rd:
            run = self.make(d, rd)
            cell = ('A', 14, 0, 8)
            run.open_cell(cell)
            run.finish(0, result()); run.finish(1, result(rc=1, bad_certs=2)); run.finish(2, result()); run.write(3)
            self.assertFalse(os.path.exists(os.path.join(rd, 'results.jsonl')))
            self.assertIn(cell, run.failed)
            ck = json.load(open(os.path.join(rd, 'ckpt', 'split_A_14_0_8.json')))   # still open, says what failed
            self.assertEqual((ck['subtasks_done'], ck['groups_failed']), (3, 1))
            tot = json.load(open(os.path.join(rd, 'stages.json')))
            self.assertEqual((tot['groups_failed'], tot['certificates_failed'], tot['found']), (1, 2, 0))

    def test_resume_skips_only_groups_with_the_same_files_and_checker(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as rd:
            run = self.make(d, rd)
            run.open_cell(('A', 14, 0, 8))
            run.finish(0, result()); run.finish(1, result())
            with open(os.path.join(rd, 'groups.jsonl'), 'a') as f:
                f.write('{"torn')                                   # a stopped run's last line
            again = self.make(d, rd)
            self.assertEqual(sorted(again.result), [0, 1])
            other = self.make(d, rd, checker='sha-b')               # another checker: everything is redone
            self.assertEqual(other.result, {})
            self.assertEqual(self.make(d, rd, recheck_sha='r2').result, {})   # another recheck.py: the same
            touch(d, 'root_t14_A0_L8_m0_x.jsonl', 'changed file, other size')
            self.assertEqual(sorted(self.make(d, rd, write=False).result), [1])  # a changed input is redone
            touch(d, 'root_t14_A0_L8_m0_x.jsonl', 'y')                            # same size as the first run's file...
            touch(d, 'root_t14_A0_L8_m1_x.jsonl', 'zz')                           # ...and m1's old content was 'xx'
            self.assertEqual(sorted(self.make(d, rd, write=False).result), [])   # content, not size, decides


class Crash(unittest.TestCase):
    def test_a_crashed_group_is_a_failure_but_a_broken_pool_records_nothing(self):
        import concurrent.futures
        import concurrent.futures.process
        r = rr.crash_result(ValueError('bad record'))
        self.assertEqual((r['rc'], r['leaves']), (1, [0, 1]))
        self.assertTrue(r['bad'][0].startswith('CRASH'))
        self.assertTrue(rr.crash_result(SystemExit('stop'))['rc'])              # a checker that exits is a failed group
        self.assertIsNone(rr.crash_result(concurrent.futures.process.BrokenProcessPool('killed')))


class Verdict(unittest.TestCase):
    def run_with(self, results, orphan=(), total=3):
        class R:
            pass
        r = R()
        r.result = dict(enumerate(results))
        r.planned = [None] * total

        def totals():
            res = list(r.result.values())
            return {'groups_total': total, 'groups_done': len(res), 'groups_failed': sum(1 for x in res if x['rc']),
                    'certificates': sum(x['leaves'][0] for x in res), 'certificates_failed': sum(x['leaves'][1] for x in res),
                    'claims': sum(x['claims'][0] for x in res), 'claims_uncovered': sum(x['claims'][1] for x in res),
                    'leaf_claims': 0, 'leaf_claims_uncovered': 0}
        r.totals = totals
        return rr.verdict(r, list(orphan), 'c', 'i', lambda *a: (1, 2), lambda lines, f: ([], 0, 0))

    def test_only_a_complete_clean_run_passes(self):
        self.assertEqual(self.run_with([result()] * 3)['result'], 'all certificates passed, all claims covered')
        self.assertIn('FAILED', self.run_with([result()] * 2)['result'])               # a stopped run
        self.assertIn('FAILED', self.run_with([result()] * 2 + [result(rc=1)])['result'])
        self.assertIn('FAILED', self.run_with([result()] * 3, orphan=[(14, 'A0', 8, 5)])['result'])
        self.assertTrue(self.run_with([result()] * 3)['passed'])
        self.assertFalse(self.run_with([result(rc=1)] * 3)['passed'])
        self.assertFalse(self.run_with([result(certs=0)] * 3)['passed'])               # nothing was checked


class Report(unittest.TestCase):
    def folder(self, rd, certs=100, failed=0, uncovered=0, complete=True, name='t14cuts2/out/root'):
        json.dump({'folder': name}, open(os.path.join(rd, 'run.json'), 'w'))
        json.dump({'passed': True, 'recheck_sha256': 'r', 'complete': complete, 'orphan_claims': [], 'bad': [], 'windows_closed': 1, 'windows_open': 0,
                   'checker_sha256': 'c', 'inputs_sha256': 'i', 'result': 'x',
                   'totals': {'certificates': certs, 'certificates_failed': failed, 'claims': 5, 'claims_uncovered': uncovered,
                              'leaf_claims': 0, 'leaf_claims_uncovered': 0, 'groups_done': 3, 'groups_total': 3,
                              'groups_failed': 0}}, open(os.path.join(rd, 'recheck_result.json'), 'w'))

    def test_answer_against_the_earlier_run(self):
        with tempfile.TemporaryDirectory() as rd, tempfile.TemporaryDirectory() as t:
            exp = os.path.join(t, 'e.json')
            json.dump({'t14cuts2/out/root': {'certificates': 100, 'claims': 5}}, open(exp, 'w'))
            self.folder(rd)
            lines, good = trr._answers_recheck(rd, exp)
            self.assertTrue(good, lines)
            self.assertTrue(any('match the earlier run' in l for l in lines))
            self.folder(rd, certs=99)
            self.assertFalse(trr._answers_recheck(rd, exp)[1])                         # other counts
            self.folder(rd, failed=1)
            self.assertFalse(trr._answers_recheck(rd, exp)[1])
            self.folder(rd, uncovered=1)
            self.assertFalse(trr._answers_recheck(rd, exp)[1])
            self.folder(rd, complete=False)
            self.assertFalse(trr._answers_recheck(rd, exp)[1])

    def test_a_folder_without_an_earlier_answer_says_so(self):
        with tempfile.TemporaryDirectory() as rd, tempfile.TemporaryDirectory() as t:
            exp = os.path.join(t, 'e.json')
            json.dump({}, open(exp, 'w'))
            self.folder(rd, name='t14cuts2/out/hard')
            lines, good = trr._answers_recheck(rd, exp)
            self.assertTrue(good)
            self.assertTrue(any('No earlier exact answer' in l for l in lines), lines)

    def test_a_stopped_recheck_is_not_finished_but_a_failed_one_that_ran_through_is(self):
        with tempfile.TemporaryDirectory() as rd:
            self.assertFalse(trr._recheck_ran_to_the_end(rd))                          # no verdict file yet
            self.folder(rd, complete=False)
            self.assertFalse(trr._recheck_ran_to_the_end(rd))                          # stopped midway
            self.folder(rd, failed=3, complete=True)
            self.assertTrue(trr._recheck_ran_to_the_end(rd))                           # ran through, did not pass

    def test_no_result_file_is_not_good(self):
        with tempfile.TemporaryDirectory() as rd:
            self.assertFalse(trr._answers_recheck(rd)[1])

    def test_committed_expected_counts(self):
        exp = json.load(open(trr.EXPECTED))
        self.assertEqual(exp['t14cuts2/out/root'], {'certificates': 3573077, 'claims': 530})


class LedgerCheck(unittest.TestCase):
    def test_a_recheck_run_is_not_compared_with_the_ledger(self):
        with tempfile.TemporaryDirectory() as t:
            rd = os.path.join(t, 'rck')
            os.makedirs(rd)
            cell = ['A', 14, 0, 8]
            json.dump({'run_id': 'rck', 'work': 'recheck', 'cells': [cell]}, open(os.path.join(rd, 'run.json'), 'w'))
            json.dump({'case': 'A', 't': 14, 'delta': 0, 'L': 8, 'survivors': []}, open(os.path.join(rd, 'results.jsonl'), 'w'))
            ledger = os.path.join(t, 'ledger.jsonl')
            json.dump({'case': 'A', 't': 14, 'delta': 0, 'L': 8, 'survivors': [{'Q': [1, 2, 3], 'lll_status': 'FOUND'}]},
                      open(ledger, 'w'))
            json.dump({'passed': True, 'result': 'all certificates passed, all claims covered'},
                      open(os.path.join(rd, 'recheck_result.json'), 'w'))
            problems, summary = ctr.check([rd], ledger=ledger, rechecks=None)
            self.assertEqual(problems, [])
            self.assertEqual(summary['compared_with_ledger'], 0)
            # a recheck that did not pass is a problem, and so is one that has not ended
            json.dump({'passed': False, 'result': 'FAILED or incomplete'}, open(os.path.join(rd, 'recheck_result.json'), 'w'))
            bad, _ = ctr.check([rd], ledger=ledger, rechecks=None)
            self.assertTrue(any('did not pass' in p for p in bad), bad)
            os.remove(os.path.join(rd, 'recheck_result.json'))
            self.assertTrue(any('no recheck_result.json' in p for p in ctr.check([rd], ledger=ledger, rechecks=None)[0]))
            self.assertEqual(ctr.check([rd], ledger=ledger, rechecks=None, partial=True)[0], [])
            # the same folder as a survivors run would be flagged: the skip is only for work == 'recheck'
            json.dump({'run_id': 'rck', 'work': 'survivors', 'cells': [cell]}, open(os.path.join(rd, 'run.json'), 'w'))
            self.assertTrue(ctr.check([rd], ledger=ledger, rechecks=None)[0])


if __name__ == '__main__':
    unittest.main()
