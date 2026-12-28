"""The Nodes list's frozen-disk cell: how many, the data they hold of the size they were made at, and the cost a month.

A frozen disk is a snapshot or the like that bills while nothing runs. docs/fleet.json lists them (disks.frozen), says
how much data each holds (stored_gb) and what a stored GB costs a month (disks.rates). The page already reads that
file, so the cell adds no request. Each disk is counted under the node it was made from (source_node).

* Before the file is read, every row keeps an empty cell, so the grid does not jump when it arrives.
* A node with no frozen disk says so. A disk whose data has not been read shows its size only and no cost.
* A cloud whose rate is an upper bound (AWS) shows its cost with a leading "≤"; Google's exact one does not.
* The cell is a fixed 15.5em wide, the last column of the shared grid, so no other cell loses its place.

Run: python3 analysis/test_dashboard_frozen.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
NODES = [
    {'name': 'gcs-cent1', 'provider': 'gcp', 'state': 'stopped', 'hold': 'stopped by stop.sh'},
    {'name': 'aws-east1', 'provider': 'aws', 'state': 'stopped', 'hold': 'stopped by stop.sh', 'mode': 'watch'},
    {'name': 'aws-east2', 'provider': 'aws', 'state': 'stopped'},
    {'name': 'aws-west2', 'provider': 'aws', 'state': 'running'},
    {'name': 'oci-e5-ad1', 'provider': 'oci', 'state': 'stopped', 'hold': 'stopped by stop.sh'},
]


def _orch():
    return {'updated_ts': NOW // 1000 - 30, 'host': 'oci-free-micro', 'check_interval_sec': 120,
            'watchdog': {'state': 'running', 'last_check_ts': NOW // 1000 - 30},
            'nodes': NODES, 'spend_usd': 1.25, 'alerts': []}


def _disk(alias, provider, node, size, stored=None, place='us-east-1', keep='The redeployed node is verified.'):
    d = {'alias': alias, 'kind': 'snapshot', 'provider': provider, 'place': place, 'size_gb': size,
         'made_on': '2026-12-20', 'source_node': node, 'purpose': 'x', 'keep_until': keep}
    if stored is not None:
        d.update(stored_gb=stored, stored_on='2026-12-25')
    return d


# Made-up rates and sizes, chosen so no figure sits on a rounding edge.
FLEET = {'oracle': {'active_group': 'small'}, 'disks': {
    'rates': {'aws': {'usd_per_gb_month': 0.04, 'upper_bound': True, 'basis': 'b', 'read_on': '2026-12-25'},
              'gcp': {'usd_per_gb_month': 0.10, 'upper_bound': False, 'basis': 'b', 'read_on': '2026-12-25'}},
    'frozen': [
        _disk('aws-a', 'aws', 'aws-east1', 30, 8.0),
        _disk('aws-b', 'aws', 'aws-east1', 100, 10.0, keep='undecided'),
        _disk('aws-c', 'aws', 'aws-east1', 30, 8.5, place='us-east-2'),   # made elsewhere, still aws-east1's
        _disk('gcp-d', 'gcp', 'gcs-cent1', 30, 2.0, place='us-central1'),
        _disk('aws-e', 'aws', 'aws-east2', 30),                           # data held not read yet
        _disk('aws-f', 'aws', 'aws-west2', 30, 5.0),                      # running node: hidden while active
    ]}}


def _cells(fleet=None, **extra):
    """Expanded Nodes list after one render: {node name: its last cell's html}. None without node."""
    # enable ora: the Oracle rows stay hidden until fleet.json (or this switch) turns them on
    step = {'now': NOW, 'orch': _orch(), 'orchClick': 'expand', 'enable': ['ora'], **extra}
    if fleet is not None:
        step['fleet'] = fleet
    pages = tr.render(step)
    if pages is None:
        return None
    # first row is the orchestrator itself, remaining rows are compute nodes
    rows = pages[0]['orch']['nodes'].split('<div class="orch-node-row">')[1:]
    out = {}
    for r in rows:
        name = re.search(r'class="orch-name">([^<]*)<', r).group(1)
        at = r.index('<span class="orch-frozen"')
        out[name] = r[at:r.index('</div>', at)]     # the cell is the last thing in its row
    return out


def test_empty_cells_until_the_file_is_read():
    cells = _cells()
    if cells is None:
        return
    assert set(cells) == {'oci-free-micro'} | {n['name'] for n in NODES}, cells
    assert all(c == '<span class="orch-frozen"></span>' for c in cells.values()), cells
    # a file with no disk section changes nothing either
    cells = _cells({'oracle': {'active_group': 'small'}})
    assert all(c == '<span class="orch-frozen"></span>' for c in cells.values()), cells
    print('[ok] every row keeps an empty last cell until fleet.json has disks')


def test_count_data_held_and_cost_per_node():
    cells = _cells(FLEET)
    if cells is None:
        return
    a = cells['aws-east1']
    # three disks from aws-east1 (one made in another region): 8 + 10 + 8.5 = 26.5 -> rounded to 27 of 160 GB
    assert '<b class="fz-n">🧊 3</b>' in a, a
    assert '<b>27</b>/160 GB' in a, a
    assert 'fz-bar' not in a and 'style="width:' not in a, ('no bar: the GB figures say it', a)
    assert '<span class="fz-cost">≤$1.06/mo</span>' in a, ('AWS rate is an upper bound: 26.5 GB x $0.04', a)
    g = cells['gcs-cent1']
    assert '🧊 1' in g and '<b>2</b>/30 GB' in g, g
    assert '<span class="fz-cost">$0.20/mo</span>' in g, ('Google is exact: no ≤', g)
    # running nodes hide frozen disks in the last column
    assert cells['aws-west2'] == '<span class="orch-frozen"></span>', cells['aws-west2']
    assert cells['oci-free-micro'] == '<span class="orch-frozen"></span>', cells['oci-free-micro']
    print('[ok] count, rounded data held of size made, and cost a month on stopped nodes; hidden on running nodes')


def test_unread_size_shows_the_size_only():
    cells = _cells(FLEET)
    if cells is None:
        return
    e = cells['aws-east2']
    assert '🧊 1' in e and '≤30 GB' in e and 'held not read' in e, e
    assert 'fz-cost' not in e, ('no cost without a stored size', e)
    print('[ok] a disk whose data was not read shows its size and no cost')


def test_a_node_without_frozen_disks_says_so():
    cells = _cells(FLEET)
    if cells is None:
        return
    assert 'no frozen disks' in cells['oci-e5-ad1'] and '<b class="fz-n">' not in cells['oci-e5-ad1'], cells['oci-e5-ad1']
    print('[ok] a node with none says "no frozen disks"')


def test_no_rate_means_no_cost():
    fleet = json.loads(json.dumps(FLEET))
    del fleet['disks']['rates']['aws']
    cells = _cells(fleet)
    if cells is None:
        return
    a = cells['aws-east1']
    assert '<b>27</b>/160 GB' in a and 'fz-cost' not in a, ('data held is shown, a cost without a rate is not', a)
    print('[ok] no rate, no cost: the data held still shows')


def test_the_tooltip_lists_each_disk():
    cells = _cells(FLEET)
    if cells is None:
        return
    tip = re.search(r'class="orch-frozen" title="([^"]*)"', cells['aws-east1']).group(1)
    for want in ('aws-east1: 3 frozen disks, billed while nothing runs',
                 'aws-a · us-east-1 · 8.00 of 30 GB · at most $0.32/mo',
                 'aws-b · us-east-1 · 10.00 of 100 GB · at most $0.40/mo · keep-until undecided',
                 'aws-c · us-east-2 · 8.50 of 30 GB · at most $0.34/mo',
                 '(2^30 bytes); read 2026-12-25'):
        assert want in tip, (want, tip)
    unread = re.search(r'title="([^"]*)"', _cells(FLEET)['aws-east2']).group(1)
    assert 'aws-e · us-east-1 · size 30 GB, data held not read' in unread, unread
    print('[ok] the tooltip lists each disk with its data, cost and undecided keep-until')


def test_the_real_file_renders_and_matches_its_own_numbers():
    with open(os.path.join(tr.REPO, 'docs', 'fleet.json'), encoding='utf-8') as f:
        fleet = json.load(f)
    nodes = sorted({d['source_node'] for d in fleet['disks']['frozen']})
    saved = list(NODES)
    NODES[:] = [{'name': n, 'provider': 'aws', 'state': 'stopped'} for n in nodes + ['oci-e5-ad1']]
    try:
        cells = _cells(fleet)
    finally:
        NODES[:] = saved
    if cells is None:
        return
    rates = fleet['disks']['rates']
    for n in nodes:
        mine = [d for d in fleet['disks']['frozen'] if d['source_node'] == n]
        held = sum(d['stored_gb'] for d in mine)
        size = sum(d['size_gb'] for d in mine)
        cost = sum(d['stored_gb'] * rates[d['provider']]['usd_per_gb_month'] for d in mine)
        c = cells[n]
        assert f'🧊 {len(mine)}</b>' in c, (n, c)
        shown_held, shown_size = re.search(r'<b>(\d+)</b>/(\d+) GB', c).groups()
        assert int(shown_held) == int(held + 0.5) and int(shown_size) == int(size + 0.5), (n, c, held, size)
        shown_cost = float(re.search(r'fz-cost">≤?\$([\d.]+)/mo', c).group(1))
        assert abs(shown_cost - cost) < 0.006, (n, shown_cost, cost)
    print(f'[ok] fleet.json: {len(nodes)} nodes with frozen disks, each cell equals the rounded sums worked out from the file')


def test_the_cell_is_the_last_fixed_column_of_the_shared_grid():
    with open(os.path.join(tr.REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        css = f.read()
    assert 'minmax(max-content,1fr) max-content max-content}' in css, 'the grid ends with spent and disk/frozen columns'
    assert '.orch-node-row .orch-frozen{width:100%}' in css, 'the last cell fills its column so costs align'
    print('[ok] the disk/frozen cell is the last column of the shared grid')


if __name__ == '__main__':
    test_empty_cells_until_the_file_is_read()
    test_count_data_held_and_cost_per_node()
    test_unread_size_shows_the_size_only()
    test_a_node_without_frozen_disks_says_so()
    test_no_rate_means_no_cost()
    test_the_tooltip_lists_each_disk()
    test_the_real_file_renders_and_matches_its_own_numbers()
    test_the_cell_is_the_last_fixed_column_of_the_shared_grid()
    print('all frozen-disk cell checks passed')
