"""Tests for bench_history.py: python3 -m unittest analysis.test_bench_history"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench_history as bh  # noqa: E402
import test_run_report as rr  # noqa: E402


def attempt(L, nodes, sec, outcome='done', at=1):
    return {'event': 'subtask_attempt', 'ts_wall': f'2026-12-22T08:00:{at:02d}Z', 'case': 'B', 't': 8,
            'delta': 1, 'L': L, 'nodes': nodes, 'elapsed': sec, 'outcome': outcome, 'Q_count': 2}


class BenchHistory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def run_dir(self, name, events, finished):
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        with open(os.path.join(d, 'run.json'), 'w') as f:
            json.dump({'run_id': name, 't_min': 8, 't_max': 8, 'caps_mode': 'none', 'workers': 2,
                       'cells': [['B', 8, 1, 2], ['B', 8, 1, 3]]}, f)
        with open(os.path.join(d, 'results.jsonl'), 'w') as f:
            for L in finished:
                f.write(json.dumps({'case': 'B', 't': 8, 'delta': 1, 'L': L, 'survivors': []}) + '\n')
        with open(os.path.join(d, 'shadow_ledger.jsonl'), 'w') as f:
            f.write(json.dumps({'event': 'run_start', 'ts_wall': '2026-12-22T08:00:00Z', 'host': 'secret-host',
                                'cpu_model': 'cpu', 'vcpus': 2}) + '\n')
            f.writelines(json.dumps(e) + '\n' for e in events)
            f.write('{"event": "torn')           # a run stopped mid-write
        return d

    def test_stopped_run_compares_on_common_cells(self):
        old = self.run_dir('old', [attempt(2, 1000, 10), attempt(3, 0, 60, 'timeout'),
                                   attempt(3, 500, 5, at=9)], [2])
        new = self.run_dir('new', [attempt(2, 10, 1), attempt(3, 20, 2)], [2, 3])
        a, b = bh.summarize(old), bh.summarize(new)
        self.assertEqual((a['cells_done'], a['complete'], b['complete']), (1, False, True))
        self.assertEqual((a['timeouts'], a['lost_sec'], a['wall_sec']), (1, 60, 9))
        self.assertEqual(a['unfinished'], {'B8 d1 L3': [500, 65, 2, 4, 60]})
        self.assertEqual(bh.compare(a, b), (1, [1000, 10], [10, 1]))
        self.assertNotIn('secret-host', json.dumps(a))

    def test_paired_report_times_only_the_cells_both_runs_finished(self):
        first = dict(attempt(2, 0, 0, at=3), event='task_finish')
        second = dict(attempt(3, 0, 0, at=8), event='task_finish')
        old = self.run_dir('old', [attempt(2, 100, 4), first, second], [2, 3])
        new = self.run_dir('new', [attempt(2, 101, 35), dict(first, ts_wall=second['ts_wall'])], [2])
        report, _ = rr.report(new, baseline_run=old)
        self.assertIn('on the 1 cells both finished', report)
        self.assertIn('| B8 d1 L2 | 3 s wall, 4.0 core-s | 8 s wall, 35.0 core-s |', report)
        self.assertNotIn('| B8 d1 L3 |', report)

    def test_add_once(self):
        d, h = self.run_dir('one', [attempt(2, 1, 1)], [2]), os.path.join(self.tmp, 'h.jsonl')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bh.main(['add', '--run-dir', d, '--history', h]), 0)
            self.assertEqual(bh.main(['add', '--run-dir', d, '--history', h]), 1)
            self.assertEqual(bh.main(['show', '--history', h]), 0)
        with open(h) as f:
            self.assertEqual(len(f.readlines()), 1)

    def node_dir(self, name, start_at, events, finished, vcpus):
        """One node of a shared piece-queue run: attempts carry attempt_wall_sec, not elapsed."""
        d = os.path.join(self.tmp, name)
        os.makedirs(d)
        with open(os.path.join(d, 'run.json'), 'w') as f:
            json.dump({'run_id': 'shared-1', 't_min': 8, 't_max': 8, 'caps_mode': 'none', 'workers': vcpus,
                       'cells': [['B', 8, 1, 2]]}, f)
        with open(os.path.join(d, 'results.jsonl'), 'w') as f:
            for L in finished:
                f.write(json.dumps({'case': 'B', 't': 8, 'delta': 1, 'L': L, 'survivors': []}) + '\n')
        with open(os.path.join(d, 'shadow_ledger.jsonl'), 'w') as f:
            f.write(json.dumps({'event': 'run_start', 'ts_wall': f'2026-12-27T01:00:{start_at:02d}Z',
                                'host': 'secret-host', 'cpu_model': f'cpu{vcpus}', 'vcpus': vcpus}) + '\n')
            f.writelines(json.dumps(e) + '\n' for e in events)
        return d

    @staticmethod
    def piece(nodes, sec, at):
        return {'event': 'subtask_attempt', 'ts_wall': f'2026-12-27T01:00:{at:02d}Z', 'case': 'B', 't': 8,
                'delta': 1, 'L': 2, 'kind': 'piece', 'status': 'done', 'nodes': nodes,
                'attempt_wall_sec': sec, 'Q_count': 1}

    def test_a_shared_run_is_one_line_with_every_node(self):
        a = self.node_dir('a', 0, [self.piece(100, 2.5, 10), self.piece(50, 1.5, 20)], [2], 10)
        b = self.node_dir('b', 5, [self.piece(30, 4.0, 40)], [], 6)
        row = bh.summarize([a, b])
        self.assertEqual((row['pieces'], row['nodes'], row['search_sec']), (3, 180, 8.0))
        self.assertEqual((row['wall_sec'], row['vcpus'], row['workers']), (40.0, 16, 16))
        self.assertEqual((row['cells_done'], row['complete']), (1, True))
        self.assertEqual([(m['vcpus'], m['pieces'], m['nodes']) for m in row['machines']],
                         [(10, 2, 150), (6, 1, 30)])
        self.assertEqual(row['cpu'], 'cpu10 + cpu6')
        self.assertNotIn('secret-host', json.dumps(row))

    def test_one_folder_still_gives_the_same_line_without_machines(self):
        a = self.node_dir('a', 0, [self.piece(100, 2.5, 10)], [2], 10)
        self.assertEqual(bh.summarize(a), bh.summarize([a]))
        self.assertNotIn('machines', bh.summarize(a))

    def test_check_chunk_done_counts_toward_search_sec_and_filter_sec(self):
        chk = {'event': 'check_chunk_done', 'ts_wall': '2026-12-27T00:00:12Z',
               'case': 'A', 't': 9, 'delta': 1, 'L': 2, 'filter_sec': 3.2}
        a = self.node_dir('a', 0, [self.piece(100, 2.5, 10), chk], [2], 10)
        row = bh.summarize(a)
        self.assertAlmostEqual(row['search_sec'], 5.7)
        self.assertAlmostEqual(row['filter_sec'], 3.2)
        self.assertEqual(row['pieces'], 1)

    def test_add_takes_a_folder_for_every_node(self):
        a = self.node_dir('a', 0, [self.piece(100, 2.5, 10)], [2], 10)
        b = self.node_dir('b', 5, [self.piece(30, 4.0, 40)], [], 6)
        h = os.path.join(self.tmp, 'h.jsonl')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bh.main(['add', '--run-dir', a, '--run-dir', b, '--history', h]), 0)
        with open(h) as f:
            rows = [json.loads(line) for line in f]
        self.assertEqual((len(rows), rows[0]['pieces'], len(rows[0]['machines'])), (1, 2, 2))

    def test_committed_history_reads(self):
        with open(bh.HISTORY) as f:
            rows = [json.loads(line) for line in f]
        self.assertEqual(len({r['run'] for r in rows}), len(rows))


if __name__ == '__main__':
    unittest.main()
