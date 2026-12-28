"""The orchestrator's own machine (the always-free micro) leads the Nodes list: ORCH.

It never runs the search and costs nothing, so it is not a provider card and not behind a provider switch,
but it sits at the top of the same aligned grid as every other machine, showing `$0.00/h`,
`watchdog (upd. … ago)` and `$0.00 spent`.

Run: python3 analysis/test_dashboard_orchnode.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
COMPUTE = [{'name': 'aws-east1', 'provider': 'aws', 'state': 'stopped', 'hold': 'stopped by stop.sh', 'mode': 'watch'},
           {'name': 'oci-e5-ad1', 'provider': 'oci', 'state': 'running'}]


def _orch(host='oci-free-micro', age_s=10):
    return {'updated_ts': NOW // 1000 - age_s, 'host': host, 'shape': 'VM.Standard.E2.1.Micro 1/8c/1GB',
            'check_interval_sec': 120, 'watchdog': {'state': 'running', 'last_check_ts': NOW // 1000 - age_s},
            'nodes': COMPUTE, 'alerts': []}


def _micro_feed(age_s=5, cpu=28.0):
    at = NOW - age_s * 1000
    return {'updated_ms': at, 'updated_ts': at // 1000, 'publish_interval_sec': 30, 'publish_period_sec': 30,
            'host': 'oci-free-micro', 'vcpus': 2, 'cpu_pct': cpu, 'current_nps': 0, 'active_nodes': 0,
            'cum_usd': 0.0, 'hourly_usd': None, 'completed_tasks': 0, 'session_completed': 0, 'surv_done': 0,
            'surv_active': 0, 'dead_pisots': 0, 'valid_pisots': 0, 'active_tasks': []}


def _own(page):
    """(the compute rows html, the orchestrator row html) of the expanded Nodes list."""
    html = page['orch']['nodes']
    assert 'orch-sub' not in html and 'orch-head' not in html, html
    assert html.count('<div class="orch-rows">') == 1, html
    parts = html.split('<div class="orch-node-row">')
    assert len(parts) >= 2, html
    own = '<div class="orch-node-row">' + parts[1]
    compute = '<div class="orch-node-row">'.join([''] + parts[2:])
    return compute, own


def test_the_micro_has_a_list_of_its_own():
    pages = tr.render({'now': NOW, 'orch': _orch(), 'orchNode': _micro_feed(), 'orchClick': 'expand'})
    if pages is None:
        return
    compute, own = _own(pages[0])
    assert 'oci-free-micro' not in compute, 'orchestrator row is first, not repeated in compute rows'
    assert compute.count('orch-node-row') == len(COMPUTE), compute
    assert own.count('<div class="orch-node-row">') == 1, own
    assert '<span class="svc-tag orch">ORCH</span>' in own, own
    assert 'ORA-SMALL' not in own and 'ORA-BIG' not in own, 'neither Oracle group'
    assert 'class="orch-name">oci-free-micro<' in own, own
    assert 'running' in own and 'watchdog running' not in own, own
    assert 'watchdog' in own and '(upd. 10s ago)' in own, own
    assert '$0.00/h</span>' in own and '>$0.00 spent</span>' in own and '>free</span>' not in own, own
    assert '28%' in own and 'of 2c' in own, ('CPU comes from its own feed', own)
    # the same cells, in the same order, as every other row
    cells = ('orch-name', 'svc-tag', 'orch-state', 'orch-facts', 'orch-spent', 'orch-frozen')
    at = [own.index(f'class="{c}') for c in cells]
    assert at == sorted(at), own
    print('[ok] ORCH: the micro leads the shared grid, with $0.00/h, watchdog (upd. ... ago), $0.00 spent, and its own CPU')


def test_not_behind_a_provider_switch():
    pages = tr.render({'now': NOW, 'orch': _orch(), 'orchNode': _micro_feed(), 'orchClick': 'expand',
                       'disable': ['ora', 'aws', 'gcp', 'local']})
    if pages is None:
        return
    compute, own = _own(pages[0])
    assert 'oci-free-micro' in own and 'ORCH' in own, own
    assert 'aws-east1' not in compute, 'the compute rows still obey the switches'
    print('[ok] ORCH: no provider switch hides it')


def _state(own):
    return own.split('class="orch-state">')[1].split('</span></span>')[0]


def test_the_row_survives_a_missing_feed():
    """The orchestrator's file comes from this very machine: while it is fresh the machine is running,
    feed or no feed. With neither fresh, the row says unknown."""
    pages = tr.render({'now': NOW, 'orch': _orch(), 'orchClick': 'expand'},                                      # no feed
                      {'now': NOW, 'orch': _orch(), 'orchNode': _micro_feed(age_s=3600), 'orchClick': 'expand'},  # an hour old
                      {'now': NOW, 'orch': _orch(age_s=3600), 'orchClick': 'expand'})                            # nothing fresh
    if pages is None:
        return
    for page in pages[:2]:
        _, own = _own(page)
        assert 'oci-free-micro' in own and 'running' in _state(own), own
    _, own = _own(pages[2])
    assert 'oci-free-micro' in own and 'unknown' in _state(own) and 'running' not in _state(own), own
    print('[ok] ORCH: the row survives a missing feed: running while the orchestrator file is fresh, else unknown')


def test_no_orchestrator_file_no_list():
    pages = tr.render({'now': NOW, 'orch': None, 'orchNode': _micro_feed(), 'orchClick': 'expand'})
    if pages is None:
        return
    assert pages[0]['orch']['nodes'] == '', pages[0]['orch']['nodes']
    print('[ok] ORCH: without the orchestrator file there is no list')


def test_wiring():
    with open(os.path.join(tr.REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        html = f.read()
    with open(os.path.join(tr.REPO, 'docs', 'fleet.json'), encoding='utf-8') as f:
        fleet = json.load(f)
    micro = next(n for n in fleet['nodes'] if n['name'] == 'oci-free-micro')
    assert micro['dashboard_tag'] == 'ORCH', micro
    assert f"const DEFAULT_ORCH_NODE = '" in html and micro['status_feed'] in html.split('const DEFAULT_ORCH_NODE', 1)[1].split('\n', 1)[0], \
        'the page reads the micro\'s own feed'
    assert 'fetchOpt(DEFAULT_ORCH_NODE)' in html
    assert micro.get('hourly_usd') == 0, 'it is always free'
    print('[ok] ORCH: fleet.json tag, feed name and the page agree')


if __name__ == '__main__':
    test_the_micro_has_a_list_of_its_own()
    test_not_behind_a_provider_switch()
    test_the_row_survives_a_missing_feed()
    test_no_orchestrator_file_no_list()
    test_wiring()
    print('all ORCH list checks passed')
