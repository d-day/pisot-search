"""The compact provider row: [GCP][AWS][ORA][LOC] columns with short counts,
and the orchestrator bar above them.

Run: python3 analysis/test_dashboard_compact.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
HTML = os.path.join(tr.REPO, 'docs', 'dashboard.html')


def _feed(**extra):
    base = {'updated_ms': NOW - 2000, 'updated_ts': (NOW - 2000) // 1000,
            'publish_interval_sec': 1, 'publish_period_sec': 1, 'vcpus': 32,
            'current_nps': 2e6, 'active_nodes': 3, 'cum_usd': 1.5, 'cpu_pct': 90.0,
            'completed_tasks': 1234, 'session_completed': 12, 'surv_done': 200956,
            'surv_active': 0, 'dead_pisots': 199000, 'valid_pisots': 0,
            'est_usd': 0.4, 'hourly_usd': 0.5, 'elapsed_sec': 7200, 'cum_elapsed_sec': 36000}
    base.update(extra)
    return base


def test_short_counts():
    cases = [0, 7, 999, 1000, 1234, 12345, 99999, 200956, 999999, 1000000,
             1234567, 44770100, 2_500_000_000, -15300]
    pages = tr.render({'now': NOW, 'short': cases})
    if pages is None:
        return
    got = dict(zip(cases, pages[0]['short']))
    want = {0: '0', 7: '7', 999: '999', 1000: '1k', 1234: '1.23k', 12345: '12.3k',
            99999: '99.9k', 200956: '200k', 999999: '999k', 1000000: '1M',
            1234567: '1.23M', 44770100: '44.7M', 2_500_000_000: '2.5B', -15300: '-15.3k'}
    assert got == want, got
    print('[ok] short counts: 3 significant figures, rounded down (200956 -> 200k)')


def test_four_columns():
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    order = [html.index(f'id="card{p}"') for p in ('Gcp', 'Aws', 'Ora', 'Local')]
    assert order == sorted(order), 'columns out of order'
    assert html.index('id="orchBar"') < order[0], 'orchestrator bar sits above the columns'
    assert 'repeat(var(--svc-cols, 4), minmax(0, 1fr))' in html  # 4 by default; fewer when a provider is switched off
    assert 'class="card svc-card local offline hidden"' not in html, 'LOC always stands'
    assert '/status_orchestrator.json' in html
    # The orchestrator bar's only button is dashboard-local: expand the node
    # rows. Nothing on it commands a cloud.
    bar = re.search(r'<section id="orchBar".*?</section>', html, re.S).group(0)
    assert bar.count('<button') == 1 and 'id="orchExpand"' in bar and 'orchRefresh' not in bar, bar
    assert 'onclick' not in bar
    print('[ok] layout: orchestrator bar, then GCP AWS ORA LOC; expand button only')


def test_cards_and_bar():
    gcp = _feed()
    ora = _feed(vcpus=16, cum_usd=0.25, completed_tasks=1300, surv_done=201000,
                active_tasks=[{'label': 'A12 d0 L4', 'case': 'A', 't': 12, 'delta': 0, 'L': 4,
                               'pct': 40, 'done': 4, 'total': 10, 'nodes': 1000}])
    orch = {'updated_ts': NOW // 1000 - 30, 'host': 'orch-a1', 'shape': 'VM.Standard.A1.Flex 2c/12GB',
            'check_interval_sec': 120,
            'watchdog': {'state': 'running', 'last_check_ts': NOW // 1000 - 30},
            'nodes': [{'name': 'gcs-cent1', 'provider': 'gcp', 'state': 'running'},
                      {'name': 'aws-east1', 'provider': 'aws', 'state': 'stopped',
                       'hold': 'stopped by stop.sh'},
                      {'name': 'oci-prod', 'provider': 'oci', 'state': 'running'}],
            'spend_usd': 12.345, 'budget_usd': 80, 'alerts': []}
    pages = tr.render(
        {'now': NOW, 'gcp': gcp},
        {'now': NOW, 'gcp': gcp, 'ora': {'ORA-E5': ora}, 'orch': orch},
        {'now': NOW + 3_600_000, 'gcp': gcp, 'orch': orch},
        {'now': NOW, 'gcp': gcp, 'orch': dict(orch, alerts=['aws-east1: 3 failed restarts'])})
    if pages is None:
        return
    plain, full, late, alert = pages

    c = plain['cards']['gcp']
    # Working on is the cluster's own running tasks; the finished count is one shared ledger copy.
    assert (c['Work'], c['WorkSub']) == ('none', 'idle'), c
    assert (plain['cards']['aws']['Work'], plain['cards']['aws']['WorkSub']) == ('—', 'offline'), plain['cards']['aws']
    assert 'Done' not in c and 'Completed' not in str(plain['cards']), 'no per-card finished count'
    # LOCAL has its pill like every other cluster, reading off until it publishes.
    assert 'PC off' in plain['cards']['local']['NodesRow'], plain['cards']['local']
    # Session Cost with the burn rate and session hours below; Total Cost with total hours below.
    assert (c['Cost'], c['Elapsed'], c['Total'], c['TotalHours']) == ('$0.40', '$0.50/h · 2.00h', '$1.50', '10.00h'), c
    assert 'Surv' not in c and 'SurvSub' not in c and '☠' not in str(plain), 'no survivors/dead on a card, no skull'
    # Missing ORA feed and idle PC: both columns stand, dimmed.
    assert plain['cards']['ora']['offline'] and plain['cards']['local']['offline']
    assert plain['cards']['ora']['Host'] == '0/3 up (0 vCPUs)'
    # The Oracle boxes start off; their status dot still carries the full status as its tooltip.
    assert not plain['switches']['ora']['pill'] and not plain['switches']['orb']['pill'], plain['switches']
    assert plain['status']['pills']['Ora'] == 'ORA-SMALL: offline · 0/3 up (0 vCPUs)', plain['status']['pills']
    assert plain['orch']['html'] == '<span class="dot"></span> watchdog not set up' and plain['orch']['cls'] == []

    o = full['cards']['ora']
    assert not o['offline'] and o['Host'] == '1/3 up (16 vCPUs)', o
    assert (o['Work'], o['WorkSub']) == ('1 task', 'A12 d0 L4'), o
    assert o['Total'] == '$0.25' and o['Cost'] == '$0.40' and 'E5 16c 90%' in o['NodesRow'], o
    # A live ORA-SMALL node switches its box on; ORA-BIG has no feed here and stays off.
    assert full['switches']['ora']['pill'] and not full['switches']['orb']['pill'], full['switches']
    assert full['status']['pills']['Ora'].startswith('ORA-SMALL: live · feed ') and full['status']['pills']['Ora'].endswith(' · 1/3 up (16 vCPUs)'), full['status']['pills']
    # The ring of each cluster pill is a CPU gauge: its arc is the feed's cpu_pct, and an offline feed is a bare track.
    assert full['status']['pillCpu']['Ora'] == 90 and 'CPU 90% · ' in full['status']['pills']['Ora'], full['status']
    assert plain['status']['pillCpu']['Ora'] == 0, plain['status']['pillCpu']
    assert 'svc-tag ora' in full['active'], 'Oracle work is listed with its own tag'
    assert full['kpi']['speed'] == '4.00M/s'
    row = tr._rows(full, False)[12]
    assert tr._quad(row, ('A', 12, 0, 4)) == 'active-ora', row

    b = full['orch']
    assert b['cls'] == ['live'], b
    # The bar is short: nodes up and parked. Who the orchestrator is and its last check are in the tooltip.
    for bit in ('<b>2/3 up</b>', '1 parked'):
        assert bit in b['html'], (bit, b['html'])
    for gone in ('orch-a1', 'watchdog', 'last check', 'spend', '$'):
        assert gone not in b['html'], (gone, b['html'])
    assert b['title'].startswith('Orchestrator orch-a1 (VM.Standard.A1.Flex 2c/12GB) · watchdog running · last check 30s ago\n'), b['title']
    assert 'aws-east1 (aws): stopped · parked: stopped by stop.sh' in b['title'], b['title']
    assert late['orch']['cls'] == ['stale'] and 'silent ' in late['orch']['html'], late['orch']
    assert alert['orch']['cls'] == ['alert'] and '1 alert' in alert['orch']['html']
    print('[ok] cards: short counts with exact titles; ORA column and work; orchestrator bar '
          'live / stale / alert / not set up')


def test_idle_and_off():
    """The idle warning shows only for a cluster that is up and doing nothing; the sparkline
    legend says off for a cluster that is not up."""
    stale = _feed(updated_ms=NOW - 600_000, updated_ts=(NOW - 600_000) // 1000)
    task = {'label': 'A12 d0 L4', 'case': 'A', 't': 12, 'delta': 0, 'L': 4, 'pct': 40,
            'done': 4, 'total': 10, 'nodes': 1000}
    # An idle node's CPU is nearly still (the page calls a node idle only under 2%); the default feed says 90%.
    pages = tr.render({'now': NOW, 'gcp': _feed(active_nodes=0, elapsed_sec=750, cpu_pct=1.0)},
                      {'now': NOW, 'gcp': _feed(active_nodes=0, active_tasks=[task])},
                      {'now': NOW, 'gcp': _feed(active_nodes=3)},
                      {'now': NOW, 'gcp': stale},
                      {'now': NOW, 'gcp': _feed(active_nodes=0, elapsed_sec=750, cpu_pct=71.5)})
    if pages is None:
        return
    idle, busy_tasks, busy_nodes, off, busy_cpu = pages
    g = idle['cards']['gcp']
    # Idle: the warning is its own line above the metrics; the cost line keeps the rate and session minutes.
    assert g['idleShown'] and g['Idle'] == '⚠ idle, costing $0.50/h', g
    assert g['Elapsed'] == '$0.50/h · 12.5m', g
    # Up and running tasks (even at 0 throughput for a moment), or searching: not idle.
    assert not busy_tasks['cards']['gcp']['idleShown'], busy_tasks['cards']['gcp']
    assert not busy_nodes['cards']['gcp']['idleShown'], busy_nodes['cards']['gcp']
    # No task and no node of the harness, but the CPU is at 71.5%: not idle; the card says something outside is using it.
    assert busy_cpu['cards']['gcp']['Idle'].startswith('⚙ unmanaged activity · ~'), busy_cpu['cards']['gcp']
    assert 'idle' not in busy_cpu['cards']['gcp']['Idle'], busy_cpu['cards']['gcp']
    # The sparkline legend lists every node of each provider switched on, by machine name; CPU is the default.
    # One tag per provider, then its nodes without the provider prefix; a node that is not live shows only its name (dimmed).
    assert idle['leg'] == ['cent1 idle', 'east1', 'east2', 'west2', 'pc'], idle['leg']
    assert idle['legTags'] == ['GCP', 'AWS', 'LOCAL'], idle['legTags']
    assert busy_cpu['leg'][0] == 'cent1 72% · unmanaged', busy_cpu['leg']
    assert busy_nodes['leg'][0] == 'cent1 90%', busy_nodes['leg']
    assert not off['cards']['gcp']['idleShown'] and off['cards']['gcp']['Elapsed'] == '2.00h', 'a stale feed is not burning now'
    assert not idle['cards']['aws']['idleShown'], 'no feed, no warning'
    assert off['leg'][0] == 'cent1' and off['leg'][1] == 'east1', off['leg']
    print('[ok] idle warning only when up with no work; session time in minutes; legend says off for a cluster that is down')


def test_oracle_burst_nodes_have_pills():
    """The burst script publishes status_oci_<family>_ad<N>.json; the ORA column lists one of each (the E3 node is in availability domain 2, where Oracle had capacity)."""
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    for tag, feed in (('ORA-E5', 'status_oci_e5_ad1.json'), ('ORA-E3', 'status_oci_e3_ad2.json'),
                      ('ORA-S3', 'status_oci_s3_ad1.json')):
        assert f"{{ tag: '{tag}', url: " in html and f'/{feed}' in html, tag
    assert "tag: 'ORA-1'" not in html and "tag: 'ORA-A1'" not in html, 'no node that does not exist'
    assert html.count("{ tag: 'ORA-") == 4, 'exactly the three burst nodes and the big node'
    assert "{ tag: 'ORA-BIG', url: " in html and '/status_oci_big_1.json' in html
    print('[ok] the ORA column has a pill for the E5, E3 and Standard3 burst nodes')


def test_github_button():
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    head = html[html.index('<header>'):html.index('</header>')]
    assert 'href="https://github.com/d-day/pisot-search"' in head, 'GitHub button in the header'
    assert 'rel="noopener noreferrer"' in head and 'target="_blank"' in head
    print('[ok] the header has a button to the GitHub repository')


if __name__ == '__main__':
    test_short_counts()
    test_github_button()
    test_four_columns()
    test_cards_and_bar()
    test_idle_and_off()
    test_oracle_burst_nodes_have_pills()
    print('all compact dashboard checks passed')
