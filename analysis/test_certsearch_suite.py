"""rust/certsearch/suite.py, the program job that runs the certsearch gate and benchmark, against stand-in binaries.

Run: python3 -m unittest analysis.test_certsearch_suite -v   (or make test-analysis)

The stand-ins print what the real binaries print (summary lines, .res.json files, the checker's
RESULT line), so no Rust toolchain is needed. They do not test the search; they test that the
suite reads the output right: a violation fails a step, a control that does not fail fails the
suite, a stopped suite resumes, a step that runs too long is abandoned.
"""
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUITE = os.path.join(REPO, 'rust', 'certsearch', 'suite.py')
sys.path.insert(0, os.path.join(REPO, 'rust', 'certsearch'))
import suite  # noqa: E402

FAKE_SEARCH = textwrap.dedent('''\
    #!/usr/bin/env python3
    # Stand-in for rust/certsearch. FAKE_BAD=<subcommand-or-step word> makes that call misbehave.
    import json, os, sys, time
    a = sys.argv[1:]
    with open(os.path.join(os.environ['FAKE_DIR'], 'calls.txt'), 'a') as f:
        f.write(' '.join(a) + ' seed=' + os.environ.get('CERTSEARCH_SEED', '-') + '\\n')
    bad = os.environ.get('FAKE_BAD', '')
    wrong = any(k in ' '.join(a) for k in ('k_plus1', 'k_minus1', 'k_all2'))
    if os.environ.get('FAKE_SLOW') and a[0] == 'unit':
        time.sleep(30)
    if a[0] == 'selftest':
        print('table: 23 polynomials, 400 points, smallest gap between two points 1.0e-3')
        print('linear program: ok')
    elif a[0] in ('unit', 'unit2'):
        excl = 3 if wrong and 'k_plus1' in a[1] else (1 if bad == a[0] and not wrong else 0)
        own = 937 if wrong and 'k_minus1' in a[1] else 0
        for i in range(excl):
            print('EXCLUDED A REAL UNIT p%d A0 L=7 mask=0 (0, 0) A1=40' % i)
        if os.environ.get('FAKE_CRASH') and wrong:
            sys.exit(101)          # a panic after a few lines, before the summary line
        if bad == 'empty-' + a[0]:
            sys.exit(0)            # exit 0 and print nothing
        if a[0] == 'unit2':
            print('units 509: identity failures %d; searched 480, errors 0 (counted as not excluded), real units excluded %d' % (own, excl))
        elif bad == 'zero-units':
            print('units 0: rule violations 0, own-configuration failures 0; searched 0, search errors 0 (counted as not excluded), real units excluded 0')
        else:
            print('units 937: rule violations 0, own-configuration failures %d; searched 710, search errors 0 (counted as not excluded), real units excluded %d' % (own, excl))
        sys.exit(1 if excl or own else 0)
    elif a[0] == 'unitexact':
        excl = 2 if wrong and 'k_all2' in a[1] else (1 if bad == 'unitexact' and not wrong else 0)
        errs = 1 if bad == 'exact-error' else 0
        for i in range(excl):
            print('EXCLUDED A REAL UNIT (exact judge) p%d A0 L=7 mask=0 (0, 0) A1=40' % i)
        if os.environ.get('FAKE_CRASH') and wrong:
            sys.exit(101)
        if bad == 'empty-unitexact' and not wrong:
            sys.exit(0)
        n = 94 if 'k_all2' in a[1] else 1
        print('exact-judge units %d: level 1 searched %d, search errors %d (counted as not excluded), real units excluded %d; '
              'level 2 searched %d, errors 0, real units excluded 0; trace 2 only, %d units in the file'
              % (n, n - errs, errs, excl, n, 94 if 'k_all2' in a[1] else 937))
        sys.exit(1 if excl else 0)
    elif a[0] == 'leafunit':
        killed = 390 if wrong and 'k_plus1' in a[1] else (1 if bad == 'leafunit' else 0)
        print('leaf unit test, groups [\\'c5\\', \\'c7\\']: 937 units, {"survives": %d}, REAL UNITS KILLED %d' % (937 - killed, killed))
        sys.exit(1 if killed else 0)
    elif a[0] == 'unitaux':
        print('units 937, polynomials a,b')
        print('own configurations checked 10432, residue states checked 2811; failures {a: 0, b: 0}; largest |value - exact| 1.0e-13')
        for name in a[3].split(';'):
            undecided = 710 if bad == 'undecided' else 0
            print('search with %s: searched 710, not decided within 3000 nodes %d, REAL UNITS EXCLUDED 0' % (name or '(none)', undecided))
    elif a[0] in ('root', 'l2'):
        outdir = a[8] if a[0] == 'root' else a[7]
        l2 = a[0] == 'l2'
        n = 160 if l2 else (14 if a[2] == 'B1' else 11)
        if bad == 'bench':
            n -= 1
        res = {'excluded': list(range(n)), 'survivors': {'92': 1, '93': 1} if l2 else {}, 'err': None, 'solves': 100,
               'leaves': 1000, 'records': 3000}
        with open(os.path.join(outdir, 'x_%s.res.json' % '_'.join(a[1:6])), 'w') as f:
            json.dump(res, f)
        with open(os.path.join(outdir, 'x_%s.jsonl' % '_'.join(a[1:6])), 'w') as f:
            f.write('{}\\n')
        print(json.dumps(res))
''')

