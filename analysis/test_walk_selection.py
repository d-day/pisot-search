"""The proof path's choice of Astra walk (PISOT_ASTRA_WALK, muse-resume/pipeline/walk_selection.py):

    python3 -m unittest discover -s analysis -p test_walk_selection.py

The default, python, must behave exactly as before the setting existed: same results, same rows, same
fingerprint. The conditions for fast are in docs/ASTRA_WALK_FAST.md. Needs sympy and mpmath, like the solver.
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ASTRA = os.path.join(HERE, 'astra')
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
for p in (REPO, os.path.join(REPO, 'cluster'), ASTRA, PIPE):
    if p not in sys.path:
        sys.path.insert(0, p)
try:
    import pisot_solver
    import q_search
    import recertify
except ImportError as e:
    raise unittest.SkipTest(f'the verifier needs sympy and mpmath: {e}')

CELL = ('B', 9, 1, 3)       # as in test_resumable_check.py: 11 real survivors in the committed ledger
with open(os.path.join(PIPE, 'q_search_results.jsonl')) as _f:
    ROWS = next([s['Q'] for s in r['survivors']] for r in map(json.loads, _f)
                if (r['case'], r['t'], r['delta'], r['L']) == CELL and r['survivors'])
with mock.patch.dict(os.environ, {'STAGE2_INLINE_LLL': '0'}):       # today's filters drop some of the old ledger's
    ROWS = [s['Q'] for s in q_search.filter_lines(*CELL, [' '.join(map(str, q)) for q in ROWS])[0]][:3]
assert len(ROWS) == 3
LINES = [' '.join(map(str, q)) for q in ROWS]
# A survivor that ends as astra_candidates (test_recertify.Q_HARD).
Q_CAND = [2, -38, 311, -1440, 4170, -7890, 9906, -8223, 4421, -1478, 286, -28, 1]
OLD_KEYS = {'Q', 'A_coeffs_asc', 'F0', 'LB', 'lll_status', 'lll_method', 'lll_nodes', 'lll_sec'}


def run_python(code, *args, **env):
    """A fresh process, as a worker starts, with the walk settings only if given."""
    full = {k: v for k, v in os.environ.items() if k not in ('PISOT_ASTRA_WALK', 'PISOT_WALK_ENGINE')}
    full.update(env)
    return subprocess.run([sys.executable, '-c', code, *args], capture_output=True, text=True, env=full, timeout=300)


class Base(unittest.TestCase):
    def setUp(self):
        import walk_selection
        self.ws = walk_selection
        self.forget()
        self.addCleanup(self.forget)

    def forget(self):
        """A process reads the setting once; each test is a new process as far as the module knows."""
        self.ws._selection = self.ws._bound = None

    def select(self, engine):
        self.forget()
        p = mock.patch.dict(os.environ, {'PISOT_ASTRA_WALK': engine})
        p.start()
        self.addCleanup(p.stop)

    def select_test(self, engine='fast', run='r1'):
        """As run.sh sets up a test-only search run with PISOT_TEST_WALK. Its walk is the solver's own module,
        so a test can make that walk misbehave; proof work's private copy cannot be patched."""
        self.forget()
        p = mock.patch.dict(os.environ, {'PISOT_WALK_ENGINE': engine, 'PISOT_RUN_MODE': 'speculative',
                                         'PISOT_TEST_RUN_ID': run})
        p.start()
        self.addCleanup(p.stop)

    def run_case(self):
        with mock.patch.object(q_search, '_get_Q_lines', lambda *a, **kw: (LINES, '', False)):
            return q_search.run_case(*CELL, checkpoint=False)['survivors']


