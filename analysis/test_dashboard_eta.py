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
    assert 'id="propToggle"' in page and 'aria-pressed="false"' in page
    assert 'Proposed exclusions: off' in page
    assert 'PROPOSED_T14_NODES = [0.37e12, 1.7e12]' in page
    assert 'proposedExclusions = false' in page  # workers skip nothing by default
    print('[ok] proposed-exclusions toggle present and off by default')


if __name__ == '__main__':
    test_finished_unfinished_and_not_started()
    test_proposed_toggle_present_and_off_by_default()
    print('all dashboard ETA checks passed')
