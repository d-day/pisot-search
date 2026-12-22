"""The local PC on the dashboard: drawn as a node of its own while its feed is
recent, and nothing of it otherwise.

Run: python3 analysis/test_dashboard_local.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402
import watch_status as ws  # noqa: E402

NOW = tr.NOW
RUN = tr.RUN
MIN = 60 * 1000
HIST = [{'ts': NOW // 1000 - 60, 'nps': 1e6}, {'ts': NOW // 1000 - 30, 'nps': 2e6}]


def _dash(page):
    return {k: v for k, v in page.items() if k not in ('localCard', 'status')}


def test_local_node():
    cells = tr._universe(11)
    with tr.ProofDir() as tmp:
        # The proof work on the cloud nodes is on another line than the test.
        proof = tr._as_feed(ws.collect_state(), NOW, current_nps=5e6, cum_usd=3.0, history=HIST)
        node = tr.Node(tmp, 'pc', cells)
        node.finish(cells[0])
        node.working(cells[1])
        pc = node.feed(NOW, current_nps=4e5, cum_usd=0.0, history=HIST, cpu_pct=50.0,
                       action_feed={'counts': {'split': 3}, 'since_ts': NOW // 1000, 'recent': []})
        cloud = {'gcp': proof, 'aws': {'AWS-E1': proof}}

        def later(ms):
            fresh = dict(proof, updated_ms=NOW + ms, updated_ts=(NOW + ms) // 1000)
            return {'now': NOW + ms, 'gcp': fresh, 'aws': {'AWS-E1': fresh}}
        pages = tr.render(
            dict(cloud, now=NOW), dict(cloud, now=NOW, local=pc),
            {'now': NOW, 'local': pc}, {'now': NOW},
            later(30 * MIN), dict(later(30 * MIN), local=pc),
            later(62 * MIN), dict(later(62 * MIN), local=pc))
    if pages is None:
        return
    without, both, alone, nothing, off30, stale, off62, gone = pages

    # Off, or silent for over an hour: exactly the page without it.
    assert not any(without['local'].values()), without['local']
    assert gone == dict(off62, localCard=gone['localCard'], status=gone['status'])
    assert 'LOCAL' not in without['status']['host'] + gone['status']['host']
    assert 'a78bfa' not in without['spark'] and 'a78bfa' in both['spark']

    # Live: its card, color, tag and test row.
    assert all(both['local'].values()), both['local']
    card = both['localCard']
    assert card['Host'] == '1 of 1 running (2 vCPUs)' and card['Nps'] == '0.40M/s', card
    assert card['Cost'] == '$0.00' and 'PC 2c 50%' in card['NodesRow'], card
    assert both['status']['local'].startswith('LOCAL: LIVE'), both['status']
    row = tr._rows(both, True)[11]
    assert row['title'].startswith(f'test run {RUN} · t=11: 1/{len(cells)} tasks'), row
    assert tr._quad(row, cells[0]) == 'done' and tr._quad(row, cells[1]) == 'active-local', row
    assert row['markers'] == 5, row
    (box,) = both['boxes']
    assert box['meta'] == f'1 active (LOCAL 1) · 1/{len(cells)} cells', box['meta']
    assert box['events']['split'] == 3 and 'svc-tag local tag-short">PC<' in box['html']

    # It counts toward nothing: normal rows, totals, production list and the
    # cloud projections are the same. Only the combined speed includes it.
    assert tr._rows(both, False) == tr._rows(without, False)
    for key in ('active', 'events', 'eta', 'bench', 'banner'):
        assert both[key] == without[key], key
    assert both['kpi'] == dict(without['kpi'], speed='10.40M/s'), both['kpi']

    # On its own it is drawn the same, and the projections read as with the
    # cloud off: its speed is not taken for the fleet's.
    assert tr._rows(alone, True)[11]['cells'] == row['cells']
    assert alone['kpi']['speed'] == '0.40M/s'
    # (The ETA rows do differ: the feed's copy of the ledger says what is done.)
    assert alone['bench'] == nothing['bench'], (alone['bench'], nothing['bench'])

    # Just switched off: the card stays, marked stale, the test row goes.
    assert all(stale['local'].values()) and stale['status']['local'].startswith('LOCAL: STALE')
    assert not stale['boxes'] and _dash(stale)['rows'] == off30['rows']
    print('[ok] local PC: own card, color, tag and test row while live; page '
          'unchanged when it is off')


def test_feed_name_matches_the_ops_example():
    with open(os.path.join(tr.REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        assert '/status_local_pc.json' in f.read()
    example = os.path.join(tr.REPO, 'cluster', 'ops', 'clusters', 'local-pc.env.example')
    with open(example) as f:
        assert '/status_local_pc.json\n' in f.read()
    print('[ok] the example cluster file publishes to the object the page reads')


if __name__ == '__main__':
    test_local_node()
    test_feed_name_matches_the_ops_example()
    print('all local node dashboard checks passed')
