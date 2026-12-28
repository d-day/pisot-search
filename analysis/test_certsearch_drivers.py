"""Tests for the Rust certificate-search drivers (rust/certsearch/drivers) with stand-in binaries, so no Rust
toolchain is needed: the binary dies with its driver, a crash leaves no cut-off certificate file, the log line
names the binary and its settings, and redo_errors.py follows T14CUTS_ENGINE.

    python3 -m unittest analysis.test_certsearch_drivers -v
"""
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DRIVERS = os.path.join(REPO, 'rust', 'certsearch', 'drivers')
GEN = os.path.join(REPO, 'analysis', 'root_coordinate_cuts', 'gen')
POSIX = os.name == 'posix'


def fake_binary(d, body):
    path = os.path.join(d, 'certsearch')
    with open(path, 'w') as f:
        f.write('#!/bin/bash\n' + textwrap.dedent(body))
    os.chmod(path, 0o755)
    return path


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:                                   # a zombie that nobody reaped counts as dead
        with open('/proc/%d/stat' % pid) as f:
            return f.read().split(')')[-1].split()[0] != 'Z'
    except OSError:
        return True


def wait_for(path, secs=10):
    t = time.time()
    while time.time() - t < secs:
        if os.path.exists(path):
            with open(path) as f:
                text = f.read()
            if text.strip():
                return text.split()
        time.sleep(0.05)
    raise AssertionError('no %s after %s s' % (path, secs))


def wait_dead(pids, secs=10):
    t = time.time()
    while time.time() - t < secs:
        if not any(alive(p) for p in pids):
            return True
        time.sleep(0.05)
    return False


DRIVER_CALLS_BINARY = ("import sys; sys.path.insert(0, %r); import rsbin; "
                       "print(rsbin.call(['x']), flush=True)" % DRIVERS)


@unittest.skipUnless(POSIX, 'needs process groups')
class BinaryDiesWithItsDriver(unittest.TestCase):
    def start(self, d):
        # the stand-in starts a grandchild too, as a shell job would, and writes both pids
        binary = fake_binary(d, """
            sleep 300 &
            echo $$ $! > %s/pids
            wait
        """ % d)
        env = dict(os.environ, CERTSEARCH=binary)
        p = subprocess.Popen([sys.executable, '-c', DRIVER_CALLS_BINARY], env=env, stdout=subprocess.PIPE)
        pids = [int(x) for x in wait_for(os.path.join(d, 'pids'))]
        return p, pids

    def test_sigterm_of_the_driver_kills_the_binary_and_its_children(self):
        with tempfile.TemporaryDirectory() as d:
            p, pids = self.start(d)
            self.assertTrue(all(alive(x) for x in pids))
            p.send_signal(signal.SIGTERM)          # what `pkill -f drive2.py` sends
            p.wait(timeout=10)
            self.assertTrue(wait_dead(pids), 'the binary or its child is still running')

    @unittest.skipUnless(sys.platform.startswith('linux'), 'PR_SET_PDEATHSIG is Linux only')
    def test_sigkill_of_the_driver_kills_the_binary_too(self):
        with tempfile.TemporaryDirectory() as d:
            p, pids = self.start(d)
            p.kill()
            p.wait(timeout=10)
            self.assertTrue(wait_dead(pids[:1]), 'the binary survived the death of its driver')
            subprocess.call(['kill', '-9', str(pids[1])])          # the grandchild of a SIGKILL is left to the OS


@unittest.skipUnless(POSIX, 'needs a shell script as the binary')
class CrashLeavesNothingCutOff(unittest.TestCase):
    def run_job(self, d, module, argv_extra, args, binary_body):
        binary = fake_binary(d, binary_body)
        code = ("import sys, json; sys.argv = ['x', %r]; sys.path.insert(0, %r); import %s as m; "
                "print(json.dumps(m.job(%r)))" % (d, DRIVERS, module, args))
        p = subprocess.run([sys.executable, '-c', code], env=dict(os.environ, CERTSEARCH=binary, T14CUTS_T='14', **argv_extra),
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout.strip().splitlines()[-1])

    def test_root_job_killed_midway_leaves_an_error_record_and_no_certificate_file(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'out')
            os.makedirs(out)
            name = 'root_t14_A0_L5_m0_c00_28_28'
            res = self.run_job(d, 'rs_drive2', {}, ('A0', 5, 0, (0, 0), 28, 28, out, 1000, ()), """
                printf '{"type":"leaf","a":1}\\n{"type":"le' > "$9/root_t14_A0_L5_m0_c00_28_28.jsonl"
                kill -9 $$
            """)
            self.assertIn('certsearch exit', res['err'])
            self.assertEqual((res['excluded'], res['survivors']), ([], {}))      # nothing is claimed
            self.assertTrue(os.path.exists(os.path.join(out, name + '.res.json')))
            self.assertFalse(os.path.exists(os.path.join(out, name + '.jsonl')), 'a cut-off certificate file was kept')

    def test_a_finished_job_keeps_its_files(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'out')
            os.makedirs(out)
            res = self.run_job(d, 'rs_drive2', {}, ('A0', 5, 0, (0, 0), 28, 28, out, 1000, ()), """
                printf '{"type":"leaf","a":1}\\n' > "$9/root_t14_A0_L5_m0_c00_28_28.jsonl"
                echo '{"case":"A0","err":null,"excluded":[[28,28]],"survivors":{},"leaves":1,"solves":1,"sec":0.1}' \\
                  > "$9/root_t14_A0_L5_m0_c00_28_28.res.json"
                echo '{"ok":1}'
            """)
            self.assertIsNone(res['err'])
            self.assertTrue(os.path.exists(os.path.join(out, 'root_t14_A0_L5_m0_c00_28_28.jsonl')))