class Selection(Base):
    def test_values(self):
        ws = self.ws
        for env in ({}, {'PISOT_ASTRA_WALK': ''}, {'PISOT_ASTRA_WALK': 'python'}, {'PISOT_TEST_WALK': 'fast'}):
            self.assertEqual(ws.engine_from(env), 'python', env)
        self.assertEqual(ws.engine_from({'PISOT_ASTRA_WALK': 'fast'}), 'fast')
        for bad in ('Fast', ' fast', 'c', '1', 'python,fast'):
            with self.assertRaises(ws.WalkSelectionError):
                ws.engine_from({'PISOT_ASTRA_WALK': bad})

    def test_it_is_read_once_per_process(self):
        self.assertEqual(self.ws.selected(), 'python')
        with mock.patch.dict(os.environ, {'PISOT_ASTRA_WALK': 'fast'}):
            self.assertEqual(self.ws.selected(), 'python')

    def test_every_proof_call_names_the_engine(self):
        """Both inline call sites of q_search.py and recertify._work; caps and LLL budgets as before."""
        seen = []

        def certify(*a, **kw):
            seen.append(kw)
            return {'status': 'EMPTY', 'method': 'lll', 'bb_nodes': 1, 'pisot_solutions': []}
        with mock.patch.object(pisot_solver, 'certify_Q_simplex', certify):
            q_search.filter_lines(*CELL, LINES[:1])
            seen[1:] = []
            self.run_case()
            seen[2:] = []
            recertify._work((*CELL, ROWS[0], 7, 2, 200))
            recertify._work(('A', 12, 1, 2, Q_CAND, 7, 2, 200))
        self.assertEqual(seen[0], {'trace_k': 2, 'max_nodes': 1000000, 'walk_engine': 'python'})
        self.assertEqual(seen[1], seen[0])
        self.assertEqual([(k['walk_engine'], k['max_nodes'], k['astra_cap'], k['astra_late_cap']) for k in seen[-2:]],
                         [('python', 7, 2000, 200), ('python', 7, 20000, 200)])

    def test_a_swapped_in_older_verifier_still_works(self):
        """PISOT_TEST_VERIFIER can bring a pisot_solver.py from before walk_engine existed."""
        def old(case, delta, Qc, trace_k=2, max_nodes=0):
            return {'status': 'EMPTY', 'method': 'lll', 'bb_nodes': 1, 'pisot_solutions': []}
        with mock.patch.object(pisot_solver, 'certify_Q_simplex', old):
            self.assertEqual(q_search.filter_lines(*CELL, LINES[:1])[0][0]['lll_status'], 'EMPTY')
        with self.assertRaises(self.ws.WalkSelectionError):
            self.ws.solver_kwargs(old, 'fast')

    def test_a_bad_value_stops_and_is_never_an_error_row(self):
        self.select('quick')
        for call in (lambda: q_search.filter_lines(*CELL, LINES[:1]), self.run_case,
                     lambda: recertify._work((*CELL, ROWS[0], 7, 2, 200))):
            with self.assertRaises(self.ws.WalkSelectionError):
                call()
        with self.assertRaises(SystemExit) as e:
            recertify.main(['--results', os.devnull, '--summary'])
        self.assertIn('PISOT_ASTRA_WALK', str(e.exception))

    def test_a_worker_refuses_a_bad_value_and_a_test_run_refuses_fast(self):
        d = tempfile.mkdtemp()
        run = os.path.join(d, 'r1')
        code = 'import sys, worker; sys.argv[0] = "worker.py"; worker.main()'
        env = {'PYTHONPATH': PIPE}
        r = run_python(code, '--results-file', os.path.join(d, 'x.jsonl'), '--ckpt-dir', os.path.join(d, 'c'),
                       PISOT_ASTRA_WALK='quick', **env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('PISOT_ASTRA_WALK must be python or fast', r.stderr)
        r = run_python(code, '--test-run', 'r1', '--results-file', os.path.join(run, 'x.jsonl'),
                       '--ckpt-dir', os.path.join(run, 'c'), PISOT_ASTRA_WALK='fast', **env)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('a test run must not have it', r.stderr)

    def test_checker_runs_refuse_it(self):
        import check_item
        import check_run
        with self.assertRaises(SystemExit) as e:
            check_item.settings_from({'PISOT_ASTRA_WALK': 'fast'})
        self.assertIn('PISOT_TEST_WALK', str(e.exception))
        self.assertEqual(check_item.settings_from({'PISOT_TEST_WALK': 'fast'})['walk'], 'fast')
        self.select('fast')
        d = tempfile.mkdtemp()
        with self.assertRaises(SystemExit) as e:
            check_run.main(['--test-run', 'r1', '--run-dir', os.path.join(d, 'r1'), '--survivors', 'x'])
        self.assertIn('PISOT_TEST_WALK', str(e.exception))


class ExecutingCode(Base):
    """fast starts only when the code in memory is the reviewed code of the solver's own folder."""
    START = 'import walk_selection as w; w.start(); print("started")'

    @classmethod
    def setUpClass(cls):
        cls.tree = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.tree)
        cls.pipe = os.path.join(cls.tree, 'muse-resume', 'pipeline')
        cls.astra = os.path.join(cls.tree, 'analysis', 'astra')
        os.makedirs(cls.pipe)
        for n in ('pisot_solver.py', 'q_search.py', 'qcache_reuse.py', 'recertify.py', 'walk_selection.py', 'evidence.py'):
            shutil.copy(os.path.join(PIPE, n), cls.pipe)

    def setUp(self):
        super().setUp()
        shutil.rmtree(self.astra, ignore_errors=True)
        os.makedirs(self.astra)
        for n in ('verify.py', 'verify_fast.py', 'walk_reviewed.json'):
            shutil.copy(os.path.join(ASTRA, n), self.astra)

    def start(self, engine='fast', code=START, **env):
        env.setdefault('PYTHONPATH', self.pipe)
        return run_python(code, PISOT_ASTRA_WALK=engine, PYTHONDONTWRITEBYTECODE='1', **env)

    def refused(self, text, **kw):
        r = self.start(**kw)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotIn('started', r.stdout)
        self.assertIn('ERROR: ', r.stderr)
        self.assertIn(text, r.stderr)

    def edit(self, name, old, new):
        p = os.path.join(self.astra, name)
        with open(p) as f:
            s = f.read()
        self.assertIn(old, s)
        with open(p, 'w', newline='\n') as f:
            f.write(s.replace(old, new))

    def test_the_reviewed_code_starts_and_says_what_it_is(self):
        r = self.start()
        self.assertEqual((r.returncode, r.stdout.splitlines()[-1:]), (0, ['started']), r.stderr)
        self.assertIn('verify.py 3526faee1f1dc4254536f49bb4f3a19ca0f9eb2b', r.stdout)
        self.assertIn('verify_fast.py f3d723c90b1c5e77b1bb7e5fc6a8c83c7af25896', r.stdout)

    def test_a_changed_walk_is_refused_and_python_does_not_care(self):
        for name in ('verify.py', 'verify_fast.py'):
            with self.subTest(name):
                self.setUp()
                with open(os.path.join(self.astra, name), 'a') as f:
                    f.write('# one more line\n')
                self.refused('math-fable or ASTRA')
                self.assertEqual(self.start('python').stdout, 'started\n')

    def test_another_verify_module_is_refused(self):
        decoy = os.path.join(self.tree, 'decoy')
        os.makedirs(decoy, exist_ok=True)
        shutil.copy(os.path.join(self.astra, 'verify.py'), decoy)
        self.refused('different verify.py',
                     code='import sys; sys.path.insert(0, %r); import verify; ' % decoy + self.START)

    def test_a_failed_import_stops_the_start_not_each_survivor(self):
        os.remove(os.path.join(self.astra, 'verify_fast.py'))
        self.refused('verify_fast')
        code = ('import recertify; recertify._work(("B", 9, 1, 3, %r, 7, 2, 200))' % ROWS[0])
        r = self.start(code=code)
        self.assertIn('WalkSelectionError', r.stderr)

    def test_replaced_functions_and_references_are_refused(self):
        pre = 'import pisot_solver, verify, verify_fast as vf; '
        for what in ('verify.det = lambda M: 1; ', 'vf._extend = lambda *a: [1]; ', 'vf.det = lambda M: 1; ',
                     'import types; vf._ref = types.SimpleNamespace(check=verify.check); ',
                     'pisot_solver._astra_verify = None; ', 'pisot_solver.walk_check = lambda e: verify.check; '):
            with self.subTest(what):
                self.refused('', code=pre + what + self.START)

    def test_a_walk_that_is_switched_off_is_refused(self):
        self.refused('STAGE1_ASTRA', STAGE1_ASTRA='0')

    def test_a_missing_or_broken_list_is_refused(self):
        self.edit('walk_reviewed.json', '"files"', '"file"')
        self.refused('cannot be checked')

    def test_a_worker_stops_at_the_start(self):
        r = run_python('import sys, walk_selection as w, worker\n'
                       'def no(solver): raise w.WalkSelectionError("not reviewed")\n'
                       'w.check_code = no\nsys.argv[0] = "worker.py"\nworker.main()',
                       '--results-file', os.path.join(self.tree, 'x.jsonl'), '--ckpt-dir', os.path.join(self.tree, 'c'),
                       PYTHONPATH=PIPE, PISOT_ASTRA_WALK='fast')
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn('ERROR: not reviewed', r.stderr)
        self.assertNotIn('pending_tasks', r.stdout)


