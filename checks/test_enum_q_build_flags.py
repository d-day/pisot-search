"""No enum_q build outside the unit tests uses fast-math style flags or the cube-pair test macros.

  python3 -m unittest checks.test_enum_q_build_flags -v

enum_q's floating-point bounds, the A1B0 cube-pair cut's guard among them, assume IEEE binary64
with round-to-nearest and no value-changing optimisation (analysis/cube-pair/ERROR_BUDGET_A.md).
The test macros (CPA_TEST_CUT, CPA_KILL_BELOW, CPC_TEST_*, CK_DUMP_A*) change what the cut prunes.
Three layers keep both out of real builds, and this file checks each one:

- enum_q.c stops with #error on fast-math macros, and on a test macro unless ENUM_Q_TEST_BUILD is set;
- cluster/build_linux.sh (which bootstrap.sh and update.sh call) refuses them in CC, ARCH_FLAGS,
  EXTRA_FLAGS and CFLAGS (cluster/enum_q_flags.sh), and replay_job.py in --cflags (enum_q_flags.py);
- no tracked build script or workflow that compiles enum_q.c names one of them (scanned here).

Unit tests (test_*.py) are not scanned: they build test binaries on purpose, with ENUM_Q_TEST_BUILD.
Only the Python standard library is used; the compile and shell parts skip without gcc or bash.
"""
import fnmatch
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'cluster'))

import enum_q_flags  # noqa: E402

SRC = os.path.join(REPO, 'muse-resume', 'pipeline', 'enum_q.c')
GUARD_SH = os.path.join(REPO, 'cluster', 'enum_q_flags.sh')
TEST_MACROS = ('CPA_TEST_CUT', 'CPA_KILL_BELOW', 'CPC_TEST_ALLOW_T', 'CPC_TEST_ALLOW_LMIN',
               'CPC_TEST_ALLOW_LMAX', 'CPC_TEST_STOP_AT', 'CPC_TEST_HOOKS', 'CK_DUMP_A', 'CK_DUMP_A_BUMP')
# Files that must be found by the scan below, so that a broken scan cannot pass by finding nothing.
KNOWN_BUILDERS = ('cluster/build_linux.sh', 'cluster/node/test_code.sh', 'Makefile',
                  '.github/workflows/tests.yml', 'analysis/cube-pair/bench/setup.sh',
                  'analysis/cube-pair/replay_job.py', 'analysis/sounding_job.py')
EXEMPT = ('cluster/enum_q_flags.py', 'cluster/enum_q_flags.sh', 'checks/test_enum_q_build_flags.py')
COMPILER = re.compile(r'''(?:\bgcc\b|\bcc\b|\$\{?CC\}?|\bCC\b|['"]gcc['"])''')
GCC = shutil.which('gcc') or shutil.which('cc')
BASH = shutil.which('bash')


