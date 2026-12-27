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
    """A fresh process, as a worker starts, with PISOT_ASTRA_WALK only if given."""
    full = {k: v for k, v in os.environ.items() if k != 'PISOT_ASTRA_WALK'}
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
        self.ws._engine = self.ws._identity = None

    def select(self, engine):
        self.forget()
        p = mock.patch.dict(os.environ, {'PISOT_ASTRA_WALK': engine})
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
        for n in ('pisot_solver.py', 'q_search.py', 'recertify.py', 'walk_selection.py'):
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
        self.select('fast')

        def give_up(*a):
            raise verify_fast._Fallback
        self.ws.current()                       # checked before the walk is made to fall back
        with mock.patch.object(verify_fast, '_walk', give_up):
            r = recertify._work((*CELL, ROWS[0], 7, 2, 0))
        self.assertEqual((r['status'], r['astra_walk']['fallbacks'], r['astra_walk']['calls']), ('EMPTY', 1, 1))
        self.assertEqual(recertify._work((*CELL, ROWS[1], 7, 2, 0))['astra_walk']['fallbacks'], 0)

    def test_exceptions_are_kept(self):
        import verify_fast
        self.select('fast')
        self.ws.current()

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


class Fingerprint(Base):
    def test_python_is_the_old_formula_and_fast_adds_the_walk(self):
        """The dict and code id below are written out from q_search.py as it was before the setting (af383e7)."""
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
        self.assertEqual(set(python), {'case', 't', 'delta', 'L', 'Q_count', 'next_index', 'survivors', 'stats'})
        self.select('fast')
        with open(saved[-1][0], 'w') as f:
            f.write(saved[-1][1])
        self.assertEqual(run(), 0)              # not continued: it was made with the other walk
        self.assertEqual(json.loads(saved[-1][1])['walk']['engine'], 'fast')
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


if __name__ == '__main__':
    unittest.main()
