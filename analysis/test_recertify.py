"""recertify.py: undecided survivors are rerun, resolved once, never rewritten."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'muse-resume', 'pipeline'))
import recertify

# A13 d0 L3 survivor that the inline check certifies EMPTY on GCP.
Q = [3, -62, 559, -2894, 9531, -20909, 31117, -31420, 21216, -9307, 2533, -398, 32, -1]


def test_recertify_resolves_and_is_idempotent():
    d = tempfile.mkdtemp()
    res = os.path.join(d, 'q_search_results.jsonl')
    row = {'case': 'A', 't': 13, 'delta': 0, 'L': 3, 'survivors': [
        {'Q': Q, 'lll_status': 'BUDGET_EXCEEDED'},
        {'Q': Q[:-1] + [-1], 'lll_status': 'EMPTY'}]}
    with open(res, 'w') as f:
        f.write(json.dumps(row) + '\n')
    before = open(res).read()
    assert len(recertify.undecided_survivors(res)) == 1
    rc = recertify.main(['--results', res, '--procs', '1', '--budgets', '2000000', '--no-nice'])
    assert rc == 0
    out = [json.loads(l) for l in open(os.path.join(d, 'recert_results.jsonl'))]
    assert len(out) == 1 and out[0]['status'] == 'EMPTY'
    assert open(res).read() == before
    recertify.main(['--results', res, '--procs', '1', '--no-nice'])  # nothing left to do
    assert len(open(os.path.join(d, 'recert_results.jsonl')).readlines()) == 1


# A12 d1 L2 survivor that LLL could not settle in 20M nodes (2026-12-22).
Q_HARD = [2, -38, 311, -1440, 4170, -7890, 9906, -8223, 4421, -1478, 286, -28, 1]


def test_astra_candidates_settles_without_lll():
    import pisot_solver
    r = pisot_solver.certify_Q_simplex('A', 1, Q_HARD, max_nodes=1)
    assert r['status'] == 'EMPTY' and r['method'] == 'astra_candidates', r
    assert r['leaves_checked'] >= 1 and r['pisot_solutions'] == []
    # A walk cut off by the cap proves nothing: it must fall through to LLL.
    r = pisot_solver.certify_Q_simplex('A', 1, Q_HARD, max_nodes=1, astra_cap=5)
    assert r['status'] == 'BUDGET_EXCEEDED' and r['method'] == 'lll', r
    # After LLL runs out, the longer walk gets its turn.
    r = pisot_solver.certify_Q_simplex('A', 1, Q_HARD, max_nodes=1, astra_cap=5,
                                       astra_late_cap=2000)
    assert r['status'] == 'EMPTY' and r['method'] == 'astra_candidates', r
    assert r['lll_nodes_spent'] >= 1


def test_exact_root_count():
    import pisot_solver
    count = pisot_solver.roots_outside_unit_circle
    assert count([1, 0, -1, -1]) == 1          # x^3 - x - 1, Pisot
    assert count([1, -1, -1]) == 1             # golden ratio
    assert count([1, -1, -1, -1, -1]) == 1     # tetranacci, Pisot
    assert count([1, -5, 5]) == 2              # roots 3.62 and 1.38
    assert count([1, 0, 0, 3]) == 3            # all roots at 3^(1/3)
    assert count([3, 0, 0, 1]) == 0
    # A tie the recursion cannot break is "no answer", also under python -O.
    assert count([1, 0, 2]) is None
    assert pisot_solver.decide_astra_candidates([[1, -5, 5], [3, 0, 0, 1]]) == ('EMPTY', [])
    status, sols = pisot_solver.decide_astra_candidates([[1, -5, 5], [1, 0, -1, -1]])
    assert status == 'FOUND' and sols[0]['P_desc'] == [1, 0, -1, -1]
    assert abs(sols[0]['beta'] - 1.3247179572) < 1e-9


def test_attempts_by_an_older_solver_are_retried():
    d = tempfile.mkdtemp()
    p = os.path.join(d, 'recert_results.jsonl')
    k = recertify.surv_key('A', 12, 1, 2, Q_HARD)
    with open(p, 'w') as f:
        f.write(json.dumps({'key': k, 'status': 'BUDGET_EXCEEDED', 'max_nodes': 20000000}) + '\n')
    assert recertify.load_recert(p)[k] == {'resolved': None, 'max_budget': 0}
    with open(p, 'a') as f:
        f.write(json.dumps({'key': k, 'status': 'BUDGET_EXCEEDED', 'max_nodes': 20000000,
                            'solver': recertify.SOLVER_VERSION}) + '\n')
    assert recertify.load_recert(p)[k]['max_budget'] == 20000000


def test_found_settles_even_when_the_budget_runs_out():
    """LLL alone on P_1's Q (trace -1, degree 16). A solution found before the budget
    runs out is FOUND, not undecided; first_hit stops at it. EMPTY stays complete."""
    import pisot_solver
    Q1 = [1, -9, 30, -46, 33, -10, 1]
    full = pisot_solver.certify_Q_simplex('A', 1, Q1, trace_k=1, use_astra=False)
    assert full['status'] == 'FOUND' and full['search_complete'] is True, full
    assert len(full['pisot_solutions']) == 1
    first = pisot_solver.certify_Q_simplex('A', 1, Q1, trace_k=1, use_astra=False, first_hit=True)
    assert first['status'] == 'FOUND' and first['pisot_solutions'] == full['pisot_solutions'], first
    assert first['bb_nodes'] < full['bb_nodes'] and first['search_complete'] is False, first
    cut = pisot_solver.certify_Q_simplex('A', 1, Q1, trace_k=1, use_astra=False,
                                         max_nodes=first['bb_nodes'])
    assert cut['status'] == 'FOUND' and cut['search_complete'] is False, cut
    assert cut['pisot_solutions'] == full['pisot_solutions']
    none = pisot_solver.certify_Q_simplex('A', 1, Q1, trace_k=1, use_astra=False,
                                          max_nodes=first['bb_nodes'] - 1)
    assert none['status'] == 'BUDGET_EXCEEDED' and none['pisot_solutions'] == [], none
    # A certificate counts solutions, so it refuses a FOUND from an unfinished search.
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'cluster'))
    import generate_certificates as gc
    real = pisot_solver.certify_Q_simplex
    item = {'case': 'A', 't': 6, 'delta': 1, 'L': 1, 'd': 16, 'Q': Q1, 'trace_k': 1, 'F0': 3.0, 'LB': 2.8}
    assert gc._certify_one_survivor(item)['status'] == 'FOUND'
    pisot_solver.certify_Q_simplex = lambda *a, **kw: real(*a, use_astra=False, max_nodes=first['bb_nodes'], **kw)
    try:
        gc._certify_one_survivor(item)
        raise AssertionError('an unfinished FOUND was accepted for a certificate')
    except RuntimeError as e:
        assert 'before finishing' in str(e), e
    finally:
        pisot_solver.certify_Q_simplex = real
    # Without a solution nothing changes: EMPTY means the box was finished.
    r = pisot_solver.certify_Q_simplex('A', 1, Q_HARD, use_astra=False, max_nodes=1, first_hit=True)
    assert r['status'] == 'BUDGET_EXCEEDED' and r['search_complete'] is False, r


def test_checker_first_hit_setting():
    import check_run
    assert check_run.first_hit_from({}) is False
    assert check_run.first_hit_from({'PISOT_TEST_FIRST_HIT': '1'}) is True
    assert 'first_hit' not in check_run.solver_kwargs('A', 10, 20, {'A': 5, 'B': 5})
    assert check_run.solver_kwargs('A', 10, 20, {'A': 5, 'B': 5}, True)['first_hit'] is True
    for bad in ('yes', '2'):
        try:
            check_run.first_hit_from({'PISOT_TEST_FIRST_HIT': bad})
            raise AssertionError(bad)
        except SystemExit as e:
            assert 'PISOT_TEST_FIRST_HIT' in str(e)


def _lll(Q, case, delta, k, **kw):
    import pisot_solver
    r = pisot_solver.certify_Q_simplex(case, delta, Q, trace_k=k, use_astra=False, **kw)
    keep = ('status', 'bb_nodes', 'leaves_checked', 'simplex_points', 'search_complete')
    return {x: r[x] for x in keep}, sorted(tuple(s['P_desc']) for s in r['pisot_solutions'])


def test_c_loop_matches_python():
    """bb_walk.c with one thread is the Python loop step for step: same nodes, leaves
    and answers, also when the budget cuts the walk. With several threads a finished
    walk agrees, and a cut walk passes the budget by at most a batch per thread."""
    import shutil
    if not (shutil.which('gcc') or shutil.which('cc')):
        print('skip: no C compiler')
        return
    Q1 = [1, -9, 30, -46, 33, -10, 1]
    Q_b9 = [3, -43, 253, -792, 1432, -1523, 934, -313, 51, -3]
    Q_b10 = [2, -33, 228, -860, 1937, -2679, 2258, -1119, 306, -41, 2]
    cases = [(Q1, 'A', 1, 1), (Q_b9, 'B', 1, 2), (Q_b10, 'B', 1, 2), (Q_HARD, 'A', 1, 2), (Q, 'A', 0, 2)]
    finished = cut = 0
    for Qc, case, delta, k in cases:
        for budget in (3000, 60000):
            py = _lll(Qc, case, delta, k, max_nodes=budget)
            c1 = _lll(Qc, case, delta, k, max_nodes=budget, bb_engine='c')
            assert py == c1, (case, Qc[0], budget, py, c1)
            for th in (2, 4, 7):
                ct = _lll(Qc, case, delta, k, max_nodes=budget, bb_engine='c', bb_threads=th)
                if py[0]['search_complete']:
                    assert ct == py, (case, Qc[0], budget, th, py, ct)
                    finished += 1
                else:
                    assert ct[0]['search_complete'] is False, (budget, th, ct)
                    assert budget < ct[0]['bb_nodes'] <= budget + th * max(1, budget // (16 * th)) + th, (budget, th, ct)
                    assert set(ct[1]) >= set() and ct[0]['status'] in ('BUDGET_EXCEEDED', 'FOUND'), ct
                    cut += 1
    assert finished and cut, (finished, cut)
    # first_hit through the C loop stops at P_1, as the Python loop does.
    py = _lll(Q1, 'A', 1, 1, first_hit=True)
    c1 = _lll(Q1, 'A', 1, 1, first_hit=True, bb_engine='c')
    assert py == c1 and py[0]['status'] == 'FOUND', (py, c1)
    c4 = _lll(Q1, 'A', 1, 1, first_hit=True, bb_engine='c', bb_threads=4)
    assert c4[0]['status'] == 'FOUND' and c4[1] == py[1], c4


def test_checker_bb_setting():
    import check_run
    assert check_run.bb_engine_from({}) == ('python', 1)
    assert check_run.bb_engine_from({'PISOT_TEST_BB': 'c', 'PISOT_TEST_BB_THREADS': '8'}) == ('c', 8)
    kw = check_run.solver_kwargs('A', 10, 20, {'A': 5, 'B': 5}, False, ('c', 8))
    assert (kw['bb_engine'], kw['bb_threads']) == ('c', 8)
    assert 'bb_engine' not in check_run.solver_kwargs('A', 10, 20, {'A': 5, 'B': 5})
    for env in ({'PISOT_TEST_BB': 'rust'}, {'PISOT_TEST_BB': 'c', 'PISOT_TEST_BB_THREADS': '0'},
                {'PISOT_TEST_BB_THREADS': '4'}):
        try:
            check_run.bb_engine_from(env)
            raise AssertionError(env)
        except SystemExit:
            pass


if __name__ == '__main__':
    test_recertify_resolves_and_is_idempotent()
    test_astra_candidates_settles_without_lll()
    test_exact_root_count()
    test_attempts_by_an_older_solver_are_retried()
    test_found_settles_even_when_the_budget_runs_out()
    test_checker_first_hit_setting()
    test_c_loop_matches_python()
    test_checker_bb_setting()
    print('ok')
