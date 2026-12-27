"""Checks for run_lean_bundle.sh, the program a Lean job runs on a node.

Run: python3 -m unittest analysis.test_run_lean_bundle -v

A stand-in `lake` plays Lean, so nothing is downloaded and nothing is compiled.
What is checked is what the job system depends on: the exit statuses, the files left in the
output folder, and that Lean's installer is refused unless it has the pinned SHA-256.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, 'run_lean_bundle.sh')

# Plays Lake as the real one behaves: step lines look like "✔ [3/7] Built T", and when Lean itself is killed
# Lake reports it in its output and exits 1, not with the signal's status.
FAKE_LAKE = '''#!/bin/sh
echo "$@" >> "$FAKE_LOG"
if [ "$1" = --version ]; then exit "${FAKE_VERSION_RC:-0}"; fi
if [ "$1" = exe ]; then exit "${FAKE_CACHE_RC:-0}"; fi
echo $$ > "$FAKE_LOG.pid"
echo "✔ [1/2] Built A"
sleep "${FAKE_SLEEP:-0}"
echo "✔ [2/2] Built B"
[ -n "$FAKE_LAKE_MSG" ] && echo "$FAKE_LAKE_MSG"
exit "${FAKE_LAKE_RC:-0}"
'''


@unittest.skipUnless(os.name == 'posix' and shutil.which('bash'), 'needs bash')
class RunLeanBundle(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.t, ignore_errors=True)
        self.proj = os.path.join(self.t, 'bundle', 'lean')
        self.out = os.path.join(self.t, 'out')
        os.makedirs(self.proj)
        os.makedirs(os.path.join(self.t, 'bin'))
        os.makedirs(os.path.join(self.t, 'home'))
        self.write('bundle/lean/lean-toolchain', 'leanprover/lean4:v4.0.0\n')
        self.write('bin/lake', FAKE_LAKE, 0o755)
        self.log = os.path.join(self.t, 'lake.log')

    def write(self, name, text, mode=0o644):
        path = os.path.join(self.t, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w') as f:
            f.write(text)
        os.chmod(path, mode)

    def run_script(self, *targets, lake=True, **env):
        # Without the stand-in, the path loses any folder of this machine that holds a real lake.
        plain = os.pathsep.join(d for d in os.environ['PATH'].split(os.pathsep)
                                if not os.access(os.path.join(d, 'lake'), os.X_OK))
        path = os.path.join(self.t, 'bin') + os.pathsep + os.environ['PATH'] if lake else plain
        e = dict(os.environ, HOME=os.path.join(self.t, 'home'), PATH=path, FAKE_LOG=self.log,
                 LEAN_BUNDLE_PROGRESS_SEC='1', **env)
        return subprocess.run(['bash', SCRIPT, self.proj, self.out, '3', *targets], env=e,
                              capture_output=True, text=True, check=False, timeout=60)

    def result(self):
        with open(os.path.join(self.out, 'result.json')) as f:
            return json.load(f)

    def test_a_good_build_passes_and_leaves_its_record(self):
        p = self.run_script('P1Kit.Cover', 'P1Kit.Other')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.result()['build_rc'], 0)
        with open(self.log) as f:
            self.assertEqual(f.read().splitlines(), ['--version', 'build --log-level=error P1Kit.Cover P1Kit.Other'])
        with open(os.path.join(self.out, 'progress.log')) as f:
            self.assertIn('the build finished', f.read())

    def test_progress_is_written_while_it_runs(self):
        p = self.run_script(FAKE_SLEEP='3')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        with open(os.path.join(self.out, 'progress.log')) as f:
            text = f.read()
        self.assertIn('running for', text)
        self.assertIn('[1/2] Built A', text)       # the step Lake had reached, read from its real format

    def test_a_lean_error_is_a_failed_check_but_a_kill_or_a_download_is_tried_again(self):
        self.assertEqual(self.run_script(FAKE_LAKE_RC='1', FAKE_LAKE_MSG='error: type mismatch').returncode, 3)
        # Lake exits 1 when it is Lean that was killed, so the status alone would look like a Lean error.
        self.assertEqual(self.run_script(FAKE_LAKE_RC='1', FAKE_LAKE_MSG='error: Lean exited with code 137').returncode, 1)
        self.assertEqual(self.run_script(FAKE_LAKE_RC='137').returncode, 1)
        self.assertEqual(self.run_script(FAKE_LAKE_RC='1',
                                         FAKE_LAKE_MSG="fatal: unable to access 'https://x/': Could not resolve host").returncode, 1)

    def test_a_toolchain_that_cannot_be_fetched_is_tried_again(self):
        p = self.run_script(FAKE_VERSION_RC='1')
        self.assertEqual(p.returncode, 1)
        with open(self.log) as f:
            self.assertNotIn('build', f.read())             # it never got as far as building

    def test_it_stops_when_asked_and_leaves_no_build_running(self):
        import signal
        import time
        e = dict(os.environ, HOME=os.path.join(self.t, 'home'), PATH=os.path.join(self.t, 'bin') + os.pathsep + os.environ['PATH'],
                 FAKE_LOG=self.log, FAKE_SLEEP='60', LEAN_BUNDLE_PROGRESS_SEC='1')
        proc = subprocess.Popen(['bash', SCRIPT, self.proj, self.out, '3'], env=e, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(lambda: os.killpg(proc.pid, signal.SIGKILL) if proc.poll() is None else None)
        end = time.time() + 20
        while not os.path.exists(self.log + '.pid') and time.time() < end:
            time.sleep(0.1)
        with open(self.log + '.pid') as f:
            lake_pid = int(f.read())
        proc.send_signal(signal.SIGTERM)
        self.assertEqual(proc.wait(timeout=20), 143)
        with self.assertRaises(ProcessLookupError):
            os.kill(lake_pid, 0)

    def test_the_bundles_own_check_decides_the_end(self):
        for rc, want in ((0, 0), (3, 3), (4, 4), (7, 1)):
            with self.subTest(rc):
                self.write('bundle/lean/job_check.sh', f'echo checked >> "$1/check.log"\nexit {rc}\n')
                self.assertEqual(self.run_script().returncode, want)
        with open(os.path.join(self.out, 'check.log')) as f:
            self.assertEqual(f.read().count('checked'), 4)

    def test_the_mathlib_cache_is_fetched_only_for_a_project_that_uses_it(self):
        self.assertEqual(self.run_script().returncode, 0)
        with open(self.log) as f:
            self.assertNotIn('exe cache get', f.read())
        self.write('bundle/lean/lake-manifest.json', '{"packages": [{"name": "mathlib"}]}\n')
        os.remove(self.log)
        self.assertEqual(self.run_script().returncode, 0)
        with open(self.log) as f:
            self.assertEqual(f.read().splitlines()[:2], ['--version', 'exe cache get'])
        self.assertEqual(self.run_script(FAKE_CACHE_RC='1').returncode, 1)        # not compiled from source instead

    def test_it_refuses_a_bundle_that_is_not_a_lean_project(self):
        os.remove(os.path.join(self.proj, 'lean-toolchain'))
        self.assertEqual(self.run_script().returncode, 1)
        self.assertEqual(subprocess.run(['bash', SCRIPT], capture_output=True, check=False).returncode, 2)

    def test_an_installer_with_the_wrong_hash_is_not_run(self):
        fake = os.path.join(self.t, 'elan.tgz')
        with open(fake, 'wb') as f:
            f.write(b'not the pinned release')
        witness = os.path.join(self.t, 'ran')
        # Even if it were a real archive, nothing in it may run: the check comes first.
        self.write('payload/elan-init', f'#!/bin/sh\ntouch "{witness}"\n', 0o755)
        subprocess.run(['tar', '-czf', fake, '-C', os.path.join(self.t, 'payload'), 'elan-init'], check=True)
        p = self.run_script(lake=False, LEAN_BUNDLE_ELAN_URL='file://' + fake)
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn('does not match its pinned SHA-256', p.stdout)
        self.assertFalse(os.path.exists(witness))


if __name__ == '__main__':
    unittest.main()
