"""Dashboard safety: a provider that is up and running is never left hidden.

The Providers switches hide a provider's card and status pill (its node pills
sit inside the card). Hiding something that is running hides money being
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
    return s['on'], s['card'], s['pill']


def test_running_provider_is_switched_back_on():
    stale = _feed(updated_ms=NOW - 3_600_000, updated_ts=(NOW - 3_600_000) // 1000)
    pages = _each(
        # nothing running: every switched-off provider stays hidden, silently
        {'now': NOW, 'disable': ['gcp', 'aws', 'ora', 'local']},
        # a stale feed is not "running"
        {'now': NOW, 'gcp': stale, 'disable': ['gcp']},
        # live feeds: the status pill, the card and the switch come back
        {'now': NOW, 'gcp': _feed(), 'disable': ['gcp']},
        {'now': NOW, 'aws': {'AWS-E1': _feed()}, 'disable': ['aws']},
        {'now': NOW, 'ora': {'ORA-E5': _feed(vcpus=4)}, 'disable': ['ora']},
        {'now': NOW, 'local': _feed(), 'disable': ['local']})
    if pages is None:
        return
    idle, stale_page, gcp, aws, ora, local = pages

    for k in ('gcp', 'aws', 'ora', 'local'):
        assert _shown(idle, k) == (False, False, False), (k, idle['switches'])
    assert idle['warn']['html'] == '', idle['warn']
    assert STORE not in idle['stored'], 'nothing was unhidden, nothing is written down'
    assert _shown(stale_page, 'gcp') == (False, False, False) and stale_page['warn']['html'] == ''

    for page, key, text in ((gcp, 'gcp', '1 of 1 running (32 vCPUs)'),
                            (aws, 'aws', '1 of 3 running (32 vCPUs)'),
                            (ora, 'ora', '1 of 3 running (4 vCPUs)'),
                            (local, 'local', '1 of 1 running (32 vCPUs)')):
        assert _shown(page, key) == (True, True, True), (key, page['switches'])
        w = page['warn']
        assert 'hidden' not in w['cls'].split() and 'alarm' in w['cls'].split(), w
        name = {'ora': 'ORA-SMALL'}.get(key, key.upper())  # the Oracle small group is called ORA-SMALL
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
    assert _shown(page, 'gcp') == (True, True, True), page['switches']
    assert _shown(page, 'aws') == (False, False, False) and _shown(page, 'ora') == (False, False, False)
    assert json.loads(page['stored'][STORE]) == ['aws', 'ora'], page['stored']
    assert 'AWS' not in page['warn']['html'] and 'ORA' not in page['warn']['html']
    assert 'GCP: ' in page['status']['host'] and 'AWS:' not in page['status']['host'], page['status']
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
    assert _shown(running, 'ora') == (True, True, True), running['switches']
    assert 'ORA-SMALL: the orchestrator lists it as running' in running['warn']['html'], running['warn']
    for page in (stopped, old, other):
        assert _shown(page, 'ora') == (False, False, False), page['switches']
        assert page['warn']['html'] == ''
    print('[ok] a running node in a fresh orchestrator file also switches its provider on')


def test_the_big_oracle_node_is_covered_too():
    big = {'name': 'oci-big-1', 'provider': 'oci', 'state': 'running'}
    small = {'name': 'oci-e5-ad1', 'provider': 'oci', 'state': 'running'}
    pages = _each(
        # a live ORA-BIG feed brings ORA-BIG back, not ORA-SMALL
        {'now': NOW, 'ora': {'ORA-BIG': _feed(vcpus=24)}, 'disable': ['ora', 'orb']},
        # the orchestrator names the node: oci-big-<n> is the big group, any other oci node the small one
        {'now': NOW, 'orch': _orch([big]), 'disable': ['ora', 'orb']},
        {'now': NOW, 'orch': _orch([small]), 'disable': ['ora', 'orb']},
        {'now': NOW, 'orch': _orch([dict(big, state='stopped')]), 'disable': ['ora', 'orb']})
    if pages is None:
        return
    live, by_big, by_small, stopped = pages
    assert _shown(live, 'orb') == (True, True, True) and _shown(live, 'ora') == (False, False, False), live['switches']
    assert 'ORA-BIG was hidden while running' in live['warn']['html'], live['warn']
    assert 'ORA-BIG: 1 of 1 running (24 vCPUs)' in live['warn']['html'], live['warn']
    assert _shown(by_big, 'orb') == (True, True, True) and _shown(by_big, 'ora') == (False, False, False)
    assert _shown(by_small, 'ora') == (True, True, True) and _shown(by_small, 'orb') == (False, False, False)
    assert _shown(stopped, 'orb') == (False, False, False) and stopped['warn']['html'] == ''
    print('[ok] ORA-BIG is switched back on while it runs, and the orchestrator tells the groups apart')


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
    assert _shown(up, 'gcp') == (True, True, True) and up['warn']['html'] == ''
    assert _shown(snapped, 'gcp') == (True, True, True) and 'GCP was hidden while running' in snapped['warn']['html']
    assert _shown(down, 'gcp') == (False, False, False), down['switches']
    print('[ok] while it runs the switch snaps back; once it has stopped it can be hidden')


def test_url_override_is_not_written_down_and_dismiss_exists():
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    # ?disable=... is for one visit: unhiding must not write it to localStorage
    assert "if (params.get('disable') == null) {" in html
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
    test_the_big_oracle_node_is_covered_too()
    test_switch_off_while_running_snaps_back_and_works_when_stopped()
    test_url_override_is_not_written_down_and_dismiss_exists()
    print('all hidden-provider safety checks passed')
