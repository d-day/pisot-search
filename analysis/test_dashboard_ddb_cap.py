"""Dashboard <demand> of <cap> DynamoDB capacity pill and 1 s pulse plumbing.

Run: python3 analysis/test_dashboard_ddb_cap.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
PIPE = os.path.join(REPO, 'muse-resume', 'pipeline')
sys.path.insert(0, HERE)
sys.path.insert(0, PIPE)

import test_test_runs as tr  # noqa: E402
import watch_status as ws  # noqa: E402

NOW = tr.NOW
TS = NOW // 1000


def _feed(ddb=None, ts=TS, ms=None):
    d = {'updated_ts': ts, 'updated_ms': ms if ms is not None else ts * 1000,
         'host': 'aws-e1', 'vcpus': 4, 'publish_interval_sec': 30}
    if ddb is not None:
        d['ddb'] = ddb
    return d


def test_watch_status_pieces_ddb_and_pulse():
    assert 'ddb' in ws.PULSE_FIELDS
    assert ws._pieces_ddb({'ts': int(time.time())}) is None
    assert ws._pieces_ddb({'ts': int(time.time()), 'ddb': 'bad'}) is None

    parsed = ws._pieces_ddb({
        'ts': int(time.time()),
        'ddb': {'actual': 100, 'max': 200, 'wanted_s': 134.56, 'paced_s': 2.34, 'sdk_retried': 3},
    })
    assert parsed == {
        'actual': 100, 'max': 200, 'wanted_s': 134.6, 'paced_s': 2.3, 'sdk_retried': 3,
    }, parsed

    defaults = ws._pieces_ddb({'ts': int(time.time()), 'ddb': {}})
    assert defaults == {
        'actual': 25, 'max': 200, 'wanted_s': 0.0, 'paced_s': 0.0, 'sdk_retried': 0,
    }, defaults

    p_with = ws.pulse_payload({'updated_ts': TS, 'ddb': parsed}, 'status_aws_e1', 1, 1.0)
    assert p_with['ddb'] == parsed
    p_without = ws.pulse_payload({'updated_ts': TS}, 'status_aws_e1', 1, 1.0)
    assert 'ddb' not in p_without
    print('[ok] watch_status: _pieces_ddb and PULSE_FIELDS carry optional ddb')


def test_pill_sits_left_of_fable_in_heatmap_header():
    with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        page = f.read()
    head = page[page.index('<div class="heat-head">'):]
    head = head[:head.index('Exclusion explorer')]
    assert page.count('id="ddbCap"') == 1
    assert head.index('id="ddbCap"') < head.index('id="fableFuel"')
    print('[ok] ddb pill: placed directly left of fableFuel in heatmap header')


def test_visible_idle_without_ddb_and_defaults_safely():
    pages = tr.render(
        {'now': NOW, 'gcp': _feed()},
        {'now': NOW, 'gcp': _feed(ddb={})},
    )
    if pages is None:
        return
    absent, empty = pages[0]['ddbCap'], pages[1]['ddbCap']
    for pill in (absent, empty):
        assert not pill['hidden'], pill
        assert '0 of 25' in pill['html'] and '/' not in pill['html'].split('</span>')[0].split('<span>')[-1], pill
        assert 'ddb-free' in pill['cls'] and 'throttled' not in pill['cls'], pill
        assert pill['role'] == 'status', pill
    print('[ok] ddb pill: always visible, defaults safely to 0 of 25 calm blue when idle')


def test_three_visual_tiers_and_of_wording():
    pages = tr.render(
        {'now': NOW, 'gcp': _feed(ddb={'actual': 25, 'max': 200, 'wanted_s': 14, 'paced_s': 0, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 100, 'max': 200, 'wanted_s': 55, 'paced_s': 0, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 200, 'max': 200, 'wanted_s': 165, 'paced_s': 5, 'sdk_retried': 2})},
    )
    if pages is None:
        return
    free, mid, mx = (p['ddbCap'] for p in pages)
    assert '14 of 25' in free['html'] and 'ddb-free' in free['cls'] and '<svg' in free['html'], free
    assert 'throttled' not in free['cls'] and 'ddb-flame' not in free['html'], free

    assert '55 of 100' in mid['html'] and 'ddb-mid' in mid['cls'] and '<svg' in mid['html'], mid
    assert 'throttled' not in mid['cls'] and 'ddb-flame' not in mid['html'], mid

    assert '165 of 200' in mx['html'] and 'ddb-max' in mx['cls'] and 'ddb-flame' in mx['html'], mx
    assert 'throttled' not in mx['cls'] and 'ddb-alert' not in mx['html'], mx
    assert mx['role'] == 'status', mx
    print('[ok] ddb pill: three tiers (25 blue, 100 amber, 200 fiery + flame) and hard ceiling')


def test_throttling_triggers_on_demand_paced_or_retried():
    pages = tr.render(
        {'now': NOW, 'gcp': _feed(ddb={'actual': 25, 'max': 200, 'wanted_s': 40, 'paced_s': 0, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 100, 'max': 200, 'wanted_s': 80, 'paced_s': 2.0, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 100, 'max': 200, 'wanted_s': 80, 'paced_s': 0, 'sdk_retried': 1})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 25, 'max': 200, 'wanted_s': 14, 'paced_s': 0.5, 'sdk_retried': 0})},
    )
    if pages is None:
        return
    by_demand, by_paced, by_retry, mild = (p['ddbCap'] for p in pages)
    for pill, expected in ((by_demand, '25 → 100'), (by_paced, '100 → 200'), (by_retry, '100 → 200')):
        assert 'throttled' in pill['cls'], pill
        assert 'ddb-alert' in pill['html'] and 'ddb-up' in pill['html'], pill
        assert pill['role'] == 'button', pill
        assert expected in pill['title'], pill
    assert 'throttled' not in mild['cls'] and 'ddb-free' in mild['cls'], mild
    assert mild['role'] == 'status', mild
    print('[ok] ddb pill: throttled alert + step-up action for demand, paced_s>=2, and sdk_retried (ignores mild pacing)')


def test_pulse_updates_ddb_pill():
    full = _feed(ddb={'actual': 25, 'max': 200, 'wanted_s': 10, 'paced_s': 0, 'sdk_retried': 0}, ts=TS - 20)
    pulse = _feed(ddb={'actual': 100, 'max': 200, 'wanted_s': 130, 'paced_s': 0.5, 'sdk_retried': 0}, ts=TS)
    pages = tr.render({'now': NOW, 'gcp': full, 'pulse': pulse})
    if pages is None:
        return
    pill = pages[0]['ddbCap']
    assert '130 of 100' in pill['html'] and 'ddb-mid' in pill['cls'] and 'throttled' in pill['cls'], pill
    print('[ok] ddb pill: 1 s pulse overrides stale full feed ddb state')


def test_sums_live_nodes_and_skips_stale():
    a = dict(_feed(ddb={'actual': 100, 'max': 200, 'wanted_s': 40.2, 'paced_s': 0.5, 'sdk_retried': 0}, ts=TS), host='aws-e1')
    b = dict(_feed(ddb={'actual': 100, 'max': 200, 'wanted_s': 34.4, 'paced_s': 0.4, 'sdk_retried': 0}, ts=TS), host='aws-e2')
    c = dict(_feed(ddb={'actual': 100, 'max': 200, 'wanted_s': 28.0, 'paced_s': 0.2, 'sdk_retried': 0}, ts=TS), host='gcs-c1')
    stale = dict(_feed(ddb={'actual': 25, 'max': 200, 'wanted_s': 50.0, 'paced_s': 9.0, 'sdk_retried': 1}, ts=TS - 120), host='oci-old')
    pages = tr.render({'now': NOW, 'gcp': c, 'aws': {'AWS-E1': a, 'AWS-E2': b, 'OCI-OLD': stale}})
    if pages is None:
        return
    pill = pages[0]['ddbCap']
    assert '103 of 100' in pill['html'] and 'throttled' in pill['cls'], pill
    assert '3 nodes' in pill['title'], pill
    print('[ok] ddb pill: sums wanted_s/paced_s across live nodes and ignores stale feeds')


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
    print('all dashboard ddb cap checks passed')
