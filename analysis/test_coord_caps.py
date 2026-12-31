"""Checks for COORD_EXCL_L, the root-coordinate whole-cell closures that leave the proof universe.

Run:  python3 analysis/test_coord_caps.py   (standard library only)

What it checks:
  * the closed cells are exactly the 17 approved ones: t=14 L=7,8 and t=15 L=8,9 in all four
    cases, and t=15 B1 L=7. They equal the cells of indep/claims_table_t14.json and
    claims_table_t15.json (all 8 masks, the whole A_1 window of claims_table.window), and each is
    in the stored hash list certs/closed_cells.sha256 with all 8 masks;
  * each COORD_EXCL_L entry lowers a threshold, leaves no L between it and the caps before it,
    and closes nothing without a claim: 7 new cells at t=14 and 7 at t=15 (A1 L=8 at t=14, and
    A1 and B1 L=9 at t=15, are already past ROOT_EXCL_L);
  * broken inputs (a missing mask, a narrowed window, a lowered or raised entry, a cell missing
    from the hash list) are refused;
  * t=14: every new cell has one claim per mask (0..7) in the saved claims report of claims-t14-8
    that covers its whole window. t=15: that data (the archive folder root_t15) is not in the
    repository; see docs/reviews/STEP0_root_coordinate_signoff.md;
  * watch_status (the proof universe) applies the table, whatever the environment says, and so
    does worker.py without a test run (skipped when its libraries, sympy and mpmath, are missing);
  * a job can no longer carry the removed PISOT_TEST_COORD_CAPS switch.
"""
import copy, importlib, json, os, re, shutil, subprocess, sys, tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
CUTS = os.path.join(REPO, 'analysis', 'root_coordinate_cuts')
sys.path.insert(0, PIPE)
sys.path.insert(0, os.path.join(CUTS, 'indep'))
sys.path.insert(0, os.path.join(REPO, 'cluster'))
import claims_table  # noqa: E402
REPORT = os.path.join(REPO, 'analysis', 'root_coordinate_cuts', 'certs', 'claims-t14-8',
                      'claims_report.txt')

# A_1 windows of the closed cells (data/windows_t14_6.json of the claims run for t=14,
# table_t15.json of the archive folder root_t15 for t=15).
WINDOWS = {
    (14, 'A', 0, 7): (46, 195), (14, 'A', 1, 7): (39, 195),
    (14, 'B', 0, 7): (39, 195), (14, 'B', 1, 7): (32, 195),
    (14, 'A', 0, 8): (57, 223), (14, 'A', 1, 8): (49, 223),
    (14, 'B', 0, 8): (49, 223), (14, 'B', 1, 8): (41, 223),
    (15, 'A', 0, 8): (57, 239), (15, 'A', 1, 8): (49, 239),
    (15, 'B', 0, 8): (49, 239), (15, 'B', 1, 8): (41, 239),
    (15, 'A', 0, 9): (68, 269), (15, 'A', 1, 9): (59, 269),
    (15, 'B', 0, 9): (59, 269), (15, 'B', 1, 9): (50, 269),
    (15, 'B', 1, 7): (32, 209),
}


# The cells Drew approved on 2026-12-31: 8 at t=14 and 9 at t=15.
CLOSED = ({(14, q, L) for L in (7, 8) for q in ('A0', 'A1', 'B0', 'B1')}
          | {(15, q, L) for L in (8, 9) for q in ('A0', 'A1', 'B0', 'B1')} | {(15, 'B1', 7)})
# Also in the stored set, but partial searches of cells that are not closed: nothing may exclude them.
STORED_NOT_CLOSED = {(15, 'A0', 7), (15, 'A1', 7), (15, 'B0', 7)}


def _ws():
    import watch_status
    return importlib.reload(watch_status)


def _existing(ws, key):
    return min(v for v in (ws.ASTRA_EXCL_L.get(key), ws.ROOT_EXCL_L.get(key)) if v is not None)


