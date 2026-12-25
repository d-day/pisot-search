"""The local PC on the dashboard: drawn as a node of its own while a run is
going on it, and nothing of it otherwise.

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
HIST = [{'ts': NOW // 1000 - 60, 'nps': 1e6}, {'ts': NOW // 1000 - 30, 'nps': 2e6}]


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

        def run(**fields):
            return dict(pc, test_run=dict(pc['test_run'], **fields))
        pages = tr.render(
            dict(cloud, now=NOW), dict(cloud, now=NOW, local=pc),
            {'now': NOW, 'local': pc}, {'now': NOW},
            dict(cloud, now=NOW, local=run(finished_ts=NOW // 1000 - 10)),
            # stopped or paused; finished over 30 s ago; the PC went silent
            dict(cloud, now=NOW, local=run(ended='stopped')),
            dict(cloud, now=NOW, local=run(finished_ts=NOW // 1000 - 31)),
            later(60000), dict(later(60000), local=pc),
            {'now': NOW, 'gcp': pc, 'local': pc})
        both_nps = (tr.render(dict(cloud, now=NOW, local=pc, spark='nps')) or [None])[0]   # its throughput line
    if pages is None:
        return
    without, both, alone, nothing, just_done, stopped, finished, off, silent, shared = pages

    # No run going on it: exactly the page without it. The LOC column and the
    # LOCAL pill (the fifth on the feed row) always stand, dimmed; so does its legend
    # entry (lit only while a run is going on it). Its markers do not. (The idle card's own text is left out of the comparison.)
    assert without['local'] == {'cardLocal': True, 'pillLocal': True,
                                'heatLegLocal': False}, without['local']
    for name, page, plain in (('stopped', stopped, without), ('finished', finished, without),
                              ('silent', silent, off)):
        same = dict(plain, localCard=page['localCard'],
                    status=dict(plain['status'], local=page['status']['local']))
        assert page == same, name
    assert all(just_done['local'].values()), 'stays for the 30 s its finished row does'
    # The sparkline legend always lists the PC; it reads off until a run is going on it.
    assert without['leg'][-1] == 'pc' and both['leg'][-1] == 'pc 50%', (without['leg'], both['leg'])
    assert 'a78bfa' not in without['spark'] and 'a78bfa' in both_nps['spark']

    # Live: its card, color, tag and test row.
    assert all(both['local'].values()), both['local']
    card = both['localCard']
    assert card['Host'] == '1/1 up (2 vCPUs)' and card['Nps'] == '0.40M/s', card
    assert card['Cost'] == '$0.00' and 'PC 2c 50%' in card['NodesRow'], card
    assert both['status']['local'].startswith('LOCAL: LIVE'), both['status']
    row = tr._rows(both, True)[11]
    assert row['title'].startswith(f'test run {RUN} · t=11: 1/{len(cells)} tasks'), row
    assert tr._quad(row, cells[0]) == 'done' and tr._quad(row, cells[1]) == 'active-local', row
    # lit for the nodes in this run only (the PC), though GCP and AWS-E1 are live in production
    assert row['lit'] == 1, row
    (box,) = both['boxes']
    assert box['color'] == '#a78bfa', box['color']      # row, tag and box: the PC's violet
    assert shared['boxes'][0]['color'] == '#22d3ee'     # with a cloud node: a test color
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
    print('[ok] local PC: own card, color, tag and test row during a run; page '
          'unchanged when none is going')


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
