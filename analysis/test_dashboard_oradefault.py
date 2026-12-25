"""The two Oracle boxes start off and switch themselves on, quietly, while they run.

Oracle's trial allowance fits one group at a time: the small group of nodes (ORA-SMALL) or the one
big node (ORA-BIG), and most of the time neither runs. So both boxes are off when the page opens.
A box switches itself on, with no banner, once one of its nodes runs, and stays on for the visit.
The red banner is kept for one case only: the user switched a provider off by hand while it ran.
The default is never written down; only the user's own switch changes are.

Run: python3 analysis/test_dashboard_oradefault.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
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
    return page['switches'][k]['card'], page['switches'][k]['pill']


def _fresh(step):
    """One page per call: the page keeps its switches between the steps of one render."""
    got = tr.render(step)
    return got[0] if got else None


def test_both_boxes_start_off():
    page = _fresh({'now': NOW})
    if page is None:
        return
    assert _shown(page, 'ora') == (False, False) and _shown(page, 'orb') == (False, False), page['switches']
    for k in ('gcp', 'aws', 'local'):
        assert _shown(page, k) == (True, True), (k, page['switches'])
    assert page['warn']['html'] == '', page['warn']
    assert STORE not in page['stored'], 'the default is never written down'
    print('[ok] ORA-SMALL and ORA-BIG start off; the other providers start on; nothing is saved')


def test_a_running_box_comes_on_quietly():
    small = _fresh({'now': NOW, 'ora': {'ORA-E5': _feed(vcpus=8)}})
    big = _fresh({'now': NOW, 'ora': {'ORA-BIG': _feed()}})
    by_orch = _fresh({'now': NOW, 'orch': _orch([{'name': 'oci-big-1', 'provider': 'oci', 'state': 'running'}])})
    stopped = _fresh({'now': NOW, 'orch': _orch([{'name': 'oci-big-1', 'provider': 'oci', 'state': 'stopped'}])})
    if None in (small, big, by_orch, stopped):
        return
    assert _shown(small, 'ora') == (True, True) and _shown(small, 'orb') == (False, False), small['switches']
    assert _shown(big, 'orb') == (True, True) and _shown(big, 'ora') == (False, False), big['switches']
    assert _shown(by_orch, 'orb') == (True, True) and _shown(by_orch, 'ora') == (False, False), by_orch['switches']
    assert _shown(stopped, 'orb') == (False, False), stopped['switches']
    for page in (small, big, by_orch, stopped):
        assert page['warn']['html'] == '', page['warn']
        assert STORE not in page['stored'], page['stored']
    print('[ok] a running Oracle box switches itself on with no banner; a stopped one stays off')


def test_it_stays_on_for_the_visit():
    pages = tr.render(
        {'now': NOW, 'ora': {'ORA-BIG': _feed()}},
        {'now': NOW + 3_600_000},                         # the big node stopped an hour ago
        {'now': NOW + 3_600_000, 'enable': ['ora']},      # the user switches the small group on by hand
        {'now': NOW + 3_601_000})
    if pages is None:
        return
    running, later, by_hand, after = pages
    assert _shown(running, 'orb') == (True, True)
    assert _shown(later, 'orb') == (True, True), 'once on, the box stays on for the visit'
    assert _shown(by_hand, 'ora') == (True, True) and _shown(after, 'ora') == (True, True), after['switches']
    print('[ok] a box switched on, by its node or by hand, stays on for the visit')


def test_only_a_switch_off_by_hand_warns():
    # Off from an earlier visit, then it runs: back on, quietly.
    saved = _fresh({'now': NOW, 'gcp': _feed(), 'saved': ['gcp']})
    # Switched off by hand while it runs: back on, with the banner.
    hand = _fresh({'now': NOW, 'gcp': _feed(), 'disable': ['gcp']})
    if saved is None or hand is None:
        return
    assert _shown(saved, 'gcp') == (True, True) and saved['warn']['html'] == '', saved['warn']
    assert _shown(hand, 'gcp') == (True, True) and 'GCP was hidden while running' in hand['warn']['html'], hand['warn']
    # An Oracle box that came on by itself and is then switched off by hand while it runs: banner.
    pages = tr.render(
        {'now': NOW, 'ora': {'ORA-BIG': _feed()}},
        {'now': NOW + 1000, 'ora': {'ORA-BIG': _feed(updated_ms=NOW - 1000)}, 'disable': ['orb']})
    if pages is None:
        return
    assert pages[0]['warn']['html'] == '', pages[0]['warn']
    assert _shown(pages[1], 'orb') == (True, True) and 'ORA-BIG was hidden while running' in pages[1]['warn']['html']
    print('[ok] the banner shows only when the user switched off a running provider by hand')


def test_no_oracle_config_label():
    html = open(HTML, encoding='utf-8').read()
    assert 'Oracle config:' not in html and 'id="oraConfig"' not in html and 'status_oci_config.json' not in html
    print('[ok] no "Oracle config" label and no fetch of status_oci_config.json')


if __name__ == '__main__':
    test_both_boxes_start_off()
    test_a_running_box_comes_on_quietly()
    test_it_stays_on_for_the_visit()
    test_only_a_switch_off_by_hand_warns()
    test_no_oracle_config_label()
    print('all Oracle default checks passed')
