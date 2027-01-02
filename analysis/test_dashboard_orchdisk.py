"""The Nodes list shows how full a node's disk is, as the node itself measured it.

`watch_status.py` publishes `disk` {used_gb, total_gb, free_gb} in each full upload; a row draws it in its last
text cell. Only a live feed has a figure (a stopped node's last reading is old), a parked row says why it is
parked instead, and a nearly full disk turns amber.

Run: python3 analysis/test_dashboard_orchdisk.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402
import test_dashboard_orchnode as on  # noqa: E402

NOW = on.NOW


def _feed(disk, age_s=5):
    f = on._micro_feed(age_s=age_s)
    if disk is not None:
        f['disk'] = disk
    return f


def _own(pages, i=0):
    return on._own(pages[i])[1]


def test_a_live_feed_shows_its_disk():
    pages = tr.render({'now': NOW, 'orch': on._orch(), 'orchClick': 'expand',
                       'orchNode': _feed({'total_gb': 47.0, 'used_gb': 12.34, 'free_gb': 34.7})})
    if pages is None:
        return
    own = _own(pages)
    assert 'disk 12/47 GB' in own, own
    assert '<span class="orch-frozen"><span class="orch-disk"' in own, 'live disk sits in the last column'
    assert 'orch-disk low' not in own, 'a quarter full is not a warning'
    assert 'measured on the node itself' in own and '12.34 of 47 GB used' in own and '34.7 GB free' in own, 'the tooltip keeps exact figures'
    print('[ok] disk: a live feed shows rounded used/total GB in the last column, exact in tooltip')


def test_a_nearly_full_disk_is_amber():
    pages = tr.render({'now': NOW, 'orch': on._orch(), 'orchClick': 'expand',
                       'orchNode': _feed({'total_gb': 47.0, 'used_gb': 44.0, 'free_gb': 3.0})})
    if pages is None:
        return
    assert 'orch-disk low' in _own(pages), _own(pages)
    print('[ok] disk: 85% full or more turns amber')


def test_no_figure_without_a_live_feed_or_a_disk():
    disk = {'total_gb': 47.0, 'used_gb': 12.3, 'free_gb': 34.7}
    pages = tr.render({'now': NOW, 'orch': on._orch(), 'orchClick': 'expand', 'orchNode': _feed(disk, age_s=3600)},  # old
                      {'now': NOW, 'orch': on._orch(), 'orchClick': 'expand', 'orchNode': _feed(None)},               # no field
                      {'now': NOW, 'orch': on._orch(), 'orchClick': 'expand', 'orchNode': _feed({'total_gb': 0, 'used_gb': 0})},
                      {'now': NOW, 'orch': on._orch(), 'orchClick': 'expand', 'orchNode': _feed({'total_gb': None})})
    if pages is None:
        return
    for i in range(4):
        assert 'orch-disk' not in _own(pages, i) and 'disk ' not in _own(pages, i), (i, _own(pages, i))
    print('[ok] disk: a stale feed, a missing field or an unreadable one shows nothing, never a made-up number')


def test_parked_rows_keep_their_reason():
    pages = tr.render({'now': NOW, 'orch': on._orch(), 'orchClick': 'expand'})
    if pages is None:
        return
    compute = on._own(pages[0])[0]
    assert 'parked: stop.sh' in compute and 'orch-disk' not in compute, compute
    print('[ok] disk: a parked row says why it is parked')


def test_wiring():
    with open(os.path.join(tr.REPO, 'docs', 'dashboard.html'), encoding='utf-8') as f:
        html = f.read()
    with open(os.path.join(tr.REPO, 'muse-resume', 'pipeline', 'watch_status.py'), encoding='utf-8') as f:
        src = f.read()
    shipped = html + open(os.path.join(tr.REPO, 'docs', 'dashboard', 'orchbar.js'), encoding='utf-8').read()  # the disk cell moved out; the page loads both
    assert "'disk': disk_seen['v']" in src, 'the watcher publishes disk use'
    assert 'orchDiskSpan(d)' in shipped and 'k.used_gb' in shipped and 'k.total_gb' in shipped, 'the page reads the same names'
    print('[ok] disk: the watcher and the page agree on the names')


if __name__ == '__main__':
    test_a_live_feed_shows_its_disk()
    test_a_nearly_full_disk_is_amber()
    test_no_figure_without_a_live_feed_or_a_disk()
    test_parked_rows_keep_their_reason()
    test_wiring()
    print('all disk figure checks passed')
