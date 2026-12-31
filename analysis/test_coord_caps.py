"""Checks for COORD_EXCL_L, the root-coordinate whole-cell closures (PISOT_TEST_COORD_CAPS=1).

Run:  python3 analysis/test_coord_caps.py   (standard library only)

What it checks:
  * t=14: every cell the table closes (each L from COORD_EXCL_L up to the first L that
    ROOT_EXCL_L / ASTRA_EXCL_L already exclude) has one claim per mask (0..7) in the
    saved claims report of claims-t14-8, covering the whole A_1 window of that cell.
  * t=15: the data (the archive folder root_t15) is not in the repository, so the
    table is compared with the recorded windows and closures only; see
    docs/reviews/STEP0_root_coordinate_signoff.md.
  * every COORD_EXCL_L entry lowers a threshold and leaves no L between it and the
    existing caps; the table closes exactly 7 new cells at t=14 and 7 at t=15.
  * watch_status never applies the table (its _l_cap is the proof universe), whatever
    PISOT_TEST_COORD_CAPS says.
  * worker.py refuses PISOT_TEST_COORD_CAPS=1 outside a test run, and a shared or
    resumed test run refuses a node with the other value (skipped when the worker's
    libraries, sympy and mpmath, are missing).
"""
import importlib, os, re, subprocess, sys, tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, PIPE)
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


def _ws(coord):
    os.environ['PISOT_TEST_COORD_CAPS'] = '1' if coord else '0'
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
    ws = _ws(False)
    for key, first in ws.COORD_EXCL_L.items():
        old = _existing(ws, key)
        assert first < old, (key, first, old)
        for L in range(first, old):
            assert (key + (L,)) in WINDOWS, ('closed cell without a recorded window', key, L)
    print('[ok] COORD_EXCL_L lowers each threshold and every closed L has a window')


def test_t14_closures_follow_from_claims_report():
    ws = _ws(False)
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
    ws = _ws(False)
    n = {14: 0, 15: 0}
    for key, first in ws.COORD_EXCL_L.items():
        n[key[0]] += _existing(ws, key) - first
    assert n == {14: 7, 15: 7}, n
    print('[ok] COORD_EXCL_L closes 7 new cells at t=14 and 7 at t=15')


def _claimed_cap(ws, case, d):
    for dmax, ca, cb in ws.CLAIMED:
        if d <= dmax:
            return ca if case == 'A' else cb
    return 60


def test_watch_status_never_applies_table():
    for coord in (False, True):
        ws = _ws(coord)
        for key in ws.COORD_EXCL_L:
            t, c, d = key
            deg = ws._degree_d(c, t, d)
            want = min(_claimed_cap(ws, c, deg), _existing(ws, key) - 1)
            cap = ws._l_cap(c, t, d, deg)
            assert cap == want, (coord, key, cap, want)
    _ws(False)
    print('[ok] watch_status ignores COORD_EXCL_L with PISOT_TEST_COORD_CAPS=0 and =1')


def test_worker_refuses_outside_test_run():
    try:
        import sympy, mpmath  # noqa: F401  (worker.py needs them)
    except ImportError as e:
        print(f'[skip] worker guard: {e}')
        return
    with tempfile.TemporaryDirectory() as tmp:
        for extra in ([], ['--test-run', 'guardtest', '--caps-mode', 'none']):
            folder = os.path.join(tmp, 'guardtest')
            os.makedirs(folder, exist_ok=True)
            env = dict(os.environ, PISOT_TEST_COORD_CAPS='1')
            r = subprocess.run([sys.executable, 'worker.py', *extra, '--t-max', '1',
                                '--results-file', os.path.join(folder, 'r.jsonl'),
                                '--ckpt-dir', os.path.join(folder, 'ck')],
                               cwd=PIPE, env=env, capture_output=True, text=True, timeout=600)
            out = r.stdout + r.stderr
            assert r.returncode != 0 and 'PISOT_TEST_COORD_CAPS=1 needs --test-run' in out, \
                (extra, r.returncode, out[-500:])
    print('[ok] worker.py refuses PISOT_TEST_COORD_CAPS=1 without a test run and with caps mode none')


def test_worker_runs_keep_one_switch_value():
    try:
        import worker
    except ImportError as e:   # sympy / mpmath missing
        print(f'[skip] shared and resumed runs: {e}')
        return
    import json

    class FakeQ:
        def __init__(self):
            self.blobs = {}
        def put_blob_once(self, name, body):
            if name in self.blobs:
                return False
            self.blobs[name] = body
            return True
        def get_blob(self, name):
            return self.blobs.get(name)

    on, off = {'PISOT_TEST_COORD_CAPS': '1'}, {}
    for first, second in ((on, off), (off, on)):
        fq = FakeQ()
        assert worker.check_shared_run_env(fq, 'r1', env=first) is None
        assert worker.check_shared_run_env(fq, 'r1', env=first) is None
        err = worker.check_shared_run_env(fq, 'r1', env=second)
        assert err and 'PISOT_TEST_COORD_CAPS' in err, err
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'run.json')
        for started in (False, True):
            rec = {'run_id': 'r1', 'enum_q_env': worker.enum_q_env({})}
            if started:
                rec['coord_caps'] = True
            with open(path, 'w') as f:
                json.dump(rec, f)
            assert worker.check_resume_env(path, 'r1', env={}, coord_caps=started) is None
            err = worker.check_resume_env(path, 'r1', env={}, coord_caps=not started)
            assert err and 'PISOT_TEST_COORD_CAPS' in err, err
    print('[ok] shared and resumed test runs refuse a node with the other switch value')


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
    print('all checks passed')
