"""Progress lines of a running enum_q (ENUM_Q_HEARTBEAT_SEC): python3 -m unittest analysis.test_enum_heartbeat

They are measurement only. Checked here: enum_q's answer and final stderr are the same with them
on and off; q_search passes them to the log while enum_q runs and keeps them out of the stderr it
stores and parses; timeouts and failures raise what they did before.
"""
import contextlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from fractions import Fraction
from unittest import mock

PIPE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)

import q_search  # noqa: E402

CC = shutil.which('gcc') or shutil.which('cc')
HB = q_search.HEARTBEAT_ENV
LINE = re.compile(r'HEARTBEAT t=(\d+) L=(\d+) elapsed=(\d+\.\d) nodes=(\d+) nps=(\d+) level=(\d+) E=(\d+(?:,\d+){0,5})')
# An enum_q stand-in. It prints progress lines only when it is told to, like the real one.
FAKE = r'''
import os, sys, time
hb = float(os.environ.get('ENUM_Q_HEARTBEAT_SEC') or 0) > 0
def beat(n):
    if hb:
        sys.stderr.write(f'HEARTBEAT t=5 L=3 elapsed={n}.0 nodes={n}000 nps=1000 level=3 E=7,{n},2\n'); sys.stderr.flush()
beat(1)
gate = os.environ.get('FAKE_GATE')
if gate and hb:                      # go on only once the first line has reached the log
    end = time.time() + 30
    while not os.path.exists(gate):
        if time.time() > end: sys.exit(9)
        time.sleep(0.01)
if os.environ.get('FAKE_SLEEP'):
    time.sleep(float(os.environ['FAKE_SLEEP']))
if os.environ.get('FAKE_FAIL'):
    sys.stderr.write('enum_q: something broke\n'); beat(2); sys.exit(3)
if os.environ.get('FAKE_LINES'):
    print(os.environ['FAKE_LINES'])
beat(2)
npre = (len(sys.argv) - 5) // 2
sys.stderr.write(f't=5 L=3 ceiling=9.0 mode=4 solutions=0 nodes_total=4321 elapsed=2 nodes: 1 4320 npre={npre} nodes_owned: 1 4320\n')
if os.environ.get('FAKE_CURSOR'):
    sys.stderr.write('RESUME_CURSOR 7 2 2\n')
'''


def without_time(stderr):
    return re.sub(r' elapsed=\d+ ', ' ', stderr)


