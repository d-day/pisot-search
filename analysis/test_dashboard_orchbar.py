"""The orchestrator bar: its Nodes expansion, its one button and the heartbeat inside it.

The expanded rows come only from the status_orchestrator.json feed, never from
the fleet plan, so the Oracle small group and the big node (which cannot exist
at once) can never both be listed. A provider switched off above hides its
rows here too. Each row has the same cells in a fixed order (name, provider tag,
state, three facts, spent, parked reason) and no buttons. The rows sit in one
shared grid, so each column is only as wide as its widest content.

Run: python3 analysis/test_dashboard_orchbar.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import re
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
    base = {'updated_ts': NOW // 1000 - age_s, 'host': 'oci-free-micro',
            'shape': 'VM.Standard.E2.1.Micro 2c/1GB', 'check_interval_sec': 120,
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

    # (The bar's dot pulses the first time a fresh file is drawn: test_dashboard_beats.py.)
    # Collapsed: one short line, nodes up and parked, with the buttons beside it. The host, its watchdog,
    # its last check and the spend are not on it: the first three are in the tooltip, spend is on the cost card.
    assert closed['orch']['cls'] == ['live'], closed['orch']
    assert not closed['orch']['nodesShown'] and closed['orch']['expandAria'] == 'false'
    assert closed['orch']['expandText'] == 'Nodes ▾' and not closed['orch']['expandDisabled']
    assert closed['orch']['html'].startswith('<span class="dot live beat" style="--beat-delay:-0ms"></span> <b>2/6 up</b> <span class="orch-parked">· '), closed['orch']['html']
    assert '>3 parked</span>' in closed['orch']['html'], closed['orch']['html']
    for gone in ('oci-free-micro', 'watchdog', 'last check', 'spend', '$'):
        assert gone not in closed['orch']['html'], (gone, closed['orch']['html'])
    assert closed['orch']['title'].startswith(
        'Orchestrator oci-free-micro (VM.Standard.E2.1.Micro 2c/1GB) · watchdog running · last check 30s ago\n'), closed['orch']['title']

    # Expanded: the orchestrator row leads one shared grid, followed by one row per feed node.
    rows = opened['orch']['nodes']
    assert opened['orch']['nodesShown'] and opened['orch']['expandAria'] == 'true'
    assert opened['orch']['expandText'] == 'Nodes ▴'
    assert rows.startswith('<div class="orch-rows"><div class="orch-node-row"><span class="orch-name">oci-free-micro</span>'), rows
    assert 'orch-head' not in rows and 'orch-sub' not in rows, rows
    for name in ('gcs-cent1', 'aws-east1', 'aws-east2', 'oci-e5-ad1', 'oci-e3-ad2', 'local-pc'):
        assert name in rows, (name, rows)
    # Nothing from the fleet plan leaks in: no big node beside the small group.
    assert 'oci-big-1' not in rows and 'oci-s3-ad1' not in rows, rows
    assert 'ORA-SMALL' in rows and 'watch-only' in rows, rows
    assert '>parked: stop.sh</span>' in rows and '>parked: created held</span>' in rows, rows
    assert 'parked: stopped by' not in rows, 'the "stopped by" lead-in is shortened away'
    assert rows.count('parked: ') == 3, rows  # only the parked nodes say so

    # No command buttons: starting a node is done from the laptop, not from this page.
    assert 'start.sh' not in rows and 'orch-copy' not in rows and 'data-copy' not in rows, rows
    assert 'no cluster file' not in rows, rows
    assert 'ops/stop.sh' not in rows and 'ops/release.sh' not in rows, rows
    # No buttons of any kind in the rows (the "→ card" jump button is gone too).
    assert '<button' not in rows and 'orch-jump' not in rows and 'data-card' not in rows and 'orch-act' not in rows, rows
    # Every row has the same cells in the same order, so the shared CSS grid can line them up.
    cells = ('orch-name', 'svc-tag', 'orch-state', 'orch-facts', 'orch-spent', 'orch-frozen')
    assert rows.count('<div class="orch-rows">') == 1, 'one grid holds the orchestrator and all compute rows'
    node_rows = [r for r in rows.split('<div class="orch-node-row">')[1:]]
    assert len(node_rows) == 7, rows
    for r in node_rows:
        at = [r.index(f'class="{c}') for c in cells]
        assert at == sorted(at), ('cells out of order', r)
        facts = r.split('<span class="orch-facts">')[1].split('</span><span class="orch-spent">')[0]
        assert facts.count('<span') - facts.count('<span class="dot') >= 3, ('three fact slots', r)
        assert r.count('<span class="orch-facts">') == 1 and r.count('class="orch-frozen"') == 1, r
    with open(os.path.join(tr.REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        css = f.read()
    assert 'grid-template-columns:subgrid' in css and '.orch-node-row .orch-facts{display:contents}' in css, \
        'rows are subgrids of one shared grid, so a column is as wide as its widest content'

    # The expansion survives the next render, and the button closes it again.
    assert again['orch']['nodesShown'] and again['orch']['nodes'] == rows, again['orch']
    assert not reclosed['orch']['nodesShown'] and reclosed['orch']['expandAria'] == 'false'
    print('[ok] expand: orchestrator leads feed rows, parked reasons, no buttons, same cells per row in one shared grid; '
          'survives re-render, closes again')


def test_parked_reason_is_short_and_the_tooltip_keeps_the_full_text():
    """The row says "parked: stop.sh" or "parked: self: budget cap"; hovering shows the marker's own words.
    Reasons nobody wrote a short form for are shown as written."""
    cases = [
        ('stopped by stop.sh', 'stop.sh'),
        ('stopped by test.sh end', 'test.sh end'),
        ('powered itself off: budget cap', 'self: budget cap'),
        ('powered itself off: self-test failed', 'self: self-test failed'),
        ('parked', 'parked'),
        ('created held', 'created held'),
    ]
    nodes = [{'name': 'gcs-cent1', 'provider': 'gcp', 'state': 'stopped', 'hold': full} for full, _ in cases]
    pages = tr.render({'now': NOW, 'orch': _orch(nodes), 'orchClick': 'expand'})
    if pages is None:
        return
    rows = pages[0]['orch']['nodes']
    for full, short in cases:
        cell = f'<span class="orch-why" title="{full}">parked: {short}</span>'
        assert cell in rows, (cell, rows)
    # A node that is not parked has no orch-why span and no parked tooltip.
    plain = tr.render({'now': NOW, 'orch': _orch([{'name': 'aws-east2', 'provider': 'aws', 'state': 'running'}]),
                       'orchClick': 'expand'})
    assert 'orch-why' not in plain[0]['orch']['nodes'], plain[0]['orch']['nodes']
    print('[ok] parked reasons are shortened (stop.sh, self: ...), tooltip keeps the full text, unknown ones unchanged')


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
    assert 'orch-jump' not in rows and 'data-card' not in rows, 'no jump buttons'

    # The Oracle boxes start off, so stopped Oracle nodes are hidden with no switch touched;
    # switching the small group on by hand shows its rows and keeps the big node hidden.
    pages = tr.render(
        {'now': NOW, 'orch': _orch(stopped + [big]), 'orchClick': 'expand'},
        {'now': NOW, 'orch': _orch(stopped + [big]), 'enable': ['ora']})
    if pages is None:
        return
    rows = pages[0]['orch']['nodes']
    assert 'oci-e5-ad1' not in rows and 'oci-big-1' not in rows, rows
    assert '3 nodes hidden by the provider switches' in rows, rows
    rows = pages[1]['orch']['nodes']
    assert 'oci-e5-ad1' in rows and 'oci-big-1' not in rows, rows
    assert '1 node hidden by the provider switches' in rows, rows
    print('[ok] provider switches, and the Oracle boxes starting off, hide their rows in the expansion')


def _live(**extra):
    base = {'updated_ms': NOW - 2000, 'updated_ts': (NOW - 2000) // 1000,
            'publish_interval_sec': 1, 'publish_period_sec': 1, 'vcpus': 32,
            'current_nps': 2e6, 'active_nodes': 3, 'cum_usd': 1.5, 'cpu_pct': 87.4, 'hourly_usd': 0.54,
            'completed_tasks': 1, 'session_completed': 0, 'surv_done': 0, 'surv_active': 0,
            'dead_pisots': 0, 'valid_pisots': 0,
            'active_tasks': [{'label': 'A11 d0 L4', 'case': 'A', 't': 11, 'delta': 0, 'L': 4,
                              'pct': 40, 'done': 4, 'total': 10, 'nodes': 1000}]}
    base.update(extra)
    return base


def test_rows_show_what_the_node_is_doing():
    """A node with a live feed shows its CPU, its cost per hour and its task; one without shows none of it."""
    pages = tr.render({'now': NOW, 'orch': _orch(), 'aws': {'AWS-E2': _live()}, 'orchClick': 'expand'})
    if pages is None:
        return
    rows = pages[0]['orch']['nodes']
    east2 = rows.split('<span class="orch-name">aws-east2</span>')[1].split('</div>')[0]
    assert '<b style="width:87%"></b></i>87% of 32c</span>' in east2, east2
    assert '$0.54/h' in east2 and '>A11 d0 L4</span>' in east2, east2
    assert '<span class="dot live"></span> running' in east2, east2
    west = rows.split('<span class="orch-name">gcs-cent1</span>')[1].split('</div>')[0]
    assert 'orch-cpu' not in west and '/h' not in west, west
    print('[ok] Nodes rows: CPU, cost per hour and task from the node\'s own feed')


def test_a_stopped_node_shows_no_live_facts_beside_its_parked_reason():
    """The cloud says stopped, but the node's last feed is still inside its live window: the row must not say
    "idle" or show a CPU and cost per hour next to "parked"."""
    pages = tr.render({'now': NOW, 'orch': _orch(), 'aws': {'AWS-E1': _live(active_tasks=[], active_nodes=0,
                                                                          cpu_pct=1.0)},
                       'orchClick': 'expand'})
    if pages is None:
        return
    rows = pages[0]['orch']['nodes']
    east1 = rows.split('<span class="orch-name">aws-east1</span>')[1].split('</div>')[0]
    assert 'parked: stop.sh' in east1, east1
    for gone in ('orch-cpu', '/h</span>', '>idle<', 'unmanaged'):
        assert gone not in east1, (gone, east1)
    assert 'silent ' in east1 and ' old' not in east1, east1
    print('[ok] a stopped node with a fresh feed shows how long it has been silent, not idle/CPU/cost, beside "parked"')


def test_states():
    pages = tr.render(
        {'now': NOW},                                                            # no feed
        {'now': NOW, 'orch': _orch(age_s=3600)},                                 # stale
        {'now': NOW, 'orch': _orch(alerts=['aws-east1: 3 failed starts'])})      # alert
    if pages is None:
        return
    unset, stale, alert = pages

    assert unset['orch']['html'] == '<span class="dot"></span> watchdog not set up', unset['orch']
    assert unset['orch']['cls'] == [] and not unset['orch']['nodesShown']
    assert unset['orch']['expandDisabled'], 'nothing to expand without a feed'

    assert stale['orch']['cls'] == ['stale'] and 'silent 1.00h' in stale['orch']['html'], stale['orch']
    assert alert['orch']['cls'] == ['alert'] and '1 alert' in alert['orch']['html'], alert['orch']
    assert 'aws-east1: 3 failed starts' in alert['orch']['html'], 'alert text is in the tooltip'
    # A watchdog that is not running is said on the bar itself: nothing restarts preempted nodes.
    halted = tr.render({'now': NOW, 'orch': _orch(watchdog={'state': 'stopped', 'last_check_ts': NOW // 1000 - 30})})
    assert 'orch-alert' in halted[0]['orch']['html'] and 'watchdog stopped' in halted[0]['orch']['html'], halted[0]['orch']
    assert 'watchdog' not in alert['orch']['html'], 'a running watchdog is not mentioned on the bar'

    print('[ok] not set up / stale / alert render as before')


def test_the_heartbeat_sits_in_the_bar_and_nodes_is_its_one_button():
    """The heartbeat ring and age live inside the bar, just before the provider chips. The bar has one button,
    Nodes; on a phone it shrinks to a round "?". There is no refresh button (the bar follows the feed's own poll)."""
    with open(os.path.join(tr.REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        html = f.read()
    bar = re.search(r'<section id="orchBar".*?</section>', html, re.S).group(0)
    assert bar.count('<button') == 1 and 'id="orchExpand"' in bar and 'orchRefresh' not in html, bar
    order = [bar.index(k) for k in ('id="orchState"', 'class="heartbeat-wrap"', 'id="heartbeat"',
                                     'id="heartbeat-age"', 'id="feedPills"', 'id="orchExpand"')]
    assert order == sorted(order), 'order in the bar: status, heartbeat ring and age, provider chips, Nodes'
    # no spacer element: the left group (status, CPU line) sits at the bar's left edge and the right group (heartbeat,
    # provider chips, Nodes) at its right edge by one auto margin on the heartbeat, on desktop and phone alike
    assert 'orch-spacer' not in html, 'no spacer element in the bar'
    assert '.orch-bar .heartbeat-wrap{margin-left:auto}' in html, 'the heartbeat group is pinned to the right edge'
    top = html[html.index('<div class="top-row">'):html.index('<section id="orchBar"')]
    assert 'heartbeat' not in top, 'the heartbeat is no longer beside the tabs'
    # The phone rule: a 24 px round button that shows "?" in place of the words (the button text itself stays).
    rule = re.search(r'@media\(max-width:640px\)\{#orchExpand\{[^}]*\}\s*#orchExpand:after\{[^}]*\}\}', html)
    assert rule and 'border-radius:50%' in rule.group(0) and "content:'?'" in rule.group(0) and 'font-size:0' in rule.group(0), rule
    print('[ok] the heartbeat is inside the bar before the provider chips; Nodes is the only button, a round ? on a phone')


def test_a_pulse_does_not_hide_a_stuck_check_loop():
    """With a relay the watchdog's stamp moves every second, so 'feed old' can no longer catch a hung loop.
    The bar then goes by the watchdog's own last check: older than 5 check intervals is stale and says so."""
    now_s = NOW // 1000
    pages = tr.render(
        {'now': NOW, 'orch': _orch(age_s=1, watchdog={'state': 'running', 'last_check_ts': now_s - 100})},
        {'now': NOW, 'orch': _orch(age_s=1, watchdog={'state': 'running', 'last_check_ts': now_s - 900})},
        {'now': NOW, 'orch': _orch(age_s=1, watchdog={'state': 'running', 'last_check_ts': None})})
    if pages is None:
        return
    ok, stuck, nocheck = pages
    assert ok['orch']['cls'] == ['live'] and 'no check for' not in ok['orch']['html'], ok['orch']
    assert stuck['orch']['cls'] == ['stale'], stuck['orch']
    assert '>no check for 15.0m</span>' in stuck['orch']['html'], stuck['orch']
    assert '<span class="dot stale"></span>' in stuck['orch']['html'], stuck['orch']['html']
    assert nocheck['orch']['cls'] == ['live'], 'before the first round there is no last check to judge by'
    print('[ok] a pulsing watchdog with a stuck check loop shows stale and says how long')


def test_cpu_sparkline_sits_beside_the_parked_words():
    """Once the watchdog reports its machine's CPU the bar draws a small line, and '3 parked' stays beside it on
    desktop (a phone hides the words by CSS and the tooltip names them). Without CPU data there is only the words."""
    hist = [2.0, 3.5, 2.5, 40.0, 12.0, 3.0] * 10
    with_cpu = _orch(cpu_pct=3.0, cpu_hist=hist, cpu_hist_ms=NOW - 1000, cpu_step_sec=1.0)
    pages = tr.render(
        {'now': NOW, 'orch': _orch()},
        {'now': NOW + 1000, 'orch': with_cpu},
        {'now': NOW + 2000, 'orch': None})
    if pages is None:
        return
    plain, drawn, hidden_again = pages
    assert plain['orch']['sparkHidden'] and plain['orch']['spark'] == '', plain['orch']['spark']
    assert '>3 parked</span>' in plain['orch']['html'], 'no CPU data: the words stay'

    assert not drawn['orch']['sparkHidden'], 'the line is shown'
    svg = drawn['orch']['spark']
    assert svg.startswith('<svg ') and svg.count('<polyline') == 1, svg
    html = drawn['orch']['html']
    assert '>3 parked</span>' in html and html.index('2/6 up') < html.index('3 parked'), 'the words stay beside the line: ' + html
    assert '<span class="orch-parked">' in html, 'wrapped so a phone can hide them'
    with open(os.path.join(tr.REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        assert '@media(max-width:640px){.orch-parked{display:none}}' in f.read(), 'phones hide the words'
    assert '<b>2/6 up</b>' in drawn['orch']['html'], 'nodes up still leads the bar'
    tip = svg.split('<title>')[1].split('</title>')[0]
    assert 'Orchestrator CPU 3%' in tip and 'scale 0–40%' in tip, tip
    assert '3 parked: gcs-cent1, aws-east1, oci-e5-ad1' in tip, 'the tooltip names them too: ' + tip
    pts = svg.split('points="')[1].split('"')[0].split()
    assert len(pts) == 60, len(pts)
    xs = [float(p.split(',')[0]) for p in pts]
    assert xs == sorted(xs) and xs[-1] <= 56.0 and xs[0] >= 0.0, xs[:3]
    # the 40% reading is the top of the box, the 2% ones near the bottom
    ys = {float(p.split(',')[1]) for p in pts}
    assert min(ys) == 1.5 and max(ys) > 13.0, (min(ys), max(ys))

    assert hidden_again['orch']['sparkHidden'], 'no feed: no line'
    print('[ok] the CPU line sits beside "N parked" (phones hide the words); without CPU data only the words show')


def test_the_cpu_line_stays_on_a_phone_drawn_smaller():
    """Below 460px the line used to be hidden outright, so a phone never showed it. It is kept and drawn at 28px
    instead of 44px. (Whether the bar still fits on one line is checked by eye at 390px: node has no layout.)"""
    with open(os.path.join(tr.REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        css = f.read()
    assert '.orch-spark{display:none}' not in css, 'no width hides the CPU line any more'
    assert '@media(max-width:460px){.orch-spark svg{width:28px;height:auto}}' in css, 'a phone draws it smaller'
    print('[ok] a phone keeps the CPU line, drawn at 28px')


def test_the_cpu_line_holds_still_under_the_mouse_so_its_tooltip_can_be_read():
    """The line gets a new point every second and drawing it replaces the <svg> that holds the tooltip, which makes
    the tooltip blink out. While a mouse is over the line it keeps its drawing, and it catches up on leave. A touch
    does not hold it (a tap fires the enter event but no leave until the next tap)."""
    hist = [2.0, 3.5, 2.5, 40.0, 12.0, 3.0] * 10
    a = _orch(cpu_pct=3.0, cpu_hist=hist, cpu_hist_ms=NOW - 1000, cpu_step_sec=1.0)
    b = _orch(cpu_pct=55.0, cpu_hist=hist + [55.0], cpu_hist_ms=NOW, cpu_step_sec=1.0)
    pages = tr.render(
        {'now': NOW, 'orch': a, 'sparkEvent': 'pointerenter'},
        {'now': NOW + 1000, 'orch': b},
        {'now': NOW + 1000, 'orch': b, 'sparkEvent': 'pointerleave'},
        {'now': NOW + 2000, 'orch': b},
        {'now': NOW, 'orch': a, 'sparkEvent': 'pointerenter', 'pointerType': 'touch'},
        {'now': NOW + 1000, 'orch': b})
    if pages is None:
        return
    drawn, held, caught_up, later, touch_a, touch_b = pages
    first, second = drawn['orch']['spark'], later['orch']['spark']
    assert first and second and first != second, 'a new point changes the drawing'
    assert held['orch']['spark'] == first, 'under the mouse the drawing (and its tooltip) is not replaced'
    assert caught_up['orch']['spark'] == second, 'on leave it catches up at once'
    assert touch_b['orch']['spark'] == second, 'a touch does not hold the line'
    print('[ok] the CPU line stays as drawn while the mouse is over it, so its tooltip does not blink; it catches up on leave')


def test_billed_pill():
    """The $ pill sits right after Local inside #feedPills and shows a green check only when all clouds are ok and fresh."""
    html = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'docs', 'dashboard.html'),
                encoding='utf-8').read()
    pills = html.split('id="feedPills"')[1].split('</span>\n          <button')[0]
    assert pills.index('id="pillLocal"') < pills.index('id="pillBilled"'), 'billed pill must sit right of Local'

    def _cloud(state='ok', total=10.0, through='2026-12-25', days=1, cap=200.0):
        return {'state': state, 'total_usd': total, 'through': through, 'cap_usd': cap,
                'days': [{'date': through, 'usd': total, 'final': True}] * days}

    def _doc(age_h=7, aws=None, gcp=None, oci=None):
        return {'generated_ts': NOW // 1000 - int(age_h * 3600), 'since': '2026-12-01',
                'clouds': {'aws': aws or _cloud(total=68.09), 'gcp': gcp or _cloud(total=32.07, cap=300.0),
                           'oci': oci or _cloud(total=4.72, cap=300.0)}}

    pages = tr.render(
        {'now': NOW, 'billed': None},
        {'now': NOW, 'billed': _doc(age_h=7)},
        {'now': NOW, 'billed': _doc(age_h=48)},
        {'now': NOW, 'billed': _doc(age_h=7, gcp=_cloud(state='stale', total=32.07, cap=300.0))},
        {'now': NOW, 'billed': _doc(age_h=7, oci=_cloud(state='error', total=0.0, days=0, cap=300.0))})
    if pages is None:
        return
    none, ok, old, stale_cloud, err = [p['orch']['billedPill'] for p in pages]
    assert none['cls'] == 'pill billed' and none['dot'] == 'dot', none
    assert ok['cls'] == 'pill billed live' and ok['dot'] == 'dot live check', ok
    assert 'up to date' in ok['title'] and '7h ago' in ok['title'], ok
    assert old['cls'] == 'pill billed stale' and 'check' not in old['dot'], old
    assert '2d ago' in old['title'], old
    assert stale_cloud['cls'] == 'pill billed stale' and 'GCP' in stale_cloud['title'] and 'check' not in stale_cloud['dot'], stale_cloud
    assert err['cls'] == 'pill billed err' and err['dot'] == 'dot err' and 'ORA' in err['title'], err
    print('[ok] billed $ pill: right of Local, green check only when fresh and all clouds ok')


if __name__ == '__main__':
    test_expand_rows_come_from_the_feed_only()
    test_parked_reason_is_short_and_the_tooltip_keeps_the_full_text()
    test_provider_switches_hide_rows()
    test_rows_show_what_the_node_is_doing()
    test_a_stopped_node_shows_no_live_facts_beside_its_parked_reason()
    test_states()
    test_the_heartbeat_sits_in_the_bar_and_nodes_is_its_one_button()
    test_a_pulse_does_not_hide_a_stuck_check_loop()
    test_cpu_sparkline_sits_beside_the_parked_words()
    test_the_cpu_line_stays_on_a_phone_drawn_smaller()
    test_the_cpu_line_holds_still_under_the_mouse_so_its_tooltip_can_be_read()
    test_billed_pill()
    print('all orchestrator bar checks passed')
