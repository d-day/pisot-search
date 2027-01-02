"""Fixture-only checks for the Wave 3B program-job plumbing."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


R = load('replay_job', 'analysis/cube-pair/replay_job.py')
A = load('abba_job', 'analysis/elbowroom_abba_job.py')


class Plumbing(unittest.TestCase):
    def test_cells_and_b1_replay_failures(self):
        self.assertEqual(R.parse_cell('A13.1.4'), (13, 1, 4, 'A1B0'))
        self.assertEqual(R.parse_cell('B13.1.4'), (13, 1, 4, 'B1'))
        with self.assertRaises(SystemExit):
            R.parse_cell('B13.0.4')
        row = {'mode': 'B1', 'lines': 1, 'enum_ok': True,
               'replay': {'rc': 0, 'stats': {'lines': 1, 'wrong_prunes': 0}}}
        self.assertFalse(R.window_bad(row, False))
        row['replay']['stats']['wrong_prunes'] = 1
        self.assertTrue(R.window_bad(row, False))
        row['replay'] = {'rc': 1, 'stats': None}
        self.assertTrue(R.window_bad(row, False))

    def test_abba_order_and_failures(self):
        self.assertEqual(len(A.schedule()), 20)
        self.assertEqual([leg for _, leg in A.schedule()[:8]], list('ABBAABBA'))
        case = {'mode': 'B1', 'args': [13, 4, 1, 1]}
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            result = subprocess.CompletedProcess([], 3, b'out', b'err')
            with mock.patch.object(A.subprocess, 'run', return_value=result) as run:
                row = A.run_leg('binary', case, 'B', 2, out, 0, 0, {'ENUM_Q_CUBE_PAIR': '2'})
            self.assertFalse(row['ok'])
            self.assertEqual(row['returncode'], 3)
            self.assertEqual(run.call_args.kwargs['env']['ENUM_Q_ELBOWROOM_MARGINS'], '1')
            self.assertEqual(run.call_args.kwargs['env']['ENUM_Q_CUBE_PAIR'], '2')
            with mock.patch.object(A.subprocess, 'run', side_effect=subprocess.TimeoutExpired('cmd', 2)):
                row = A.run_leg('binary', case, 'A', 2, out, 0, 1, {})
            self.assertEqual(row['status'], 'timeout')
            self.assertFalse(row['ok'])

    def test_dashboard_feed_on_fixture_legs(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / 'feed').mkdir()
            cases = root / 'cases.json'
            cases.write_text(json.dumps([{'cell': ['B', 13, 1, 4], 'mode': 'B1', 'args': [13, 4, 1, 1]}]))
            def fake_compile(args, **kw):
                if '--version' in args:
                    return subprocess.CompletedProcess(args, 0, 'fake gcc\n', '')
                Path(args[args.index('-o') + 1]).write_bytes(b'fake binary')
                return subprocess.CompletedProcess(args, 0)
            def fake_leg(binary, case, leg, timeout, out, index, block, env):
                return {'block': block, 'leg': leg, 'ok': block != 3, 'seconds': 0.1}
            with mock.patch.object(A.subprocess, 'run', side_effect=fake_compile), mock.patch.object(A, 'run_leg', side_effect=fake_leg):
                rc = A.main([str(root / 'out'), '1', '--cases', str(cases), '--feed', str(root / 'feed')])
            self.assertEqual(rc, 1)
            rows = [json.loads(x) for x in (root / 'feed/results.jsonl').read_text().splitlines()]
            self.assertFalse(rows[0]['ok'])
            self.assertTrue(rows[0]['sampled'])
            self.assertEqual(len((root / 'out/legs.jsonl').read_text().splitlines()), 20)
            self.assertEqual(json.loads((root / 'out/manifest.json').read_text())['binary_sha256'], A.digest(b'fake binary'))


if __name__ == '__main__':
    unittest.main()
