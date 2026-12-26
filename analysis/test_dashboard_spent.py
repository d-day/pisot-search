"""A row's money figure in the Nodes list says it is an estimate.

The billed totals we pull are per cloud and day, not per node, so there is no actual figure for a row: it is the node's own modelled total
(hours on x its hourly rate), frozen at its feed's last publish. The row says `(est.)` and its tooltip says
where the billed totals are. The micro still says `free`, and a node with nothing counted shows nothing.

Run: python3 analysis/test_dashboard_spent.py

Renders the real docs/dashboard.html in node (analysis/dashboard_page.js).
Skipped, and says so, where node is missing.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_test_runs as tr  # noqa: E402
import test_dashboard_orchnode as on  # noqa: E402

NOW = on.NOW


def _orch(spend):
    o = on._orch()
    o['nodes'] = [dict(n) for n in o['nodes']]
    for n, v in zip(o['nodes'], spend):
        if v is not None:
            n['spend_usd'] = v
    return o


def test_a_counted_spend_says_est():
    pages = tr.render({'now': NOW, 'orch': _orch([3.456, None]), 'orchNode': on._micro_feed(), 'orchClick': 'expand'})
    if pages is None:
        return
    compute, own = on._own(pages[0])
    assert '$3.46 (est.)</span>' in compute, compute
    assert 'spent</span>' not in compute, 'the old label implied a billed figure'
    assert 'Estimated, not billed' in compute and 'Total Billed Cost card' in compute, 'the tooltip says where the actual is'
    print('[ok] spent: a counted figure reads "$x (est.)", with a tooltip saying it is not billed')


def test_free_and_empty_rows_are_unchanged():
    pages = tr.render({'now': NOW, 'orch': _orch([0, None]), 'orchNode': on._micro_feed(), 'orchClick': 'expand'})
    if pages is None:
        return
    compute, own = on._own(pages[0])
    assert '(est.)' not in compute, 'nothing counted, nothing shown'
    assert '>free</span>' in own and '(est.)' not in own, own
    print('[ok] spent: nothing counted shows nothing, and the always-free micro still says free')


if __name__ == '__main__':
    test_a_counted_spend_says_est()
    test_free_and_empty_rows_are_unchanged()
    print('all spent label checks passed')
