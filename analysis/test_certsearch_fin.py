"""Tests for rust/certsearch/fin.py, the `fin` suite of suite.py: what ops/fin.sh does for t=14, as dashboard steps
with a time limit.

The searches are not run here (they need the real binary and numpy/scipy): a stand-in binary and stand-in Rust drivers
record how they were called, so the bookkeeping, the engine choice, the time budget and the judge's verdicts are tested.
The claims step runs the real collect.py.

    python3 -m unittest analysis.test_certsearch_fin -v
"""
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CS = os.path.join(REPO, 'rust', 'certsearch')
CUTS = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
sys.path.insert(0, CS)
import fin  # noqa: E402
import parity  # noqa: E402
import suite  # noqa: E402

POSIX = os.name == 'posix'
ENV_KEYS = ('CERTSEARCH', 'T14CUTS_ENGINE', 'T14CUTS_RS_DIR', 'T14CUTS_RS_SHA256', 'T14CUTS_RS_ALLOW_UNPINNED', 'T14CUTS_SUFFIX',
            'T14CUTS_L2OUT', 'T14CUTS_ONLY', 'T14CUTS_LMIN', 'T14CUTS_LMAX', 'T14CUTS_FBQUICK', 'STUB_SLEEP', 'STUB_FAIL')


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def get(path):
    with open(path) as f:
        return json.load(f)


