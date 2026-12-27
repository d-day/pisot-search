"""Tests for analysis/piece_chain.py on a small made-up plain-worker ledger.

Piece A searches 100 s, checks 100 s, and stops early with child B.  B searches 50 s and checks nothing.
Piece C is independent: 30 s of search.  So the chain A then B is 250 s as run and 200 s with children
published when the search stops.
"""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import piece_chain as pc

T0 = datetime.datetime(2026, 12, 27, 5, 0, 0, tzinfo=datetime.timezone.utc)
CELL = ('B', '12', '1', '4')


def stamp(sec):
    return (T0 + datetime.timedelta(seconds=sec)).strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'


def attempt(h, end, enum_s, filt_s, outcome):
    return {'event': 'subtask_attempt', 'ts_wall': stamp(end), 'case': 'B', 't': 12, 'delta': 1, 'L': 4,
            'spec_hash': h, 'outcome': outcome, 'attempt_wall_sec': enum_s + filt_s,
            'phases': {'enum_sec': enum_s, 'qparts_sec': 0.0, 'filter_sec': filt_s, 'lll_sec': filt_s}}


def write_run(folder):
    node = os.path.join(folder, 'node-a')
    os.makedirs(node)
    events = [
        {'event': 'run_start', 'ts_wall': stamp(0), 'workers': 4, 'sub_timeout': 120, 'window': 5, 'git_sha': 'abcdef0'},
        attempt('A', 200, 100, 100, 'resumed'),
        {'event': 'split_at_cursor', 'ts_wall': stamp(200), 'case': 'B', 't': 12, 'delta': 1, 'L': 4,
         'parent': 'A', 'children': ['B']},
        attempt('B', 250, 50, 0, 'done'),
        attempt('C', 30, 30, 0, 'done'),
        {'event': 'run_end', 'ts_wall': stamp(250), 'reason': 'done'},
    ]
    with open(os.path.join(node, 'shadow_ledger.jsonl'), 'w') as f:
        f.write('{"torn": \n')                      # a torn line must be skipped
        for ev in sorted(events, key=lambda e: e['ts_wall']):
            f.write(json.dumps(ev) + '\n')
    return node


class PieceChainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.run_dir = self.tmp.name
        self.node = write_run(self.run_dir)

    def tearDown(self):
        self.tmp.cleanup()

    def test_chains(self):
        pieces, children, roots = pc.replay_input(self.node, CELL)
        self.assertEqual(sorted(roots), ['A', 'C'])
        as_run, early = pc.chains(pieces, children, roots)
        self.assertAlmostEqual(as_run, 250.0, places=3)
        self.assertAlmostEqual(early, 200.0, places=3)

    def test_replay_reproduces_and_improves(self):
        pieces, children, roots = pc.replay_input(self.node, CELL)
        now = pc.simulate(pieces, children, roots, 4, False)
        early = pc.simulate(pieces, children, roots, 4, True)
        cut = pc.simulate(pieces, children, roots, 4, True, 25.0)
        self.assertAlmostEqual(now, 250.0, places=3)        # the measured span
        self.assertAlmostEqual(early, 200.0, places=3)
        self.assertLessEqual(cut, early)
        self.assertGreaterEqual(cut, (100 + 100 + 50 + 30) / 4)   # never below the work itself

    def test_one_core_is_the_sum_of_the_work(self):
        pieces, children, roots = pc.replay_input(self.node, CELL)
        for early, chunk in ((False, None), (True, None), (True, 25.0)):
            self.assertAlmostEqual(pc.simulate(pieces, children, roots, 1, early, chunk), 280.0, places=3)

    def test_phases_prints_core_seconds(self):
        lines = []
        self.assertEqual(pc.phases(self.run_dir, CELL, out=lines.append), 0)
        text = '\n'.join(lines)
        self.assertIn('wall 250.0s', text)
        self.assertIn('pieces 3', text)
        self.assertIn('search 180', text)
        self.assertIn('check 100', text)
        self.assertIn('stopped pieces 1', text)

    def test_other_cell_has_no_pieces(self):
        lines = []
        self.assertEqual(pc.replay(self.node, ('A', '12', '0', '5'), 4, out=lines.append), 1)
        with contextlib.redirect_stdout(io.StringIO()):         # main prints its usage
            self.assertEqual(pc.main(['x', 'replay']), 2)

    def test_sidecar_files_are_not_the_ledger(self):
        # The run folder also holds shadow_ledger.jsonl.actions.json and .egress.json.
        for name in ('shadow_ledger.jsonl.actions.json', 'shadow_ledger.jsonl.egress.json'):
            with open(os.path.join(self.node, name), 'w') as f:
                f.write('{}')
        pieces, _children, roots = pc.replay_input(self.node, CELL)
        self.assertEqual(len(pieces), 3)
        self.assertEqual(sorted(roots), ['A', 'C'])
        with self.assertRaises(SystemExit):
            pc.replay_input(self.run_dir, CELL)             # a run folder has no ledger of its own

    def test_cell_text(self):
        self.assertEqual(pc.parse_cell('B,12,1,4'), CELL)
        with self.assertRaises(SystemExit):
            pc.parse_cell('B12.1.4')


if __name__ == '__main__':
    unittest.main()
