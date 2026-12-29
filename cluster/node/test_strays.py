"""Tests for cluster/node/strays.py: finding searches that were started outside the harness.

Run on Linux/WSL:  python3 -m unittest cluster.node.test_strays -v

Most tests use a fake /proc folder, so nothing real is started. The last class starts one
harmless sleeping process and finds it in the real /proc.
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import strays as S  # noqa: E402


class FakeProc:
    """A /proc folder with a few processes in it."""

    def __init__(self):
        self.dir = tempfile.mkdtemp()
        self.pid = 100

    def add(self, argv, ppid=1, uid=1000, pid=None):
        pid = pid or self.pid
        self.pid = max(self.pid, pid) + 1
        d = os.path.join(self.dir, str(pid))
        os.makedirs(d)
        with open(os.path.join(d, 'status'), 'w') as f:
            f.write(f'Name:\tx\nPPid:\t{ppid}\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\n')
        with open(os.path.join(d, 'cmdline'), 'wb') as f:
            f.write(b'\0'.join(a.encode() for a in argv) + b'\0')
        return pid

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Reading(unittest.TestCase):
    def test_which_command_lines_are_searches(self):
        for argv, want in (
                (['python3', '-u', 'worker.py', '--t-min', '12'], 'worker.py'),
                (['/usr/bin/python3', '/opt/pisot/src/muse-resume/pipeline/check_run.py'], 'check_run.py'),
                (['python3.12', '-u', '/x/certcheck_run.py'], 'certcheck_run.py'),
                (['python3', '/x/recheck_run.py'], 'recheck_run.py'),
                (['python3', '-u', '/x/program_job.py'], 'program_job.py'),
                (['./enum_q', '12', '1', '7'], 'enum_q'),
                (['grep', '-r', 'worker.py'], None),
                (['bash', 'run.sh'], None),
                (['vim', 'worker.py'], None),
                (['python3', '-m', 'unittest'], None),
                (['python3', '-c', 'import worker.py'], None),
                (['python3'], None)):
            self.assertEqual(S.script_of(argv), want, argv)

    def test_the_test_run_id(self):
        self.assertEqual(S.test_run_of(['python3', 'worker.py', '--test-run', 'bench-1', '--x']), 'bench-1')
        self.assertEqual(S.test_run_of(['python3', 'worker.py', '--test-run=bench-2']), 'bench-2')
        self.assertIsNone(S.test_run_of(['python3', 'worker.py', '--t-min', '1']))
        self.assertIsNone(S.test_run_of(['python3', 'worker.py', '--test-run']))

    def test_unreadable_or_missing_proc_is_empty(self):
        self.assertEqual(S.processes('/no/such/folder'), [])


class Finding(unittest.TestCase):
    def setUp(self):
        self.fp = FakeProc()
        self.addCleanup(self.fp.close)
        # run.sh (pid 50) started by the service, and the strays.py it runs (pid 51)
        self.runsh = self.fp.add(['bash', 'run.sh'], ppid=1, pid=50)
        self.me = self.fp.add(['python3', 'strays.py', '--run-id', 'a'], ppid=self.runsh, pid=51)

    def find(self, run_id=None):
        return S.find(S.processes(self.fp.dir), self.me, run_id)

    def test_a_copy_of_the_same_run_is_found(self):
        pid = self.fp.add(['python3', '-u', 'worker.py', '--test-run', 'a'])
        [s] = self.find('a')
        self.assertEqual((s['pid'], s['script'], s['run_id'], s['uid']), (pid, 'worker.py', 'a', 1000))

    def test_another_run_is_not_a_copy(self):
        self.fp.add(['python3', '-u', 'worker.py', '--test-run', 'b'])
        self.assertEqual(self.find('a'), [])

    def test_a_proof_worker_is_never_a_copy_of_a_test_run(self):
        self.fp.add(['python3', '-u', 'worker.py', '--t-min', '12'])
        self.assertEqual(self.find('a'), [])

    def test_any_search_sees_every_kind(self):
        self.fp.add(['python3', '-u', 'worker.py', '--t-min', '12'])
        self.fp.add(['./enum_q', '1'])
        self.fp.add(['python3', 'check_run.py', '--test-run', 'z'])
        self.fp.add(['bash', 'something.sh'])
        self.assertEqual([s['script'] for s in self.find()], ['worker.py', 'enum_q', 'check_run.py'])

    def test_the_callers_own_tree_is_left_out(self):
        # a worker that is this very run's ancestor, as when a job's run.sh restarts itself
        parent = self.fp.add(['python3', '-u', 'worker.py', '--test-run', 'a'], pid=40)
        self.fp.add(['bash', 'inner.sh'], ppid=parent, pid=41)
        me = self.fp.add(['python3', 'strays.py'], ppid=41, pid=42)
        self.assertEqual(S.find(S.processes(self.fp.dir), me, 'a'), [])
        self.assertEqual(S.find(S.processes(self.fp.dir), self.me, 'a')[0]['pid'], 40)

    def test_program_job_run_dir_matches_run_id(self):
        """Regression (SM-BUG-29): strays.py --run-id must detect stray program_job.py via --run-dir."""
        pid = self.fp.add(['python3', '-u', 'program_job.py', '--run-dir', '/var/lib/pisot/data/speculative/prog-1'])
        found = self.find('prog-1')
        self.assertEqual([s['pid'] for s in found], [pid])
        self.assertEqual(self.find('other-run'), [])


class Command(unittest.TestCase):
    def setUp(self):
        self.fp = FakeProc()
        self.addCleanup(self.fp.close)
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.log = os.path.join(self.tmp, 'stray_guard.log')
        self.me = self.fp.add(['python3', 'strays.py'], pid=51)

    def run_main(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = S.main(['--proc', self.fp.dir, '--me', str(self.me), *args])
        return rc, out.getvalue()

    def test_nothing_found_is_0_and_logs_nothing(self):
        rc, out = self.run_main('--run-id', 'a', '--log', self.log)
        self.assertEqual((rc, out), (0, ''))
        self.assertFalse(os.path.exists(self.log))

    def test_found_is_1_prints_a_line_and_logs_one(self):
        pid = self.fp.add(['python3', '-u', 'worker.py', '--test-run', 'a'], uid=1234)
        rc, out = self.run_main('--run-id', 'a', '--where', 'run', '--log', self.log)
        self.assertEqual(rc, 1)
        self.assertEqual(out.strip(), f'pid={pid} uid=1234 worker.py --test-run a')
        with open(self.log) as f:
            [line] = [json.loads(x) for x in f]
        self.assertEqual((line['where'], line['run_id'], line['strays'][0]['pid']), ('run', 'a', pid))
        self.run_main('--run-id', 'a', '--log', self.log)
        with open(self.log) as f:
            self.assertEqual(len(f.readlines()), 2)      # each find is one line

    def test_secrets_on_the_command_line_are_never_printed_or_logged(self):
        self.fp.add(['python3', '-u', 'worker.py', '--test-run', 'a', '--token', 'SEKRIT-123'])
        rc, out = self.run_main('--any-search', '--log', self.log)
        with open(self.log) as f:
            text = f.read()
        self.assertEqual(rc, 1)
        self.assertNotIn('SEKRIT', out + text)
        self.assertNotIn('--token', out + text)

    def test_bad_usage_is_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for args in ([], ['--run-id', 'a', '--any-search']):
                with self.assertRaises(SystemExit) as cm:
                    S.main(args)
                self.assertEqual(cm.exception.code, 2)

    def test_an_unwritable_log_does_not_hide_the_find(self):
        self.fp.add(['python3', '-u', 'worker.py', '--test-run', 'a'])
        with contextlib.redirect_stderr(io.StringIO()):
            rc, _ = self.run_main('--run-id', 'a', '--log', '/no/such/folder/x.log')
        self.assertEqual(rc, 1)


@unittest.skipUnless(os.path.isdir('/proc/self'), 'needs a real /proc')
class RealProc(unittest.TestCase):
    """One sleeping process named like a worker, found in the real process table."""

    def test_found_while_it_runs_and_not_after(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        script = os.path.join(tmp, 'worker.py')
        with open(script, 'w') as f:
            f.write('import time\ntime.sleep(120)\n')
        run_id = f'strays-test-{os.getpid()}'
        p = subprocess.Popen([sys.executable, '-u', script, '--test-run', run_id])
        self.addCleanup(p.kill)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = S.main(['--run-id', run_id])
        self.assertEqual(rc, 1, out.getvalue())
        self.assertIn(f'pid={p.pid} ', out.getvalue())
        p.kill()
        p.wait()
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(S.main(['--run-id', run_id]), 0)

    def test_the_command_line_tool_exits_with_the_same_status(self):
        here = os.path.dirname(os.path.abspath(__file__))
        p = subprocess.run([sys.executable, os.path.join(here, 'strays.py'), '--run-id', 'no-such-run-xyz'],
                           capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout), (0, ''))
        p = subprocess.run([sys.executable, os.path.join(here, 'strays.py')], capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)


if __name__ == '__main__':
    unittest.main()
