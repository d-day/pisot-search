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

    named = ws._pieces_ddb({'ts': int(time.time()), 'ddb': {'actual': 100, 'table': 'pisot-pieces-2'}})
    assert named['table'] == 'pisot-pieces-2', named          # a table other than the default is named
    for bad in ('a b', '../x', 5, ''):
        assert 'table' not in ws._pieces_ddb({'ts': int(time.time()), 'ddb': {'table': bad}}), bad

    p_with = ws.pulse_payload({'updated_ts': TS, 'ddb': parsed}, 'status_aws_e1', 1, 1.0)
    assert p_with['ddb'] == parsed
    p_without = ws.pulse_payload({'updated_ts': TS}, 'status_aws_e1', 1, 1.0)
    assert 'ddb' not in p_without
    print('[ok] watch_status: _pieces_ddb and PULSE_FIELDS carry optional ddb')


def test_pill_sits_in_heatmap_header():
    with open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        page = f.read()
    head = page[page.index('<div class="heat-head">'):]
    head = head[:head.index('<aside class="jobs-panel')]
    assert page.count('id="ddbCap"') == 1
    assert 'id="ddbCap"' in head
    print('[ok] ddb pill: placed in heatmap header')


def test_visible_idle_without_ddb_and_defaults_safely():
    pages = tr.render(
        {'now': NOW, 'gcp': _feed()},
        {'now': NOW, 'gcp': _feed(ddb={})},
        {'now': NOW, 'gcp': _feed(), 'ddbStatus': {'actual': 400, 'max': 500, 'reason': 'active', 'ts': TS - 30}},
        {'now': NOW, 'gcp': _feed(), 'ddbStatus': {'actual': 25, 'max': 500, 'reason': 'already_base', 'ts': TS - 30}},
    )
    if pages is None:
        return
    absent, empty, idle_high, idle_base = (p['ddbCap'] for p in pages)
    assert not absent['hidden'], absent
    assert '1 · no data' in absent['html'] and 'unknown' in absent['title'], absent
    assert 'ddb-unk' in absent['cls'] and 'ddb-free' not in absent['cls'] and 'throttled' not in absent['cls'], absent
    assert absent['up'] is None and absent['down'] is None, absent      # size unknown: nowhere to go

    assert not empty['hidden'], empty
    assert '0 of 25' in empty['html'] and '/' not in empty['html'].split('</span>')[0].split('<span>')[-1], empty
    assert 'ddb-free' in empty['cls'] and 'throttled' not in empty['cls'], empty

    assert '0 of 400' in idle_high['html'] and 'ddb-max' in idle_high['cls'] and 'ddb-flame' in idle_high['html'], idle_high
    assert 'active' in idle_high['title'], idle_high

    assert '0 of 25' in idle_base['html'] and 'ddb-free' in idle_base['cls'], idle_base
    assert 'already_base' in idle_base['title'], idle_base
    print('[ok] ddb pill: honest no data when unknown, real status_ddb.json cap when idle')


def test_three_visual_tiers_and_of_wording():
    pages = tr.render(
        {'now': NOW, 'gcp': _feed(ddb={'actual': 25, 'max': 500, 'wanted_s': 14, 'paced_s': 0, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 200, 'max': 500, 'wanted_s': 155, 'paced_s': 0, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 500, 'max': 500, 'wanted_s': 420, 'paced_s': 5, 'sdk_retried': 2})},
    )
    if pages is None:
        return
    free, mid, mx = (p['ddbCap'] for p in pages)
    assert '14 of 25' in free['html'] and 'ddb-free' in free['cls'] and '<svg' in free['html'], free
    assert 'throttled' not in free['cls'] and 'ddb-flame' not in free['html'], free

    assert '155 of 200' in mid['html'] and 'ddb-mid' in mid['cls'] and '<svg' in mid['html'], mid
    assert 'throttled' not in mid['cls'] and 'ddb-flame' not in mid['html'], mid

    assert '420 of 500' in mx['html'] and 'ddb-max' in mx['cls'] and 'ddb-flame' in mx['html'], mx
    assert 'throttled' not in mx['cls'] and 'ddb-alert' not in mx['html'], mx
    assert mx['up'] is None and mx['down'] == 'Lower 500 → 100', mx
    print('[ok] ddb pill: three tiers (25 blue, 100-300 amber, 400-500 fiery + flame) and hard ceiling')


