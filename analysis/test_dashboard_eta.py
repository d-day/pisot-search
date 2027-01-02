"""The dashboard's Bench & ETA tab: a finished row has nothing left to do, an
unfinished one keeps the 5% minimum.

Run: python3 analysis/test_dashboard_eta.py
Renders the real page under node (analysis/dashboard_page.js); skipped without it.
"""
import json
import os
import re
import shutil
import subprocess

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
NOW = 1_800_000_000_000


def render(*feeds):
    with open(os.path.join(REPO, 'analysis', 'dashboard_page.js'), encoding='utf-8') as f:
        harness = f.read()
    with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        page = f.read()
    steps = [{'now': NOW, 'gcp': f} for f in feeds]
    r = subprocess.run(['node', '-e', harness], capture_output=True,
                       input=json.dumps({'html': page, 'steps': steps}).encode())
    assert r.returncode == 0, r.stderr.decode()[-2000:]
    return [json.loads(line)['eta'] for line in r.stdout.decode().splitlines()]


def feed(done, total=26, nps=8e6, age_ms=0):
    return {'updated_ms': NOW - age_ms, 'updated_ts': (NOW - age_ms) // 1000, 'vcpus': 32,
            'current_nps': nps, 'active_tasks': [],
            'coverage_by_t': [{'t': 12, 'done': done, 'total': total}]}


def rows(eta):
    """t -> the text of its row in the main ETA table."""
    out = {}
    for part in eta['rows'].split('<div class="eta-row')[1:]:
        m = re.search(r'class="eta-t">t=(\d+)<', part)
        if m:
            text = re.sub(r'<[^>]+>', ' ', part.split('>', 1)[1])
            out[int(m.group(1))] = ' '.join(text.split())
    return out


def table12(eta):
    return re.findall(r'<td>(.*?)</td>', eta['table'].split('</tr>')[0])


def test_finished_unfinished_and_not_started():
    if not shutil.which('node'):
        print('[skip] node unavailable; dashboard rendering skipped')
        return
    done, last, none, off = render(
        feed(26), feed(25), feed(0), feed(26, nps=0, age_ms=6 * 3600 * 1000))

    for eta in (done, off):     # also when the whole fleet is off
        row = rows(eta)[12]
        assert '100% done · 26/26 tasks' in row and row.endswith('Search done'), row
        assert '0 nodes remaining' in row and '$' not in row and 'M nodes/s' not in row, row
        assert eta['t12'] == ['Done', '100% done', '0.0h', 'nothing left'], eta['t12']
        assert table12(eta)[1:] == ['Search done', '–', '–', '–'], table12(eta)

    # 25/26 is 96%: the last task may be the heaviest, so 5% is still assumed.
    row = rows(last)[12]
    assert '96% done · 25/26 tasks' in row and row.endswith('On track'), row
    assert '1.25B' in row and '$' in row, row
    assert last['t12'][0] != 'Done' and last['t12'][1] == '95% done', last['t12']
    assert 'Search done' not in last['rows'] + last['table']

    row = rows(none)[12]
    assert 'not started' in row and '$' in row, row
    assert 'Search done' not in none['rows'] + none['table']

    # Finishing t=12 changes no other row.
    a, b = rows(done), rows(last)
    assert {t: a[t] for t in a if t != 12} == {t: b[t] for t in b if t != 12}
    assert sorted(a) == [12, 13, 14, 15, 16, 17]
    print('[ok] ETA tab: finished row reads as done, unfinished rows keep their estimate')


def test_proposed_toggle_present_and_off_by_default():
    with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        page = f.read()
    with open(os.path.join(REPO, 'docs', 'dashboard', 'eta.js'), encoding='utf-8') as f:
        shipped = page + f.read()  # the tab's code moved to eta.js; the default must stay off
    assert 'id="propToggle"' in page and 'aria-pressed="false"' in page
    assert 'Proposed exclusions: off' in page
    # was PROPOSED_T14_NODES = [0.37e12, 1.7e12]: those closures are in the proof universe now
    assert 'PROPOSED_T14_NODES' not in page
    assert 'const COORD_CAP_KEEP = { 14: [0.24, 0.41], 15: [0.62, 0.62] };' in page
    assert 'proposedExclusions = false' in shipped  # workers skip nothing by default
    print('[ok] proposed-exclusions toggle present and off by default')


def _nodes(text):
    """'15.50T–41.25T nodes remaining' -> (15.5e12, 41.25e12)."""
    unit = {'T': 1e12, 'B': 1e9, 'M': 1e6, 'K': 1e3}
    m = re.search(r'([\d.]+)([TBMK])?–([\d.]+)([TBMK])?\s+nodes remaining', text)
    return float(m.group(1)) * unit.get(m.group(2), 1), float(m.group(3)) * unit.get(m.group(4), 1)


def _page_tables():
    with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        page = f.read()
    caps = {k: int(n) for k, n in re.findall(
        r"'(\d+\|[AB][01])':(\d+)", re.search(r'const HEAT_ASTRA_EXCL = \{(.*?)\};', page, re.S).group(1))}
    closed = {(int(t), q): set(map(int, ls.split(','))) for t, q, ls in re.findall(
        r"'(\d+)\|([AB][01])': \[([\d, ]+)\]", re.search(r'const HEAT_ROOT_COORD = \{(.*?)\};', page, re.S).group(1))}
    weights = {q: list(map(int, re.findall(r'\d+', body))) for q, body in re.findall(
        r'(A0|A1|B0|B1): \[([\d, ]+)\]', re.search(r'const T13_NODES_BY_DEPTH = \{(.*?)\};', page, re.S).group(1))}
    return caps, closed, weights


