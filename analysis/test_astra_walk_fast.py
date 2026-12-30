"""verify_fast.check must give exactly verify.check's results: python3 -m unittest discover -s analysis -p test_astra_walk_fast.py

The fast walk (analysis/astra/verify_fast.py, PISOT_TEST_WALK=fast) is compared with the reference
(analysis/astra/verify.py) on every row of q.json, on hard survivors with small caps, at full depth on
cases that end with candidates, at and around the max_prefixes cap, and on inputs where both raise.
Its two rewritten parts are checked on their own: the integer range of c against Fraction ceil and floor,
and the incremental determinant against verify.det on random matrices (zero pivots included).
The pipeline parts that need sympy and mpmath are skipped with a message when those are missing.
"""
import json
import os
import random
import signal
import sys
import unittest
from fractions import Fraction as F
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
ASTRA = os.path.join(HERE, 'astra')
PIPELINE = os.path.join(REPO, 'muse-resume', 'pipeline')
for p in (ASTRA, PIPELINE, REPO):
    if p not in sys.path:
        sys.path.insert(0, p)
import verify                    # noqa: E402
import verify_fast as vf         # noqa: E402
import check_run                 # noqa: E402

ROWS = json.load(open(os.path.join(ASTRA, 'q.json')))
HARD = os.path.join('analysis', 'survivor_budgets', 'recert_results_2026-12-22.jsonl')
EASY = os.path.join('analysis', 'survivor_budgets', 'easy_sample_2026-12-26.jsonl')
# Survivors the walk settles at full depth, most with one candidate left (walk-prof-hard-1).
FULL_DEPTH = [
    ('A', 1, [3, -57, 468, -2181, 6376, -12210, 15548, -13117, 7188, -2462, 493, -51, 2]),
    ('A', 1, [2, -35, 261, -1086, 2774, -4511, 4691, -3058, 1195, -259, 27, -1]),
    ('B', 1, [2, -36, 275, -1165, 3005, -4885, 5021, -3202, 1219, -259, 27, -1]),
    ('A', 1, [3, -58, 485, -2303, 6857, -13346, 17192, -14550, 7900, -2643, 511, -51, 2]),
    ('A', 1, [4, -81, 713, -3590, 11453, -24241, 34675, -33559, 21711, -9165, 2428, -379, 31, -1]),
    ('A', 1, [5, -100, 874, -4395, 14094, -30205, 44118, -44037, 29734, -13277, 3771, -638, 57, -2]),
    ('A', 1, [2, -39, 328, -1561, 4640, -8982, 11477, -9629, 5188, -1719, 324, -30, 1]),   # two candidates
]


def outcome(fn, case, delta, q, **kw):
    """('ok', return value, info) or ('raise', exception type, message): what a caller can see."""
    info = {}
    try:
        return ('ok', fn(case, delta, list(q), info=info, **kw), info)
    except Exception as e:
        return ('raise', type(e).__name__, str(e))


class Compare(unittest.TestCase):
    def same(self, case, delta, q, **kw):
        ref = outcome(verify.check, case, delta, q, **kw)
        new = outcome(vf.check, case, delta, q, **kw)
        self.assertEqual(new, ref, f'{case} {delta} {q} {kw}')
        return ref


class TestQRows(Compare):
    def test_every_q_json_row_with_a_small_cap_and_no_fallback(self):
        before = vf.stats()['fallbacks']
        for case, delta, q in ROWS:
            self.same(case, delta, q, max_prefixes=60)
        self.assertEqual(vf.stats()['fallbacks'], before, 'the integer walk fell back to verify.check')

    def test_q_json_rows_with_other_trace(self):
        for case, delta, q in ROWS[::25]:
            for k in (1, 3):
                self.same(case, delta, q, k=k, max_prefixes=40)

    def test_the_longest_q_json_rows_at_full_depth(self):
        for i in (30, 130, 131, 249):
            r = self.same(*ROWS[i])
            self.assertEqual(r[0], 'ok')
            self.assertTrue(r[2].get('complete'))


