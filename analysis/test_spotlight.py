"""SPOTLIGHT (docs/SPOTLIGHT.md): the beam is where it should be, and it is off by default.

  python3 -m unittest analysis.test_spotlight -v        (also part of `make test`)

What is pinned here:

* **Off by default.** Without the switches the searcher prints the same lines and the
  same summary as before, and the filter keeps the same survivors and stats.
* **Kept out of the proof.** The three settings are research switches: the worker
  refuses proof work while one is set, and a proof job cannot carry one.
* **The node budget.** It is read and counted as documented, and refused on a shared run.
* **The beam only narrows.** A larger margin gives a subset of the lines and no more
  nodes; a Q with more room than the margin is never lost.
* **The known Pisot polynomials are inside.** P_1, the degree-17 trace -1 unit and
  P_2 each come out of the searcher at the margin of their rung, and the exact
  L = 1 beam returns P_1 and P_2 and nothing else.

The searcher tests build enum_q with gcc and run a few small cells for a few seconds.
They are skipped where gcc or the maths packages are missing.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
for p in (PIPE, HERE, os.path.join(REPO, 'cluster')):
    if p not in sys.path:
        sys.path.insert(0, p)

import spotlight as sp  # noqa: E402

try:
    import q_search as qs
except ImportError:                      # no sympy / mpmath here
    qs = None

Q_P1 = [1, -9, 30, -46, 33, -10, 1]
Q_P17 = [2, -23, 102, -222, 250, -141, 36, -3]
Q_P2 = [1, -29, 382, -3026, 16087, -60660, 167201, -342208, 523099, -595993, 501452,
        -306307, 132306, -38868, 7331, -813, 46, -1]
# A recorded near-miss (ledger, case A, t = 11, delta 1, L = 2): F0 = 1.5, LB = 1.458.
Q_NEAR = [2, -35, 261, -1086, 2774, -4511, 4691, -3058, 1195, -259, 27, -1]


class Cyclotomic(unittest.TestCase):
    def test_y_polynomials(self):
        self.assertEqual(sp.h_poly(3), [1, -1])
        self.assertEqual(sp.h_poly(4), [1, -2])
        self.assertEqual(sp.h_poly(6), [1, -3])
        self.assertEqual(sp.h_poly(5), [1, -3, 1])
        self.assertEqual(sp.h_poly(7), [1, -5, 6, -1])
        self.assertEqual(sp.q_of((3, 5, 7)), Q_P1)
        self.assertEqual(sp.q_of((3, 5, 7, 11, 13)), Q_P2)

    def test_root_sum_is_phi_plus_mu(self):
        for m in range(3, 80):
            h = sp.h_poly(m)
            self.assertEqual(len(h) - 1, sp.totient(m) // 2)
            self.assertEqual(-h[1], sp.totient(m) + sp.mobius(m), m)

    def test_sets_are_all_and_distinct(self):
        # Small t by hand: degree 1 is h_3, h_4, h_6; degree 2 adds h_5, h_8, h_10, h_12.
        self.assertEqual(sorted(sp.cyclotomic_sets(1)), [(3,), (4,), (6,)])
        self.assertEqual(len(sp.cyclotomic_sets(2)), 3 + 4)
        sets = sp.cyclotomic_sets(6)
        self.assertEqual(len(sets), len(set(sets)))
        self.assertTrue(all(sum(sp.totient(m) // 2 for m in S) == 6 for S in sets))
        self.assertIn((3, 5, 7), sets)

    def test_mass_formula(self):
        # P_2: F0 = 5; P_1: F0 = 3; the degree-17 unit: F0 = 3/2.
        self.assertEqual(sp.mass_f0('A', 17, 1, 1, 29, 2), 5)
        self.assertEqual(sp.mass_f0('A', 6, 1, 1, 9, 1), 3)
        self.assertEqual(sp.mass_f0('B', 7, 1, 2, 23, 1), Fraction(3, 2))


class Budget(unittest.TestCase):
    def test_the_beam_is_a_millionth_of_t17(self):
        self.assertLessEqual(sp.budget_nodes() / sp.T17_NODES, 1e-6)

    def test_rungs_go_from_bright_to_wide(self):
        margins = [float(r[1]) for r in sp.LADDER]
        self.assertEqual(margins, sorted(margins, reverse=True))
        lmax = [r[2] for r in sp.LADDER]
        self.assertEqual(lmax, sorted(lmax))
        import jobs as J
        names = {'ENUM_Q_SPOT_MARGIN', 'ENUM_Q_SPOT_LMAX', 'ENUM_Q_SPOT_NODES'}
        for rung in sp.LADDER:               # every rung is a job the job list accepts
            cmd = sp.rung_job(rung)
            self.assertIn(' --alone ', cmd)
            env = dict(re.findall(r'--enum-q (ENUM_Q_[A-Z_]+)=(\S+)', cmd))
            self.assertEqual(set(env), names)
            J.check({'id': f'spot-t17-{rung[0]}', 't_min': 17, 't_max': 17, 'shared': False,
                     'sub_timeout': sp.PIECE_SEC, 'enum_q': env})
            test = dict(re.findall(r'--set (ENUM_Q_[A-Z_]+)=(\S+)', sp.rung_test(rung)))
            self.assertEqual(test, env)

    def test_a_rung_gets_what_is_left_less_the_reserve(self):
        full = sp.rung_nodes()
        self.assertLessEqual(full, 0.9 * sp.budget_nodes())
        self.assertEqual(sp.rung_nodes(used=10**9), full - 10**9)
        self.assertEqual(sp.rung_nodes(used=10**12), 0)
        self.assertEqual(sp.rung_settings(sp.LADDER[0], used=10**9)['ENUM_Q_SPOT_NODES'], str(full - 10**9))

    def test_report_counts_a_stopped_run_by_the_workers_own_count(self):
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, 'ckpt'))
            with open(os.path.join(d, 'results.jsonl'), 'w') as f:
                f.write(json.dumps({'case': 'B', 't': 17, 'delta': 1, 'L': 2, 'stderr': 'x nodes_total=700 y',
                                    'survivors': [{'Q': [2, -1], 'lll_status': 'EMPTY'}]}) + '\n')
            with open(os.path.join(d, 'ckpt', 'spot_nodes.json'), 'w') as f:
                json.dump({'nodes': 1000, 'budget': 900, 'stopped': True}, f)
            row, = sp.read_results([d])
            self.assertEqual((row['cells'], row['nodes'], row['stopped'], row['answers']),
                             (1, 1000, True, {'EMPTY': 1}))
            row, = sp.read_results([os.path.join(d, 'results.jsonl')])
            self.assertEqual((row['nodes'], row['stopped']), (700, False))


@unittest.skipUnless(qs, 'needs sympy and mpmath')
class Calibration(unittest.TestCase):
    def test_known_units_have_the_margins_the_rungs_assume(self):
        got = {name.split()[0]: v[-1] for name, v in sp.known_margins().items()}
        self.assertAlmostEqual(got['P_1'], 0.1714, places=3)
        self.assertAlmostEqual(got['P_2'], 0.3440, places=3)
        self.assertAlmostEqual(got['P17'], 0.4087, places=3)
        rung = {r[0]: float(r[1]) for r in sp.LADDER}
        self.assertLess(rung['r1'], got['P17'])
        self.assertLess(rung['r2'], got['P_2'])
        self.assertLess(rung['r4'], got['P_1'])

    def test_exact_beam_returns_p1_and_nothing_else(self):
        surv, counts = sp.cyclotomic_beam(6, trace_k=1)
        self.assertEqual([(s['case'], s['delta'], s['Q']) for s in surv], [('A', 1, Q_P1)])
        self.assertEqual(counts['sets'], 127)

    @unittest.skipUnless(os.environ.get('SPOTLIGHT_SLOW'), 'about 20 s; set SPOTLIGHT_SLOW=1')
    def test_exact_beam_returns_p2_and_nothing_else(self):
        surv, counts = sp.cyclotomic_beam(17, trace_k=2)
        self.assertEqual([(s['case'], s['delta'], s['Q']) for s in surv], [('A', 1, Q_P2)])
        self.assertEqual(counts['sets'], 21427)


@unittest.skipUnless(qs, 'needs sympy and mpmath')
class KeptOutOfTheProof(unittest.TestCase):
    def test_all_three_are_research_switches(self):
        for name in ('ENUM_Q_SPOT_MARGIN', 'ENUM_Q_SPOT_LMAX', 'ENUM_Q_SPOT_NODES'):
            self.assertIn(name, qs.RESEARCH_ENV)
        self.assertEqual(qs.research_settings({'ENUM_Q_SPOT_MARGIN': '0.34', 'ENUM_Q_SPOT_LMAX': '3'}),
                         'ENUM_Q_SPOT_MARGIN=0.34,ENUM_Q_SPOT_LMAX=3')
        self.assertEqual(qs.research_settings({}), '')

    def test_worker_refuses_proof_work(self):
        try:
            import worker
        except ImportError as exc:
            self.skipTest(f'worker not importable here ({exc})')
        for env in ({'ENUM_Q_SPOT_MARGIN': '0.34'}, {'ENUM_Q_SPOT_LMAX': '3'}, {'ENUM_Q_SPOT_NODES': '5'}):
            self.assertIn('test runs only', worker.check_research_env('', env))
            self.assertIsNone(worker.check_research_env('spot-t17-r2', env))
        self.assertIsNone(worker.check_research_env('', {}))

    def test_a_proof_job_cannot_carry_them(self):
        import jobs as J
        base = {'id': 'x', 't_min': 17, 't_max': 17}
        J.check(dict(base, enum_q={'ENUM_Q_SPOT_MARGIN': '0.34'}))
        with self.assertRaises(J.BadJob):
            J.check(dict(base, proof=True, queue='s3://bucket/queue/t17',
                         enum_q={'ENUM_Q_SPOT_MARGIN': '0.34'}))

    def test_node_budget(self):
        try:
            import worker
        except ImportError as exc:
            self.skipTest(f'worker not importable here ({exc})')
        self.assertEqual(worker.spot_node_budget(None, {}), (0, None))
        self.assertEqual(worker.spot_node_budget(None, {'ENUM_Q_SPOT_NODES': '0'}), (0, None))
        self.assertEqual(worker.spot_node_budget(None, {'ENUM_Q_SPOT_NODES': ' 3150000000 '}), (3150000000, None))
        for bad in ('-5', '1e9', '3.5', 'many'):
            budget, refusal = worker.spot_node_budget(None, {'ENUM_Q_SPOT_NODES': bad})
            self.assertEqual(budget, 0)
            self.assertIn('whole number', refusal)
        # Nodes are counted on one machine, so a run shared through a queue is refused.
        budget, refusal = worker.spot_node_budget('s3://bucket/queue/test-runs/x', {'ENUM_Q_SPOT_NODES': '5'})
        self.assertEqual(budget, 0)
        self.assertIn('one node', refusal)
        self.assertEqual(worker.spot_node_budget('s3://bucket/queue/test-runs/x', {}), (0, None))

    def test_node_count_survives_a_restart(self):
        try:
            import worker
        except ImportError as exc:
            self.skipTest(f'worker not importable here ({exc})')
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(worker.spot_nodes_read(d), 0)
            worker.spot_nodes_write(d, 1234, 5000)
            self.assertEqual(worker.spot_nodes_read(d), 1234)
            with open(os.path.join(d, worker.SPOT_NODES_FILE)) as f:
                self.assertEqual(json.load(f), {'nodes': 1234, 'budget': 5000, 'stopped': False})
            worker.spot_nodes_write(d, 6000, 5000, stopped=True)
            with open(os.path.join(d, worker.SPOT_NODES_FILE)) as f:
                self.assertTrue(json.load(f)['stopped'])
            with open(os.path.join(d, worker.SPOT_NODES_FILE), 'w') as f:
                f.write('not json')
            self.assertEqual(worker.spot_nodes_read(d), 0)

    def test_margin_setting_is_checked(self):
        self.assertEqual(qs.spot_margin({}), 0.0)
        self.assertEqual(qs.spot_margin({'ENUM_Q_SPOT_MARGIN': ' 0.25 '}), 0.25)
        for bad in ('-1', 'nan', 'inf', 'abc'):
            with self.assertRaises(ValueError):
                qs.spot_margin({'ENUM_Q_SPOT_MARGIN': bad})


@unittest.skipUnless(qs, 'needs sympy and mpmath')
class FilterMargin(unittest.TestCase):
    """filter_lines keeps a candidate only if F0 - LB is at least the margin."""

    def setUp(self):
        self.old = {k: os.environ.get(k) for k in ('ENUM_Q_SPOT_MARGIN', 'STAGE2_INLINE_LLL')}
        os.environ['STAGE2_INLINE_LLL'] = '0'       # the filter only; no final check here

    def tearDown(self):
        for k, v in self.old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def run_filter(self, margin):
        os.environ.pop('ENUM_Q_SPOT_MARGIN', None)
        if margin is not None:
            os.environ['ENUM_Q_SPOT_MARGIN'] = margin
        return qs.filter_lines('A', 11, 1, 2, [' '.join(map(str, Q_NEAR))])

    def test_off_changes_nothing(self):
        surv, stats = self.run_filter(None)
        self.assertEqual(len(surv), 1)
        self.assertEqual(stats, {'prefilter_rejected': 0, 'mod2_rejected': 0, 'exact_checked': 1})
        self.assertAlmostEqual(surv[0]['F0'] - surv[0]['LB'], 0.0420, places=3)

    def test_margin_drops_a_near_miss_with_less_room(self):
        surv, stats = self.run_filter('0.10')
        self.assertEqual((len(surv), stats['spot_rejected']), (0, 1))
        surv, stats = self.run_filter('0.04')
        self.assertEqual((len(surv), stats['spot_rejected']), (1, 0))


def _gcc():
    return shutil.which('gcc') or shutil.which('cc')


@unittest.skipUnless(_gcc(), 'needs gcc')
class Searcher(unittest.TestCase):
    """The two switches in enum_q.c, on small cells (a few seconds in all)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='spotlight-test-')
        cls.exe = os.path.join(cls.tmp, 'enum_q')
        subprocess.run([_gcc(), '-O2', '-o', cls.exe, os.path.join(PIPE, 'enum_q.c'), '-lm'], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_cell(self, case, t, delta, L, trace_k=2, pin=None, check=True, mode=None, **switches):
        """(Q lines as a set, nodes, summary line). pin = a Q whose first coefficients
        fix E_1.. as prefix ranges, so only its own corner of a large cell is searched."""
        ceil = sp.ceiling(case, t, delta, L, trace_k)
        args = [self.exe, str(t), str(L), str(ceil.numerator), str(ceil.denominator)]
        for c in (pin or []):
            args += [str(abs(c)), str(abs(c))]
        env = {k: v for k, v in os.environ.items() if not k.startswith('ENUM_Q_')}
        env.update(ENUM_Q_MODE=mode or f'{case}{delta}', ENUM_Q_TRACE=str(trace_k))
        env.update({f'ENUM_Q_{k.upper()}': str(v) for k, v in switches.items()})
        p = subprocess.run(args, env=env, capture_output=True, text=True, timeout=300)
        if check:
            self.assertEqual(p.returncode, 0, p.stderr)
        lines = [ln for ln in p.stdout.splitlines() if ln.strip()]
        self.assertEqual(len(lines), len(set(lines)))
        m = re.search(r'nodes_total=(\d+)', p.stderr)
        return set(lines), (int(m.group(1)) if m else None), p

    @staticmethod
    def line(Q):
        return ' '.join(map(str, Q))

    def test_off_is_the_same_searcher(self):
        base, nodes, p0 = self.run_cell('B', 8, 1, 3)
        self.assertNotIn('spot_', p0.stderr)
        for off in ({'spot_margin': ''}, {'spot_margin': '0'}, {'spot_lmax': '0'},
                    {'spot_margin': '0.0', 'spot_lmax': ''}):
            lines, n, p = self.run_cell('B', 8, 1, 3, **off)
            self.assertEqual((lines, n), (base, nodes), off)
            strip = lambda s: re.sub(r'elapsed=\d+', '', s)            # noqa: E731
            self.assertEqual(strip(p.stderr), strip(p0.stderr), off)

    def test_larger_margin_is_a_subset_with_no_more_nodes(self):
        for case, t, delta, L in (('B', 9, 1, 3), ('A', 9, 0, 2), ('B', 8, 0, 4), ('A', 8, 1, 3)):
            prev_lines, prev_nodes = None, None
            for margin in ('0', '0.10', '0.17', '0.25', '0.34', '0.40'):
                lines, nodes, p = self.run_cell(case, t, delta, L, spot_margin=margin)
                if prev_lines is not None:
                    self.assertLessEqual(lines, prev_lines, (case, t, delta, L, margin))
                    self.assertLessEqual(nodes, prev_nodes, (case, t, delta, L, margin))
                    self.assertIn(f'spot_margin={float(margin):g}', p.stderr)
                prev_lines, prev_nodes = lines, nodes

    @unittest.skipUnless(qs, 'needs sympy and mpmath')
    def test_nothing_with_room_is_lost(self):
        """Every line of the plain run whose whole-polynomial bound leaves at least
        the margin is still there with the margin on."""
        margin = 0.10
        for case, t, delta, L in (('B', 9, 1, 3), ('A', 9, 0, 2), ('B', 8, 0, 4)):
            d = qs.degree_d(case, t, delta)
            base, _, _ = self.run_cell(case, t, delta, L)
            kept, _, _ = self.run_cell(case, t, delta, L, spot_margin=margin)
            for ln in base:
                Q = [int(x) for x in ln.split()]
                w = qs.whole_lb(Q, case, delta, L, d)
                if w is not None and float(w[0]) - w[1] >= margin + 1e-6:
                    self.assertIn(ln, kept, (case, t, delta, L, Q))

    def test_known_units_come_out_at_their_rung(self):
        # P_1: trace -1, case A, delta 1, t = 6, L = 1, margin 0.171 -> rung r4.
        lines, _, _ = self.run_cell('A', 6, 1, 1, trace_k=1, spot_margin='0.17')
        self.assertIn(self.line(Q_P1), lines)
        # The degree-17 unit: trace -1, case B, delta 1, t = 7, L = 2, margin 0.409 -> rung r1.
        lines, _, _ = self.run_cell('B', 7, 1, 2, trace_k=1, spot_margin='0.40', spot_lmax=2)
        self.assertIn(self.line(Q_P17), lines)
        # P_2: trace -2, case A, delta 1, t = 17, L = 1, margin 0.344 -> rung r2. Its
        # first 11 coefficients are pinned, so only its corner of the cell is searched.
        lines, nodes, _ = self.run_cell('A', 17, 1, 1, pin=Q_P2[1:12], spot_margin='0.34')
        self.assertIn(self.line(Q_P2), lines)
        self.assertGreater(nodes, 0)

    def test_l_lens(self):
        base, nodes, _ = self.run_cell('B', 8, 1, 4)
        self.assertGreater(nodes, 0)
        lines, n, p = self.run_cell('B', 8, 1, 4, spot_lmax=3)
        self.assertEqual((lines, n), (set(), 0))
        self.assertIn('spot_dark=1', p.stderr)
        lines, n, p = self.run_cell('B', 8, 1, 4, spot_lmax=4)
        self.assertEqual((lines, n), (base, nodes))
        self.assertIn('spot_dark=0', p.stderr)

    def test_bad_settings_are_refused(self):
        for bad in ({'spot_margin': '-0.1'}, {'spot_margin': 'nan'}, {'spot_lmax': '-2'}):
            _, _, p = self.run_cell('B', 6, 1, 3, check=False, **bad)
            self.assertEqual(p.returncode, 2, bad)
        _, _, p = self.run_cell('B', 6, 1, 3, check=False, mode='RAW', spot_margin='0.2')
        self.assertEqual(p.returncode, 2)
        self.assertIn('RAW', p.stderr)


if __name__ == '__main__':
    unittest.main()