def _report_ranges():
    out = {}
    for line in open(REPORT, encoding='utf-8'):
        m = re.fullmatch(r'    (14|15) ([AB])([01]) L=(\d+) mask=(\d): (.*)\n?', line)
        if m:
            t, c, d, L, mask, ranges = m.groups()
            out[(int(t), c, int(d), int(L), int(mask))] = [
                tuple(map(int, p.split('..'))) for p in ranges.split(', ')]
    return out


def test_table_lowers_thresholds_without_gaps():
    ws = _ws()
    for key, first in ws.COORD_EXCL_L.items():
        old = _existing(ws, key)
        assert first < old, (key, first, old)
        for L in range(first, old):
            assert (key + (L,)) in WINDOWS, ('closed cell without a recorded window', key, L)
    print('[ok] COORD_EXCL_L lowers each threshold and every closed L has a window')


def test_t14_closures_follow_from_claims_report():
    ws = _ws()
    rep = _report_ranges()
    n = 0
    for (t, c, d), first in ws.COORD_EXCL_L.items():
        if t != 14:
            continue
        for L in range(first, _existing(ws, (t, c, d))):
            lo, hi = WINDOWS[(t, c, d, L)]
            for mask in range(8):
                ranges = rep.get((t, c, d, L, mask))
                assert ranges, ('no claim in claims-t14-8', t, c, d, L, mask)
                assert any(a <= lo and hi <= b for a, b in ranges), \
                    ('window not covered', t, c, d, L, mask, ranges, (lo, hi))
                n += 1
    assert n == 56, n   # A1 L=8 is already excluded by ROOT_EXCL_L
    print(f'[ok] t=14: {n} (cell, mask) pairs covered by claims-t14-8')


def test_new_cell_counts():
    ws = _ws()
    n = {14: 0, 15: 0}
    for key, first in ws.COORD_EXCL_L.items():
        n[key[0]] += _existing(ws, key) - first
    assert n == {14: 7, 15: 7}, n
    print('[ok] COORD_EXCL_L closes 7 new cells at t=14 and 7 at t=15')


def _claims_rows():
    rows = []
    for t in (14, 15):
        with open(os.path.join(CUTS, 'indep', f'claims_table_t{t}.json'), encoding='utf-8') as f:
            rows += json.load(f)
    return rows


def _hash_names():
    with open(os.path.join(CUTS, 'certs', 'closed_cells.sha256'), encoding='utf-8') as f:
        return [line.split()[1] for line in f if line.strip()]


def _check_closed(ws, table, rows, names):
    """Raise AssertionError unless `table` closes exactly what the claims and the stored set support."""
    masks = {}
    for r in rows:
        key = (r['t'], r['case'], r['L'])
        assert tuple(r['range']) == claims_table.window(*key), ('claim does not cover the window', r)
        masks.setdefault(key, set()).add(r['mask'])
    assert set(masks) == CLOSED, ('claims tables are not the approved cells', sorted(set(masks) ^ CLOSED))
    assert all(m == set(range(8)) for m in masks.values()), ('a mask is missing', masks)
    stored = {}
    for name in names:
        m = re.search(r'_t(14|15)_([AB][01])_L(\d+)_m(\d)[^/]*\.jsonl$', name)
        if m:
            stored.setdefault((int(m[1]), m[2], int(m[3])), set()).add(int(m[4]))
    assert set(stored) == CLOSED | STORED_NOT_CLOSED, ('stored set', sorted(set(stored) ^ (CLOSED | STORED_NOT_CLOSED)))
    assert all(stored[k] == set(range(8)) for k in CLOSED), 'a closed cell lacks a mask in the stored set'
    excluded = set()
    for (t, c, d), first in table.items():
        q, old = f'{c}{d}', _existing(ws, (t, c, d))
        claimed = sorted(L for tt, qq, L in CLOSED if (tt, qq) == (t, q))
        # the table's entry starts where the claims start, and they run without a hole to the older caps
        assert claimed and first == claimed[0], ('entry does not start at the first closed cell', t, q, first, claimed)
        assert claimed == list(range(first, claimed[-1] + 1)) and claimed[-1] >= old - 1, (t, q, claimed, old)
        excluded |= {(t, q, L) for L in range(first, old)}
    assert {(t, q) for t, q, _ in CLOSED} == {(t, f'{c}{d}') for t, c, d in table}, 'a case has no entry'
    assert excluded <= CLOSED and len(excluded) == 14, sorted(excluded)


