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

    def test_add_once(self):
        d, h = self.run_dir('one', [attempt(2, 1, 1)], [2]), os.path.join(self.tmp, 'h.jsonl')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(bh.main(['add', '--run-dir', d, '--history', h]), 0)
            self.assertEqual(bh.main(['add', '--run-dir', d, '--history', h]), 1)
            self.assertEqual(bh.main(['show', '--history', h]), 0)
        with open(h) as f:
            self.assertEqual(len(f.readlines()), 1)

    def test_committed_history_reads(self):
        with open(bh.HISTORY) as f:
            rows = [json.loads(line) for line in f]
        self.assertEqual(len({r['run'] for r in rows}), len(rows))


if __name__ == '__main__':
    unittest.main()
