"""The exact-replay job driver for the A1B0 and A0 probe:
python3 -m unittest analysis.test_cube_pair_replay_job

analysis/cube-pair/replay_job.py builds enum_q, runs it on windows of real cells with the probe's
trace, and replays every window's trace in exact arithmetic. Checked here on one small cell:

- it finishes, every window replays clean, and its totals equal the sum over the window files;
- windows are the same on a second call (a fixed order, no randomness) and a restart skips them;
- supported A1B0, A0 and B1 labels are accepted and invalid labels are refused;
- a window whose replay fails makes the whole run fail, and the driver says which window;
- the independent second evaluator (second_eval.py) runs on every A1B0 window, agrees with the
  exact replay, can be turned off, and a window it rejects fails the run;
- the dashboard feed, read by the dashboard's own reader (watch_status.py): clean, failed, crashed and
  restarted runs, and stages.json always agrees with results.jsonl;
- the per-pick counters that replay_a.py now adds are consistent: no pick decides more kills than
  its bit has, and every sole decider is also a decider.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CUBE = os.path.join(ROOT, 'analysis', 'cube-pair')
sys.path.insert(0, CUBE)
sys.path.insert(0, os.path.join(ROOT, 'muse-resume', 'pipeline'))

import replay_job  # noqa: E402
import watch_status  # noqa: E402  (the dashboard's reader of the feed)

CC = shutil.which('gcc')
ARGS = ['--cells', 'A13.1.5', '--lines', '120', '--window-lines', '80', '--max-windows', '60',
        '--max-sec', '2', '--cflags=-O2']


@unittest.skipUnless(CC and hasattr(os, 'mkfifo'), 'needs gcc and named pipes (Linux)')
class ReplayJob(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.out = os.path.join(cls.tmp.name, 'out')
        cls.rc = replay_job.main([cls.out, '2', *ARGS])
        with open(os.path.join(cls.out, 'summary.json')) as f:
            cls.summary = json.load(f)
        with open(os.path.join(cls.out, 'windows.jsonl')) as f:
            cls.windows = [json.loads(ln) for ln in f]

    def test_finishes_clean(self):
        self.assertEqual(self.rc, 0)
        self.assertTrue(self.summary['ok'])
        self.assertEqual(self.summary['failed_windows'], [])
        total = self.summary['total']
        self.assertGreaterEqual(total['lines'], 80)
        self.assertGreater(total['bit_kills'], 0)
        for key in replay_job.FAIL_KEYS:
            self.assertEqual(total[key], 0, key)

    def test_totals_are_the_sum_of_the_windows(self):
        live = [w for w in self.windows if w['lines']]
        self.assertEqual(self.summary['windows'], len(live))
        self.assertEqual(self.summary['total']['lines'], sum(w['lines'] for w in live))
        for w in live:
            self.assertTrue(os.path.exists(os.path.join(self.out, 'traces', w['name'] + '.trace')))
            self.assertEqual(w['replay']['rc'], 0)
        self.assertEqual(sum(self.summary['total']['kills_by_bit'].values()), self.summary['total']['bit_kills'])

    def test_second_evaluator_ran_and_agrees(self):
        sec = self.summary['second_eval']
        self.assertTrue(sec['enabled'])
        tot = sec['total']
        self.assertEqual(tot['lines'], self.summary['total']['lines'])
        self.assertEqual(tot['bit_kills'], self.summary['total']['bit_kills'])
        self.assertEqual(tot['confirmed_kills'], tot['bit_kills'])
        for key in replay_job.SECOND_FAIL:
            self.assertEqual(tot[key], 0, key)
        self.assertLess(tot['max_gap'], 1e-6)
        for w in [w for w in self.windows if w['lines']]:
            self.assertEqual(w['second']['rc'], 0)
        with open(os.path.join(self.out, 'report.txt')) as f:
            self.assertIn('A13.1.5 second evaluator:', f.read())

    def test_second_evaluator_rejection_fails_the_run(self):
        out = os.path.join(self.tmp.name, 'sec')
        shutil.copytree(self.out, out)
        with open(os.path.join(out, 'windows.jsonl')) as f:
            recs = [json.loads(ln) for ln in f]
        victim = next(r for r in recs if r['lines'])['name']
        for r in recs:
            r.pop('second', None)
        with open(os.path.join(out, 'windows.jsonl'), 'w') as f:
            f.writelines(json.dumps(r) + '\n' for r in recs)
        real = replay_job.second_eval

        def broken(trace):
            rc, st, err = real(trace)
            if os.path.basename(trace) == victim + '.trace':
                st = dict(st, unconfirmed_kills=1, ok=False)
                rc = 1
            return rc, st, err

        with mock.patch.object(replay_job, 'run_window', side_effect=AssertionError('reran a window')), \
                mock.patch.object(replay_job, 'build', return_value='unused'), \
                mock.patch.object(replay_job, 'second_eval', side_effect=broken):
            self.assertEqual(replay_job.main([out, '2', *ARGS]), 1)
        with open(os.path.join(out, 'summary.json')) as f:
            summary = json.load(f)
        self.assertFalse(summary['ok'])
        self.assertEqual(summary['failed_windows'], [victim])

    def test_second_evaluator_can_be_turned_off(self):
        out = os.path.join(self.tmp.name, 'nosec')
        shutil.copytree(self.out, out)
        with mock.patch.object(replay_job, 'run_window', side_effect=AssertionError('reran a window')), \
                mock.patch.object(replay_job, 'build', return_value='unused'), \
                mock.patch.object(replay_job, 'second_eval', side_effect=AssertionError('ran second_eval')):
            self.assertEqual(replay_job.main([out, '2', *ARGS, '--no-second-eval']), 0)
        with open(os.path.join(out, 'summary.json')) as f:
            self.assertFalse(json.load(f)['second_eval']['enabled'])

    def test_a0_cells_skip_the_second_evaluator(self):
        # second_eval.py refuses A0 records, so the driver must not hand it any
        out = os.path.join(self.tmp.name, 'a0')
        os.makedirs(os.path.join(out, 'traces'))
        name = 'A13.0.5_90_1-2'
        with open(os.path.join(out, 'traces', name + '.trace'), 'w') as f:
            f.write('x\n')
        with open(os.path.join(out, 'windows.jsonl'), 'w') as f:
            f.write(json.dumps(dict(name=name, cell='A13.0.5', mode='A0', e1=90, e2=[1, 2], lines=1,
                                    enum_status=0, seconds=0.0,
                                    replay=dict(rc=0, stats=dict(lines=1), err=''))) + '\n')
        with mock.patch.object(replay_job, 'build', return_value='unused'), \
                mock.patch.object(replay_job, 'second_eval', side_effect=AssertionError('ran second_eval')):
            rc = replay_job.main([out, '1', '--cells', 'A13.0.5', '--lines', '1', '--cflags=-O2',
                                  '--allow-resume-mismatch'])
        self.assertEqual(rc, 0)

    def test_per_pick_counters(self):
        total = self.summary['total']
        by_bit = total['kills_by_bit']
        for bit, kills in by_bit.items():
            picks = {k: v for k, v in total['kills_by_pick'].items() if k.startswith(bit + ':')}
            if kills:
                self.assertTrue(picks, bit)
            for key, n in picks.items():
                self.assertLessEqual(n, kills)                       # a pick decides at most the bit's kills
                self.assertLessEqual(total['sole_by_pick'].get(key, 0), n)
        for key in total['sole_by_pick']:
            self.assertIn(key, total['kills_by_pick'])

    def test_same_windows_every_time_and_restart_skips_them(self):
        t, delta, L, mode = replay_job.parse_cell('A13.1.5')
        ceil = replay_job.q_search.ceiling('A', t, delta, L)
        first = [c for _, c in zip(range(50), replay_job.candidates(t, L, ceil))]
        again = [c for _, c in zip(range(50), replay_job.candidates(t, L, ceil))]
        self.assertEqual(first, again)
        self.assertEqual(len(set(first)), 50)
        names = [w['name'] for w in self.windows]
        self.assertEqual(len(names), len(set(names)))
        with mock.patch.object(replay_job, 'run_window', side_effect=AssertionError('reran a window')), \
                mock.patch.object(replay_job, 'build', return_value='unused'):
            self.assertEqual(replay_job.main([self.out, '2', *ARGS]), 0)

    def test_cell_labels(self):
        self.assertEqual(replay_job.parse_cell('A13.1.4'), (13, 1, 4, 'A1B0'))
        self.assertEqual(replay_job.parse_cell('A13.0.5'), (13, 0, 5, 'A0'))
        self.assertEqual(replay_job.parse_cell('B13.1.4'), (13, 1, 4, 'B1'))
        for bad in ('B13.0.4', 'A13.2.4', 'A13.1', 'a13.1.4', 'A13.1.4x'):
            with self.assertRaises(SystemExit, msg=bad):
                replay_job.parse_cell(bad)

    def test_a_failing_window_fails_the_run(self):
        out = os.path.join(self.tmp.name, 'bad')
        os.makedirs(os.path.join(out, 'traces'))
        name = 'A13.1.5_90_1-2'
        with open(os.path.join(out, 'traces', name + '.trace'), 'w') as f:
            f.write('CPA garbage\n')
        with open(os.path.join(out, 'windows.jsonl'), 'w') as f:
            f.write(json.dumps(dict(name=name, cell='A13.1.5', mode='A1B0', e1=90, e2=[1, 2], lines=1,
                                    enum_status=0, seconds=0.0)) + '\n')
        with mock.patch.object(replay_job, 'build', return_value='unused'):
            rc = replay_job.main([out, '1', '--cells', 'A13.1.5', '--lines', '1', '--max-windows', '0',
                                  '--cflags=-O2', '--allow-resume-mismatch'])
        self.assertEqual(rc, 1)
        with open(os.path.join(out, 'summary.json')) as f:
            summary = json.load(f)
        self.assertFalse(summary['ok'])
        self.assertEqual(summary['failed_windows'], [name])

    def test_manifest_refuses_mismatch_and_missing(self):
        out = os.path.join(self.tmp.name, 'mf_miss')
        shutil.copytree(self.out, out)
        os.unlink(os.path.join(out, 'manifest.json'))
        with self.assertRaises(SystemExit):
            replay_job.main([out, '1', *ARGS])
        out2 = os.path.join(self.tmp.name, 'mf_diff')
        shutil.copytree(self.out, out2)
        with self.assertRaises(SystemExit):
            replay_job.main([out2, '1', '--cells', 'A13.1.5', '--min-depth', '9', '--cflags=-O2'])

    def test_unexpected_enum_exit_fails_even_with_zero_lines(self):
        out = os.path.join(self.tmp.name, 'enumfail')
        os.makedirs(os.path.join(out, 'traces'))
        name = 'A13.1.5_90_1-2'
        with open(os.path.join(out, 'windows.jsonl'), 'w') as f:
            f.write(json.dumps(dict(name=name, cell='A13.1.5', mode='A1B0', e1=90, ranges=[[90, 90], [1, 2]],
                                    lines=0, enum_status=1, stop_reason='eof', enum_ok=False,
                                    seconds=0.0)) + '\n')
        with mock.patch.object(replay_job, 'build', return_value='unused'):
            rc = replay_job.main([out, '1', '--cells', 'A13.1.5', '--lines', '1', '--max-windows', '0',
                                  '--cflags=-O2', '--allow-resume-mismatch'])
        self.assertEqual(rc, 1)
        with open(os.path.join(out, 'summary.json')) as f:
            summary = json.load(f)
        self.assertFalse(summary['ok'])
        self.assertEqual(summary['enum_failed_windows'], [name])
        self.assertEqual(summary['failed_windows'], [name])

    def test_sampled_feed_writes_dashboard_files(self):
        run_dir = os.path.join(self.tmp.name, 'feedjob')
        out = os.path.join(run_dir, 'out')
        os.makedirs(out)
        with open(os.path.join(run_dir, 'program.json'), 'w') as f:
            json.dump({'sha': 'a' * 40}, f)
        with mock.patch.object(replay_job, 'build', return_value='unused'):
            rc = replay_job.main([out, '1', '--cells', 'A13.1.5', '--lines', '1', '--max-windows', '0',
                                  '--cflags=-O2'])
        self.assertEqual(rc, 1)  # 0 lines from 0 windows
        with open(os.path.join(run_dir, 'run.json')) as f:
            rj = json.load(f)
        self.assertIs(rj['sampled'], True)
        self.assertEqual(rj['cells'], [['A', 13, 1, 5]])
        with open(os.path.join(run_dir, 'results.jsonl')) as f:
            row = json.loads(f.read().strip())
        self.assertIs(row['sampled'], True)
        self.assertEqual((row['case'], row['t'], row['delta'], row['L']), ('A', 13, 1, 5))
        with open(os.path.join(run_dir, 'stages.json')) as f:
            st = json.load(f)
        self.assertIs(st['sampled'], True)
        self.assertEqual(st['cells_done'], 1)
        self.assertEqual(st['result'], 'FAILED')


@unittest.skipUnless(CC and hasattr(os, 'mkfifo'), 'needs gcc and named pipes (Linux)')
class MinDepth(unittest.TestCase):
    """--min-depth keeps and replays only trace lines for prefixes of that depth or deeper."""

    def test_only_deep_lines_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, 'out')
            rc = replay_job.main([out, '2', '--cells', 'A13.1.5', '--min-depth', '5', '--lines', '40',
                                  '--window-lines', '40', '--max-windows', '40', '--max-sec', '3', '--cflags=-O2'])
            with open(os.path.join(out, 'summary.json')) as f:
                summary = json.load(f)
        self.assertEqual(rc, 0)
        depths = {int(k): v for k, v in summary['total']['depths'].items()}
        self.assertTrue(depths)
        self.assertGreaterEqual(min(depths), 5)
        self.assertEqual(sum(depths.values()), summary['total']['lines'])


@unittest.skipUnless(hasattr(os, 'mkfifo'), 'replay_job.py needs Linux')
class CellFeed(unittest.TestCase):
    """The cell feed of whole runs, read back by the dashboard's own reader. enum_q and the two evaluators
    are stand-ins, so these say nothing about the mathematics, only about what the page is told."""
    CELLS = ('A13.1.4', 'A13.1.5')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_dir = os.path.join(tmp.name, 'job')
        self.out = os.path.join(self.run_dir, 'out')
        os.makedirs(self.out)
        with open(os.path.join(self.run_dir, 'program.json'), 'w') as f:
            json.dump({'sha': 'a' * 40}, f)
        self.during = []                    # what the page showed while each window ran

    def page(self):
        """(the letters of the two cells on the page, the labels of the active cells). d done, f failed, p pending."""
        with mock.patch.multiple(watch_status, TEST_DIR=self.run_dir, TEST_RUN_ID='r', TEST_QUEUE=''):
            got = watch_status._test_run_state()
        row = got['run']['rows'][0]['cells']['A1']
        active = ['%s%d.%d.%d' % (a['case'], a['t'], a['delta'], a['L']) for a in got['work']['active_tasks']]
        return row[2:4], active             # the grid starts at L = 2

    def replay_run(self, bad='', crash='', lines=5):
        def window(exe, out, name, *_a, **_k):
            self.during.append((name.split('_')[0],) + self.page())
            self.agree()
            if crash and name.startswith(crash):
                raise RuntimeError('crash')
            with open(os.path.join(out, 'traces', name + '.trace'), 'w') as f:
                f.write('x\n')
            return 5, 0, 0.1, 'eof'

        def replayed(trace, b1_trace=False):
            self.assertIs(b1_trace, False)
            return 0, dict(lines=5, unconfirmed_kills=int(bool(bad) and os.path.basename(trace).startswith(bad))), ''

        def second(_trace):
            return 0, dict(dict.fromkeys(replay_job.SECOND_SUM, 0), ok=True, lines=5), ''
        with mock.patch.object(replay_job, 'build', return_value='unused'), \
                mock.patch.object(replay_job, 'run_window', side_effect=window), \
                mock.patch.object(replay_job, 'replay', side_effect=replayed), \
                mock.patch.object(replay_job, 'second_eval', side_effect=second):
            return replay_job.main([self.out, '1', '--cells', *self.CELLS, '--lines', str(lines)])

    def files(self):
        with open(os.path.join(self.run_dir, 'stages.json')) as f:
            st = json.load(f)
        try:
            with open(os.path.join(self.run_dir, 'results.jsonl')) as f:
                rows = [json.loads(ln) for ln in f]
        except FileNotFoundError:
            rows = []
        return st, rows

    def agree(self):
        """stages.json and results.jsonl tell the same story, at any moment of a run."""
        st, rows = self.files()
        names = ['%s|%d|%d|%d' % (r['case'], r['t'], r['delta'], r['L']) for r in rows]
        self.assertEqual(len(names), len(set(names)), 'a cell has two rows')
        failed = [n for n, r in zip(names, rows) if r.get('ok') is False]
        self.assertEqual(st['failed_cells'], sorted(failed))
        self.assertEqual(st['cells_done'], len(rows) - len(failed))
        for part in [st, *rows]:
            self.assertIs(part['sampled'], True)
        return st, rows

    def ended(self, done, failed, result):
        st, rows = self.agree()
        self.assertEqual((st['done'], st['failed'], st['result']), (done, failed, result))
        self.assertEqual((st['total'], len(rows)), (done + failed, done + failed))
        self.assertEqual(os.listdir(os.path.join(self.run_dir, 'ckpt')), [])
        return rows

    def test_clean_run(self):
        self.assertEqual(self.replay_run(), 0)
        self.assertEqual(self.during, [('A13.1.4', 'pp', ['A13.1.4']), ('A13.1.5', 'dp', ['A13.1.5'])])
        self.assertEqual(self.page(), ('dd', []))
        for row in self.ended(2, 0, 'PASSED'):
            self.assertNotIn('ok', row)
            self.assertNotIn('failed_windows', row)

    def test_a_failed_cell_is_red_and_counted_as_failed(self):
        self.assertEqual(self.replay_run(bad='A13.1.4'), 1)
        self.assertEqual(self.page(), ('fd', []))
        bad = self.ended(1, 1, 'FAILED')[0]
        self.assertEqual((bad['L'], bad['ok'], bad['failed_window_count']), (4, False, 1))
        self.assertTrue(bad['failed_windows'][0].startswith('A13.1.4_'))

    def test_a_crash_leaves_the_running_cell_active(self):
        with self.assertRaises(RuntimeError):
            self.replay_run(crash='A13.1.5')
        self.assertEqual(os.listdir(os.path.join(self.run_dir, 'ckpt')), ['split_A_13_1_5.json'])
        self.assertEqual(self.page(), ('dp', ['A13.1.5']))
        st, rows = self.agree()
        self.assertEqual((st['now'], st['result'], len(rows)), ('A13.1.5', 'running', 1))
        self.assertEqual(self.replay_run(), 0)                  # and a restart finishes the run
        self.assertEqual(self.page(), ('dd', []))
        self.ended(2, 0, 'PASSED')

    def test_a_restart_writes_one_row_per_cell(self):
        self.assertEqual(self.replay_run(), 0)
        self.during.clear()
        self.assertEqual(self.replay_run(), 0)
        self.assertEqual(self.during, [])                       # every window was already there
        self.assertEqual([r['L'] for r in self.ended(2, 0, 'PASSED')], [4, 5])
        # Asked for more lines, a finished cell runs again: active, not done, and its row is replaced.
        self.assertEqual(self.replay_run(lines=10), 0)
        self.assertEqual(self.during, [('A13.1.4', 'pd', ['A13.1.4']), ('A13.1.5', 'dp', ['A13.1.5'])])
        self.assertEqual([r['lines'] for r in self.ended(2, 0, 'PASSED')], [10, 10])

    def test_a_restart_keeps_a_failed_cell_failed(self):
        self.assertEqual(self.replay_run(bad='A13.1.4'), 1)
        self.assertEqual(self.replay_run(), 1)                  # the bad window is on record
        self.assertEqual(self.page(), ('fd', []))
        self.ended(1, 1, 'FAILED')


class SeedLoading(unittest.TestCase):
    """--seeds FILE: one JSON object per line; malformed seeds are refused, duplicates dropped."""

    def write(self, tmp, lines):
        p = os.path.join(tmp, 'seeds.jsonl')
        with open(p, 'w') as f:
            f.write('\n'.join(lines) + '\n')
        return p

    def test_loads_in_order_and_drops_duplicates(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = self.write(tmp, ['{"cell": "A14.1.5", "E": [90, 886]}', '',
                                 '{"cell": "A14.1.5", "E": [91, 900]}', '{"cell": "A14.1.5", "E": [90, 886]}',
                                 '{"cell": "A14.1.6", "E": [95]}'])
            self.assertEqual(replay_job.load_seeds(p),
                             {'A14.1.5': [[90, 886], [91, 900]], 'A14.1.6': [[95]]})

    def test_refuses_bad_seeds(self):
        for bad in ('{"cell": "A14.1.5", "E": []}', '{"cell": "A14.1.5", "E": [0, 5]}',
                    '{"cell": "A14.1.5", "E": [1.5]}', '{"cell": 5, "E": [3]}', '{"cell": "A14.1.5", "E": ["7"]}'):
            with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit, msg=bad):
                replay_job.load_seeds(self.write(tmp, [bad]))

    def test_window_names_and_ranges(self):
        got = list(replay_job.seed_windows('A14.1.5', [[90, 886, 5012]]))
        self.assertEqual(got, [('A14.1.5_s90-886-5012', [(90, 90), (886, 886), (5012, 5012)])])


class BuildFlags(unittest.TestCase):
    """build() splits --cflags once, checks the words (allowlist and FORBIDDEN, cluster/enum_q_flags.py)
    and passes exactly those words to gcc, so a word hidden from the check cannot reach gcc."""

    def test_refuses_before_gcc(self):
        for bad in ('-O3 -frandom-seed=x\\ @example.rsp',      # one word for shlex, two for gcc
                    '-O3 @example.rsp', '-O3 -frandom-seed=x', '-O3 -DCPC_TEST_HOOKS=1', '-O3 -ffast-math',
                    "-O3 '-march=native'", '-O3 -include x.h'):
            with self.subTest(cflags=bad), tempfile.TemporaryDirectory() as out, \
                    mock.patch.object(replay_job.subprocess, 'run') as run:
                with self.assertRaises(SystemExit) as cm:
                    replay_job.build(out, bad)
                self.assertIn('refusing enum_q build flags', str(cm.exception.code))
                run.assert_not_called()

    def test_passes_the_checked_words(self):
        with tempfile.TemporaryDirectory() as out, mock.patch.object(replay_job.subprocess, 'run') as run:
            replay_job.build(out, ' -O3  -fno-math-errno -march=native ')
        cmd = run.call_args[0][0]
        self.assertEqual(cmd[1:4], ['-O3', '-fno-math-errno', '-march=native'])
        self.assertEqual(cmd[4], '-o')

    def test_compiles_without_include_paths_from_the_environment(self):
        dirty = {'CPATH': '/tmp/evil', 'C_INCLUDE_PATH': '/tmp/evil', 'GCC_EXEC_PREFIX': '/tmp/evil',
                 'LPATH': '/tmp/evil', 'SOME_FUTURE_GCC_PATH': '/tmp/evil'}
        with tempfile.TemporaryDirectory() as out, mock.patch.dict(os.environ, dirty), \
                mock.patch.object(replay_job.subprocess, 'run') as run:
            replay_job.build(out, '-O3 -fno-math-errno')
        env = run.call_args[1]['env']
        self.assertFalse(set(dirty) & set(env), env.keys())
        self.assertLessEqual(set(env), set(replay_job.enum_q_flags.ENV_KEPT))   # an allowlist, not a deny-list
        self.assertEqual(run.call_args[0][0][1:3], ['-O3', '-fno-math-errno'])   # the words are unchanged


@unittest.skipUnless(CC and hasattr(os, 'mkfifo'), 'needs gcc and named pipes (Linux)')
class SeededRun(unittest.TestCase):
    """A seeded window fixes E_1..E_K, runs below it, and replays like any other window."""

    def test_seeded_window_replays_clean(self):
        trace = os.path.join(CUBE, 'testdata', 'second_eval_a13_1_5.trace')
        seed = None
        with open(trace) as f:
            for ln in f:
                p = ln.split()
                if int(p[4]) == 3 and int(p[6]) != 0:            # an alive depth-3 prefix of A13.1.5
                    i = p.index('E')
                    seed = [int(x) for x in p[i + 2:i + 5]]
                    break
        self.assertIsNotNone(seed)
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, 'seeds.jsonl')
            with open(sp, 'w') as f:
                f.write(json.dumps(dict(cell='A13.1.5', E=seed)) + '\n')
            out = os.path.join(tmp, 'out')
            rc = replay_job.main([out, '1', '--cells', 'A13.1.5', '--seeds', sp, '--min-depth', str(len(seed) + 1), '--lines', '20',
                                  '--window-lines', '200', '--max-sec', '20', '--cflags=-O2'])
            with open(os.path.join(out, 'summary.json')) as f:
                summary = json.load(f)
            with open(os.path.join(out, 'windows.jsonl')) as f:
                windows = [json.loads(ln) for ln in f]
        self.assertEqual(rc, 0)
        self.assertEqual([w['name'] for w in windows], ['A13.1.5_s' + '-'.join(map(str, seed))])
        self.assertEqual(windows[0]['ranges'], [[e, e] for e in seed])
        self.assertGreater(summary['total']['lines'], 0)
        self.assertEqual(summary['second_eval']['total']['lines'], summary['total']['lines'])
        depths = {int(k) for k in summary['total']['depths']}
        # enum_q also traces the fixed ancestors (depths 1..K); --min-depth K+1 keeps only what lies below
        self.assertGreaterEqual(min(depths), len(seed) + 1)


if __name__ == '__main__':
    unittest.main()