def test_table_is_exactly_the_approved_cells():
    ws = _ws()
    assert len(CLOSED) == 17
    _check_closed(ws, ws.COORD_EXCL_L, _claims_rows(), _hash_names())
    print('[ok] COORD_EXCL_L matches the 17 closed cells, the claims tables and the stored hash list')


def test_broken_inputs_are_refused():
    ws = _ws()
    table, rows, names = ws.COORD_EXCL_L, _claims_rows(), _hash_names()
    narrowed = copy.deepcopy(rows)
    narrowed[0]['range'][1] -= 1
    broken = {
        'a missing mask': (table, rows[1:], names),
        'a narrowed window': (table, narrowed, names),
        'a missing cell': (table, [r for r in rows if (r['t'], r['case'], r['L']) != (15, 'B1', 7)], names),
        'a lowered entry': ({**table, (15, 'A', 0): 7}, rows, names),
        'a raised entry': ({**table, (14, 'B', 1): 8}, rows, names),
        'a dropped entry': ({k: v for k, v in table.items() if k != (14, 'A', 1)}, rows, names),
        'a cell not in the hash list': (table, rows, [n for n in names if '_t14_B1_L8_' not in n]),
    }
    for what, args in broken.items():
        try:
            _check_closed(ws, *args)
        except AssertionError:
            continue
        raise AssertionError(f'{what} was accepted')
    print(f'[ok] {len(broken)} kinds of broken input are refused')


def _claimed_cap(ws, case, d):
    for dmax, ca, cb in ws.CLAIMED:
        if d <= dmax:
            return ca if case == 'A' else cb
    return 60


def test_watch_status_applies_table():
    old = os.environ.get('PISOT_TEST_COORD_CAPS')
    try:
        for value in ('0', '1'):          # the removed switch has no effect either way
            os.environ['PISOT_TEST_COORD_CAPS'] = value
            ws = _ws()
            for key, first in ws.COORD_EXCL_L.items():
                t, c, d = key
                deg = ws._degree_d(c, t, d)
                cap = ws._l_cap(c, t, d, deg)
                assert cap == min(_claimed_cap(ws, c, deg), first - 1), (value, key, cap, first)
    finally:
        if old is None:
            os.environ.pop('PISOT_TEST_COORD_CAPS', None)
        else:
            os.environ['PISOT_TEST_COORD_CAPS'] = old
    print('[ok] watch_status applies COORD_EXCL_L')


def test_worker_skips_closed_cells_in_proof_work():
    try:
        import sympy, mpmath  # noqa: F401  (worker.py needs them)
    except ImportError as e:
        print(f'[skip] worker: {e}')
        return
    new = sorted((q[0], t, int(q[1]), L) for t, q, L in CLOSED
                 if not (L == 9 and q in ('A1', 'B1')) and not (t == 14 and q == 'A1' and L == 8))
    names = [f'{c}{t}.{d}.{L}' for c, t, d, L in new]
    assert len(names) == 14
    with tempfile.TemporaryDirectory() as tmp:
        # every named cell is excluded, so a proof run has nothing to search and ends at once
        env = dict(os.environ)
        env.pop('PISOT_TEST_COORD_CAPS', None)
        r = subprocess.run([sys.executable, 'worker.py', '--caps-mode', 'certified',  # as proof jobs run it
                            '--t-min', '14', '--t-max', '15', '--only-cells', ','.join(names),
                            '--results-file', os.path.join(tmp, 'r.jsonl'), '--ckpt-dir', os.path.join(tmp, 'ck')],
                           cwd=PIPE, env=env, capture_output=True, text=True, timeout=600)
        out = r.stdout + r.stderr
        for name in names:
            assert f'only_cells: {name} is excluded by a cap, so not searched' in out, (name, out[-800:])
        assert r.returncode != 0 and 'names no cell this worker can search' in out, out[-800:]
    print('[ok] worker.py skips the 14 new cells without a test run')


