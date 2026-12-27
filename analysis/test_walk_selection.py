"""The proof path's choice of Astra walk (PISOT_ASTRA_WALK, muse-resume/pipeline/walk_selection.py):

    python3 -m unittest discover -s analysis -p test_walk_selection.py

The default, python, must behave exactly as before the setting existed: same results, same rows, same
fingerprint. The conditions for fast are in docs/ASTRA_WALK_FAST.md. Needs sympy and mpmath, like the solver.
"""
import contextlib
import io
import json
import os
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
        self.ws._engine = None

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


class DefaultUnchanged(Base):
    """python, chosen or by default: the rows have the keys they always had."""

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
