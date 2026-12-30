"""Tests for PISOT_TEST_PROFILE in check_run.py: python3 -m unittest discover -s analysis -p test_check_profile.py"""
import json
import os
import pstats
import signal
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PIPE = os.path.join(os.path.dirname(HERE), 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
import check_profile as cp  # noqa: E402
import check_run  # noqa: E402

SAMPLE = os.path.join('analysis', 'survivor_budgets', 'easy_sample_2026-12-26.jsonl')


class Queue:
    def __init__(self):
        self.items = []

    def put(self, x):
        self.items.append(x)


class Setting(unittest.TestCase):
    def test_values(self):
        self.assertFalse(cp.profile_from({}))
        self.assertFalse(cp.profile_from({'PISOT_TEST_PROFILE': '0'}))
        self.assertTrue(cp.profile_from({'PISOT_TEST_PROFILE': '1'}))
        self.assertIs(check_run.profile_from, cp.profile_from)
        for bad in ('2', 'yes', 'true'):
            with self.assertRaises(SystemExit):
                cp.profile_from({'PISOT_TEST_PROFILE': bad})

    def test_setting_is_known_to_jobs(self):
        sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'cluster'))
        import jobs
        self.assertEqual(jobs.SETTINGS['PISOT_TEST_PROFILE'], ('[01]', ('survivors', 'program')))


class Stats(unittest.TestCase):
    def test_short_paths(self):
        self.assertEqual(cp._short('C:\\Users\\x\\repo\\analysis\\astra\\verify.py'), 'astra/verify.py')
        self.assertEqual(cp._short('/home/u/repo/analysis/astra/verify.py'), 'astra/verify.py')
        self.assertEqual(cp._short('~'), '~')
        self.assertEqual(cp._short('<string>'), '<string>')

    def fake(self, seconds):
        return {('b/x.py', 1, 'f'): (1, 1, seconds, seconds * 2, {}),
                ('b/y.py', 2, 'g'): (3, 3, 1.0, 1.0, {('b/x.py', 1, 'f'): (3, 3, 1.0, 1.0)})}

    def test_profiles_add_up_and_write(self):
        with tempfile.TemporaryDirectory() as d:
            pr = cp.Profiles(d)
            pr.write()                                       # nothing yet: no folder
            self.assertFalse(os.path.exists(os.path.join(d, 'profile')))
            pr.add(('A', 12, 1, 3), self.fake(1.0))
            pr.add(('A', 12, 1, 3), self.fake(2.0))
            pr.add(('B', 13, 0, 4), self.fake(4.0))
            pr.add(('B', 13, 0, 4), None)                    # a survivor with no walk adds nothing
            self.assertEqual(pr.n, 3)
            pr.write()
            names = sorted(os.listdir(os.path.join(d, 'profile')))
            self.assertEqual(names, ['A12_d1_L3.pstats', 'B13_d0_L4.pstats', 'report.txt', 'total.pstats'])
            total = pstats.Stats(os.path.join(d, 'profile', 'total.pstats')).stats
            self.assertAlmostEqual(total[('b/x.py', 1, 'f')][2], 7.0)
            self.assertEqual(total[('b/y.py', 2, 'g')][1], 9)
            cell = pstats.Stats(os.path.join(d, 'profile', 'A12_d1_L3.pstats')).stats
            self.assertAlmostEqual(cell[('b/x.py', 1, 'f')][2], 3.0)
            with open(os.path.join(d, 'profile', 'report.txt')) as f:
                text = f.read()
            self.assertIn('3 survivors in 2 cells', text)
            self.assertIn('read the shares', text)
            self.assertIn('by tottime', text)
            self.assertIn('by cumulative', text)
            self.assertIn('b/x.py:1(f)', text)
            self.assertNotIn(d, text)

    def test_write_is_paced(self):
        with tempfile.TemporaryDirectory() as d:
            pr = cp.Profiles(d)
            pr.add(('A', 12, 1, 3), self.fake(1.0))
            pr.last = 0
            pr.maybe_write()
            self.assertTrue(os.path.exists(os.path.join(d, 'profile', 'total.pstats')))
            os.remove(os.path.join(d, 'profile', 'total.pstats'))
            pr.add(('A', 12, 1, 3), self.fake(1.0))
            pr.maybe_write()                                 # written just now: waits
            self.assertFalse(os.path.exists(os.path.join(d, 'profile', 'total.pstats')))