def test_worker_keeps_the_boundary_cells_and_versions_the_table():
    try:
        import sympy, mpmath  # noqa: F401  (worker.py needs them)
    except ImportError as e:
        print(f'[skip] worker boundary: {e}')
        return
    ws = _ws()
    closed = [(q[0], t, int(q[1]), L) for t, q, L in CLOSED
              if not (L == 9 and q in ('A1', 'B1')) and not (t == 14 and q == 'A1' and L == 8)]
    edge = [(c, t, d, first - 1) for (t, c, d), first in ws.COORD_EXCL_L.items()]
    assert len(edge) == 8
    assert {('A', 15, 0, 7), ('A', 15, 1, 7), ('B', 15, 0, 7)} <= set(edge)
    name = lambda k: f'{k[0]}{k[1]}.{k[2]}.{k[3]}'
    with tempfile.TemporaryDirectory() as tmp:
        def run(pipe, out_dir):
            os.makedirs(out_dir)
            results = os.path.join(out_dir, 'r.jsonl')
            with open(results, 'w') as f:       # every named cell is done already: nothing is searched
                for c, t, d, L in closed + edge:
                    f.write(json.dumps({'case': c, 't': t, 'delta': d, 'L': L}) + '\n')
            env = dict(os.environ)
            for var in ('PISOT_TEST_COORD_CAPS', 'PISOT_SHADOW_LEDGER', 'PISOT_SHADOW_LEDGER_PATH'):
                env.pop(var, None)
            r = subprocess.run([sys.executable, 'worker.py', '--caps-mode', 'certified',
                                '--t-min', '14', '--t-max', '15',
                                '--only-cells', ','.join(map(name, closed + edge)),
                                '--results-file', results, '--ckpt-dir', os.path.join(out_dir, 'ck')],
                               cwd=pipe, env=env, capture_output=True, text=True, timeout=120)
            out = r.stdout + r.stderr
            assert r.returncode == 0, out[-1500:]
            with open(os.path.join(out_dir, 'shadow_ledger.jsonl'), encoding='utf-8') as f:
                start = [row for row in map(json.loads, f) if row['event'] == 'run_start']
            return out, start[0]['caps_version']

        out, version = run(PIPE, os.path.join(tmp, 'as_is'))
        for key in edge:
            assert f'only_cells: {name(key)} is ' not in out, (name(key), 'capped', out[-1500:])
        planned = re.search(r'^only_cells=([^:]*):', out, re.M)[1].split(',')
        assert sorted(planned) == sorted(map(name, edge)), planned
        assert 'coord_caps_skipped=14 ' in out, out[-1500:]

        # the same run from a copy of the pipeline with one table entry raised
        copy_pipe = os.path.join(tmp, 'muse-resume', 'pipeline')
        shutil.copytree(PIPE, copy_pipe, ignore=lambda d, names: [
            n for n in names if not (n.endswith('.py') or (d == PIPE and n.startswith('enum_q')))])
        path = os.path.join(copy_pipe, 'worker.py')
        with open(path, encoding='utf-8') as f:
            source = f.read()
        assert source.count('(15, \'B\', 1): 7,') == 1
        with open(path, 'w', encoding='utf-8') as f:
            f.write(source.replace('(15, \'B\', 1): 7,', '(15, \'B\', 1): 8,'))
        _, changed = run(copy_pipe, os.path.join(tmp, 'changed'))
        assert changed != version, ('caps_version ignores COORD_EXCL_L', version)
    print('[ok] worker.py keeps the 8 boundary cells, skips 14, and caps_version follows COORD_EXCL_L')


