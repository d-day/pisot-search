"""The test-only fault hooks (muse-resume/pipeline/fault_hooks.py): a worker that crashes once, a cell
that always fails, and the settings that carry them from a job to the worker.

The crash test is real: it starts a Python process, lets the hook kill it with SIGKILL, and checks that
the process below it died too and that a second start survives. No network, no cloud, no maths packages.

Run: python3 -m unittest analysis.test_fault_hooks -v
"""
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
import unittest.mock

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(REPO, 'cluster'))
import fault_hooks as fh      # noqa: E402
import jobs as J              # noqa: E402


def _alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:                       # a zombie is dead for our purposes
        with open(f'/proc/{pid}/stat') as f:
            return f.read().rsplit(')', 1)[1].split()[0] != 'Z'
    except OSError:
        return False


class Settings(unittest.TestCase):
    def test_off_unless_asked(self):
        self.assertIsNone(fh.crash_after_sec({}))
        self.assertIsNone(fh.fail_cell({}))
        with self.assertRaises(fh.BadFault):             # blank is not "off": only an empty value is
            fh.crash_after_sec({'PISOT_CRASH_AFTER_SEC': ' '})

    def test_good_values(self):
        self.assertEqual(fh.crash_after_sec({'PISOT_CRASH_AFTER_SEC': '90'}), 90)
        self.assertEqual(fh.crash_after_sec({'PISOT_CRASH_AFTER_SEC': '3600'}), 3600)
        self.assertEqual(fh.fail_cell({'PISOT_FAIL_CELL': 'B12.1.4'}), ('B', 12, 1, 4))
        self.assertEqual(fh.fail_cell({'PISOT_FAIL_CELL': 'A9.0.30'}), ('A', 9, 0, 30))

    def test_bad_values_are_refused_not_ignored(self):
        for raw in ('0', '-5', '3601', 'abc', '1.5', '١٢', '01', ' 90', '90 ', '9999'):
            with self.subTest(raw), self.assertRaises(fh.BadFault):
                fh.crash_after_sec({'PISOT_CRASH_AFTER_SEC': raw})
        for raw in ('B12', 'B12.1', 'C12.1.4', 'B12.2.4', 'B012.1.4', 'B12.1.4,B12.1.5', 'b12.1.4', 'B_12_d1_L4', ' B12.1.4'):
            with self.subTest(raw), self.assertRaises(fh.BadFault):
                fh.fail_cell({'PISOT_FAIL_CELL': raw})

    def test_only_the_named_cell_fails(self):
        failing = ('B', 12, 1, 4)
        before = fh.FIRED['fail']
        fh.maybe_fail(('B', 12, 1, 5), failing)
        fh.maybe_fail(('A', 12, 1, 4), failing)
        fh.maybe_fail(('B', 12, 1, 4), None)
        self.assertEqual(fh.FIRED['fail'], before)
        with self.assertRaises(RuntimeError):
            fh.maybe_fail(('B', 12, 1, 4), failing)
        with self.assertRaises(RuntimeError):          # every time, not once
            fh.maybe_fail(['B', 12, 1, 4], failing)
        self.assertEqual(fh.FIRED['fail'], before + 2)

    def test_an_armed_fault_that_never_fired_is_reported(self):
        saved = dict(fh.FIRED)
        self.addCleanup(fh.FIRED.update, saved)
        fh.FIRED['fail'] = 0
        self.assertEqual(fh.unfired(None, None), [])
        self.assertEqual(len(fh.unfired(('B', 12, 1, 4), None)), 1)
        self.assertEqual(len(fh.unfired(None, object())), 1)
        self.assertEqual(len(fh.unfired(('B', 12, 1, 4), object())), 2)
        fh.FIRED['fail'] = 1
        self.assertEqual(fh.unfired(('B', 12, 1, 4), None), [])


class JobSettings(unittest.TestCase):
    """What a job may carry is the same list of values the worker and run.sh accept."""

    def test_the_job_list_and_the_worker_agree(self):
        for name, good, bad in (
                ('PISOT_TEST_CRASH_AFTER_SEC', ('1', '90', '999', '1000', '3599', '3600'), ('0', '3601', '9999', '01', '-1', '')),
                ('PISOT_TEST_FAIL_CELL', ('B12.1.4', 'A1.0.1'), ('B12', 'B12.2.4', 'B12.1.4 ', 'B12.1.4;x'))):
            self.assertIn(name, J.SETTINGS)
            pattern, kind = J.SETTINGS[name]
            self.assertEqual(kind, 'search')
            import re
            for v in good:
                self.assertTrue(re.fullmatch(pattern, v), (name, v))
            for v in bad:
                self.assertFalse(re.fullmatch(pattern, v), (name, v))
        for v in ('1', '90', '3600'):                  # whatever a job may carry, the worker takes
            fh.crash_after_sec({'PISOT_CRASH_AFTER_SEC': v})
        for v in ('3601', '9999'):
            with self.assertRaises(fh.BadFault):
                fh.crash_after_sec({'PISOT_CRASH_AFTER_SEC': v})

    def test_run_sh_hands_each_one_to_the_worker_in_test_runs_only(self):
        with open(os.path.join(REPO, 'cluster', 'node', 'run.sh'), encoding='utf-8') as f:
            sh = f.read()
        start = sh.index('PISOT_TEST_CRASH_AFTER_SEC')
        block = sh[sh.rindex('if [ "$MODE" = speculative ]', 0, start):sh.index('# Flowline 1/4', start)]
        for given, taken in (('PISOT_TEST_CRASH_AFTER_SEC', 'PISOT_CRASH_AFTER_SEC'),
                             ('PISOT_TEST_FAIL_CELL', 'PISOT_FAIL_CELL')):
            self.assertIn(f'export {taken}="${given}"', block)
            # a stray copy in a node's own settings must not reach a proof or ordinary test run
            self.assertRegex(sh, rf'(?m)^unset [^\n]*\b{taken}\b')


