"""Cost honesty on the dashboard KPI (docs/COST_ACCOUNTING.md).

cum_usd is modelled spend (elapsed x fixed PISOT_HOURLY_USD), not the bill.
The KPI must say so, show the live burn rate, warn when live nodes are idle,
and show a billed gap only from the cost ledger's published summary
(cluster/cost.py report --publish) -- never an invented billed figure.

Run: python3 analysis/test_dashboard_cost.py
"""
import json
import os
import shutil
import subprocess
import tempfile

REPO = os.environ.get('PISOT_REPO') or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(REPO, 'docs', 'dashboard.html'), encoding='utf-8').read()


def test_static_wiring():
    shipped = HTML + open(os.path.join(REPO, 'docs', 'dashboard', 'orchbar.js'), encoding='utf-8').read()  # the spent span moved out; the page loads both
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'renderall.js'), encoding='utf-8').read()  # so did the conductor; the page loads all three
    shipped += open(os.path.join(REPO, 'docs', 'dashboard', 'bootloop.js'), encoding='utf-8').read()  # so did the poll loop
    # The KPI is labelled modelled, not "Total Run Cost".
    assert 'Modelled Run Cost' in shipped
    assert 'Total Run Cost' not in shipped
    assert 'modelled, not billed' in shipped
    # Billed figures come only from the cost ledger's summary.
    assert "fetchOpt(COST_SUMMARY)" in shipped and 'status_cost.json' in HTML
    assert 'cost_reconciliation' not in HTML
    assert 'costSummary(' in shipped and 'feedHourlyUsd' in shipped
    # What the clouds billed comes from cost.py sync's summary, and falls back to the model.
    assert 'status_billed.json' in HTML and 'fetchOpt(BILLED_SUMMARY)' in shipped
    assert "'Total Billed Cost'" in shipped and 'billedSummary(' in shipped
    # watch_status publishes the rate; the pulse carries it too.
    ws = open(os.path.join(REPO, 'muse-resume', 'pipeline',
                           'watch_status.py'), encoding='utf-8').read()
    assert "'hourly_usd': round(args.hourly_usd, 4)" in ws
    assert "'cum_usd', 'hourly_usd'" in ws  # PULSE_FIELDS
    print('[ok] KPI labelled modelled; billed only from the ledger summary')


