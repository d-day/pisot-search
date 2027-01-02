"""The status markers under each heat-map row: only for nodes that are live.

Run: python3 analysis/test_dashboard_markers.py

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


def _step(proof, aws=(), ora=(), gcp=True, stale=()):
    """One page: the named nodes publish now, the ones in `stale` published long ago."""
    def feed(tag):
        old = tag in stale
        return dict(proof, updated_ms=NOW - (3600_000 if old else 0),
                    updated_ts=(NOW - (3600_000 if old else 0)) // 1000)
    return {'now': NOW, 'gcp': feed('GCP') if gcp else None,
            'aws': {t: feed(t) for t in aws}, 'ora': {t: feed(t) for t in ora}}


def _marker_rows(page):
    # The test run's rows always carry the markers; a proof row only while it is being worked on.
    return [r for r in page['rows'] if r['test']]


def test_only_live_nodes_get_a_marker():
    cells = tr._universe(11)
    with tr.ProofDir() as tmp:
        node = tr.Node(tmp, 'n1', cells)
        node.finish(cells[0])
        node.working(cells[1])
        proof = node.feed(NOW, current_nps=4e5, cum_usd=0.0, history=HIST, cpu_pct=50.0,
                          action_feed={'counts': {}, 'since_ts': NOW // 1000, 'recent': []})
    pages = tr.render(
        _step(proof, aws=('AWS-E1',)),                                   # GCP and one AWS node
        _step(proof, aws=('AWS-E1', 'AWS-E2', 'AWS-W2')),                # the whole AWS side
        _step(proof, aws=('AWS-E1',), ora=('ORA-E5', 'ORA-E3', 'ORA-S3')),  # and the three Oracle nodes
        _step(proof, aws=(), ora=()),                                    # GCP alone
        _step(proof, aws=('AWS-E1',), ora=('ORA-E5', 'ORA-E3', 'ORA-S3'), stale=('ORA-E3',)),
        _step(proof, aws=('AWS-E1', 'AWS-E2', 'AWS-W2'), ora=('ORA-E5', 'ORA-E3', 'ORA-S3')))
    if pages is None:
        return
    two, four, five, one, four_ora, seven = pages
    # `lit` counts the markers of nodes working for the row; `markers` counts all that are drawn.
    counts = lambda page: sorted({r['lit'] for r in _marker_rows(page) if r['markers']})  # noqa: E731
    assert counts(two) == [2], counts(two)        # GCP + AWS-E1: not the other two AWS nodes
    assert counts(four) == [4], counts(four)
    assert counts(five) == [5], counts(five)      # Oracle brings three, AWS-E1 and GCP stay
    assert counts(one) == [1], counts(one)        # one node working: one lit marker, not a fixed four
    assert counts(four_ora) == [4], counts(four_ora)  # a stale Oracle feed gets no lit marker
    assert counts(seven) == [7], counts(seven)


def test_only_online_nodes_have_a_marker():
    """A row draws a mark for each node that is online, lit if it works for the row; offline nodes get none (Drew, 2026-12-31)."""
    cells = tr._universe(11)
    with tr.ProofDir() as tmp:
        idle = tr._as_feed(ws.collect_state(), NOW)          # online, but not part of the test run
        node = tr.Node(tmp, 'n1', cells)
        node.finish(cells[0])
        node.working(cells[1])
        run = node.feed(NOW, current_nps=4e5, cum_usd=0.0, history=HIST, cpu_pct=50.0,
                        action_feed={'counts': {}, 'since_ts': NOW // 1000, 'recent': []})
    stale = dict(idle, updated_ms=NOW - 3600_000, updated_ts=(NOW - 3600_000) // 1000)
    page = lambda **kw: dict({'now': NOW, 'gcp': None, 'aws': {'AWS-E1': run}, 'ora': {}}, **kw)  # noqa: E731
    pages = tr.render(
        page(),                                                             # one node online
        page(enable=['ora']),                                               # Oracle switched on, but nothing there is online
        page(aws={'AWS-E1': run, 'AWS-E2': idle, 'AWS-W2': stale}),         # one works, one is online elsewhere, one went silent
        page(ora={'ORA-E3': idle, 'ORA-E5': stale}))
    if pages is None:
        return
    slots = [_marker_rows(p)[0]['slots'] for p in pages]
    assert slots == [['+AWS-E1'], ['+AWS-E1'], ['+AWS-E1', '-AWS-E2'], ['+AWS-E1', '-ORA-E3']], slots


def test_markers_name_their_node_and_use_the_oracle_colors():
    html = open(HTML, encoding='utf-8').read()
    shipped = html + open(os.path.join(os.path.dirname(HTML), 'dashboard', 'playback.js'), encoding='utf-8').read()  # playback moved out; the page loads both
    # Each Oracle burst node has its own cell class and marker color.
    for cls in ('active-ora', 'active-ora-e3', 'active-ora-s3', 'active-ora-e5-12'):
        assert f'.hquad.{cls}{{' in html, cls
    marks = dict(re.findall(r"'(ORA-[A-Z0-9-]+)': \{ cls: '[a-z0-9-]+', color: '(#[0-9a-f]{6})' \}", html))
    assert marks == {'ORA-E5': '#fb7185', 'ORA-E3': '#e879f9', 'ORA-S3': '#e11d48', 'ORA-E5-12': '#fecdd3'}, marks
    assert len(set(marks.values())) == 4
    # None of them is a color another cluster or a test run already uses.
    others = {'#38bdf8', '#fbbf24', '#f5a623', '#ea580c', '#a78bfa',
              '#22d3ee', '#f472b6', '#a3e635', '#e2e8f0'}
    assert not others & set(marks.values())
    # A marker says which node it is, and a crowded row wraps instead of growing wider.
    assert 'data-node="${tag}"' in shipped and 'title="${tag}: ${actionTip(ev)}"' in shipped
    assert '.action-slots.many{' in html
    # The legend lists the existing Oracle nodes (terminated O-E5-12 is gone); an entry is dimmed (class off) until its node is live.
    for leg in ('heatLegOraE5', 'heatLegOraE3', 'heatLegOraS3'):
        assert f'id="{leg}" class="li off"' in html, leg


def test_layout_for_any_count():
    # The row layout: 4 or fewer at full size, 5 narrower, more on rows of at most 4 (9 never overflow the 80px label).
    shipped = open(HTML, encoding='utf-8').read() + open(os.path.join(os.path.dirname(HTML), 'dashboard', 'playback.js'), encoding='utf-8').read()  # playback moved out; the page loads both
    m = re.search(r'function heatSlotLayout\(n\) \{\s*return (.*?);\s*\}', shipped, re.S)
    assert m, 'heatSlotLayout not found'
    assert "n <= 4 ? { cls: '', cols: 4 }" in m.group(1)
    assert "{ cls: ' many', cols: Math.min(4, Math.ceil(n / 2)) }" in m.group(1)


if __name__ == '__main__':
    test_only_live_nodes_get_a_marker()
    test_only_online_nodes_have_a_marker()
    test_markers_name_their_node_and_use_the_oracle_colors()
    test_layout_for_any_count()
    print('[ok] dashboard markers: live nodes only, Oracle colors, layout')
