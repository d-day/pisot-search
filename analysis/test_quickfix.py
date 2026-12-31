"""Checks for the PR #24 quick fixes (watch_status done_nodes, certified
coverage denominators, archive-not-delete checkpoints, --ckpt-dir isolation).

Run:  python3 analysis/test_quickfix.py
The watch_status checks need only the standard library.  The q_search and
worker checks import q_search, which needs sympy and mpmath
(cluster/requirements.txt); they are skipped with a message if those are
missing.
"""
import ast, json, os, shutil, subprocess, sys, tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)

import watch_status as ws  # noqa: E402


def _worker_tables():
    """CLAIMED and the three exclusion table literals from worker.py (defined inside main())."""
    tree = ast.parse(open(os.path.join(PIPE, 'worker.py')).read())
    out = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and \
                isinstance(node.targets[0], ast.Name) and \
                node.targets[0].id in ('CLAIMED', 'ASTRA_EXCL_L', 'ROOT_EXCL_L', 'COORD_EXCL_L'):
            out[node.targets[0].id] = ast.literal_eval(node.value)
    return out


def test_caps_tables_match_worker():
    wt = _worker_tables()
    assert wt['CLAIMED'] == ws.CLAIMED, 'CLAIMED differs between worker.py and watch_status.py'
    assert wt['ASTRA_EXCL_L'] == ws.ASTRA_EXCL_L, 'ASTRA_EXCL_L differs between worker.py and watch_status.py'
    assert wt['ROOT_EXCL_L'] == ws.ROOT_EXCL_L, 'ROOT_EXCL_L differs between worker.py and watch_status.py'
    assert wt['COORD_EXCL_L'] == ws.COORD_EXCL_L, 'COORD_EXCL_L differs between worker.py and watch_status.py'
    print('[ok] caps tables match worker.py')


def test_row_nodes():
    assert ws._row_nodes({'split': {'nodes_total': 123}, 'stderr': 'nodes_total=9'}) == 123
    assert ws._row_nodes({'stderr': 't=8 L=3 ceiling=1 solutions=0 nodes_total=4567 elapsed=0 nodes: 1 2'}) == 4567
    assert ws._row_nodes({'nodes_total': 7}) == 7
    assert ws._row_nodes({'stderr': 'qcache_hit'}) == 0
    assert ws._row_nodes({}) == 0
    print('[ok] _row_nodes')


def _universe_size(t):
    n = 0
    for L in range(2, 61):
        for case in ('A', 'B'):
            for delta in (0, 1):
                d = ws._degree_d(case, t, delta)
                if L <= ws._l_cap(case, t, delta, d) and ws._ceiling(case, t, delta, L) > 0 and d <= 37:
                    n += 1
    return n


def test_universe_sizes():
    got = [_universe_size(t) for t in range(12, 18)]
    # 29 fewer than with Astra's caps alone ([26, 28, 32, 34, 36, 29]): the root-bound caps
    # remove 5, 4, 3 and 3 cells at t = 14, 15, 16 and 17, and the root-coordinate closures
    # 7 more at t = 14 and at t = 15 (proof universe changed, approved 2026-12-31; was 27, 30).
    assert got == [26, 28, 20, 23, 33, 26], got
    # t<12 has no Astra exclusions, so earlier denominators are unchanged.
    print('[ok] certified+Astra+root+coordinate universe t=12..17 =', got)


def test_collect_state_on_ledger():
    tmp = tempfile.mkdtemp()
    old = (ws.RESULTS, ws.CKPT_DIR)
    try:
        ws.RESULTS = os.path.join(PIPE, 'q_search_results.jsonl')
        ws.CKPT_DIR = os.path.join(tmp, 'ckpt')  # empty: no active tasks
        st = ws.collect_state()
        rows = st['rows']
        expect = sum(r['split']['nodes_total'] if 'split' in r else 0 for r in rows)
        assert st['done_nodes'] >= expect > 0, (st['done_nodes'], expect)
        assert st['total_nodes'] == st['done_nodes']
        cov = {r['t']: r for r in st['coverage_by_t']}
        assert cov[12]['total'] == 26 and cov[13]['total'] == 28, cov
        # done counts only in-universe keys
        assert cov[12]['done'] <= 26 and cov[13]['done'] <= 28
        print(f"[ok] collect_state: done_nodes={st['done_nodes']:,} "
              f"t12 {cov[12]['done']}/{cov[12]['total']} t13 {cov[13]['done']}/{cov[13]['total']}")
    finally:
        ws.RESULTS, ws.CKPT_DIR = old
        shutil.rmtree(tmp, ignore_errors=True)


