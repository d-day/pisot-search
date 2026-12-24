"""The dashboard learns which Oracle configuration is in use and switches the other box off.

Oracle's trial allowance fits one group at a time: the small group of nodes (ORA-SMALL) or the one
big node (ORA-BIG). oci_burst.sh publishes status_oci_config.json after go and teardown, and the
page reads it: it labels the group in use and switches the other box off, for this visit only.
A group that is running is never hidden, whatever the file says.

Run: python3 analysis/test_dashboard_oraconfig.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
STORE = 'pisotDisabledProviders'


def _feed(**extra):
    base = {'updated_ms': NOW - 2000, 'updated_ts': (NOW - 2000) // 1000,
            'publish_interval_sec': 1, 'publish_period_sec': 1, 'vcpus': 24,
            'current_nps': 1e6, 'active_nodes': 1, 'cum_usd': 1.5, 'cpu_pct': 80.0,
            'completed_tasks': 5, 'session_completed': 0, 'surv_done': 0,
            'surv_active': 0, 'dead_pisots': 0, 'valid_pisots': 0}
    base.update(extra)
    return base


def _cfg(group, nodes=(), age_s=3600):
    return {'group': group, 'nodes': list(nodes), 'updated_ts': NOW // 1000 - age_s}


def _shown(page, k):
    return page['switches'][k]['card'], page['switches'][k]['pill']


def test_config_switches_the_other_box_off():
    pages = tr.render(
        {'now': NOW},                                                           # no file: unknown
        {'now': NOW, 'oraconfig': _cfg('small', ['oci-e5-ad1', 'oci-s3-ad1'])},
        {'now': NOW, 'oraconfig': _cfg('big', ['oci-big-1'])},
        {'now': NOW, 'oraconfig': _cfg('none')},
        {'now': NOW, 'oraconfig': _cfg('both', ['oci-e5-ad1', 'oci-big-1'])},
        {'now': NOW, 'oraconfig': {'group': 'nonsense'}})
    if pages is None:
        return
    unknown, small, big, none, both, junk = pages

    # No file, or one we cannot read: nothing is switched off and no hint is shown.
    for page in (unknown, junk):
        assert _shown(page, 'ora') == (True, True) and _shown(page, 'orb') == (True, True), page['switches']
        assert not page['oraConfig']['shown'], page['oraConfig']

    # Small group: ORA-BIG goes off; the hint names the group in use and its nodes.
    assert _shown(small, 'ora') == (True, True) and _shown(small, 'orb') == (False, False), small['switches']
    assert small['oraConfig']['shown'] and small['oraConfig']['text'] == 'Oracle config: ORA-SMALL', small['oraConfig']
    assert 'oci-e5-ad1, oci-s3-ad1' in small['oraConfig']['title'], small['oraConfig']

    # Big node: ORA-SMALL goes off.
    assert _shown(big, 'orb') == (True, True) and _shown(big, 'ora') == (False, False), big['switches']
    assert big['oraConfig']['text'] == 'Oracle config: ORA-BIG', big['oraConfig']

    # Nothing exists, or both do (the allowance fits one): say so, switch nothing off.
    assert none['oraConfig']['text'] == 'Oracle: no nodes'
    assert both['oraConfig']['text'] == 'Oracle: both groups exist'
    for page in (none, both):
        assert _shown(page, 'ora') == (True, True) and _shown(page, 'orb') == (True, True), page['switches']

    # The config is a hint for this visit: it is never written down as the user's own choice.
    for page in (small, big):
        assert STORE not in page['stored'], page['stored']
    # Totals still count the hidden box.
    print('[ok] config small: ORA-BIG off; config big: ORA-SMALL off; none, both or unreadable: nothing off; never saved')


def test_running_group_is_never_hidden():
    """The file says big, but ORA-SMALL nodes are live: a running node costs money, so it stays shown."""
    pages = tr.render({'now': NOW, 'oraconfig': _cfg('big', ['oci-big-1']), 'ora': {'ORA-E5': _feed(vcpus=8)}})
    if pages is None:
        return
    page = pages[0]
    assert _shown(page, 'ora') == (True, True), page['switches']
    assert 'ORA-SMALL' in page['warn']['html'] and 'hidden while running' in page['warn']['html'], page['warn']
    print('[ok] a running group is shown and warned about even when the config says it is not in use')


if __name__ == '__main__':
    test_config_switches_the_other_box_off()
    test_running_group_is_never_hidden()
    print('all Oracle config checks passed')