def test_throttling_triggers_on_demand_paced_or_retried():
    pages = tr.render(
        {'now': NOW, 'gcp': _feed(ddb={'actual': 25, 'max': 500, 'wanted_s': 40, 'paced_s': 0, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 100, 'max': 500, 'wanted_s': 80, 'paced_s': 5.0, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 100, 'max': 500, 'wanted_s': 80, 'paced_s': 0, 'sdk_retried': 1})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 200, 'max': 500, 'wanted_s': 150, 'paced_s': 2.5, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 500, 'max': 700, 'wanted_s': 560, 'paced_s': 0, 'sdk_retried': 0})},
        {'now': NOW, 'gcp': _feed(ddb={'actual': 600, 'max': 700, 'wanted_s': 690, 'paced_s': 0, 'sdk_retried': 0})},
    )
    if pages is None:
        return
    by_demand, by_paced, by_retry, mild, at_500, at_600 = (p['ddbCap'] for p in pages)
    for pill, expected in ((by_demand, '25 → 100'), (by_paced, '100 → 200'), (by_retry, '100 → 200'),
                           (at_500, '500 → 600'), (at_600, '600 → 700')):
        assert 'throttled' in pill['cls'], pill
        assert 'ddb-alert' in pill['html'], pill
        assert pill['up'] == 'Raise ' + expected and expected in pill['title'], pill
    assert 'throttled' not in mild['cls'] and 'ddb-mid' in mild['cls'], mild
    assert mild['up'] == 'Raise 200 → 300', mild      # raising is open below the maximum, short of capacity or not
    print('[ok] ddb pill: throttled alert scales paced threshold by node count (5*nodes)')


def test_on_fire_from_500():
    caps = (25, 300, 400, 499, 500, 600, 700)
    pages = tr.render(*({'now': NOW, 'gcp': _feed(ddb={'actual': c, 'max': 700, 'wanted_s': 10, 'paced_s': 0,
                                                       'sdk_retried': 0})} for c in caps))
    if pages is None:
        return
    pills = [p['ddbCap'] for p in pages]
    assert ['ddb-flame' in p['html'] for p in pills] == [False, False, True, True, True, True, True], pills
    assert ['ddb-peak' in p['cls'] for p in pills] == [False, False, False, False, True, True, True], pills
    print('[ok] ddb pill: flame icon from 400, on fire from 500')


def test_arrows_lead_up_a_step_and_down_to_100_or_25():
    def at(cap, wanted):
        return {'now': NOW, 'gcp': _feed(ddb={'actual': cap, 'max': 700, 'wanted_s': wanted, 'paced_s': 0, 'sdk_retried': 0})}
    want = ((500, 60, 'Lower 500 → 100', 'Raise 500 → 600'), (300, 0, 'Lower 300 → 25', 'Raise 300 → 400'),
            (100, 5, None, 'Raise 100 → 200'), (100, 0, 'Lower 100 → 25', 'Raise 100 → 200'),
            (300, 0.4, 'Lower 300 → 100', 'Raise 300 → 400'),       # shown as 0, but not zero
            (25, 0, None, 'Raise 25 → 100'), (700, 60, 'Lower 700 → 100', None))
    pages = tr.render(*(at(c, w) for c, w, _, _ in want),
                      {'now': NOW, 'gcp': _feed(), 'ddbStatus': {'actual': 400, 'max': 700, 'ts': TS - 30}},
                      dict(at(300, 212), ddbAim='down'), dict(at(300, 212), ddbAim='up'), dict(at(700, 212), ddbAim='up'))
    if pages is None:
        return
    pills = [p['ddbCap'] for p in pages]
    for pill, (cap, wanted, down, up) in zip(pills, want):
        assert (pill['down'], pill['up']) == (down, up), (cap, wanted, pill)
    idle, aim_down, aim_up, aim_none = pills[len(want):]
    assert (idle['down'], idle['up']) == ('Lower 400 → 25', 'Raise 400 → 500'), idle
    assert aim_down['aim'] == 'down' and 'Lower to 100' in aim_down['html'], aim_down
    assert aim_up['aim'] == 'up' and 'Raise to 400' in aim_up['html'], aim_up
    assert aim_none['aim'] is None and '212 of 700' in aim_none['html'], aim_none
    print('[ok] ddb pill: up one step, down to 100, to 25 only at zero demand; the aimed half says so')


def test_a_size_change_heard_from_the_relay_beats_the_older_status_file():
    """2026-12-31: a lowering confirmed on the phone left the desktop at 100 until the next 10-minute status file."""
    def at(ts, heard=None):
        s = {'now': NOW, 'gcp': _feed(), 'ddbStatus': {'actual': 100, 'max': 700, 'ts': ts}}
        return dict(s, ddbHeard=heard) if heard else s
    pages = tr.render(at(TS - 60), at(TS - 60, {'table': 'pisot-pieces', 'actual': 25, 'at': (TS - 30) * 1000}),
                      at(TS - 60, {'table': 'pisot-pieces', 'actual': 300, 'at': (TS - 50) * 1000}), at(TS - 10))
    if pages is None:
        return
    got = [p['ddbCap']['html'] for p in pages]
    for html, want in zip(got, ('0 of 100', '0 of 25', '0 of 25', '0 of 100')):   # an older message and a newer file
        assert want in html, (want, got)
    print('[ok] ddb pill: a change made elsewhere shows at once')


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