class Crash(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def test_marker_names_follow_the_job(self):
        a = fh.marker_path(self.dir, 'job-a')
        self.assertNotEqual(a, fh.marker_path(self.dir, 'job-b'))
        self.assertEqual(os.path.dirname(fh.marker_path(self.dir, '../../etc/x')), self.dir)
        self.assertTrue(fh.marker_path(self.dir, '').endswith('.run'))

    def test_the_timer_crashes_once_and_writes_the_marker_first(self):
        said, died = [], []
        marker = fh.marker_path(self.dir, 'j1')

        def die():
            died.append(os.path.exists(marker))        # the marker must exist before the kill
        t = fh.start_crash_timer(7, marker, die=die, sleep=lambda s: said.append(('slept', s)), say=said.append)
        t.join(5)
        self.assertEqual(died, [True])
        self.assertIn(('slept', 7), said)
        self.assertTrue(any('PISOT_CRASH_AFTER_SEC' in str(m) for m in said))
        again = fh.start_crash_timer(7, marker, die=lambda: died.append('again'), sleep=lambda s: None, say=said.append)
        self.assertIsNone(again)
        self.assertEqual(died, [True])                 # not a second time
        self.assertTrue(any('not again' in str(m) for m in said))

    def test_no_marker_means_no_crash(self):
        died = []
        bad = os.path.join(self.dir, 'missing-folder', 'marker')
        t = fh.start_crash_timer(1, bad, die=lambda: died.append(1), sleep=lambda s: None, say=lambda m: None)
        t.join(5)
        self.assertEqual(died, [])                     # a crash that cannot be remembered would repeat forever

    def test_the_kill_repeats_until_nothing_is_left_below(self):
        seen = []
        rounds = iter([[11, 12], [13], []])
        killed = []
        with unittest.mock.patch.object(fh, 'descendants', lambda pid: next(rounds)):
            fh.die_now(99, kill=lambda p, s: killed.append(p))
        self.assertEqual(killed, [11, 12, 13, 99])      # the late arrival 13 is caught, the worker goes last
        del seen

    def test_descendants_are_found_children_first(self):
        if not os.path.isdir('/proc'):
            self.skipTest('needs /proc')
        code = ('import subprocess,sys,time\n'
                'c=subprocess.Popen([sys.executable,"-c","import subprocess,sys,time;'
                'g=subprocess.Popen([sys.executable,\\"-c\\",\\"import time;time.sleep(60)\\"]);'
                'print(g.pid,flush=True);time.sleep(60)"],stdout=subprocess.PIPE,text=True)\n'
                'print(c.pid,c.stdout.readline().strip(),flush=True)\ntime.sleep(60)\n')
        p = subprocess.Popen([sys.executable, '-c', code], stdout=subprocess.PIPE, text=True)
        try:
            child, grand = (int(x) for x in p.stdout.readline().split())
            self.assertEqual(fh.descendants(p.pid), [grand, child])
        finally:
            for pid in fh.descendants(p.pid) + [p.pid]:
                try:
                    os.kill(pid, signal.SIGKILL)
                except OSError:
                    pass
            p.wait()

    def test_a_real_crash_kills_the_worker_and_what_it_started_and_only_once(self):
        if not os.path.isdir('/proc'):
            self.skipTest('needs /proc')
        script = os.path.join(self.dir, 'fake_worker.py')
        with open(script, 'w') as f:
            f.write(textwrap.dedent(f'''
                import os, subprocess, sys, time
                sys.path.insert(0, {PIPE!r})
                import fault_hooks as fh
                kid = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                print("kid", kid.pid, flush=True)
                fh.start_crash_timer(1, fh.marker_path({self.dir!r}, "j9"))
                time.sleep(8)
                print("survived", flush=True)
                kid.kill()
            '''))
        t0 = time.time()
        p = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=60)
        kid = int([ln for ln in p.stdout.splitlines() if ln.startswith('kid')][0].split()[1])
        self.assertEqual(p.returncode, -signal.SIGKILL, p.stdout + p.stderr)
        self.assertLess(time.time() - t0, 7, 'it crashed on the timer, not by running to the end')
        self.assertNotIn('survived', p.stdout)
        time.sleep(0.3)
        self.assertFalse(_alive(kid), 'the process the worker started was left running')
        self.assertTrue(os.path.exists(fh.marker_path(self.dir, 'j9')))
        p2 = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=60)
        self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)        # the restart finishes the job
        self.assertIn('survived', p2.stdout)
        self.assertIn('not again', p2.stdout)


if __name__ == '__main__':
    unittest.main()