class TestHard(Compare):
    def test_one_hard_survivor_per_cell_with_a_small_cap(self):
        items = check_run.load_survivors(os.path.join(REPO, HARD), per_cell=1)
        self.assertGreaterEqual(len(items), 10)
        for it in items:
            self.same(it['case'], it['delta'], it['Q'], max_prefixes=120)

    def test_full_depth_cases_that_end_with_candidates(self):
        with_cands = 0
        for case, delta, q in FULL_DEPTH:
            r = self.same(case, delta, q, max_prefixes=20000)
            self.assertEqual(r[0], 'ok')
            self.assertTrue(r[2].get('complete'))
            with_cands += bool(r[2]['candidates'])
        self.assertGreaterEqual(with_cands, 4)
        self.assertGreaterEqual(len(r[2]['candidates']), 2)    # the last one: their order is compared too

    def test_the_cap_cuts_at_the_same_prefix(self):
        case, delta, q = FULL_DEPTH[0]
        full = verify.check(case, delta, q)[1]
        for cap in sorted({0, 1, 2, 3, full - 2, full - 1, full, full + 1, full + 50} | set(range(4, full, 3))):
            if cap >= 0:
                self.same(case, delta, q, max_prefixes=cap)
        case, delta, q = ROWS[131]
        full = verify.check(case, delta, q)[1]
        for cap in (0, 1, full - 1, full, full + 1):
            self.same(case, delta, q, max_prefixes=cap)

    def test_control_is_followed_the_same_way(self):
        for case, delta, q in FULL_DEPTH[:4]:
            info = {}
            verify.check(case, delta, q, info=info)
            for P in info['candidates']:
                self.same(case, delta, q, control=P)
                wrong = P[:]
                wrong[len(wrong) // 3] += 1
                self.same(case, delta, q, control=wrong)


def planted(limit, seed=1):
    """Up to `limit` (case, delta, Q, k, P) from real Pisot polynomials P, as planted_check.py makes them.
    Followed with control=P, the walk goes along P's own path to full depth, through the last levels too."""
    import types
    import planted_check as pc
    a = types.SimpleNamespace(coef=1, random=6000, seed=seed, family_n=24)
    out = []
    for src, P in pc.sources(a):
        if pc.is_pisot(P):
            st = pc.setup(P)
            if not isinstance(st, str) and st[2][0] > 0:
                out.append((*st, P))
                if len(out) >= limit:
                    break
    return out


class TestPlanted(Compare):
    @classmethod
    def setUpClass(cls):
        cls.items = planted(400)

    def test_along_each_planted_polynomials_own_path(self):
        cases = set()
        for case, delta, Q, k, P in self.items:
            r = self.same(case, delta, Q, k=k, control=P)
            cases.add((case, r[0]))
        self.assertIn(('B', 'ok'), cases)
        self.assertIn(('A', 'ok'), cases)

    def test_full_walks_of_small_planted_polynomials(self):
        many = 0
        for case, delta, Q, k, P in self.items:
            if len(P) <= 11:
                r = self.same(case, delta, Q, k=k, max_prefixes=300)
                many += r[0] == 'ok' and len(r[2].get('candidates', ())) >= 2
        self.assertGreater(many, 5)


class TestZeroDeterminant(unittest.TestCase):
    """verify.check keeps a prefix only when det > 0: a zero determinant must drop it, as a negative one does.
    No real input gives exactly zero, so it is put in: the K-th determinant is replaced by 0, then by -1."""

    def run_with(self, K, value, case, delta, q):
        real, calls = vf._extend, [0]

        def fake(H, Y, G):
            h = real(H, Y, G)
            calls[0] += 1
            if len(Y) > 1 and calls[0] == K:
                h = h[:-1] + [value]
            return h
        with mock.patch.object(vf, '_extend', fake):
            return outcome(vf.check, case, delta, q, max_prefixes=200)

    def test_zero_is_dropped_like_a_negative(self):
        changed = 0
        for case, delta, q in (FULL_DEPTH[0], tuple(ROWS[131])):
            base = outcome(vf.check, case, delta, q, max_prefixes=200)
            for K in range(2, 30, 3):
                neg = self.run_with(K, -1, case, delta, q)
                self.assertEqual(self.run_with(K, 0, case, delta, q), neg, (q, K))
                changed += neg != base
        self.assertGreater(changed, 5)     # dropping those prefixes does change results


class TestOddInputs(Compare):
    def test_perturbed_rows_including_those_that_raise_or_return_early(self):
        rng = random.Random(7)
        kinds = set()
        for _ in range(120):
            case, delta, q = rng.choice(ROWS)
            q = list(q)
            i = rng.randrange(len(q))
            q[i] += rng.choice((-2, -1, 1, 2))
            r = self.same(rng.choice('AB'), rng.choice((0, 1)), q, max_prefixes=30)
            kinds.add(r[0] if r[0] == 'raise' else (r[1][0] > 0, r[1][1] > 0))
        self.assertGreaterEqual(len(kinds), 3, kinds)

    def test_inputs_that_raise_in_both(self):
        q = list(ROWS[0][2])
        for bad in (q[:-1] + [0], [0] + q[1:], [-q[0]] + q[1:], [-x for x in q], q[:2], [1]):
            for case in 'AB':
                for delta in (0, 1):
                    self.same(case, delta, bad, max_prefixes=20)

    def test_negative_leading_coefficient_and_verbose_go_to_the_reference(self):
        before = vf.stats()['fallbacks']
        q = [-x for x in ROWS[0][2]]
        self.same('B', 1, q, max_prefixes=10)
        self.assertEqual(vf.stats()['fallbacks'], before + 1)


class TestCRange(unittest.TestCase):
    def ref(self, B, G, L, hs, ls):
        base = F(B, G)
        return (base - L * hs).__ceil__(), (base - L * ls).__floor__() + 1

    def test_explicit_negative_cases(self):
        cases = [(-7, 2, 1, F(0), F(0)), (7, 2, 1, F(0), F(0)), (-1, 3, 2, F(-1, 3), F(-5, 7)),
                 (0, 5, 3, F(1, 2), F(-1, 2)), (-10, 4, 1, F(-5, 2), F(-5, 2)), (11, 3, 4, F(-7, 3), F(9, 4)),
                 (-6, 6, 1, F(-1), F(1))]
        for B, G, L, hs, ls in cases:
            r = vf._c_range(B, vf._level_bounds(G, L, hs, ls))
            self.assertEqual((r.start, r.stop), self.ref(B, G, L, hs, ls), (B, G, L, hs, ls))

    def test_random(self):
        rng = random.Random(3)
        for _ in range(20000):
            G = rng.randint(1, 60)
            L = rng.randint(1, 9)
            B = rng.randint(-500, 500)
            hs = F(rng.randint(-90, 90), rng.randint(1, 30))
            ls = F(rng.randint(-90, 90), rng.randint(1, 30))
            r = vf._c_range(B, vf._level_bounds(G, L, hs, ls))
            self.assertEqual((r.start, r.stop), self.ref(B, G, L, hs, ls))

    def test_num_refuses_a_value_that_is_not_whole_over_G(self):
        self.assertEqual(vf._num(F(3, 4), 8), 6)
        self.assertEqual(vf._num(F(-3, 4), 8), -6)
        with self.assertRaises(vf._Fallback):
            vf._num(F(1, 3), 8)


def fraction_det(M):
    A = [[F(x) for x in row] for row in M]
    n, out = len(A), F(1)
    for j in range(n):
        i = next((i for i in range(j, n) if A[i][j]), None)
        if i is None:
            return 0
        if i != j:
            A[i], A[j] = A[j], A[i]
            out = -out
        out *= A[j][j]
        for i in range(j + 1, n):
            f = A[i][j] / A[j][j]
            for k in range(j, n):
                A[i][k] -= f * A[j][k]
    return out


class TestDeterminants(unittest.TestCase):
    def test_verify_det_is_the_exact_determinant(self):
        """The sign argument needs det's exact value, zero pivots and singular matrices included."""
        rng = random.Random(11)
        zero = 0
        for _ in range(4000):
            n = rng.randint(1, 6)
            M = [[rng.randint(-3, 3) for _ in range(n)] for _ in range(n)]
            if rng.random() < 0.3:
                M[rng.randrange(n)][rng.randrange(n)] = 0
                M[0][0] = 0
            if n > 1 and rng.random() < 0.2:
                M[-1] = M[0][:]
            d = verify.det(M)
            self.assertEqual(d, fraction_det(M), M)
            zero += d == 0
        self.assertGreater(zero, 300)

    def build(self, Y, G):
        """h lists of every row as the walk would build them, or the row where _extend refused."""
        H = []
        for m in range(len(Y)):
            try:
                H.append(vf._extend(H, Y[:m + 1], G))
            except vf._Fallback:
                return H, m
        return H, None

    def toeplitz(self, Y, G):
        n = len(Y)
        return [[vf._TWO48 * Y[abs(i - j)] + G * (i == j) for j in range(n)] for i in range(n)]

    def check_random(self, scale, count, seed):
        rng = random.Random(seed)
        refused = 0
        with mock.patch.object(vf, '_TWO48', scale):
            for _ in range(count):
                n = rng.randint(1, 8)
                Y = [rng.randint(-4, 4) for _ in range(n)]
                G = rng.randint(1, 5)
                M = self.toeplitz(Y, G)
                H, stop = self.build(Y, G)
                for m, h in enumerate(H):
                    for k, v in enumerate(h):   # h_m[k]: rows 0..k-1,m and columns 0..k-1,k
                        rows, cols = list(range(k)) + [m], list(range(k + 1))
                        self.assertEqual(v, verify.det([[M[i][j] for j in cols] for i in rows]), (Y, G, m, k))
                    self.assertEqual(h[-1], verify.det([r[:m + 1] for r in M[:m + 1]]))
                if stop is not None:            # refused exactly when a leading minor below it is zero
                    refused += 1
                    self.assertTrue(any(H[k][k] == 0 for k in range(stop)), (Y, G))
                else:
                    self.assertTrue(all(H[k][k] for k in range(n - 1)), (Y, G))
        return refused

    def test_extend_against_minors_with_small_numbers_and_zero_pivots(self):
        self.assertGreater(self.check_random(1, 6000, 5), 200)

    def test_extend_against_minors_at_the_walks_scale(self):
        self.check_random(2 ** 48, 1500, 6)


def traced_run(check, case, delta, q, cap):
    """What _astra_attempt does with PISOT_TEST_WALK_TRACE=1: (outcome, trace list)."""
    import walk_trace
    trace = []
    return outcome(walk_trace.traced(check, trace, cap), case, delta, q, max_prefixes=cap), trace


class TestTrace(unittest.TestCase):
    """walk_trace.py: the record of each walk call that two runs are compared by."""

    def inputs(self):
        hard = check_run.load_survivors(os.path.join(REPO, HARD), per_cell=1)[:6]
        return ([(c, d, q, 60) for c, d, q in ROWS[::10]] + [(c, d, q, 20000) for c, d, q in FULL_DEPTH]
                + [(it['case'], it['delta'], it['Q'], 100) for it in hard])

    def test_both_engines_give_the_same_trace(self):
        seen = set()
        for case, delta, q, cap in self.inputs():
            ref, t_ref = traced_run(verify.check, case, delta, q, cap)
            new, t_new = traced_run(vf.check, case, delta, q, cap)
            self.assertEqual(t_new, t_ref, q)
            self.assertEqual(new, ref)
            e = t_ref[0]
            seen.add((e['complete'], e['candidates'] is not None and e['candidates'] > 0))
        self.assertEqual(len(seen), 3, seen)        # cut off; complete and empty; complete with candidates

    def test_the_wrapper_changes_no_result_and_records_an_exception(self):
        for case, delta, q, cap in self.inputs()[:8]:
            self.assertEqual(traced_run(verify.check, case, delta, q, cap)[0],
                             outcome(verify.check, case, delta, q, max_prefixes=cap))
        bad = list(ROWS[0][2][:-1]) + [0]
        got, trace = traced_run(vf.check, 'B', 1, bad, 10)
        self.assertEqual(got[0], 'raise')
        self.assertEqual(trace, [{'cap': 10, 'raised': [got[1], got[2]]}])

    def test_an_entry_is_small_and_its_hash_covers_order(self):
        import walk_trace
        case, delta, q = FULL_DEPTH[-1]                    # two candidates
        info = {}
        verify.check(case, delta, q, info=info)
        (got, trace) = traced_run(verify.check, case, delta, q, 20000)
        e = trace[0]
        self.assertEqual(sorted(e), ['candidates', 'candidates_sha256', 'cap', 'complete', 'ret'])
        self.assertEqual(e['candidates_sha256'], walk_trace.candidates_digest(info['candidates']))
        self.assertNotEqual(e['candidates_sha256'], walk_trace.candidates_digest(info['candidates'][::-1]))
        self.assertLess(len(json.dumps(trace)), 300)

    def test_a_wrong_fast_walk_makes_the_comparison_fail(self):
        """A mutant from walk_fast_mutants.py (the cap one prefix early), run through compare_walk_runs.py."""
        import tempfile
        import compare_walk_runs as cw
        import walk_fast_mutants as wm
        with open(os.path.join(ASTRA, 'verify_fast.py')) as f:
            src = f.read()
        what, old, new, _ = next(m for m in wm.MUTANTS if m[0] == 'cap off by one')
        mutant = wm.load(src.replace(old, new))
        d = tempfile.mkdtemp()
        runs = {}
        for name, check, extra in (('ref', verify.check, {}), ('good', vf.check, {'fallbacks': 0}),
                                   ('bad', mutant.check, {'fallbacks': 0})):
            with open(os.path.join(d, name + '.jsonl'), 'w') as f:
                for t, (case, delta, q) in enumerate(FULL_DEPTH):
                    _, trace = traced_run(check, case, delta, q, 10)
                    r = {'case': case, 't': t, 'delta': delta, 'L': q[0], 'Q': q, 'status': 'EMPTY',
                         'walk_trace': trace, 'stage_sec': {'walk': 1.0}, 'sec': 1.0}
                    if extra:       # a real fast line also carries its call and prefix counters
                        r['walk'] = {'engine': 'fast', **extra, 'calls': len(trace),
                                     'prefixes': sum(e['ret'][1] for e in trace if 'raised' not in e)}
                    f.write(json.dumps(r) + '\n')
            runs[name] = os.path.join(d, name + '.jsonl')
        self.assertTrue(cw.compare(runs['ref'], runs['good'])['ok'])
        bad = cw.compare(runs['ref'], runs['bad'])
        self.assertFalse(bad['ok'])
        self.assertEqual({tuple(x['fields']) for x in bad['differences']}, {('walk_trace',)})


class TestSwitch(unittest.TestCase):
    def test_walk_engine_from_env(self):
        self.assertEqual(check_run.walk_engine_from({}), 'python')
        self.assertEqual(check_run.walk_engine_from({'PISOT_TEST_WALK': ''}), 'python')
        self.assertEqual(check_run.walk_engine_from({'PISOT_TEST_WALK': 'fast'}), 'fast')
        for bad in ('c', 'Fast', '1', 'fast,python'):
            with self.assertRaises(SystemExit) as e:
                check_run.walk_engine_from({'PISOT_TEST_WALK': bad})
            self.assertIn('PISOT_TEST_WALK', str(e.exception))

    def test_solver_kwargs_name_the_walk_only_when_it_is_not_the_default(self):
        caps = {'A': 5, 'B': 5}
        self.assertNotIn('walk_engine', check_run.solver_kwargs('A', 10, 20, caps))
        self.assertNotIn('walk_engine', check_run.solver_kwargs('A', 10, 20, caps, walk='python'))
        self.assertEqual(check_run.solver_kwargs('A', 10, 20, caps, walk='fast')['walk_engine'], 'fast')

    def test_walk_trace_from_env(self):
        self.assertFalse(check_run.walk_trace_from({}))
        self.assertFalse(check_run.walk_trace_from({'PISOT_TEST_WALK_TRACE': '0'}))
        self.assertTrue(check_run.walk_trace_from({'PISOT_TEST_WALK_TRACE': '1'}))
        for bad in ('2', 'yes', 'true'):
            with self.assertRaises(SystemExit) as e:
                check_run.walk_trace_from({'PISOT_TEST_WALK_TRACE': bad})
            self.assertIn('PISOT_TEST_WALK_TRACE', str(e.exception))

    def test_a_job_may_set_it_for_a_survivors_run_only(self):
        from cluster import jobs
        self.assertEqual(jobs.SETTINGS['PISOT_TEST_WALK'], ('python|fast', ('survivors', 'program')))
        self.assertEqual(jobs.SETTINGS['PISOT_TEST_WALK_TRACE'], ('[01]', ('survivors', 'program')))


class TestPipeline(unittest.TestCase):
    """pisot_solver and check_run with the switch. Needs sympy and mpmath; skipped with a message if not."""

    def setUp(self):
        try:
            import pisot_solver
        except ImportError as e:
            self.skipTest(f'the verifier needs sympy and mpmath: {e}')
        self.solver = pisot_solver
        self.saved = {n: getattr(pisot_solver, n) for n in ('_lll_certify', '_astra_attempt')}
        self.signals = {n: signal.getsignal(getattr(signal, n)) for n in ('SIGTERM', 'SIGINT')}
        self.addCleanup(self.restore)

    def restore(self):
        for n, f in self.saved.items():
            setattr(self.solver, n, f)
        for n, h in self.signals.items():
            signal.signal(getattr(signal, n), h)
        check_run._child.clear()

    def test_walk_check(self):
        self.assertIsNone(self.solver.walk_check('python'))
        self.assertIs(self.solver.walk_check('fast'), vf.check)
        with self.assertRaises(ValueError):
            self.solver.walk_check('c')

    def test_certify_gives_the_same_answer_with_either_walk(self):
        drop = ('elapsed',)
        for case, delta, q in FULL_DEPTH[:3] + [tuple(ROWS[131])]:
            a = self.solver.certify_Q_simplex(case, delta, q, astra_cap=2000, max_nodes=1)
            b = self.solver.certify_Q_simplex(case, delta, q, astra_cap=2000, max_nodes=1, walk_engine='fast')
            self.assertEqual({k: v for k, v in b.items() if k not in drop}, {k: v for k, v in a.items() if k not in drop})

    def test_check_run_records_which_walk_ran(self):
        from queue import SimpleQueue

        class Q(SimpleQueue):
            pass
        item = check_run.load_survivors(os.path.join(REPO, EASY), per_cell=1)[0]
        caps = {'A': 2000, 'B': 2000}
        check_run._init_child(Q(), False)
        plain = check_run._check(0, item, 1000000, 2000, caps)
        fast = check_run._check(0, item, 1000000, 2000, caps, False, ('python', 1), 'fast')
        self.assertNotIn('walk', plain)
        self.assertEqual(fast['walk']['engine'], 'fast')
        self.assertGreaterEqual(fast['walk']['calls'], 1)
        self.assertEqual(fast['walk']['fallbacks'], 0)
        keep = ('status', 'method', 'bb_nodes', 'leaves', 'search_complete', 'prefixes', 'pisot_solutions')
        self.assertEqual({k: fast[k] for k in keep}, {k: plain[k] for k in keep})

    def test_walk_trace_with_either_engine_and_none_when_off(self):
        item = check_run.load_survivors(os.path.join(REPO, EASY), per_cell=1)[0]
        caps = {'A': 2000, 'B': 2000}
        from queue import SimpleQueue
        check_run._init_child(SimpleQueue(), False)
        plain = check_run._check(0, item, 1000000, 2000, caps)
        py = check_run._check(0, item, 1000000, 2000, caps, False, ('python', 1), 'python', True)
        fast = check_run._check(0, item, 1000000, 2000, caps, False, ('python', 1), 'fast', True)
        self.assertNotIn('walk_trace', plain)               # off: the line has the same keys as before
        self.assertEqual(set(py) - set(plain), {'walk_trace'})
        self.assertEqual(py['walk_trace'], fast['walk_trace'])
        self.assertEqual(len(py['walk_trace']), 1)
        self.assertEqual(py['walk_trace'][0]['cap'], caps[item['case']])
        self.assertEqual(py['walk_trace'][0]['ret'][1], py['prefixes'])
        print('example walk_trace:', json.dumps(py['walk_trace']), file=sys.stderr)

    def test_the_long_walk_is_traced_after_the_short_one(self):
        case, delta, q = FULL_DEPTH[0]
        trace = []
        r = self.solver.certify_Q_simplex(case, delta, q, astra_cap=3, max_nodes=1, astra_late_cap=20000,
                                          walk_trace=trace)
        self.assertEqual([e['cap'] for e in trace], [3, 20000])
        self.assertFalse(trace[0]['complete'])
        self.assertEqual(trace[1]['ret'][1], r['astra_prefixes'])


if __name__ == '__main__':
    unittest.main()
