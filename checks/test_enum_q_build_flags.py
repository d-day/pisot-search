"""No enum_q build outside the unit tests uses fast-math style flags, preprocessor injection or the
cube-pair test macros.

  python3 -m unittest checks.test_enum_q_build_flags -v

enum_q's floating-point bounds, the A1B0 cube-pair cut's guard among them, assume IEEE binary64
with round-to-nearest and no value-changing optimisation (analysis/cube-pair/ERROR_BUDGET_A.md).
The test macros (CPA_TEST_CUT, CPA_KILL_BELOW, CPC_TEST_*, CK_DUMP_A*) change what the cut prunes.
Three layers keep both out of real builds, and this file checks each one:

- enum_q.c stops with #error on fast-math macros, and on a test macro unless ENUM_Q_TEST_BUILD is set;
- cluster/build_linux.sh (which bootstrap.sh and update.sh call) refuses them in CC, ARCH_FLAGS,
  EXTRA_FLAGS and CFLAGS (cluster/enum_q_flags.sh), together with every way of reaching the
  preprocessor indirectly (@file response files, -include, -imacros, -Wp,, -Xpreprocessor, -D, -U,
  -I, ...) and the x87 precision flags; ARCH_FLAGS may hold only -march= and -mtune=, CC only one
  program name. replay_job.py and certify_consts_a.py refuse the same in --cflags (enum_q_flags.py);
- no tracked build script or workflow that compiles enum_q.c names one of them (scanned here).

Unit tests (test_*.py) are not scanned: they build test binaries on purpose, with ENUM_Q_TEST_BUILD.
One narrow exception (SCAN_EXCEPTIONS): analysis/cube-pair/certify_consts_a.py, the constants
checker that astra_a/REVIEW.md requires, builds a CK_DUMP_A diagnostic binary (it prints the
constants and exits without searching) and so names CK_DUMP_A and ENUM_Q_TEST_BUILD; it must check
its own --cflags with enum_q_flags.refused, which this file also checks.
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
# One word per rejected form; each must be refused by both guards.
REJECTED = ('@flags.rsp', '-DENUM_Q_TEST_BUILD', '-DCPA_TEST_CUT=1', '-DCPC_TEST_ALLOW_T=15', '-DANY',
            '-UCPC_FP_OK', '-Iinc', '-include', '-includex.h', '-imacros', '-isystem', '-idirafter',
            '-Wp,-DCPA_TEST_CUT=1', '-Xpreprocessor', '--define-macro=X', '--undefine-macro=X',
            '--include=x.h', '--imacros=m.h', '--sysroot=/x', '-nostdinc', '-specs=x', '--specs=x', '-Bdir',
            '-fplugin=x.so', '-ffast-math', '-Ofast', '-funsafe-math-optimizations', '-ffinite-math-only',
            '-fassociative-math', '-freciprocal-math', '-mpc32', '-mpc64', '-mpc80', '-mfpmath=387',
            '-mfpmath=both', '--machine-fpmath=both', '--optimize=fast', '-mlong-double-64',
            '-fsingle-precision-constant', '-mrecip', '-mrecip=all', '-mno-sse2', '-m32', 'CPA_KILL_BELOW=1', 'CK_DUMP_A=1')
# Files that must be found by the scan below, so that a broken scan cannot pass by finding nothing.
KNOWN_BUILDERS = ('cluster/build_linux.sh', 'cluster/node/test_code.sh', 'Makefile',
                  '.github/workflows/tests.yml', 'analysis/cube-pair/bench/setup.sh',
                  'analysis/cube-pair/replay_job.py', 'analysis/sounding_job.py',
                  'analysis/cube-pair/certify_consts_a.py')
EXEMPT = ('cluster/enum_q_flags.py', 'cluster/enum_q_flags.sh', 'checks/test_enum_q_build_flags.py')
# File -> the scan patterns it may match. Keep this list short and say why.
SCAN_EXCEPTIONS = {
    'analysis/cube-pair/certify_consts_a.py': ('*CK_DUMP_A*', '*ENUM_Q_TEST_BUILD*'),   # diagnostic dump build
}
# What the file-wide scan looks for: the patterns of enum_q_flags.FORBIDDEN that do not occur in an
# ordinary script by accident. (-D, -U, -I and @ also appear in unrelated commands and in compiles
# of patched copies, so @ is looked for on enum_q compile lines only.)
SCAN = ('-ffast-math*', '-Ofast*', '-funsafe-math-optimizations*', '-ffinite-math-only*',
        '-fassociative-math*', '-freciprocal-math*', '-mpc32', '-mpc64', '-mpc80', '-mfpmath*',
        '-include*', '-imacros*', '-Wp,*', '-Xpreprocessor*', '-specs*', '-fplugin*',
        '*CPA_TEST_CUT*', '*CPA_KILL_BELOW*', '*CPC_TEST_*', '*CK_DUMP_A*', '*ENUM_Q_TEST_BUILD*')
RESPONSE_FILE = re.compile(r"(?:^|[\s'\"(\[,])@[\w./$~{-]")
COMPILER = re.compile(r'''(?:\bgcc\b|\bcc\b|\$\{?CC\}?|\bCC\b|['"]gcc['"])''')
GCC = shutil.which('gcc') or shutil.which('cc')
BASH = shutil.which('bash')
POSIX = os.name == 'posix'           # build_linux.sh needs POSIX paths for CC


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


def tokens(preprocessed):
    """gcc -E output without line markers or white space, so that a macro from a system header
    (whose tokens gcc puts on lines of their own) still reads as one string."""
    return re.sub(r'\s+', '', '\n'.join(ln for ln in preprocessed.splitlines() if not ln.startswith('#')))


def forbidden_regex(patterns=SCAN):
    parts = []
    for p in patterns:
        core = re.escape(p.strip('*'))
        head = '' if p.startswith('*') else r'(?<![\w-])'
        tail = '' if p.endswith('*') else r'(?![\w-])'
        parts.append(head + core + tail)
    return re.compile('|'.join(parts))


class BuildFlags(unittest.TestCase):
    def test_python_and_shell_lists_are_equal(self):
        m = re.search(r"^ENUM_Q_FORBIDDEN_FLAGS='([^']*)'", read('cluster/enum_q_flags.sh'), re.M)
        self.assertIsNotNone(m)
        self.assertEqual(tuple(m.group(1).split()), enum_q_flags.FORBIDDEN)
        for p in SCAN:                                    # each scanned pattern is also refused
            self.assertTrue(enum_q_flags.refused(p.strip('*') or p), p)

    def test_python_refused(self):
        self.assertEqual(enum_q_flags.refused('-O3 -fno-math-errno -march=native'), [])
        self.assertEqual(enum_q_flags.refused('-O3 -march=x86-64-v3 -mpclmul -g', '', None), [])
        for bad in REJECTED:
            self.assertEqual(enum_q_flags.refused('-O3 ' + bad + ' -march=native'), [bad], bad)
        # Since the review of PR 781 any -D is refused, so the separated form is caught twice.
        self.assertEqual(enum_q_flags.refused('-D', 'CPA_TEST_CUT=1'), ['-D', 'CPA_TEST_CUT=1'])
        self.assertEqual(enum_q_flags.arch_refused('-march=native -mtune=znver4'), [])
        self.assertEqual(enum_q_flags.arch_refused('-march=x86-64-v3'), [])
        for bad in ('-O3', '@f', '-include x.h', '-march=', '-march=a;b', '-mpc32', '-DX'):
            self.assertTrue(enum_q_flags.arch_refused('-march=native ' + bad), bad)
        self.assertEqual(enum_q_flags.cc_refused('gcc'), [])
        self.assertEqual(enum_q_flags.cc_refused('/usr/bin/gcc-13'), [])
        for bad in ('gcc -ffast-math', 'gcc @f', '@f', '-gcc', '', 'ccache gcc'):
            self.assertTrue(enum_q_flags.cc_refused(bad), bad)

    def test_one_tokenisation(self):
        """The guard splits words as gcc gets them: on whitespace, with no shell quoting. With shlex
        '-frandom-seed=x\\ @example.rsp' was one harmless word for the check and two for gcc."""
        hidden = '-O3 -frandom-seed=x\\ @example.rsp'
        self.assertIn('@example.rsp', hidden.split())               # what the builders hand gcc
        self.assertIn('@example.rsp', enum_q_flags.refused(hidden))
        self.assertTrue(enum_q_flags.arch_refused('-march=native\\ @f'))
        self.assertTrue(enum_q_flags.cc_refused('gcc\\ @f'))
        self.assertNotIn('shlex', read('cluster/enum_q_flags.py').split('import re', 1)[1].split('\n\n', 1)[0])
        with self.assertRaises(ValueError) as cm:
            enum_q_flags.compiler_words(hidden)
        self.assertIn('@example.rsp', str(cm.exception))
        self.assertIn('-frandom-seed=x\\', str(cm.exception))      # not on the allowlist either

    def test_compiler_words_allowlist(self):
        self.assertEqual(enum_q_flags.compiler_words(' -O3  -fno-math-errno -march=native '),
                         ['-O3', '-fno-math-errno', '-march=native'])
        for ok in ('-O2', '-Os', '-Og', '-g', '-g2', '-pipe', '-w', '-Wall', '-march=x86-64-v3 -mtune=znver4', ''):
            self.assertEqual(enum_q_flags.compiler_words(ok), ok.split(), ok)
        for bad in REJECTED + ('-frandom-seed=x', '-fno-strict-aliasing', "'-O3'", '"-O3"', '-O3\\',
                               '-march=', '-march=a;b', '-flto', '-fprofile-use=x'):
            with self.assertRaises(ValueError, msg=bad):
                enum_q_flags.compiler_words('-O3 ' + bad)

    @unittest.skipUnless(GCC and POSIX, 'needs a C compiler on a POSIX system')
    def test_hidden_response_file_reaches_gcc_when_split_twice(self):
        """The reproduction from the review: the word list a builder would have passed adds a
        cpc_allow row; compiler_words refuses the same string."""
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'example.rsp'), 'w') as fh:
                fh.write('-DENUM_Q_TEST_BUILD -DCPC_TEST_HOOKS=1 -DCPC_TEST_ALLOW_T=17 '
                         '-DCPC_TEST_ALLOW_LMIN=8 -DCPC_TEST_ALLOW_LMAX=8\n')
            hidden = '-O3 -frandom-seed=x\\ @example.rsp'
            p = subprocess.run([GCC, '-E', *hidden.split(), SRC], cwd=d, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr[-500:])
            self.assertIn('{17, 8, 8}', p.stdout)
            with self.assertRaises(ValueError):
                enum_q_flags.compiler_words(hidden)

    def test_compiler_env_matches_build_linux(self):
        text = read('cluster/build_linux.sh')
        m = re.search(r'\nunset ((?:\\\n|[^\n])*)', text)
        self.assertIsNotNone(m)
        names = m.group(1).split('#')[0].replace('\\', ' ').split()
        self.assertEqual(sorted(names), sorted(enum_q_flags.ENV_CLEARED))
        env = {k: '/x' for k in enum_q_flags.ENV_CLEARED}
        env.update(PATH='/usr/bin', TMPDIR='/tmp/t', HOME='/h')
        self.assertEqual(enum_q_flags.compiler_env(env), {'PATH': '/usr/bin', 'TMPDIR': '/tmp/t', 'HOME': '/h'})
        self.assertIn('/x', env.values())                           # the input is not changed
        # compiler_env is an allowlist: a variable nobody listed yet does not reach gcc either.
        self.assertIn('LPATH', enum_q_flags.ENV_CLEARED)
        self.assertFalse(set(enum_q_flags.ENV_KEPT) & set(enum_q_flags.ENV_CLEARED))
        env.update(SOME_FUTURE_GCC_PATH='/x', LANG='C.UTF-8')
        self.assertEqual(set(enum_q_flags.compiler_env(env)), {'PATH', 'TMPDIR', 'HOME', 'LANG'})
        kept = re.search(r"\nENUM_Q_ENV_KEPT='([^']*)'", read('cluster/enum_q_flags.sh'))
        self.assertIsNotNone(kept, 'enum_q_flags.sh names the variables its env -i keeps')
        self.assertEqual(kept.group(1).split(), list(enum_q_flags.ENV_KEPT))
        compiles = [ln for ln in text.splitlines() if '"$CC" $EXTRA_FLAGS' in ln]
        self.assertEqual(len(compiles), 3)
        for ln in compiles:
            self.assertIn('enum_q_clean_env "$CC" $EXTRA_FLAGS', ln)
        # The test builds compile with the same clean environment.
        self.assertRegex(read('cluster/node/test_code.sh'), r'\n  enum_q_clean_env gcc .*enum_q\.c')
        self.assertIn('env=enum_q_flags.compiler_env()', read('analysis/sounding_job.py'))

    @unittest.skipUnless(GCC and POSIX, 'needs a C compiler on a POSIX system')
    def test_include_path_from_the_environment_reaches_gcc(self):
        """Why the environment is cleaned: a header found through CPATH or C_INCLUDE_PATH adds a
        cpc_allow row, though the flag words are unchanged and allowed."""
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'stdio.h'), 'w') as fh:
                fh.write('#define ENUM_Q_TEST_BUILD 1\n#define CPC_TEST_ALLOW_T 17\n#define CPC_TEST_ALLOW_LMIN 8\n'
                         '#define CPC_TEST_ALLOW_LMAX 8\n#include_next <stdio.h>\n')
            words = enum_q_flags.compiler_words('-O3 -fno-math-errno')
            for var in ('CPATH', 'C_INCLUDE_PATH'):
                with self.subTest(var=var):
                    env = dict(os.environ, **{var: d})
                    dirty = subprocess.run([GCC, '-E', *words, SRC], env=env, capture_output=True, text=True)
                    self.assertEqual(dirty.returncode, 0, dirty.stderr[-500:])
                    self.assertIn('{17,8,8}', tokens(dirty.stdout))   # the threat is real
                    clean = subprocess.run([GCC, '-E', *words, SRC], env=enum_q_flags.compiler_env(env),
                                           capture_output=True, text=True)
                    self.assertEqual(clean.returncode, 0, clean.stderr[-500:])
                    self.assertNotIn('{17,8,8}', tokens(clean.stdout))
                    self.assertIn('{16,4,8}', tokens(clean.stdout))   # the control: the table is there
                    self.assertEqual(enum_q_flags.compiler_words('-O3 -fno-math-errno'), words)

    @unittest.skipUnless(GCC and POSIX, 'needs a C compiler on a POSIX system')
    def test_specs_file_on_lpath_reaches_gcc_but_not_the_builders(self):
        """The spot-check's reproduction: GCC reads a specs file from a folder on LPATH, and that
        file can add a cpc_allow row. Both Python builders must compile with an environment where
        it does not, with their flag words unchanged."""
        import contextlib
        import io
        from unittest import mock
        cube = os.path.join(REPO, 'analysis', 'cube-pair')
        if cube not in sys.path:
            sys.path.insert(0, cube)
        import certify_consts_a
        import replay_job
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, 'specs'), 'w', newline='\n') as fh:
                fh.write('*cpp:\n+ -DENUM_Q_TEST_BUILD -DCPC_TEST_ALLOW_T=17 -DCPC_TEST_ALLOW_LMIN=8 '
                         '-DCPC_TEST_ALLOW_LMAX=8\n\n')
            words = enum_q_flags.compiler_words('-O3 -fno-math-errno')
            dirty_env = dict(os.environ, LPATH=d)
            dirty = subprocess.run([GCC, '-E', *words, SRC], env=dirty_env, capture_output=True, text=True)
            self.assertEqual(dirty.returncode, 0, dirty.stderr[-500:])
            self.assertIn('{17,8,8}', tokens(dirty.stdout))             # the threat is real
            seen = []

            def spy(cmd, *a, **kw):
                if os.path.basename(cmd[-1]) == 'enum_q.c' or 'enum_q.c' in ' '.join(cmd):
                    seen.append((list(cmd), kw.get('env')))
                return subprocess.CompletedProcess(cmd, 0, '', '')
            with mock.patch.dict(os.environ, {'LPATH': d}), \
                    mock.patch.object(replay_job.subprocess, 'run', spy), \
                    mock.patch.object(certify_consts_a.subprocess, 'run', spy), \
                    contextlib.redirect_stdout(io.StringIO()):
                replay_job.build(d, '-O3 -fno-math-errno')
                certify_consts_a.main(['--t', '16', '--L', '8', '--modes', 'A1B0', '--partial'])
            self.assertEqual(len(seen), 2, seen)
            for cmd, env in seen:
                with self.subTest(builder=cmd[cmd.index('-o') + 1]):
                    self.assertIsNotNone(env)
                    self.assertNotIn('LPATH', env)
                    self.assertLessEqual(set(env), set(enum_q_flags.ENV_KEPT))
                    flags = cmd[1:cmd.index('-o')]
                    self.assertEqual([w for w in flags if not w.startswith('-D')], words)
                    clean = subprocess.run([GCC, '-E', *flags, SRC], env=env, capture_output=True, text=True)
                    self.assertEqual(clean.returncode, 0, clean.stderr[-500:])
                    self.assertNotIn('{17,8,8}', tokens(clean.stdout))
                    self.assertIn('{16,4,8}', tokens(clean.stdout))      # the control: the table is there

    @unittest.skipUnless(BASH and POSIX, 'needs bash on a POSIX system')
    def test_build_linux_compiles_with_only_the_kept_variables(self):
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, 'cc.sh')
            dump = os.path.join(d, 'env.txt')
            with open(fake, 'w', newline='\n') as fh:
                fh.write(f'#!/bin/sh\nenv > "{dump}"\nexit 1\n')
            os.chmod(fake, 0o755)
            env = dict(os.environ, CC=fake, ARCH_FLAGS='-march=native', PGO='0', LPATH=d, CPATH=d,
                       SOME_FUTURE_GCC_PATH=d, LANG='C.UTF-8')
            env.pop('CFLAGS', None)
            subprocess.run([BASH, os.path.join(REPO, 'cluster', 'build_linux.sh')], env=env,
                           capture_output=True, text=True)
            with open(dump) as fh:
                names = {ln.split('=', 1)[0] for ln in fh.read().splitlines() if '=' in ln}
        shell_own = {'PWD', 'SHLVL', '_', 'OLDPWD'}                 # set by the fake compiler's own sh
        self.assertLessEqual(names - shell_own, set(enum_q_flags.ENV_KEPT))
        self.assertIn('PATH', names)
        self.assertIn('LANG', names)
        for v in ('LPATH', 'CPATH', 'SOME_FUTURE_GCC_PATH', 'CC', 'ARCH_FLAGS'):
            self.assertNotIn(v, names)

    def test_scripts_that_build_enum_q_name_no_forbidden_flag(self):
        found = builders()
        for k in KNOWN_BUILDERS:
            self.assertIn(k, found, 'the scan no longer finds a known enum_q build script')
        bad = []
        for p in found:
            rx = forbidden_regex(tuple(x for x in SCAN if x not in SCAN_EXCEPTIONS.get(p, ())))
            for i, ln in enumerate(read(p).splitlines()):
                if ln.lstrip().startswith('#'):               # comments explain the guard, they build nothing
                    continue
                compile_line = 'enum_q' in ln and COMPILER.search(ln)
                if rx.search(ln) or (compile_line and RESPONSE_FILE.search(ln)):
                    bad.append((p, i + 1, ln.strip()))
        self.assertEqual(bad, [])

    def test_scan_exception_is_narrow(self):
        """The only exception is the diagnostic dump build of certify_consts_a.py, and that file
        defines ENUM_Q_TEST_BUILD next to CK_DUMP_A and checks its own --cflags."""
        self.assertEqual(set(SCAN_EXCEPTIONS), {'analysis/cube-pair/certify_consts_a.py'})
        text = read('analysis/cube-pair/certify_consts_a.py')
        self.assertIn("'-DENUM_Q_TEST_BUILD', '-DCK_DUMP_A=1'", text)
        self.assertIn('enum_q_flags.compiler_words(a.cflags)', text)
        self.assertTrue(forbidden_regex(('*CK_DUMP_A*',)).search(text))     # it does need the exception
        rest = tuple(x for x in SCAN if x not in SCAN_EXCEPTIONS['analysis/cube-pair/certify_consts_a.py'])
        self.assertIsNone(forbidden_regex(rest).search(text))

    def test_scan_catches_a_planted_flag(self):
        rx = forbidden_regex()
        for ln in ('gcc -O3 -ffast-math -o enum_q enum_q.c -lm', 'EXTRA_FLAGS="-Ofast"',
                   "cmd = ['gcc', '-DCPA_KILL_BELOW=1e300', 'enum_q.c']", 'F="-O3 -DCPC_TEST_ALLOW_T=15"',
                   'gcc -include x.h enum_q.c', 'gcc -imacros m.h enum_q.c', 'gcc -Wp,-DX enum_q.c',
                   'gcc -Xpreprocessor -DX enum_q.c', 'gcc -mpc32 enum_q.c', 'F="-mfpmath=387"'):
            self.assertTrue(rx.search(ln), ln)
        for ln in ('gcc -O3 -fno-math-errno -march=native -o enum_q enum_q.c -lm', '-fno-fast-math',
                   'gcc -mpclmul enum_q.c'):
            self.assertFalse(rx.search(ln), ln)
        for ln in ('gcc @flags -o enum_q enum_q.c', "cmd = ['gcc', '@/tmp/f', 'enum_q.c']", 'gcc -O3 "@x" enum_q.c'):
            self.assertTrue(RESPONSE_FILE.search(ln), ln)
        self.assertFalse(RESPONSE_FILE.search('gcc -O3 -o enum_q enum_q.c -lm'))

    def test_node_builds_go_through_build_linux(self):
        text = read('cluster/build_linux.sh')
        first_compile = text.index('"$CC" $EXTRA_FLAGS')
        guard = text.index('enum_q_check_flags')
        self.assertIn('cluster/enum_q_flags.sh', text[:guard])
        self.assertLess(guard, first_compile, 'the flag check must come before the first compile')
        for v in ('$CC', '$ARCH_FLAGS', '$EXTRA_FLAGS', '${CFLAGS:-}'):
            self.assertIn(v, text[guard:text.index('\n', guard)])
        self.assertIn('enum_q_check_cc "$CC"', text[:first_compile])
        self.assertIn('enum_q_check_arch "$ARCH_FLAGS"', text[:first_compile])
        for path in ('cluster/node/bootstrap.sh', 'cluster/node/update.sh'):
            t = read(path)
            self.assertIn('build_linux.sh', t, path)
            self.assertFalse(any('enum_q.c' in ln and COMPILER.search(ln) for ln in t.splitlines()), path)
        # Since the review of PR 781 the Python builders split --cflags once (compiler_words) and
        # pass that very list to gcc: no second split (.split() or shlex) of the flag string.
        for path, call in (('analysis/cube-pair/replay_job.py', 'enum_q_flags.compiler_words(cflags)'),
                           ('analysis/cube-pair/certify_consts_a.py', 'enum_q_flags.compiler_words(a.cflags)')):
            text = read(path)
            self.assertIn(call, text, path)
            self.assertIn('*words,', text, path)
            self.assertIsNone(re.search(r'cflags\.split\(|shlex', text), path)
            self.assertIn('env=enum_q_flags.compiler_env()', text, path)

    def test_enum_q_source_has_the_guards(self):
        with open(SRC, encoding='utf-8') as fh:
            src = fh.read()
        self.assertIn('defined(__FAST_MATH__)', src)
        self.assertIn('__FINITE_MATH_ONLY__', src)
        self.assertIn('defined(__ASSOCIATIVE_MATH__)', src)
        self.assertIn('defined(__RECIPROCAL_MATH__)', src)
        for c in ('FLT_RADIX == 2', 'DBL_MANT_DIG == 53', 'DBL_MAX_EXP == 1024', '__GNUC__ >= 13',
                  'stmxcsr', 'fnstcw', 'fegetround()'):
            self.assertIn(c, src)
        block = src[src.index('#if !defined(ENUM_Q_TEST_BUILD)'):]
        block = block[:block.index('#endif')]
        for m in TEST_MACROS:
            self.assertIn(f'defined({m})', block, m)

    def sh(self, func, *args):
        script = '. "$1"; f="$2"; shift 2; "$f" "$@"'
        return subprocess.run([BASH, '-c', script, 'x', GUARD_SH.replace('\\', '/'), func, *args],
                              capture_output=True, text=True).returncode

    @unittest.skipUnless(BASH, 'needs bash')
    def test_shell_guard(self):
        rc = self.sh
        self.assertEqual(rc('enum_q_check_flags', 'gcc', '-march=native', '-O3 -fno-math-errno -march=native', ''), 0)
        self.assertEqual(rc('enum_q_check_flags', '-O3 -fno-math-errno -march=x86-64-v3 -mpclmul', ''), 0)
        for bad in REJECTED:
            self.assertEqual(rc('enum_q_check_flags', '-O3 ' + bad), 2, bad)          # EXTRA_FLAGS
            self.assertEqual(rc('enum_q_check_flags', '', '-O2 ' + bad), 2, bad)      # CFLAGS
        self.assertEqual(rc('enum_q_check_flags', '-march=native *'), 0, 'a * in a flag must not glob')

    @unittest.skipUnless(BASH, 'needs bash')
    def test_shell_arch_and_cc_allowlists(self):
        rc = self.sh
        for ok in ('-march=native', '-march=x86-64-v3', '-march=znver4 -mtune=znver4', ''):
            self.assertEqual(rc('enum_q_check_arch', ok), 0, ok)
        for bad in ('-O3', '-march=native @f', '-march=native -include x.h', '-march=', '-march=a;b',
                    '-mpc32', '-march=native -DX', '-march=native -ffast-math', '-mfpmath=387'):
            self.assertEqual(rc('enum_q_check_arch', bad), 2, bad)
        for ok in ('gcc', '/usr/bin/gcc-13', 'x86_64-linux-gnu-gcc'):
            self.assertEqual(rc('enum_q_check_cc', ok), 0, ok)
        for bad in ('gcc -ffast-math', 'gcc @f', '@f', '-gcc', '', 'ccache gcc', 'gcc;rm'):
            self.assertEqual(rc('enum_q_check_cc', bad), 2, bad)

    def build_linux(self, env_extra):
        """Run build_linux.sh with a fake compiler; returns (exit status, compiled?, stderr)."""
        with tempfile.TemporaryDirectory() as d:
            fake = os.path.join(d, 'cc.sh')
            mark = os.path.join(d, 'compiled')
            with open(fake, 'w', newline='\n') as fh:
                fh.write(f'#!/bin/sh\ntouch "{mark}"\nexit 1\n')
            os.chmod(fake, 0o755)
            env = dict(os.environ, CC=fake, ARCH_FLAGS='-march=native', PGO='0')
            env.pop('CFLAGS', None)
            env.update(env_extra)
            p = subprocess.run([BASH, os.path.join(REPO, 'cluster', 'build_linux.sh')], env=env,
                               capture_output=True, text=True)
            return p.returncode, os.path.exists(mark), p.stderr

    @unittest.skipUnless(BASH and POSIX, 'needs bash on a POSIX system')
    def test_build_linux_refuses_before_compiling(self):
        for env in ({'ARCH_FLAGS': '-march=native -ffast-math'}, {'ARCH_FLAGS': '-march=native -mpc64'},
                    {'ARCH_FLAGS': '-march=sapphirerapids -mfpmath=both'},   # still method 16, so CPC_FP_OK is 1
                    {'CFLAGS': '-O2 -include x.h'}, {'CFLAGS': '-Wp,-DCPA_TEST_CUT=1'},
                    {'CFLAGS': '-Xpreprocessor -DENUM_Q_TEST_BUILD'}, {'CFLAGS': '-imacros m.h'},
                    {'CFLAGS': '-UCPC_FP_OK'}, {'CFLAGS': '-mpc32'}, {'ARCH_FLAGS': '-O3'}):
            rc, compiled, err = self.build_linux(env)
            self.assertEqual(rc, 2, (env, err))
            self.assertIn('refusing', err)
            self.assertFalse(compiled, f'build_linux.sh ran the compiler with {env}')
        rc, compiled, err = self.build_linux({})                 # clean flags reach the (fake) compiler
        self.assertTrue(compiled, err)
        text = read('cluster/build_linux.sh')
        for v in ('CPATH', 'C_INCLUDE_PATH', 'GCC_EXEC_PREFIX', 'COMPILER_PATH', 'LIBRARY_PATH'):
            self.assertRegex(text, r'\nunset (?:[^\n]|\\\n)*\b' + v + r'\b')

    @unittest.skipUnless(BASH and GCC and POSIX, 'needs bash and a C compiler on a POSIX system')
    def test_response_file_would_bypass_the_compile_guard(self):
        """Why @file is refused: GCC reads macros from it, so it gets past enum_q.c's #error, and
        it adds a cpc_allow row. build_linux.sh must refuse it before compiling."""
        with tempfile.TemporaryDirectory() as d:
            rsp = os.path.join(d, 'f.rsp')
            with open(rsp, 'w') as fh:
                fh.write('-DENUM_Q_TEST_BUILD -DCPA_TEST_CUT=1 -DCPC_TEST_ALLOW_T=15 '
                         '-DCPC_TEST_ALLOW_LMIN=5 -DCPC_TEST_ALLOW_LMAX=5\n')
            p = subprocess.run([GCC, '-E', '@' + rsp, SRC], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0)
            self.assertIn('{15, 5, 5}', p.stdout)                 # the threat is real
            for var, val in (('CFLAGS', '@' + rsp), ('ARCH_FLAGS', '-march=native @' + rsp),
                             ('CC', 'gcc @' + rsp)):
                rc, compiled, err = self.build_linux({var: val})
                self.assertEqual(rc, 2, (var, err))
                self.assertFalse(compiled, var)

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

    def test_enum_q_source_guards_long_double_width(self):
        """The tail penalty's constants assume a 64-bit mantissa (A.6 review, finding 4): the source
        refuses LDBL_MANT_DIG < 64 (a binary64 long double)."""
        with open(SRC, encoding='utf-8') as fh:
            src = fh.read()
        self.assertIn('#if LDBL_MANT_DIG < 64', src)

    @unittest.skipUnless(GCC, 'needs a C compiler')
    def test_enum_q_refuses_a_binary64_long_double(self):
        """-mlong-double-64 (x86 GCC) makes long double a binary64: the build stops at enum_q.c's own
        #error, not at some other line. The normal build is the control."""
        def run(*flags):
            return subprocess.run([GCC, '-fsyntax-only', *flags, SRC], capture_output=True, text=True)
        self.assertEqual(run().returncode, 0)                    # the control: the 80-bit build is accepted
        probe = subprocess.run([GCC, '-dM', '-E', '-mlong-double-64', '-x', 'c', os.devnull],
                               capture_output=True, text=True)
        if probe.returncode != 0 or '#define __LDBL_MANT_DIG__ 53' not in probe.stdout:
            self.skipTest('this gcc cannot simulate a binary64 long double (-mlong-double-64)')
        p = run('-mlong-double-64')
        self.assertNotEqual(p.returncode, 0)
        self.assertIn('LDBL_MANT_DIG', p.stderr)
        self.assertIn('enum_q needs a long double with a 64-bit mantissa', p.stderr)


if __name__ == '__main__':
    unittest.main()
