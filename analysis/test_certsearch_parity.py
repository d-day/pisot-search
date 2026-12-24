"""Tests for rust/certsearch/parity.py, the Python-against-Rust parity run (the `parity` suite of suite.py).

The searches themselves are not run here (they need the real binary and numpy/scipy); a stand-in binary writes
result files so the steps' bookkeeping, the claim building and the comparison are tested: what makes PARITY
PASSED and what must make it FAILED.

    python3 -m unittest analysis.test_certsearch_parity -v
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
CS = os.path.join(REPO, 'rust', 'certsearch')
sys.path.insert(0, CS)
import parity  # noqa: E402
import suite  # noqa: E402

POSIX = os.name == 'posix'
PARITY = os.path.join(CS, 'parity.py')


def run_main(*argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = parity.main(list(argv))
    return rc, buf.getvalue()


def get(path):
    with open(path) as f:
        return json.load(f)


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def root_res(case, L, cls, lo, hi, excluded, err=None, sec=1.0):
    return dict(case=case, L=L, mask=0, cls=list(cls), lo=lo, hi=hi, groups=['c5', 'c7'], excluded=list(excluded),
                survivors={}, err=err, leaves=1, solves=1, sec=sec, file='x.jsonl')


class Jobs(unittest.TestCase):
    def test_the_jobs_are_the_benchmark_jobs(self):
        roots, l2s = parity.bench_jobs()
        self.assertEqual(roots, [('A0', 7, 0, 48, 58), ('B1', 7, 0, 36, 49)])
        self.assertEqual(l2s, [('B1', 6, 0, (1, 0), 32)])
        self.assertEqual([b[0] for b in suite.BENCH], ['root-A0-L7-c11', 'root-B1-L7-c00', 'l2-B1-L6-c10'])

    def test_windows_hold_the_benchmark_range_of_mask_0_only(self):
        w = parity.windows(parity.bench_jobs()[0])
        self.assertEqual(sorted(w), ['t=14 A0 L=7', 't=14 B1 L=7'])
        self.assertEqual(w['t=14 A0 L=7']['alive'], {'0': list(range(48, 59))})
        self.assertEqual(w['t=14 B1 L=7']['alive'], {'0': list(range(36, 50))})

    def test_a_window_outside_the_admissible_range_is_refused(self):
        with self.assertRaises(AssertionError):
            parity.windows([('A0', 7, 0, 1, 58)])

    def test_every_class_of_the_mask_is_run(self):
        names = parity.expected_root_names(parity.bench_jobs()[0])
        self.assertEqual(len(names), 8)
        self.assertIn('root_t14_A0_L7_m0_c11_48_58', names)
        self.assertIn('root_t14_B1_L7_m0_c00_36_49', names)

    def test_the_suite_plan_has_the_parity_steps_and_default_suites_do_not(self):
        steps = [s.name for s in suite.plan({'parity'}, '/o', 4)]
        self.assertEqual(steps[1], 'parity-prepare')
        self.assertEqual(steps[-1], 'parity-compare')
        self.assertEqual(len([s for s in steps if s.startswith('parity-')]), 10)
        self.assertFalse([s.name for s in suite.plan({'gate', 'bench'}, '/o', 4) if s.name.startswith('parity')])

    def test_judge_reads_the_parity_line_and_the_exit_code(self):
        self.assertTrue(suite.judge_parity(0, 'x\nPARITY OK: 8 root jobs\n')[0])
        self.assertFalse(suite.judge_parity(1, 'PARITY FAILED: bad\n')[0])
        self.assertFalse(suite.judge_parity(0, 'PARITY FAILED: bad\n')[0])
        self.assertFalse(suite.judge_parity(0, 'no line at all\n')[0])
        self.assertFalse(suite.judge_parity(1, 'PARITY OK: but exit 1\n')[0])


class Dashboard(unittest.TestCase):
    """The parity steps fill the three benchmark cells of the grid, and a cell is done only when both engines have run it."""

    def feed(self, d, finished):
        steps = suite.plan({'parity'}, os.path.join(d, 'out'), 4)
        done = {s.name: dict(ok=True, sec=1.0, ran=True) for s in steps if s.name in finished}
        f = suite.Feed(d, steps, done, 0.0)
        f.start('running')
        f.write()
        return f, steps, done

    def stages(self, d):
        return get(os.path.join(d, 'stages.json'))

    def rows(self, d):
        p = os.path.join(d, 'results.jsonl')
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(l) for l in f if l.strip()]

    def test_the_cells_are_the_three_benchmark_cells(self):
        with tempfile.TemporaryDirectory() as d:
            f, steps, _ = self.feed(d, set())
            self.assertEqual(sorted(f.cells), [('A', 14, 0, 7), ('B', 14, 1, 6), ('B', 14, 1, 7)])
            self.assertEqual(get(os.path.join(d, 'run.json'))['work'], 'program')
            self.assertEqual(self.stages(d)['cells'], 3)

    def test_one_engine_alone_does_not_finish_a_cell(self):
        with tempfile.TemporaryDirectory() as d:
            python = {'parity-python-root', 'parity-python-l2', 'parity-python-claims', 'parity-python-check'}
            self.feed(d, python)
            self.assertEqual(self.stages(d)['cells_done'], 0)
            self.assertEqual(self.rows(d), [])
            self.assertTrue(os.listdir(os.path.join(d, 'ckpt')))              # the cells show as active

    def test_both_engines_and_the_comparison_finish_every_cell(self):
        with tempfile.TemporaryDirectory() as d:
            steps = suite.plan({'parity'}, os.path.join(d, 'out'), 4)
            self.feed(d, {s.name for s in steps})
            st = self.stages(d)
            self.assertEqual((st['cells_done'], st['failed']), (3, 0))
            self.assertEqual(len(self.rows(d)), 3)

    def test_a_failed_step_marks_its_cells(self):
        with tempfile.TemporaryDirectory() as d:
            steps = suite.plan({'parity'}, os.path.join(d, 'out'), 4)
            done = {s.name: dict(ok=True, sec=1.0, ran=True) for s in steps}
            done['parity-rust-l2']['ok'] = False
            f = suite.Feed(d, steps, done, 0.0)
            f.start('running')
            st = self.stages(d)
            self.assertEqual(st['failed_cells'], ['B|14|1|6'])
            self.assertEqual(st['failed_steps'], ['parity-rust-l2'])


class Prepare(unittest.TestCase):
    def test_prepare_copies_one_checker_for_both_engines(self):
        with tempfile.TemporaryDirectory() as d:
            rc, text = run_main('prepare', d)
            self.assertEqual(rc, 0, text)
            lib = os.path.join(d, 'parity', 'lib')
            for f in ('rootgen.py', 'certify2.py', 'recheck.py'):
                self.assertTrue(os.path.exists(os.path.join(lib, f)), f)
            self.assertEqual(parity.sha256(os.path.join(lib, 'certify2.py')),
                             parity.sha256(os.path.join(REPO, 'analysis', 'root_coordinate_cuts', 'certify2.py')))
            self.assertIn(parity.sha256(os.path.join(lib, 'certify2.py')), text)
            self.assertTrue(os.path.exists(os.path.join(d, 'parity', 'windows.json')))


class Check(unittest.TestCase):
    def test_the_summary_line_of_recheck_is_read(self):
        line = 'groups 2; certificates: 1234 checked, 0 failed; root claims: 5 checked, 0 uncovered; leaf claims: 0 checked, 0 uncovered'
        self.assertEqual(parity.parse_check(line), dict(groups=2, certificates=1234, failed=0, claims=5, uncovered=0,
                                                       leaf_claims=0, leaf_uncovered=0))
        self.assertIsNone(parity.parse_check('RESULT: all certificates passed'))


class Claims(unittest.TestCase):
    def test_a_claim_needs_every_class(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_main('prepare', d)[0], 0)
            root = parity.edir(d, 'python', 'root')
            for cls in ((1, 1), (1, 0), (0, 1), (0, 0)):
                ex = [a for a in range(48, 59) if not (cls == (0, 0) and a == 50)]     # class 00 leaves A_1 = 50 alive
                put(os.path.join(root, 'root_t14_A0_L7_m0_c%d%d_48_58.res.json' % cls), root_res('A0', 7, cls, 48, 58, ex))
            rc, text = run_main('claims', 'python', d)
            self.assertEqual(rc, 0, text)
            with open(os.path.join(root, 'claims_t14.jsonl')) as f:
                claims = [json.loads(l) for l in f]
            self.assertEqual([(c['case'], c['mask'], c['range']) for c in claims],
                             [('A0', 0, [48, 49]), ('A0', 0, [51, 58])])
            self.assertEqual(parity.claimed(root), {('A0', 7, 0, a) for a in list(range(48, 50)) + list(range(51, 59))})

    def test_a_class_that_was_not_run_gives_no_claim(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_main('prepare', d)[0], 0)
            root = parity.edir(d, 'rust', 'root')
            put(os.path.join(root, 'root_t14_A0_L7_m0_c11_48_58.res.json'), root_res('A0', 7, (1, 1), 48, 58, range(48, 59)))
            self.assertEqual(run_main('claims', 'rust', d)[0], 0)
            self.assertEqual(parity.claimed(root), set())


FAKE_BIN = textwrap.dedent('''\
    # stand-in for certsearch: writes the result file of a root job that excludes its whole range
    import json, os, sys
    a = sys.argv[1:]
    if os.environ.get('FAKE_DIE'):
        sys.exit(3)
    t, case, L, mask, cls, lo, hi, out = a[1], a[2], a[3], a[4], a[5], int(a[6]), int(a[7]), a[8]
    name = 'root_t%s_%s_L%s_m%s_c%s_%d_%d' % (t, case, L, mask, cls, lo, hi)
    open(os.path.join(out, name + '.jsonl'), 'w').write('')
    json.dump(dict(case=case, L=int(L), mask=int(mask), cls=[int(cls[0]), int(cls[1])], lo=lo, hi=hi, groups=['c5', 'c7'],
                   excluded=list(range(lo, hi + 1)), survivors={}, err=None, leaves=0, solves=0, sec=0.1, file=name + '.jsonl'),
              open(os.path.join(out, name + '.res.json'), 'w'))
    print(json.dumps({'ok': 1}))
    ''')


@unittest.skipUnless(POSIX, 'the stand-in binary is a script')
class RustRootStep(unittest.TestCase):
    def binary(self, d):
        py = os.path.join(d, 'fake.py')
        put(py, FAKE_BIN)
        path = os.path.join(d, 'certsearch')
        put(path, '#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, py))
        os.chmod(path, 0o755)
        return path

    def test_the_rust_root_step_runs_every_class_through_the_driver(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_main('prepare', d)[0], 0)
            b = self.binary(d)
            p = subprocess.run([sys.executable, PARITY, 'root', 'rust', d, '--search', b, '--workers', '2'],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn('PARITY OK: 8 root jobs', p.stdout)
            self.assertIn('engine: rust certsearch', p.stdout)          # the driver says which binary ran
            self.assertEqual(len(parity.load_results(parity.edir(d, 'rust', 'root'), 'root_t14_*.res.json')), 8)

    def test_a_dying_binary_fails_the_step(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(run_main('prepare', d)[0], 0)
            b = self.binary(d)
            env = dict(os.environ, FAKE_DIE='1')
            p = subprocess.run([sys.executable, PARITY, 'root', 'rust', d, '--search', b, '--workers', '2'],
                               capture_output=True, text=True, env=env)
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertIn('PARITY FAILED', p.stdout)

    def test_the_rust_engine_without_a_binary_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            rc, text = run_main('root', 'rust', d)
            self.assertEqual(rc, 1)
            self.assertIn('needs --search', text)


class Compare(unittest.TestCase):
    """compare() on synthetic result, claim and check files."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        self.sha = 'a' * 64

    def tearDown(self):
        self.tmp.cleanup()

    def engine(self, e, root_excl, claims, l2_excl, err=None, check_ok=True, sha=None):
        root = parity.edir(self.d, e, 'root')
        for cls in ((1, 1), (1, 0), (0, 1), (0, 0)):
            put(os.path.join(root, 'root_t14_A0_L7_m0_c%d%d_48_58.res.json' % cls), root_res('A0', 7, cls, 48, 58, root_excl, err=err))
        put(os.path.join(root, 'claims_t14.jsonl'),
            ''.join(json.dumps(dict(type='claim', t=14, case='A0', L=7, mask=0, range=r)) + '\n' for r in claims))
        l2 = parity.edir(self.d, e, 'l2')
        r = dict(t=14, case='B1', L=6, mask=0, cls=[1, 0], A1=32, excluded=list(l2_excl), survivors=[], err=None, sec=2.0)
        put(os.path.join(l2, 'l2_t14_B1_L6_m0_c10_32.res.json'), r)
        ck = dict(rc=0 if check_ok else 1, checker_sha256=sha or self.sha, groups=1, certificates=10, failed=0 if check_ok else 2,
                  claims=len(claims), uncovered=0, leaf_claims=0, leaf_uncovered=0)
        put(os.path.join(self.d, 'parity', e, 'check.json'), dict(root=ck, l2=dict(ck, claims=0)))
        put(os.path.join(self.d, 'parity', e, 'root_step.json'), dict(wall=5.0, rc=0))

    def verdict(self):
        rc, text = run_main('compare', self.d)
        return rc, text, get(os.path.join(self.d, 'parity', 'compare.json'))

    def test_equal_results_pass(self):
        for e in ('python', 'rust'):
            self.engine(e, range(48, 59), [[48, 58]], range(2, 162))
        rc, text, s = self.verdict()
        self.assertEqual((rc, s['verdict'], s['problems']), (0, 'PASSED', []), text)

    def test_extra_rust_exclusions_pass_and_are_listed(self):
        self.engine('python', range(48, 58), [[48, 57]], range(2, 160))
        self.engine('rust', range(48, 59), [[48, 58]], range(2, 162))
        rc, text, s = self.verdict()
        self.assertEqual(rc, 0, text)
        self.assertEqual(s['claims']['rust_only'], [['A0', 7, 0, 58]])
        self.assertEqual(s['claims']['python_only'], [])
        self.assertIn('NOTE: Rust excluded 1 A_1', text)

    def test_a_python_exclusion_that_rust_misses_fails(self):
        self.engine('python', range(48, 59), [[48, 58]], range(2, 162))
        self.engine('rust', range(48, 58), [[48, 57]], range(2, 162))
        rc, text, s = self.verdict()
        self.assertEqual((rc, s['verdict']), (1, 'FAILED'), text)
        self.assertTrue(any('claims: 1 A_1 are excluded by Python and not by Rust' in p for p in s['problems']), s['problems'])
        self.assertTrue(any('root_t14_A0_L7_m0_c11_48_58' in p for p in s['problems']))

    def test_a_missed_level_2_value_fails(self):
        self.engine('python', range(48, 59), [[48, 58]], range(2, 162))
        self.engine('rust', range(48, 59), [[48, 58]], range(2, 161))
        rc, text, s = self.verdict()
        self.assertEqual((rc, s['verdict']), (1, 'FAILED'), text)

    def test_an_error_result_fails(self):
        self.engine('python', range(48, 59), [[48, 58]], range(2, 162))
        self.engine('rust', range(48, 59), [[48, 58]], range(2, 162), err='certsearch exit 3')
        self.assertEqual(self.verdict()[0], 1)

    def test_a_check_that_did_not_pass_clean_fails_even_if_the_sets_agree(self):
        self.engine('python', range(48, 59), [[48, 58]], range(2, 162))
        self.engine('rust', range(48, 59), [[48, 58]], range(2, 162), check_ok=False)
        rc, text, s = self.verdict()
        self.assertEqual(rc, 1, text)
        self.assertTrue(any('certify2 did not pass clean' in p for p in s['problems']))

    def test_two_different_checkers_fail(self):
        self.engine('python', range(48, 59), [[48, 58]], range(2, 162))
        self.engine('rust', range(48, 59), [[48, 58]], range(2, 162), sha='b' * 64)
        rc, text, s = self.verdict()
        self.assertEqual(rc, 1, text)
        self.assertTrue(any('different certify2.py' in p for p in s['problems']))

    def test_a_missing_engine_fails(self):
        self.engine('python', range(48, 59), [[48, 58]], range(2, 162))
        rc, text, s = self.verdict()
        self.assertEqual(rc, 1, text)


if __name__ == '__main__':
    unittest.main()
