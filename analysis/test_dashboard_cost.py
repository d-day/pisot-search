"""Cost honesty on the dashboard KPI (docs/COST_ACCOUNTING.md).

cum_usd is modelled spend (elapsed x fixed PISOT_HOURLY_USD), not the bill.
The KPI must say so, show the live burn rate, warn when live nodes are idle,
and show the billed-vs-modelled delta only from the ops-recorded
docs/cost_reconciliation.json -- never an invented billed figure.

Run: python3 analysis/test_dashboard_cost.py
"""
import json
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
    # Billed figures come only from the reconciliation file.
    assert "fetchOpt('cost_reconciliation.json')" in HTML
    assert 'costSummary(' in HTML and 'feedHourlyUsd' in HTML
    # watch_status publishes the rate; the pulse carries it too.
    ws = open(os.path.join(REPO, 'muse-resume', 'pipeline',
                           'watch_status.py'), encoding='utf-8').read()
    assert "'hourly_usd': round(args.hourly_usd, 4)" in ws
    assert "'cum_usd', 'hourly_usd'" in ws  # PULSE_FIELDS
    print('[ok] KPI labelled modelled; billed only from reconciliation file')


def test_reconciliation_file():
    doc = json.load(open(os.path.join(REPO, 'docs',
                                      'cost_reconciliation.json')))
    for svc, entry in doc['services'].items():
        assert set(entry) == {'billed_usd', 'as_of', 'source'}, svc
        if entry['billed_usd'] is not None:
            assert entry['billed_usd'] >= 0 and entry['as_of'], svc
    print('[ok] cost_reconciliation.json schema (billed + as_of + source)')


JS_TEST = r"""
const assert = require('assert');
__FUNCS__
// 2026-12-22 evening, the screenshot that prompted this: AWS modelled
// $25.32 across 3 live idle nodes, GCP $3.02, AWS billed $38.39.
const aws = { cum_usd: 25.321, hourly_usd: 1.65 };
const gcp = { cum_usd: 3.022, hourly_usd: 0.45 };
const recon = { services: { aws: { billed_usd: 38.39, as_of: '2026-12-22' } } };
let s = costSummary([['aws', 'AWS', aws, true], ['gcp', 'GCP', gcp, true],
                     ['ora', 'ORA', null, false], ['local', 'LOCAL', null, false]],
                    recon, 2, 0);
assert(Math.abs(s.total - 28.343) < 1e-9, s.total);
assert(Math.abs(s.burn - 2.10) < 1e-9, s.burn);
assert.strictEqual(s.idle, true);
assert.strictEqual(s.sub, '⚠ idle $2.10/h · billed Δ +$13.07');
assert(s.title.includes('Not the bill'));
assert(s.title.includes('AWS billed $38.39 as of 2026-12-22'));

// Working fleet: no idle warning.
s = costSummary([['aws', 'AWS', aws, true]], recon, 1, 96);
assert.strictEqual(s.idle, false);
assert(s.sub.startsWith('$1.65/h · billed Δ'));

// No reconciliation recorded: no delta is invented.
s = costSummary([['aws', 'AWS', aws, true]], null, 1, 96);
assert.strictEqual(s.deltas.length, 0);
assert.strictEqual(s.sub, '$1.65/h');

// A stale feed still counts toward modelled total, never toward burn.
s = costSummary([['aws', 'AWS', aws, false]], null, 0, 0);
assert(Math.abs(s.total - 25.321) < 1e-9 && s.burn === 0 && !s.idle);

// Old feeds without hourly_usd: session rate is derived, short sessions not.
assert(Math.abs(feedHourlyUsd({ est_usd: 0.65, elapsed_sec: 3600 }) - 0.65) < 1e-9);
assert.strictEqual(feedHourlyUsd({ est_usd: 0.01, elapsed_sec: 30 }), 0);
console.log('[ok] costSummary: modelled total, idle burn, billed delta');
"""


def test_cost_summary_js():
    if not shutil.which('node'):
        print('[skip] node missing; costSummary JS not run')
        return
    m = re.search(r'function feedHourlyUsd\(d\) \{.*?\n\}\nfunction costSummary'
                  r'\(named, recon, liveCount, activeNodes\) \{.*?\n\}\n',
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
    test_reconciliation_file()
    test_cost_summary_js()
