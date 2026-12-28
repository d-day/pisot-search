"""A row's money figure in the Nodes list says what it is: billed, or an estimate.

The clouds' bills we pull are per cloud and day, not per node, so a row's figure is one of three things, best first:
- billed: a cloud with one machine (Google here) gives that machine its whole bill, no `(est.)`;
- `(est.)` from the real bill: the cloud's bill shared out to its machines by modelled time (`billed_by_node` in the
  cost report, cost.py report --billed-uri), so the machines add up to the bill;
- `(est.)` from the node's own modelled total (hours on x its hourly rate), frozen at its feed's last publish.
The micro still says `free`, and a node with nothing counted shows nothing.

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


LEDGER = {'billed_by_node': {
    'since': '2026-12-01', 'through': {'gcp': '2026-12-23', 'aws': '2026-12-25'}, 'unattributed': {'aws': 2.5},
    'nodes': {'gcs-cent1': {'usd': 32.07, 'basis': 'billed', 'days': 5, 'cloud': 'gcp'},
              'aws-east1': {'usd': 41.236, 'basis': 'est.', 'days': 20, 'cloud': 'aws'}}}}


def _three(spend):
    o = on._orch()
    o['nodes'] = [{'name': 'gcs-cent1', 'provider': 'gcp', 'state': 'stopped', 'spend_usd': spend},
                  {'name': 'aws-east1', 'provider': 'aws', 'state': 'stopped', 'spend_usd': spend},
                  {'name': 'oci-e5-ad1', 'provider': 'oci', 'state': 'running', 'spend_usd': spend}]
    return o


def _row(html, name):
    return html.split(f'class="orch-name">{name}<', 1)[1].split('class="orch-frozen"', 1)[0]


def test_the_bill_beats_the_model():
    pages = tr.render({'now': NOW, 'orch': _three(1.5), 'orchNode': on._micro_feed(), 'orchClick': 'expand',
                       'costLedger': LEDGER})
    if pages is None:
        return
    compute = on._own(pages[0])[0]
    g, a, o = _row(compute, 'gcs-cent1'), _row(compute, 'aws-east1'), _row(compute, 'oci-e5-ad1')
    assert '$32.07</span>' in g and '(est.)' not in g, ('Google has one machine: its whole bill, not an estimate', g)
    assert 'Billed by Google' in g and 'through 2026-12-23' in g and 'only machine' in g, g
    assert '$41.24 (est.)</span>' in a, ('a share of the real AWS bill is an estimate', a)
    assert 'Estimated from the real AWS bill, for the 20 days with machine time recorded' in a, a
    assert '$2.50 of the AWS bill fell on days with no machine time recorded' in a, a
    assert '$1.50 (est.)</span>' in o and 'Estimated, not billed' in o, ('no share known: the node\'s own model', o)
    print('[ok] spent: Google shows its bill, AWS a share of the real bill (est.), the rest their own model (est.)')


TAGGED = {'billed_by_node': {
    'since': '2026-12-01', 'through': {'aws': '2026-12-27'}, 'unattributed': {'aws': 3.25},
    'nodes': {'aws-east1': {'usd': 9.0, 'basis': 'est.', 'days': 3, 'cloud': 'aws', 'billed_usd': 4.0},
              'aws-east2': {'usd': 5.5, 'basis': 'billed', 'days': 2, 'cloud': 'aws', 'billed_usd': 5.5}}}}


def test_the_clouds_own_per_node_figure_is_billed_and_a_mix_says_how_much():
    o = on._orch()
    o['nodes'] = [{'name': 'aws-east1', 'provider': 'aws', 'state': 'stopped', 'spend_usd': 1.5},
                  {'name': 'aws-east2', 'provider': 'aws', 'state': 'stopped', 'spend_usd': 1.5}]
    pages = tr.render({'now': NOW, 'orch': o, 'orchNode': on._micro_feed(), 'orchClick': 'expand', 'costLedger': TAGGED})
    if pages is None:
        return
    compute = on._own(pages[0])[0]
    e1, e2 = _row(compute, 'aws-east1'), _row(compute, 'aws-east2')
    assert '$9.00 (est.)</span>' in e1, ('some of the days are shared out, so it is an estimate', e1)
    assert "$4.00 of this is AWS's own figure for this node (its tag)" in e1 and 'before the tag counted' in e1, e1
    assert '$5.50</span>' in e2 and '(est.)' not in e2, ("only AWS's own figures: billed, no mark", e2)
    assert 'Billed by AWS to this node by its tag, 2 days (up to 2026-12-27)' in e2, e2
    assert '$3.25 of the AWS bill is in no row: what carries no tag' in e2, e2
    print("[ok] spent: AWS's own tagged figure shows as billed; a mix says how much is AWS's own")


def _stale(hours):
    return dict(TAGGED, generated_ts=NOW / 1000 - hours * 3600)


def test_an_old_cost_summary_is_flagged_on_the_row():
    o = on._orch()
    o['nodes'] = [{'name': 'aws-east2', 'provider': 'aws', 'state': 'stopped', 'spend_usd': 1.5}]
    old = tr.render({'now': NOW, 'orch': o, 'orchNode': on._micro_feed(), 'orchClick': 'expand', 'costLedger': _stale(42)})
    if old is None:
        return
    row = _row(on._own(old[0])[0], 'aws-east2')
    assert '$5.50 ⚠ 42h old</span>' in row and 'orch-spent-stale' in row, ('an old summary says so on the figure', row)
    assert 'STALE: this cost summary (status_cost.json) was built 42 h ago' in row, row
    fresh = tr.render({'now': NOW, 'orch': o, 'orchNode': on._micro_feed(), 'orchClick': 'expand', 'costLedger': _stale(5)})
    row = _row(on._own(fresh[0])[0], 'aws-east2')
    assert '⚠' not in row and 'STALE' not in row and '$5.50</span>' in row, ('a summary built 5 h ago is current', row)
    unknown = tr.render({'now': NOW, 'orch': o, 'orchNode': on._micro_feed(), 'orchClick': 'expand', 'costLedger': TAGGED})
    row = _row(on._own(unknown[0])[0], 'aws-east2')
    assert '⚠' not in row and '$5.50</span>' in row, ('no generated_ts: age unknown, no flag', row)
    print('[ok] spent: a cost summary older than 36 h is flagged on the row; a recent or undated one is not')


def test_free_and_empty_rows_are_unchanged():
    pages = tr.render({'now': NOW, 'orch': _orch([0, None]), 'orchNode': on._micro_feed(), 'orchClick': 'expand'})
    if pages is None:
        return
    compute, own = on._own(pages[0])
    assert '(est.)' not in compute, 'nothing counted, nothing shown'
    assert '>$0.00 spent</span>' in own and '(est.)' not in own, own
    print('[ok] spent: nothing counted shows nothing, and the always-free micro says $0.00 spent')


if __name__ == '__main__':
    test_a_counted_spend_says_est()
    test_the_bill_beats_the_model()
    test_the_clouds_own_per_node_figure_is_billed_and_a_mix_says_how_much()
    test_an_old_cost_summary_is_flagged_on_the_row()
    test_free_and_empty_rows_are_unchanged()
    print('all spent label checks passed')
