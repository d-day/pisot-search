// Unit tests for the pure helpers in docs/dashboard/eta.js. Run: node docs/dashboard/eta.test.js
// (analysis/test_dashboard_eta_unit.py runs this file in CI). No DOM needed.
const assert = require('assert');
const { fmtDays, fmtCost, etaWorkNote } = require('./eta.js');

let n = 0;
function eq(actual, want, label) {
  n++;
  assert.strictEqual(actual, want, label);
}

eq(fmtDays(0), '1m', 'zero days shows 1m, never 0m');
eq(fmtDays(0.5 / 24), '30m', 'half an hour');
eq(fmtDays(1 / 24), '1h', 'one hour drops the .0');
eq(fmtDays(1.5), '36h', 'days under 2 render as hours');
eq(fmtDays(2), '2d', 'two days');
eq(fmtDays(10), '10d', 'ten days');
eq(fmtDays(30), '4wk', 'thirty days renders as weeks');
eq(fmtDays(60), '9wk', 'sixty days rounds to 9wk');
eq(fmtDays(100), '3.3mo', 'a hundred days renders as months');
eq(fmtDays(400), '1.1yr', 'four hundred days renders as years');

eq(fmtCost(0), '$0.00', 'zero cost keeps cents');
eq(fmtCost(0.5), '$0.50', 'cents under $10');
eq(fmtCost(9.99), '$9.99', 'just under $10');
eq(fmtCost(10), '$10', '$10 drops cents');
eq(fmtCost(999), '$999', 'just under $1k');
eq(fmtCost(1000), '$1k', '$1k');
eq(fmtCost(1500), '$1.5k', 'fractional k');
eq(fmtCost(9999), '$10k', '$9999 rounds up to $10k');
eq(fmtCost(150000), '$150k', 'large cost');

eq(etaWorkNote(0, 0, 26), '<b>0%</b> · 0/26 tasks · not started', 'unstarted row');
eq(etaWorkNote(50, 13, 26), '<b>50%</b> done · 13/26 tasks', 'partial row');
eq(etaWorkNote(100, 26, 26), '<b>100%</b> done · 26/26 tasks', 'finished row');

console.log(`all ${n} eta unit checks passed`);
