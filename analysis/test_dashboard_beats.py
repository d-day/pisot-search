"""The heartbeat beats from any source that drives the system, and each live dot pulses like it.

The ring at the top of the page beats whenever a node's feed or the orchestrator's file publishes
something newer than it has shown. Each provider dot (the corner dot on G, A, OS, OB, L), each node chip
and the orchestrator bar's dot pulses the same way, but only on its own feed's publishes and only while
that feed is live. A pulse lasts 0.9 s and the page redraws about once a second, so a redraw part-way
through carries the pulse on from where it had got to (a negative `--beat-delay`).

Run: python3 analysis/test_dashboard_beats.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402

NOW = tr.NOW


def _feed(at_ms, **extra):
    base = {'updated_ms': at_ms, 'updated_ts': at_ms // 1000,
            'publish_interval_sec': 1, 'publish_period_sec': 1, 'vcpus': 32,
            'current_nps': 1e6, 'active_nodes': 1, 'cum_usd': 1.5, 'cpu_pct': 50.0,
            'completed_tasks': 5, 'session_completed': 0, 'surv_done': 0,
            'surv_active': 0, 'dead_pisots': 0, 'valid_pisots': 0}
    base.update(extra)
    return base


def _orch(now_ms, age_s=5, every=120):
    return {'updated_ts': now_ms // 1000 - age_s, 'host': 'oci-free-micro',
            'check_interval_sec': every,
            'watchdog': {'state': 'running', 'last_check_ts': now_ms // 1000 - age_s},
            'nodes': [{'name': 'aws-east1', 'provider': 'aws', 'state': 'stopped', 'hold': 'stopped'}],
            'alerts': []}


def test_a_node_feed_beats_the_ring_and_its_own_dots():
    pages = tr.render(
        {'now': NOW, 'beats': True, 'gcp': _feed(NOW - 300)},
        {'now': NOW + 400, 'beats': True, 'gcp': _feed(NOW - 300)},         # a redraw, nothing newer published
        {'now': NOW + 1000, 'beats': True, 'gcp': _feed(NOW - 300)},        # the pulse is over
        {'now': NOW + 1500, 'beats': True, 'gcp': _feed(NOW + 1400)})       # a newer publish
    if pages is None:
        return
    first, redraw, over, next_ = pages

    assert first['beat']['ring'] is True, first['beat']
    g = first['beat']['dots']['Gcp']
    assert g['beat'] is True and g['delay'] == '-0ms', g
    assert 'dot live beat' in first['cards']['gcp']['NodesRow'], first['cards']['gcp']['NodesRow']
    assert '--beat-delay:-0ms' in first['cards']['gcp']['NodesRow']
    for k in ('Aws', 'Ora', 'Orb', 'Local'):       # no feed there: nothing pulses
        assert first['beat']['dots'][k]['beat'] is False, (k, first['beat']['dots'][k])

    # Redrawn 0.4 s later with nothing new: the ring stays quiet, the dot's pulse carries on from 0.4 s.
    assert redraw['beat']['ring'] is False, redraw['beat']
    assert redraw['beat']['dots']['Gcp']['delay'] == '-400ms', redraw['beat']['dots']['Gcp']
    assert '--beat-delay:-400ms' in redraw['cards']['gcp']['NodesRow']

    # A second on, the pulse has finished: a live dot is steady green again.
    assert over['beat']['dots']['Gcp']['beat'] is False, over['beat']['dots']['Gcp']
    assert 'beat' not in over['cards']['gcp']['NodesRow'], over['cards']['gcp']['NodesRow']
    assert 'dot live' in over['cards']['gcp']['NodesRow']

    # A newer publish starts it again from the start.
    assert next_['beat']['ring'] is True
    assert next_['beat']['dots']['Gcp']['delay'] == '-0ms', next_['beat']['dots']['Gcp']
    assert next_['beat']['dots']['Gcp']['beat'] is True
    print('[ok] a node feed beats the ring and its own dots')


def test_a_stale_feed_does_not_pulse():
    pages = tr.render({'now': NOW, 'beats': True, 'gcp': _feed(NOW - 3_600_000)})
    if pages is None:
        return
    (page,) = pages
    assert page['beat']['ring'] is False, page['beat']
    assert page['beat']['dots']['Gcp']['beat'] is False, page['beat']['dots']['Gcp']
    assert 'dot live' not in page['cards']['gcp']['NodesRow'] and 'beat' not in page['cards']['gcp']['NodesRow']
    print('[ok] a stale feed does not pulse')


def test_the_orchestrator_alone_beats_the_ring():
    # No node publishes; only the orchestrator's file, which carries no publish cadence, does.
    pages = tr.render(
        {'now': NOW, 'beats': True, 'orch': _orch(NOW)},
        {'now': NOW + 500, 'beats': True, 'orch': _orch(NOW)},              # the same file again
        {'now': NOW + 120_000, 'beats': True, 'orch': _orch(NOW + 120_000)})  # its next check
    if pages is None:
        return
    first, again, next_ = pages
    assert first['beat']['ring'] is True, first['beat']
    assert 'class="dot live beat" style="--beat-delay:-0ms"' in first['orch']['html'], first['orch']['html']
    assert again['beat']['ring'] is False, again['beat']
    assert 'dot live beat" style="--beat-delay:-500ms"' in again['orch']['html'], again['orch']['html']
    assert next_['beat']['ring'] is True, next_['beat']
    print('[ok] the orchestrator alone beats the ring')


def test_the_orchestrator_is_live_by_its_own_check_interval():
    # Live for 5 checks of 120 s, as the bar's own "feed N old" rule: 500 s old is live, 700 s old is not.
    pages = tr.render({'now': NOW, 'beats': True, 'orch': _orch(NOW, age_s=500)})
    if pages is None:
        return
    (live,) = pages
    assert live['beat']['ring'] is True and live['orch']['cls'] == ['live'], live
    (old,) = tr.render({'now': NOW, 'beats': True, 'orch': _orch(NOW, age_s=700)})
    assert old['beat']['ring'] is False, old['beat']
    assert old['orch']['cls'] == ['stale'] and 'beat' not in old['orch']['html'], old['orch']
    print('[ok] the orchestrator is live by its own check interval')


if __name__ == '__main__':
    test_a_node_feed_beats_the_ring_and_its_own_dots()
    test_a_stale_feed_does_not_pulse()
    test_the_orchestrator_alone_beats_the_ring()
    test_the_orchestrator_is_live_by_its_own_check_interval()
    print('test_dashboard_beats: all passed')