def _import_q_search():
    try:
        import q_search
        return q_search
    except ImportError as e:
        print(f'[skip] q_search checks: {e} (pip install -r cluster/requirements.txt)')
        return None


def test_archive_on_mismatch():
    qs = _import_q_search()
    if qs is None:
        return
    tmp = tempfile.mkdtemp()
    old = qs.CKPT_DIR
    try:
        qs.CKPT_DIR = os.path.join(tmp, 'ckpt')
        os.makedirs(qs.CKPT_DIR)
        key = ('A', 9, 1, 4)
        for reason, body in (('incompatible', None), ('unreadable', '{not json')):
            sp = qs._split_state_path(*key)
            if body is None:
                body = json.dumps({'case': 'A', 't': 9, 'delta': 1, 'L': 4,
                                   'enum_version': qs.ENUM_Q_VERSION + 1,
                                   'queue': [], 'nodes_total': 42})
            open(sp, 'w').write(body)
            open(qs._surv_path(*key), 'w').write('{"old": 1}\n')
            os.makedirs(qs._parts_dir(*key), exist_ok=True)
            open(os.path.join(qs._parts_dir(*key), 'p.txt'), 'w').write('1 2 3\n')
            st = qs.load_or_init_split(*key)
            assert st['nodes_total'] == 0 and st['enum_version'] == qs.ENUM_Q_VERSION
            assert not os.path.exists(qs._surv_path(*key)), 'stale survivors left in place'
            assert not os.path.exists(qs._parts_dir(*key)), 'stale qparts left in place'
            arch = os.path.join(qs.CKPT_DIR, 'archived')
            dirs = [d for d in os.listdir(arch) if f'_{reason}_' in d]
            assert len(dirs) == 1, dirs
            a = os.path.join(arch, dirs[0])
            assert open(os.path.join(a, os.path.basename(sp))).read() == body
            assert open(os.path.join(a, os.path.basename(qs._surv_path(*key)))).read() == '{"old": 1}\n'
            assert os.path.exists(os.path.join(a, os.path.basename(qs._parts_dir(*key)), 'p.txt'))
            os.remove(sp)  # reset for the next case
        # A compatible checkpoint is returned untouched, nothing archived.
        sp = qs._split_state_path(*key)
        st['nodes_total'] = 99
        open(sp, 'w').write(json.dumps(st))
        n_arch = len(os.listdir(os.path.join(qs.CKPT_DIR, 'archived')))
        assert qs.load_or_init_split(*key)['nodes_total'] == 99
        assert len(os.listdir(os.path.join(qs.CKPT_DIR, 'archived'))) == n_arch
        print('[ok] mismatched/unreadable checkpoints are archived, not deleted')
    finally:
        qs.CKPT_DIR = old
        shutil.rmtree(tmp, ignore_errors=True)


def test_ckpt_dir_guards():
    if _import_q_search() is None:
        return
    tmp = tempfile.mkdtemp()
    try:
        def run(*a):
            return subprocess.run([sys.executable, os.path.join(PIPE, 'worker.py'), *a],
                                  capture_output=True, text=True, timeout=60, cwd=tmp)
        r = run('--ckpt-dir', os.path.join(tmp, 'c'))
        assert r.returncode != 0 and 'needs its own --results-file' in (r.stderr + r.stdout), r
        r = run('--ckpt-dir', os.path.join(tmp, 'c'), '--results-file', os.path.join(tmp, 'r.jsonl'),
                '--s3-queue', 's3://example/q/')
        assert r.returncode != 0 and 'cannot be combined with --s3-queue' in (r.stderr + r.stdout), r
        r = run('--ckpt-dir', os.path.join(PIPE, 'q_search_checkpoint'),
                '--results-file', os.path.join(tmp, 'r.jsonl'))
        assert r.returncode != 0 and 'points at the live' in (r.stderr + r.stdout), r
        print('[ok] --ckpt-dir guards')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
    print('all checks passed')
