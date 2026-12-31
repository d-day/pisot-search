"""ORA starts on when fleet.json lists an Oracle node that exists, and a running node switches it on, quietly.

There is one Oracle group and one switch (ORA). docs/fleet.json lists the nodes; if any node of group
`oracle` has state `exists`, the page switches ORA on. Until the file has been read, or when no Oracle
node exists, ORA is off. ORA also switches itself on, with no banner, once any Oracle node runs, and stays
on for the visit.
The red banner is kept for one case only: the user switched a provider off by hand while it ran.
The default is never written down; only the user's own switch changes are.

Run: python3 analysis/test_dashboard_oradefault.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
STORE = 'pisotDisabledProviders'
HTML = os.path.join(tr.REPO, 'docs', 'dashboard.html')


def _feed(**extra):
    base = {'updated_ms': NOW - 2000, 'updated_ts': (NOW - 2000) // 1000,
            'publish_interval_sec': 1, 'publish_period_sec': 1, 'vcpus': 24,
            'current_nps': 1e6, 'active_nodes': 1, 'cum_usd': 1.5, 'cpu_pct': 80.0,
            'completed_tasks': 5, 'session_completed': 0, 'surv_done': 0,
            'surv_active': 0, 'dead_pisots': 0, 'valid_pisots': 0}
    base.update(extra)
    return base


def _orch(nodes):
    return {'updated_ts': NOW // 1000 - 30, 'host': 'orch-a1', 'check_interval_sec': 120,
            'watchdog': {'state': 'running', 'last_check_ts': NOW // 1000 - 30},
            'nodes': nodes, 'alerts': []}


def _shown(page, k):
    return page['switches'][k]['pill']


def _fresh(step):
    """One page per call: the page keeps its switches between the steps of one render."""
    got = tr.render(step)
    return got[0] if got else None


def test_ora_starts_off():
    page = _fresh({'now': NOW})   # no fleet.json read: the page cannot know whether an Oracle node exists
    if page is None:
        return
    assert _shown(page, 'ora') == False, page['switches']
    assert 'orb' not in page['switches'], 'there is one Oracle switch'
    for k in ('gcp', 'aws', 'local'):
        assert _shown(page, k) == True, (k, page['switches'])
    assert page['warn']['html'] == '', page['warn']
    assert STORE not in page['stored'], 'the default is never written down'
    print('[ok] ORA starts off; the other providers start on; nothing is saved')


def test_ora_starts_on_when_an_oracle_node_exists():
    def fleet(*states, group='oracle'):
        return {'nodes': [{'name': f'oci-x{i}', 'group': group, 'state': st} for i, st in enumerate(states)]}
    on, off = True, False
    one, many, gone, free_only, empty, by_hand = (_fresh({'now': NOW, 'fleet': f, **extra})
                                                  for f, extra in ((fleet('exists'), {}),
                                                                   (fleet('terminated', 'exists', 'terminated'), {}),
                                                                   (fleet('terminated', 'absent'), {}),
                                                                   (fleet('exists', group='oracle-free'), {}),
                                                                   ({'nodes': []}, {}),
                                                                   (fleet('exists'), {'disable': ['ora']})))
    if None in (one, many, gone, free_only, empty, by_hand):
        return
    assert _shown(one, 'ora') == on and _shown(many, 'ora') == on, (one['switches'], many['switches'])
    assert _shown(gone, 'ora') == off, 'every Oracle node deleted: ORA stays off'
    assert _shown(free_only, 'ora') == off, 'a free-allowance node is not an `oracle` group node'
    assert _shown(empty, 'ora') == off
    assert _shown(by_hand, 'ora') == off, 'switched off by hand: stays off'
    for page in (one, many, gone, free_only, empty, by_hand):
        for k in ('gcp', 'aws', 'local'):
            assert _shown(page, k) == on, (k, page['switches'])
    for page in (one, many):
        assert page['warn']['html'] == '' and STORE not in page['stored'], (page['warn'], page['stored'])
    print('[ok] ORA starts on when fleet.json lists an Oracle node that exists; nothing saved, no banner')


def test_the_page_reads_fleet_json_and_the_fleet_list_names_the_group():
    html = open(HTML, encoding='utf-8').read()
    assert "applyConfiguredOracle(await fetchOpt('fleet.json'))" in html
    with open(os.path.join(tr.REPO, 'docs', 'fleet.json'), encoding='utf-8') as f:
        fleet = json.load(f)
    assert 'active_group' not in fleet['oracle'] and 'groups_are_exclusive' not in fleet['oracle']
    groups = {n['group'] for n in fleet['nodes']}
    assert 'oracle' in groups and not groups & {'oracle-small', 'oracle-big'}, groups
    print('[ok] the page reads fleet.json; its Oracle nodes are in the one group `oracle`')


def test_a_running_node_comes_on_quietly():
    small = _fresh({'now': NOW, 'ora': {'ORA-E5': _feed(vcpus=8)}})
    e5_12 = _fresh({'now': NOW, 'ora': {'ORA-E5-12': _feed()}})
    by_orch = _fresh({'now': NOW, 'orch': _orch([{'name': 'oci-big-1', 'provider': 'oci', 'state': 'running'}])})
    stopped = _fresh({'now': NOW, 'orch': _orch([{'name': 'oci-big-1', 'provider': 'oci', 'state': 'stopped'}])})
    if None in (small, e5_12, by_orch, stopped):
        return
    assert _shown(small, 'ora') == True, small['switches']
    assert _shown(e5_12, 'ora') == True, e5_12['switches']
    assert _shown(by_orch, 'ora') == True, by_orch['switches']
    assert _shown(stopped, 'ora') == False, stopped['switches']
    for page in (small, e5_12, by_orch, stopped):
        assert page['warn']['html'] == '', page['warn']
        assert STORE not in page['stored'], page['stored']
    print('[ok] a running Oracle node switches ORA on with no banner; a stopped one leaves it off')


def test_it_stays_on_for_the_visit():
    pages = tr.render(
        {'now': NOW, 'ora': {'ORA-E5-12': _feed()}},
        {'now': NOW + 3_600_000},                         # the node stopped an hour ago
        {'now': NOW + 3_600_000, 'enable': ['ora']},      # the user switches ORA on by hand
        {'now': NOW + 3_601_000})
    if pages is None:
        return
    running, later, by_hand, after = pages
    assert _shown(running, 'ora') == True
    assert _shown(later, 'ora') == True, 'once on, the box stays on for the visit'
    assert _shown(by_hand, 'ora') == True and _shown(after, 'ora') == True, after['switches']
    print('[ok] a box switched on, by its node or by hand, stays on for the visit')


def test_only_a_switch_off_by_hand_warns():
    # Off from an earlier visit, then it runs: back on, quietly.
    saved = _fresh({'now': NOW, 'gcp': _feed(), 'saved': ['gcp']})
    # Switched off by hand while it runs: back on, with the banner.
    hand = _fresh({'now': NOW, 'gcp': _feed(), 'disable': ['gcp']})
    if saved is None or hand is None:
        return
    assert _shown(saved, 'gcp') == True and saved['warn']['html'] == '', saved['warn']
    assert _shown(hand, 'gcp') == True and 'GCP was hidden while running' in hand['warn']['html'], hand['warn']
    # ORA came on by itself and is then switched off by hand while a node runs: banner.
    pages = tr.render(
        {'now': NOW, 'ora': {'ORA-E5-12': _feed()}},
        {'now': NOW + 1000, 'ora': {'ORA-E5-12': _feed(updated_ms=NOW - 1000)}, 'disable': ['ora']})
    if pages is None:
        return
    assert pages[0]['warn']['html'] == '', pages[0]['warn']
    assert _shown(pages[1], 'ora') == True and 'ORA was hidden while running' in pages[1]['warn']['html']
    print('[ok] the banner shows only when the user switched off a running provider by hand')


def test_no_oracle_config_label():
    html = open(HTML, encoding='utf-8').read()
    assert 'Oracle config:' not in html and 'id="oraConfig"' not in html and 'status_oci_config.json' not in html
    print('[ok] no "Oracle config" label and no fetch of status_oci_config.json')


if __name__ == '__main__':
    test_ora_starts_off()
    test_ora_starts_on_when_an_oracle_node_exists()
    test_the_page_reads_fleet_json_and_the_fleet_list_names_the_group()
    test_a_running_node_comes_on_quietly()
    test_it_stays_on_for_the_visit()
    test_only_a_switch_off_by_hand_warns()
    test_no_oracle_config_label()
    print('all Oracle default checks passed')