def run_main(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = fin.main(list(argv))
    return rc, buf.getvalue()


def root_res(case, L, cls, lo, hi, excluded, err=None):
    return dict(case=case, L=L, mask=0, cls=list(cls), lo=lo, hi=hi, groups=['c5', 'c7'], excluded=list(excluded),
                survivors={}, err=err, leaves=1, solves=1, sec=1.0, file='x.jsonl')


WINDOWS = parity.windows([('A0', 7, 0, 48, 58), ('B1', 7, 0, 36, 49)])       # the windows file of drive2.py, built by certify2
WINDOWS['t=13 A0 L=3'] = dict(lo=1, hi=2, alive={'0': [1, 2]})                  # another t: no cell of this suite

DRIVER_STUB = textwrap.dedent('''\
    import json, os, subprocess, sys, time
    out = sys.argv[2]
    json.dump(dict(argv=sys.argv[1:], suffix=os.environ.get('T14CUTS_SUFFIX'), binary=os.environ.get('CERTSEARCH'),
                   lmin=os.environ.get('T14CUTS_LMIN'), fbquick=os.environ.get('T14CUTS_FBQUICK'), rs_dir=os.environ.get('T14CUTS_RS_DIR'),
                   knobs=sorted(k for k in os.environ if k.startswith('CERTSEARCH_') or k == 'T14CUTS_M3')),
              open(os.path.join(out, '%(name)s_args.json'), 'w'))
    open(os.path.join(out, '%(name)s_pid'), 'w').write(str(os.getpid()))
    if os.environ.get('STUB_SLEEP'):
        open(os.path.join(out, 'fb_t14_A0_L7_m0_c11_50.tmp'), 'w').write('{"cut')       # what a killed driver leaves
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])      # a worker, as the real drivers have
        open(os.path.join(out, '%(name)s_child_pid'), 'w').write(str(child.pid))
        time.sleep(float(os.environ['STUB_SLEEP']))
    if os.environ.get('STUB_FAIL'):
        sys.exit(3)
    ''')
DRIVE2_STUB = textwrap.dedent('''\
    import json, os, time
    def job(a):
        case, L, mask, cls, lo, hi, outdir, mx, groups = a
        name = 'root_t14_%s_L%d_m%d_c%d%d_%d_%d' % (case, L, mask, cls[0], cls[1], lo, hi)
        if os.environ.get('STUB_SLEEP'):
            open(os.path.join(outdir, name + '.jsonl'), 'w').write('{"cut')              # what a job that is killed leaves
            time.sleep(float(os.environ['STUB_SLEEP']))
        open(os.path.join(outdir, 'redone_%s_%d.txt' % (case, L)), 'w').write('x')
        r = dict(case=case, L=L, mask=mask, cls=list(cls), lo=lo, hi=hi, excluded=[], survivors={}, leaves=0, solves=0, sec=0.0, err=None)
        # the real job writes its result file; a job without one counts as not redone
        json.dump(r, open(os.path.join(outdir, name + '.res.json'), 'w'))
        return r
    ''')


class Fixture(unittest.TestCase):
    """A finished-results folder, a windows file and (POSIX) a stand-in Rust engine."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.results = os.path.join(d, 'src')
        self.out = os.path.join(d, 'out')
        self.windows = os.path.join(d, 'windows.json')
        put(self.windows, WINDOWS)
        for cls in ((1, 1), (1, 0), (0, 1), (0, 0)):
            ex = [a for a in range(48, 59) if not (cls == (0, 0) and a == 50)]
            put(os.path.join(self.results, 'root_t14_A0_L7_m0_c%d%d_48_58.res.json' % cls), root_res('A0', 7, cls, 48, 58, ex))
            put(os.path.join(self.results, 'root_t14_A0_L7_m0_c%d%d_48_58.jsonl' % cls), '')
        self.rs = os.path.join(d, 'rs')
        for n in ('drive2', 'drive_l2', 'leafdrive'):
            put(os.path.join(self.rs, 'rs_%s.py' % n), DRIVE2_STUB if n == 'drive2' else '')
        for n in ('fallback', 'push'):
            put(os.path.join(self.rs, 'rs_%s.py' % n), DRIVER_STUB % dict(name=n))
        self.binary = os.path.join(self.rs, 'certsearch')
        put(self.binary, '#!/bin/sh\necho "linear program: ok"\n')
        if POSIX:
            os.chmod(self.binary, 0o755)
        self.env = {k: v for k, v in os.environ.items() if k not in ENV_KEYS}
        patcher = mock.patch.dict(os.environ, self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def listing(self, d):
        return sorted(os.path.relpath(os.path.join(r, f), d) for r, _ds, fs in os.walk(d) for f in fs)

    def prepare(self, engine='python', **kw):
        args = ['prepare', self.out, '--results', self.results, '--windows', self.windows, '--engine', engine]
        if engine == 'rust':
            args += ['--search', self.binary, '--rs-dir', self.rs]
        for k, v in kw.items():
            args += ['--' + k, str(v)]
        return run_main(*args)

    def work(self, name):
        return os.path.join(self.out, 'fin', 'results', name)


class Cells(unittest.TestCase):
    def test_cells_are_the_t14_keys_of_the_windows_file(self):
        self.assertEqual(fin.cells_of(WINDOWS), [('A', 14, 0, 7), ('B', 14, 1, 7)])
        self.assertEqual(fin.cells_of({'t=14 X0 L=7': {}, 'garbage': {}}), [])


class Plan(unittest.TestCase):
    CELLS = [('A', 14, 0, 7), ('B', 14, 1, 7)]

    def plan(self, engine='rust', suites=('fin',)):
        return suite.plan(set(suites), '/o', 4, dict(results='/r', windows='/w', engine=engine, lmin=7, sets='c5,c7', check_min=99,
                                                     cells=self.CELLS))

    def test_the_steps_and_their_order(self):
        names = [s.name for s in self.plan()]
        self.assertEqual(names, ['selftest', 'fin-prepare', 'fin-redo', 'fin-fallback', 'fin-push', 'fin-claims', 'fin-check'])

    def test_the_python_engine_runs_no_binary_so_it_has_no_selftest(self):
        self.assertNotIn('selftest', [s.name for s in self.plan('python')])
        self.assertIn('selftest', [s.name for s in self.plan('python', ('fin', 'gate'))])

    def test_default_suites_do_not_include_fin(self):
        self.assertFalse([s for s in suite.plan({'gate', 'bench'}, '/o', 4) if s.name.startswith('fin-')])

    def test_search_steps_share_a_budget_and_the_judge_always_runs(self):
        steps = {s.name: s for s in self.plan()}
        self.assertEqual([n for n, s in steps.items() if s.kind == 'search'], ['fin-redo', 'fin-fallback', 'fin-push'])
        for n in ('fin-redo', 'fin-fallback', 'fin-push'):
            self.assertIn('{BUDGET}', steps[n].argv)
        for n in ('fin-claims', 'fin-check'):
            self.assertNotIn('{BUDGET}', steps[n].argv)
            self.assertEqual(steps[n].kind, 'fin')
        self.assertEqual(steps['fin-check'].limit_min, 99)

    def test_every_step_covers_every_cell(self):
        for s in self.plan():
            if s.name.startswith('fin-'):
                self.assertEqual(s.cells, self.CELLS, s.name)

    def test_the_cells_share_one_progress_and_say_so_to_the_dashboard(self):
        # No fin step works on one cell: each works on the whole results folder. Every cell would show the same bar,
        # so the run names them in stages.json and the dashboard draws one row.
        steps = self.plan()
        self.assertTrue(all(s.shared for s in steps if s.name.startswith('fin-')))
        with tempfile.TemporaryDirectory() as d:
            done = {}
            feed = suite.Feed(d, steps, done, time.time())
            feed.start('running')
            done['fin-prepare'] = {'ok': True, 'sec': 1.0, 'ran': True}
            feed.begin(steps[2])
            stages = get(os.path.join(d, 'stages.json'))
            self.assertEqual(stages['shared_cells'], ['A|14|0|7', 'B|14|1|7'])
            self.assertEqual(stages['shows'], suite.SHOWS)       # what the program shows, for the page (a program has no action marks)
            self.assertFalse(stages['shows']['action_marks'])
            ck = [get(os.path.join(d, 'ckpt', 'split_%s_%d_%d_%d.json' % c)) for c in self.CELLS]
            self.assertEqual([(c['subtasks_done'], len(c['queue'])) for c in ck], [(1, 5), (1, 5)])   # six fin steps per cell, one done

    def test_a_run_that_measures_each_cell_shares_nothing(self):
        steps = suite.plan({'bench'}, '/o', 4)
        with tempfile.TemporaryDirectory() as d:
            feed = suite.Feed(d, steps, {}, time.time())
            feed.start('running')
            self.assertEqual(get(os.path.join(d, 'stages.json'))['shared_cells'], [])

    def test_the_budget_left_is_the_limit_less_the_seconds_spent(self):
        self.assertAlmostEqual(suite.budget_left(720, 60), 48.0)
        self.assertEqual(suite.budget_left(7200, 60), 0.0)
        self.assertEqual(suite.budget_left(0, 60), 60.0)

    def test_the_spent_seconds_survive_in_a_file_and_a_bad_file_counts_as_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'budget_spent.json')
            self.assertEqual(suite.read_spent(p), 0.0)
            put(p, {'sec': 123.5})
            self.assertEqual(suite.read_spent(p), 123.5)
            put(p, 'not json')
            self.assertEqual(suite.read_spent(p), 0.0)

    def test_judge_reads_the_fin_line_and_the_exit_code(self):
        self.assertEqual(suite.judge_fin(0, 'x\nFIN OK: done')[0], True)
        self.assertEqual(suite.judge_fin(1, 'FIN FAILED: boom'), (False, 'FAILED: boom'))
        self.assertFalse(suite.judge_fin(0, 'FIN FAILED: boom')[0])
        self.assertFalse(suite.judge_fin(0, 'no marker')[0])
        self.assertFalse(suite.judge_fin(1, 'FIN OK: but the exit code says no')[0])


class SuiteArguments(Fixture):
    def run_suite(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = suite.main(list(args))
        return rc, buf.getvalue()

    def test_fin_needs_results_and_windows(self):
        rc, text = self.run_suite(self.out, '--suites', 'fin', '--list')
        self.assertEqual(rc, 2)
        self.assertIn('--results and --windows', text)

    def test_a_windows_file_without_t14_cells_is_refused(self):
        put(self.windows, {'t=13 A0 L=3': {}})
        rc, text = self.run_suite(self.out, '--suites', 'fin', '--results', self.results, '--windows', self.windows, '--list')
        self.assertEqual(rc, 2)
        self.assertIn('no cell of t=14', text)

    def test_list_prints_the_steps(self):
        rc, text = self.run_suite(self.out, '--suites', 'fin', '--engine', 'python', '--results', self.results,
                                  '--windows', self.windows, '--list')
        self.assertEqual(rc, 0, text)
        self.assertIn('fin-check', text)
        self.assertNotIn('selftest', text)


class Dashboard(Fixture):
    def test_the_cells_are_the_cells_of_the_windows_file(self):
        steps = suite.plan({'fin'}, self.out, 2, dict(results=self.results, windows=self.windows, engine='python', lmin=7, sets='-',
                                                       check_min=5, cells=fin.cells_of(WINDOWS)))
        done = {}
        folder = os.path.join(self.tmp.name, 'feed')
        feed = suite.Feed(folder, steps, done, 0.0)
        feed.start()
        self.assertEqual(sorted(tuple(c) for c in get(os.path.join(folder, 'run.json'))['cells']), [('A', 14, 0, 7), ('B', 14, 1, 7)])
        self.assertEqual(get(os.path.join(folder, 'stages.json'))['cells_done'], 0)
        for s in steps:
            done[s.name] = {'ok': True, 'sec': 1.0, 'ran': True}
        feed.write()
        st = get(os.path.join(folder, 'stages.json'))
        self.assertEqual((st['cells_done'], st['failed']), (2, 0))


class Prepare(Fixture):
    def test_the_results_are_copied_and_the_original_is_not_touched(self):
        before = self.listing(self.results)
        rc, text = self.prepare()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.listing(self.results), before)
        self.assertEqual(sorted(os.listdir(os.path.join(self.out, 'fin', 'results'))), sorted(os.path.basename(f) for f in before))
        self.assertIn('engine: python', text)
        self.assertIn('FIN OK:', text.splitlines()[-1])

    def test_one_checker_is_copied_and_its_sha_is_recorded(self):
        self.assertEqual(self.prepare()[0], 0)
        lib = fin.lib(self.out)
        for f in ('rootgen.py', 'certify2.py', 'recheck.py'):
            self.assertTrue(os.path.exists(os.path.join(lib, f)), f)
        self.assertEqual(get(os.path.join(self.out, 'fin', 'fin.json'))['checker_sha256'], fin.sha256(os.path.join(CUTS, 'certify2.py')))

    def test_a_second_prepare_reuses_the_copy_and_keeps_work_done_in_it(self):
        self.assertEqual(self.prepare()[0], 0)
        put(self.work('fb_t14_extra.res.json'), {})
        rc, text = self.prepare()
        self.assertEqual(rc, 0, text)
        self.assertIn('reused', text)
        self.assertTrue(os.path.exists(self.work('fb_t14_extra.res.json')))

    def test_a_half_made_copy_is_thrown_away(self):
        put(os.path.join(self.out, 'fin', 'results', 'stale.txt'), 'x')        # a copy without its marker
        self.assertEqual(self.prepare()[0], 0)
        self.assertFalse(os.path.exists(self.work('stale.txt')))

    def test_missing_or_empty_results_fail(self):
        self.results = os.path.join(self.tmp.name, 'nowhere')
        rc, text = self.prepare()
        self.assertEqual(rc, 1)
        self.assertIn('FIN FAILED', text)
        os.makedirs(self.results)
        self.assertEqual(self.prepare()[0], 1)

    def test_a_windows_file_without_t14_cells_fails(self):
        put(self.windows, {'t=13 A0 L=3': {}})
        self.assertEqual(self.prepare()[0], 1)

    def test_a_copy_of_another_folder_is_not_reused(self):
        self.assertEqual(self.prepare()[0], 0)
        other = os.path.join(self.tmp.name, 'other')
        put(os.path.join(other, 'root_t14_A0_L7_m0_c11_48_58.res.json'), root_res('A0', 7, (1, 1), 48, 58, [48]))
        self.results = other
        rc, text = self.prepare()
        self.assertEqual(rc, 1)
        self.assertIn('use a new output folder', text)

    def test_the_output_folder_may_not_contain_or_be_the_results(self):
        real = self.results
        self.out = os.path.join(real, 'inside')                      # the output folder is inside the results: the copy would copy itself
        self.assertEqual(self.prepare()[0], 1)
        self.out = real                                              # the results folder is the output folder
        self.assertEqual(self.prepare()[0], 1)
        self.out = os.path.join(self.tmp.name, 'out2')               # the results are the copy the output folder made: rmtree would delete them
        self.assertEqual(self.prepare()[0], 0)
        self.results = self.work('')
        self.assertEqual(self.prepare()[0], 1)
        self.assertTrue(os.path.exists(self.work('root_t14_A0_L7_m0_c11_48_58.res.json')))

    def test_a_bad_engine_name_fails(self):
        rc, text = self.prepare('perl')
        self.assertEqual(rc, 1)
        self.assertIn('rust or python', text)

    def test_the_rust_engine_needs_a_binary(self):
        rc, text = run_main('prepare', self.out, '--results', self.results, '--windows', self.windows, '--engine', 'rust')
        self.assertEqual(rc, 1)
        self.assertIn('--search', text)
        self.assertEqual(run_main('prepare', self.out, '--results', self.results, '--windows', self.windows, '--engine', 'rust',
                                  '--search', os.path.join(self.tmp.name, 'nope'))[0], 1)

    @unittest.skipUnless(POSIX, 'the stand-in binary is a script')
    def test_the_rust_engine_is_pinned_to_the_binary_and_reported(self):
        rc, text = self.prepare('rust')
        self.assertEqual(rc, 0, text)
        self.assertIn('engine: rust certsearch', text)
        self.assertIn('(pinned)', text)
        self.assertEqual(get(os.path.join(self.out, 'fin', 'fin.json'))['search_sha256'], fin.sha256(self.binary))

    @unittest.skipUnless(POSIX, 'the stand-in binary is a script')
    def test_a_binary_that_fails_its_selftest_stops_prepare_and_no_other_engine_runs(self):
        put(self.binary, '#!/bin/sh\necho broken\nexit 1\n')
        os.chmod(self.binary, 0o755)
        rc, text = self.prepare('rust')
        self.assertEqual(rc, 1)
        self.assertIn('cannot be used', text)
        self.assertIn('other engine was not tried', text)


@unittest.skipUnless(POSIX, 'the stand-in binary is a script')
class SearchSteps(Fixture):
    def setUp(self):
        super().setUp()
        rc, text = self.prepare('rust', sets='c5,c7;c8', lmin=6)
        self.assertEqual(rc, 0, text)

    def test_fallback_goes_through_the_rust_driver_with_the_binary_set(self):
        rc, text = run_main('fallback', self.out, '--workers', '3')
        self.assertEqual(rc, 0, text)
        a = get(self.work('fallback_args.json'))
        self.assertEqual(a['argv'], [fin.lib(self.out), self.work(''.rstrip(os.sep)).rstrip(os.sep), '3', '14'])
        self.assertEqual(a['binary'], self.binary)
        self.assertIn('FIN OK: fallback done', text)

    def test_push_gets_lmin_node_limit_sets_and_its_own_suffix(self):
        rc, text = run_main('push', self.out, '--workers', '2')
        self.assertEqual(rc, 0, text)
        a = get(self.work('push_args.json'))
        self.assertEqual(a['argv'][2:], ['2', '14', '6', '200000', 'c5,c7;c8'])
        self.assertEqual(a['suffix'], 'y')

    def test_no_push_sets_means_no_push(self):
        self.prepare('rust', sets='-')
        rc, text = run_main('push', self.out)
        self.assertEqual(rc, 0, text)
        self.assertIn('push skipped', text)
        self.assertFalse(os.path.exists(self.work('push_args.json')))

    def test_a_driver_that_fails_fails_the_step(self):
        with mock.patch.dict(os.environ, {'STUB_FAIL': '1'}):
            rc, text = run_main('fallback', self.out)
        self.assertEqual(rc, 1)
        self.assertIn('FIN FAILED: fallback exit', text)

    def test_the_time_budget_stops_the_step_removes_cut_off_files_and_says_partial(self):
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '60'}):
            rc, text = run_main('fallback', self.out, '--budget-min', '0.02')
        self.assertEqual(rc, 0, text)
        last = text.strip().splitlines()[-1]
        self.assertTrue(last.startswith('FIN OK:') and 'PARTIAL' in last, last)
        self.assertFalse(os.path.exists(self.work('fb_t14_A0_L7_m0_c11_50.tmp')))      # clean_partial.py removed it
        with open(self.work('fallback_pid')) as pf:
            pid = int(pf.read())
        with open(self.work('fallback_child_pid')) as pf:
            child = int(pf.read())
        end = time.time() + 5
        while time.time() < end and (self.alive(pid) or self.alive(child)):
            time.sleep(0.1)
        self.assertFalse(self.alive(pid), 'the driver is still running')
        self.assertFalse(self.alive(child), 'a worker of the driver is still running')

    def test_a_used_up_budget_skips_the_step_as_partial(self):
        rc, text = run_main('push', self.out, '--budget-min', '0')
        self.assertEqual(rc, 0, text)
        self.assertIn('PARTIAL', text.strip().splitlines()[-1])
        self.assertFalse(os.path.exists(self.work('push_args.json')))

    def test_a_driver_that_finishes_inside_the_budget_is_not_partial(self):
        rc, text = run_main('fallback', self.out, '--budget-min', '5')
        self.assertEqual(rc, 0, text)
        self.assertNotIn('PARTIAL', text)

    def test_redo_redoes_only_crashed_jobs_through_the_engine(self):
        put(self.work('root_t14_A0_L7_m0_c11_48_58.res.json'),
            root_res('A0', 7, (1, 1), 48, 58, [], err="RuntimeError('boom')"))
        rc, text = run_main('redo', self.out, '--workers', '1')
        self.assertEqual(rc, 0, text)
        self.assertIn('engine: rust', text)
        self.assertIn('1 crashed jobs redone', text)
        self.assertTrue(os.path.exists(self.work('redone_A0_7.txt')))

    def test_the_callers_environment_cannot_change_the_pin_the_drivers_or_the_search(self):
        hostile = {'T14CUTS_RS_SHA256': 'f' * 64, 'T14CUTS_RS_ALLOW_UNPINNED': '1', 'T14CUTS_RS_DIR': os.path.join(self.tmp.name, 'nowhere'),
                   'CERTSEARCH': '/bin/false', 'T14CUTS_LMIN': '99', 'T14CUTS_FBQUICK': '5', 'T14CUTS_ENGINE': 'python',
                   'CERTSEARCH_SEED': '0', 'CERTSEARCH_LPRULE': 'x', 'T14CUTS_M3': '1'}
        with mock.patch.dict(os.environ, hostile):
            rc, text = run_main('fallback', self.out)
        self.assertEqual(rc, 0, text)
        a = get(self.work('fallback_args.json'))
        self.assertEqual((a['binary'], a['rs_dir']), (self.binary, self.rs))
        self.assertEqual((a['lmin'], a['fbquick'], a['knobs']), (None, None, []))
        # and a binary replaced after prepare is still refused, whatever pin the caller names
        put(self.binary, '#!/bin/sh\necho "linear program: ok"\n# replaced\n')
        os.chmod(self.binary, 0o755)
        with mock.patch.dict(os.environ, {'T14CUTS_RS_SHA256': fin.sha256(self.binary), 'T14CUTS_RS_ALLOW_UNPINNED': '1'}):
            self.assertEqual(run_main('fallback', self.out)[0], 1)

    def test_stopping_the_step_stops_the_driver_and_its_workers(self):
        env = dict(os.environ, STUB_SLEEP='120')
        p = subprocess.Popen([sys.executable, os.path.join(CS, 'fin.py'), 'fallback', self.out], env=env,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pids = [self.work('fallback_pid'), self.work('fallback_child_pid')]
        try:
            end = time.time() + 30
            while time.time() < end and not all(os.path.exists(x) and os.path.getsize(x) for x in pids):
                time.sleep(0.1)
            self.assertTrue(all(os.path.exists(x) for x in pids), 'the stand-in driver did not start')
            driver, child = (self.read_int(x) for x in pids)
            p.send_signal(signal.SIGTERM)                                   # what the suite sends a step it stops
            self.assertEqual(p.wait(timeout=60), 128 + signal.SIGTERM)
            end = time.time() + 10
            while time.time() < end and any(self.alive(x) for x in (driver, child)):
                time.sleep(0.1)
            self.assertFalse(self.alive(driver), 'the driver is still running')
            self.assertFalse(self.alive(child), 'a worker of the driver is still running')
        finally:
            if p.poll() is None:
                p.kill()

    @staticmethod
    def read_int(path):
        with open(path) as f:
            return int(f.read())

    @staticmethod
    def alive(pid):
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        try:                                    # a zombie that has not been reaped yet is not running
            with open('/proc/%d/stat' % pid) as f:
                return f.read().rsplit(')', 1)[1].split()[0] != 'Z'
        except OSError:
            return True

    def test_a_redo_cut_short_puts_back_the_results_of_the_jobs_it_did_not_reach(self):
        name = 'root_t14_A0_L7_m0_c11_48_58'
        crashed = root_res('A0', 7, (1, 1), 48, 58, [], err="RuntimeError('boom')")
        put(self.work(name + '.res.json'), crashed)
        put(self.work(name + '.jsonl'), '{"a": 1}\n')
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '60'}):
            rc, text = run_main('redo', self.out, '--workers', '1', '--budget-min', '0.03')
        self.assertEqual(rc, 0, text)
        self.assertIn('PARTIAL', text.strip().splitlines()[-1])
        self.assertIn('earlier results were put back', text)
        self.assertIn('0 of 1 crashed jobs redone', text)                         # a cut redo does not claim work it did not do
        self.assertEqual(get(self.work(name + '.res.json')), crashed)             # the input's own result, not nothing
        with open(self.work(name + '.jsonl')) as f:
            self.assertEqual(f.read(), '{"a": 1}\n')                              # and its certificate file, not a cut-off one

    def test_a_redo_cut_short_leaves_no_half_written_certificate_file_when_the_job_had_none(self):
        name = 'root_t14_A0_L7_m0_c11_48_58'
        crashed = root_res('A0', 7, (1, 1), 48, 58, [], err="RuntimeError('boom')")
        put(self.work(name + '.res.json'), crashed)                               # a crashed Rust job: no certificate file at all
        os.remove(self.work(name + '.jsonl'))
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '60'}):
            rc, text = run_main('redo', self.out, '--workers', '1', '--budget-min', '0.03')
        self.assertEqual(rc, 0, text)
        self.assertEqual(get(self.work(name + '.res.json')), crashed)
        self.assertFalse(os.path.exists(self.work(name + '.jsonl')), 'a cut-off certificate file is left next to the restored result')

    def test_a_resumed_redo_with_no_budget_still_puts_the_saved_results_back(self):
        name = 'root_t14_A0_L7_m0_c11_48_58'
        crashed = root_res('A0', 7, (1, 1), 48, 58, [], err="RuntimeError('boom')")
        put(self.work(name + '.res.json'), crashed)
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '60'}):
            self.assertEqual(run_main('redo', self.out, '--workers', '1', '--budget-min', '0.03')[0], 0)
        os.remove(self.work(name + '.res.json'))               # as if the first run had been stopped after redo_errors.py deleted it
        rc, text = run_main('redo', self.out, '--budget-min', '0')
        self.assertEqual(rc, 0, text)
        self.assertEqual(get(self.work(name + '.res.json')), crashed)

    def test_a_worker_that_ignores_sigterm_is_killed_after_the_grace_period(self):
        pidfile = os.path.join(self.tmp.name, 'deaf_pid')
        code = ("import subprocess, sys, time\n"
                "c = subprocess.Popen([sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'])\n"
                "open(%r, 'w').write(str(c.pid))\ntime.sleep(60)\n" % pidfile)
        t0 = time.time()
        with mock.patch.object(fin, 'GRACE_SEC', 2), contextlib.redirect_stdout(io.StringIO()):
            rc, _text, cut = fin.run_logged([sys.executable, '-c', code], dict(os.environ), 0.03)
        self.assertTrue(cut)
        self.assertLess(time.time() - t0, 20)                                       # not the 60 s the worker would sleep
        self.assertFalse(self.alive(self.read_int(pidfile)), 'the worker that ignored SIGTERM is still running')

    def test_the_command_starts_with_sigterm_and_sigint_not_blocked(self):
        # run_logged blocks both while it starts the command; the command must not inherit that, or it ignores a stop
        code = "import signal; print('blocked', sorted(int(s) for s in signal.pthread_sigmask(signal.SIG_BLOCK, [])))"
        with contextlib.redirect_stdout(io.StringIO()):
            rc, text, _cut = fin.run_logged([sys.executable, '-c', code], dict(os.environ))
        self.assertEqual(rc, 0, text)
        blocked = [int(x) for x in text.split('[', 1)[1].split(']')[0].split(',') if x.strip()]
        self.assertNotIn(int(signal.SIGTERM), blocked)
        self.assertNotIn(int(signal.SIGINT), blocked)

    def test_a_worker_that_outlives_the_driver_is_stopped(self):
        pidfile = os.path.join(self.tmp.name, 'outlived_pid')
        code = ("import subprocess, sys\n"
                "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                "open(%r, 'w').write(str(c.pid))\n" % pidfile)                    # the driver exits at once, its worker does not
        t0 = time.time()
        with mock.patch.object(fin, 'GRACE_SEC', 2), contextlib.redirect_stdout(io.StringIO()):
            fin.run_logged([sys.executable, '-c', code], dict(os.environ))
        self.assertLess(time.time() - t0, 20)
        self.assertFalse(self.alive(self.read_int(pidfile)), 'the worker is still running')

    def test_a_redo_that_finishes_puts_nothing_back(self):
        name = 'root_t14_A0_L7_m0_c11_48_58'
        put(self.work(name + '.res.json'), root_res('A0', 7, (1, 1), 48, 58, [], err="RuntimeError('boom')"))
        rc, text = run_main('redo', self.out, '--workers', '1')
        self.assertEqual(rc, 0, text)
        self.assertIn('0 crashed jobs not redone', text)
        self.assertIn('1 of 1 crashed jobs redone', text)
        self.assertTrue(os.path.exists(self.work('redone_A0_7.txt')))

    def test_a_binary_replaced_after_prepare_is_refused(self):
        put(self.binary, '#!/bin/sh\necho "linear program: ok"\n# replaced\n')
        os.chmod(self.binary, 0o755)
        rc, text = run_main('fallback', self.out)
        self.assertEqual(rc, 1, text)
        self.assertFalse(os.path.exists(self.work('fallback_args.json')))          # nothing ran, and not the other engine either


class Claims(Fixture):
    def test_claims_are_written_from_the_copy_and_cut_off_files_are_removed(self):
        put(os.path.join(self.results, 'root_t14_A0_L7_m0_c11_50_50.jsonl'), '{"cut')          # a job that never finished
        put(os.path.join(self.results, 'claims_t14.jsonl'), '{"stale": 1}\n')
        self.assertEqual(self.prepare()[0], 0)
        rc, text = run_main('claims', self.out)
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.exists(self.work('root_t14_A0_L7_m0_c11_50_50.jsonl')))
        with open(self.work('claims_t14.jsonl')) as f:
            claims = [json.loads(l) for l in f]
        self.assertEqual([(c['case'], c['mask'], c['range']) for c in claims], [('A0', 0, [48, 49]), ('A0', 0, [51, 58])])
        self.assertTrue(os.path.exists(os.path.join(self.results, 'claims_t14.jsonl')))        # the original still has its own file
        self.assertIn('2 claim records', text)


class Check(Fixture):
    def recheck_says(self, summary, sha=None):
        sha = sha or fin.sha256(os.path.join(CUTS, 'certify2.py'))
        put(os.path.join(fin.lib(self.out), 'recheck.py'),
            'import sys\nprint("certify2.py sha256 %s")\nprint(%r)\nsys.exit(%d)\n' % (sha, summary[0], summary[1]))
        return run_main('check', self.out)

    LINE = 'groups 2; certificates: %d checked, %d failed; root claims: 5 checked, %d uncovered; leaf claims: 0 checked, %d uncovered'

    def setUp(self):
        super().setUp()
        self.assertEqual(self.prepare()[0], 0)

    def test_clean_passes(self):
        rc, text = self.recheck_says((self.LINE % (1234, 0, 0, 0), 0))
        self.assertEqual(rc, 0, text)
        self.assertIn('1234 certificates checked, 0 failed', text)

    def test_a_failed_certificate_fails_the_step(self):
        self.assertEqual(self.recheck_says((self.LINE % (1234, 1, 0, 0), 0))[0], 1)

    def test_an_uncovered_claim_fails_the_step(self):
        self.assertEqual(self.recheck_says((self.LINE % (1234, 0, 1, 0), 0))[0], 1)
        self.assertEqual(self.recheck_says((self.LINE % (1234, 0, 0, 2), 0))[0], 1)

    def test_zero_certificates_fail_the_step(self):
        self.assertEqual(self.recheck_says((self.LINE % (0, 0, 0, 0), 0))[0], 1)

    def test_a_nonzero_exit_fails_even_with_a_clean_summary(self):
        self.assertEqual(self.recheck_says((self.LINE % (10, 0, 0, 0), 1))[0], 1)

    def test_no_summary_line_fails(self):
        rc, text = self.recheck_says(('RESULT: all certificates passed', 0))
        self.assertEqual(rc, 1)
        self.assertIn('summary line not found', text)

    def test_a_different_checker_than_the_one_prepared_fails(self):
        rc, text = self.recheck_says((self.LINE % (10, 0, 0, 0), 0), sha='0' * 64)
        self.assertEqual(rc, 1)
        self.assertIn('not the one prepared', text)

    def test_the_check_runs_on_the_copy_and_not_the_original(self):
        put(os.path.join(fin.lib(self.out), 'recheck.py'), 'import sys\nopen(sys.argv[1] + "/seen", "w").write("x")\nprint("nothing")\n')
        run_main('check', self.out)
        self.assertTrue(os.path.exists(self.work('seen')))
        self.assertFalse(os.path.exists(os.path.join(self.results, 'seen')))


@unittest.skipUnless(POSIX, 'the stand-in binary is a script')
class WholeSuite(Fixture):
    def test_a_budget_that_runs_out_still_ends_with_claims_and_the_exact_check(self):
        args = [self.out + '_suite', '--suites', 'fin', '--engine', 'rust', '--search', self.binary, '--results', self.results,
                '--windows', self.windows, '--limit-min', '0.03', '--workers', '2', '--rs-dir', self.rs]
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '60'}):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = suite.main(args)
        self.assertEqual(rc, 0, buf.getvalue())
        rows = {}
        with open(os.path.join(self.out + '_suite', 'rows.jsonl')) as f:
            for line in f:
                r = json.loads(line)
                rows[r['name']] = r
        self.assertEqual(list(rows), ['selftest', 'fin-prepare', 'fin-redo', 'fin-fallback', 'fin-push', 'fin-claims', 'fin-check'])
        for n in ('selftest', 'fin-prepare', 'fin-redo', 'fin-fallback', 'fin-push', 'fin-claims'):
            self.assertTrue(rows[n]['ok'], (n, rows[n]['note']))
        summary = get(os.path.join(self.out + '_suite', 'summary.json'))
        self.assertEqual(summary['incomplete'], ['fin-fallback', 'fin-push'])
        self.assertGreater(get(os.path.join(self.out + '_suite', 'budget_spent.json'))['sec'], 0)
        self.assertIn('PARTIAL', rows['fin-fallback']['note'])
        # the stand-in results hold no certificate, so the exact check itself says no: the verdict is not PASSED
        self.assertEqual(rows['fin-check']['ok'], False)
        self.assertEqual(summary['verdict'], 'FAILED')


if __name__ == '__main__':
    unittest.main()
