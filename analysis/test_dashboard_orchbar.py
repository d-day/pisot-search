"""The orchestrator bar's Nodes expansion and refresh button.

The expanded rows come only from the status_orchestrator.json feed, never from
the fleet plan, so the Oracle small group and the big node (which cannot exist
at once) can never both be listed. A provider switched off above hides its
rows here too. Copy buttons copy a complete ops command, and only where one
would run as pasted: the ops scripts take a cluster-file name, so the oci-*
burst nodes, which have none, get no button.

Run: python3 analysis/test_dashboard_orchbar.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW

NODES = [
    {'name': 'gcs-cent1', 'provider': 'gcp', 'state': 'stopped', 'hold': 'stopped by stop.sh'},
    {'name': 'aws-east1', 'provider': 'aws', 'state': 'stopped', 'hold': 'stopped by stop.sh',
     'mode': 'watch'},
    {'name': 'aws-east2', 'provider': 'aws', 'state': 'running'},
    {'name': 'oci-e5-ad1', 'provider': 'oci', 'state': 'stopped', 'hold': 'created held'},
    {'name': 'oci-e3-ad2', 'provider': 'oci', 'state': 'running'},
    {'name': 'local-pc', 'provider': 'local', 'state': 'stopped'},
]


def _orch(nodes=NODES, age_s=30, **extra):
    base = {'updated_ts': NOW // 1000 - age_s, 'host': 'oci-free-a1',
            'shape': 'VM.Standard.A1.Flex 2c/12GB', 'check_interval_sec': 120,
            'watchdog': {'state': 'running', 'last_check_ts': NOW // 1000 - age_s},
            'nodes': nodes, 'spend_usd': 1.25, 'budget_usd': 80, 'alerts': []}
    base.update(extra)
    return base


def test_expand_rows_come_from_the_feed_only():
    pages = tr.render(
        {'now': NOW, 'orch': _orch()},
        {'now': NOW, 'orch': _orch(), 'orchClick': 'expand'},
        {'now': NOW + 1000, 'orch': _orch()},          # a re-render a second later
        {'now': NOW + 2000, 'orch': _orch(), 'orchClick': 'expand'})
    if pages is None:
        return
    closed, opened, again, reclosed = pages

    # Collapsed: the one line, exactly as before, with the buttons beside it.
    assert closed['orch']['cls'] == ['live'], closed['orch']
    assert not closed['orch']['nodesShown'] and closed['orch']['expandAria'] == 'false'
    assert closed['orch']['expandText'] == 'Nodes ▾' and not closed['orch']['expandDisabled']
    for bit in ('oci-free-a1', 'watchdog <b>running</b>', 'nodes <b>2</b> up / 6', '3 parked'):
        assert bit in closed['orch']['html'], (bit, closed['orch']['html'])

    # Expanded: one row per feed node, provider tag, state and parked reason.
    rows = opened['orch']['nodes']
    assert opened['orch']['nodesShown'] and opened['orch']['expandAria'] == 'true'
    assert opened['orch']['expandText'] == 'Nodes ▴'
    for name in ('gcs-cent1', 'aws-east1', 'aws-east2', 'oci-e5-ad1', 'oci-e3-ad2', 'local-pc'):
        assert name in rows, (name, rows)
    # Nothing from the fleet plan leaks in: no big node beside the small group.
    assert 'oci-big-1' not in rows and 'oci-s3-ad1' not in rows, rows
    assert 'ORA-SMALL' in rows and 'watch-only' in rows, rows
    assert 'parked: stopped by stop.sh' in rows and 'parked: created held' in rows, rows
    assert 'not parked' in rows, rows

    # Copy buttons only where the command runs as pasted, cluster file and all.
    assert 'data-copy="bash cluster/ops/start.sh gcp-central"' in rows, rows
    assert 'data-copy="bash cluster/ops/start.sh aws-east1"' in rows, rows
    assert 'start.sh gcs-cent1' not in rows, 'node name is not the cluster file'
    assert 'start.sh oci-e5-ad1' not in rows and 'no cluster file' in rows, rows
    assert rows.count('orch-copy') == 2, rows  # running and unparked nodes get none
    assert 'ops/stop.sh' not in rows and 'ops/release.sh' not in rows, rows

    # The expansion survives the next render, and the button closes it again.
    assert again['orch']['nodesShown'] and again['orch']['nodes'] == rows, again['orch']
    assert not reclosed['orch']['nodesShown'] and reclosed['orch']['expandAria'] == 'false'
    print('[ok] expand: feed rows only, parked reasons, copy only with a cluster file; '
          'survives re-render, closes again')


def test_provider_switches_hide_rows():
    big = {'name': 'oci-big-1', 'provider': 'oci', 'state': 'stopped', 'hold': 'stopped by stop.sh'}
    # Stopped Oracle nodes: a running one would be switched back on for safety,
    # which test_dashboard_hidden.py already covers.
    stopped = [dict(n, state='stopped') if n['provider'] == 'oci' else n for n in NODES]
    pages = tr.render(
        {'now': NOW, 'orch': _orch(stopped + [big]), 'disable': ['ora', 'orb'],
         'orchClick': 'expand'})
    if pages is None:
        return
    rows = pages[0]['orch']['nodes']
    assert 'oci-e5-ad1' not in rows and 'oci-e3-ad2' not in rows, rows
    assert 'oci-big-1' not in rows, rows
    assert '3 nodes hidden by the provider switches' in rows, rows
    assert 'gcs-cent1' in rows and 'aws-east1' in rows, rows

    # The Oracle config switches the other group off; its rows stay hidden too,
    # even if a stale feed still lists the big node.
    pages = tr.render(
        {'now': NOW, 'orch': _orch(stopped + [big]),
         'oraconfig': {'group': 'small', 'nodes': ['oci-e5-ad1'], 'updated_ts': NOW // 1000},
         'orchClick': 'expand'})
    if pages is None:
        return
    rows = pages[0]['orch']['nodes']
    assert 'oci-e5-ad1' in rows and 'oci-big-1' not in rows, rows
    assert '1 node hidden by the provider switches' in rows, rows
    print('[ok] provider switches and the Oracle config hide their rows in the expansion')


def test_states_and_refresh():
    pages = tr.render(
        {'now': NOW},                                                            # no feed
        {'now': NOW, 'orch': _orch(age_s=3600)},                                 # stale
        {'now': NOW, 'orch': _orch(alerts=['aws-east1: 3 failed starts'])},      # alert
        {'now': NOW, 'orch': _orch(), 'orchClick': 'refresh'})
    if pages is None:
        return
    unset, stale, alert, refreshed = pages

    assert unset['orch']['html'].startswith('not set up'), unset['orch']
    assert unset['orch']['cls'] == [] and not unset['orch']['nodesShown']
    assert unset['orch']['expandDisabled'], 'nothing to expand without a feed'
    assert not unset['orch']['refreshDisabled'], 'refresh stays live to retry the fetch'

    assert stale['orch']['cls'] == ['stale'] and 'feed 1.00h old' in stale['orch']['html'], stale['orch']
    assert alert['orch']['cls'] == ['alert'] and '1 alert' in alert['orch']['html'], alert['orch']
    assert 'aws-east1: 3 failed starts' in alert['orch']['html'], 'alert text is in the tooltip'

    assert any(u.endswith('/status_orchestrator.json') for u in refreshed['orch']['fetches']), \
        refreshed['orch']['fetches']
    print('[ok] not set up / stale / alert render as before; refresh refetches the feed')


if __name__ == '__main__':
    test_expand_rows_come_from_the_feed_only()
    test_provider_switches_hide_rows()
    test_states_and_refresh()
    print('all orchestrator bar checks passed')
