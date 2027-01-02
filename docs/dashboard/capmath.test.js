// Unit tests for the pure capacity helpers in docs/dashboard/capmath.js.
// Run: node docs/dashboard/capmath.test.js
// (analysis/test_dashboard_capmath_unit.py runs this file in CI). No DOM needed:
// ROOT_CAP_KEEP and COORD_CAP_KEEP stay in the page's main script, so they are
// stubbed on globalThis, as the page provides them when the helpers run.
const assert = require('assert');
globalThis.ROOT_CAP_KEEP = { 14: [0.5, 0.75], 16: [0.76, 0.85] };
globalThis.COORD_CAP_KEEP = { 14: [0.25, 0.5], 15: [0.62, 0.62] };
const cm = require('./capmath.js');

let t = 0;
function eq(actual, want, label) {
  t++;
  assert.strictEqual(actual, want, label);
}

eq(cm.rootKept(14, 1000, 0), 500, 'a capped row keeps its low share');
eq(cm.rootKept(14, 1000, 1), 750, 'a capped row keeps its high share');
eq(cm.rootKept(16, 1000, 0), 1000 * 0.76, 'the t=16 low share scales');
eq(cm.rootKept(16, 1000, 1), 1000 * 0.85, 'the t=16 high share scales');
eq(cm.rootKept(12, 1000, 0), 1000, 'an uncapped row keeps everything (low)');
eq(cm.rootKept(13, 2000, 1), 2000, 'an uncapped row keeps everything (high)');
eq(cm.rootKept(14, 0, 0), 0, 'no nodes keep nothing');
globalThis.ROOT_CAP_KEEP = { 14: [0.1, 0.2] };
eq(cm.rootKept(14, 1000, 0), 100, 'the root cap table resolves when rootKept runs');
globalThis.ROOT_CAP_KEEP = { 14: [0.5, 0.75], 16: [0.76, 0.85] };

eq(cm.coordKept(14, 1000, 0), 250, 'a closed row keeps its low share');
eq(cm.coordKept(14, 1000, 1), 500, 'a closed row keeps its high share');
eq(cm.coordKept(15, 1000, 0), 1000 * 0.62, 'the t=15 low share scales');
eq(cm.coordKept(15, 1000, 1), 1000 * 0.62, 'the t=15 high share scales');
eq(cm.coordKept(16, 1000, 0), 1000, 'a row with no closure keeps everything (low)');
eq(cm.coordKept(12, 1000, 1), 1000, 'a row with no closure keeps everything (high)');
eq(cm.coordKept(14, 0, 1), 0, 'no nodes keep nothing after closures');
globalThis.COORD_CAP_KEEP = { 14: [0.1, 0.2] };
eq(cm.coordKept(14, 1000, 1), 200, 'the coord cap table resolves when coordKept runs');
globalThis.COORD_CAP_KEEP = { 14: [0.25, 0.5], 15: [0.62, 0.62] };

eq(cm.searchDone(null), false, 'no row is not done');
eq(cm.searchDone(undefined), false, 'a missing row is not done');
eq(cm.searchDone({}), false, 'a row with no counts is not done');
eq(cm.searchDone({ total: 0, done: 0 }), false, 'a row with no work is not done');
eq(cm.searchDone({ total: 10, done: 5 }), false, 'a half-done row is not done');
eq(cm.searchDone({ total: 10, done: 10 }), true, 'a finished row is done');
eq(cm.searchDone({ total: 10, done: 12 }), true, 'an over-finished row is done');
eq(cm.searchDone({ total: -3, done: 0 }), false, 'a negative total is not done');
eq(cm.searchDone({ total: 10 }), false, 'a row with no done count is not done');
eq(cm.searchDone(0), false, 'a zero row is not done');

eq(cm.remainingFrac(100, 100), 0, 'a finished row leaves nothing');
eq(cm.remainingFrac(101, 100), 0, 'an over-finished row leaves nothing');
eq(cm.remainingFrac(0, 100), 1, 'an untouched row leaves everything');
eq(cm.remainingFrac(50, 100), 0.5, 'a half-done row leaves half');
eq(cm.remainingFrac(1, 4), 0.75, 'a quarter-done row leaves three quarters');
eq(cm.remainingFrac(99, 100), 0.05, 'a nearly done row bottoms out at five percent');
eq(cm.remainingFrac(95, 100), Math.max(0.05, 1 - 95 / 100), 'the floor never clips a larger share');
eq(cm.remainingFrac(0, 0), 0, 'nothing to do leaves nothing');
eq(cm.remainingFrac(-5, 100), Math.max(0.05, 1 - -5 / 100), 'a negative done count still scales');

console.log(`all ${t} capmath unit checks passed`);