def test_a_run_is_not_resumed_across_caps_versions():
    try:
        import worker
    except ImportError as e:
        print(f'[skip] resume guard: {e}')
        return

    class Queue:        # stand-in for S3WorkQueue's create-only blob
        def __init__(self, rec=None):
            self.raw = None if rec is None else json.dumps(rec).encode()

        def put_blob_once(self, name, body):
            if self.raw is not None:
                return False
            self.raw = body
            return True

        def get_blob(self, name):
            return self.raw

    run_id, now = 'r1', 'aaaaaaaaaaaa'
    base = {'run_id': run_id, 'enum_q_env': {}}
    cases = [({'caps_version': now}, True),
             ({'caps_version': 'bbbbbbbbbbbb'}, False),
             # before this change: no caps_version in the shared record
             ({}, False),
             ({'coord_caps': True}, True),
             # a stored caps_version wins over the old switch
             ({'coord_caps': True, 'caps_version': 'bbbbbbbbbbbb'}, False)]
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'run.json')
        for extra, accepted in cases:
            rec = dict(base, **extra)
            with open(path, 'w') as f:
                json.dump(rec, f)
            for msg in (worker.check_resume_env(path, run_id, {}, caps_version=now),
                        worker.check_shared_run_env(Queue(rec), run_id, {}, caps_version=now)):
                assert (msg is None) if accepted else ('new run id' in (msg or '')), (extra, msg)
    # the first node records its version; the next one is compared with it
    queue = Queue()
    assert worker.check_shared_run_env(queue, run_id, {}, caps_version=now) is None
    assert json.loads(queue.raw)['caps_version'] == now
    assert worker.check_shared_run_env(queue, run_id, {}, caps_version=now) is None
    assert 'caps_version' in worker.check_shared_run_env(queue, run_id, {}, caps_version='bbbbbbbbbbbb')
    print('[ok] a test run is resumed or joined only under the caps version that started it')


def test_jobs_refuse_the_removed_switch():
    import jobs
    assert 'PISOT_TEST_COORD_CAPS' not in jobs.SETTINGS
    job = dict(jobs.DEFAULTS, state='on', settings={'PISOT_TEST_COORD_CAPS': '1'})
    try:
        jobs._check_settings(job, 'search')
    except jobs.BadJob as e:
        assert 'was removed' in str(e), e
    else:
        raise AssertionError('a new job still carries the removed switch')
    jobs._check_settings(dict(job, state='done'), 'search')     # an old finished job stays readable
    print('[ok] a job cannot carry PISOT_TEST_COORD_CAPS')



def test_worker_refuses_the_removed_switch():
    """PISOT_TEST_COORD_CAPS is gone (#930). A worker given it, even =0, stops instead of
    silently searching a universe the caller did not expect."""
    try:
        import sympy, mpmath  # noqa: F401  (worker.py needs them)
    except ImportError as e:
        print(f'[skip] worker refuses the removed switch: {e}')
        return
    with tempfile.TemporaryDirectory() as tmp:
        for value in ('0', '1', ''):
            env = dict(os.environ, PISOT_TEST_COORD_CAPS=value)
            r = subprocess.run([sys.executable, 'worker.py', '--caps-mode', 'certified',
                                '--t-min', '14', '--t-max', '14', '--only-cells', 'A14.0.6',
                                '--results-file', os.path.join(tmp, 'r.jsonl'), '--ckpt-dir', os.path.join(tmp, 'ck')],
                               cwd=PIPE, env=env, capture_output=True, text=True, timeout=600)
            out = r.stdout + r.stderr
            assert r.returncode != 0 and 'PISOT_TEST_COORD_CAPS was removed' in out, (value, out[-800:])
    print('[ok] worker.py refuses PISOT_TEST_COORD_CAPS, whatever its value')


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
    print('all checks passed')