SOURCE = {'verify.py': '3526faee1f1d', 'verify_fast.py': 'f3d723c90b1c'}


class Provenance(Base):
    """fast: every survivor's row says which walk ran, whatever settled it."""

    def test_inline_rows_carry_it_at_both_call_sites(self):
        self.select('fast')
        for rows in (q_search.filter_lines(*CELL, LINES)[0], self.run_case()):
            self.assertEqual(len(rows), 3)
            for row in rows:
                w = row['astra_walk']
                self.assertEqual(set(row), OLD_KEYS | {'astra_walk'})
                self.assertEqual((w['engine'], w['source'], w['fallbacks']), ('fast', SOURCE, 0))
                self.assertEqual(w['method'], row['lll_method'])
                self.assertEqual(w['caps'], {'walk': 2000, 'late': 0, 'lll': 1000000})
                self.assertEqual(w['calls'], 1)
                self.assertNotIn('errors', w)

    def test_recheck_evidence_carries_it_for_every_method(self):
        self.select('fast')
        cap5 = mock.patch.object(recertify, 'ASTRA_CAP_A', 5)
        for cell, q, nodes, late, ctx, method, calls in (
                (CELL, ROWS[0], 7, 0, contextlib.nullcontext(), 'astra_exact', 1),
                (('A', 12, 1, 2), Q_CAND, 1, 0, contextlib.nullcontext(), 'astra_candidates', 1),
                (('A', 12, 1, 2), Q_CAND, 1, 2000, cap5, 'astra_candidates', 2),
                (('A', 12, 1, 2), Q_CAND, 1, 0, cap5, 'lll', 1)):
            with self.subTest(method, calls=calls), ctx:
                r = recertify._work((*cell, q, nodes, 2, late))
                w = r['astra_walk']
                self.assertEqual((r['method'], w['method'], w['engine'], w['calls'], w['fallbacks'], w['source']),
                                 (method, method, 'fast', calls, 0, SOURCE))
                self.assertEqual((w['caps']['late'], w['caps']['lll']), (late, nodes))

    def test_a_fallback_is_counted_for_its_survivor_only(self):
        import verify_fast
        self.select_test()

        def give_up(*a):
            raise verify_fast._Fallback
        with mock.patch.object(verify_fast, '_walk', give_up):
            r = recertify._work((*CELL, ROWS[0], 7, 2, 0))
        self.assertEqual((r['status'], r['astra_walk']['fallbacks'], r['astra_walk']['calls']), ('EMPTY', 1, 1))
        self.assertEqual(recertify._work((*CELL, ROWS[1], 7, 2, 0))['astra_walk']['fallbacks'], 0)

    def test_exceptions_are_kept(self):
        import verify_fast
        self.select_test()

        def boom(*a, **kw):
            raise ArithmeticError('moment denominator')
        with mock.patch.object(verify_fast, '_walk', boom):
            row = q_search.filter_lines(*CELL, LINES[:1])[0][0]
        self.assertEqual((row['lll_status'], row['lll_method']), ('EMPTY', 'lll'))      # LLL searched the whole box
        self.assertEqual(row['astra_walk']['errors'], [{'cap': 2000, 'error': 'ArithmeticError: moment denominator'}])
        with mock.patch.object(verify_fast, '_walk', boom), \
                mock.patch.object(pisot_solver, '_lll_certify', boom):
            row = q_search.filter_lines(*CELL, LINES[:1])[0][0]
            r = recertify._work((*CELL, ROWS[0], 7, 2, 0))
        for x, status, error in ((row, row['lll_status'], row['astra_walk']['error']), (r, r['status'], r['error'])):
            self.assertEqual((status, x['astra_walk']['calls'], len(x['astra_walk']['errors'])), ('ERROR', 1, 1))
            self.assertIn('moment denominator', error)

    def test_it_survives_the_checkpoint_the_sidecar_and_the_ledger(self):
        import ledger_archive
        self.select('fast')
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        with mock.patch.object(q_search, 'CKPT_DIR', d), mock.patch.object(q_search, 'FILTER_SAVE_SEC', 0.0):
            path, ident = os.path.join(d, 'p.jsonl'), q_search._check_settings(2)
            rows = q_search.filter_lines_resumable(*CELL, LINES, path, ident)[0]
            again, _, done, start = q_search.filter_lines_resumable(*CELL, LINES, path, ident)
            self.assertEqual((again, done, start), (rows, True, 3))
            state = q_search.load_or_init_split(*CELL)
            q_search._append_survivors(state, rows)
            record = q_search.split_result(state)
        self.assertEqual(record['survivors'], rows)
        self.assertTrue(all(s['astra_walk']['engine'] == 'fast' for s in record['survivors']))
        from checks import check_survivors
        self.assertEqual(check_survivors.check_row(json.loads(json.dumps(record))), ([], 0, 0))
        p = os.path.join(d, 'B_9_d1_L3.json.gz')
        with open(p, 'wb') as f:
            f.write(ledger_archive.encode(record))
        self.assertEqual(ledger_archive.read_record(p)['survivors'], rows)

    def test_recheck_file_keeps_it(self):
        self.select('fast')
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        res = os.path.join(d, 'r.jsonl')
        with open(res, 'w') as f:
            f.write(json.dumps({'case': 'A', 't': 12, 'delta': 1, 'L': 2, 'survivors': [
                {'Q': Q_CAND, 'lll_status': 'BUDGET_EXCEEDED'}]}) + '\n')
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(recertify.main(['--results', res, '--procs', '1', '--budgets', '1', '--no-nice']), 0)
        with open(os.path.join(d, 'recert_results.jsonl')) as f:
            r = json.loads(f.read())
        self.assertEqual((r['status'], r['astra_walk']['engine'], r['astra_walk']['source']), ('EMPTY', 'fast', SOURCE))


