"""Tests for gen/engine.py, the one place that picks the certificate-search engine (T14CUTS_ENGINE: rust by default,
or python), and for the ops scripts that go through it.  Stand-in binary and drivers, so no Rust toolchain is needed.

    python3 -m unittest analysis.test_certsearch_engine -v
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CUTS = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
GEN = os.path.join(CUTS, 'gen')
OPS = os.path.join(CUTS, 'ops')
POSIX = os.name == 'posix'
sys.path.insert(0, GEN)
import engine  # noqa: E402

DRIVERS = ('drive2', 'fallback', 'push', 'drive_l2', 'leafdrive')
RS_STUB = textwrap.dedent('''\
    import os, sys
    print('RUST %s CERTSEARCH=%s' % (' '.join(sys.argv[1:]), os.environ.get('CERTSEARCH')))
    ''')
PY_STUB = "import sys\nprint('PYTHON ' + ' '.join(sys.argv[1:]))\n"


def write(path, text, mode=None):
    with open(path, 'w') as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.rs = os.path.join(self.tmp, 'rs')
        os.makedirs(self.rs)
        for n in DRIVERS:
            write(os.path.join(self.rs, 'rs_%s.py' % n), RS_STUB)
        self.binary = self.fake('echo "linear program: ok"\n')
        self.pin()
        self.env = {'T14CUTS_RS_DIR': self.rs}

    def pin(self, binary=None):
        """The pin file deploy.sh writes next to the binary."""
        binary = binary or self.binary
        with open(binary, 'rb') as f:
            write(binary + '.sha256', hashlib.sha256(f.read()).hexdigest() + '\n')

    def fake(self, body, name='certsearch'):
        return write(os.path.join(self.rs, name), '#!/bin/sh\n' + body, 0o755)

    def sha(self):
        with open(self.binary, 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()

    def refused(self, env, text):
        with self.assertRaises(engine.EngineError) as c:
            engine.resolve(env)
        self.assertIn(text, str(c.exception))


class Choice(Base):
    @unittest.skipUnless(POSIX, 'the stand-in binary is a script')
    def test_rust_is_the_default_unset_or_empty(self):
        self.assertEqual(engine.resolve(self.env).name, 'rust')
        self.assertEqual(engine.resolve(dict(self.env, T14CUTS_ENGINE='')).name, 'rust')

    def test_python_when_asked_for(self):
        e = engine.resolve({'T14CUTS_ENGINE': 'python'})
        self.assertEqual((e.name, e.driver('drive2.py')), ('python', os.path.join(GEN, 'drive2.py')))
        self.assertIn('python', e.line())
        for n in DRIVERS:                       # python is checked for its drivers too
            self.assertTrue(os.path.isfile(e.driver(n)), n)

    def test_anything_else_is_refused(self):
        for bad in ('perl', 'Rust', 'rust,python', ' rust'):
            self.refused(dict(self.env, T14CUTS_ENGINE=bad), 'rust or python')

    @unittest.skipUnless(POSIX, 'the stand-in binary is a script')
    def test_the_drivers_of_each_engine(self):
        e = engine.resolve(self.env)
        for n in DRIVERS:
            self.assertEqual(e.driver(n), os.path.join(self.rs, 'rs_%s.py' % n))
            self.assertEqual(e.driver(n + '.py'), os.path.join(self.rs, 'rs_%s.py' % n))
        with self.assertRaises(engine.EngineError):
            e.driver('collect')


@unittest.skipUnless(POSIX, 'the stand-in binary is a script')
class FailsClosed(Base):
    def test_no_driver_folder(self):
        self.refused({'T14CUTS_RS_DIR': os.path.join(self.tmp, 'nowhere')}, 'no driver folder')

    def test_a_driver_missing(self):
        os.remove(os.path.join(self.rs, 'rs_push.py'))
        self.refused(self.env, 'rs_push.py is missing')

    def test_no_binary(self):
        os.remove(self.binary)
        self.refused(self.env, 'no binary')

    def test_a_binary_that_is_not_executable(self):
        os.chmod(self.binary, 0o644)
        self.refused(self.env, 'not executable')

    def test_a_binary_whose_selftest_fails(self):
        self.fake('echo "linear program: FAILED"\nexit 1\n')
        self.pin()                                  # a pinned binary that does not work
        self.refused(self.env, 'selftest')

    def test_a_binary_that_exits_0_without_the_selftest_line(self):
        self.fake('echo hello\n')
        self.pin()
        self.refused(self.env, 'selftest')

    def test_the_binary_can_be_named_by_certsearch(self):
        other = self.fake('echo "linear program: ok"\n# other\n', name='other')
        self.refused(dict(self.env, CERTSEARCH=other), 'no pin')       # the pin next to certsearch does not cover it
        self.pin(other)
        e = engine.resolve(dict(self.env, CERTSEARCH=other))
        self.assertEqual(e.binary, other)
        self.assertEqual(e.environ({})['CERTSEARCH'], other)
        self.refused(dict(self.env, CERTSEARCH=os.path.join(self.rs, 'gone')), 'no binary')


@unittest.skipUnless(POSIX, 'the stand-in binary is a script')
class Pin(Base):
    def test_a_pin_is_required(self):
        os.remove(self.binary + '.sha256')
        self.refused(self.env, 'no pin')

    def test_unpinned_only_when_allowed_and_the_line_says_so(self):
        os.remove(self.binary + '.sha256')
        e = engine.resolve(dict(self.env, T14CUTS_RS_ALLOW_UNPINNED='1'))
        self.assertFalse(e.pinned)
        self.assertIn('NOT PINNED', e.line())
        self.assertIn(self.sha(), e.line())
        self.refused(dict(self.env, T14CUTS_RS_ALLOW_UNPINNED='yes'), 'no pin')

    def test_a_pin_that_is_not_a_sha256_is_refused_even_when_unpinned_is_allowed(self):
        for bad in ('', '\n', 'deadbeef\n', 'g' * 64 + '\n', self.sha()[:-1] + '\n'):
            write(self.binary + '.sha256', bad)
            self.refused(dict(self.env, T14CUTS_RS_ALLOW_UNPINNED='1'), 'not a sha256')
        self.refused(dict(self.env, T14CUTS_RS_SHA256='abc'), 'not a sha256')

    def test_the_environment_pin(self):
        e = engine.resolve(dict(self.env, T14CUTS_RS_SHA256=self.sha().upper()))
        self.assertTrue(e.pinned)
        self.assertIn('(pinned)', e.line())
        os.remove(self.binary + '.sha256')                  # the environment pin alone is enough
        self.assertTrue(engine.resolve(dict(self.env, T14CUTS_RS_SHA256=self.sha())).pinned)
        self.refused(dict(self.env, T14CUTS_RS_SHA256='0' * 64), 'not the pinned')

    def test_the_pin_file_next_to_the_binary(self):
        write(self.binary + '.sha256', self.sha() + '  certsearch\n')
        self.assertTrue(engine.resolve(self.env).pinned)
        write(self.binary + '.sha256', '1' * 64 + '\n')
        self.refused(self.env, 'not the pinned')

    def test_a_replaced_binary_no_longer_matches_its_pin(self):
        write(self.binary + '.sha256', self.sha() + '\n')
        self.fake('echo "linear program: ok"\n# replaced\n')      # the pin file still has the old sha256
        self.refused(self.env, 'not the pinned')


@unittest.skipUnless(POSIX, 'the stand-in binary is a script')
class Command(Base):
    """engine.py as the ops scripts call it, in a copy with a stand-in Python driver next to it."""

    def setUp(self):
        super().setUp()
        self.gen = os.path.join(self.tmp, 'gen')
        os.makedirs(self.gen)
        shutil.copy(os.path.join(GEN, 'engine.py'), self.gen)
        for n in DRIVERS:
            write(os.path.join(self.gen, n + '.py'), PY_STUB)

    def run_engine(self, *args, **env):
        e = dict(os.environ, **self.env)
        e.pop('T14CUTS_ENGINE', None)
        e.update(env)
        return subprocess.run([sys.executable, os.path.join(self.gen, 'engine.py')] + list(args), env=e, capture_output=True, text=True)

    def test_check_prints_the_engine_line(self):
        p = self.run_engine('check')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('engine: rust certsearch', p.stdout)
        self.assertIn('(pinned)', p.stdout)
        p = self.run_engine('check', T14CUTS_ENGINE='python')
        self.assertEqual((p.returncode, 'engine: python' in p.stdout), (0, True))

    def test_run_goes_to_the_rust_driver_by_default_with_the_binary_set(self):
        p = self.run_engine('run', 'drive2.py', 'LIB', 'WIN', 'OUT')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('RUST LIB WIN OUT CERTSEARCH=%s' % self.binary, p.stdout)
        self.assertNotIn('PYTHON', p.stdout)

    def test_run_goes_to_the_python_driver_when_asked(self):
        p = self.run_engine('run', 'fallback.py', 'LIB', T14CUTS_ENGINE='python')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('PYTHON LIB', p.stdout)
        self.assertNotIn('RUST', p.stdout)

    def test_the_default_without_a_binary_runs_nothing_at_all(self):
        os.remove(self.binary)
        p = self.run_engine('run', 'drive2.py', 'LIB')
        self.assertEqual(p.returncode, 1)
        self.assertIn('ERROR', p.stderr)
        self.assertNotIn('PYTHON', p.stdout + p.stderr)        # no fallback to the other engine
        self.assertNotIn('RUST', p.stdout + p.stderr)
        self.assertEqual(self.run_engine('check').returncode, 1)

    def test_a_name_that_is_not_a_driver_is_refused(self):
        p = self.run_engine('run', 'collect.py')
        self.assertEqual(p.returncode, 1)
        self.assertNotIn('RUST', p.stdout)

    def test_no_arguments_print_the_help(self):
        p = self.run_engine()
        self.assertEqual(p.returncode, 2)
        self.assertIn('FAILS CLOSED', p.stdout)


class OpsScripts(unittest.TestCase):
    """The scripts that start the search go through engine.py; none starts a driver of the search directly."""
    BARE = re.compile(r'python3?(\s+-\S+)*\s+(\S*/)?(drive2|fallback|push|drive_l2|leafdrive)\.py')

    def read(self, path):
        with open(path, encoding='utf-8') as f:
            return f.read()

    def test_scripts_check_the_engine_and_start_no_driver_directly(self):
        for name in ('fin.sh', 'fin2.sh', 'close.sh'):
            text = self.read(os.path.join(OPS, name))
            self.assertIn('python3 engine.py check', text, name)
            if name != 'close.sh':
                self.assertIn('python3 engine.py check || exit 1', text, name)
            self.assertIn('python3 engine.py run ', text, name)
            self.assertIsNone(self.BARE.search(text), name)

    def test_the_commands_in_jobs_md_go_through_engine_py(self):
        text = self.read(os.path.join(OPS, 'jobs.md'))
        self.assertIsNone(self.BARE.search(text))
        self.assertIn('engine.py run drive2.py', text)

    def test_close_stops_the_search_before_it_asks_for_the_engine_and_still_ends_without_one(self):
        text = self.read(os.path.join(OPS, 'close.sh'))
        self.assertLess(text.index('pkill -f "drive2.py'), text.index('python3 engine.py check'))
        self.assertIn('ENGINE_OK=0', text)
        self.assertEqual(text.count('[ $ENGINE_OK = 1 ] && '), 2)          # both retry sweeps need the engine
        for step in ('clean_partial.py', 'collect.py', 'recheck.py'):      # the ending does not
            line = [l for l in text.splitlines() if step in l][0]
            self.assertNotIn('ENGINE_OK', line)

    def test_deploy_checks_the_copy_before_it_replaces_the_binary(self):
        text = self.read(os.path.join(CUTS, '..', '..', 'rust', 'certsearch', 'deploy.sh'))
        self.assertLess(text.index('SHA256 MISMATCH after copy'), text.index('mv ~/t14port/drivers/certsearch.new'))
        self.assertIn('SELFTEST FAILED', text)
        self.assertIn('certsearch.sha256', text)
        self.assertIn("|| exit 1", text.split('gzip -c "$BIN"')[1].splitlines()[0])

    def test_deploy_finds_the_ops_folder_where_q_sh_caches_the_address(self):
        text = self.read(os.path.join(REPO, 'rust', 'certsearch', 'deploy.sh'))
        m = re.search(r'OPSDIR="\$\(dirname "\$\(dirname "\$here"\)"\)/([^"]+)"', text)
        self.assertIsNotNone(m, 'deploy.sh does not set OPSDIR from the repo root')
        ops = os.path.join(REPO, *m.group(1).split('/'))
        self.assertTrue(os.path.isfile(os.path.join(ops, 'q.sh')), ops)       # the folder q.sh lives in, which writes .addr_*
        self.assertEqual(os.path.realpath(ops), os.path.realpath(OPS))

    def test_the_node_address_cache_is_ignored_by_git(self):
        p = subprocess.run(['git', 'check-ignore', '-q', os.path.join(OPS, '.addr_some-cluster')], cwd=REPO)
        self.assertEqual(p.returncode, 0, 'ops/.addr_<cluster> (login name and IP) is not in .gitignore')

    def test_the_checker_is_not_routed_through_the_engine(self):
        for name in ('fin.sh', 'fin2.sh', 'close.sh'):
            self.assertIn('python3 recheck.py', self.read(os.path.join(OPS, name)), name)

    def test_the_bundle_carries_engine_py(self):
        # make_bundle.sh copies gen/*.py, so the file is on the node next to the drivers
        self.assertIn('gen/*.py', self.read(os.path.join(OPS, 'make_bundle.sh')))
        self.assertTrue(os.path.isfile(os.path.join(GEN, 'engine.py')))


if __name__ == '__main__':
    unittest.main()
