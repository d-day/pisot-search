"""ORA-SMALL and ORA-BIG: two Oracle groups, one set of totals.

Run: python3 analysis/test_dashboard_orabig.py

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


def test_two_groups_one_set_of_totals():
    with tr.ProofDir():
        feed = tr._as_feed(ws.collect_state(), NOW, current_nps=1e6, cum_usd=0.5, history=HIST,
                           cpu_pct=80.0)
    big = dict(feed, current_nps=3e6, cum_usd=1.5, vcpus=24, active_nodes=2)
    small = dict(feed, vcpus=8)
    pages = tr.render(
        {'now': NOW},                                              # nothing publishes
        {'now': NOW, 'ora': {'ORA-E5': small}},                    # small only
        {'now': NOW, 'ora': {'ORA-BIG': big}},                     # big only
        {'now': NOW, 'ora': {'ORA-E5': small, 'ORA-BIG': big}})    # both
    if pages is None:
        return
    nothing, only_small, only_big, both = pages

    assert nothing['status']['ora'] == 'ORA-SMALL: Offline' and nothing['status']['orb'] == 'ORA-BIG: Offline'
    assert nothing['status']['pills']['Ora'].endswith(' · 0/3 up (0 vCPUs)'), nothing['status']
    assert nothing['status']['pills']['Orb'].endswith(' · 0/1 up (0 vCPUs)'), nothing['status']
    assert only_small['status']['pills']['Ora'].endswith(' · 1/3 up (8 vCPUs)'), only_small['status']
    assert only_big['status']['pills']['Orb'].endswith(' · 1/1 up (24 vCPUs)'), only_big['status']
    assert only_big['status']['pills']['Ora'].endswith(' · 0/3 up (0 vCPUs)'), 'the big node is not counted in ORA-SMALL'
    # Both groups start off; each switches itself on once its own node is live, and stays on for the visit.
    assert not nothing['switches']['ora']['pill'] and not nothing['switches']['orb']['pill'], nothing['switches']
    assert only_small['switches']['ora']['pill'] and not only_small['switches']['orb']['pill'], only_small['switches']
    assert only_big['switches']['orb']['pill'], only_big['switches']
    assert only_big['status']['pills']['Orb'].endswith(' · 1/1 up (24 vCPUs)'), only_big['status']['pills']
    assert only_big['status']['pills']['Ora'] == 'ORA-SMALL: offline · 0/3 up (0 vCPUs)', only_big['status']['pills']
    assert only_big['status']['orb'].startswith('ORA-BIG: LIVE')

    # Together: both dots, and the page totals include both (1 + 3 M nodes/s, $0.5 + $1.5).
    assert both['status']['pills']['Ora'].endswith(' · 1/3 up (8 vCPUs)'), both['status']['pills']
    assert both['status']['pills']['Orb'].endswith(' · 1/1 up (24 vCPUs)'), both['status']['pills']
    assert both['kpi']['speed'] == '4.00M/s', both['kpi']
    # The work of the big node is listed with the Oracle tag.
    assert 'ORA-BIG' not in only_small['active']


def test_switch_wiring():
    html = _page_source()
    # A switch and a pill for each group, in the order ORA-SMALL, ORA-BIG. No cards.
    for prefix in ('Ora', 'Orb'):
        for el in (f'id="sw{prefix}"', f'id="pill{prefix}"'):
            assert el in html, el
    assert 'svc-card' not in html
    assert html.index('id="swOra"') < html.index('id="swOrb"') < html.index('id="swLocal"')
    assert "{ key: 'orb', prefix: 'Orb' }" in html
    # No id is used twice.
    ids = re.findall(r'\bid="([^"]+)"', html)
    dup = sorted({i for i in ids if ids.count(i) > 1})
    assert not dup, dup
    # The big node's feed is the one the burst script writes for BURST_GROUP=big.
    assert "tag: 'ORA-BIG', url: 'https://pisot-search-status-773643949985.s3.us-east-2.amazonaws.com/status_oci_big_1.json'" in html
    assert "const ORA_BIG_TAGS = new Set(['ORA-BIG'])" in html


if __name__ == '__main__':
    test_two_groups_one_set_of_totals()
    test_switch_wiring()
    print('[ok] ORA-SMALL and ORA-BIG: separate boxes, shared totals, switch wiring')