# P_1's Q: trace -1, degree 16. The walk leaves one polynomial, and it IS Pisot (exactly one root outside).
Q_PISOT = [1, -9, 30, -46, 33, -10, 1]


class Unresolved(Base):
    """fast: when the walk finished but the direct test of what it left did not, nothing counts as EMPTY.

    No real survivor is known to do this, so the numerical test and LLL are replaced by injected answers."""
    LLL_EMPTY = {'status': 'EMPTY', 'method': 'lll', 'bb_nodes': 9, 'pisot_solutions': [], 'search_complete': True}

    def certify(self, engine='fast', numeric=(False, True, 1.5, 1.2), lll=None, **kw):
        """certify_Q_simplex on Q_PISOT with an injected root test and LLL answer: (result, provenance)."""
        def root_test(P):
            if isinstance(numeric, Exception):
                raise numeric
            return numeric
        record = {}
        kw = {'trace_k': 1, 'max_nodes': 9, **kw}
        with mock.patch.object(pisot_solver, '_mp_pisot', root_test), \
                mock.patch.object(pisot_solver, '_lll_certify', lambda *a, **k: dict(lll or self.LLL_EMPTY)):
            args = {} if engine == 'python' else {'walk_record': record}
            return pisot_solver.certify_Q_simplex('A', 1, Q_PISOT, walk_engine=engine, **args, **kw), record

    def assertHeld(self, res, record, was='EMPTY'):
        self.assertEqual((res['status'], res['method']), ('BUDGET_EXCEEDED', self.ws.UNRESOLVED))
        self.assertEqual((record['method'], record['withheld']['status']), (self.ws.UNRESOLVED, was))
        self.assertTrue(record['unresolved'])

    def test_the_two_names_agree(self):
        import certify_rows
        self.assertEqual({pisot_solver.ASTRA_UNRESOLVED, certify_rows.UNRESOLVED}, {self.ws.UNRESOLVED})

    def test_one_exact_root_outside_and_a_numerical_no_is_not_erased_by_lll(self):
        # Without a record too: the rule belongs to the engine, not to who asks for provenance.
        with mock.patch.object(pisot_solver, '_mp_pisot', lambda P: (False, True, 1.5, 1.2)), \
                mock.patch.object(pisot_solver, '_lll_certify', lambda *a, **k: dict(self.LLL_EMPTY)):
            r = pisot_solver.certify_Q_simplex('A', 1, Q_PISOT, trace_k=1, walk_engine='fast')
        self.assertEqual(r['status'], 'BUDGET_EXCEEDED')
        res, record = self.certify()
        self.assertHeld(res, record)
        u = record['unresolved'][0]
        self.assertEqual((u['roots_outside'], u['numeric_pisot'], u['numeric_clear'], len(u['P_desc'])), (1, False, True, 17))

    def test_the_reference_walk_is_unchanged(self):
        """The same path in python mode still ends as LLL's EMPTY: this change does not touch the default."""
        res, _ = self.certify('python')
        self.assertEqual({k: v for k, v in res.items() if k != 'elapsed'}, self.LLL_EMPTY)

    def test_every_way_the_direct_test_can_fail(self):
        self.assertHeld(*self.certify(numeric=(True, False, 1.5, 1.0)))         # a root too close to the circle
        res, record = self.certify(numeric=ValueError('no convergence'))
        self.assertHeld(res, record)
        self.assertIn('no convergence', record['unresolved'][0]['error'])
        with mock.patch.object(pisot_solver, 'roots_outside_unit_circle', lambda P: None):
            self.assertHeld(*self.certify(numeric=(False, False, 1.5, 1.0)))    # no exact count, unclear roots

        def broken(P):
            raise RuntimeError('broken count')
        with mock.patch.object(pisot_solver, 'roots_outside_unit_circle', broken):
            res, record = self.certify()
        self.assertHeld(res, record)
        self.assertIn('broken count', record['errors'][0]['error'])

    def test_the_late_walk_too(self):
        out = dict(self.LLL_EMPTY, status='BUDGET_EXCEEDED', search_complete=False)
        res, record = self.certify(lll=out, astra_cap=2, astra_late_cap=20000)
        self.assertHeld(res, record, was='BUDGET_EXCEEDED')
        self.assertEqual((record['calls'], record['unresolved'][0]['cap']), (2, 20000))

    def test_found_stands_and_a_settled_test_is_not_held(self):
        found = dict(self.LLL_EMPTY, status='FOUND', pisot_solutions=[{'P_desc': [1]}])
        res, record = self.certify(lll=found)
        self.assertEqual((res['status'], res['method']), ('FOUND', 'lll'))
        self.assertTrue(record['unresolved'])
        res, record = self.certify(numeric=(True, True, 2.01, 0.9))
        self.assertEqual((res['status'], res['method']), ('FOUND', 'astra_candidates'))
        self.assertNotIn('unresolved', record)

    def test_a_failed_walk_is_never_an_astra_exclusion(self):
        import verify_fast

        def boom(*a):
            raise AssertionError('half')
        with mock.patch.object(verify_fast, '_walk', boom):
            res, record = self.certify()
        self.assertEqual((res['status'], res['method'], record['method']), ('EMPTY', 'lll', 'lll'))
        self.assertEqual(record['errors'][0]['error'], 'AssertionError: half')

    def test_an_early_lll_answer_names_its_method(self):
        """LLL's early EMPTY has no method; the row and its provenance must not differ in it."""
        early = {k: v for k, v in self.LLL_EMPTY.items() if k != 'method'}
        record = {}
        self.assertEqual((pisot_solver._with_provenance(dict(early), record)['method'], record['method']), ('lll', 'lll'))
        self.assertEqual(pisot_solver._with_provenance(early, None), early)         # the reference walk: as before

    def row(self, **lll):
        """The inline ledger row of a survivor whose direct test is unresolved."""
        self.select('fast')
        rec = self.ws.new_record(self.ws.current())
        rec.update(method=None, calls=1, fallbacks=0, unresolved=[{'cap': 2000, 'roots_outside': 1}])
        row = {'Q': Q_CAND, 'lll_status': 'ERROR'}
        self.ws.store(row, rec, ValueError('LLL broke'))
        return {**row, **lll}

    def test_an_error_after_it_keeps_the_flag(self):
        row = self.row()
        self.assertEqual((row['lll_method'], row['astra_walk']['method']), (self.ws.UNRESOLVED,) * 2)

    def recheck(self, row, before=(), engine='python'):
        """recertify.main on a ledger with that row; Q_CAND's real recheck is EMPTY. Returns the new records."""
        self.select(engine)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        res, out = os.path.join(d, 'r.jsonl'), os.path.join(d, 'recert_results.jsonl')
        with open(res, 'w') as f:
            f.write(json.dumps({'case': 'A', 't': 12, 'delta': 1, 'L': 2, 'survivors': [row]}) + '\n')
        with open(out, 'w') as f:
            f.writelines(json.dumps(r) + '\n' for r in before)
        with contextlib.redirect_stdout(io.StringIO()):
            rc = recertify.main(['--results', res, '--procs', '1', '--budgets', '1', '--no-nice'])
        with open(out) as f:
            return rc, [json.loads(x) for x in f][len(before):], out

    def test_a_later_recheck_with_either_walk_does_not_clear_it(self):
        for engine in ('python', 'fast'):
            with self.subTest(engine):
                rc, (r,), out = self.recheck(self.row(), engine=engine)
                self.assertEqual((rc, r['status'], r['method']), (1, 'BUDGET_EXCEEDED', self.ws.UNRESOLVED))
                self.assertEqual(r['withheld'], {'status': 'EMPTY', 'method': 'astra_candidates'})
                import watch_status
                self.assertEqual(set(watch_status.recert_resolved([out]).values()), {'UNRESOLVED'})

    def test_a_flag_in_earlier_recheck_evidence_holds_too(self):
        key = recertify.surv_key('A', 12, 1, 2, Q_CAND)
        plain = {'Q': Q_CAND, 'lll_status': 'BUDGET_EXCEEDED', 'lll_method': 'lll'}
        flag = {'key': key, 'status': 'BUDGET_EXCEEDED', 'method': self.ws.UNRESOLVED, 'max_nodes': 0, 'solver': 2}
        empty = {'key': key, 'status': 'EMPTY', 'method': 'lll', 'max_nodes': 0, 'solver': 2}
        for before in ([flag], [flag, empty], [empty, flag]):
            rc, new, out = self.recheck(plain, before)
            self.assertEqual((rc, [r['status'] for r in new]), (1, ['BUDGET_EXCEEDED']))
        rc, new, _ = self.recheck(plain)
        self.assertEqual((rc, [r['status'] for r in new]), (0, ['EMPTY']))      # no flag: as always

    def test_recheck_readers(self):
        import certify_rows
        import watch_status
        cell = dict(case='A', t=12, delta=1, L=2, Q=Q_CAND, key=recertify.surv_key('A', 12, 1, 2, Q_CAND))
        flag = dict(cell, status='BUDGET_EXCEEDED', method=self.ws.UNRESOLVED)
        empty, found = dict(cell, status='EMPTY', method='lll'), dict(cell, status='FOUND', method='lll')
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        for n, (rows, want) in enumerate((([empty], 'EMPTY'), ([flag, empty], 'UNRESOLVED'), ([empty, flag], 'UNRESOLVED'),
                                          ([flag, found, empty], 'FOUND'), ([found, flag], 'FOUND'))):
            paths = [os.path.join(d, f'{n}-{i}.jsonl') for i in range(len(rows) + 1)]
            for p, some in zip(paths, [rows] + [[r] for r in rows]):
                with open(p, 'w') as f:
                    f.writelines(json.dumps(r) + '\n' for r in some)
            for files in (paths[:1], paths[1:]):        # in one file, or one file each
                self.assertEqual(watch_status.recert_resolved(files), {cell['key']: want}, rows)
            self.assertEqual(certify_rows.load_recert(rows), {cell['key']: want})

    def test_a_row_is_not_certified_over_it(self):
        import certify_rows
        import watch_status
        key = ('A', 12, 1, 2)

        def certify(statuses, recert=()):
            """Is t=12 certified when A12 d1 L2 is its only cell, with these copies of one survivor?"""
            rows = [{'case': 'A', 't': 12, 'delta': 1, 'L': 2, 'Q_count': 1, 'survivors': [dict(s, Q=Q_CAND)]}
                    for s in statuses]
            with mock.patch.object(watch_status, '_expected_keys', lambda t, capped: {key}):
                return bool(certify_rows.certify(rows, dict(recert), [12])[0])
        empty, budget = {'lll_status': 'EMPTY', 'lll_method': 'lll'}, {'lll_status': 'BUDGET_EXCEEDED', 'lll_method': 'lll'}
        flag = dict(budget, lll_method=self.ws.UNRESOLVED)
        k = certify_rows.surv_key(*key, Q_CAND)
        self.assertTrue(certify([empty]))
        self.assertTrue(certify([budget], {k: 'EMPTY'}))
        self.assertFalse(certify([flag]))
        self.assertFalse(certify([flag], {k: 'EMPTY'}))
        self.assertFalse(certify([flag, empty]))
        self.assertFalse(certify([empty], {k: 'UNRESOLVED'}))

    def test_no_certificate_is_made_from_it(self):
        import generate_certificates as gc
        item = {'case': 'A', 't': 6, 'delta': 1, 'L': 1, 'd': 16, 'Q': Q_PISOT, 'trace_k': 1, 'F0': 3.0, 'LB': 2.8}
        self.assertEqual(gc._certify_one_survivor(dict(item))['status'], 'FOUND')
        key = gc.recertify.surv_key('A', 6, 1, 1, Q_PISOT)
        for status in ('BUDGET_EXCEEDED', 'ERROR'):
            held = {'Q': Q_PISOT, 'lll_status': status, 'lll_method': 'astra_unresolved'}
            with self.assertRaisesRegex(RuntimeError, 'unresolved direct test'):
                gc.settle_from_evidence([dict(item)], {key: [('the ledger', held)]}, {('A', 6, 1, 1)})


