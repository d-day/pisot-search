// Smoke tests for docs/dashboard/billing.js. Run: node docs/dashboard/billing.test.js
// (analysis/test_dashboard_billing_unit.py runs this file in CI). No DOM needed.
// Thorough cost/billed coverage lives in analysis/test_dashboard_cost.py, which runs
// these same functions; this file only proves the module loads and the exports behave.
const assert = require('assert');
const { feedHourlyUsd, costSummary, shortDay, billedSummary, billedPillState } = require('./billing.js');

let n = 0;
function eq(actual, want, label) {
  n++;
  assert.strictEqual(actual, want, label);
}

eq(shortDay('2026-01-05'), 'Jan 5', 'a day renders short');
eq(shortDay('nonsense'), '?', 'a bad date renders as ?');

eq(feedHourlyUsd(null), 0, 'no feed burns nothing');
eq(feedHourlyUsd({ hourly_usd: 0.5 }), 0.5, 'a published rate wins');
eq(feedHourlyUsd({ est_usd: 36, elapsed_sec: 3600 }), 36, 'estimate over elapsed time');

eq(billedSummary(null), null, 'no summary invents no headline');
eq(billedSummary({}), null, 'an empty summary invents no headline');

const empty = costSummary([], null, 0, 0);
eq(empty.total, 0, 'no rows total nothing');
eq(empty.burn, 0, 'no rows burn nothing');
eq(empty.idle, false, 'no live fleet is not idle burn');
eq(empty.sub, '', 'no rows give no subline');

const missing = billedPillState(null, null, Date.now());
eq(missing.text, 'Billing: not loaded', 'a missing sync says so');
eq(missing.cls, '', 'a missing sync has no state class');

console.log(`all ${n} billing unit checks passed`);
