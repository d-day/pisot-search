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
    existing caps; watch_status uses the table only when PISOT_TEST_COORD_CAPS=1.
"""
import importlib, os, re, sys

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


def test_watch_status_uses_table_only_when_on():
    for coord in (False, True):
        ws = _ws(coord)
        for key, first in ws.COORD_EXCL_L.items():
            t, c, d = key
            cap = ws._l_cap(c, t, d, ws._degree_d(c, t, d))
            want = first - 1 if coord else min(_existing(ws, key) - 1, cap)
            assert cap == want, (coord, key, cap, want)
    _ws(False)
    print('[ok] watch_status applies COORD_EXCL_L only with PISOT_TEST_COORD_CAPS=1')


if __name__ == '__main__':
    for name, fn in list(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
    print('all checks passed')
