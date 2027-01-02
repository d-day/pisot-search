"""Dashboard safety: a provider that is up and running is never left hidden.

The Providers switches hide a provider's status pill. Hiding something that is running hides money being
spent, so the page switches it back on and warns: when its feed is live, or
when the (fresh) orchestrator file lists one of its nodes as running. Once the
provider has stopped, its switch works again.

Run: python3 analysis/test_dashboard_hidden.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
HTML = os.path.join(tr.REPO, 'docs', 'dashboard.html')
STORE = 'pisotDisabledProviders'


def _feed(**extra):
    base = {'updated_ms': NOW - 2000, 'updated_ts': (NOW - 2000) // 1000,
            'publish_interval_sec': 1, 'publish_period_sec': 1, 'vcpus': 32,
            'current_nps': 2e6, 'active_nodes': 3, 'cum_usd': 1.5, 'cpu_pct': 90.0,
            'completed_tasks': 1234, 'session_completed': 12, 'surv_done': 200956,
            'surv_active': 0, 'dead_pisots': 199000, 'valid_pisots': 0}
    base.update(extra)
    return base


def _orch(nodes, age_s=30, **extra):
    base = {'updated_ts': NOW // 1000 - age_s, 'host': 'orch-a1', 'check_interval_sec': 120,
            'watchdog': {'state': 'running', 'last_check_ts': NOW // 1000 - age_s},
            'nodes': nodes, 'spend_usd': 1.0, 'budget_usd': 80, 'alerts': []}
    base.update(extra)
    return base


def _each(*steps):
    """One fresh page per step (the page keeps its switches between steps)."""
    pages = []
    for step in steps:
        got = tr.render(step)
        if got is None:
            return None
        pages.append(got[0])
    return pages


def _shown(page, key):
    s = page['switches'][key]
    return s['on'], s['pill']


def test_running_provider_is_switched_back_on():
    stale = _feed(updated_ms=NOW - 3_600_000, updated_ts=(NOW - 3_600_000) // 1000)
    pages = _each(
        # nothing running: every switched-off provider stays hidden, silently
        {'now': NOW, 'disable': ['gcp', 'aws', 'ora', 'local']},
        # a stale feed is not "running"
        {'now': NOW, 'gcp': stale, 'disable': ['gcp']},
        # live feeds: the status pill and the switch come back
        {'now': NOW, 'gcp': _feed(), 'disable': ['gcp']},
        {'now': NOW, 'aws': {'AWS-E1': _feed()}, 'disable': ['aws']},
        {'now': NOW, 'ora': {'ORA-E5': _feed(vcpus=4)}, 'disable': ['ora']},
        {'now': NOW, 'local': _feed(), 'disable': ['local']})
    if pages is None:
        return
    idle, stale_page, gcp, aws, ora, local = pages

    for k in ('gcp', 'aws', 'ora', 'local'):
        assert _shown(idle, k) == (False, False), (k, idle['switches'])
    assert idle['warn']['html'] == '', idle['warn']
    assert STORE not in idle['stored'], 'nothing was unhidden, nothing is written down'
    assert _shown(stale_page, 'gcp') == (False, False) and stale_page['warn']['html'] == ''

    for page, key, text in ((gcp, 'gcp', '1/1 up (32 vCPUs)'),
                            (aws, 'aws', '1/3 up (32 vCPUs)'),
                            (ora, 'ora', '1/4 up (4 vCPUs)'),
                            (local, 'local', '1/1 up (32 vCPUs)')):
        assert _shown(page, key) == (True, True), (key, page['switches'])
        w = page['warn']
        assert 'hidden' not in w['cls'].split() and 'alarm' in w['cls'].split(), w
        name = key.upper()                                 # ORA, GCP, AWS, LOCAL
        assert f'{name} was hidden while running' in w['html'], w
        assert f'{name}: {text}' in w['html'], w
        assert 'data-dismiss-warn' in w['html'] and 'Switch it off again once it has stopped' in w['html']
        # remembered on this device, minus the provider that runs
        assert json.loads(page['stored'][STORE]) == [], page['stored']
    print('[ok] a switched-off provider with a live feed is switched on again, with a warning')


def test_only_the_running_one_comes_back():
    pages = _each({'now': NOW, 'gcp': _feed(), 'disable': ['gcp', 'aws', 'ora']})
    if pages is None:
        return
    page = pages[0]
    assert _shown(page, 'gcp') == (True, True), page['switches']
    assert _shown(page, 'aws') == (False, False) and _shown(page, 'ora') == (False, False)
    assert json.loads(page['stored'][STORE]) == ['aws', 'ora'], page['stored']
    assert 'AWS' not in page['warn']['html'] and 'ORA' not in page['warn']['html']
    assert page['status']['pills']['Gcp'].startswith('GCP: live · '), page['status']
    print('[ok] only the running provider comes back; the idle ones stay hidden')


def test_orchestrator_running_node_counts():
    node = {'name': 'oci-e5', 'provider': 'oci', 'state': 'running'}
    pages = _each(
        {'now': NOW, 'orch': _orch([node]), 'disable': ['ora']},
        # no feed yet, but the orchestrator says the node is running
        {'now': NOW, 'orch': _orch([dict(node, state='stopped', hold='parked')]), 'disable': ['ora']},
        # a file this old proves nothing
        {'now': NOW, 'orch': _orch([node], age_s=3600), 'disable': ['ora']},
        {'now': NOW, 'orch': _orch([dict(node, provider='aws', name='aws-east1')]), 'disable': ['ora']})
    if pages is None:
        return
    running, stopped, old, other = pages
    assert _shown(running, 'ora') == (True, True), running['switches']
    assert 'ORA: the orchestrator lists it as running' in running['warn']['html'], running['warn']
    for page in (stopped, old, other):
        assert _shown(page, 'ora') == (False, False), page['switches']
        assert page['warn']['html'] == ''
    print('[ok] a running node in a fresh orchestrator file also switches its provider on')


def test_any_oracle_node_switches_ora_back_on():
    """One ORA switch covers every Oracle node: a small one, the 12-OCPU E5 one, a flex one."""
    nodes = {'small': {'name': 'oci-e5-ad1', 'provider': 'oci', 'state': 'running'},
             'e5_12': {'name': 'oci-big-1', 'provider': 'oci', 'state': 'running'},
             'flex': {'name': 'oci-flex-1', 'provider': 'oci', 'state': 'running'}}
    off = ['ora']
    pages = _each(
        # a live feed of the 12-OCPU E5 node brings ORA back, with the one ORA count
        {'now': NOW, 'ora': {'ORA-E5-12': _feed(vcpus=24)}, 'disable': off},
        {'now': NOW, 'orch': _orch([nodes['small']]), 'disable': off},
        {'now': NOW, 'orch': _orch([nodes['e5_12']]), 'disable': off},
        {'now': NOW, 'orch': _orch([nodes['flex']]), 'disable': off},
        {'now': NOW, 'orch': _orch([dict(nodes['e5_12'], state='stopped')]), 'disable': off},
        # hidden by an earlier visit, then a node runs: back on, quietly
        {'now': NOW, 'orch': _orch([nodes['e5_12']]), 'saved': ['ora']})
    if pages is None:
        return
    live, by_small, by_e5_12, by_flex, stopped, saved = pages
    assert _shown(live, 'ora') == (True, True), live['switches']
    assert 'ORA was hidden while running' in live['warn']['html'], live['warn']
    assert 'ORA: 1/4 up (24 vCPUs)' in live['warn']['html'], live['warn']
    for page in (by_small, by_e5_12, by_flex):
        assert _shown(page, 'ora') == (True, True), page['switches']
        assert 'ORA: the orchestrator lists it as running' in page['warn']['html'], page['warn']
    assert _shown(stopped, 'ora') == (False, False) and stopped['warn']['html'] == ''
    assert _shown(saved, 'ora') == (True, True) and saved['warn']['html'] == '', saved
    print('[ok] a running Oracle node of any kind switches ORA back on')


def test_switch_off_while_running_snaps_back_and_works_when_stopped():
    pages = tr.render(
        {'now': NOW, 'gcp': _feed()},
        # the user switches GCP off while it runs
        {'now': NOW + 1000, 'gcp': _feed(updated_ms=NOW - 1000), 'disable': ['gcp']},
        # GCP stopped (feed old), the user switches it off again
        {'now': NOW + 3_600_000, 'gcp': _feed(), 'disable': ['gcp']})
    if pages is None:
        return
    up, snapped, down = pages
    assert _shown(up, 'gcp') == (True, True) and up['warn']['html'] == ''
    assert _shown(snapped, 'gcp') == (True, True) and 'GCP was hidden while running' in snapped['warn']['html']
    assert _shown(down, 'gcp') == (False, False), down['switches']
    print('[ok] while it runs the switch snaps back; once it has stopped it can be hidden')


def test_url_override_is_not_written_down_and_dismiss_exists():
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    # ?disable=... is for one visit: unhiding must not write it to localStorage
    shipped = html + open(os.path.join(tr.REPO, 'docs', 'dashboard', 'pills.js'), encoding='utf-8').read()
    assert "if (params.get('disable') == null) {" in shipped
    # the banner is hidden until a provider is switched back on
    assert '<div id="hiddenWarn" class="found-banner alarm hidden" role="alert"></div>' in html
    assert 'hiddenWarnings.clear()' in html and 'data-dismiss-warn' in html
    # the banner sits with the other banners, above the provider switches
    assert html.index('id="hiddenWarn"') < html.index('id="providerSwitches"')
    print('[ok] URL override not persisted; the warning can be dismissed')


if __name__ == '__main__':
    test_running_provider_is_switched_back_on()
    test_only_the_running_one_comes_back()
    test_orchestrator_running_node_counts()
    test_any_oracle_node_switches_ora_back_on()
    test_switch_off_while_running_snaps_back_and_works_when_stopped()
    test_url_override_is_not_written_down_and_dismiss_exists()
    print('all hidden-provider safety checks passed')