def test_proposed_weights_are_the_t13_ledger():
    """The depth weights are the measured t=13 nodes of the top five cells below the t=13 cap (L=8..4), from the
    committed ledger; a cell the ledger does not have weighs 0."""
    _, _, weights = _page_tables()
    with open(os.path.join(REPO, 'analysis', 'root_coordinate_cuts', 'data', 'ledger_t13.json')) as f:
        ledger = json.load(f)
    for q in ('A0', 'A1', 'B0', 'B1'):
        want = [ledger.get(f'{q}:{8 - d}', [0, 0, 0])[1] for d in range(5)]
        assert weights[q] == want, (q, weights[q], want)
    print('[ok] proposed-exclusion weights equal the t=13 ledger nodes')


def test_proposed_toggle_updates_every_row():
    """With the toggle on, each row from t=16 shows the nodes the proposal leaves, t=12 and t=13 do not move, and
    the heat map reads the closed cells as excluded. Off, nothing differs from the production caps."""
    if not shutil.which('node'):
        print('[skip] node unavailable; dashboard rendering skipped')
        return
    caps, closed, weights = _page_tables()
    f = feed(26)
    f['coverage_by_t'] = [{'t': 12, 'done': 26, 'total': 26}]
    def run(on):
        steps = [{'now': NOW, 'gcp': f, 'proposed': on}]
        r = subprocess.run(['node', '-e', open(os.path.join(REPO, 'analysis', 'dashboard_page.js'),
                                               encoding='utf-8').read()], capture_output=True, input=json.dumps(
            {'html': open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read(), 'steps': steps}).encode())
        assert r.returncode == 0, r.stderr.decode()[-2000:]
        return json.loads(r.stdout.decode().splitlines()[0])
    off, on = run(False), run(True)
    a, b = rows(off['eta']), rows(on['eta'])
    # t=14 and 15 used to follow the toggle; their closures are production caps now
    assert {t: a[t] for t in (12, 13, 14, 15)} == {t: b[t] for t in (12, 13, 14, 15)}
    assert not [k for k in closed if k[0] in (14, 15)], closed
    assert all('cells closed' not in a[t] for t in a)
    assert 'Proposed exclusions off' in off['eta']['foot'] and 'Proposed exclusions on' in on['eta']['foot']

    for t in (16, 17):
        n_closed = sum(len(v) for (tt, _), v in closed.items() if tt == t)
        lo0, hi0 = _nodes(a[t])
        lo1, hi1 = _nodes(b[t])
        assert f'{n_closed} cells closed' in b[t], (t, n_closed, b[t])
        total = kept = 0
        for q in ('A0', 'A1', 'B0', 'B1'):
            for d in range(5):
                L = caps[f'{t}|{q}'] - 1 - d
                if L < 2:
                    continue
                total += weights[q][d]
                kept += 0 if L in closed.get((t, q), ()) else weights[q][d]
        keep = kept / total
        assert 0 < keep < 1, (t, keep)
        # the display rounds to four figures
        assert abs(lo1 / lo0 - keep) < 2e-3 and abs(hi1 / hi0 - keep) < 2e-3, (t, keep, lo1 / lo0, hi1 / hi0)
        assert f't={t} keeps {round(100 * keep)}%' in on['eta']['foot'], (t, keep)

    # the second table (t=12..15): the toggle changes nothing there any more
    def table(eta):
        return [re.sub(r'<[^>]+>', ' ', tr).split() for tr in eta['table'].split('<tr>')[1:]]
    ta, tb = table(off['eta']), table(on['eta'])
    assert ta == tb, (ta, tb)
    assert all('proposed' not in row for row in tb), tb

    # heat map: closed cells are excluded when on, and only then
    for t in (16, 17):
        for (tt, q), ls in closed.items():
            if tt != t:
                continue
            row_off = next(r for r in off['rows'] if r['t'] == t and not r['test'])
            row_on = next(r for r in on['rows'] if r['t'] == t and not r['test'])
            for L in ls:
                qi = ('A0', 'A1', 'B0', 'B1').index(q)
                assert row_off['cells'][L - 2].split(',')[qi] != 'excluded', (t, q, L)
                assert row_on['cells'][L - 2].split(',')[qi] == 'excluded', (t, q, L)
    print('[ok] proposed-exclusions toggle updates the rows t=16..17 and the heat map')


def test_cost_is_called_a_floor():
    """The cost column says it is modelled and quotes the one measured gap (docs/COST_ACCOUNTING.md, 2026-12-22)."""
    if not shutil.which('node'):
        print('[skip] node unavailable; dashboard rendering skipped')
        return
    foot = render(feed(26))[0]['foot']
    assert 'read it as a floor' in foot and '$25.32' in foot and '$38.35' in foot and '1.51' in foot, foot
    assert round(38.35 / 25.32, 2) == 1.51
    with open(os.path.join(REPO, 'docs', 'COST_ACCOUNTING.md'), encoding='utf-8') as f:
        doc = f.read()
    assert '$25.32 / $38.35' in doc, 'the quoted figures must stay in the document that supports them'
    print('[ok] ETA footnote calls the modelled cost a floor and quotes the measured gap')


if __name__ == '__main__':
    test_finished_unfinished_and_not_started()
    test_proposed_toggle_present_and_off_by_default()
    test_proposed_weights_are_the_t13_ledger()
    test_proposed_toggle_updates_every_row()
    test_cost_is_called_a_floor()
    print('all dashboard ETA checks passed')