def test_summary_fields_exist_in_the_ledger():
    # The page reads these names; cluster/cost.py must go on writing them.
    cost = open(os.path.join(REPO, 'cluster', 'cost.py'), encoding='utf-8').read()
    for name in ('clouds', 'days', 'total_usd', 'through', 'cap_usd', 'state'):
        assert f"'{name}'" in cost, name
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
const ledger = { since: '2026-12-20', until: '2026-12-22', compute_usd: 30,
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

// A ledger with no machine records would show the whole bill as unexplained: no gap then.
s = costSummary([['aws', 'AWS', aws, true]], { ...ledger, compute_usd: 0 }, 1, 96);
assert.strictEqual(s.gaps.length, 0);
assert.strictEqual(s.sub, '$1.65/h');

// A stale feed still counts toward modelled total, never toward burn.
s = costSummary([['aws', 'AWS', aws, false]], null, 0, 0);
assert(Math.abs(s.total - 25.321) < 1e-9 && s.burn === 0 && !s.idle);

// Old feeds without hourly_usd: session rate is derived, short sessions not.
assert(Math.abs(feedHourlyUsd({ est_usd: 0.65, elapsed_sec: 3600 }) - 0.65) < 1e-9);
assert.strictEqual(feedHourlyUsd({ est_usd: 0.01, elapsed_sec: 30 }), 0);
console.log('[ok] costSummary: modelled total, idle burn, billed gap');

// ---- billedSummary: what the clouds billed (cluster/cost.py sync) ----
const day = (date, usd) => ({ date, usd, final: true });
const aws2 = { state: 'ok', days: [day('2026-12-22', 1)], total_usd: 48.36, through: '2026-12-22', cap_usd: 200 };
let b = billedSummary({ clouds: { aws: aws2, gcp: { state: 'not_set_up', days: [], total_usd: 0, through: '' } } });
assert(Math.abs(b.total - 48.36) < 1e-9, b.total);
// One combined total and limit; only a cloud with no figure (or an old one) is named.
assert.strictEqual(b.head, '$48.36 / $200');
assert.strictEqual(b.sub, 'thru Dec 22 · 24% of limit · GCP not set up · ORA not set up');
assert.strictEqual(b.parts[1].total, 0);                      // not set up is not a figure
assert(b.title.includes('before credits') && b.title.includes('whole AWS account'));

// Both clouds: totals add, and the oldest "through" day is the one shown.
const gcp2 = { state: 'ok', days: [day('2026-12-21', 1)], total_usd: 12.5, through: '2026-12-21', cap_usd: 300 };
b = billedSummary({ clouds: { aws: aws2, gcp: gcp2 } });
assert(Math.abs(b.total - 60.86) < 1e-9);
assert.strictEqual(b.asOf, '2026-12-21');
assert.strictEqual(b.head, '$60.86 / $500');
assert.strictEqual(b.sub, 'thru Dec 21 · 12% of limit · ORA not set up');   // a cloud the file lacks is listed
assert(b.title.includes('AWS $48.36 / $200') && b.title.includes('GCP $12.50 / $300'), b.title);
assert.strictEqual(b.byKey.gcp.has, true);

// Oracle is a third cloud, called oci: it adds to the total and is named on the card and title.
const oci2 = { state: 'ok', days: [day('2026-12-23', 1)], total_usd: 6.5, through: '2026-12-23', cap_usd: 300 };
b = billedSummary({ clouds: { aws: aws2, gcp: gcp2, oci: oci2 } });
assert(Math.abs(b.total - 67.36) < 1e-9, b.total);
assert.strictEqual(b.head, '$67.36 / $800');
assert.strictEqual(b.sub, 'thru Dec 21 · 8% of limit');
assert(b.title.includes('ORA $6.50 / $300'), b.title);
assert.strictEqual(b.byKey.oci.has, true);
assert(b.title.includes('Oracle the whole tenancy'), b.title);
b = billedSummary({ clouds: { aws: aws2, oci: { state: 'not_set_up', days: [], total_usd: 0, through: '' } } });
assert(b.sub.endsWith('ORA not set up'), b.sub);

// A stale cloud keeps its figure and says since when; an unreadable one is named.
b = billedSummary({ clouds: { aws: { ...aws2, state: 'stale', error: 'Cost Explorer call failed' },
                              gcp: { state: 'error', days: [], total_usd: 0, through: '' } } });
assert(b.sub.includes('AWS stale since Dec 22'), b.sub);
assert(b.title.includes('AWS $48.36 / $200 (stale since Dec 22)'), b.title);
assert(b.sub.includes('GCP unreadable'), b.sub);
assert(b.title.includes('Cost Explorer call failed'));

// No cloud has a limit: the headline is the total alone.
b = billedSummary({ clouds: { aws: { ...aws2, cap_usd: 0 } } });
assert.strictEqual(b.head, '$48.36');
assert.strictEqual(b.sub, 'thru Dec 22 · GCP not set up · ORA not set up');

// No figure from any cloud, no summary, junk: no headline is invented.
for (const none of [null, {}, { clouds: {} }, { clouds: { aws: { state: 'not_set_up', days: [] } } },
                    { clouds: { aws: { state: 'ok', days: [] } } }]) {
  assert.strictEqual(billedSummary(none), null);
}
assert.strictEqual(shortDay('2026-01-05'), 'Jan 5');
assert.strictEqual(shortDay('nonsense'), '?');
console.log('[ok] billedSummary: totals, as-of day, stale, not set up');
"""


def test_cost_summary_js():
    if not shutil.which('node'):
        print('[skip] node missing; costSummary JS not run')
        return
    billing = os.path.join(REPO, 'docs', 'dashboard', 'billing.js')
    assert os.path.exists(billing), 'billing.js not found'
    funcs = ('const { feedHourlyUsd, costSummary, shortDay, billedSummary } = require(%s);'
             % json.dumps(billing))
    js = JS_TEST.replace('__FUNCS__', funcs)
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