def tracked_files():
    r = subprocess.run(['git', '-C', REPO, 'ls-files'], capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip():
        return r.stdout.split()
    out = []
    for d, dirs, files in os.walk(REPO):
        dirs[:] = [x for x in dirs if x not in ('.git', 'node_modules', 'target', 'q_search_checkpoint')]
        out += [os.path.relpath(os.path.join(d, f), REPO).replace(os.sep, '/') for f in files]
    return out


def is_script(path):
    base = os.path.basename(path)
    if fnmatch.fnmatch(base, 'test_*.py'):
        return False
    return base == 'Makefile' or base.endswith(('.sh', '.py', '.yml', '.yaml'))


def read(path):
    with open(os.path.join(REPO, path), encoding='utf-8', errors='replace') as fh:
        return fh.read()


def builders():
    """Tracked non-test scripts with a line that names enum_q.c together with a compiler,
    or (Python) that names enum_q.c and calls gcc somewhere."""
    found = []
    for path in tracked_files():
        if not is_script(path) or path in EXEMPT:
            continue
        text = read(path)
        if 'enum_q.c' not in text:
            continue
        lines = text.splitlines()
        if any('enum_q.c' in ln and COMPILER.search(ln) for ln in lines) or \
                (path.endswith('.py') and re.search(r'''['"]gcc['"]''', text)) or \
                (path.endswith('.sh') and re.search(r'^\s*gcc\b', text, re.M)):
            found.append(path)
    return found


def forbidden_regex():
    parts = []
    for p in enum_q_flags.FORBIDDEN:
        core = re.escape(p.strip('*'))
        parts.append(core if p.startswith('*') else r'(?<![\w-])' + core)
    return re.compile('|'.join(parts))


class BuildFlags(unittest.TestCase):
    def test_python_and_shell_lists_are_equal(self):
        m = re.search(r"^ENUM_Q_FORBIDDEN_FLAGS='([^']*)'", read('cluster/enum_q_flags.sh'), re.M)
        self.assertIsNotNone(m)
        self.assertEqual(tuple(m.group(1).split()), enum_q_flags.FORBIDDEN)

    def test_python_refused(self):
        self.assertEqual(enum_q_flags.refused('-O3 -fno-math-errno -march=native'), [])
        self.assertEqual(enum_q_flags.refused('-O3 -march=x86-64-v3', '', None), [])
        for bad in ('-ffast-math', '-Ofast', '-funsafe-math-optimizations', '-ffinite-math-only',
                    '-fassociative-math', '-freciprocal-math', '-DCPA_TEST_CUT=1', '-DCPA_KILL_BELOW=1e300',
                    '-DCPC_TEST_ALLOW_T=15', '-DCPC_TEST_HOOKS=1', '-DCK_DUMP_A=1', '-DENUM_Q_TEST_BUILD'):
            self.assertEqual(enum_q_flags.refused('-O3 ' + bad + ' -march=native'), [bad], bad)
        self.assertEqual(enum_q_flags.refused('-D', 'CPA_TEST_CUT=1'), ['CPA_TEST_CUT=1'])

    def test_scripts_that_build_enum_q_name_no_forbidden_flag(self):
        found = builders()
        for k in KNOWN_BUILDERS:
            self.assertIn(k, found, 'the scan no longer finds a known enum_q build script')
        rx = forbidden_regex()
        bad = [(p, i + 1, ln.strip()) for p in found for i, ln in enumerate(read(p).splitlines()) if rx.search(ln)]
        self.assertEqual(bad, [])

    def test_scan_catches_a_planted_flag(self):
        rx = forbidden_regex()
        for ln in ('gcc -O3 -ffast-math -o enum_q enum_q.c -lm', 'EXTRA_FLAGS="-Ofast"',
                   "cmd = ['gcc', '-DCPA_KILL_BELOW=1e300', 'enum_q.c']", 'F="-O3 -DCPC_TEST_ALLOW_T=15"'):
            self.assertTrue(rx.search(ln), ln)
        for ln in ('gcc -O3 -fno-math-errno -march=native -o enum_q enum_q.c -lm', '-fno-fast-math'):
            self.assertFalse(rx.search(ln), ln)

    def test_node_builds_go_through_build_linux(self):
        text = read('cluster/build_linux.sh')
        guard = text.index('enum_q_check_flags')
        self.assertIn('cluster/enum_q_flags.sh', text[:guard])
        self.assertLess(guard, text.index('"$CC"'), 'the flag check must come before the first compile')
        for v in ('$CC', '$ARCH_FLAGS', '$EXTRA_FLAGS', '${CFLAGS:-}'):
            self.assertIn(v, text[guard:text.index('\n', guard)])
        for path in ('cluster/node/bootstrap.sh', 'cluster/node/update.sh'):
            t = read(path)
            self.assertIn('build_linux.sh', t, path)
            self.assertFalse(any('enum_q.c' in ln and COMPILER.search(ln) for ln in t.splitlines()), path)
        self.assertIn('enum_q_flags.refused(cflags)', read('analysis/cube-pair/replay_job.py'))

    def test_enum_q_source_has_the_guards(self):
        with open(SRC, encoding='utf-8') as fh:
            src = fh.read()
        self.assertIn('defined(__FAST_MATH__)', src)
        self.assertIn('__FINITE_MATH_ONLY__', src)
        self.assertIn('defined(__ASSOCIATIVE_MATH__)', src)
        self.assertIn('defined(__RECIPROCAL_MATH__)', src)
        block = src[src.index('#if !defined(ENUM_Q_TEST_BUILD)'):]
        block = block[:block.index('#endif')]
        for m in TEST_MACROS:
            self.assertIn(f'defined({m})', block, m)

    @unittest.skipUnless(BASH, 'needs bash')
    def test_shell_guard(self):
        def rc(*args):
            script = '. "$1"; shift; enum_q_check_flags "$@"'
            return subprocess.run([BASH, '-c', script, 'x', GUARD_SH.replace('\\', '/'), *args],
                                  capture_output=True, text=True).returncode
        self.assertEqual(rc('gcc', '-march=native', '-O3 -fno-math-errno -march=native', ''), 0)
        self.assertEqual(rc('gcc', '-march=x86-64-v3', '-O3 -fno-math-errno -march=x86-64-v3', ''), 0)
        for bad in ('-ffast-math', '-Ofast', '-funsafe-math-optimizations', '-DCPA_TEST_CUT=1',
                    '-DCPC_TEST_ALLOW_LMAX=9', '-DCK_DUMP_A_BUMP=3', '-DENUM_Q_TEST_BUILD'):
            self.assertEqual(rc('gcc', '-march=native ' + bad, '', ''), 2, bad)       # in ARCH_FLAGS
            self.assertEqual(rc('gcc', '', '', '-O2 ' + bad), 2, bad)                 # in CFLAGS
        self.assertEqual(rc('gcc -ffast-math', '', '', ''), 2)                          # in CC
        self.assertEqual(rc('gcc', '-march=native *'), 0, 'a * in a flag must not glob')

    @unittest.skipUnless(BASH, 'needs bash')
    def test_build_linux_refuses_before_compiling(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, 'cc.sh')
            mark = os.path.join(d, 'compiled')
            with open(fake, 'w', newline='\n') as fh:
                fh.write(f'#!/bin/sh\ntouch "{mark}"\nexit 1\n')
            os.chmod(fake, 0o755)
            env = dict(os.environ, CC=fake, ARCH_FLAGS='-march=native -ffast-math', PGO='0')
            p = subprocess.run([BASH, os.path.join(REPO, 'cluster', 'build_linux.sh')], env=env,
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertIn('refusing enum_q build flag: -ffast-math', p.stderr)
            self.assertFalse(os.path.exists(mark), 'build_linux.sh ran the compiler')

    @unittest.skipUnless(GCC, 'needs a C compiler')
    def test_enum_q_refuses_to_compile(self):
        def ok(*flags):
            return subprocess.run([GCC, '-fsyntax-only', *flags, SRC], capture_output=True).returncode == 0
        self.assertTrue(ok())
        self.assertTrue(ok('-O3', '-fno-math-errno'))
        for f in ('-ffast-math', '-Ofast', '-funsafe-math-optimizations', '-ffinite-math-only'):
            self.assertFalse(ok(f), f)
        for m in TEST_MACROS:
            self.assertFalse(ok(f'-D{m}=1'), m)
            self.assertTrue(ok('-DENUM_Q_TEST_BUILD', f'-D{m}=1') or m in ('CPC_TEST_ALLOW_T',), m)
        self.assertTrue(ok('-DENUM_Q_TEST_BUILD', '-DCPC_TEST_ALLOW_T=15', '-DCPC_TEST_ALLOW_LMIN=5',
                           '-DCPC_TEST_ALLOW_LMAX=5'))


if __name__ == '__main__':
    unittest.main()
