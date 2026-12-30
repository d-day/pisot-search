"""checks/update_shard_weights.py: the self-update for checks/shard_weights.json.

The guard rails are the point: one bad run may move a weight at most 2x, a log that never
mentions a suite drops nothing, and the hand-owned pins win exactly.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import update_shard_weights as U  # noqa: E402

LOG = ('== analysis/test_a.py [OK, 30.0s]\n'
       'noise\n'
       '== analysis/test_a.py [OK, 34.0s]\n'
       '== analysis/test_b.py [OK, 5.0s]\n')


class Merge(unittest.TestCase):
    def test_measured_medians_move_weights(self):
        new = U.merge_weights({'analysis/test_a.py': 32.0}, {'analysis/test_a.py': 32.0}, {})
        self.assertEqual(new['analysis/test_a.py'], 32.0)

    def test_one_run_cannot_move_a_weight_more_than_twice(self):
        new = U.merge_weights({'a': 10.0, 'b': 10.0}, {'a': 100.0, 'b': 1.0}, {})
        self.assertEqual(new['a'], 20.0)
        self.assertEqual(new['b'], 5.0)

    def test_a_suite_the_log_never_mentions_keeps_its_weight(self):
        new = U.merge_weights({'a': 10.0, 'gone': 7.0}, {'a': 12.0}, {})
        self.assertEqual(new['gone'], 7.0)

    def test_a_new_suite_gets_its_measured_weight(self):
        self.assertEqual(U.merge_weights({}, {'a': 3.24}, {})['a'], 3.2)

    def test_pinned_weights_win_exactly_over_measurement_and_cap(self):
        new = U.merge_weights({'a': 10.0}, {'a': 100.0}, {'a': 160.0})
        self.assertEqual(new['a'], 160.0)


class Fake:
    def __init__(self, log=LOG, fails=False):
        self.log, self.fails = log, fails

    def __call__(self, args):
        if self.fails:
            raise RuntimeError('no log')
        return self.log


def main_with(fake, *extra):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = U.main(list(extra), runner=fake)
    return rc, buf.getvalue()


class Main(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.weights = os.path.join(self.dir, 'shard_weights.json')
        with open(self.weights, 'w', encoding='utf-8') as f:
            json.dump({'analysis/test_a.py': 10.0, 'analysis/test_keep.py': 7.0}, f)

    def read(self):
        with open(self.weights, encoding='utf-8') as f:
            return json.load(f)

    def test_a_run_log_refreshes_the_file_and_keeps_unmentioned_suites(self):
        rc, out = main_with(Fake(), '--repo', 'o/r', '--run-id', '5', '--weights', self.weights)
        self.assertEqual(rc, 0)
        # median of 30 and 34, capped at 2x the old 10
        self.assertEqual(self.read(), {'analysis/test_a.py': 20.0, 'analysis/test_b.py': 5.0,
                                       'analysis/test_keep.py': 7.0})
        self.assertIn('wrote 3 weights (2 changed)', out)

    def test_dry_run_writes_nothing(self):
        rc, out = main_with(Fake(), '--repo', 'o/r', '--run-id', '5', '--weights', self.weights,
                            '--dry-run')
        self.assertEqual(rc, 0)
        self.assertEqual(self.read()['analysis/test_a.py'], 10.0)
        self.assertIn('would change', out)

    def test_a_log_with_no_timings_changes_nothing(self):
        rc, out = main_with(Fake(log='nothing timed\n'), '--repo', 'o/r', '--run-id', '5',
                            '--weights', self.weights)
        self.assertEqual((rc, self.read()['analysis/test_a.py']), (0, 10.0))
        self.assertIn('no timed suites', out)

    def test_a_missing_log_changes_nothing_and_never_fails(self):
        rc, out = main_with(Fake(fails=True), '--repo', 'o/r', '--run-id', '5',
                            '--weights', self.weights)
        self.assertEqual((rc, self.read()['analysis/test_a.py']), (0, 10.0))
        self.assertIn('weights unchanged', out)

    def test_a_log_file_needs_no_github(self):
        path = os.path.join(self.dir, 'run.log')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(LOG)
        rc, _ = main_with(Fake(fails=True), '--log-file', path, '--weights', self.weights)
        self.assertEqual(rc, 0)
        self.assertEqual(self.read()['analysis/test_a.py'], 20.0)


if __name__ == '__main__':
    unittest.main()
