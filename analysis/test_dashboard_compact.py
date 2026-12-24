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
            'surv_active': 0, 'dead_pisots': 199000, 'valid_pisots': 0}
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
    assert '/status_oci_prod.json' in html and '/status_orchestrator.json' in html
    # No buttons on the orchestrator bar (actions need sign-in; not built yet).
    bar = re.search(r'<section id="orchBar".*?</section>', html, re.S).group(0)
    assert '<button' not in bar and 'onclick' not in bar
    print('[ok] layout: orchestrator bar, then GCP AWS ORA LOC; no buttons')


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
        {'now': NOW, 'gcp': gcp, 'ora': {'ORA-1': ora}, 'orch': orch},
        {'now': NOW + 3_600_000, 'gcp': gcp, 'orch': orch},
        {'now': NOW, 'gcp': gcp, 'orch': dict(orch, alerts=['aws-east1: 3 failed restarts'])})
    if pages is None:
        return
    plain, full, late, alert = pages

    c = plain['cards']['gcp']
    assert c['Surv'] == '200k / 199k☠' and c['survTitle'] == '200,956 survivors / 199,000 dead', c
    assert c['Done'] == '1.23k' and c['SurvSub'] == '0 valid · 199k dead', c
    # Missing ORA feed and idle PC: both columns stand, dimmed.
    assert plain['cards']['ora']['offline'] and plain['cards']['local']['offline']
    assert plain['cards']['ora']['Host'] == '0 of 5 running (0 vCPUs)'
    assert 'ORA-1' not in plain['status']['host'] and 'ORA: ' not in plain['status']['host']
    assert plain['orch']['html'].startswith('not set up') and plain['orch']['cls'] == []

    o = full['cards']['ora']
    assert not o['offline'] and o['Host'] == '1 of 5 running (16 vCPUs)', o
    assert o['Surv'] == '201k / 199k☠' and o['Cost'] == '$0.25' and '1 16c 90%' in o['NodesRow'], o
    assert 'ORA: 1 of 5 running' in full['status']['host']
    assert 'svc-tag ora' in full['active'], 'Oracle work is listed with its own tag'
    assert full['kpi']['speed'] == '4.00M/s'
    row = tr._rows(full, False)[12]
    assert tr._quad(row, ('A', 12, 0, 4)) == 'active-ora', row

    b = full['orch']
    assert b['cls'] == ['live'], b
    for bit in ('orch-a1', 'watchdog <b>running</b>', 'last check <b>30s ago</b>',
                'nodes <b>2</b> up / 3', '1 parked', 'spend <b>$12.35</b> / $80'):
        assert bit in b['html'], (bit, b['html'])
    assert 'aws-east1 (aws): stopped · parked: stopped by stop.sh' in b['title'], b['title']
    assert late['orch']['cls'] == ['stale'] and 'old</span>' in late['orch']['html']
    assert alert['orch']['cls'] == ['alert'] and '1 alert' in alert['orch']['html']
    print('[ok] cards: short counts with exact titles; ORA column and work; orchestrator bar '
          'live / stale / alert / not set up')


def test_feed_names_match_the_ops_examples():
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    for name, feed in (('oci-prod', 'status_oci_prod.json'), ('oci-free-a1', 'status_oci_free_a1.json')):
        assert f'/{feed}' in html, feed
        with open(os.path.join(tr.REPO, 'cluster', 'ops', 'clusters', f'{name}.env.example')) as f:
            assert f'/{feed}\n' in f.read(), name
    print('[ok] the Oracle example cluster files publish to the objects the ORA column reads')


def test_oracle_burst_nodes_have_pills():
    """The burst script publishes status_oci_<family>_ad<N>.json; the ORA column lists the first of each."""
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    for tag, feed in (('ORA-E5', 'status_oci_e5_ad1.json'), ('ORA-E3', 'status_oci_e3_ad1.json'),
                      ('ORA-S3', 'status_oci_s3_ad1.json')):
        assert f"{{ tag: '{tag}', url: " in html and f'/{feed}' in html, tag
    assert "tag: 'ORA-1'" in html and "tag: 'ORA-A1'" in html, 'the two example nodes stay'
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
    test_feed_names_match_the_ops_examples()
    test_oracle_burst_nodes_have_pills()
    print('all compact dashboard checks passed')
