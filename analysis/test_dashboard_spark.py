"""The node activity chart: drawn at real pixel width, with axes, idle lines pushed back, end names.

Run: python3 analysis/test_dashboard_spark.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_dashboard_compact as c  # noqa: E402
import test_test_runs as tr  # noqa: E402

NOW = tr.NOW
HTML = os.path.join(tr.REPO, 'docs', 'dashboard.html')


def _hist(cpu, n=60, step=45):
    return [{'ts': NOW // 1000 - (n - 1 - i) * step, 'cpu': cpu, 'nps': cpu / 100 * 2.4e6} for i in range(n)]


def _feed(cpu, **kw):
    return c._feed(cpu_pct=cpu, history=_hist(cpu), **kw)


def test_markup_is_not_stretched():
    with open(HTML, encoding='utf-8') as f:
        html = f.read()
    tag = re.search(r'<svg id="spark"[^>]*>', html).group(0)
    assert 'preserveAspectRatio' not in tag, 'a stretched viewBox squashes the text and dots'
    assert 'id="sparkTip"' in html, 'the hover tooltip'
    print('[ok] the chart is not stretched, and has a tooltip')


def test_axes_idle_and_names():
    pages = tr.render({'now': NOW, 'gcp': _feed(0.0, active_nodes=0),
                       'aws': {'AWS-E2': _feed(49.0), 'AWS-W2': _feed(100.0)}})
    if pages is None:
        return
    svg = pages[0]['spark']
    for label in ('>0%<', '>50%<', '>100%<', '>now<', 'ago<'):
        assert label in svg, label
    assert svg.count('stroke-opacity="0.35"') == 1, 'the idle node (cent1) is drawn faint, once'
    assert svg.count('stroke-opacity="1"') == 2, 'the two busy nodes are drawn at full strength'
    assert svg.count('<circle') == 2, 'one end dot for each busy node, none for the idle one'
    assert '>east2 <tspan' in svg and '>west2 <tspan' in svg, 'busy lines are named at their right end'
    assert 'cent1' not in svg, 'an idle node is named in the legend only'
    assert '<g id="sparkHover">' in svg
    print('[ok] chart: axes, idle line faint and unnamed, busy lines dotted and named')


def test_many_busy_lines_lose_end_names():
    aws = {t: _feed(80.0 + i) for i, t in enumerate(('AWS-E1', 'AWS-E2', 'AWS-W2'))}
    ora = {t: _feed(70.0 + i) for i, t in enumerate(('ORA-E5', 'ORA-E3', 'ORA-S3'))}
    pages = tr.render({'now': NOW, 'gcp': _feed(90.0), 'aws': aws, 'ora': ora})
    if pages is None:
        return
    svg = pages[0]['spark']
    assert svg.count('<circle') >= 7 and '<tspan' not in svg, 'over five busy lines the end names are left to the legend and hover'
    print('[ok] chart: more than five busy lines are not named at the end')


def test_quiet_hides_the_whole_widget():
    # Nothing running anywhere (every live node under the idle line and with no work): the whole card is hidden,
    # in either view. As soon as one node runs it is back, with its line drawn.
    idle = {'now': NOW, 'gcp': _feed(0.0, active_nodes=0), 'aws': {'AWS-E2': _feed(0.5, active_nodes=0)}}
    quiet = tr.render(idle)
    if quiet is None:
        return
    assert quiet[0]['sparkQuiet'] is True, 'all idle: the whole widget is hidden'
    assert tr.render(dict(idle, spark='nps'))[0]['sparkQuiet'] is True, 'also in the Throughput view'
    busy = tr.render({'now': NOW, 'gcp': _feed(0.0, active_nodes=0), 'aws': {'AWS-E2': _feed(49.0, active_nodes=0)}})
    assert busy[0]['sparkQuiet'] is False and '<polyline' in busy[0]['spark'], 'one busy node: the widget and its line are back'
    working = tr.render({'now': NOW, 'gcp': _feed(0.0, active_nodes=0), 'aws': {'AWS-E2': _feed(0.5, active_nodes=2)}})
    assert working[0]['sparkQuiet'] is False, 'harness work counts as running, even at low CPU'
    print('[ok] widget: hidden whole when nothing runs, in both views; back when a node works')


if __name__ == '__main__':
    test_markup_is_not_stretched()
    test_axes_idle_and_names()
    test_many_busy_lines_lose_end_names()
    test_quiet_hides_the_whole_widget()
    print('all node activity chart checks passed')