class OneSurvivor(unittest.TestCase):
    """_init_child and _check run in this process, as a pool worker would.
    Needs sympy and mpmath (cluster/requirements.txt); skipped with a message if not."""

    def setUp(self):
        try:
            import pisot_solver
        except ImportError as e:
            self.skipTest(f'the verifier needs sympy and mpmath: {e}')
        self.solver = pisot_solver
        self.saved = {n: getattr(pisot_solver, n, None) for n in ('_lll_certify', '_astra_attempt')}
        self.signals = {n: signal.getsignal(getattr(signal, n)) for n in ('SIGTERM', 'SIGINT')}
        self.addCleanup(self.restore)
        items = check_run.load_survivors(os.path.join(os.path.dirname(HERE), SAMPLE), per_cell=1)
        self.item = items[0]
        self.caps = {'A': 2000, 'B': 2000}

    def restore(self):
        for n, f in self.saved.items():
            if f is not None:
                setattr(self.solver, n, f)
        for n, h in self.signals.items():
            signal.signal(getattr(signal, n), h)
        check_run._child.clear()

    def run_one(self, profile):
        q = Queue()
        check_run._init_child(q, profile)
        res = check_run._check(0, self.item, 1000000, 2000, self.caps)
        return res, q

    def test_off_adds_nothing(self):
        res, q = self.run_one(False)
        self.assertNotIn('profile', res)
        self.assertEqual(res['status'], 'EMPTY')
        self.assertIn((0, 'walk'), q.items)

    def test_on_returns_stats_and_the_same_answer(self):
        plain, _ = self.run_one(False)
        self.restore()
        res, _ = self.run_one(True)
        prof = res.pop('profile')
        self.assertTrue(prof)
        for k, v in prof.items():
            self.assertEqual(len(k), 3)
            self.assertLessEqual(k[0].replace('\\', '/').count('/'), 1)
            self.assertEqual(len(v), 5)
        self.assertTrue(any(k[0].endswith('astra/verify.py') for k in prof))
        json.dumps(res)                                      # survivors.jsonl can take what is left
        for key in ('status', 'method', 'bb_nodes', 'leaves', 'prefixes', 'stage_sec'):
            self.assertEqual(res.get(key) if key != 'stage_sec' else sorted(res[key]),
                             plain.get(key) if key != 'stage_sec' else sorted(plain[key]))


class WholeRun(unittest.TestCase):
    """check_run.py as a node starts it, on three survivors from two cells."""

    def setUp(self):
        try:
            import pisot_solver  # noqa: F401
        except ImportError as e:
            self.skipTest(f'the verifier needs sympy and mpmath: {e}')
        import subprocess
        self.subprocess = subprocess
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        items = check_run.load_survivors(os.path.join(os.path.dirname(HERE), SAMPLE), per_cell=2)[:3]
        self.survivors = os.path.join(self.tmp, 'few.jsonl')
        with open(self.survivors, 'w') as f:
            for it in items:
                f.write(json.dumps({k: it[k] for k in ('case', 't', 'delta', 'L', 'Q')} | {'status': 'EMPTY'}) + '\n')
        self.cells = {check_run.cell_of(it) for it in items}
        self.run_id = 'profile-test-1'
        self.dir = os.path.join(self.tmp, 'data', 'speculative', self.run_id)

    def run_it(self, **env):
        about = self.subprocess.run(
            [sys.executable, os.path.join(os.path.dirname(HERE), 'cluster', 'run_about.py'), '--id', self.run_id,
             '--what', 'A few saved candidates are checked again by the final check.',
             '--learn', 'Which parts of the short walk take the most time, so that the next speed-up goes where it helps.',
             '--series', 'This test stands alone and has no follow-up run.'],
            stdout=self.subprocess.PIPE, text=True, check=True).stdout.strip().split('=', 1)[1]
        e = {k: v for k, v in os.environ.items() if not k.startswith('PISOT_TEST_')}
        e.update(PISOT_TEST_ABOUT=about, **env)
        p = self.subprocess.run([sys.executable, os.path.join(PIPE, 'check_run.py'), '--test-run', self.run_id,
                                 '--run-dir', self.dir, '--survivors', self.survivors, '--workers', '2'],
                                env=e, stdout=self.subprocess.PIPE, stderr=self.subprocess.STDOUT, text=True,
                                timeout=240)
        self.assertEqual(p.returncode, 0, p.stdout)
        return p.stdout

    def lines(self, name):
        with open(os.path.join(self.dir, name)) as f:
            return [json.loads(line) for line in f if line.strip()]

    def test_off_writes_no_profile(self):
        self.run_it()
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'profile')))
        with open(os.path.join(self.dir, 'run.json')) as f:
            self.assertFalse(json.load(f)['profile'])

    def test_on_writes_profile_and_keeps_answers_clean(self):
        self.run_it(PISOT_TEST_PROFILE='1')
        with open(os.path.join(self.dir, 'run.json')) as f:
            self.assertTrue(json.load(f)['profile'])
        rows = self.lines('survivors.jsonl')
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r['status'] == 'EMPTY' and 'profile' not in r for r in rows))
        names = os.listdir(os.path.join(self.dir, 'profile'))
        self.assertIn('total.pstats', names)
        self.assertIn('report.txt', names)
        self.assertEqual(len([n for n in names if n[0] in 'AB' and n.endswith('.pstats')]), len(self.cells))
        with open(os.path.join(self.dir, 'profile', 'report.txt')) as f:
            text = f.read()
        self.assertIn('3 survivors', text)
        self.assertIn('astra/verify.py', text)
        self.assertNotIn(self.tmp, text)


if __name__ == '__main__':
    unittest.main()