def test_second_table_has_its_own_pill():
    t1 = dict(_feed(ddb={'actual': 25, 'max': 500, 'wanted_s': 14, 'paced_s': 0, 'sdk_retried': 0}), host='gcs-c1')
    t2a = dict(_feed(ddb={'actual': 300, 'max': 500, 'wanted_s': 90, 'paced_s': 0, 'sdk_retried': 0,
                          'table': 'pisot-pieces-2'}), host='aws-e1')
    t2b = dict(_feed(ddb={'actual': 300, 'max': 500, 'wanted_s': 52, 'paced_s': 0, 'sdk_retried': 0,
                          'table': 'pisot-pieces-2'}), host='aws-e2')
    pages = tr.render({'now': NOW, 'gcp': t1, 'aws': {'AWS-E1': t2a, 'AWS-E2': t2b}})
    if pages is None:
        return
    one, two = pages[0]['ddbCap'], pages[0]['ddbCap2']
    assert '1 · 14 of 25' in one['html'] and '1 node' in one['title'] and 'pisot-pieces:' in one['title'], one
    assert not two['hidden'], two
    assert '2 · 142 of 300' in two['html'] and 'ddb-mid' in two['cls'], two
    assert '2 nodes' in two['title'] and 'pisot-pieces-2' in two['title'], two
    print('[ok] ddb pills: each table sums only the nodes that report it')


def test_second_pill_is_always_shown():
    pages = tr.render(
        {'now': NOW, 'gcp': _feed(ddb={'actual': 25, 'max': 500, 'wanted_s': 3})},
        {'now': NOW, 'gcp': _feed(), 'ddbStatus2': {'actual': 25, 'max': 500, 'reason': 'already_base', 'ts': TS - 30}},
        {'now': NOW, 'gcp': _feed(), 'ddbStatus2': {'actual': 300, 'max': 500, 'reason': 'active', 'ts': TS - 30}},
    )
    if pages is None:
        return
    alone, idle_base, idle_hot = (p['ddbCap2'] for p in pages)
    assert not alone['hidden'] and '2 · no data' in alone['html'] and 'unknown' in alone['title'], alone
    assert 'ddb-unk' in alone['cls'] and 'throttled' not in alone['cls'], alone
    assert not idle_base['hidden'] and '2 · 0 of 25' in idle_base['html'] and 'already_base' in idle_base['title'], idle_base
    assert not idle_hot['hidden'] and '2 · 0 of 300' in idle_hot['html'] and 'ddb-mid' in idle_hot['cls'], idle_hot
    # the first pill never reads the second table's status file
    assert '0 of 300' not in pages[2]['ddbCap']['html'], pages[2]['ddbCap']
    print('[ok] ddb pills: the second one shows from its own feed or status file, never the first table\'s')


def test_throttled_second_table_steps_up_itself():
    t2 = dict(_feed(ddb={'actual': 100, 'max': 500, 'wanted_s': 160, 'paced_s': 0, 'sdk_retried': 0,
                         'table': 'pisot-pieces-2'}), host='aws-e1')
    pages = tr.render({'now': NOW, 'gcp': _feed(ddb={'actual': 25, 'max': 500, 'wanted_s': 3}), 'aws': {'AWS-E1': t2}})
    if pages is None:
        return
    one, two = pages[0]['ddbCap'], pages[0]['ddbCap2']
    assert 'throttled' not in one['cls'], one      # the first table is fine; only the second is short
    assert 'throttled' in two['cls'] and two['up'] == 'Raise 100 → 200', two
    print('[ok] ddb pills: a short table raises its own alert, not its neighbour\'s')


def test_phone_link_waits_for_the_page():
    """The notice's link opens the page cold. Started inside the script, it met `relayUrl` and #ddbNote before
    they existed and the phone showed nothing."""
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs', 'dashboard.html'), encoding='utf-8').read()
    assert "addEventListener('DOMContentLoaded', ddbConfirmFromLink)" in src
    assert '\nddbConfirmFromLink();' not in src
    print('[ok] ddb lowering: the phone link starts once the page is parsed')


if __name__ == '__main__':
    for name, fn in sorted(globals().items()):
        if name.startswith('test_') and callable(fn):
            fn()
    print('all dashboard ddb cap checks passed')
