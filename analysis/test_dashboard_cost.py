"""Cost honesty on the dashboard KPI (docs/COST_ACCOUNTING.md).

cum_usd is modelled spend (elapsed x fixed PISOT_HOURLY_USD), not the bill.
The KPI must say so, show the live burn rate, warn when live nodes are idle,
and show a billed gap only from the cost ledger's published summary
(cluster/cost.py report --publish) -- never an invented billed figure.

Run: python3 analysis/test_dashboard_cost.py
"""
import os
import re
import shutil
import subprocess
import tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read()


def test_static_wiring():
    # The KPI is labelled modelled, not "Total Run Cost".
    assert 'Modelled Run Cost' in HTML
    assert 'Total Run Cost' not in HTML
    assert 'modelled, not billed' in HTML
    # Billed figures come only from the cost ledger's summary.
    assert "fetchOpt(COST_SUMMARY)" in HTML and 'cost_summary.json' in HTML
    assert 'cost_reconciliation' not in HTML
    assert 'costSummary(' in HTML and 'feedHourlyUsd' in HTML
    # watch_status publishes the rate; the pulse carries it too.
    ws = open(os.path.join(REPO, 'muse-resume', 'pipeline',
                           'watch_status.py'), encoding='utf-8').read()
    assert "'hourly_usd': round(args.hourly_usd, 4)" in ws
    assert "'cum_usd', 'hourly_usd'" in ws  # PULSE_FIELDS
    print('[ok] KPI labelled modelled; billed only from the ledger summary')


def test_summary_fields_exist_in_the_ledger():
    # The page reads these names; cluster/cost.py must go on writing them.
    cost = open(os.path.join(REPO, 'cluster', 'cost.py'), encoding='utf-8').read()
    for name in ('billed', 'since', 'until', 'days', 'modelled', 'gap', 'provisional_days',
                 'nodes_missing_on_billed_days', 'billed_days_without_standing',
                 'nodes_without_rate', 'nodes_without_cloud'):
        assert f"'{name}'" in cost, name
    print('[ok] the summary fields the page reads are written by cost.py')


JS_TEST = r"""
const assert = require('assert');
__FUNCS__
// The screenshot's feeds: AWS modelled $25.32 across 3 live idle nodes, GCP $3.02.
const aws = { cum_usd: 25.321, hourly_usd: 1.65 };
const gcp = { cum_usd: 3.022, hourly_usd: 0.45 };
const ledger = { since: '2026-12-20', until: '2026-12-22',
  billed: { aws: { days: 3, billed: 38.35, modelled: 30.0, gap: 8.35 } } };
let s = costSummary([['aws', 'AWS', aws, true], ['gcp', 'GCP', gcp, true],
                     ['ora', 'ORA', null, false], ['local', 'LOCAL', null, false]],
                    ledger, 2, 0);
assert(Math.abs(s.total - 28.343) < 1e-9, s.total);
assert(Math.abs(s.burn - 2.10) < 1e-9, s.burn);
assert.strictEqual(s.idle, true);
assert.strictEqual(s.sub, '⚠ idle $2.10/h · billed gap +$8.35');
assert(s.title.includes('Not the bill'));
assert(s.title.includes('AWS billed $38.35, ledger model $30.00, gap +$8.35 over 3 day(s)'));

// The gap does not move when today's modelled total grows.
s = costSummary([['aws', 'AWS', { cum_usd: 99, hourly_usd: 1.65 }, true]], ledger, 1, 96);
assert.strictEqual(s.idle, false);
assert.strictEqual(s.sub, '$1.65/h · billed gap +$8.35');

// An incomplete comparison is marked, and says why.
s = costSummary([['aws', 'AWS', aws, true]],
                { ...ledger, nodes_missing_on_billed_days: { aws: { d: ['x'] } } }, 1, 96);
assert(s.sub.endsWith('billed gap +$8.35?'), s.sub);
assert(s.title.includes('Incomplete: some nodes have no ledger records'));

// No summary, or one with no bill: no gap is invented.
for (const none of [null, { billed: {} }]) {
  s = costSummary([['aws', 'AWS', aws, true]], none, 1, 96);
  assert.strictEqual(s.gaps.length, 0);
  assert.strictEqual(s.sub, '$1.65/h');
}

// A stale feed still counts toward modelled total, never toward burn.
s = costSummary([['aws', 'AWS', aws, false]], null, 0, 0);
assert(Math.abs(s.total - 25.321) < 1e-9 && s.burn === 0 && !s.idle);

// Old feeds without hourly_usd: session rate is derived, short sessions not.
assert(Math.abs(feedHourlyUsd({ est_usd: 0.65, elapsed_sec: 3600 }) - 0.65) < 1e-9);
assert.strictEqual(feedHourlyUsd({ est_usd: 0.01, elapsed_sec: 30 }), 0);
console.log('[ok] costSummary: modelled total, idle burn, billed gap');
"""


def test_cost_summary_js():
    if not shutil.which('node'):
        print('[skip] node missing; costSummary JS not run')
        return
    m = re.search(r'function feedHourlyUsd\(d\) \{.*?\n\}\nfunction costSummary'
                  r'\(named, ledger, liveCount, activeNodes\) \{.*?\n\}\n',
                  HTML, re.S)
    assert m, 'cost functions not found in dashboard.html'
    js = JS_TEST.replace('__FUNCS__', m.group(0))
    with tempfile.NamedTemporaryFile('w', suffix='.js', delete=False) as f:
        f.write(js)
        path = f.name
    try:
        out = subprocess.run(['node', path], capture_output=True, text=True)
    finally:
        os.unlink(path)
    assert out.returncode == 0, out.stdout + out.stderr
    print(out.stdout.strip())


if __name__ == '__main__':
    test_static_wiring()
    test_summary_fields_exist_in_the_ledger()
    test_cost_summary_js()
