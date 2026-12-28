"""Tests for rust/certsearch/compare.py, the `compare` suite of suite.py: a few retry jobs of the t=14 search run through
the Python engine and the Rust engine, side by side.

The searches are not run here (they need the real binary and numpy/scipy): a stand-in binary, stand-in Rust drivers and a
stand-in gen/ folder write the result files a retry writes, so the bookkeeping, the engine choice, the time budget, the
report and the judge's verdicts are tested.

    python3 -m unittest analysis.test_certsearch_compare -v
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CS = os.path.join(REPO, 'rust', 'certsearch')
CUTS = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
sys.path.insert(0, CS)
import compare  # noqa: E402
import fin  # noqa: E402
import suite  # noqa: E402

POSIX = os.name == 'posix'
ENV_KEYS = ('CERTSEARCH', 'T14CUTS_ENGINE', 'T14CUTS_RS_DIR', 'T14CUTS_RS_SHA256', 'T14CUTS_RS_ALLOW_UNPINNED',
            'STUB_FAIL', 'STUB_SKIP', 'STUB_SLEEP', 'T14CUTS_FBREFUSALS', 'CERTSEARCH_DIAG', 'CERTSEARCH_PROGRESS')
JOBS = 'B1:3:2:01:11;B1:4:0:11:15;B1:4:0:11:16'

# What a retry driver leaves: one fb_*.res.json per survivor.  The two stand-ins differ on purpose: the rust one runs out of
# nodes on odd A_1, the python one never does, so a report has something to find.
FALLBACK_STUB = textwrap.dedent('''\
    import glob, json, os, sys
    ENGINE = %(engine)r
    out = sys.argv[2]
    json.dump(dict(argv=sys.argv[1:], engine=ENGINE, binary=os.environ.get('CERTSEARCH'), rs_dir=os.environ.get('T14CUTS_RS_DIR'),
                   env_engine=os.environ.get('T14CUTS_ENGINE'), refusals=os.environ.get('T14CUTS_FBREFUSALS'),
                   diag=os.environ.get('CERTSEARCH_DIAG'), progress=os.environ.get('CERTSEARCH_PROGRESS')), open(os.path.join(out, 'call_%%s.json' %% ENGINE), 'w'))
    if os.environ.get('STUB_SLEEP'):
        import time
        open(os.path.join(out, 'fb_t14_B1_L3_m2_c01_11.tmp'), 'w').write('{"cut')
        if os.environ.get('CERTSEARCH_DIAG'):
            json.dump(dict(version=1, done=False, result=None, events=[], samples=[{}], last=dict(solves=4000, sec=3.0, depth=6, maxdepth=11), depth_hist={'6': 4000}),
                      open(os.path.join(out, 'fb_t14_B1_L3_m2_c01_11.tmp.diag.json'), 'w'))
        time.sleep(float(os.environ['STUB_SLEEP']))
    if os.environ.get('STUB_FAIL'):
        sys.exit(3)
    for f in sorted(glob.glob(os.path.join(out, 'root_t14_*.res.json'))):
        r = json.load(open(f))
        for a in sorted(int(x) for x in r['survivors']):
            name = 'fb_t14_%%s_L%%d_m%%d_c%%d%%d_%%d' %% (r['case'], r['L'], r['mask'], r['cls'][0], r['cls'][1], a)
            if os.environ.get('STUB_SKIP') and a == 16:
                continue
            bad = ENGINE == 'rust' and a %% 2 == 1
            log = [[[], 'survives', 5], [['c5', 'c7'], "error RuntimeError('node budget exhausted')" if bad else 'survives', 60001 if bad else 40]]
            if bad and os.environ.get('CERTSEARCH_DIAG'):
                json.dump(dict(version=1, done=True, result='error', last=dict(solves=50000, sec=10.0, depth=4, maxdepth=17), final=dict(solves=60001, sec=12.5, depth=0, maxdepth=19),
                               samples=[{}, {}], depth_hist={'9': 400, '10': 300, '3': 5},
                               events=[dict(kind='node budget exhausted', solve=60001, depth=4, a1=a, depth_hist={'9': 400}),
                                       dict(kind='empty cell without a certificate', solve=900, depth=7, a1=a, farkas=True, candidates=2, margin=3.5e-10,
                                            chains=21, n=14, verdicts=[dict(lden=1, refused='the cut is not valid'), dict(lden=2, refused='a bound is wrong')])]),
                          open(os.path.join(out, 'diag_%%s_c5-c7.json' %% name), 'w'))
            json.dump(dict(case=r['case'], L=r['L'], mask=r['mask'], cls=r['cls'], A1=a, won=None, log=log, sec=1.5),
                      open(os.path.join(out, name + '.res.json'), 'w'))
    ''')


# The push driver: same files, with the suffix _x, and each log entry has the seconds as a fourth item.
PUSH_STUB = textwrap.dedent('''\
    import glob, json, os, sys
    ENGINE = %(engine)r
    out = sys.argv[2]
    json.dump(dict(argv=sys.argv[1:], engine=ENGINE, binary=os.environ.get('CERTSEARCH'), suffix=os.environ.get('T14CUTS_SUFFIX')),
              open(os.path.join(out, 'push_call_%%s.json' %% ENGINE), 'w'))
    if os.environ.get('STUB_FAIL'):
        sys.exit(3)
    for f in sorted(glob.glob(os.path.join(out, 'root_t14_*.res.json'))):
        r = json.load(open(f))
        for a in sorted(int(x) for x in r['survivors']):
            name = 'fb_t14_%%s_L%%d_m%%d_c%%d%%d_%%d_x' %% (r['case'], r['L'], r['mask'], r['cls'][0], r['cls'][1], a)
            json.dump(dict(case=r['case'], L=r['L'], mask=r['mask'], cls=r['cls'], A1=a, won=None,
                           log=[[['c5', 'c7', 'c11'], 'survives', 170000, 9.0]], sec=9.0), open(os.path.join(out, name + '.res.json'), 'w'))
    ''')


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def get(path):
    with open(path) as f:
        return json.load(f)


def root(case, L, mask, cls, survivors, groups=('c5', 'c7')):
    return dict(case=case, L=L, mask=mask, cls=list(cls), lo=8, hi=20, groups=list(groups), excluded=[1, 2],
                survivors={str(a): dict(A1=a, status='survives') for a in survivors}, err=None, leaves=1, solves=1, sec=1.0)


def main(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = compare.main(list(argv))
    return rc, buf.getvalue()


class ParseJobs(unittest.TestCase):
    def test_a_list_of_jobs(self):
        self.assertEqual(compare.parse_jobs('B1:3:2:01:11; A0:7:0:10:50'), [('B1', 3, 2, (0, 1), 11), ('A0', 7, 0, (1, 0), 50)])

    def test_the_default_is_seven_jobs(self):
        self.assertEqual(len(compare.parse_jobs(compare.DEFAULT_JOBS)), 7)

    def test_bad_jobs_are_refused(self):
        for bad in ('', ';', 'B1:3:2:01', 'C1:3:2:01:11', 'B1:3:2:2:11', 'B1:3:2:21:11', 'B1:x:2:01:11', 'B1:3:2:01:11;B1:3:2:01:11'):
            with self.assertRaises(ValueError, msg=bad):
                compare.parse_jobs(bad)

    def test_names_are_the_names_of_the_retry_files(self):
        self.assertEqual(compare.name_of(('B1', 3, 2, (0, 1), 11)), 'fb_t14_B1_L3_m2_c01_11')


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = self.tmp.name
        self.results = os.path.join(d, 'src')
        self.out = os.path.join(d, 'out')
        # two root files hold the three jobs; a third file has survivors nobody asked for
        put(os.path.join(self.results, 'root_t14_B1_L3_m2_c01_8_20.res.json'), root('B1', 3, 2, (0, 1), [11, 12]))
        put(os.path.join(self.results, 'root_t14_B1_L4_m0_c11_8_20.res.json'), root('B1', 4, 0, (1, 1), [15, 16, 18]))
        put(os.path.join(self.results, 'root_t14_A0_L2_m0_c00_8_20.res.json'), root('A0', 2, 0, (0, 0), [9]))
        put(os.path.join(self.results, 'root_t14_B1_L4_m0_c11_8_20.jsonl'), '')
        # a stand-in Rust engine (binary + drivers) and a stand-in gen/ folder for the Python engine
        self.rs = os.path.join(d, 'rs')
        for n in ('drive2', 'drive_l2', 'leafdrive'):
            put(os.path.join(self.rs, 'rs_%s.py' % n), '')
        put(os.path.join(self.rs, 'rs_fallback.py'), FALLBACK_STUB % dict(engine='rust'))
        put(os.path.join(self.rs, 'rs_push.py'), PUSH_STUB % dict(engine='rust'))
        self.binary = os.path.join(self.rs, 'certsearch')
        put(self.binary, '#!/bin/sh\necho "linear program: ok"\n')
        self.gen = os.path.join(d, 'gen')
        os.makedirs(self.gen)
        shutil.copyfile(os.path.join(CUTS, 'gen', 'engine.py'), os.path.join(self.gen, 'engine.py'))
        for n in ('drive2', 'drive_l2', 'leafdrive', 'rootgen'):
            put(os.path.join(self.gen, n + '.py'), '')
        put(os.path.join(self.gen, 'fallback.py'), FALLBACK_STUB % dict(engine='python'))
        put(os.path.join(self.gen, 'push.py'), PUSH_STUB % dict(engine='python'))
        if POSIX:
            os.chmod(self.binary, 0o755)
        patcher = mock.patch.dict(os.environ, {k: v for k, v in os.environ.items() if k not in ENV_KEYS}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        gen_patch = mock.patch.object(compare, 'GEN', self.gen)
        gen_patch.start()
        self.addCleanup(gen_patch.stop)

    def prepare(self, jobs=JOBS, *extra):
        args = ['prepare', self.out, '--results', self.results, '--search', self.binary, '--rs-dir', self.rs, '--jobs', jobs]
        return main(*(args + list(extra)))

    def prepared(self, jobs=JOBS):
        rc, text = self.prepare(jobs)
        self.assertEqual(rc, 0, text)

    def listing(self, d):
        return sorted(os.path.relpath(os.path.join(r, f), d) for r, _ds, fs in os.walk(d) for f in fs)


@unittest.skipUnless(POSIX, 'prepare runs the stand-in binary\'s selftest')
class Prepare(Fixture):
    def test_each_engine_gets_a_folder_with_only_the_asked_survivors(self):
        rc, text = self.prepare()
        self.assertEqual(rc, 0, text)
        self.assertIn('FIN OK: 3 jobs', text)
        for e in ('rust', 'python'):
            d = compare.folder(self.out, e)
            self.assertEqual(self.listing(d), ['root_t14_B1_L3_m2_c01_8_20.res.json', 'root_t14_B1_L4_m0_c11_8_20.res.json'])
            self.assertEqual(sorted(get(os.path.join(d, 'root_t14_B1_L3_m2_c01_8_20.res.json'))['survivors']), ['11'])
            self.assertEqual(sorted(get(os.path.join(d, 'root_t14_B1_L4_m0_c11_8_20.res.json'))['survivors']), ['15', '16'])

    def test_the_survivor_record_and_the_tried_sets_are_the_originals(self):
        self.prepared()
        r = get(os.path.join(compare.folder(self.out, 'rust'), 'root_t14_B1_L3_m2_c01_8_20.res.json'))
        self.assertEqual(r['survivors']['11'], dict(A1=11, status='survives'))
        self.assertEqual(r['groups'], ['c5', 'c7'])
        self.assertIsNone(r['err'])

    def test_the_original_results_are_only_read(self):
        before = {f: get(os.path.join(self.results, f)) for f in self.listing(self.results) if f.endswith('.res.json')}
        self.prepared()
        self.assertEqual(before, {f: get(os.path.join(self.results, f)) for f in self.listing(self.results) if f.endswith('.res.json')})
        self.assertEqual(len(self.listing(self.results)), 4)

    def test_no_earlier_retry_result_is_carried_over(self):
        put(os.path.join(self.results, 'fb_t14_B1_L3_m2_c01_11.res.json'), dict(won=None, log=[]))
        self.prepared()
        for e in ('rust', 'python'):
            self.assertFalse([f for f in self.listing(compare.folder(self.out, e)) if f.startswith('fb_')])

    def test_the_checker_library_has_what_rootgen_imports(self):
        # gen/rootgen.py does `import certify2`; fallback.py puts this folder first on the path
        self.prepared()
        self.assertEqual(sorted(os.listdir(compare.lib(self.out))), ['certify2.py', 'rootgen.py'])
        self.assertEqual(fin.sha256(os.path.join(compare.lib(self.out), 'certify2.py')), fin.sha256(os.path.join(CUTS, 'certify2.py')))

    def test_another_driver_folder_in_the_same_folder_is_refused(self):
        self.prepared()
        rc, text = main('prepare', self.out, '--results', self.results, '--search', self.binary, '--rs-dir', self.tmp.name, '--jobs', JOBS)
        self.assertEqual(rc, 1)
        self.assertIn('another driver folder', text)

    def test_the_config_records_the_binary_and_its_sha(self):
        self.prepared()
        cfg = get(os.path.join(compare.base(self.out), 'compare.json'))
        self.assertEqual(cfg['search'], self.binary)
        self.assertEqual(cfg['search_sha256'], fin.sha256(self.binary))
        self.assertEqual(len(cfg['jobs']), 3)

    def test_a_job_no_root_file_lists_fails(self):
        rc, text = self.prepare('B1:3:2:01:99')
        self.assertEqual(rc, 1)
        self.assertIn('0 root result files list it as a survivor', text)
        self.assertFalse(os.path.exists(compare.base(self.out)))

    def test_a_job_two_root_files_list_fails(self):
        put(os.path.join(self.results, 'root_t14_B1_L3_m2_c01_30_40.res.json'), root('B1', 3, 2, (0, 1), [11]))
        rc, text = self.prepare('B1:3:2:01:11')
        self.assertEqual(rc, 1)
        self.assertIn('2 root result files', text)

    def test_a_bad_job_list_fails(self):
        rc, text = self.prepare('nonsense')
        self.assertEqual(rc, 1)
        self.assertIn('FIN FAILED: bad job', text)

    def test_no_results_fail(self):
        shutil.rmtree(self.results)
        rc, text = self.prepare()
        self.assertEqual(rc, 1)
        self.assertIn('no t=14 root result files', text)

    def test_the_rust_engine_needs_a_binary(self):
        rc, text = main('prepare', self.out, '--results', self.results, '--jobs', JOBS, '--rs-dir', self.rs)
        self.assertEqual(rc, 1)
        self.assertIn('needs --search BIN', text)

    def test_the_output_folder_may_not_be_inside_the_results(self):
        self.out = os.path.join(self.results, 'out')
        rc, text = self.prepare()
        self.assertEqual(rc, 1)
        self.assertIn('contain each other', text)

    def test_a_second_prepare_keeps_the_work_done(self):
        self.prepared()
        mark = os.path.join(compare.folder(self.out, 'rust'), 'fb_mark')
        put(mark, 'x')
        self.prepared()
        self.assertTrue(os.path.exists(mark))

    def test_other_jobs_in_the_same_folder_are_refused(self):
        self.prepared()
        rc, text = self.prepare('B1:3:2:01:11')
        self.assertEqual(rc, 1)
        self.assertIn('use a new output folder', text)

    def test_another_binary_in_the_same_folder_is_refused(self):
        self.prepared()
        with open(self.binary, 'a') as f:
            f.write('# changed\n')
        rc, text = self.prepare()
        self.assertEqual(rc, 1)
        self.assertIn('another binary', text)

    def test_a_binary_that_fails_its_selftest_stops_prepare(self):
        put(self.binary, '#!/bin/sh\necho "table: broken"\nexit 1\n')
        os.chmod(self.binary, 0o755)
        rc, text = self.prepare()
        self.assertEqual(rc, 1)
        self.assertIn('the rust engine cannot be used; nothing was run', text)

    def test_a_python_engine_without_its_drivers_stops_prepare(self):
        os.remove(os.path.join(self.gen, 'fallback.py'))
        rc, text = self.prepare()
        if POSIX:
            self.assertEqual(rc, 1, text)
            self.assertIn('the python engine cannot be used', text)


@unittest.skipUnless(POSIX, 'runs stand-in drivers as programs')
class Run(Fixture):
    def setUp(self):
        super().setUp()
        self.prepared()

    def test_the_rust_engine_runs_the_rust_driver_with_the_pinned_binary(self):
        rc, text = main('run', self.out, '--engine', 'rust', '--workers', '3')
        self.assertEqual(rc, 0, text)
        self.assertIn('FIN OK: rust done', text)
        call = get(os.path.join(compare.folder(self.out, 'rust'), 'call_rust.json'))
        self.assertEqual(call['argv'], [compare.lib(self.out), compare.folder(self.out, 'rust'), '3', '14'])
        self.assertEqual((call['binary'], call['rs_dir'], call['env_engine']), (self.binary, self.rs, 'rust'))

    def test_only_the_rust_engine_is_asked_for_the_judges_refusals(self):
        with mock.patch.dict(os.environ, {'T14CUTS_FBREFUSALS': 'from-the-caller'}):
            main('run', self.out, '--engine', 'python')
        call = get(os.path.join(compare.folder(self.out, 'python'), 'call_python.json'))
        self.assertIsNone(call['refusals'])           # the python engine has no such call, and the caller's value is dropped
        main('run', self.out, '--engine', 'rust')
        call = get(os.path.join(compare.folder(self.out, 'rust'), 'call_rust.json'))
        self.assertEqual(call['refusals'], '1')

    def test_the_python_engine_runs_the_python_driver_and_no_binary(self):
        rc, text = main('run', self.out, '--engine', 'python')
        self.assertEqual(rc, 0, text)
        call = get(os.path.join(compare.folder(self.out, 'python'), 'call_python.json'))
        self.assertEqual((call['engine'], call['env_engine'], call['binary']), ('python', 'python', None))
        self.assertFalse(os.path.exists(os.path.join(compare.folder(self.out, 'python'), 'call_rust.json')))

    def test_the_engines_work_in_their_own_folders(self):
        main('run', self.out, '--engine', 'rust')
        self.assertEqual([f for f in self.listing(compare.folder(self.out, 'python')) if f.startswith('fb_')], [])

    def test_the_callers_environment_cannot_change_the_engine_or_the_binary(self):
        env = {'T14CUTS_ENGINE': 'python', 'CERTSEARCH': '/nonexistent', 'T14CUTS_RS_ALLOW_UNPINNED': '1'}
        with mock.patch.dict(os.environ, env):
            rc, text = main('run', self.out, '--engine', 'rust')
        self.assertEqual(rc, 0, text)
        self.assertEqual(get(os.path.join(compare.folder(self.out, 'rust'), 'call_rust.json'))['binary'], self.binary)

    def test_a_driver_that_fails_fails_the_step(self):
        with mock.patch.dict(os.environ, {'STUB_FAIL': '1'}):
            rc, text = main('run', self.out, '--engine', 'rust')
        self.assertEqual(rc, 1)
        self.assertIn('FIN FAILED: rust exit', text)

    def test_a_driver_that_leaves_a_job_without_a_result_fails_the_step(self):
        with mock.patch.dict(os.environ, {'STUB_SKIP': '1'}):
            rc, text = main('run', self.out, '--engine', 'rust')
        self.assertEqual(rc, 1)
        self.assertIn('2 of 3 jobs have a result file', text)

    def test_the_time_budget_stops_the_step_removes_cut_off_files_and_says_partial(self):
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '60'}):
            rc, text = main('run', self.out, '--engine', 'rust', '--budget-min', '0.02')
        self.assertEqual(rc, 0, text)
        self.assertIn('PARTIAL: 0 of 3 jobs have a result', text)
        self.assertFalse([f for f in self.listing(compare.folder(self.out, 'rust')) if f.endswith('.tmp')])

    def test_a_used_up_budget_skips_the_step_as_partial(self):
        rc, text = main('run', self.out, '--engine', 'python', '--budget-min', '0')
        self.assertEqual(rc, 0, text)
        self.assertIn('PARTIAL', text)
        self.assertEqual([f for f in self.listing(compare.folder(self.out, 'python')) if f.startswith('call_')], [])

    def test_run_before_prepare_fails(self):
        shutil.rmtree(compare.base(self.out))
        with self.assertRaises(SystemExit) as cm:
            main('run', self.out, '--engine', 'rust')
        self.assertIn('run `prepare` first', str(cm.exception))


@unittest.skipUnless(POSIX, 'runs stand-in drivers as programs')
class Report(Fixture):
    def setUp(self):
        super().setUp()
        self.prepared()

    def run_both(self):
        for e in ('rust', 'python'):
            rc, text = main('run', self.out, '--engine', e)
            self.assertEqual(rc, 0, text)

    def test_the_report_names_what_differs(self):
        self.run_both()
        rc, text = main('report', self.out)
        self.assertEqual(rc, 0, text)
        # the rust stand-in runs out of nodes on odd A_1 (11 and 15), the python one never
        self.assertIn('same outcome on 1, different on 2', text)
        self.assertIn('B1 L=3 mask=2 cls=[0, 1] A1=11', text.splitlines()[-1])
        self.assertIn('B1 L=4 mask=0 cls=[1, 1] A1=15', text.splitlines()[-1])
        self.assertNotIn('A1=16;', text.splitlines()[-1])

    def test_the_report_shows_the_error_kind_and_the_nodes_per_set(self):
        self.run_both()
        _rc, text = main('report', self.out)
        self.assertIn('error: node budget exhausted', text)
        self.assertIn('60001 nodes', text)
        self.assertIn('DIFFERENT', text)

    def test_identical_engines_report_no_difference(self):
        self.run_both()
        for f in self.listing(compare.folder(self.out, 'rust')):
            if f.startswith('fb_') and f.endswith('.res.json'):
                shutil.copyfile(os.path.join(compare.folder(self.out, 'python'), f), os.path.join(compare.folder(self.out, 'rust'), f))
        rc, text = main('report', self.out)
        self.assertIn('same outcome on 3, different on 0', text)
        self.assertNotIn('DIFFERENT', text)

    def test_a_missing_result_is_partial_and_not_a_pass_of_that_job(self):
        main('run', self.out, '--engine', 'rust')
        rc, text = main('report', self.out)
        self.assertEqual(rc, 0, text)
        self.assertIn('both engines have a result for 0 of 3 jobs', text)
        self.assertIn('PARTIAL: no result for', text)
        self.assertIn('(python)', text)

    def test_an_exclusion_is_never_called_checked(self):
        self.run_both()
        p = os.path.join(compare.folder(self.out, 'python'), 'fb_t14_B1_L3_m2_c01_11.res.json')
        r = get(p)
        r['won'] = ['c5', 'c7']
        put(p, r)
        _rc, text = main('report', self.out)
        self.assertIn('EXCLUDED with', text)
        self.assertIn('NOT checked', text)
        self.assertIn('Nothing here is certified', text.splitlines()[-1])

    def test_the_last_line_says_that_node_counts_differ(self):
        self.run_both()
        self.assertIn('Node counts differ between the engines by design', main('report', self.out)[1].splitlines()[-1])


@unittest.skipUnless(POSIX, 'runs stand-in drivers as programs')
class UnknownErrors(Fixture):
    def setUp(self):
        super().setUp()
        self.prepared()
        for e in ('rust', 'python'):
            self.assertEqual(main('run', self.out, '--engine', e)[0], 0)
        # make the three jobs agree, then give one set of one job its own error in each engine
        for f in os.listdir(compare.folder(self.out, 'python')):
            if f.startswith('fb_') and f.endswith('.res.json'):
                shutil.copyfile(os.path.join(compare.folder(self.out, 'python'), f), os.path.join(compare.folder(self.out, 'rust'), f))
        self.name = 'fb_t14_B1_L3_m2_c01_11.res.json'

    def set_error(self, engine, text):
        p = os.path.join(compare.folder(self.out, engine), self.name)
        r = get(p)
        r['log'][1][1] = text
        put(p, r)

    def test_two_different_unknown_errors_are_a_difference_and_both_are_printed(self):
        self.set_error('rust', 'error certsearch exit 101: panicked at src/lp.rs')
        self.set_error('python', "error ValueError('x')")
        _rc, text = main('report', self.out)
        self.assertIn('different on 1', text)
        self.assertIn('panicked at src/lp.rs', text)
        self.assertIn("ValueError('x')", text)

    def test_the_same_unknown_error_is_not_a_difference(self):
        for e in ('rust', 'python'):
            self.set_error(e, "error ValueError('x')")
        self.assertIn('different on 0', main('report', self.out)[1])

    def test_an_empty_cell_written_two_ways_is_not_a_difference(self):
        self.set_error('rust', 'error RuntimeError("empty cell without a certificate: [[[1]]] A1=8")')
        self.set_error('python', "error RuntimeError('empty cell without a certificate: (((1))) A1=8')")
        self.assertIn('different on 0', main('report', self.out)[1])


PUSH = ('--engines', 'rust', '--maxnodes', '200000', '--sets', 'c5,c7,c11;c5,c7,c14,c18')


@unittest.skipUnless(POSIX, 'runs stand-in drivers as programs')
class PushMode(Fixture):
    """--engines rust --maxnodes N --sets S: the push driver, on the asked jobs only, with one engine."""

    def test_prepare_makes_one_folder_and_records_the_settings(self):
        rc, text = self.prepare(JOBS, *PUSH)
        self.assertEqual(rc, 0, text)
        cfg = get(os.path.join(compare.base(self.out), 'compare.json'))
        self.assertEqual((cfg['engines'], cfg['push']), (['rust'], dict(maxnodes=200000, sets='c5,c7,c11;c5,c7,c14,c18')))
        self.assertTrue(os.path.isdir(compare.folder(self.out, 'rust')))
        self.assertFalse(os.path.exists(compare.folder(self.out, 'python')))
        self.assertIn('push driver, node limit 200000', text)

    def test_the_push_driver_gets_lmin_zero_the_node_limit_and_the_sets(self):
        self.prepare(JOBS, *PUSH)
        rc, text = main('run', self.out, '--engine', 'rust', '--workers', '5')
        self.assertEqual(rc, 0, text)
        call = get(os.path.join(compare.folder(self.out, 'rust'), 'push_call_rust.json'))
        self.assertEqual(call['argv'], [compare.lib(self.out), compare.folder(self.out, 'rust'), '5', '14', '0', '200000',
                                        'c5,c7,c11;c5,c7,c14,c18'])
        self.assertEqual(call['binary'], self.binary)
        self.assertFalse(os.path.exists(os.path.join(compare.folder(self.out, 'rust'), 'call_rust.json')))     # not the retry driver
        self.assertIn('FIN OK: rust done', text)

    def test_an_engine_that_was_not_prepared_cannot_run(self):
        self.prepare(JOBS, *PUSH)
        rc, text = main('run', self.out, '--engine', 'python')
        self.assertEqual(rc, 1)
        self.assertIn('was not prepared', text)

    def test_the_report_lists_the_results_and_compares_nothing(self):
        self.prepare(JOBS, *PUSH)
        main('run', self.out, '--engine', 'rust')
        rc, text = main('report', self.out)
        self.assertEqual(rc, 0, text)
        last = text.splitlines()[-1]
        self.assertIn('one engine (rust): 3 of 3 jobs have a result; excluded here: 0', last)
        self.assertIn('Nothing was compared and nothing here is certified', last)
        self.assertIn('170000 nodes', text)
        self.assertNotIn('DIFFERENT', text)

    def test_an_exclusion_is_listed_and_not_called_checked(self):
        self.prepare(JOBS, *PUSH)
        main('run', self.out, '--engine', 'rust')
        p = os.path.join(compare.folder(self.out, 'rust'), 'fb_t14_B1_L3_m2_c01_11_x.res.json')
        r = get(p)
        r['won'] = ['c5', 'c7', 'c14', 'c18']
        put(p, r)
        _rc, text = main('report', self.out)
        self.assertIn('NOT checked', text)
        self.assertIn('excluded here: 1: B1 L=3 mask=2 cls=[0, 1] A1=11', text.splitlines()[-1])

    def test_a_missing_result_is_partial(self):
        self.prepare(JOBS, *PUSH)
        main('run', self.out, '--engine', 'rust')
        os.remove(os.path.join(compare.folder(self.out, 'rust'), 'fb_t14_B1_L4_m0_c11_16_x.res.json'))
        self.assertIn('PARTIAL: no result for', main('report', self.out)[1])

    def test_a_driver_that_fails_fails_the_step(self):
        self.prepare(JOBS, *PUSH)
        with mock.patch.dict(os.environ, {'STUB_FAIL': '1'}):
            rc, text = main('run', self.out, '--engine', 'rust')
        self.assertEqual(rc, 1)
        self.assertIn('FIN FAILED: rust exit', text)

    def test_the_two_options_go_together(self):
        for extra in (('--maxnodes', '5000'), ('--sets', 'c5,c7'), ('--maxnodes', '0', '--sets', 'c5'), ('--maxnodes', '5', '--sets', ' ; '),
                      ('--maxnodes', '5', '--sets', '-'), ('--maxnodes', '5', '--sets', 'c5;-'), ('--maxnodes', '5', '--sets', 'c5;;c7')):
            rc, text = self.prepare(JOBS, *extra)
            self.assertEqual(rc, 1, extra)
            self.assertIn('FIN FAILED', text)

    def test_bad_engine_lists_are_refused(self):
        for bad in ('', 'perl', 'rust,rust', 'rust,python,rust'):
            rc, text = self.prepare(JOBS, '--engines', bad)
            self.assertEqual(rc, 1, bad)
            self.assertIn('--engines is', text)

    def test_other_push_settings_in_the_same_folder_are_refused(self):
        self.prepare(JOBS, *PUSH)
        rc, text = self.prepare(JOBS, '--engines', 'rust', '--maxnodes', '300000', '--sets', 'c5,c7,c11')
        self.assertEqual(rc, 1)
        self.assertIn('other engines or other push settings', text)
        rc, text = self.prepare(JOBS)
        self.assertEqual(rc, 1)

    def test_the_callers_suffix_does_not_reach_the_push_driver(self):
        self.prepare(JOBS, *PUSH)
        with mock.patch.dict(os.environ, {'T14CUTS_SUFFIX': 'zzz'}):
            rc, text = main('run', self.out, '--engine', 'rust')
        self.assertEqual(rc, 0, text)
        self.assertIsNone(get(os.path.join(compare.folder(self.out, 'rust'), 'push_call_rust.json'))['suffix'])

    def test_python_alone_works_too(self):
        self.prepare(JOBS, '--engines', 'python', '--maxnodes', '9', '--sets', 'c5')
        rc, text = main('run', self.out, '--engine', 'python')
        self.assertEqual(rc, 0, text)
        self.assertEqual(get(os.path.join(compare.folder(self.out, 'python'), 'push_call_python.json'))['binary'], None)

    def test_the_default_run_is_unchanged(self):
        self.prepared()
        cfg = get(os.path.join(compare.base(self.out), 'compare.json'))
        self.assertEqual((cfg['engines'], cfg['push']), (['rust', 'python'], None))


class Kind(unittest.TestCase):
    def test_what_happened_is_read_from_the_status(self):
        self.assertEqual(compare.kind_of('survives'), 'survives')
        self.assertEqual(compare.kind_of('excluded'), 'excluded')
        self.assertEqual(compare.kind_of("error RuntimeError('node budget exhausted')"), 'error: node budget exhausted')
        self.assertEqual(compare.kind_of('error RuntimeError("empty cell without a certificate: ((x)) A1=8")'), 'error: empty cell without a certificate')
        self.assertEqual(compare.kind_of("error ValueError('x')"), 'error: other')


@unittest.skipUnless(POSIX, 'runs stand-in drivers as programs')
class DiagMode(Fixture):
    """--diag: the Rust engine is asked for diagnostics (output only), the Python engine and the default run are not."""

    def test_off_by_default(self):
        self.prepared()
        cfg = get(os.path.join(compare.base(self.out), 'compare.json'))
        self.assertIsNone(cfg['diag'])
        main('run', self.out, '--engine', 'rust')
        call = get(os.path.join(compare.folder(self.out, 'rust'), 'call_rust.json'))
        self.assertEqual((call['diag'], call['progress']), (None, None))
        self.assertFalse([f for f in self.listing(compare.folder(self.out, 'rust')) if f.startswith('diag_')])

    def test_the_setting_is_recorded_and_only_the_rust_engine_gets_it(self):
        rc, text = self.prepare(JOBS, '--diag', '--diag-progress', '777')
        self.assertEqual(rc, 0, text)
        self.assertIn('diagnostics on (heartbeat every 777 solves)', text)
        self.assertEqual(get(os.path.join(compare.base(self.out), 'compare.json'))['diag'], 777)
        main('run', self.out, '--engine', 'rust')
        main('run', self.out, '--engine', 'python')
        rust = get(os.path.join(compare.folder(self.out, 'rust'), 'call_rust.json'))
        py = get(os.path.join(compare.folder(self.out, 'python'), 'call_python.json'))
        self.assertEqual((rust['diag'], rust['progress']), ('1', '777'))
        self.assertEqual((py['diag'], py['progress']), (None, None))

    def test_the_callers_own_diag_variable_does_not_switch_it_on(self):
        self.prepared()
        with mock.patch.dict(os.environ, {'CERTSEARCH_DIAG': '1'}):
            main('run', self.out, '--engine', 'rust')
        self.assertIsNone(get(os.path.join(compare.folder(self.out, 'rust'), 'call_rust.json'))['diag'])

    def test_other_diagnostics_settings_in_the_same_folder_are_refused(self):
        self.prepare(JOBS, '--diag')
        rc, text = self.prepare(JOBS)
        self.assertEqual(rc, 1)
        self.assertIn('other diagnostics settings', text)
        self.assertEqual(self.prepare(JOBS, '--diag')[0], 0)

    def test_a_bad_interval_is_refused(self):
        rc, text = self.prepare(JOBS, '--diag', '--diag-progress', '0')
        self.assertEqual(rc, 1)
        self.assertIn('at least 1', text)

    def test_the_report_lists_the_events_under_the_job(self):
        self.prepare(JOBS, '--diag')
        for e in ('rust', 'python'):
            main('run', self.out, '--engine', e)
        rc, text = main('report', self.out)
        self.assertEqual(rc, 0, text)
        for want in ('diagnostics fb_t14_B1_L3_m2_c01_11_c5-c7: finished', '60001 solves in 12 s, deepest 19', 'EVENT node budget exhausted at solve 60001',
                     'EVENT empty cell at solve 900, depth 7', 'Farkas certificate present, 2 candidates all refused, largest gap 3.5e-10',
                     'denominator 1 refused: the cut is not valid', 'denominator 2 refused: a bound is wrong', 'busiest depths 9:400, 10:300, 3:5'):
            self.assertIn(want, text)
        # only the Rust engine has diagnostics, on the odd A_1 it fails; the comparison itself is unchanged
        self.assertEqual(text.count('EVENT node budget'), 2)

    def test_the_report_without_diagnostics_has_no_diagnostics_lines(self):
        self.prepared()
        for e in ('rust', 'python'):
            main('run', self.out, '--engine', e)
        self.assertNotIn('EVENT', main('report', self.out)[1])

    def test_an_unreadable_file_is_reported_not_fatal(self):
        self.prepare(JOBS, '--diag')
        main('run', self.out, '--engine', 'rust')
        bad = os.path.join(compare.folder(self.out, 'rust'), 'diag_fb_t14_B1_L4_m0_c11_15_c5-c7.json')
        put(bad, '{"cut')
        rc, text = main('report', self.out)
        self.assertEqual(rc, 0, text)
        self.assertIn('unreadable', text)

    def test_an_attempt_stopped_by_the_time_budget_still_shows_its_last_heartbeat(self):
        self.prepare(JOBS, '--diag')
        with mock.patch.dict(os.environ, {'STUB_SLEEP': '30'}):
            rc, text = main('run', self.out, '--engine', 'rust', '--budget-min', '0.02')
        self.assertIn('PARTIAL', text)
        d = compare.folder(self.out, 'rust')
        self.assertFalse([f for f in self.listing(d) if f.endswith('.tmp.diag.json')])
        self.assertIn('diag_fb_t14_B1_L3_m2_c01_11_cutoff.json', self.listing(d))
        rc, text = main('report', self.out)
        self.assertIn('no result', text)
        self.assertIn('diagnostics fb_t14_B1_L3_m2_c01_11_cutoff: CUT OFF (no end record', text)
        self.assertIn('4000 solves in 3 s, deepest 11', text)

    def test_the_suite_passes_it_on_to_prepare(self):
        steps = suite.plan({'compare'}, self.out, 4, None, dict(results=self.results, jobs=None, rs_dir=None, engines=('rust',),
                                                                  maxnodes=None, sets=None, diag=True, diag_progress=250))
        argv = {x.name: x for x in steps}['compare-prepare'].argv
        self.assertEqual((argv[argv.index('--diag-progress') + 1], '--diag' in argv), ('250', True))
        off = {x.name: x for x in suite.plan({'compare'}, self.out, 4, None, dict(results=self.results, jobs=None, rs_dir=None,
                                                                                   engines=('rust',), maxnodes=None, sets=None))}['compare-prepare'].argv
        self.assertNotIn('--diag', off)


class SuiteWiring(Fixture):
    def steps(self, jobs=None, engines=('rust', 'python'), maxnodes=None, sets=None):
        return suite.plan({'compare'}, self.out, 4, None, dict(results=self.results, jobs=jobs, rs_dir=None, engines=engines,
                                                                maxnodes=maxnodes, sets=sets))

    def test_the_steps_and_their_order(self):
        self.assertEqual([s.name for s in self.steps()],
                         ['selftest', 'compare-prepare', 'compare-rust', 'compare-python', 'compare-report'])

    def test_the_two_engine_steps_are_search_steps_that_share_the_budget(self):
        s = {x.name: x for x in self.steps()}
        for n in ('compare-rust', 'compare-python'):
            self.assertEqual(s[n].kind, 'search')
            self.assertIn('{BUDGET}', s[n].argv)
        self.assertEqual(s['compare-prepare'].kind, 'fin')
        self.assertIn('{BIN}', s['compare-prepare'].argv)
        self.assertNotIn('--jobs', s['compare-prepare'].argv)

    def test_jobs_are_passed_on(self):
        argv = {x.name: x for x in self.steps(JOBS)}['compare-prepare'].argv
        self.assertEqual(argv[argv.index('--jobs') + 1], JOBS)

    def test_one_engine_means_one_run_step(self):
        self.assertEqual([s.name for s in self.steps(engines=('rust',), maxnodes=200000, sets='c5,c7')],
                         ['selftest', 'compare-prepare', 'compare-rust', 'compare-report'])

    def test_push_settings_are_passed_to_prepare(self):
        argv = {x.name: x for x in self.steps(engines=('rust',), maxnodes=200000, sets='c5,c7;c8')}['compare-prepare'].argv
        self.assertEqual(argv[argv.index('--maxnodes') + 1], '200000')
        self.assertEqual(argv[argv.index('--sets') + 1], 'c5,c7;c8')
        self.assertEqual(argv[argv.index('--engines') + 1], 'rust')

    def test_without_a_node_limit_no_push_settings_are_passed(self):
        argv = {x.name: x for x in self.steps()}['compare-prepare'].argv
        self.assertNotIn('--maxnodes', argv)
        self.assertEqual(argv[argv.index('--engines') + 1], 'rust,python')

    def test_the_jobs_are_not_cells_of_the_grid(self):
        self.assertEqual([c for s in self.steps() for c in s.cells], [])

    def test_default_suites_do_not_include_compare(self):
        self.assertFalse([s for s in suite.plan({'gate', 'bench'}, self.out, 2) if s.name.startswith('compare')])

    def test_the_judge_reads_the_fin_line(self):
        j = {x.name: x for x in self.steps()}['compare-report'].judge
        self.assertEqual(j(0, 'x\nFIN OK: fine')[0], True)
        self.assertEqual(j(1, 'FIN FAILED: bad')[0], False)
        self.assertEqual(j(0, 'no line')[0], False)

    def run_suite(self, *argv):
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = suite.main([self.out] + list(argv))
        return rc, buf.getvalue(), err.getvalue()

    def test_list_prints_the_steps(self):
        rc, text, _e = self.run_suite('--suites', 'compare', '--results', self.results, '--list', '--search', self.binary)
        self.assertEqual(rc, 0)
        self.assertIn('compare-python', text)

    def test_compare_needs_results(self):
        rc, _t, err = self.run_suite('--suites', 'compare', '--list')
        self.assertEqual(rc, 2)
        self.assertIn('needs --results', err)

    def test_suite_arguments_for_one_engine_and_a_node_limit(self):
        rc, text, _e = self.run_suite('--suites', 'compare', '--results', self.results, '--list', '--search', self.binary,
                                      '--compare-engines', 'rust', '--maxnodes', '200000')
        self.assertEqual(rc, 0)
        self.assertIn('compare-rust', text)
        self.assertNotIn('compare-python', text)
        self.assertIn('--maxnodes 200000', text)

    def test_bad_engines_or_node_limits_are_refused(self):
        for extra in (['--compare-engines', 'perl'], ['--maxnodes', '0'], ['--maxnodes', '5', '--sets', ';'], ['--maxnodes', '5', '--sets', '-']):
            rc, _t, err = self.run_suite('--suites', 'compare', '--results', self.results, '--list', *extra)
            self.assertEqual(rc, 2, extra)
            self.assertIn('ERROR', err)

    def test_compare_runs_on_its_own(self):
        rc, _t, err = self.run_suite('--suites', 'compare,gate', '--results', self.results, '--list')
        self.assertEqual(rc, 2)
        self.assertIn('on its own', err)

    def test_bad_jobs_are_refused_before_anything_runs(self):
        rc, _t, err = self.run_suite('--suites', 'compare', '--results', self.results, '--jobs', 'nonsense', '--list')
        self.assertEqual(rc, 2)
        self.assertIn('bad job', err)
        self.assertFalse(os.path.exists(os.path.join(self.out, 'logs')))


if __name__ == '__main__':
    unittest.main()