@unittest.skipUnless(POSIX, 'needs a shell script as the binary')
class RefusalsInTheRetryStatus(unittest.TestCase):
    ERR = "error RuntimeError('empty cell without a certificate: [[1]] A1=8')"
    OUT = {'result': ERR, 'solves': 9, 'stats': {'judged': 4, 'refused': 4, 'refusals': {'the cut is not valid': 4}, 'empty_margin': 3.5e-10}}

    def status(self, d, **env):
        out = os.path.join(d, 'out')
        os.makedirs(out)
        binary = fake_binary(d, "cat <<'EOF'\n%s\nEOF\n" % json.dumps(self.OUT))
        code = ("import sys, json; sys.path.insert(0, %r); import rs_fallback as m; "
                "print(json.dumps(m.job((14, 'A1', 2, 0, (0, 0), 8, %r, []))))" % (DRIVERS, out))
        p = subprocess.run([sys.executable, '-c', code], env=dict(os.environ, CERTSEARCH=binary, T14CUTS_T='14', **env),
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout.strip().splitlines()[-1])['log'][0][1]

    def test_without_the_switch_the_status_is_what_it_always_was(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(self.status(d), self.ERR)

    def test_with_the_switch_a_run_error_also_says_what_the_judge_refused(self):
        with tempfile.TemporaryDirectory() as d:
            st = self.status(d, T14CUTS_FBREFUSALS='1')
            self.assertTrue(st.startswith(self.ERR), st)
            self.assertIn('judge: asked 4, refused 4', st)
            self.assertIn('the cut is not valid', st)
            self.assertIn('largest gap of the last empty cell 3.5e-10', st)


# A stand-in `certsearch one` that behaves like the real binary with CERTSEARCH_DIAG: it writes <OUTFILE>.diag.json next to its
# output file (only when CERTSEARCH_DIAG is set) and prints its result.  $8 is OUTFILE.
DIAG_BINARY = """
    : > "$8"
    if [ -n "$CERTSEARCH_DIAG" ] && [ "$CERTSEARCH_DIAG" != 0 ]; then
      echo '{"version":1,"done":true,"result":"x","events":[{"kind":"empty cell without a certificate","record":{"t":14,"range":[8,8]}},{"kind":"node budget exhausted"}]}' > "$8.diag.json"
    fi
    echo '%s'
"""


@unittest.skipUnless(POSIX, 'needs a shell script as the binary')
class DiagnosticsSidecars(unittest.TestCase):
    ERR = "error RuntimeError('empty cell without a certificate: [[1]] A1=8')"
    ERROR_OUT = {'result': ERR, 'solves': 9, 'stats': {'judged': 4, 'refused': 4, 'refusals': {'the cut is not valid': 4}, 'empty_margin': 3.5e-10}}

    def drive(self, d, driver, result, **env):
        out = os.path.join(d, 'out')
        os.makedirs(out, exist_ok=True)
        out_json = dict(self.ERROR_OUT, result=result) if result != 'excluded' else {'result': 'excluded', 'solves': 3, 'stats': {}}
        binary = fake_binary(d, DIAG_BINARY % json.dumps(out_json).replace("'", "'\\''"))
        if driver == 'rs_fallback':
            call = "m.job((14, 'A1', 2, 0, (0, 0), 8, %r, []))" % out
        else:
            call = "m.job((14, 'A1', 2, 0, (0, 0), 8, %r, [('c5', 'c7')], 500))" % out
        code = "import sys, json; sys.path.insert(0, %r); import %s as m; print(json.dumps(%s))" % (DRIVERS, driver, call)
        p = subprocess.run([sys.executable, '-c', code], env=dict(os.environ, CERTSEARCH=binary, T14CUTS_T='14', **env),
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout.strip().splitlines()[-1]), out

    def files(self, out):
        return sorted(os.listdir(out))

    def kept(self, out):
        return [f for f in self.files(out) if f.startswith(('diag_', 'repro_')) or 'diag' in f]

    def test_off_by_default_no_sidecar_is_kept(self):
        with tempfile.TemporaryDirectory() as d:
            res, out = self.drive(d, 'rs_fallback', self.ERR)
            self.assertEqual(self.kept(out), [])
            self.assertEqual(self.files(out), ['fb_t14_A1_L2_m0_c00_8.res.json'])

    def test_the_retry_driver_keeps_the_sidecar_and_writes_one_reproducer_per_event_that_has_a_record(self):
        with tempfile.TemporaryDirectory() as d:
            res, out = self.drive(d, 'rs_fallback', self.ERR, CERTSEARCH_DIAG='1')
            names = self.files(out)
            self.assertIn('diag_fb_t14_A1_L2_m0_c00_8_c5.json', names)
            self.assertIn('diag_fb_t14_A1_L2_m0_c00_8_c5-c7.json', names)           # one file per attempt of the job, named by its set
            self.assertNotIn('diag_fb_t14_A1_L2_m0_c00_8_none.json', names)         # the first set is the one the root search already tried
            self.assertIn('repro_fb_t14_A1_L2_m0_c00_8_c5_0.json', names)
            self.assertNotIn('repro_fb_t14_A1_L2_m0_c00_8_c5_1.json', names)        # the event without a record has none
            with open(os.path.join(out, 'repro_fb_t14_A1_L2_m0_c00_8_c5_0.json')) as f:
                self.assertEqual(json.load(f), {'t': 14, 'range': [8, 8]})
            self.assertFalse([n for n in names if n.endswith('.tmp.diag.json') or n.endswith('.tmp')])
            self.assertTrue(all(len(x) == 3 for x in res['log']), res['log'])          # the log of the job has the shape it always had
            self.assertEqual(res['log'][0][1], self.ERR)

    def test_an_excluded_attempt_keeps_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            res, out = self.drive(d, 'rs_fallback', 'excluded', CERTSEARCH_DIAG='1')
            self.assertEqual(res['won'], ['c5'])
            self.assertEqual(self.kept(out), [])
            self.assertTrue(os.path.exists(os.path.join(out, 'fb_t14_A1_L2_m0_c00_8.jsonl')))

    def test_diag_zero_is_off(self):
        with tempfile.TemporaryDirectory() as d:
            res, out = self.drive(d, 'rs_fallback', self.ERR, CERTSEARCH_DIAG='0')
            self.assertEqual(self.kept(out), [])

    def test_a_stale_sidecar_is_not_taken_for_the_next_attempt(self):
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, 'out')
            os.makedirs(out)
            with open(os.path.join(out, 'fb_t14_A1_L2_m0_c00_8.tmp.diag.json'), 'w') as f:
                f.write('{"events": [{"record": {"stale": true}}]}')
            binary = fake_binary(d, "cat <<'EOF'\n%s\nEOF\n" % json.dumps(self.ERROR_OUT))        # writes no sidecar of its own
            code = ("import sys, json; sys.path.insert(0, %r); import rs_fallback as m; "
                    "print(json.dumps(m.job((14, 'A1', 2, 0, (0, 0), 8, %r, []))))" % (DRIVERS, out))
            p = subprocess.run([sys.executable, '-c', code], env=dict(os.environ, CERTSEARCH=binary, T14CUTS_T='14', CERTSEARCH_DIAG='1'),
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(self.kept(out), [])

    def test_the_push_driver_keeps_sidecars_and_says_what_the_judge_refused_when_asked(self):
        with tempfile.TemporaryDirectory() as d:
            res, out = self.drive(d, 'rs_push', self.ERR, CERTSEARCH_DIAG='1', T14CUTS_FBREFUSALS='1')
            self.assertIn('diag_fb_t14_A1_L2_m0_c00_8_x_c5-c7.json', self.files(out))
            self.assertIn('repro_fb_t14_A1_L2_m0_c00_8_x_c5-c7_0.json', self.files(out))
            st = res['log'][0][1]
            self.assertTrue(st.startswith(self.ERR), st)
            self.assertIn('judge: asked 4, refused 4', st)
            self.assertIn('largest gap of the last empty cell 3.5e-10', st)
            self.assertEqual(len(res['log'][0]), 4)                 # [set, status, solves, seconds] as before

    def test_the_push_driver_status_is_what_it_was_without_the_switches(self):
        with tempfile.TemporaryDirectory() as d:
            res, out = self.drive(d, 'rs_push', self.ERR)
            self.assertEqual(res['log'][0][1], self.ERR)
            self.assertEqual(self.kept(out), [])


class LogLine(unittest.TestCase):
    def test_names_the_binary_its_hash_and_the_settings(self):
        with tempfile.TemporaryDirectory() as d:
            b = os.path.join(d, 'certsearch')
            with open(b, 'wb') as f:
                f.write(b'binary bytes')
            code = "import sys; sys.path.insert(0, %r); import rsbin; print(rsbin.describe())" % DRIVERS
            env = dict(os.environ, CERTSEARCH=b, CERTSEARCH_SEED='0', T14CUTS_T='14')
            line = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True).stdout
            import hashlib
            self.assertIn(hashlib.sha256(b'binary bytes').hexdigest(), line)
            self.assertIn('CERTSEARCH_SEED=0', line)
            self.assertIn('T14CUTS_T=14', line)
            env['CERTSEARCH'] = os.path.join(d, 'missing')
            line = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True).stdout
            self.assertIn('binary not found', line)


