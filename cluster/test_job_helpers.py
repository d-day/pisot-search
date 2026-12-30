"""Tests for cluster/job_helpers.py and analysis/examples/work_list_example/run_item.py."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import job_helpers as H  # noqa: E402


class JobHelpers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_work_item_reads_payload_and_writes_complete_result(self):
        item_file = os.path.join(self.tmp.name, 'item.json')
        out_dir = os.path.join(self.tmp.name, 'out')
        with open(item_file, 'w', encoding='utf-8') as f:
            json.dump({'cell': 'B14.1.7', 'a1': 42}, f)
        item = H.WorkItem.from_args(item_file, out_dir, workers=4)
        self.assertEqual(item.payload['cell'], 'B14.1.7')
        self.assertEqual(item.workers, 4)
        res_path = item.complete({'checked': 10})
        with open(res_path, encoding='utf-8') as f:
            data = json.load(f)
        self.assertEqual(data, {'checked': 10, 'complete': True})

    def test_work_item_refuses_oversize_result(self):
        item_file = os.path.join(self.tmp.name, 'item.json')
        with open(item_file, 'w', encoding='utf-8') as f:
            json.dump({}, f)
        item = H.WorkItem.from_args(item_file, os.path.join(self.tmp.name, 'out'))
        with self.assertRaises(ValueError):
            item.complete({'blob': 'x' * 1000}, max_bytes=200)

    def test_stop_flag_records_signal_and_exits_75(self):
        flag = H.StopFlag(install=False)
        self.assertFalse(flag.requested)
        flag.exit_if_stopped()
        flag._handle(15, None)
        self.assertTrue(flag.requested)
        with self.assertRaises(SystemExit) as cm:
            flag.exit_if_stopped()
        self.assertEqual(cm.exception.code, 75)

    def test_progress_reporter_respects_interval_and_computes_eta(self):
        now = [0.0]
        buf = io.StringIO()
        rep = H.ProgressReporter(10, interval_sec=60.0, label='demo', stream=buf, clock=lambda: now[0])
        now[0] = 30.0
        self.assertFalse(rep.maybe_log(2))
        self.assertEqual(buf.getvalue(), '')
        now[0] = 60.0
        self.assertTrue(rep.maybe_log(2, extra='ok=2'))
        self.assertIn('[demo] 2/10 done', buf.getvalue())
        self.assertIn('eta 240 s', buf.getvalue())
        self.assertIn('ok=2', buf.getvalue())

    def test_dashboard_feed_writes_expected_files_and_noops_outside_program_job(self):
        # Outside a program job (no program.json in parent), it is a safe no-op.
        plain_out = os.path.join(self.tmp.name, 'plain', 'out')
        os.makedirs(plain_out)
        noop = H.DashboardFeed(out_dir=plain_out, cells=[('B', 14, 1, 7)], total_steps=1)
        self.assertFalse(noop.enabled)
        noop.update(now='step-1')
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, 'plain', 'stages.json')))

        # Inside a program job (program.json in parent of out_dir), it writes all files.
        run_dir = os.path.join(self.tmp.name, 'job')
        out_dir = os.path.join(run_dir, 'out')
        os.makedirs(out_dir)
        H.atomic_write_json(os.path.join(run_dir, 'program.json'), {'sha': 'a' * 40})
        H.atomic_write_json(os.path.join(run_dir, 'run.json'), {'v': 1, 'work': 'program', 'cells': []})
        t = [0.0]
        feed = H.DashboardFeed(out_dir=out_dir, cells=[('B', 14, 1, 7)], total_steps=2, clock=lambda: t[0])
        self.assertTrue(feed.enabled)
        feed.start_cell(('B', 14, 1, 7))
        self.assertTrue(os.path.isfile(os.path.join(run_dir, 'ckpt', 'split_B_14_1_7.json')))
        t[0] = 10.0
        feed.record_step(10.0, ok=True)
        feed.finish_cell(('B', 14, 1, 7), ok=True)
        feed.update(now='step-2', now_sec=2.0, result='running')
        self.assertFalse(os.path.exists(os.path.join(run_dir, 'ckpt', 'split_B_14_1_7.json')))
        with open(os.path.join(run_dir, 'stages.json'), encoding='utf-8') as f:
            st = json.load(f)
        self.assertEqual((st['done'], st['total'], st['cells_done'], st['eta_sec']), (1, 2, 1, 8.0))
        with open(os.path.join(run_dir, 'results.jsonl'), encoding='utf-8') as f:
            row = json.loads(f.readline())
        self.assertEqual((row['case'], row['t'], row['delta'], row['L']), ('B', 14, 1, 7))

    def test_a_sampled_feed_says_sampled_everywhere_and_an_ordinary_one_never_does(self):
        def run(**kw):
            run_dir = os.path.join(self.tmp.name, 'job%d' % len(os.listdir(self.tmp.name)))
            out_dir = os.path.join(run_dir, 'out')
            os.makedirs(out_dir)
            H.atomic_write_json(os.path.join(run_dir, 'program.json'), {'sha': 'a' * 40})
            feed = H.DashboardFeed(out_dir=out_dir, cells=[('A', 13, 1, 4)], total_steps=1, **kw)
            feed.start_cell(('A', 13, 1, 4))
            feed.finish_cell(('A', 13, 1, 4), ok=True, extra={'lines': 7})
            feed.record_step(1.0)
            feed.update(now='', result='passed')
            got = {}
            for name in ('run.json', 'stages.json'):
                with open(os.path.join(run_dir, name), encoding='utf-8') as f:
                    got[name] = json.load(f)
            with open(os.path.join(run_dir, 'results.jsonl'), encoding='utf-8') as f:
                got['row'] = json.loads(f.readline())
            return got
        plain, sampled = run(), run(sampled=True)
        for part in ('run.json', 'stages.json', 'row'):
            self.assertNotIn('sampled', plain[part], part)
            self.assertIs(sampled[part]['sampled'], True, part)
        self.assertEqual(sampled['row']['lines'], 7)          # what the program adds is kept

    def job(self, name):
        """(run folder, out folder) of a program job."""
        run_dir = os.path.join(self.tmp.name, name)
        out_dir = os.path.join(run_dir, 'out')
        os.makedirs(out_dir)
        H.atomic_write_json(os.path.join(run_dir, 'program.json'), {'sha': 'a' * 40})
        return run_dir, out_dir

    def feed_files(self, run_dir):
        with open(os.path.join(run_dir, 'stages.json'), encoding='utf-8') as f:
            st = json.load(f)
        with open(os.path.join(run_dir, 'results.jsonl'), encoding='utf-8') as f:
            return st, [json.loads(ln) for ln in f]

    def test_a_failed_cell_has_a_row_that_says_so(self):
        run_dir, out_dir = self.job('failjob')
        cells = [('A', 13, 1, 4), ('A', 13, 1, 5)]
        feed = H.DashboardFeed(out_dir=out_dir, cells=cells, total_steps=2)
        for cell, ok in zip(cells, (False, True)):
            feed.start_cell(cell)
            feed.finish_cell(cell, ok=ok, extra={'ok': True} if not ok else None)     # extra cannot hide a failure
            feed.record_step(1.0, ok=ok)
        feed.update(result='FAILED')
        st, rows = self.feed_files(run_dir)
        self.assertEqual([(r['L'], r.get('ok')) for r in rows], [(4, False), (5, None)])
        self.assertEqual((st['done'], st['failed'], st['cells_done'], st['failed_cells']), (1, 1, 1, ['A|13|1|4']))

    def test_a_restart_keeps_finished_cells_and_replaces_the_row_of_one_that_starts_again(self):
        run_dir, out_dir = self.job('restartjob')
        a, b = ('A', 13, 1, 4), ('A', 13, 1, 5)
        first = H.DashboardFeed(out_dir=out_dir, cells=[a, b], total_steps=2)
        first.finish_cell(a, ok=False)
        first.finish_cell(b, ok=True)
        path = os.path.join(run_dir, 'results.jsonl')
        with open(path, 'a', encoding='utf-8') as f:
            f.write('{"case": "B", "t": 9, "delta": 0, "L": 3}\n{"torn')      # not this run's, and a torn last line
        again = H.DashboardFeed(out_dir=out_dir, cells=[a, b], total_steps=2)
        again.update()
        with open(os.path.join(run_dir, 'stages.json'), encoding='utf-8') as f:
            st = json.load(f)
        self.assertEqual((st['cells_done'], st['failed_cells']), (1, ['A|13|1|4']))     # as the first start left it
        again.start_cell(a)
        with open(path, encoding='utf-8') as f:
            left = f.read().splitlines()
        self.assertEqual(len(left), 3)                                          # only the old row of `a` is gone
        self.assertEqual(json.loads(left[0])['L'], 5)
        self.assertEqual(left[2], '{"torn')
        again.finish_cell(a, ok=True)
        again.update()
        with open(path, encoding='utf-8') as f:
            last = json.loads(f.read().splitlines()[-1])
        self.assertEqual((last['L'], last.get('ok')), (4, None))
        with open(os.path.join(run_dir, 'stages.json'), encoding='utf-8') as f:
            st = json.load(f)
        self.assertEqual((st['cells_done'], st['failed_cells']), (2, []))

    def test_work_list_example_script_runs_end_to_end(self):
        item_file = os.path.join(self.tmp.name, 'item.json')
        out_dir = os.path.join(self.tmp.name, 'item_out')
        with open(item_file, 'w', encoding='utf-8') as f:
            json.dump({'cell': 'B14.1.7', 'a1_lo': 42, 'a1_hi': 44}, f)
        script = os.path.join(REPO, 'analysis', 'examples', 'work_list_example', 'run_item.py')
        p = subprocess.run([sys.executable, script, item_file, out_dir, '2'],
                           capture_output=True, text=True, check=False)
        self.assertEqual(p.returncode, 0, p.stderr)
        with open(os.path.join(out_dir, 'result.json'), encoding='utf-8') as f:
            res = json.load(f)
        self.assertEqual(res, {'cell': 'B14.1.7', 'checked': 3, 'complete': True})
        with open(os.path.join(out_dir, 'rows.jsonl'), encoding='utf-8') as f:
            rows = [json.loads(ln) for ln in f if ln.strip()]
        self.assertEqual([r['a1'] for r in rows], [42, 43, 44])


if __name__ == '__main__':
    unittest.main()