@unittest.skipUnless(CC, 'needs a C compiler')
class EnumQ(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.exe = os.path.join(cls.tmp.name, 'enum_q')
        subprocess.run([CC, '-O2', '-o', cls.exe, os.path.join(PIPE, 'enum_q.c'), '-lm'], check=True)

    def run_q(self, args, heartbeat=None, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
        full.update(env, **({} if heartbeat is None else {HB: heartbeat}))
        p = subprocess.run([self.exe, *args.split()], env=full, capture_output=True, text=True, timeout=120)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout, p.stderr

    def test_same_answer_and_final_line(self):
        for args, env in (('2 3 8 1', {}), ('3 4 12 1', {}), ('4 3 16 1', {}), ('5 3 20 1', {}),
                          ('5 3 20 1', {'ENUM_Q_MODE': 'B1'}), ('5 3 20 1', {'ENUM_Q_MODE': 'A1B0'}),
                          ('5 3 20 1 39 39 1 200 1 0 1 0', {}), ('5 3 20 1', {'ENUM_Q_RESUME': '39,188,300'})):
            with self.subTest(args=args, env=env):
                out, err = self.run_q(args, **env)
                self.assertNotIn('HEARTBEAT', err)
                self.assertIn('nodes_total=', err)
                for off in ('', '0', '-1'):
                    self.assertEqual((out, without_time(err)),
                                     (lambda o, e: (o, without_time(e)))(*self.run_q(args, off, **env)))
                out2, err2 = self.run_q(args, '0.001', **env)
                self.assertEqual(out2, out)
                kept = ''.join(x for x in err2.splitlines(True) if not x.startswith('HEARTBEAT '))
                self.assertEqual(without_time(kept), without_time(err))

    def test_the_lines(self):
        _, err = self.run_q('5 3 20 1', '0.001')
        beats = [x for x in err.splitlines() if x.startswith('HEARTBEAT')]
        self.assertGreaterEqual(len(beats), 2)
        got = [LINE.fullmatch(x) for x in beats]
        self.assertTrue(all(got), beats)
        self.assertEqual({(m[1], m[2]) for m in got}, {('5', '3')})
        nodes = [int(m[4]) for m in got]
        self.assertEqual(nodes, sorted(nodes))
        self.assertGreater(nodes[0], 0)
        self.assertLessEqual(nodes[-1], int(re.search(r'nodes_total=(\d+)', err)[1]))
        where = [[int(x) for x in m[7].split(',')] for m in got]
        self.assertEqual(where, sorted(where))              # the search walks the prefixes in order
        self.assertEqual([len(w) for w in where], [min(int(m[6]), 6) for m in got])
        # A long interval is honoured: this search takes well under a minute.
        self.assertNotIn('HEARTBEAT', self.run_q('5 3 20 1', '60')[1])

    def test_through_q_search(self):
        """The same piece through _run_enum_q, with the real program, on and off."""
        got = {}
        for hb in ('0', '0.001'):
            log = io.StringIO()
            with mock.patch.dict(os.environ, {HB: hb}), mock.patch.object(q_search, 'ENUM_Q', self.exe), \
                    contextlib.redirect_stdout(log):
                lines, err, nodes, cursor = q_search._run_enum_q(
                    5, 3, Fraction(20), 120, [[30, 45], [1, None], [1, None], [1, None]], name='B5.1.3 piece=x')
            got[hb] = (lines, without_time(err), nodes, cursor)
            self.assertEqual('HEARTBEAT B5.1.3 piece=x t=5 L=3 ' in log.getvalue(), hb != '0')
        self.assertEqual(got['0'], got['0.001'])
        self.assertGreater(got['0'][2], 0)


@unittest.skipUnless(os.name == 'posix', 'the stand-in is a #! script')
class QSearch(unittest.TestCase):
    SPEC = [[7, 7], [1, 40], [1, None], [1, None]]

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.exe = os.path.join(self.tmp, 'enum_q')
        with open(self.exe, 'w') as f:
            f.write(f'#!{sys.executable}\n' + FAKE)
        os.chmod(self.exe, 0o755)
        for p in (mock.patch.object(q_search, 'ENUM_Q', self.exe),
                  mock.patch.object(q_search, 'CKPT_DIR', os.path.join(self.tmp, 'ck')),
                  mock.patch.dict(os.environ)):
            p.start()
            self.addCleanup(p.stop)
        for k in [k for k in os.environ if k.startswith(('ENUM_Q_', 'FAKE_'))]:
            del os.environ[k]

    def call(self, fn, heartbeat, **env):
        """(result or exception, what was logged)"""
        log = io.StringIO()
        with mock.patch.dict(os.environ, {**env, **({HB: heartbeat} if heartbeat else {})}), \
                contextlib.redirect_stdout(log):
            try:
                return fn(), log.getvalue()
            except Exception as e:
                return e, log.getvalue()

    def enum(self, timeout=60, **kw):
        return lambda: q_search._run_enum_q(5, 3, Fraction(9), timeout, self.SPEC, mode='B1', **kw)

    def test_result_is_the_same_and_the_lines_are_logged(self):
        env = {'FAKE_LINES': '3 -7 2\n3 -7 3', 'FAKE_CURSOR': '1'}
        off, log_off = self.call(self.enum(), None, **env)
        on, log_on = self.call(self.enum(name='B5.1.3 piece=ab'), '5', **env)
        self.assertEqual(off, on)
        lines, err, nodes, cursor = on
        self.assertEqual((lines, nodes, cursor), (['3 -7 2', '3 -7 3'], 4321, [7, 2, 2]))
        self.assertIn('npre=4', err)                          # what the prefix check reads
        self.assertNotIn('HEARTBEAT', err)
        self.assertEqual(log_off, '')
        self.assertEqual(log_on, ''.join(
            f'HEARTBEAT B5.1.3 piece=ab t=5 L=3 elapsed={n}.0 nodes={n}000 nps=1000 level=3 E=7,{n},2\n' for n in (1, 2)))

    def test_lines_arrive_while_the_child_runs(self):
        gate = os.path.join(self.tmp, 'gate')

        class Log(io.StringIO):
            def write(self, s):
                open(gate, 'w').close()
                return super().write(s)
        log = Log()
        with mock.patch.dict(os.environ, {HB: '5', 'FAKE_GATE': gate}), contextlib.redirect_stdout(log):
            self.assertEqual(self.enum()()[2], 4321)          # the stand-in exits 9 if its line is held back
        self.assertEqual(log.getvalue().count('HEARTBEAT'), 2)

    def test_a_log_that_cannot_be_written_does_not_stop_the_search(self):
        class Broken(io.StringIO):
            def write(self, s):
                raise OSError('disk full')
        with mock.patch.dict(os.environ, {HB: '5'}), contextlib.redirect_stdout(Broken()):
            self.assertEqual(self.enum()()[2], 4321)

    def test_failure(self):
        off, _ = self.call(self.enum(), None, FAKE_FAIL='1')
        on, log = self.call(self.enum(), '5', FAKE_FAIL='1')
        for e in (off, on):
            self.assertIsInstance(e, q_search.EnumError)
        self.assertEqual((off.returncode, off.stderr, str(off), off.spec), (on.returncode, on.stderr, str(on), on.spec))
        self.assertEqual((on.returncode, on.stderr), (3, 'enum_q: something broke'))
        self.assertEqual(log.count('HEARTBEAT'), 2)

    def test_timeout(self):
        for hb in (None, '5'):
            t0 = time.time()
            e, log = self.call(self.enum(timeout=2), hb, FAKE_SLEEP='30')
            self.assertIsInstance(e, q_search.EnumTimeout)
            self.assertEqual((e.timeout, e.spec), (2, self.SPEC))
            self.assertIsInstance(e.__cause__, subprocess.TimeoutExpired)
            self.assertLess(time.time() - t0, 20)             # the child was killed, not waited for
            self.assertEqual(log.count('HEARTBEAT'), 1 if hb else 0)

    def test_unreadable_stderr_is_an_error(self):
        """Losing part of stderr could lose RESUME_CURSOR, and a stopped piece would look finished."""
        with open(self.exe, 'w') as f:
            f.write(f'#!{sys.executable}\nimport sys\nsys.stderr.buffer.write(b"\\xff\\xfe\\nnodes_total=1\\n")\n')
        for hb in (None, '5'):
            e, _ = self.call(lambda: q_search._run_child([self.exe], dict(os.environ, PYTHONUTF8='1'), 60), hb)
            if not isinstance(e, UnicodeDecodeError):         # a locale that decodes any byte
                self.assertIn('nodes_total=1', e.stderr)

    def test_values(self):
        for raw, want in (('', 0.0), ('0', 0.0), ('60', 60.0), (' 2.5 ', 2.5), ('-1', 0.0), ('60s', 0.0),
                          ('nan', 0.0), ('inf', 0.0)):
            self.assertEqual(q_search.heartbeat_sec({HB: raw}), want, raw)
        self.assertEqual(q_search.heartbeat_sec({}), 0.0)
        for env, want in (({}, ''), ({HB: '0'}, ''), ({HB: '60'}, 'every 60s'), ({HB: '60s'}, "'60s' ignored")):
            note = q_search.heartbeat_note(env)
            self.assertTrue(want in note if want else note == '', note)
        # '60s' would be 60 to C's atof: it must not reach the child.
        got, log = self.call(self.enum(), '60s')
        self.assertEqual((got[2], log), (4321, ''))
        self.assertNotIn('HEARTBEAT', got[1])

    def test_whole_cell_path(self):
        off, _ = self.call(lambda: q_search._get_Q_lines(5, 3, Fraction(9), 60, False), None)
        on, log = self.call(lambda: q_search._get_Q_lines(5, 3, Fraction(9), 60, False, name='A5.0.3'), '5')
        self.assertEqual(off, on)
        self.assertEqual(log.count('HEARTBEAT A5.0.3 t=5 '), 2)

    @unittest.skipUnless(hasattr(signal, 'SIGUSR2'), 'the worker pool needs SIGUSR2')
    def test_piece_path_reaches_the_workers_log(self):
        """As in worker.py and piece_worker.py: a pool process runs the piece, and its stdout is the
        worker's, which run.sh appends to worker.log."""
        code = f'''
import concurrent.futures, json, sys
sys.path.insert(0, {PIPE!r})
import q_search, worker, piece_worker
q_search.ENUM_Q = {self.exe!r}
def init(d):
    worker._pool_init(d); q_search.ENUM_Q = {self.exe!r}
if __name__ == '__main__':
    d = sys.argv[1]; q_search.CKPT_DIR = d
    spec = {self.SPEC!r}
    with concurrent.futures.ProcessPoolExecutor(1, initializer=init, initargs=(d,)) as ex:
        out = ex.submit(piece_worker._run_piece_isolated, 'B', 5, 1, 3, spec, 60, 2).result()
    with open(q_search._enum_meta_path(q_search._parts_dir('B', 5, 1, 3), q_search._spec_tag(spec))) as f:
        meta = json.load(f)
    print('RESULT ' + json.dumps([out['status'], out['nodes'], out['Q_count'], meta['stderr'], q_search._spec_tag(spec)]))
'''
        path = os.path.join(self.tmp, 'drive.py')
        with open(path, 'w') as f:
            f.write(code)
        got = {}
        for hb in ('0', '5'):
            log = os.path.join(self.tmp, f'worker{hb}.log')
            with open(log, 'a') as f:
                p = subprocess.run([sys.executable, '-u', path, os.path.join(self.tmp, 'ck' + hb)],
                                   env=dict(os.environ, **{HB: hb}), stdout=f, stderr=subprocess.STDOUT, timeout=120)
            with open(log) as f:
                text = f.read()
            self.assertEqual(p.returncode, 0, text)
            got[hb] = json.loads(re.search(r'^RESULT (.*)$', text, re.M)[1])
            beats = re.findall(r'^HEARTBEAT .*$', text, re.M)
            self.assertEqual(len(beats), 0 if hb == '0' else 2, text)
            for b in beats:
                self.assertTrue(b.startswith(f'HEARTBEAT B5.1.3 piece={got[hb][4]} t=5 L=3 elapsed='), b)
        self.assertEqual(got['0'], got['5'])
        self.assertEqual(got['5'][:3], ['done', 4321, 0])
        self.assertNotIn('HEARTBEAT', got['5'][3])


if __name__ == '__main__':
    unittest.main()