class RedoErrorsFollowsTheEngine(unittest.TestCase):
    STUB = textwrap.dedent("""
        import os
        def job(a):
            case, L, mask, cls, lo, hi, outdir, mx, groups = a
            open(os.path.join(outdir, 'engine.txt'), 'w').write(%r)
            return dict(case=case, L=L, mask=mask, cls=cls, lo=lo, hi=hi, excluded=[], survivors={}, leaves=0,
                        solves=0, sec=0.0, err=None)
    """)

    def run_redo(self, engine, binary=True):
        with tempfile.TemporaryDirectory() as d:
            lib, rs, out = (os.path.join(d, x) for x in ('lib', 'rs', 'out'))
            for x in (lib, rs, out):
                os.makedirs(x)
            # the Rust engine needs all five drivers and a binary that passes its selftest (gen/engine.py)
            drivers = [(os.path.join(lib, 'drive2.py'), self.STUB % 'python'), (os.path.join(rs, 'rs_drive2.py'), self.STUB % 'rust')]
            drivers += [(os.path.join(rs, 'rs_%s.py' % n), '') for n in ('fallback', 'push', 'drive_l2', 'leafdrive')]
            for path, text in drivers:
                with open(path, 'w') as g:
                    g.write(text)
            if binary:
                b = fake_binary(rs, 'echo "linear program: ok"\n')
                with open(b, 'rb') as g:                      # the pin file next to the binary
                    pin = hashlib.sha256(g.read()).hexdigest()
                with open(b + '.sha256', 'w') as g:
                    g.write(pin + '\n')
            with open(os.path.join(out, 'root_t14_A0_L5_m0_c00_1_2.res.json'), 'w') as g:
                json.dump(dict(case='A0', L=5, mask=0, cls=[0, 0], lo=1, hi=2, groups=[], err="RuntimeError('boom')"), g)
            env = dict(os.environ, T14CUTS_RS_DIR=rs)
            env.pop('T14CUTS_ENGINE', None)
            if engine:
                env['T14CUTS_ENGINE'] = engine
            p = subprocess.run([sys.executable, os.path.join(GEN, 'redo_errors.py'), lib, out, '1', '14'], env=env,
                               capture_output=True, text=True)
            marker = os.path.join(out, 'engine.txt')
            if not os.path.exists(marker):
                return p, None
            with open(marker) as g:
                return p, g.read()

    @unittest.skipUnless(POSIX, 'the stand-in binary is a script')
    def test_default_is_rust(self):
        p, used = self.run_redo(None)
        self.assertEqual((p.returncode, used), (0, 'rust'), p.stderr)
        self.assertIn('engine: rust', p.stdout)

    def test_python_when_asked_for(self):
        p, used = self.run_redo('python')
        self.assertEqual((p.returncode, used), (0, 'python'), p.stderr)
        self.assertIn('engine: python', p.stdout)

    @unittest.skipUnless(POSIX, 'the stand-in binary is a script')
    def test_rust_uses_the_rust_driver(self):
        p, used = self.run_redo('rust')
        self.assertEqual((p.returncode, used), (0, 'rust'), p.stderr)
        self.assertIn('engine: rust', p.stdout)

    def test_unknown_engine_is_refused_and_nothing_is_redone(self):
        p, used = self.run_redo('perl')
        self.assertNotEqual(p.returncode, 0)
        self.assertIsNone(used)
        self.assertIn('rust or python', p.stderr)

    def test_the_default_without_a_binary_stops_and_does_not_fall_back_to_python(self):
        p, used = self.run_redo(None, binary=False)
        self.assertNotEqual(p.returncode, 0)
        self.assertIsNone(used)                # neither engine ran
        self.assertIn('no binary', p.stderr)


if __name__ == '__main__':
    unittest.main()
