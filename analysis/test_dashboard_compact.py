"""Short counts and the orchestrator bar. Provider cards are gone;
the PROVIDERS switches and status pills remain.

Run: python3 analysis/test_dashboard_compact.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import json
import os
import re
import shutil
import subprocess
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


def test_no_provider_cards():
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    assert 'svc-card' not in html and 'svcGrid' not in html, 'provider cards removed'
    # Chart sits in the Nodes slot above the grid; opening Nodes swaps it out at the same height.
    assert html.index('id="nodesSlot"') < html.index('id="sparkCard"') < html.index('id="heatGrid"')
    shipped = html + open(os.path.join(tr.REPO, 'docs', 'dashboard', 'spark.js'), encoding='utf-8').read()
    assert 'const SPARK_H = 153;' in shipped and 'syncNodesSlot' in html
    order = [html.index(f'id="sw{p}"') for p in ('Gcp', 'Aws', 'Ora', 'Local')]
    assert order == sorted(order), 'provider switches out of order'
    assert '/status_orchestrator.json' in html
    # The orchestrator bar's only button is dashboard-local: expand the node
    # rows. Nothing on it commands a cloud.
    bar = re.search(r'<section id="orchBar".*?</section>', html, re.S).group(0)
    assert bar.count('<button') == 1 and 'id="orchExpand"' in bar and 'orchRefresh' not in bar, bar
    assert 'onclick' not in bar
    print('[ok] layout: no provider cards; switches stand; expand button only')


def test_pills_and_bar():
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

    assert '☠' not in str(plain), 'no skull'
    # ORA starts off; its status dot still carries the full status as its tooltip.
    assert not plain['switches']['ora']['pill'], plain['switches']
    assert plain['status']['pills']['Ora'] == 'ORA: offline · 0/4 up (0 vCPUs)', plain['status']['pills']
    assert plain['orch']['html'] == '<span class="dot"></span> watchdog not set up' and plain['orch']['cls'] == []

    # A live Oracle node switches the pill on; the other three have no feed here.
    assert full['switches']['ora']['pill'], full['switches']
    assert full['status']['pills']['Ora'].startswith('ORA: live · feed ') and full['status']['pills']['Ora'].endswith(' · 1/4 up (16 vCPUs)'), full['status']['pills']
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
    print('[ok] pills and orchestrator bar live / stale / alert / not set up')


def test_idle_and_off():
    """The sparkline legend says idle/off/unmanaged for a cluster by its CPU and work."""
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
    # The sparkline legend lists every node of each provider switched on, by machine name; CPU is the default.
    # One tag per provider, then its nodes without the provider prefix; a node that is not live shows only its name (dimmed).
    assert idle['leg'] == ['cent1 idle', 'east1', 'east2', 'west2', 'pc'], idle['leg']
    assert idle['legTags'] == ['GCP', 'AWS', 'LOCAL'], idle['legTags']
    assert busy_cpu['leg'][0] == 'cent1 72%', busy_cpu['leg']   # no word about "unmanaged" in the chart legend
    assert busy_nodes['leg'][0] == 'cent1 90%', busy_nodes['leg']
    assert off['leg'][0] == 'cent1' and off['leg'][1] == 'east1', off['leg']
    print('[ok] legend says idle/off by cluster state, and never "unmanaged"')


def test_oracle_burst_nodes_have_pills():
    """The burst script publishes status_oci_<family>_ad<N>.json; the page polls one of each (the E3 node is in availability domain 2, where Oracle had capacity)."""
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    for tag, feed in (('ORA-E5', 'status_oci_e5_ad1.json'), ('ORA-E3', 'status_oci_e3_ad2.json'),
                      ('ORA-S3', 'status_oci_s3_ad1.json')):
        assert f"{{ tag: '{tag}', url: " in html and f'/{feed}' in html, tag
    assert "tag: 'ORA-1'" not in html and "tag: 'ORA-A1'" not in html, 'no node that does not exist'
    assert html.count("{ tag: 'ORA-") == 4, 'exactly the three burst nodes and the 12-OCPU E5 node'
    assert "{ tag: 'ORA-E5-12', url: " in html and '/status_oci_big_1.json' in html
    print('[ok] the page polls the E5, E3 and Standard3 burst nodes')


def test_github_button():
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    head = html[html.index('<header>'):html.index('</header>')]
    assert 'href="https://github.com/d-day/pisot-search"' in head, 'GitHub button in the header'
    assert 'rel="noopener noreferrer"' in head and 'target="_blank"' in head
    print('[ok] the header has a button to the GitHub repository')


def test_open_node_list_is_as_tall_as_its_rows():
    """The open list was pinned to its own measured height, so a list first measured short stayed one row tall."""
    if not shutil.which('node'):
        print('[skip] node is not installed')
        return
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    mod = open(os.path.join(tr.REPO, 'docs', 'dashboard', 'orchbar.js'), encoding='utf-8').read()  # syncNodesSlot moved out; the page loads both
    assert 'let nodesSlotH = 0;' in html, 'the slot height stays on the page, beside the bar listeners'
    fn = 'let nodesSlotH = 0;\n' + mod[mod.index('function syncNodesSlot()'):mod.index('function renderOrch(')]
    # A small layout model: the list fills a slot with a fixed height (CSS height:100%), else it is as tall as its rows.
    js = """
const cls = (...c) => { const s = new Set(c); return { contains: x => s.has(x), toggle: (x, on) => { on ? s.add(x) : s.delete(x); } }; };
let rows = 1;
const slot = { style: { height: '' }, offsetWidth: 800 };
const box = { classList: cls('hidden'), className: 'hidden', innerHTML: 'rows', style: {},
  get offsetHeight() { return box.style.height !== 'auto' && slot.style.height ? parseInt(slot.style.height) : rows * 30; } };
const chart = { classList: cls() };
const $ = id => ({ nodesSlot: slot, orchNodes: box, sparkCard: chart })[id] || null;
let orchExpanded = true, lastOrch = {};
""" + fn + """
const seen = [];
const look = () => { syncNodesSlot(); seen.push([slot.style.height, box.offsetHeight]); };
look(); rows = 9; look(); rows = 4; look();      // open: one row, then nine, then four
orchExpanded = false; look();                    // closed: the chart takes the list's height
rows = 12; orchExpanded = true; look();          // open again with more rows
console.log(JSON.stringify(seen));
"""
    out = subprocess.run(['node', '-e', js], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [['', 30], ['', 270], ['', 120], ['120px', 120], ['', 360]], out.stdout
    print('[ok] the open node list is as tall as its rows, and the chart keeps that height when it closes')


if __name__ == '__main__':
    test_short_counts()
    test_github_button()
    test_no_provider_cards()
    test_open_node_list_is_as_tall_as_its_rows()
    test_pills_and_bar()
    test_idle_and_off()
    test_oracle_burst_nodes_have_pills()
    print('all compact dashboard checks passed')