class Fingerprint(Base):
    def test_python_is_the_old_formula_and_fast_adds_the_walk(self):
        """The dict and code id below are written out from q_search.py as it was before the setting (af383e7).
        So the FORMULA is the old one. The value is not: the code id covers the bytes of q_search.py and
        pisot_solver.py, so any edit to them starts saved checks again (next test)."""
        import hashlib
        h = hashlib.sha256()
        for name in ('enum_q', 'q_search.py', 'pisot_solver.py'):
            h.update(name.encode() + b'\0')
            try:
                with open(os.path.join(PIPE, name), 'rb') as f:
                    h.update(f.read())
            except OSError:
                h.update(b'missing')
        old = {'code': h.hexdigest()[:16], 'trace_k': 2, 'research': '', 'inline_lll': True, 'lll_nodes': 1000000}
        self.assertEqual(json.dumps(q_search._check_settings(2)), json.dumps(old))
        self.select('python')
        self.assertEqual(json.dumps(q_search._check_settings(2)), json.dumps(old))
        self.select('fast')
        new = q_search._check_settings(2)
        walk = new.pop('astra_walk')
        self.assertEqual(new, old)
        self.assertEqual((walk['engine'], walk['cap'], walk['verify.py'][:12], walk['verify_fast.py'][:12]),
                         ('fast', 2000, *SOURCE.values()))

    def test_progress_saved_by_other_code_is_started_again(self):
        """The header main's c2f0441 wrote for these settings: same formula, other code id. It is not resumed."""
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, 'p.jsonl')
        now = q_search._check_settings(2)
        main = {'code': '42c2211bc6bcee89', 'trace_k': 2, 'research': '', 'inline_lll': True, 'lll_nodes': 1000000}
        self.assertEqual((list(now), {**now, 'code': 0}), (list(main), {**main, 'code': 0}))
        q_search.filter_lines_resumable(*CELL, LINES, path, main)
        self.assertEqual(q_search.filter_lines_resumable(*CELL, LINES, path, main)[3], 3)
        self.assertEqual(q_search.filter_lines_resumable(*CELL, LINES, path, now)[3], 0)

    def test_progress_of_the_other_walk_is_not_resumed(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        path = os.path.join(d, 'p.jsonl')

        def resumed_from():
            return q_search.filter_lines_resumable(*CELL, LINES, path, q_search._check_settings(2))[3]
        self.assertEqual((resumed_from(), resumed_from()), (0, 3))
        self.select('fast')
        self.assertEqual((resumed_from(), resumed_from()), (0, 3))
        self.select('python')
        self.assertEqual(resumed_from(), 0)

    def test_run_cases_checkpoint_names_the_walk(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        saved = []

        def run():
            with mock.patch.object(q_search, '_get_Q_lines', lambda *a, **kw: (LINES, '', False)), \
                    mock.patch.object(q_search, 'CKPT_DIR', d), \
                    mock.patch.object(q_search, '_atomic_write', lambda p, text: saved.append((p, text))):
                return q_search.run_case(*CELL, batch=2)['resumed_from']
        self.assertEqual(run(), 0)
        python = json.loads(saved[-1][1])
        self.assertEqual(set(python), {'case', 't', 'delta', 'L', 'Q_count', 'next_index', 'survivors', 'stats',
                                       'enum_version', 'research', 'trace_k', 'mode'})
        self.select('fast')
        with open(saved[-1][0], 'w') as f:
            f.write(saved[-1][1])
        self.assertEqual(run(), 0)              # not continued: it was made with the other walk
        self.assertEqual(json.loads(saved[-1][1])['walk']['astra_walk']['engine'], 'fast')
        with open(saved[-1][0], 'w') as f:
            f.write(saved[-1][1])
        self.assertEqual(run(), 2)


class DefaultUnchanged(Base):
    """python, chosen or by default: the rows have the keys they always had."""

    def test_the_solver_leaves_the_record_alone(self):
        record = {}
        pisot_solver.certify_Q_simplex('A', 1, Q_CAND, walk_engine='python', walk_record=record)
        self.assertEqual(record, {})

    def rows(self):
        self.forget()
        inline = q_search.filter_lines(*CELL, LINES)[0] + self.run_case()
        return inline, recertify._work(('A', 12, 1, 2, Q_CAND, 1, 2, 200))

    def test_rows_have_no_new_fields(self):
        a = self.rows()
        self.select('python')
        b = self.rows()
        for inline, again in (a, b):
            for row in inline:
                self.assertEqual(set(row), OLD_KEYS)
            self.assertEqual(set(again), {'status', 'method', 'astra_prefixes', 'lll_nodes_spent', 'bb_nodes', 'lll_box',
                                          'leaves_checked', 'search_complete', 'pisot_solutions', 'elapsed'})
        for x in (*a[0], a[1], *b[0], b[1]):
            x.pop('lll_sec', None), x.pop('elapsed', None)
        self.assertEqual(a, b)

    def test_nothing_is_printed_and_no_fast_module_is_loaded(self):
        r = run_python('import sys, walk_selection as w, q_search; w.start(); '
                       'print("verify_fast" in sys.modules, "pisot_solver" in sys.modules)', PYTHONPATH=PIPE)
        self.assertEqual(r.stdout.strip(), 'False False', r.stderr)


class TestWalkAndProofWalk(Base):
    """main's test-only PISOT_WALK_ENGINE and PISOT_ASTRA_WALK are one Selection (walk_selection.selection)."""

    def test_each_alone_and_neither(self):
        self.assertEqual(self.ws.selection(), ('python', 'proof', ''))
        self.select('fast')
        self.assertEqual(self.ws.selection(), ('fast', 'proof', ''))
        self.select('')
        self.select_test()
        self.assertEqual(self.ws.selection(), ('fast', 'test', 'r1'))

    def test_both_at_once_stops(self):
        self.select('fast')
        self.select_test()
        with self.assertRaises(self.ws.WalkSelectionError):
            q_search.filter_lines(*CELL, LINES[:1])

    def test_test_setting_keeps_main_fingerprint_key_and_adds_no_proof_entry(self):
        self.select_test()
        fp = q_search._check_settings(2)
        self.assertEqual(fp['walk_engine'], 'fast')
        self.assertNotIn('astra_walk', fp)

    def test_a_test_rows_record_says_so_and_no_proof_reader_takes_it(self):
        import evidence
        self.select_test()
        for row in (q_search.filter_lines(*CELL, LINES[:1])[0][0], self.run_case()[0]):
            w = row['astra_walk']
            self.assertEqual((w['scope'], w['engine'], w['source'], row['lll_status']), ('test', 'fast', SOURCE, 'EMPTY'))
            self.assertEqual(evidence.proof_decision(row), 'UNRESOLVED')

    def test_the_hold_applies_in_a_test_run_and_the_row_explains_it(self):
        """main's test path said EMPTY here. A comparison with an older run can differ in this one way."""
        self.select_test()
        no = mock.patch.object(pisot_solver, 'decide_astra_candidates', lambda c, d, undecided=None: (
            undecided.append({'roots_outside': 1}), (None, []))[1])
        lll = mock.patch.object(pisot_solver, '_lll_certify', lambda *a, **k: dict(Unresolved.LLL_EMPTY))
        with no, lll:
            r = recertify._work(('A', 12, 1, 2, Q_CAND, 7, 2, 0))
        self.assertEqual((r['status'], r['method'], r['astra_walk']['scope']),
                         ('BUDGET_EXCEEDED', self.ws.UNRESOLVED, 'test'))
        self.assertEqual(r['astra_walk']['withheld'], {'status': 'EMPTY', 'method': 'lll'})


if __name__ == '__main__':
    unittest.main()