FAKE_CHECK = """#!/usr/bin/env python3
import os, sys
print('groups 1; certificates: 4770 checked, %d failed; root claims: 0 checked, 0 uncovered' % (1 if os.environ.get('FAKE_BAD') == 'check' else 0))
print('RESULT: all certificates passed, all claims covered')
"""


class Suite(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.search = os.path.join(self.dir, 'fake_search')
        self.check = os.path.join(self.dir, 'fake_check')
        with open(self.search, 'w') as f:
            f.write(FAKE_SEARCH)
        with open(self.check, 'w') as f:
            f.write(FAKE_CHECK)
        for p in (self.search, self.check):
            os.chmod(p, 0o755)
        self.out = os.path.join(self.dir, 'out')

    def tearDown(self):
        self.tmp.cleanup()

    def run_suite(self, *extra, env=None, check=True):
        e = dict(os.environ, FAKE_DIR=self.dir, **(env or {}))
        p = subprocess.run([sys.executable, SUITE, self.out, '--search', self.search, '--check', self.check,
                            '--workers', '2', *extra], env=e, capture_output=True, text=True, timeout=120)
        return p

    def summary(self):
        with open(os.path.join(self.out, 'summary.json')) as f:
            return json.load(f)

    def rows(self):
        with open(os.path.join(self.out, 'rows.jsonl')) as f:
            return [json.loads(l) for l in f]

    def calls(self):
        path = os.path.join(self.dir, 'calls.txt')
        if not os.path.exists(path):
            return []
        with open(path) as f:
            return f.read().splitlines()

    def test_plan_lists_every_step_once(self):
        steps = suite.plan({'gate', 'bench'}, '/o', 2)
        names = [s.name for s in steps]
        self.assertEqual(len(names), len(set(names)))
        # the gate is run with warm starts on and off, with the controls, and the benchmark both ways
        for want in ('unit-c5c7', 'unit-c5c7-seed0', 'm3-unitaux-c5', 'control-trace-plus1-unit',
                     'bench-l2-B1-L6-c10', 'bench-l2-B1-L6-c10-seed0', 'check-bench', 'check-bench-seed0'):
            self.assertIn(want, names)

    def test_list_runs_without_binaries(self):
        p = subprocess.run([sys.executable, SUITE, self.out, '--list'], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('unitaux-all', p.stdout)

    def test_everything_passes(self):
        p = self.run_suite()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        s = self.summary()
        self.assertEqual(s['verdict'], 'PASSED', s)
        self.assertEqual(s['failed'], [])
        self.assertEqual(len(self.rows()), s['steps'])
        # the warm-start switch really reaches the second round
        self.assertTrue(any(c.endswith('seed=0') for c in self.calls()))
        self.assertTrue(any(c.endswith('seed=-') for c in self.calls()))
        self.assertIn('PASSED', p.stdout)

    def test_the_commit_comes_from_program_json_next_to_the_output_folder(self):
        # a program job's checkout has no .git; the harness records the commit in program.json
        sha = 'a3ed928dff3aac3c898ceaf6bfcdbbd0515f21fc'
        with open(os.path.join(self.dir, 'program.json'), 'w') as f:
            json.dump({'ref': 'runs/x', 'sha': sha}, f)
        self.assertEqual(self.run_suite().returncode, 0)
        self.assertEqual(self.summary()['commit'], sha)

    def test_a_bad_commit_in_program_json_is_not_used(self):
        with open(os.path.join(self.dir, 'program.json'), 'w') as f:
            json.dump({'sha': 'not-a-commit'}, f)
        self.assertNotEqual(suite.commit(self.out), 'not-a-commit')
        with open(os.path.join(self.dir, 'program.json'), 'w') as f:
            f.write('{torn')
        self.assertNotEqual(suite.commit(self.out), '{torn')

    def test_a_real_unit_excluded_fails_the_suite_but_not_the_job(self):
        p = self.run_suite(env={'FAKE_BAD': 'unit'})
        self.assertEqual(p.returncode, 0, 'a FAILED verdict is not an error of the job (no retry)')
        s = self.summary()
        self.assertEqual(s['verdict'], 'FAILED')
        self.assertIn('unit-none', s['failed'])
        self.assertNotIn('unit2-c5c7', s['failed'])

    def test_killed_leaf_unit_fails(self):
        self.run_suite(env={'FAKE_BAD': 'leafunit'})
        self.assertIn('leafunit-c5c7', self.summary()['failed'])

    def test_wrong_bench_result_fails(self):
        self.run_suite(env={'FAKE_BAD': 'bench'})
        s = self.summary()
        self.assertEqual(s['verdict'], 'FAILED')
        self.assertTrue(all(n.startswith('bench-') for n in s['failed']), s['failed'])
        row = [r for r in self.rows() if r['name'] == 'bench-root-A0-L7-c11'][0]
        self.assertIn('reference', row['note'])

    def test_failed_certificate_fails(self):
        self.run_suite(env={'FAKE_BAD': 'check'})
        self.assertEqual(self.summary()['failed'], ['check-bench', 'check-bench-seed0'])

    def test_a_control_that_does_not_fail_fails_the_suite(self):
        # a binary that accepts a wrong trace: the controls must catch it
        with open(self.search, 'w') as f:
            f.write(FAKE_SEARCH.replace("wrong = any(k in ' '.join(a) for k in ('k_plus1', 'k_minus1', 'k_all2'))", 'wrong = False'))
        self.run_suite()
        failed = self.summary()['failed']
        self.assertIn('control-trace-plus1-unit', failed)
        self.assertIn('control-trace-minus1-unit', failed)
        self.assertIn('control-trace-all2-unitexact', failed)

    def test_the_exact_judge_gate_runs_twice_and_its_control_is_planned(self):
        names = [s.name for s in suite.plan({'gate'}, '/o', 2)]
        for want in ('unitexact-c5c7', 'unitexact-c5c7-seed0', 'control-trace-all2-unitexact'):
            self.assertIn(want, names)

    def test_the_exact_judge_gate_fails_on_an_exclusion_an_error_or_nothing(self):
        for bad in ('unitexact', 'exact-error', 'empty-unitexact'):
            with self.subTest(bad):
                self.tmp.cleanup()
                self.setUp()
                self.run_suite(env={'FAKE_BAD': bad})
                failed = self.summary()['failed']
                self.assertIn('unitexact-c5c7', failed)
                # the other gate steps and the controls are not dragged down with it
                self.assertNotIn('unit-c5c7', failed)
                self.assertNotIn('control-trace-all2-unitexact', failed)

    def test_the_exact_judge_gate_reads_its_summary_line(self):
        line = ('exact-judge units 1: level 1 searched 1, search errors 0 (counted as not excluded), real units excluded 0; '
                'level 2 searched 1, errors 0, real units excluded 0; trace 2 only, 937 units in the file')
        self.assertEqual(suite.judge_gate(0, line, ('exact',)), (True, ''))
        self.assertFalse(suite.judge_gate(0, '', ('exact',))[0])
        self.assertFalse(suite.judge_gate(0, line + '\n' + line, ('exact',))[0])
        self.assertFalse(suite.judge_gate(0, line.replace('units 1:', 'units 0:'), ('exact',))[0])   # fewer than the file holds
        self.assertFalse(suite.judge_gate(0, line.replace('937 units', '12 units'), ('exact',))[0])  # not the whole file
        self.assertFalse(suite.judge_gate(0, line.replace('level 1 searched 1', 'level 1 searched 0'), ('exact',))[0])
        self.assertFalse(suite.judge_gate(0, line.replace('errors 0, real', 'errors 2, real'), ('exact',))[0])
        self.assertFalse(suite.judge_gate(0, line.replace('trace 2 only', 'trace 1 only'), ('exact',))[0])
        self.assertFalse(suite.judge_gate(0, line.replace('real units excluded 0;', 'real units excluded 1;'), ('exact',))[0])

    def test_the_exact_control_must_exit_1_with_its_summary_line(self):
        out = ('EXCLUDED A REAL UNIT (exact judge) p A0 L=7\n'
               'exact-judge units 94: level 1 searched 94, search errors 0 (counted as not excluded), real units excluded 1; '
               'level 2 searched 94, errors 0, real units excluded 0; trace 2 only, 94 units in the file')
        self.assertTrue(suite.judge_control(1, out)[0])
        self.assertFalse(suite.judge_control(0, out)[0])                                   # it did not fail
        self.assertFalse(suite.judge_control(101, 'EXCLUDED A REAL UNIT (exact judge) p\n')[0])  # it crashed
        self.assertFalse(suite.judge_control(1, out.splitlines()[1])[0])                   # nothing excluded

    def test_the_search_error_range_survives_into_the_certsearch_source(self):
        # the Rust side lists the whole range of an error as survivors with an "error ..." status (README, finding 2);
        # its own unit tests run with `cargo test`. Here only that the source still has them, so they are not dropped.
        with open(os.path.join(REPO, 'rust', 'certsearch', 'src', 'main.rs')) as f:
            src = f.read()
        self.assertIn('fn error_survivors', src)
        self.assertIn('an_error_lists_its_whole_range_as_survivors', src)

    def test_a_gate_step_cannot_pass_with_nothing_checked(self):
        # review finding: exit 0 with no output, zero units, or a search that decided nothing used to pass
        for bad, steps in (('empty-unit', ['unit-none', 'unit-c5c7']), ('zero-units', ['unit-none', 'm3-unit-c5c7']),
                           ('undecided', ['unitaux-all', 'm3-unitaux-c5'])):
            with self.subTest(bad):
                self.tmp.cleanup()
                self.setUp()
                self.run_suite(env={'FAKE_BAD': bad})
                failed = self.summary()['failed']
                for name in steps:
                    self.assertIn(name, failed)

    def test_the_judge_reads_the_counts_of_the_real_summary_lines(self):
        good = ('units 937: rule violations 0, own-configuration failures 0; searched 710, search errors 0 '
                '(counted as not excluded), real units excluded 0')
        self.assertEqual(suite.judge_gate(0, good, ('unit',)), (True, ''))
        self.assertFalse(suite.judge_gate(0, '', ('unit',))[0])
        self.assertFalse(suite.judge_gate(0, good + '\n' + good, ('unit',))[0])           # not exactly one line
        self.assertFalse(suite.judge_gate(0, good.replace('searched 710', 'searched 7'), ('unit',))[0])
        aux = 'search with c5: searched 710, not decided within 3000 nodes %d, REAL UNITS EXCLUDED 0'
        self.assertTrue(suite.judge_gate(0, aux % 1, ('aux', 1))[0])                       # the real warm-start run had 1
        self.assertFalse(suite.judge_gate(0, aux % 30, ('aux', 1))[0])
        self.assertFalse(suite.judge_gate(0, aux % 0, ('aux', 2))[0])                       # a set is missing
        leaf = 'leaf unit test, groups ["c5"]: 937 units, {"killed": 3, "survives": 934}, REAL UNITS KILLED 0'
        self.assertFalse(suite.judge_gate(0, leaf, ('leaf',))[0])

    def test_a_control_that_crashes_does_not_count_as_failing_the_right_way(self):
        # exit 101 after a few lines and no summary line: not "the gate caught a wrong trace"
        self.run_suite(env={'FAKE_CRASH': '1'})
        failed = self.summary()['failed']
        self.assertIn('control-trace-plus1-unit', failed)
        row = [r for r in self.rows() if r['name'] == 'control-trace-plus1-unit'][0]
        self.assertIn('MISSING', row['note'])

    def test_check_bench_compares_the_certificate_count_with_the_result_files(self):
        self.run_suite()
        self.assertEqual(self.summary()['verdict'], 'PASSED')
        # the checker saw fewer certificates than the search says it wrote: a missing or truncated file
        with open(self.check, 'w') as f:
            f.write(FAKE_CHECK.replace('4770', '12'))
        os.remove(os.path.join(self.out, 'summary.json'))
        rows = os.path.join(self.out, 'rows.jsonl')
        with open(rows) as rf:
            keep = [l for l in rf if '"check-bench' not in l]
        with open(rows, 'w') as rf:
            rf.writelines(keep)
        self.run_suite()
        self.assertEqual(self.summary()['failed'], ['check-bench', 'check-bench-seed0'])
        note = [r for r in self.rows() if r['name'] == 'check-bench'][-1]['note']
        self.assertIn('result files say', note)
        self.assertIn('claims are not checked here', note)

    # --- the dashboard files (Feed) ---

    def feed_dir(self):
        d = os.path.join(self.dir, 'feed')
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, 'run.json'), 'w') as f:       # what the program runner writes first
            json.dump({'v': 1, 'run_id': 'x', 'kind': 'program', 'about': {'what': 'A.'}, 'started_ts': 5, 'cells': []}, f)
        return d

    def feed_json(self, d, name):
        with open(os.path.join(d, name)) as f:
            return json.load(f)

    def feed_rows(self, d):
        with open(os.path.join(d, 'results.jsonl')) as f:
            return [json.loads(l) for l in f]

    def test_the_run_shows_its_cells_and_steps_on_the_dashboard(self):
        d = self.feed_dir()
        self.assertEqual(self.run_suite('--feed', d).returncode, 0)
        run = self.feed_json(d, 'run.json')
        self.assertEqual(run['work'], 'program')
        self.assertEqual(sorted(map(tuple, run['cells'])), [('A', 14, 0, 7), ('B', 14, 1, 6), ('B', 14, 1, 7)])
        self.assertEqual((run['about'], run['started_ts'], run['kind']), ({'what': 'A.'}, 5, 'program'))   # kept
        rows = self.feed_rows(d)
        self.assertEqual(sorted((r['case'], r['t'], r['delta'], r['L']) for r in rows),
                         [('A', 14, 0, 7), ('B', 14, 1, 6), ('B', 14, 1, 7)])
        self.assertEqual(os.listdir(os.path.join(d, 'ckpt')), [], 'a finished cell has no checkpoint')
        st = self.feed_json(d, 'stages.json')
        self.assertEqual((st['work'], st['done'], st['total'], st['failed'], st['result'], st['now'], st['cells_done']),
                         ('program', 33, 33, 0, 'passed', '', 3))     # 30 before the exact-judge steps (two gate steps, one control)
        self.assertEqual(st['failed_cells'], [])

    def test_a_failed_step_marks_its_cell_failed(self):
        d = self.feed_dir()
        self.run_suite('--feed', d, env={'FAKE_BAD': 'bench'})
        st = self.feed_json(d, 'stages.json')
        self.assertEqual(st['result'], 'FAILED')
        self.assertEqual(sorted(st['failed_cells']), ['A|14|0|7', 'B|14|1|6', 'B|14|1|7'])
        self.assertTrue(all(n.startswith('bench-') for n in st['failed_steps']), st['failed_steps'])

    def test_a_failed_check_marks_every_cell_failed(self):
        d = self.feed_dir()
        self.run_suite('--feed', d, env={'FAKE_BAD': 'check'})
        self.assertEqual(len(self.feed_json(d, 'stages.json')['failed_cells']), 3)

    def test_resume_does_not_repeat_a_cell_row(self):
        d = self.feed_dir()
        self.run_suite('--feed', d)
        self.run_suite('--feed', d)
        self.assertEqual(len(self.feed_rows(d)), 3)

    def test_the_folder_above_out_is_used_when_the_runner_left_program_json(self):
        with open(os.path.join(self.dir, 'program.json'), 'w') as f:
            json.dump({'sha': 'a' * 40}, f)
        self.run_suite()
        self.assertEqual(self.feed_json(self.dir, 'stages.json')['result'], 'passed')
        self.assertEqual(self.feed_json(self.dir, 'run.json')['work'], 'program')

    def test_without_the_runner_there_are_no_dashboard_files(self):
        self.run_suite()
        for name in ('run.json', 'stages.json', 'results.jsonl', 'ckpt'):
            self.assertFalse(os.path.exists(os.path.join(self.dir, name)), name)

    def test_the_eta_is_the_average_step_times_the_steps_left_less_the_time_of_the_step_now(self):
        self.assertEqual(suite.eta_left([40, 50, 60], 2, 0), 100.0)
        self.assertEqual(suite.eta_left([40, 50, 60], 2, 20), 80.0)

    def test_a_step_that_has_outlasted_the_average_gives_no_eta_instead_of_a_wrong_one(self):
        # six quick steps (about 48 s each) and then the long one, as in the first fin run
        took = [48.0] * 6
        self.assertEqual(suite.eta_left(took, 1, 18 * 60 + 27), 0)
        self.assertEqual(suite.eta_left(took, 1, 48.0), 0)
        self.assertGreater(suite.eta_left(took, 1, 47.0), 0)

    def test_no_eta_without_a_finished_step_or_without_a_step_left(self):
        self.assertEqual(suite.eta_left([], 3, 0), 0)
        self.assertEqual(suite.eta_left([10.0], 0, 0), 0)

    def test_a_cell_that_has_begun_has_a_checkpoint_and_no_row(self):
        d = self.feed_dir()
        steps = suite.plan({'bench'}, os.path.join(self.dir, 'o'), 2)
        done = {}
        feed = suite.Feed(d, steps, done, time.time() - 5)
        feed.start('running')
        self.assertEqual(os.listdir(os.path.join(d, 'ckpt')), [])
        first = [s for s in steps if s.cell == ('A', 14, 0, 7)][0]
        feed.begin(first)                                                   # running now, nothing finished
        ck = self.feed_json(os.path.join(d, 'ckpt'), 'split_A_14_0_7.json')
        self.assertEqual((ck['subtasks_done'], len(ck['queue'])), (0, 4))
        done[first.name] = {'ok': True, 'sec': 2.0, 'ran': True}
        feed.end()
        ck = self.feed_json(os.path.join(d, 'ckpt'), 'split_A_14_0_7.json')
        self.assertEqual((ck['subtasks_done'], len(ck['queue'])), (1, 3))
        self.assertFalse(os.path.exists(os.path.join(d, 'results.jsonl')))
        st = self.feed_json(d, 'stages.json')
        self.assertEqual((st['done'], st['total'], st['result'], st['cells_done']), (1, 9, 'running', 0))      # selftest, 6 bench, 2 check
        self.assertGreater(st['eta_sec'], 0)

    def test_a_feed_that_cannot_write_does_not_fail_the_run(self):
        blocked = os.path.join(self.dir, 'blocked')
        with open(blocked, 'w') as f:                      # a file where the folder should be
            f.write('x')
        p = self.run_suite('--feed', blocked)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.summary()['verdict'], 'PASSED')

    def test_every_row_names_the_binary_it_ran(self):
        self.run_suite()
        rows = self.rows()
        self.assertTrue(all(r['binary'] and len(r['binary']) == 16 for r in rows), [r['name'] for r in rows if not r['binary']])

    def test_a_rerun_of_a_bench_step_starts_from_an_empty_folder(self):
        self.run_suite()
        stale = os.path.join(self.out, 'bench', 'root-A0-L7-c11', 'stale.res.json')
        with open(stale, 'w') as f:
            f.write('{}')
        rows = os.path.join(self.out, 'rows.jsonl')
        with open(rows) as rf:
            keep = [l for l in rf if '"name": "bench-root-A0-L7-c11"' not in l]
        with open(rows, 'w') as rf:
            rf.writelines(keep)
        self.run_suite()
        self.assertFalse(os.path.exists(stale))
        self.assertEqual(self.summary()['verdict'], 'PASSED')

    def test_resume_skips_finished_steps_and_keeps_failed_ones(self):
        self.run_suite(env={'FAKE_BAD': 'unit'})
        n1 = len(self.calls())
        p = self.run_suite()          # the fake behaves now, but a failed row is final
        self.assertEqual(p.returncode, 0)
        self.assertEqual(len(self.calls()), n1, 'nothing may be run again')
        self.assertIn('unit-none', self.summary()['failed'])

    def test_resume_after_a_torn_row(self):
        self.run_suite()
        path = os.path.join(self.out, 'rows.jsonl')
        with open(path) as f:
            lines = f.read().splitlines()
        with open(path, 'w') as f:       # the last row cut in half, as a kill can leave it
            f.write('\n'.join(lines[:-1]) + '\n' + lines[-1][:20])
        os.remove(os.path.join(self.out, 'summary.json'))
        before = len(self.calls())
        p = self.run_suite()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.summary()['verdict'], 'PASSED')
        self.assertEqual(len(self.calls()), before, 'the check step is not a call of the search binary')

    def test_a_step_that_runs_too_long_is_abandoned(self):
        p = self.run_suite('--suites', 'gate', '--step-min', '0.01', env={'FAKE_SLOW': '1'})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        row = [r for r in self.rows() if r['name'] == 'unit-none'][0]
        self.assertFalse(row['ok'])
        self.assertIn('abandon', row['note'])

    def test_bad_suite_name(self):
        p = self.run_suite('--suites', 'nonsense')
        self.assertEqual(p.returncode, 2)

    def test_missing_binary_is_an_error_of_the_job(self):
        p = subprocess.run([sys.executable, SUITE, self.out, '--search', '/nonexistent/x', '--check', self.check],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 1)

    def test_the_units_file_is_the_one_of_the_gate(self):
        with open(suite.UNITS) as f:
            u = json.load(f)
        self.assertEqual(len(u), 937)
        self.assertTrue(all({'k', 'L', 'case', 't'} <= set(x) for x in u))


if __name__ == '__main__':
    unittest.main()
