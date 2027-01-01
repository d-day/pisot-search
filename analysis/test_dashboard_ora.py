"""ORA: one Oracle group (every Oracle node, flex ones too), one switch, one pill, one set of totals.

Run: python3 analysis/test_dashboard_ora.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402
import watch_status as ws  # noqa: E402

NOW = tr.NOW
HIST = [{'ts': NOW // 1000 - 60, 'nps': 1e6}, {'ts': NOW // 1000 - 30, 'nps': 2e6}]
HTML = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'docs', 'dashboard.html')


def _page_source():
    return open(HTML, encoding='utf-8').read()


def test_one_group_one_set_of_totals():
    with tr.ProofDir():
        feed = tr._as_feed(ws.collect_state(), NOW, current_nps=1e6, cum_usd=0.5, history=HIST,
                           cpu_pct=80.0)
    e5_12 = dict(feed, current_nps=3e6, cum_usd=1.5, vcpus=24, active_nodes=2)
    small = dict(feed, vcpus=8)
    pages = tr.render(
        {'now': NOW},                                                 # nothing publishes
        {'now': NOW, 'ora': {'ORA-E5': small}},                       # a small node only
        {'now': NOW, 'ora': {'ORA-E5-12': e5_12}},                    # the 12-OCPU E5 node only
        {'now': NOW, 'ora': {'ORA-E5': small, 'ORA-E5-12': e5_12}})   # both
    if pages is None:
        return
    nothing, only_small, only_e5_12, both = pages

    # One status line and one count for every Oracle node: 4 nodes in the list, vCPUs add up.
    assert nothing['status']['ora'] == 'ORA: Offline', nothing['status']
    assert 'orb' not in nothing['status'] and 'Orb' not in nothing['status']['pills'], nothing['status']
    assert nothing['status']['pills']['Ora'] == 'ORA: offline · 0/4 up (0 vCPUs)', nothing['status']['pills']
    assert only_small['status']['pills']['Ora'].endswith(' · 1/4 up (8 vCPUs)'), only_small['status']
    assert only_e5_12['status']['pills']['Ora'].endswith(' · 1/4 up (24 vCPUs)'), only_e5_12['status']
    assert only_e5_12['status']['ora'].startswith('ORA: LIVE'), only_e5_12['status']
    assert both['status']['pills']['Ora'].endswith(' · 2/4 up (32 vCPUs)'), both['status']['pills']
    assert both['status']['pills']['Ora'].startswith('ORA: live · feed '), both['status']['pills']
    # ORA starts off with no status_fleet.json read; it switches itself on once any Oracle node is live.
    assert 'orb' not in nothing['switches'] and not nothing['switches']['ora']['pill'], nothing['switches']
    assert only_small['switches']['ora']['pill'] and only_e5_12['switches']['ora']['pill']
    # The page totals include both (1 + 3 M nodes/s).
    assert both['kpi']['speed'] == '4.00M/s', both['kpi']
    # The 12-OCPU node's work is listed with its own tag, and only when it is live.
    assert 'ORA-BIG' not in only_small['active'] and 'ORA-E5-12' not in only_small['active']


def test_switch_wiring():
    html = _page_source()
    # One switch and one pill for Oracle, between AWS and LOCAL. No cards, no second Oracle switch.
    for el in ('id="swOra"', 'id="pillOra"', 'id="dotOra"', 'id="statusOra"'):
        assert el in html, el
    for gone in ('swOrb', 'pillOrb', 'dotOrb', 'statusOrb', 'ORA_BIG_TAGS', 'oraIsBig', 'ORA-BIG', 'ORA-SMALL', 'OS<span', 'OB<span'):
        assert gone not in html, gone
    assert 'svc-card' not in html
    assert html.index('id="swAws"') < html.index('id="swOra"') < html.index('id="swLocal"')
    assert '>ORA</label>' in html and "{ key: 'ora', prefix: 'Ora' }" in html
    assert 'O<span id="dotOra"' in html, 'the pill reads O, like G, A and L'
    # No id is used twice.
    ids = re.findall(r'\bid="([^"]+)"', html)
    dup = sorted({i for i in ids if ids.count(i) > 1})
    assert not dup, dup
    # The 12-OCPU node is tagged after its machine shape; its feed is the one the burst script writes for BURST_GROUP=big.
    assert "tag: 'ORA-E5-12', url: 'https://pisot-search-status-773643949985.s3.us-east-2.amazonaws.com/status_oci_big_1.json'" in html


def test_old_names_still_mean_ora():
    """Saved settings and links from the days of two Oracle switches: every old name is ORA."""
    html = _page_source()
    for old in ("'ora-small': 'ora'", "'ora-big': 'ora'", "big: 'ora'", "orb: 'ora'", "oracle: 'ora'", "oci: 'ora'"):
        assert old in html, old
    # both the saved list and the ?disable= link go through the one parser
    assert "parseDisabledProviders(params.get('disable'))" in html
    assert "JSON.parse(localStorage.getItem('pisotDisabledProviders') || '[]').join(',')" in html


if __name__ == '__main__':
    test_one_group_one_set_of_totals()
    test_switch_wiring()
    test_old_names_still_mean_ora()
    print('[ok] ORA: one group, shared totals, switch wiring, old names')
